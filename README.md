# Testing *Zero to One*

A claim-by-claim empirical test of Peter Thiel's *Zero to One* (published 16 September 2014). Each hypothesis takes one specific argument from the book, states what would count for and against it, and checks it against public data from before and after publication.

The full write-up, with figures and numbers, is in [`output/Zero_to_One_Findings.pdf`](output/Zero_to_One_Findings.pdf).

The project also includes an agentic retrieval assistant for exploring the evidence. [Run the public checks](#run-the-public-checks) or [review the research prerequisites](#reproduce-the-research).

For a five-minute walkthrough, download the [offline executive demo](executive-demo.html) and open it in a browser. The [FDE case study](FDE_CASE_STUDY.md) includes presenter notes, reproduction steps and the limits of the simulation.

## Findings

| # | Claim (chapter) | Verdict | In one line |
|---|---|---|---|
| H1 | Power law: a few winners produce most of the value (7) | Partly holds | Wealth creation is extremely concentrated and has become more so since the book. The rule that one holding outweighs all the others fits the best portfolios, not typical ones. |
| H2 | Competition destroys profits; monopolies capture value (3–4) | Partly holds | Firms that dominate their market earn higher margins, and the premium has grown. Industry-wide concentration brings no premium, and dominating a small market pays less. What pays is dominance at scale. |
| H3 | Durability and last-mover advantage (5) | Holds, with a twist | Dominant leaders keep their markets three times in four. The twist: in 2014 the market underpriced the tech giants' durability, since 11 years of cash flow repaid their whole 2014 price. |
| H4 | The companies Thiel named (3, 5, 6, 12, 13) | Mostly holds | Every firm he held up as a monopoly or definite planner beat the index, and his warnings about airlines and Groupon came true. His New York Times vs. Twitter point reversed. |
| H5 | Indefinite optimism produces companies without plans (2, 6, 13) | Holds | Money-losing IPOs reached their highest sustained share on record, followed by a SPAC wave. Such firms rarely became profitable. In cleantech, the technology won while its investors trailed the market. |
| H6 | Stagnation: progress in bits, not atoms (1, conclusion) | Mostly holds | The split between bits and atoms is stark and has continued. Productivity growth has not returned to its 1948–73 pace. The pickup since 2022 is too early to call a takeoff. |
| H7 | Sales matters as much as product (2, 11) | Holds, with a caveat | Tech firms spend more on selling than on building, and sales spending is followed by faster growth than R&D is. Investors still pay more for R&D. |
| H8 | Computers complement humans (12) | Mostly holds | Since 2014 productivity, pay and employment all rose, and computer-heavy jobs grew fastest. Routine clerical work was replaced. So far AI exposure shows no job loss. |

## Notebooks and data

| Notebook (in `notebooks/`) | Claim | Data |
|---|---|---|
| `01_H1_power_law` | Power law | SEC XBRL public float and total assets; Y Combinator directory |
| `02_H2_competition_profits` | Competition destroys profits | Census Economic Census and ASM; SEC XBRL financials and SIC codes |
| `03_H3_durability` | Durability and last-mover advantage | SEC XBRL financials, cash flows and public float |
| `04_H4_named_companies` | Thiel's named companies since publication | Yahoo Finance; `reference/delisted_prices.csv`; deal terms from SEC filings |
| `05_H5_indefinite_optimism` | Indefinite optimism | Ritter IPO statistics (`reference/ritter_*.csv`); SEC XBRL; Our World in Data; Yahoo Finance |
| `06_H6_stagnation` | Stagnation | FRED (BLS productivity and CPI components, BEA investment, Penn World Table, World Bank) |
| `07_H7_sales_vs_product` | Sales vs. product | SEC XBRL sales-and-marketing, R&D, revenue, public float |
| `08_H8_computers_complement` | Computers complement humans | FRED; BLS OEWS occupational employment and wages; O\*NET work activities; AI Occupational Exposure (AIOE) |

## Run the public checks

Use Python 3.11, uv and PowerShell 7 from a fresh clone. Keep the checkout and its parent directories free of private `.env` files. Installation needs access to a package registry or a populated cache. The tests use fixtures and require neither SQL Server nor provider accounts.

```powershell
uv venv --python 3.11 .venv
uv pip install -r requirements-rag.txt
uv pip check
.\.venv\Scripts\python.exe -m rag --help
.\.venv\Scripts\python.exe tools/fixture_ci.py --junitxml=fixture-results.xml
```

Expect a zero exit code and a local JUnit report. The [fixture launcher](tools/fixture_ci.py) clears provider credentials and private test switches and limits Python socket connections to loopback. SQL integration, retained input, private panel and live provider tests can skip. Inspect the skip reasons before interpreting coverage.

[CI](.github/workflows/ci.yml) runs the public suite for pushes to `main` and `feature/**` and for pull requests. Open a pull request against `main` and review the checks on the submitted commit. Keep private evidence off hosted runners.

## Reproduce the research

| Task | Available in Git | Additional requirements |
|---|---|---|
| Review the findings | Eight [notebooks](notebooks/), [reference series](reference/), [published outputs](output/) and [analyst notes](sources/README.md) | None |
| Rebuild H1–H8, panels and report | [Analysis modules](research_analysis/README.md), [database setup and migrations](research_data/README.md) | Local Windows SQL Server, Windows authentication, ODBC Driver 17 and a populated sealed snapshot |
| Verify parity and recovery | [Private staging procedure](tools/STAGING.md) | Retained replay archive and checksum, comparison inventory, baseline frames and traces, and access to disposable test catalogs |
| Evaluate or serve the assistant | [Release guide](rag/LINEAGE.md) and [staging checks](tools/LOCAL_STAGING.md) | Verified build, private release and trust files, approved provider access and spending limits |

Schema installation alone produces no research observations. Use the private builder environment and the snapshot 4 procedure in the staging guide for historical reproduction. The isolated rebuild runs all eight notebooks, panel exports and the report. Compare against the retained baseline before capturing lineage. Avoid running notebooks in place over published outputs. Keep raw downloads, credentials, private design documents, reports from evaluations and recovery packages outside Git.

## Ask Zero to One

Follow the [architecture diagrams and worked answer replay](ARCHITECTURE.md) to trace a result from SQL Server through the assistant to its supporting evidence.

For private staging, use the [locked installation, recovery and security guide](tools/DEPLOYMENT.md). The offline drill exercises restoration and audit replay without activating a client deployment.

The assistant searches an indexed release of the analyst’s notes and research findings. The book is excluded. Claude handles reasoning and OpenAI provides embeddings. Chat reads release artifacts without SQL credentials. Eight parameterized recipes for H1, H2, H3 and H7 run in an isolated process over cleaned SEC panels. Answers distinguish new analyses from published findings.

### Evaluation and release controls

Ingestion, retrieval, evaluation and chat can incur charges. Obtain transfer and spending approval before using providers. The following templates describe the paired evaluation and its offline audit. Replace the placeholders with the same candidate ID and independently approved dollar ceiling. Use the active private builder environment and replace `build` if the build directory was overridden.

```text
python -m rag eval --release <id> --baseline --max-cost <approved-usd>
python -I tools/audit_full.py build --release <id> --limit-usd <approved-usd>
```

The evaluation allowance covers the baseline, agent and query embeddings for one invocation. Budget separately for indexing and retries. Keep each `usage-<uuid>.jsonl` in `build/eval/<id>/` with its sealed report and run-specific freeze. The [audit guide](tools/LOCAL_STAGING.md) also covers historical `usage-full.jsonl` runs. Never merge attempts.

Promotion requires current evaluation evidence. Evaluated packaging also requires verified source ownership and freshness. Missing evidence blocks clearance. A simulated pilot grants no client access.
