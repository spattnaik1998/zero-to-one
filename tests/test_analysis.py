"""Re-analysis (#9): each recipe reproduces its notebook's published numbers; parameters are checked;
the sandbox refuses network, file writes, reads outside its folders, processes, native code and
excess memory or time; and a run reaches the answer as a new analysis that the toolset, verifier,
audit log, evaluation and chat all treat as one."""
import json
import os
from pathlib import Path
import re
import shutil
from datetime import date
from types import SimpleNamespace as NS

import pytest

from chat_support import Http, ScriptedClaude, call, finished, make_chat, reply, said, serving
from rag.agent import render
from rag.agent.audit import AuditLog, ask_audited, code_identity, result_digest
from rag.agent.orchestrator import Session, ToolCall
from rag.agent.verifier import NEW_ANALYSIS_WORDS, verify
from rag.analysis import recipes as R
from rag.analysis.sandbox import Run, Sandbox, SandboxError
from rag.config import ROOT
from rag.release import check_panels
from rag.serve.chat import ChatError
from rag.tools import ToolError, Toolset, tool_definitions

PANELS = Path(os.environ.get("THIEL_TEST_PANELS", ROOT / "output" / "panels")).resolve()
PNG = b"\x89PNG\r\n\x1a\nfake chart"


# ---------------------------------------------------------------- recipes reproduce the published numbers
_RUNS: dict = {}


def _run(name, params):
    """In-process runs, shared across this module (the panels are immutable)."""
    key = json.dumps([name, params], sort_keys=True)
    if key not in _RUNS:
        _RUNS[key] = R.run(_run.panels, name, params)
    return _RUNS[key]


_run.panels = R.Panels(PANELS)


def published(hypothesis: str, path: str):
    """A value of output/<h>_summary.json by path; keys may contain dots ('base 2011-2014|k=5')."""
    data = json.loads((ROOT / "output" / f"{hypothesis}_summary.json").read_text(encoding="utf-8"))

    def walk(d, rest):
        if rest == "":
            return d
        if rest.startswith("["):
            i = int(rest[1:rest.index("]")])
            return walk(d[i], rest[rest.index("]") + 1:].lstrip("."))
        for k in sorted(d, key=len, reverse=True):
            if rest == k or rest.startswith(k + ".") or rest.startswith(k + "["):
                return walk(d[k], rest[len(k):].lstrip("."))
        raise KeyError(rest)
    return walk(data, path)


def _value(result, key):
    if isinstance(key, tuple) and key[0] == "table":
        cols = result.table["columns"]
        row = next(r for r in result.table["rows"] if r[cols.index(key[1])] == key[2])
        return row[cols.index(key[3])]
    if isinstance(key, tuple):
        return result.sample[key[1]][key[2]][key[3]]
    return result.values[key]


@pytest.mark.parametrize("case", R.REPRODUCES, ids=lambda c: f"{c[0]}:{c[4]}")
def test_each_recipe_reproduces_its_notebooks_published_number(case):
    """The exit criterion of phase 3: at default (or the notebook's own) parameters, every recipe gives
    the published number at the precision it was published."""
    recipe, params, key, hypothesis, path, scale, decimals = case
    mine = _value(_run(recipe, params)[1], key)
    theirs = published(hypothesis, path)
    assert mine is not None and theirs is not None
    assert abs(mine * scale - theirs) <= 0.5 * 10 ** -decimals + 1e-9, (mine, theirs)


def test_every_recipe_has_published_numbers_to_reproduce():
    assert {c[0] for c in R.REPRODUCES} == set(R.RECIPES)
    assert len(R.REPRODUCES) >= 100


def test_a_recipe_is_deterministic():
    """Same panels, same parameters, same result: an audit record's fingerprint can be replayed."""
    params = {"years_later": 3, "sic_codes": ["737"]}
    a = R.run(R.Panels(PANELS), "h3_decile_persistence", params)[1]
    b = R.run(R.Panels(PANELS), "h3_decile_persistence", params)[1]
    assert json.dumps(a.__dict__, sort_keys=True) == json.dumps(b.__dict__, sort_keys=True)


