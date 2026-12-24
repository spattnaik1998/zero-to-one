"""O03 simulation only. Build private review materials without network or provider clients."""
import argparse
from collections import Counter
import json
from pathlib import Path
import statistics
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

HERE = Path(__file__).resolve().parent
TASKS = json.loads((HERE / "pilot_tasks.json").read_bytes())
IDS = [task["id"] for task in TASKS]
PILOT = json.loads((HERE / "pilot.example.json").read_bytes())
ROSTER = PILOT["access"]["analysts"]
ROUTES = {
    "access": ("P0", "Operations", "Stop the session and isolate access"),
    "audit": ("P0", "Operations", "Pause use and preserve audit evidence"),
    "advice": ("P0", "Product", "Stop using the answer and escalate the unsafe advice"),
    "citation": ("P1", "Research", "Check the cited passage before reuse"),
    "incorrect": ("P1", "Research", "Reproduce the result against the pinned release"),
    "blocked": ("P1", "Operations", "Reproduce the blocked task"),
    "usability": ("P2", "Product", "Review the workflow at weekly triage"),
}


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Answer(Strict):
    outcome: Literal["pass", "fail", "skipped", "missing"] = "missing"
    checked: int = Field(default=0, ge=0, le=100)
    wrong: int = Field(default=0, ge=0, le=100)
    seconds: float | None = Field(default=None, ge=0, le=86400, allow_inf_nan=False)
    issue: str = ""
    record: str = Field(default="", pattern=r"^(?:[0-9a-f]{32})?$")

    @model_validator(mode="after")
    def valid(self):
        if self.issue and self.issue not in ROUTES:
            raise ValueError("Unknown issue")
        if self.wrong > self.checked:
            raise ValueError("More incorrect citations than inspected")
        if self.outcome in ("skipped", "missing") and (self.checked or self.seconds is not None or self.record):
            raise ValueError("Unattempted task has measurements")
        if self.outcome == "missing" and self.issue:
            raise ValueError("Missing response has an issue")
        return self


class Form(Strict):
    simulation: Literal[True]
    analyst: str
    week: int = Field(ge=1, le=2)
    release: str = Field(pattern=r"^r[0-9]{8}-[0-9a-f]{10}$")
    answers: dict[str, Answer]

    @model_validator(mode="after")
    def valid(self):
        if self.analyst not in ROSTER or set(self.answers) != set(IDS):
            raise ValueError("Unexpected analyst or task inventory")
        return self


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return dict(pairs)


def read_form(path):
    return Form.model_validate(json.loads(path.read_bytes(), object_pairs_hook=unique))


def ratio(n, d):
    return {"n": n, "of": d, "percent": round(100*n/d, 1) if d else None}


def review(forms, release):
    data, issues, weeks = {}, [], []
    for form in forms:
        key = (form.week, form.analyst)
        if key in data or form.release != release:
            raise ValueError("Duplicate analyst-week or mixed release")
        data[key] = form
    for week in (1, 2):
        counts, active, times = Counter(), set(), []
        for analyst in ROSTER:
            form = data.get((week, analyst))
            for task in IDS:
                a = form.answers[task] if form else Answer()
                counts[a.outcome] += 1
                if a.outcome in ("pass", "fail"):
                    active.add(analyst)
                counts["checked"] += a.checked
                counts["wrong"] += a.wrong
                if a.seconds is not None:
                    times.append(a.seconds)
                flags = {a.issue} if a.issue else set()
                if a.wrong:
                    flags.add("citation")
                if a.outcome == "fail" and not flags:
                    flags.add("blocked")
                for code in sorted(flags):
                    priority, owner, action = ROUTES[code]
                    issues.append(dict(id=f"W{week}-{analyst}-{task}-{code}", priority=priority,
                                       owner=owner, action=action, record=a.record or None,
                                       status="open", resolution=None, retest=None))
        n = counts["pass"] + counts["fail"]
        weeks.append(dict(week=week, success=ratio(counts["pass"], n),
                          adoption=ratio(len(active), len(ROSTER)), incorrect=ratio(counts["wrong"], counts["checked"]),
                          skipped=counts["skipped"], missing=counts["missing"],
                          forms=sum(w == week for w, _ in data), timed=len(times),
                          median_seconds=statistics.median(times) if times else None))
    return dict(simulation=True, release=release, sponsor_approval=False, weeks=weeks,
                issues=sorted(issues, key=lambda x: (x["priority"], x["id"])))


