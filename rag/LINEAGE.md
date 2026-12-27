# Research release lineage

For a concrete example, [replay the H3 cohort answer](../ARCHITECTURE.md#5-replay-the-h3-answer) from published ranks, then optionally check the private audit and SQL snapshot.

## Inspect an answer

Use the project environment at the repository root. The inspector verifies the release, audit chain and recorded release identity. It returns the cited evidence IDs, artifact hashes, producing modules and the selected input revisions. It does not open a SQL connection.

```powershell
python tools/inspect_lineage.py
python tools/inspect_lineage.py --release <release-id>
python tools/inspect_lineage.py --record <audit-record-id>
python tools/inspect_lineage.py --release <release-id> --sql build/h6.sql --job H6 --artifact tables/h6a_productivity_growth.csv
```

Open the generated query in SSMS against ZeroToOneResearch. Its first result describes the snapshot and its current activation. The second compares requested IDs, parse IDs, normalized hashes and actual source hashes. Omit the job and artifact switches to inspect the whole release. Keep generated files private. The query embeds portable release metadata and requires no SQL Server file access, permanent tables or extra grants.

A job link means that a notebook or panel builder read that partition. It does not imply every row affected the answer. Lookup tables and panel exports retain their original order. Reports reference the contributing hypotheses. Registry verdicts cite the claims registry. Analyst notes and notebook text cite release files. Unresolvable evidence is explicitly labelled. The audit also keeps the tool arguments, citations and result digest for each attempt. Use the source ID to locate the relevant result.

## Build and qualify a candidate

1. Follow the [analytical regression procedure](../research_analysis/README.md). Keep the verified working directory with its raw traces, source copies, validation.json and outputs. Use the approved snapshot. In PowerShell set $work to that directory.
2. Run the following commands from a clean builder checkout. Keep production and test RAG_BUILD_DIR paths separate.

```powershell
python tools/capture_lineage.py $work
python -m rag ingest --research-build $work
python -m rag release --check --research-build $work
python -m rag release --research-build $work
```

Capture verifies raw asset hashes and replays the panel exports against the approved SQL snapshot. The build ID covers the sealed selection, source and normalized digests, parser versions, code, dependency versions, seeds, traces and artifact inventory. Capture records the current checkout revision and actual source hashes. Check the Git dirty flag separately. Model settings and source inventory live in the manifest. The evaluation binds the release identity, model, effort, provider, evaluated code, dependency environment and golden set.

Ingestion, retrieval checks and full evaluation can incur external API charges. Estimate costs and confirm data-sharing permissions and available budget first. Evaluate a qualifying candidate with the full baseline and use the promotion command only after review.

```powershell
python -m rag eval --release <release-id> --baseline --max-cost <approved-usd>
python -I tools/audit_full.py build --release <release-id> --limit-usd <approved-usd>
python -m rag release --promote <release-id>
```

Version 2 rejects skipped, stale, incomplete or mismatched evaluation evidence. An explicit expires_utc is honored when present. A complete report and the associated evaluation digest must be restored together. A model or dependency change requires a new evaluation. Use the previous approved ID for rollback under its matching configuration and checkout.

## Evaluation spending and recovery

The evaluation CLI shares one allowance across B1, B0 and query embeddings. Set
`--max-cost` to the approved USD amount for this invocation. Building indexes,
retrieval checks and subsequent invocations have separate costs. Verify the rate
assumptions in eval/meter.py before enabling a paid run. The meter assumes the
pinned models, standard pricing and five-minute cache writes. It estimates input
from serialized bytes plus headroom and reserves maximum output. This can stop a
run early. It is an application estimate, not a provider billing guarantee.

Each attempt is reserved before dispatch. The SDK has no automatic retries in
this path. One explicit rate-limit retry gets its own reservation. Ambiguous
failures stop new requests and retain the outstanding amount. Parallel workers
wait when a previous request could release enough capacity. The report's top-level
spent_usd includes confirmed usage even for interrupted answers. Per-answer
statistics alone cannot reconcile a bill.

Use these offline commands to inspect a ledger or verify the retained preliminary trial.

```powershell
python -m rag.eval.meter build/eval/<release-id>/usage-<id>.jsonl
python -I tools/audit_trial.py build/p03 build/p02/p03/freeze.json
```

The ledger records amounts and request numbers without prompts, credentials or
answers. Preserve it if a process exits before reporting. Treat pending IDs as
potentially billed. Reconcile them with provider usage before authorizing a retry.
Each invocation starts a new ledger. Deduct earlier costs and outstanding holds
from any shared authorization first. Never combine partial runs for promotion.

## Storage and recovery

Keep releases, trusted, eval and the audit directory in protected backups. Preserve the Git revision, SQL recovery package and research build as well. Store the trusted directory separately from writable candidate files and restrict its write permissions to release operators. Its manifest and evaluation digests detect changes within the release tree. They cannot protect against an actor who can replace both the release and the external trust records. Avoid distributing raw SQL payloads or provider credentials.

Version 1 remains readable through its original file inventory and content digest. Missing historical SQL evidence stays unavailable. Use the original manifest Git revision and matching dependencies to replay historical logic. Never rewrite a prior release to invent lineage.

A conversation pins its release. New sessions see CURRENT. Existing sessions keep their own toolset and recipe cache. After restart an authenticated POST to /api/conversations?resume=<audit-record-id> reopens the original release and restores verified question and answer text into a new conversation for the same user. Raw model blocks, charts and tool caches are not restored. Tools must be rerun for fresh evidence. Missing releases and damaged audit histories fail closed.

## Offline acceptance drill

Use a dedicated private directory containing research/ from the verified builder and candidates/ populated with notes, notebook, registry and table outputs. Do not copy the published index into the new release. The offline drill builds a separate word-based retrieval index and exercises the actual tools, sandbox, verifier and audit log with scripted replies for the snapshot 4 examples.

```powershell
python tools/verify_lineage.py build/i02 --sql-check
python tools/inspect_lineage.py --build build/i02 --record <audit-record-id>
```

The drill writes only under the supplied directory. It does not establish production model quality or permit promotion. To repeat on the same immutable release, add --existing <release-id>.