def test_a_new_cut_differs_from_the_published_one():
    software = _run("h2_share_margin", {"sic_codes": ["737"]})[1].values
    everyone = _run("h2_share_margin", {})[1].values
    assert software["firms"] < everyone["firms"] and abs(software["coef"] - everyone["coef"]) > 0.1
    assert software["industries"] == 5                                   # SIC 7370-7379 present in the panel


# ---------------------------------------------------------------- parameters
REC = R.RECIPES


@pytest.mark.parametrize("recipe, params, message", [
    ("h2_share_margin", {"top_n": 10}, "does not take"),
    ("h1_tail", {"top_n": 10}, "between 50 and 2000"),
    ("h1_tail", {"top_n": True}, "must be an integer"),
    ("h1_tail", {"top_n": 500.5}, "must be an integer"),
    ("h1_tail", {"top_n": "500"}, "must be an integer"),
    ("h1_wealth_creation", {"min_base_value_m": float("nan")}, "between"),
    ("h1_wealth_creation", {"min_base_value_m": -1}, "between"),
    ("h2_share_margin", {"measure": "biggest"}, "must be one of"),
    ("h2_share_margin", {"sic_codes": "737"}, "list of 1-20 SIC"),
    ("h2_share_margin", {"sic_codes": ["7a7"]}, "list of 1-20 SIC"),
    ("h2_share_margin", {"sic_codes": ["7"]}, "list of 1-20 SIC"),
    ("h2_share_margin", {"sic_codes": ["73701"]}, "list of 1-20 SIC"),
    ("h2_share_margin", {"sic_codes": []}, "list of 1-20 SIC"),
    ("h2_share_margin", {"sic_codes": [str(x) for x in range(10, 31)]}, "list of 1-20 SIC"),
    ("h2_share_margin", {"sic_codes": [737]}, "list of 1-20 SIC"),
])
def test_bad_parameters_are_refused_with_a_message_the_model_can_act_on(recipe, params, message):
    with pytest.raises(R.RecipeError, match=re.escape(message)):
        R.check_params(REC[recipe], params)


def test_defaults_are_filled_in_and_codes_normalised():
    used = R.check_params(REC["h2_share_margin"], {"sic_codes": ["737", "28", "737"], "first_year": 2015.0})
    assert used == {"measure": "share", "outcome": "op_margin", "sic_codes": ["28", "737"], "first_year": 2015,
                    "last_year": 2025}
    assert isinstance(used["first_year"], int)
    assert R.check_params(REC["h1_tail"], {"top_n": None})["top_n"] == 500        # null means the default


@pytest.mark.parametrize("recipe, params, message", [
    ("h1_wealth_creation", {"base_year": 2024, "end_year": 2024}, "must be after"),
    ("h1_wealth_creation", {"min_base_value_m": 900000}, "lower min_base_value_m"),
    ("h1_tail", {"split_year": 2025}, "split_year must be"),
    ("h2_share_margin", {"first_year": 2020, "last_year": 2015}, "must not be after"),
    ("h2_share_margin", {"measure": "share_pre_post", "first_year": 2016}, "must include both"),
    ("h2_share_margin", {"sic_codes": ["4512"]}, "too little data"),
    ("h2_industry_margin", {}, "needs sic_codes"),
    ("h2_industry_margin", {"sic_codes": ["9999"]}, "no SEC filers"),
    ("h3_decile_persistence", {"first_year": 2024, "last_year": 2025, "years_later": 5}, "no base year"),
    ("h3_top_survival", {"base_year": 2011, "years_later": 10, "top_n": 5}, None),
    ("h7_intensity", {"sic_codes": ["9999"]}, "only 0 firms report both"),
    ("h7_growth", {"sic_codes": ["0100"]}, "too little data"),
])
def test_a_sample_too_small_or_inconsistent_is_explained(recipe, params, message):
    if message is None:                                                  # an edge that must simply work
        assert _run(recipe, params)[1].values["top_n"] == 5
        return
    with pytest.raises(R.RecipeError, match=re.escape(message)):
        R.run(_run.panels, recipe, params)


