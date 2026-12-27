# Windows installation, recovery and security review

Use this procedure on a trusted staging host with PowerShell 7.3+, CPython 3.11.0, uv and the reviewed checkout. Run from the repository root. The scripts do not authorize provider requests, production activation or client enrollment.

## 1. Create isolated environments

Choose unused paths. Keep the builder outside this checkout's `build/` directory. The SQL rebuild guard blocks reads from other artifact directories, including installed libraries. The installer refuses to overwrite a previous environment. Use the runtime steps alone on a SQL-free target. The target operator needs the reviewed tools and both lock files for comparison, but installs only runtime packages.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
python -I tools/install_locked.py builder .builder
python -I tools/install_locked.py runtime build/install-runtime
$builder = (Resolve-Path .builder/env/Scripts/python.exe).Path
$runtime = (Resolve-Path build/install-runtime/env/Scripts/python.exe).Path
& $builder -I tools/install_locked.py builder --verify
& $runtime -I tools/install_locked.py runtime --verify
```

Offline installation needs a populated uv cache. If registry access has been reviewed, add `--online` to the install command for a **new** path. The installer checks exact pins, the interpreter, the complete distribution inventory and dependency compatibility. The runtime lock is a subset of the builder lock. Keep SQL drivers and test tools out of the runtime environment. Run [public fixtures and the private build checks](STAGING.md) before packaging.

## 2. Package and recover

Set `$build` and `$rid` to a verified private build directory and its immutable release ID. The normal archive is for recovery. Do not copy a working tree, cache, audit directory or credentials.

```powershell
& $builder -I tools/package_runtime.py pack $build $rid build/recovery.zip
```

Keep the printed SHA-256 in a separate trusted channel. On the receiving host set `$archive` to the transferred archive and `$digest` to the independent value. Use an empty destination name on a protected volume. The following command requires an **unevaluated** archive.

```powershell
& $runtime -I tools/restore_check.py $archive $digest build/recovered --recovery-only
```

Expect an installation inventory followed by a release ID, snapshot, runtime fingerprint, `evaluated=false` and `activated=false`. Compare the release and snapshot to the change record. The digest authenticates the expected bytes only when its source is independently trusted. A failed check can leave a partial directory. Isolate it and start again at a new path.

For a disposable **offline-words-v1** drill archive from [private acceptance](STAGING.md), run the following with the test harness present. Never point it at a live deployment or a real user log.

```powershell
& $runtime -I tools/rehearse_runtime.py $archive $digest build/recovery-drill
```

This restores two disposable copies. It uses synthetic identities, loopback HTTP, deterministic search and scripted model replies. Five audited answers must replay with matching tool hashes after recovery. The second copy checks owner-only resume and rejects a damaged audit copy. Both copies get local drill pointers. The original durable audit must remain byte-identical.

## 3. Check approval on the destination

Follow the [evaluation and clearance procedure](LOCAL_STAGING.md) only after explicit approvals. The evaluated packaging path needs the matching metered report, independently approved limit, current runtime fingerprint and SQL clearance. Historical reports without a matching binding cannot be reused.

For an evaluated archive set the approved model and embedding configuration through the process environment. Set `RAG_AUDIT_DIR` to a restricted durable location separate from the application and build. Leave `RAG_BUILD_DIR` unset. Use the trusted digest for this exact archive. Omit the recovery switch.

```powershell
& $runtime -I tools/restore_check.py $archive $digest build/candidate
```

Require exit zero, the intended release and snapshot, `evaluated=true` and `activated=false`. The offline check verifies evidence without contacting a provider. It does not test provider credentials, bind a listener or switch traffic. A failed check means hold. A recovery-only pass cannot substitute for this check. A successful check still needs operator approval for activation.

## 4. Roll back

1. Stop new sessions, drain in-flight questions and preserve the current release ID, archive digest and audit head. Do not rewrite the log or SQL snapshot.
2. Restore the previous approved archive to a fresh directory with its matching locked interpreter and separately held digest. Repeat the destination approval check with the previous model settings. If clearance expired or the matching environment is unavailable, keep access closed.
3. Confirm the previous release ID, read-only trust and release mounts, separate writable audit location and approved host policy. Use the host's reviewed deployment switch only after approval. Reopen fresh sessions against the verified release. Never copy a pointer from another build or resume a session against different evidence.
4. Confirm audit continuity and perform the approved smoke checks before reopening access. Retain the failed deployment for review under the client's retention rules. The local drill exercises same-release recovery only. No live host switch is performed.

## 5. Security controls and remaining decisions

| Area | Implemented or checked locally | Still required for live use |
|---|---|---|
| Dependencies | Exact Windows locks, isolated environments and installed inventory checks | Approved artifact mirror, artifact hashes and current advisory review. Version pins alone cannot certify package provenance or vulnerability status. |
| Secrets | Packaged settings ignore dotenv files. Keys are excluded from settings representations. Question failure and revision errors record exception classes. | Inject short-lived credentials through the host secret service. Restrict service logs and treat sign-in links as secrets. User text and evidence may themselves contain sensitive content. |
| SQL access | Loader executes staging and publication procedures. Builder reads research views. The restored interpreter checks for SQL modules. | Assign separate identities and validate effective grants on the target. Never give chat a database identity. |
| Egress | Tests use loopback and sandbox probes. Packaged sessions reject provider URL and authentication overrides checked by the runtime. | Configure outbound network policy for approved provider endpoints, proxies and TLS. Confirm region, provider terms, retention and spend before enabling access. Application checks are not a host firewall. |
| Storage | Release evidence is restored read-only. The target checks path separation. Recovery checks audit continuity and ownership. | Enforce OS permissions, protected audit heads, backup access, retention, deletion and legal hold rules. Keep raw prompts, records, reports and package digests private. No automatic deletion is enabled. |
| Approval | A missing, mismatched or expired binding blocks packaged approval. Simulation keeps enrollment closed. | Named source owners, verified retrieval times, approved hosting and identity configuration, sponsor sign-off and a fresh qualifying evaluation. |

Use [pilot configuration review](PILOT.md) and the [operations guide](OPERATIONS.md) for handoff. Keep failed checks, simulated results and production evidence distinct.
