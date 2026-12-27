"""Render the review dictionary from the Stage 2.2 DDL."""
import re
from pathlib import Path

HERE = Path(__file__).parent
SQL = (HERE.parent / "sql/migrations/0002_research_schema.sql").read_text(encoding="utf8")


def render():
    out = [
        "# Research data dictionary",
        "",
        "Each heading identifies a proposed SQL Server table and its row grain. The SQL clauses below each field list specify keys, uniqueness, checks and indexes. Every primary and unique key also provides an index.",
        "",
        "## Shared field meanings",
        "",
        "| Field | Meaning |",
        "|---|---|",
        "| run_id | One acquisition attempt, including retries |",
        "| input_id, requested_id | Registered logical input and the input a notebook asked for |",
        "| asset_id, parse_id | Content version and a specific interpretation of its bytes |",
        "| snapshot_id, parent_id | Selected input set and preceding version |",
        "| build_id | One execution using the specified inputs, code and dependencies |",
        "| row_no | One-based source or output position, retained for stable order |",
        "| *_hash, request_key | SHA-256 digest in 32 binary bytes. Request keys exclude credentials |",
        "| *_utc | UTC timestamp, millisecond precision |",
        "| *_token | Provider text before conversion. Preserve missing markers |",
        "| cik, sic | SEC issuer identifier and industry code. Pad CIK to ten digits for display |",
        "| soc, soc2010, soc2018 | Occupational codes with punctuation and leading zeroes preserved |",
        "| amount, score | Value in source units. Store percentages as published, recording scale in measure metadata |",
        "| sm, rd, op_income | Selling and marketing expense, research and development expense, operating income in USD |",
        "| float_usd, revenue, net_income, assets | Panel values in dollars, in the same binary64 form as the retained computations |",
        "",
    ]
    for grain, name, body in re.findall(r"-- ([^\n]+)\nCREATE TABLE ([\w.]+) \(\n(.*?)\n\);", SQL, re.S):
        out.extend([f"## {name}", "", grain, "", "| Column | SQL type | Required | Definition |", "|---|---|---|---|"])
        keys = []
        for line in body.splitlines():
            line = line.strip().rstrip(",")
            if line.startswith(("CHECK", "FOREIGN", "PRIMARY", "UNIQUE", "(")):
                keys.append(line)
                continue
            col, typ, tail = line.split(" ", 2)
            required = "Yes" if "NOT NULL" in tail or "PRIMARY KEY" in tail else "No"
            detail = re.sub(r"^(NOT NULL|NULL) *", "", tail)
            out.append(f"| {col} | {typ} | {required} | {detail} |")
        keys.extend(re.findall(r"CREATE (?:UNIQUE )?INDEX \w+ ON "+re.escape(name)+r"\(.*?;", SQL))
        if keys:
            out.extend(["", "~~~sql", *keys, "~~~"])
        out.append("")
    out.extend(["## research.economic_indicator", "",
                "One observation per selected request and date from a sealed snapshot. The view exposes the requested logical name and actual provider and series together. Always filter by snapshot_id and requested_id.", "",
                "~~~sql", SQL.split("EXEC(N'CREATE VIEW ")[1].split("');")[0].replace("research.economic_indicator AS","CREATE VIEW research.economic_indicator AS"), "~~~",""])
    return "\n".join(out)


if __name__ == "__main__":
    (HERE / "dictionary.md").write_text(render(), encoding="utf8")