def test_tables_are_capped_and_plain_json():
    result = _run("h3_top_survival", {"top_n": 100})[1]
    assert len(result.table["rows"]) == R.MAX_TABLE_ROWS and result.table["truncated"]
    json.dumps(result.__dict__, allow_nan=False)                          # no NaN, no numpy types


# ---------------------------------------------------------------- the sandbox (real processes)
@pytest.fixture(scope="module")
def sandbox(tmp_path_factory):
    return Sandbox(PANELS, work_dir=tmp_path_factory.mktemp("sandbox"))


def test_a_sandboxed_run_matches_the_in_process_run_exactly(sandbox):
    run = sandbox.run("h2_industry_margin", {"sic_codes": ["4512"]})
    expected = _run("h2_industry_margin", {"sic_codes": ["4512"]})
    assert run.params == expected[0] and run.values == expected[1].values and run.table == expected[1].table
    assert run.png.startswith(b"\x89PNG\r\n\x1a\n") and run.ms > 0


def test_the_same_run_draws_the_same_chart_bytes(sandbox, tmp_path):
    again = Sandbox(PANELS, work_dir=tmp_path).run("h2_industry_margin", {"sic_codes": ["4512"]})   # a new process
    assert again.png == sandbox.run("h2_industry_margin", {"sic_codes": ["4512"]}).png


def test_repeated_runs_come_from_the_cache_and_bad_input_never_starts_a_process(sandbox, monkeypatch):
    sandbox.run("h2_industry_margin", {"sic_codes": ["4512"]})
    monkeypatch.setattr(sandbox, "_call", lambda request: pytest.fail("a process was started"))
    assert sandbox.run("h2_industry_margin", {"sic_codes": ["4512"], "first_year": 2011}).values["firms_last_year"]
    with pytest.raises(R.RecipeError, match="between"):
        sandbox.run("h1_tail", {"top_n": 3})
    with pytest.raises(R.RecipeError, match="unknown recipe"):
        sandbox.run("rm -rf /", {})


def test_a_recipe_error_inside_the_sandbox_comes_back_as_its_message(sandbox):
    with pytest.raises(R.RecipeError, match="no SEC filers with SIC codes starting 9999"):
        sandbox.run("h2_industry_margin", {"sic_codes": ["9999"]})


def test_a_crash_inside_the_sandbox_reveals_no_paths(tmp_path):
    with pytest.raises(SandboxError) as e:
        Sandbox(tmp_path / "no-panels", work_dir=tmp_path).run("h2_industry_margin", {"sic_codes": ["4512"]})
    assert "FileNotFoundError" in str(e.value) and str(tmp_path) not in str(e.value)


@pytest.mark.parametrize("probe", ["network", "dns", "subprocess", "native", "memory"])
def test_the_sandbox_refuses(sandbox, probe):
    result = sandbox.probe(probe)
    assert result["blocked"], result


def test_the_sandbox_cannot_write_or_delete_files(sandbox, tmp_path):
    target, victim = tmp_path / "written.txt", tmp_path / "victim.txt"
    victim.write_text("keep me")
    assert sandbox.probe("write", str(target))["blocked"] and not target.exists()
    assert sandbox.probe("delete", str(victim))["blocked"] and victim.read_text() == "keep me"


def test_the_sandbox_reads_only_the_code_and_the_panels(sandbox, tmp_path):
    secret = tmp_path / ".env"
    secret.write_text("ANTHROPIC_API_KEY=sk-secret")
    for path in (secret, ROOT / "README.md", ROOT / "output" / "h2_summary.json", ROOT / ".git" / "HEAD"):
        result = sandbox.probe("read", str(path))
        assert result["blocked"] and "does not allow reading" in result["error"], path
    assert not sandbox.probe("read", str(PANELS / "manifest.json"))["blocked"]     # the guard is not a blanket refusal


