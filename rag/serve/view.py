"""An answer as the page shows it. Built only from an answer that has been checked and logged.

Only what is shown goes to the browser: no tool inputs, no first draft, no local paths.
"""
from __future__ import annotations

from ..agent.verifier import Evidence

EXCERPTS, EXCERPT_CHARS = 4, 1500
CHECKS = {
    "numbers": "A number isn't backed by the results",
    "verdicts": "A verdict doesn't match the analysis",
    "untested": "An untested chapter isn't called untested",
    "citations": "A statement has no supporting citation",
    "voices": "The analyst's or Thiel's words aren't labelled",
    "format": "Raw data appears in the text",
    "advice": "Part of it reads as investment advice",
    "incomplete": "The answer didn't finish",
}


def evidence_notes(calls):
    """Describe gaps without sending raw tool errors or inputs to the browser."""
    notes = []
    for call in calls:
        if call.name == "run_analysis" and not call.ok:
            notes.append("A requested analysis could not run. Check the supported recipe and filters.")
        elif call.name in {"search_notes", "search_analysis", "find_data"}:
            if not call.ok:
                notes.append("An evidence search failed. Try the lookup again.")
            elif not call.result.get("results"):
                notes.append("A search found no matching evidence. Try broader terms or fewer filters.")
    return list(dict.fromkeys(notes))


def answer_view(checked, record: dict, session) -> dict:
    answer = checked.answer
    voices = Evidence.from_calls(session.calls_history).sources
    sources: dict[str, dict] = {}
    for c in answer.citations:
        source = sources.setdefault(c.source_id, {
            "n": len(sources) + 1, "id": c.source_id, "title": c.title or c.source_id,
            "voice": voices.get(c.source_id, "unknown"), "excerpts": []})
        excerpt = (c.cited_text or "").strip()[:EXCERPT_CHARS]
        if excerpt and excerpt not in source["excerpts"] and len(source["excerpts"]) < EXCERPTS:
            source["excerpts"].append(excerpt)

    segments = [{"text": s["text"],
                 "refs": list(dict.fromkeys(sources[x]["n"] for x in s["sources"] if x in sources))}
                for s in answer.segments]
    if segments:
        segments[0]["text"] = segments[0]["text"].lstrip()
        segments[-1]["text"] = segments[-1]["text"].rstrip()

    known = session.toolset.figures
    names = [t.input.get("name") for t in checked.all_tool_calls if t.ok and t.name == "get_figure"]
    names += [s.removeprefix("figure:") for s in sources if s.startswith("figure:")]
    figures = [{"name": n, "path": f"figures/{n}.png", "caption": known[n]["caption"]}
               for n in dict.fromkeys(names) if n in known]
    # a chart from a new analysis this answer ran (a revision may keep the first attempt's run)
    runs = {}
    for t in checked.all_tool_calls:
        item = t.result["results"][0] if t.ok and t.name == "run_analysis" and t.result else None
        if item and item.get("chart"):
            runs[item["chart"]] = {"name": item["chart"].removeprefix("runs/").removesuffix(".png"), "path": item["chart"],
                                   "caption": f"New analysis, computed on request: {item.get('chart_title') or item['title']}. "
                                              "Not part of the published analysis."}
    figures += list(runs.values())

    notice = None
    if answer.refused:
        notice = "The model declined to answer this question. Try rewording it."
    elif not answer.ok:
        notice = "The answer was cut off before it finished, so don't rely on it. Try a narrower question."
    elif not answer.text.strip():
        notice = "The answer came back empty. Ask again."

    return {
        "snapshot_id": session.toolset.release.manifest.get("snapshot_id"),
        "evidence_notes": evidence_notes(checked.all_tool_calls),
        "segments": segments, "sources": list(sources.values()), "figures": figures, "notice": notice,
        "flagged": checked.flagged, "revised": checked.revised,
        "failed_checks": [{"check": CHECKS.get(x.rule, x.rule), "detail": x.detail}
                          for x in checked.verification.errors],
        "record_id": record["record_id"], "release_id": answer.release_id,
        "seconds": round(record["duration_ms"] / 1000, 1),
    }
