# I03 validation and recovery

For automated environment creation and recovery, follow the [deployment guide](DEPLOYMENT.md). The manual drill below uses disposable copies. A recovery pass alone cannot authorize serving.

## 1. Public fixtures

On a clean checkout with Python 3.11, install requirements-rag.txt, then run
`python tools/fixture_ci.py --junitxml=fixture-results.xml`. The launcher removes provider
credentials and private test switches and limits Python socket connections to loopback.
Keep secrets, private artifacts and SQL access off the hosted runner. Dependency
installation needs registry access or a wheelhouse. Use runner network policy for
process-wide egress control. Run private checks only on reviewed commits.

## 2. Clean private builder

Use a new checkout on a trusted Windows host with Python 3.11.0, SQL Server Windows
authentication, the local ODBC driver and no inherited dotenv. Provision the sealed
replay zip and its checksum under build/step1, docs/retention-comparison.csv and a
separate validated notebook frame and trace directory. Keep them outside Git.
The commands below assume uv and PowerShell. Stop on any nonzero native exit code.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true  # PowerShell 7.3+
uv venv --python 3.11.0 .builder
uv pip sync --python .builder/Scripts/python.exe requirements/private-win-py311.lock
uv pip check --python .builder/Scripts/python.exe
$builder = (Resolve-Path .builder/Scripts/python.exe).Path
$env:PATH = (Resolve-Path .builder/Scripts).Path + ';' + $env:PATH
& $builder -m research_data.database verify
$env:THIEL_SQL_TESTS = '1'
$env:THIEL_INGEST_TESTS = '1'
& $builder -m pytest -q tests/test_database.py tests/test_ingestion.py tests/test_operations.py tests/test_monitoring.py tests/test_refresh.py tests/test_schema_design.py
& $builder tools/sql_rebuild.py 4 --kernels | Tee-Object rebuild.log
$work = Get-Content rebuild.log -First 1
```

The database tests require permission to create and remove disposable test catalogs.
Each of the ten jobs must return zero. Keep the runner logs private.

## 3. Independent comparisons

Set $baseline to the retained frame and trace directory. Use fresh paths on retries.
The acceptance command compares the cell values, input traces, sealed artifacts and
published baseline before capturing lineage. It checks SQL links and numerical
answers against a separate offline index. Preserve build/drill/acceptance.json.

```powershell
$env:THIEL_TEST_PANELS = "$work/output/panels"
& $builder -m pytest -q tests/test_analysis.py::test_sql_panel_recipe_in_sandbox
& $builder tools/private_acceptance.py $work $baseline 4 build/drill
$rid = (Get-Content build/drill/acceptance.json -Raw | ConvertFrom-Json).release
```

## 4. Package and verify

```powershell
$hash = & $builder tools/package_runtime.py pack build/drill $rid build/runtime.zip
```

Keep the digest on a separate trusted channel. Transfer only via the approved
private staging process. The archive includes source, static assets, a dependency
lock, a verified release and its trust anchor. It contains private data. It has no
active pointer, API credentials, audit history or SQL driver. Never promote a drill.
Install the reviewed runtime lock in a separate environment. Place the validation
scripts and test helpers outside the extracted application.

## 5. SQL-independent serving

Run on a host without SQL credentials or database drivers. Use disposable empty
destinations and an external durable audit path. Supply the trusted digest from step 4.

```powershell
uv venv --python 3.11.0 .runtime
$runtime = (Resolve-Path .runtime/Scripts/python.exe).Path
uv pip sync --python $runtime requirements/runtime-win-py311.lock
uv pip check --python $runtime
& $runtime -I tools/package_runtime.py restore build/runtime.zip $hash build/app
& $runtime -I tools/offline_acceptance.py build/app build/durable
```

The drill creates a pointer only inside its disposable copy. It exercises retrieval,
table queries, claims, sandboxed recalculations and authenticated HTTP chat with
scripted replies. It does not evaluate a live provider.

## 6. Recovery

```powershell
& $runtime -I tools/package_runtime.py restore build/runtime.zip $hash build/recovered
& $runtime -I tools/offline_acceptance.py build/recovered build/durable --replay
```

Require five verified records with matching release and tool hashes, owner-only
resume and rejection of the damaged audit copy. File read-only flags are a local
check. For deployment mount the release and trust anchor read-only, set RAG_AUDIT_DIR
to durable restricted storage, and retain the previous verified package for rollback.
Hosting, SSO, release approval and live evaluation remain separate deployment decisions.
