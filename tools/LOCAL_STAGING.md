# P02 and P03 local rehearsal

Use a reviewed checkout and a private, disposable working directory on Windows.
The fixture server binds to loopback. The synthetic identity adapter is test code.
It never authenticates real SSO tokens. Leave client sign-in and external traffic
disabled. Never supply real credentials, production directories or production
trust stores to these commands.

## Prepare and freeze

Follow STAGING.md to install the pinned runtime and obtain the reviewed I03 archive
and independent SHA-256. Use the same Python version for all copies. Define $runtime,
$archive and $hash first. Use PowerShell 7.3 or later and stop on any failure.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$base = 'build/local-drill'
New-Item -ItemType Directory $base -ErrorAction Stop
New-Item -ItemType File "$base/.env"
foreach ($copy in 'stage','serve','recovery') {
    & $runtime -I tools/package_runtime.py restore $archive $hash "$base/$copy"
}
& $runtime -I tools/stage_eval.py freeze "$base/stage" "$base/p03"
```

Use separate copies for evaluation, serving and recovery. Worker caches are
writable. Release files stay read-only. Check freeze.json and questions.json
against the intended release, snapshot, environment, harness, code and question
digest. Retain a separate record of the owner's review before any live run.

## P02 checks

```powershell
& $runtime -I tools/offline_acceptance.py "$base/serve" "$base/durable"
& $runtime -I tools/offline_acceptance.py "$base/recovery" "$base/durable" --replay
& $runtime -I tools/stage_smoke.py "$base/serve" "$base/p03" "$base/http"
```

The first two commands write a pointer in each throwaway copy, use the same
external audit directory, verify five answers and reject altered evidence or
cross-user resume. The smoke command injects a simulated provider outage,
checks the client receives a sanitized error and verifies recovery through the
same server. The diagnostic appears in the private server log. It tests analyst
access, operator exclusion, cross-user isolation, session expiry, role revocation
and shutdown with synthetic group claims. Keep the local server off after the drill.

From a separate SQL-enabled operator session, use the approved backup and the
recovery procedure in research_data/README.md. Restore to an unused database
with new data and log paths. Never use REPLACE. Check DBCC CHECKDB, migration
version and the sealed history fingerprint before removing the disposable database.
Collect this read-only health summary from the research catalog as health.txt
inside $base, in UTF-8, whitespace-separated with one row per group.

```sql
SELECT snapshot_id, quality_status, freshness, COUNT(*) AS datasets,
       SUM(CASE WHEN last_attempt_state='failed' THEN 1 ELSE 0 END) AS failed
FROM research.data_health
GROUP BY snapshot_id, quality_status, freshness
OPTION (MAXDOP 1);
```

## P03 negative promotion rehearsal

```powershell
& $runtime -I tools/stage_eval.py evaluate "$base/stage" "$base/p03"
& $runtime -I tools/stage_eval.py verify "$base/stage" "$base/p03"
& $runtime -I tools/stage_ops.py $base $archive $hash
```

The simulator quotes one retrieved line using lexical overlap. B0 receives
the baseline corpus. B1 calls get_claim or find_data through the agent. The
scorer resolves the ten recipe expectations using sandboxed workers. The
simulator does not synthesize multi-tool answers. Never interpret its scores,
latency, zero token usage or zero spend as live provider measurements.
Verification succeeds only when both paths complete and the gate refuses the
simulation. No approval seal is written. A successful command means the expected
negative decision was observed. Store reports privately with the original archive.

## Operator responses

| Signal | Response |
|---|---|
| Unknown or stale age | Inspect research.data_health and obtain the data owner's refresh policy. Request a controlled refresh and repeat validation. |
| Failed load | Keep the last sealed snapshot. Investigate the failed ingest run and recheck counts and revisions before approval. |
| Promotion blocked | Preserve the failed report. Keep pilot access closed until an approved matching release exists. |
| Latency or worker overload | Check concurrent work, deadlines and queueing. Throttle new requests and retest before raising limits. |
| Spending warning | Suspend paid requests and confirm remaining budget with the platform owner. |
| Audit damage | Disable access, preserve original records and restore a verified copy. Recheck hashes and replay before reopening. |
| Provider outage | Return an error without an unverified answer. Resume only after a successful authenticated probe. |

The operations report distinguishes injected faults from observations. These are
one-shot checks. Live paging, real identity verification and external escalation
require client configuration. For rollback, restore matching code and release
from the approved archive into a new location, verify the digest and replay the
durable audit. Without a previously approved pair, leave access disabled.

## Live handoff

Before promotion obtain P01 owner decisions, an approved production index,
question-set sign-off and budget. Freeze again if the system changes. Run the
normal complete provider-backed evaluation with the baseline enabled. Inspect
every blocking gate and the matched report seal before promotion. Repeat the
authenticated smoke on that version. Never use the simulation report or a local
evaluation override to enroll a pilot.

## Reviewing the full P03 run offline

From the repository root in the evaluated Python environment, run
`python -I tools/audit_full.py build/p03full --limit-usd 40`. Use the private workspace with
the original freeze.json, release, trusted seals and eval directory. This
review supports the historical snapshot 4 and usage-full.jsonl. For a new CLI
run pass `--release <id>` and the approved `--limit-usd` to select its sealed
run freeze and uniquely named ledger. For the separately authorized $30 run use
`python -I tools/audit_full.py build/p03final --limit-usd 30`. Supply the
approved ceiling independently of the recorded usage.
It reads no API credentials and makes no provider calls.

The review checks the report seal, candidate and system fingerprints, question
definitions, paired answer coverage and settled spending. It recomputes
aggregate metrics and the gate decision from the saved item scores. The seal
covers the report. It does not authenticate the raw answer text, and this
review does not re-grade prose. Keep the original evidence access restricted.

A valid run can still fail quality checks. Exit 1 with a JSON summary means
promotion is blocked. An exception means evidence could not be verified.
Exit 0 confirms eligibility only. Promotion and authenticated smoke testing
remain separate steps. Never combine runs or edit a report to clear a gate.

After a passing audit and promotion of the matching release in the isolated
staging workspace, use the evaluated Python environment to run
`python -I tools/stage_smoke.py . build/p03final build/p03final/smoke --evaluated`.
Use a new smoke output directory for each attempt. This checks CURRENT,
the real promotion gate and the authenticated loopback application with
synthetic users and scripted provider responses. It does not deploy to a
client, enable pilot access or make additional paid requests.

### Transporting evaluated releases

Run `python -I tools/source_readiness.py BUILD RID` on the SQL builder.
Use the build directory and release ID from the audit. A nonzero exit blocks
clearance. Resolve unknown owners and retrieval times with source stewards.
Import timestamps cannot establish retrieval dates.

After a passing metered evaluation on the current code and clearance, run
`python -I tools/package_runtime.py pack BUILD RID ARCHIVE --evaluated --limit-usd USD`.
Supply the independently approved ceiling for that run. Keep the reported
SHA-256 digest in a trusted channel separate from the archive. Protect the
archive as private evidence. Without `--evaluated` the archive is for recovery.

On the SQL-free host use the same Python patch version and locked runtime
dependencies. Run `python -I tools/package_runtime.py restore ARCHIVE SHA256 TARGET`
with the trusted digest and a new directory. Protect the restored trust files
against application writes. Restore does not activate a release. Verify the
release and evaluation before activation. Changes to runtime files, dependencies,
model settings or expired source clearance require renewed verification.
Earlier reports lacking a runtime digest require a fresh evaluation.
Client approval remains separate.