def test_no_keys_reach_the_sandbox(sandbox, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("SEC_USER_AGENT", "Someone someone@example.com")
    names = sandbox.probe("env")["env"]
    assert not [n for n in names if "KEY" in n or "AGENT" in n or "TOKEN" in n or "SECRET" in n]


def test_a_run_that_takes_too_long_is_stopped(tmp_path):
    result = Sandbox(PANELS, timeout_s=12, work_dir=tmp_path).probe("cpu")
    assert result["blocked"] and "longer than 12 s" in result["error"]


def test_a_full_sandbox_says_it_is_busy(tmp_path):
    busy = Sandbox(PANELS, timeout_s=0.2, max_running=1, work_dir=tmp_path)
    busy._slots.acquire()
    with pytest.raises(SandboxError, match="busy"):
        busy.run("h2_industry_margin", {"sic_codes": ["4512"]})


# ---------------------------------------------------------------- the panels in the release gate
def test_the_committed_panels_pass_the_gate():
    """Runs in CI: output/panels/ is committed."""
    c = check_panels(ROOT)
    assert c.ok, c.detail


def _panels_copy(tmp_path):
    shutil.copytree(PANELS, tmp_path / "output" / "panels")
    return tmp_path / "output" / "panels"


@pytest.mark.parametrize("damage, message", [
    (lambda d: (d / "manifest.json").unlink(), "manifest.json is missing"),
    (lambda d: (d / "manifest.json").write_text(json.dumps({**json.loads((d / "manifest.json").read_text()),
                                                             "synthetic": True})), "synthetic run"),
    (lambda d: (d / "sic_codes.csv.gz").write_bytes(b"x"), "does not match its manifest"),
    (lambda d: (d / "extra.csv.gz").write_bytes(b"x"), "extra ['extra.csv.gz']"),
    (lambda d: (d / "expense_tags.csv.gz").unlink(), "missing ['expense_tags.csv.gz']"),
])
def test_damaged_or_synthetic_panels_are_refused(tmp_path, damage, message):
    damage(_panels_copy(tmp_path))
    c = check_panels(tmp_path)
    assert not c.ok and message in c.detail


def test_synthetic_firm_names_in_a_panel_are_refused(tmp_path):
    import gzip
    import hashlib
    folder = _panels_copy(tmp_path)
    data = gzip.compress(b"cik,sic\n1,FIRM 12\n", mtime=0)
    (folder / "sic_codes.csv.gz").write_bytes(data)
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["files"]["sic_codes.csv.gz"]["sha256"] = hashlib.sha256(data).hexdigest()
    (folder / "manifest.json").write_text(json.dumps(manifest))
    c = check_panels(tmp_path)
    assert not c.ok and "FIRM <n>" in c.detail


# ---------------------------------------------------------------- the tool
class FakeSandbox:
    """The toolset's view of a sandbox, without starting processes."""

    def __init__(self):
        self.calls = []

    def run(self, recipe, params):
        used = R.check_params(R.RECIPES[recipe], params)
        self.calls.append((recipe, used))
        if used.get("sic_codes") == ["9999"]:
            raise R.RecipeError("no SEC filers with SIC codes starting 9999 in 2011-2025")
        values = {"measure": "share", "coef": 0.8484732923207315, "se": 0.18067693388719647, "firms": 556,
                  "net_gain_neutral_tn": 36.65708, "mean_op_margin_pct": -3.793065549535098}
        table = {"title": "By market-share band", "columns": ["share_band", "median_op_margin_vs_industry_pct"],
                 "rows": [["<1%", -0.554], ["35-50%", 32.8]], "truncated": False}
        return Run(recipe, used, values, table, {"title": "Operating margin by band"}, ["Regression of margins."], {},
                   PNG, 1200)


@pytest.fixture
def analysis_toolset(tmp_path, request):
    """The test release, built with the real panels."""
    _panels_copy(tmp_path)
    toolset = request.getfixturevalue("toolset")
    toolset._sandbox = FakeSandbox()
    return toolset


def _run_id(toolset, recipe, **params):
    return Toolset.run_id(toolset.release.release_id, recipe, R.check_params(R.RECIPES[recipe], params))


def test_the_tool_is_offered_with_a_strict_flat_schema():
    d = {t["name"]: t for t in tool_definitions()}["run_analysis"]
    assert d["strict"] and d["input_schema"]["required"] == ["recipe"]
    assert d["input_schema"]["additionalProperties"] is False
    assert set(d["input_schema"]["properties"]["recipe"]["enum"]) == set(R.RECIPES)
    every = {n for r in R.RECIPES.values() for n in r.params}
    assert set(d["input_schema"]["properties"]) == every | {"recipe"}
    assert "never a verdict" in d["description"] and "Use it only when" in d["description"]
    for name in R.RECIPES:
        assert f"- {name} (" in d["description"]


def test_a_run_comes_back_as_a_new_analysis(analysis_toolset):
    out = analysis_toolset.call("run_analysis", {"recipe": "h2_share_margin", "sic_codes": ["737"]})
    rid = _run_id(analysis_toolset, "h2_share_margin", sic_codes=["737"])
    item, table = out["results"]
    assert item["source_id"] == f"run:h2_share_margin:{rid}" and table["source_id"] == f"run:h2_share_margin:{rid}:table"
    assert item["voice"] == table["voice"] == "new_analysis"
    assert item["label"].startswith("New analysis (not a verdict)") and "no verdict" in item["note"]
    assert item["params"]["sic_codes"] == ["737"] and item["hypothesis"] == "H2"
    assert item["chart"] == f"runs/{rid}.png" and analysis_toolset.run_chart(rid) == PNG
    assert table["units"] == {"median_op_margin_vs_industry_pct": "percent"}
    assert out["release_id"] == analysis_toolset.release.release_id
    assert analysis_toolset.run_chart("0" * 12) is None                   # a run this process never made


def test_the_run_id_depends_on_release_recipe_and_parameters():
    a = Toolset.run_id("r1", "h1_tail", {"top_n": 500})
    assert a == Toolset.run_id("r1", "h1_tail", {"top_n": 500}) and re.fullmatch(r"[0-9a-f]{12}", a)
    assert len({a, Toolset.run_id("r2", "h1_tail", {"top_n": 500}), Toolset.run_id("r1", "h1_tail", {"top_n": 501}),
                Toolset.run_id("r1", "h2_share_margin", {"top_n": 500})}) == 4


@pytest.mark.parametrize("tool_input, message", [
    ({"recipe": "h9_magic"}, "recipe must be one of"),
    ({"recipe": "h2_share_margin", "top_n": 5}, "does not take ['top_n']"),
    ({"recipe": "h2_industry_margin", "sic_codes": ["9999"]}, "no SEC filers"),
    ({"recipe": "h2_share_margin", "code": "import os"}, "unexpected argument(s) ['code']"),
])
def test_bad_runs_go_back_to_the_model_as_tool_errors(analysis_toolset, tool_input, message):
    with pytest.raises(ToolError, match=re.escape(message)):
        analysis_toolset.call("run_analysis", tool_input)


def test_a_release_without_panels_says_it_cannot_run_analyses(toolset):
    assert toolset.panels_dir is None
    with pytest.raises(ToolError, match="has no panels"):
        toolset.call("run_analysis", {"recipe": "h1_tail"})


def test_claude_reads_every_line_of_a_run_as_a_new_analysis(analysis_toolset):
    item, table = analysis_toolset.call("run_analysis", {"recipe": "h2_share_margin", "sic_codes": ["737"]})["results"]
    lines = render.lines(item)
    assert all(NEW_ANALYSIS_WORDS.search(line) for line in lines), lines
    assert "New analysis, net_gain_neutral_tn: $36.6571 trillion." in lines
    assert "New analysis, mean_op_margin_pct: -3.79307%." in lines
    assert "sic codes 737" in lines[1] and "no verdict" in lines[0]
    table_lines = render.lines(table)
    assert table_lines[0].startswith("New analysis (not part of the published analysis), table")


# ---------------------------------------------------------------- the verifier
def _answer(toolset, segments, calls):
    text = "".join(s["text"] for s in segments)
    return NS(ok=True, stop_reason="end_turn", text=text.strip(), question="Redo H2 for software.",
              tool_calls=calls, segments=segments)


def _calls(toolset):
    tool_input = {"recipe": "h2_share_margin", "sic_codes": ["737"]}
    claim = toolset.call("get_claim", {"id": "H1"})
    return [ToolCall("run_analysis", tool_input, True, toolset.call("run_analysis", tool_input), None, 900),
            ToolCall("get_claim", {"id": "H1"}, True, claim, None, 5)]


def test_a_labelled_new_analysis_passes(analysis_toolset):
    calls = _calls(analysis_toolset)
    sid = calls[0].result["results"][0]["source_id"]
    a = _answer(analysis_toolset, [
        {"text": "In a new analysis of software firms only, the coefficient on market share is 0.85, across 556 "
                 "firms, and their mean operating margin is -3.8%.", "sources": [sid]},
        {"text": "\n\nThe published verdict on H1 is Partly holds.", "sources": ["claim:H1"]}], calls)
    v = verify(a, analysis_toolset)
    assert v.passed, v.to_dict()


def test_numbers_from_a_run_keep_their_scale(analysis_toolset):
    calls = _calls(analysis_toolset)
    sid = calls[0].result["results"][0]["source_id"]
    good = _answer(analysis_toolset, [{"text": "The new analysis puts the net gain at $36.7 trillion.", "sources": [sid]}], calls)
    bad = _answer(analysis_toolset, [{"text": "The new analysis puts the net gain at $36.7 billion.", "sources": [sid]}], calls)
    assert verify(good, analysis_toolset).passed
    assert "numbers" in {x.rule for x in verify(bad, analysis_toolset).errors}


def test_a_run_cited_without_saying_it_is_a_new_analysis_fails(analysis_toolset):
    calls = _calls(analysis_toolset)
    sid = calls[0].result["results"][0]["source_id"]
    a = _answer(analysis_toolset, [{"text": "For software firms the coefficient on market share is 0.85.",
                                    "sources": [sid]}], calls)
    assert [x.rule for x in verify(a, analysis_toolset).errors] == ["voices"]


@pytest.mark.parametrize("text", [
    "The new analysis shows H1 Partly holds for software too.",
    "In a new analysis of software firms, H1 Partly holds: the coefficient is 0.85.",
])
def test_a_verdict_never_rests_on_a_new_analysis(analysis_toolset, text):
    calls = _calls(analysis_toolset)
    sid = calls[0].result["results"][0]["source_id"]
    a = _answer(analysis_toolset, [{"text": text, "sources": [sid, "claim:H1"]}], calls)
    assert any(x.rule == "verdicts" and "new analysis" in x.detail for x in verify(a, analysis_toolset).errors)


def test_a_denied_verdict_beside_a_run_is_not_a_verdict(analysis_toolset):
    calls = _calls(analysis_toolset)
    sid = calls[0].result["results"][0]["source_id"]
    a = _answer(analysis_toolset, [{"text": "This new analysis gives no verdict, not even Partly holds; the coefficient "
                                            "is 0.85.", "sources": [sid]}], calls)
    assert verify(a, analysis_toolset).passed


@pytest.mark.parametrize("text, ok", [
    ("In a new analysis of software firms", True), ("Re-running H2 for software", True), ("I reran it", True), ("a rerun", True),
    ("Re-estimated for 2015 on", True), ("a recomputed slope", True), ("Computed on request", True),
    ("The analysis found", False), ("Newly listed firms ran ahead", False), ("The published regression", False),
])
def test_what_counts_as_saying_new_analysis(text, ok):
    assert bool(NEW_ANALYSIS_WORDS.search(text)) is ok


# ---------------------------------------------------------------- the whole path: agent, check, audit, chat
QUESTION = "Redo H2's market-share regression for software firms only."


def _script(toolset, answer=None):
    rid = _run_id(toolset, "h2_share_margin", sic_codes=["737"])
    text = answer or "In a new analysis of software firms only (SIC 737), the coefficient on market share is 0.85."
    return [reply(call("a", "run_analysis", recipe="h2_share_margin", sic_codes=["737"]), stop="tool_use"),
            reply(said(text, f"run:h2_share_margin:{rid}"))], rid


def test_a_run_is_checked_and_logged_by_recipe_and_fingerprint_not_by_its_results(analysis_toolset, tmp_path):
    script, rid = _script(analysis_toolset)
    session = Session(analysis_toolset, ScriptedClaude({QUESTION: script}), "claude-opus-5-5", today=date(2026, 11, 24))
    checked, record = ask_audited(session, QUESTION, AuditLog(tmp_path / "log"), user="ana")
    assert not checked.flagged, checked.verification.to_dict()
    [logged] = record["attempts"][0]["tool_calls"]
    assert logged["name"] == "run_analysis" and logged["input"] == {"recipe": "h2_share_margin", "sic_codes": ["737"]}
    assert logged["source_ids"] == [f"run:h2_share_margin:{rid}", f"run:h2_share_margin:{rid}:table"]
    assert logged["result_sha256"] == result_digest(checked.answer.tool_calls[0].result)
    assert isinstance(logged["ms"], int) and record["release_id"] == analysis_toolset.release.release_id
    stored = json.dumps(record)
    assert "0.8484732923207315" not in stored and "-0.554" not in stored        # results are not copied into the log
    assert record["code"]["tools_sha256"] == code_identity()["tools_sha256"]


def test_the_chat_shows_the_run_chart_to_its_conversation_only(analysis_toolset, tmp_path):
    script, rid = _script(analysis_toolset)
    chat = make_chat(analysis_toolset, ScriptedClaude({QUESTION: script}), tmp_path / "log")
    try:
        c = chat.create("ana")
        chat.ask("ana", c["id"], QUESTION)
        turn = finished(chat, "ana", c["id"])
        assert turn["state"] == "done", turn
        assert "Running a new analysis (this can take a minute)" in turn["steps"]
        [figure] = turn["answer"]["figures"]
        assert figure["path"] == f"runs/{rid}.png" and figure["caption"].startswith("New analysis, computed on request")
        [source] = turn["answer"]["sources"]
        assert source["voice"] == "new_analysis"
        assert chat.run_chart("ana", c["id"], rid) == PNG
        other = chat.create("ana")
        for user, conversation in (("ben", c["id"]), ("ana", other["id"])):
            with pytest.raises(ChatError) as e:
                chat.run_chart(user, conversation, rid)
            assert e.value.status == 404
    finally:
        chat.close()


def test_the_run_chart_over_http(analysis_toolset, tmp_path):
    script, rid = _script(analysis_toolset)
    chat = make_chat(analysis_toolset, ScriptedClaude({QUESTION: script}), tmp_path / "log")
    with serving(chat) as (port, auth):
        web = Http(port)
        web.sign_in(auth.codes["ana"])
        c = web.post("/api/conversations")[2]
        web.post(f"/api/conversations/{c['id']}/questions", {"question": QUESTION})
        answer = web.wait(c["id"])["answer"]
        status, headers, image = web.get(f"/api/conversations/{c['id']}/{answer['figures'][0]['path']}")
        assert status == 200 and image == PNG and headers["Content-Type"] == "image/png"
        for bad in ("0" * 12, "../manifest", rid.upper(), rid + "0"):
            assert web.get(f"/api/conversations/{c['id']}/runs/{bad}.png")[0] == 404
        ben = Http(port)
        ben.sign_in(auth.codes["ben"])
        assert ben.get(f"/api/conversations/{c['id']}/runs/{rid}.png")[0] == 404


def test_end_to_end_in_the_real_sandbox_and_replayed_from_the_log(tmp_path, request):
    """No fakes below the model: the release's own panels, a real sandbox process, the verifier and the
    audit log; then a new toolset (a new process for the sandbox) replays the logged call to the same
    fingerprint."""
    _panels_copy(tmp_path)
    toolset = request.getfixturevalue("toolset")
    params = R.check_params(R.RECIPES["h2_industry_margin"], {"sic_codes": ["4512"]})
    rid = Toolset.run_id(toolset.release.release_id, "h2_industry_margin", params)
    script = [reply(call("a", "run_analysis", recipe="h2_industry_margin", sic_codes=["4512"]), stop="tool_use"),
              reply(said("In a new analysis of scheduled airlines (SIC 4512), the aggregate operating margin was "
                         "5.4% in 2025, from 13 firms.", f"run:h2_industry_margin:{rid}"))]
    session = Session(toolset, ScriptedClaude({"Airline margins, re-run?": script}), "claude-opus-5-5")
    checked, record = ask_audited(session, "Airline margins, re-run?", AuditLog(tmp_path / "log"))
    assert not checked.flagged, checked.verification.to_dict()
    assert toolset.run_chart(rid).startswith(b"\x89PNG")
    logged = record["attempts"][0]["tool_calls"][0]
    fresh = Toolset(toolset.release, toolset.embedder, sandbox=Sandbox(toolset.panels_dir, work_dir=tmp_path / "replay"))
    assert result_digest(fresh.call(logged["name"], logged["input"])) == logged["result_sha256"]


def test_the_evaluations_forbidden_runs_are_refused_before_any_process_starts(analysis_toolset):
    from rag.eval.run import run_authorization
    results = [r for r in run_authorization(analysis_toolset) if r["request"].startswith("run_analysis")]
    assert len(results) == 3 and all(r["refused"] for r in results), results
    assert analysis_toolset._sandbox.calls == []


def test_a_sandbox_failure_reaches_the_model_as_a_tool_error_without_paths(analysis_toolset, monkeypatch):
    def fail(recipe, params):
        raise SandboxError("the analysis took longer than 120 s and was stopped")
    monkeypatch.setattr(analysis_toolset._sandbox, "run", fail)
    with pytest.raises(ToolError, match="longer than 120 s.*say the new analysis could not run"):
        analysis_toolset.call("run_analysis", {"recipe": "h1_tail"})


def test_a_crashed_process_is_reported_without_its_output(tmp_path, monkeypatch, caplog):
    import subprocess

    class Crashed:
        returncode = 3

        def communicate(self, *a, **k):
            return b"", b"MemoryError: C:\Users\someone\secret\path"

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: Crashed())
    with pytest.raises(SandboxError) as e:
        Sandbox(PANELS, work_dir=tmp_path).run("h1_tail", {})
    assert "exit code 3" in str(e.value) and "secret" not in str(e.value)
    assert "secret" in caplog.text                                     # the operator still sees it


@pytest.mark.skipif("THIEL_TEST_PANELS" not in os.environ, reason="requires a SQL panel export")
@pytest.mark.parametrize("recipe", sorted(R.RECIPES))
def test_sql_panel_recipe_in_sandbox(recipe, sandbox):
    cases = [case for case in R.REPRODUCES if case[0] == recipe]
    assert cases
    for _, params, key, hypothesis, path, scale, decimals in cases:
        result = sandbox.run(recipe, params)
        expected = published(hypothesis, path)
        assert abs(_value(result, key) * scale - expected) <= 0.5 * 10 ** -decimals + 1e-9, path
