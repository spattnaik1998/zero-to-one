# P01 simulated pilot review

Run from the repository root with the dependencies in requirements-rag.txt.

```powershell
python tools/pilot.py tools/pilot.example.json
python -m pytest -q tests/test_pilot.py
```

The command reads one JSON file. It emits a review summary and a configuration digest.
An invalid input exits with code 2. A successful run validates the simulation only.
No configuration is loaded by the running server. The review cannot grant access,
make provider calls, authorize deployment or change a release. Keep real people,
tenant settings and decision records in restricted storage outside Git. Never add
secrets to this file. Example references, region labels, spending and retention
numbers are fictitious. They make no claim about a provider's terms.

## Independent checks

Use the test selector in each row with `python -m pytest tests/test_pilot.py -k SELECTOR`.

| Selector | Rehearsal | Owner decision before live use |
|---|---|---|
| provider | Separate chat and embedding destinations, models, region, retention and review references | Platform and research leads review data rights, transfer of questions, retrieved evidence and indexed text, processing regions, deletion terms and approved models |
| budget | Check projected evaluation and pilot spend independently, in integer US cents. Warn at 80% and reject projections above the example cap | Platform owner sets real caps and alert recipients. Enforce caps against actual metered usage before live calls |
| access | Require 10?20 distinct analyst subjects, separate operators and exact group membership. Reject conflicting groups and unlisted subjects | Product and operations owners approve roster, group mappings, removals and least privilege |
| operations | Validate session-independent targets, two-week pilot duration, audit retention, operator and escalation | Operations and sponsor agree latency, task success, citation errors, adoption and incident procedures |
| hosting | Derive a proposed OIDC callback from the HTTPS origin and separate read-only release and writable audit mounts | Operations confirms platform, tenant, secret reference, session policy and storage |
| review | Reject ambiguous input and live mode. Keep owner decisions pending even when all tests pass | Record each decision with owner, date, evidence and configuration digest |

## Handoff to P02

The example proposes OIDC authorization code flow with PKCE and container-style paths.
These are design assumptions. The example callback is not a registered route.
The mapping helper consumes previously verified claims under one issuer. Analysts
are intended to use chat and their own evidence. Operators manage service health
and recovery separately. Neither group acquires SQL, loader, builder or release
permissions through this mapping.

P02 must integrate the identity provider, verify claims and expiry, enforce access
on each request and exercise isolation, concurrent workers, spend alerts, durable
audit storage and rollback. Keep the existing loopback sign-in for local development.
Acknowledge operating targets separately from measured results. The example retains
the project median goals of 8 seconds for lookups and 25 seconds for multi-tool
questions. All other example thresholds require owner review.
