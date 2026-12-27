# Ask Zero to One · F07 release candidate

**Scope:** source integration on `feature/reanalysis`. Approval to merge is separate from authority to activate a release. Keep client deployment on hold.

## What changed since main

The branch moves the eight research analyses onto versioned SQL Server snapshots. It supplies four SEC panels, eight sandboxed recipes, per-answer lineage, a metered paired evaluation, isolated runtime packaging, recovery checks and a scripted [executive demo](FDE_CASE_STUDY.md). The chat host reads a pinned release without SQL credentials.

## Final review

### Standards

- Updated the evaluation inventory to 150 questions, documented the metering and runtime modules and made the mandatory spending limit explicit.
- Shared the packaged-runtime decision between configuration and approval checks.
- Required metering for release evaluations, matched the declared budget before dispatch and required complete authorization and accounting evidence for version 2 promotion.
- Moved the documented builder installation out of the guarded artifact tree. The SQL rebuild detects the conflict before starting kernels. Existing applied migrations are immutable, including historical trailing blank lines in migrations 2 and 3.

### Spec

- Numeric evidence now belongs to the current question, including its first attempt during revision. Follow-ups retain conversation context and must retrieve numerical evidence again.
- Sessions omit the recipe tool and instructions when panels are absent. The dispatch check remains in force.
- Tool dependency failures log the tool and exception class without including raw exception messages.

## Version manifest

| Component | Candidate |
|---|---|
| Source identity | Use the full Git commit containing this file and the CI run for that same commit |
| Review base | `52cda14341f934503b8a106a5ee10f20eabee687` |
| Research data | SQL Server schema 10, historical snapshot 4 |
| Release evidence | Lineage version 2, 150 paired questions, eight recipes |
| Private builder | Windows CPython 3.11.0, 139 pinned packages, lock Git blob `82d877805150d0b5476732039c4a92a168677a34` |
| Serving runtime | Windows CPython 3.11.0, 57 pinned packages, lock Git blob `29fe0decc48fa252aa62bc06e68a50106b74226e` |

## Validation and rollback

Use the [clean public check](README.md#run-the-public-checks), [private SQL and baseline checks](tools/STAGING.md), [locked installation and recovery procedure](tools/DEPLOYMENT.md) and [answer trace](ARCHITECTURE.md#5-replay-the-h3-answer). Keep private ledgers, trust digests and audit evidence outside Git. Never use a simulated approval for promotion.

For an integration regression revert the reviewed merge through Git review. Do not reverse applied migrations, delete source revisions or rewrite audit history. For a deployment incident stop access, preserve the log and restore the previous approved package under its matching interpreter and settings. Resume only after the destination approval check and authorized smoke tests pass.

## Outstanding live gates

The old P03 results describe an earlier code fingerprint. A new provider-backed run requires separate transfer and spending authorization. Resolve missing source ownership and retrieval evidence, approve the client environment, identity, retention, network and package controls, and verify rollback on the live host before opening access.
