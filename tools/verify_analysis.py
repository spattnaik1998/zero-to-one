"""Compare selected cell-level data and all SQL dependencies from two isolated builds."""
import argparse
import json
from pathlib import Path

# DataFrames and Series consumed by later notebook steps. Cell positions are
# stable because the original narrative and executable cell order are retained.
CHECKS = {
    1: {3: "panel fixes", 5: "dist", 11: "a b d_surv top wc", 15: "sim", 19: "yc out", 23: "ts by"},
    2: {3: "m", 4: "xs cs", 6: "fd fdr", 10: "fin", 12: "reg", 14: "fin", 16: "cmpm"},
    3: {1: "fin", 3: "fin pers rev", 6: "fin lp by dom", 9: "rank surv t20", 12: "pb"},
    4: {3: "REF spy", 5: "spy_tr", 7: "score alt gs"},
    5: {1: "t9 t15 t16", 3: "era", 8: "c", 9: "by_year out out_all", 12: "ct solar"},
    6: {3: "prod recent g_lp g_tfp g_lp_ex", 6: "bva grp_avg", 9: "shares", 11: "le dec"},
    7: {1: "d both", 3: "med sw_big by_sector", 6: "both gr", 8: "eff_y both", 10: "vr"},
    8: {3: "agg levels", 6: "P both o14 o22 oE", 7: "ok q_comp q_auto q_pay q_rep",
        8: "reg R", 9: "movers", 13: "q_pre q_post"},
}


def compare(before, after):
    if before.resolve() == after.resolve():
        raise ValueError("Supply separate builds")
    counts = {}
    errors = []
    for h, cells in CHECKS.items():
        source, = before.glob(f"{h:02}_*.frames.json")
        old, new = [json.loads((root / source.name).read_bytes()) for root in (before, after)]
        count = 0
        for cell, names in cells.items():
            for name in names.split():
                expected = old[str(cell)].get(name)
                if not expected or expected != new[str(cell)].get(name):
                    errors.append(f"H{h} cell {cell} {name}")
                count += 1
        counts[f"H{h}"] = count
    traces = list(before.glob("*.trace.json"))
    if len(traces) != 10:
        raise ValueError("Incomplete source traces")
    for trace in traces:
        expected = json.loads(trace.read_bytes())
        if expected["violations"] or expected != json.loads((after / trace.name).read_bytes()):
            errors.append(trace.name)
    if errors:
        raise ValueError("Changed or missing evidence " + ", ".join(errors))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.before, args.after), indent=2))
