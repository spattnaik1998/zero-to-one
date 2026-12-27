# From a source observation to a cited answer

A reader can [reproduce the worked example](#5-replay-the-h3-answer) using the published files alone. The private checks additionally verify a recorded query and rebuild its result from SQL Server. These diagrams describe the repository implementation. Client configuration, source registers, prompts and audit logs stay private.

## 1. Import and select a research snapshot

```text
Latest sealed parent -> ingest.run -> retained files or enabled provider fetch
    |
    v
Acquire and validate bytes and parsed rows -> stage and check batches
    |                                                       |
    | invalid                                               | valid
    v                                                       v
Record failure, leave history intact              SQL Server: ZeroToOneResearch
                                                  ingest.source_input (request)
                                                  ingest.asset (actual bytes)
                                                  ingest.parsed_asset -> raw rows
                                                            |
                                                            v
                                 ingest.selection (requested ID -> parse ID)
                                                            |
                                   inherit unchanged inputs, seal snapshot
                                                            |
                                      separate approval -> research.active_snapshot
```

[Import](research_data/importer.py) and [refresh](research_data/refresh.py) run on the research host. The requested series can differ from the actual source when a fallback is used. Preserve both identities. [Revision handling](research_data/revisions.py) can reuse an unchanged selection. Corrections create new history. A sealed snapshot can be partial. Builders still check coverage.

The [SQL runbook](research_data/README.md) covers monitoring, permissions and activation. A reader pins an explicit snapshot or resolves the approved one at startup. Activation changes the default for future research reads. It does not rebuild an index or switch a chat session. Quality, known retrieval time and accountable ownership are separate checks.

## 2. Build and release

```text
PRIVATE RESEARCH HOST
SQL snapshot -> pinned readers -> H1-H8, four SEC panels, report
                  |                       |
                  +---- input traces -----+--> lineage.json
                                          |
Analyst notes + notebooks + results ------+--> claims, chunks, schema cards
                                               |                  |
                                  tables and summaries      embeddings + text
                                               |                  |
                                        analysis.duckdb     indexes.duckdb
                                               +--------+---------+
                                                        v
                                 candidate checks -> immutable release ID
                                                        |
                    paired B0/B1 evaluation + audit ----+
                                                        |
                      +---------------------------------+------------------+
                      v                                                    v
           reviewed local promotion                      source clearance + runtime binding
                  CURRENT                                              |
                                                        private archive + separate digest
===========================================================================
SQL-FREE HOST                                            verify digest -> restore
                                                        verify evidence before use
```

1. [SQL rebuild](tools/sql_rebuild.py) isolates the analytical jobs. [Lineage capture](tools/capture_lineage.py) ties input revisions and producing jobs to output hashes. A snapshot ID identifies data. A build ID also covers processing and outputs.
2. [RAG ingestion](rag/ingest/run.py) prepares the [analyst’s notes](sources/README.md), notebook evidence and structured findings. Index construction can send document text to OpenAI. The full book is excluded.
3. [Publication](rag/release.py) freezes the candidate. Opening a version 2 release checks the inventory, file hashes, trusted manifest digest and lineage. Publication alone does not change the serving pointer.
4. [Evaluation](rag/eval/run.py) compares the baseline and agent. [Independent audit](tools/audit_full.py) checks paired evidence and spending against an explicit limit. A changed build cannot inherit approval just because the answers look similar.
5. [Evaluated packaging](tools/package_runtime.py) also checks [SQL source readiness](tools/source_readiness.py). Transfer the archive digest independently. Restore carries no active pointer or provider credentials. [Runtime verification](rag/runtime.py) checks the bound release, report, files, pinned dependencies, model settings and expiry. An ordinary recovery archive lacks evaluated approval. See [staging](tools/LOCAL_STAGING.md) for operating steps.

## 3. Serve a question

```text
Authenticated chat -> conversation pinned to release -> verify pin
                                                           |
                                                           v
                                 +------------------> agent session <--> Anthropic
                                 |                         |
                                 |                    tool request
                                 |                         v
                         evidence + IDs <------------ tool dispatch
                                                           |
                                     +---------------------+-------------------+
                                     v                     v                   v
                               hybrid search         structured data     named recipe
                             indexes.duckdb          analysis.duckdb      SEC panels
                           query embedding via       read-only query     isolated worker
                                 OpenAI

Final response -> check citations and claims -> optional revision -> audit -> display
```

[Chat](rag/serve/chat.py) keeps existing conversations on their release. The packaged runtime rejects missing approval at startup and rechecks the pin per turn. A developer checkout can display an unevaluated warning. SQL Server and research-provider credentials stay on the research host. Live generation and query embeddings still require approved external access. Reasoning requests can include questions and tool evidence.

The [agent](rag/agent/orchestrator.py) can request multiple tools. [Dispatch](rag/tools/toolset.py) validates arguments and returns source IDs with the results. The branches above are alternatives. A direct table query needs no search embedding.

| Route | Operations | Evidence |
|---|---|---|
| Search | `search_notes`, `search_analysis`, `find_data` | [Filtered keyword and vector ranks](rag/retrieval.py) combined by reciprocal rank fusion |
| Inspect | `list_claims`, `get_claim`, `get_chapter`, `describe_table`, `get_figure` | Release registry, chapter map, schema cards or figures |
| Query | `query_table` | Bounded read-only DuckDB result with query ID, columns, rows and truncation status |
| Reanalyse | `run_analysis` | One of eight [recipes](rag/analysis/recipes.py) in a [sandbox](rag/analysis/sandbox.py). New estimates remain distinct from published verdicts |

## 4. Record and replay

```text
Answer -> verifier -> first attempt and optional correction -> audit append
                                                              |       |
                                                          success   write failure
                                                              |       |
                                                           return   restore session,
                                                                    withhold answer

Record ID -> verify chain -> open recorded release -> compare identity
                                    |
                 citation -> recorded tool input -> replay fixed query
                                    |                        |
                              evidence map            compare result hash
                                    |
                 artifact -> producing job -> selected input revisions
                                    |
                      optional SQL comparison and recomputation
```

The [verifier](rag/agent/verifier.py) may request one correction after a completed attempt fails checks. A flagged response is not a verified result. [Auditing](rag/agent/audit.py) records failures and saves attempt metadata, tool arguments, result digests, citations and release identity. Protect the log and its head separately from public artifacts.

The [inspector](tools/inspect_lineage.py) checks chain continuity and release identity. [Evidence mapping](rag/lineage.py) links a note to a release file and a table to a producing job. A query ID identifies SQL text. The result hash checks the returned data. Neither alone proves the wording of an answer. Treat unresolved sources as gaps. The [SQL comparison](research_data/sql/inspect_lineage.sql) checks recorded parse IDs and source and normalized hashes against stored metadata. It does not download provider data.

## 5. Replay the H3 answer

**How many of the 2014 top 20 firms by public float were still in the top 20 in 2025?** The simulated pilot returned **8 of 20**. This is a fixed historical example. The comparison uses reported public float, with the research pipeline’s screening, scale corrections and successor mapping.

From the checkout root with Python 3.11, run the [offline check](tools/trace_h3.py).

```sh
python -I tools/trace_h3.py
```

It verifies the 2014 ranks, derives membership from 2025 ranks in the [published CSV](output/tables/h3c_top20_2014.csv), checks each flag and compares the [summary](output/h3_summary.json). Expect 8 survivors, a cohort of 20, `audit_verified=false` and `sql_matches=null`. The public files alone cannot verify a private record.

The recorded DuckDB call counts the surviving firms.

```sql
SELECT count(*) AS survivors FROM h3c_top20_2014 WHERE still_top20
```

For the corresponding simulated answer only, use the private builder environment. Set the PowerShell variables to the archived build directory, its separate audit directory and the matching record ID. Use a stable copy of the log and the original CSV bytes. Git line-ending conversion can change a file hash.

```powershell
python -I tools/trace_h3.py --build $build --audit $audit --record $record
python -I tools/trace_h3.py --build $build --audit $audit --record $record --sql
```

The first command checks the answer, citation, result digest and CSV hash against the archived release. It executes only the fixed query above. The second additionally checks SQL lineage and replays [public float preparation](thiel_common.py) and [H3 survival](research_analysis/hypotheses/h3_durability.py) with a fresh [SEC reader](research_data/sec_reader.py). It compares all 20 rows including firm names, ranks and flags.

| Observed on snapshot 4 | Meaning |
|---|---|
| 229 matching selections | Inputs recorded for the whole H3 job |
| 76 selections read | Inputs accessed while rebuilding this cohort |
| 8 surviving firms | Firms ranked at most 20 in both years |

Job links describe what a job read. They do not establish which individual source row caused a result. Replaying evidence uses no model calls and grants no new evaluation or deployment approval. For other questions use the [general lineage guide](rag/LINEAGE.md).