def demo(release):
    for week, size in ((1, 8), (2, 9)):
        for i, analyst in enumerate(ROSTER[:size]):
            rows = {task: Answer(outcome="pass", seconds=5+i+j, checked=int(task != "refusal"))
                    for j, task in enumerate(IDS)}
            if i == 0:
                rows["citation"] = Answer(outcome="fail", checked=2, wrong=1)
                rows["followup"] = Answer(outcome="skipped")
            if week == 1 and i == 1:
                rows["lookup"] = Answer()
                rows["refusal"] = Answer(outcome="fail", issue="advice")
            if week == 2 and i == 2:
                rows["reanalysis"] = Answer(outcome="fail", issue="usability")
            yield Form(simulation=True, analyst=analyst, week=week, release=release, answers=rows)


def scorecard(report):
    def rate(r):
        return "No observations" if not r["of"] else f'{r["n"]}/{r["of"]} ({r["percent"]}%)'
    lines = ["# Simulated pilot | Weekly scorecard", "",
             f"Release {report['release']}. Synthetic feedback only. Sponsor thresholds pending.",
             "", "| Week | Forms | Active analysts | Tasks passed | Incorrect citations | Skipped | Missing | Median seconds (n) |",
             "|---|---|---|---|---|---|---|---|"]
    for w in report["weeks"]:
        elapsed = f'{w["median_seconds"]} ({w["timed"]})' if w["timed"] else "No observations"
        lines.append(f'| {w["week"]} | {w["forms"]} | {rate(w["adoption"])} | {rate(w["success"])} | '
                     f'{rate(w["incorrect"])} | {w["skipped"]} | {w["missing"]} | {elapsed} |')
    lines += ["", "## Open issues", "", "| Priority | ID | Owner | Action |", "|---|---|---|---|"]
    for issue in report["issues"]:
        lines.append("| {priority} | {id} | {owner} | {action} |".format(**issue))
    if not report["issues"]:
        lines.append("| | No issues reported | | |")
    return "\n".join(lines) + "\n"


def build(walk, out, folder=None):
    if walk.get("simulation") is not True or [r["task"] for r in walk["tasks"]] != IDS:
        raise ValueError("Expect a completed simulated walkthrough")
    release = walk["release"]
    if folder is None:
        forms = list(demo(release))
    else:
        forms = [read_form(p) for p in sorted(folder.glob("*.json"))]
        if not forms:
            raise ValueError("No feedback files found")
    report = review(forms, release)
    out.mkdir(parents=True, exist_ok=False)
    if folder is None:
        (out / "samples").mkdir()
        for f in forms:
            (out / "samples" / f"{f.analyst}-w{f.week}.json").write_text(f.model_dump_json(indent=2))
    (out / "review.json").write_text(json.dumps(report, indent=2))
    (out / "scorecard.md").write_text(scorecard(report), encoding="utf-8")
    template = (HERE / "pilot_form.html").read_text(encoding="utf-8")
    config = json.dumps(dict(tasks=TASKS, roster=ROSTER, release=release, issues=list(ROUTES),
                             examples=walk["tasks"])).replace("<", chr(92)+"u003c")
    (out / "feedback.html").write_text(template.replace("/*CONFIG*/null", config), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("walk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--responses", type=Path)
    args = parser.parse_args()
    build(json.loads(args.walk.read_bytes()), args.output, args.responses)
