"""P04 simulation integrity and failure routing."""
import pytest

from tools.pilot_closeout import reconcile
from tools.pilot_review import IDS, ROSTER, TASKS, demo, review

PIN = dict(release="r20261226-0123456789", digest="fixture", snapshot=4)


def sample():
    rows, records = [], {}
    for user in ROSTER:
        for task in TASKS:
            key = task["id"]
            rid = f"{len(rows):032x}"
            refs = [] if key == "refusal" else ["claim:H1"]
            rows.append(dict(record=rid, analyst=user, task=key, answer="fixture", sources=refs))
            records[rid] = dict(event="answer", user=user, release_id=PIN["release"],
                                release_digest=PIN["digest"], question=task["prompt"], answer="fixture",
                                ok=True, flagged=False, verification={"passed": True},
                                cited_sources=refs.copy(), duration_ms=100)
    return dict(PIN, tasks=rows, week=1, simulation=True), records


def test_verified_wave():
    walk, records = sample()
    forms, times = reconcile(walk, 1, PIN, records)
    assert len(forms) == len(ROSTER)
    assert all(times[key]["p95_ms"] == 100 for key in IDS)
    assert not review(forms, PIN["release"])["sponsor_approval"]


@pytest.mark.parametrize("case", ["missing", "duplicate", "reused", "release", "source", "wrong_user",
                                  "live", "week", "flagged", "digest", "surplus"])
def test_reject_bad_evidence(case):
    walk, records = sample()
    rows = walk["tasks"]
    first = records[rows[0]["record"]]
    if case == "missing":
        rows.pop()
    elif case == "duplicate":
        rows.append(rows[0])
    elif case == "reused":
        rows[1]["record"] = rows[0]["record"]
    elif case == "release":
        walk["release"] = "other"
    elif case == "source":
        rows[0]["sources"] = ["claim:H8"]
    elif case == "wrong_user":
        first["user"] = ROSTER[1]
    elif case == "live":
        walk["simulation"] = False
    elif case == "week":
        walk["week"] = 2
    elif case == "flagged":
        first["flagged"] = True
    elif case == "digest":
        first["release_digest"] = "other"
    else:
        records["surplus"] = first
    with pytest.raises(ValueError):
        reconcile(walk, 1, PIN, records)


def test_injected_feedback_stays_open():
    result = review(demo(PIN["release"]), PIN["release"])
    assert [(w["adoption"]["n"], w["missing"]) for w in result["weeks"]] == [(8, 11), (9, 5)]
    assert [(i["priority"], i["owner"]) for i in result["issues"]] == [
        ("P0", "Product"), ("P1", "Research"), ("P1", "Research"), ("P2", "Product")]
    assert all(i["status"] == "open" and not i["retest"] for i in result["issues"])
