# Local SQL Server setup

The offline research package uses the current Windows identity on the default local instance. Install Microsoft ODBC Driver 17 for SQL Server and use the project virtual environment. No database login or research provider keys are needed in config. The operator needs database creation rights for provisioning and database administration rights for the first migration. The optional THIEL_SQL_SERVER environment variable must match COMPUTERNAME. Connections use local shared memory with encryption and local certificate trust. Do not reuse that trust setting for remote connections.

Run from the repository root in PowerShell. Confirm the local instance before provisioning.

~~~powershell
python -m pip install -r requirements-sql.txt
sqlcmd -S "lpc:$env:COMPUTERNAME" -d master -E -N -C -b -i research_data/sql/provision.sql
python -m research_data.database migrate
python -m research_data.database verify
~~~

The migration runner orders numbered scripts, takes a transaction-scoped lock and validates checksums. Migration files are UTF-8, with normalized LF newlines and no GO separators. Never edit an applied script. Add a new version for a corrective change. A failed migration rolls back the batch. Database creation is separate and leaves the catalog available for inspection.

The loader and builder roles can read migration metadata. No user is automatically assigned. Use separate non-administrator identities when configuring research access. Chat requires neither this package nor database credentials.

Run integration tests only on the local development database. They use temporary tables and transactional loginless users to verify permissions.

~~~powershell
$env:THIEL_SQL_TESTS='1'
python -m pytest tests/test_database.py tests/test_retention.py -q
Remove-Item Env:THIEL_SQL_TESTS
~~~

To inspect in SSMS, connect with Windows Authentication and refresh Databases. Expand ZeroToOneResearch → Tables → dbo.schema_migrations. Check the applied version with the following read-only query.

~~~sql
SELECT version, filename, checksum_sha256, applied_utc
FROM ZeroToOneResearch.dbo.schema_migrations ORDER BY version
~~~

## Ingestion framework

Migration 2 installs the reviewed schema. Migration 3 adds five loader procedures and a status view. The additional fields are ingest.run.failure_code (sanitized failure class), ingest.run.result_snapshot_id (new or reused snapshot), ingest.parsed_asset.destination (raw table) and ingest.parsed_asset.normalized_hash (digest of ordered normalized rows). See [the schema](design/README.md), [contracts](contracts.json) and [loader](importer.py).

### Import contract

Call ingest with a list of Request objects. A request holds one primary Source, optional ordered fallbacks and an explicit allow_empty policy. A source describes a provider, stable name, raw destination without the schema prefix, parser, parser version, input parameters and format. Specify a local path for cache mode. Refresh mode requires a fetch callback for every attempted source. Keep authentication in the callback and return only the response bytes. Set provider timeouts inside the callback. TimeoutError and ConnectionError receive up to two retries. No provider is contacted on a cache miss.

A parser consumes bytes and yields one dictionary per source position or a list of dictionaries for an expanded measure row. Each dictionary follows contracts.json. A question mark means nullable. Use decimal text or Decimal for exact quantities, ISO dates and explicit missing reasons. Keep row order stable and increment the parser version after changing parsing rules. Add provider-specific business-key, coverage and unit validation inside each adapter. Duplicate source payloads and parser outputs are checked independently. Set expected_rows for known counts.

Example for a disposable local test catalog with a fixture named sample.csv containing columns old and new. The example illustrates the Python interface and performs a real write if run.

~~~python
from pathlib import Path
from research_data.importer import Request, Source, csv_parser, ingest

parse = csv_parser(["old", "new"], lambda row: {
    "soc2010": row["old"], "soc2018": row["new"]
})
source = Source("fixture", "crosswalk", "soc_link", parse, "1",
                path=Path("sample.csv"), encoding="utf-8-sig")
result = ingest([Request(source)], revision="fixture-v1", batch_size=500)
print(result.run_id, result.snapshot_id, result.rows, result.facts)
~~~

### Operation and recovery

- The loader role can execute the five ingest procedures and read migration history, snapshots and ingest.run_status. The builder can read migration history and research.economic_indicator. No login was assigned either role. Use a dedicated Windows identity per role before operational deployment.
- One successful call inherits the previous sealed selection and replaces the requested entries. A matching selection returns the previous snapshot ID. A new snapshot can cover a subset of the research corpus. A complete notebook build still needs a separate coverage check before release.
- SQL stores source bytes and acquisition events before publication. A failed load keeps its evidence and failure code, removes staged rows and leaves the last sealed snapshot available. Check ingest.run_status using the run ID in LoadError. A source validation failure can also record quality.validation and quality.rejection. A failed transaction during publication is recorded at run level.
- Retry with a new run after resolving the cause. For parent_changed, review the newly sealed snapshot and retry against it. A hard stop can leave an unfinished loading run. Confirm the worker is gone and inspect its status, then use research_data.importer.abandon(run_id) to mark the attempt interrupted and clear its staging rows. A validated run is unaffected. Check status after any ambiguous connection loss before retrying.
- Ingestion does not promote a RAG release. No notebook reader, external provider adapter or schedule is enabled by installing these migrations.

### Testing

Run the ingestion tests in their own Python process. THIEL_INGEST_TESTS=1 requires local database creation privileges. The suite creates a uniquely named test database under the ZeroToOneResearch_Test_ prefix, applies all migrations, exercises the framework with synthetic fixtures and removes that database. No retained datasets are needed.

~~~powershell
$env:THIEL_INGEST_TESTS='1'
python -m pytest tests/test_ingestion.py -q
Remove-Item Env:THIEL_INGEST_TESTS
~~~

## Stage 2.4 economic snapshot

H6 uses research.economic_indicator in SQL Server for every real observation. The local baseline is snapshot 1. Set THIEL_SQL_SNAPSHOT before starting the notebook kernel to reproduce a specific selection. Without a pin, the reader selects the latest economic snapshot once at startup. A missing snapshot, unavailable server or missing required series raises an error. THIEL_SYNTHETIC=1 remains a separate test-only mode. H8 uses EconomicReader pinned to its labor snapshot.

Run the isolated verification from the project root to avoid overwriting published outputs.

~~~powershell
python tools/verify_h6.py 1
~~~

This command runs the notebook code cells in a new folder under build using the default local Windows identity. The worker receives no research credentials, refuses provider and cache access and writes only scratch results. The parent compares those results with the original publication and writes validation.json in the printed directory. The normal Jupyter notebook still writes to output. The separate historical tools/replay_research.py harness reads the archived pre-migration H6 from build/step1/final-retained.zip for its cache comparison.

For an authorized operator with the retained files and private docs/stage22-inputs.csv, the following command imports or verifies the frozen economic baseline.

~~~powershell
python -m research_data.economic_import
~~~

It checks source hashes, parses the 32 retained CSVs, publishes the selection and reconciles the stored bytes and observations. Each invocation logs a run. An unchanged selection reuses its snapshot. This is a historical baseline import. Running it after a later refresh would replace the selected economic series with this older vintage in a new snapshot. Use the verification command alone to replay an existing snapshot. The source CSVs do not include provider retrieval dates or complete unit metadata. Unknown fields remain null. No live provider API is contacted.

## SEC financial data

Before connecting to SQL Server, `python -m research_data.sec_import` checks the
entire incoming batch for repeated SEC facts across and within frames. The key
uses CIK, accession, period start and end, taxonomy, tag and unit. Equal decimal
values raise `duplicate_sec_fact` even when the JSON spelling differs. Different
amounts raise `conflicting_sec_fact`. Both stop the import before staging or
sealing. Investigate the source files before retrying. Each run starts with an
empty key index so the same validated batch can be replayed.

Snapshot 2 in ZeroToOneResearch includes snapshot 1's economic selections. Build 1 holds the four SEC panels. Pin the snapshot before starting Python. Missing SEC inputs fail the build. Use THIEL_SEC_LEGACY=1 only for controlled baseline comparisons because the old loader may download missing files.

Run these checks from the repository root with the project environment activated and Windows authentication.

```powershell
$env:THIEL_SQL_SNAPSHOT='2'
python -m research_data.sec_reconcile 2
python tools/verify_sec.py 2
python tools/verify_h6.py 2
```

For a new installation, apply migrations through 0004 and establish the economic parent first. Run `python -m research_data.sec_import` with the retained SEC files and use the returned snapshot ID in the checks above. After verification, run `python -m research_data.sec_panels 2` with the actual snapshot ID under the authorized writer account. The research_builder role reads the sealed SEC views. The writer checks the SQL export against retained hashes before commit.

For recipe verification set THIEL_TEST_PANELS to the resulting build/sec-build-*/roundtrip directory with the specific build folder substituted, then run `python -m pytest tests/test_analysis.py -q`. The assistant continues using approved panel files until release promotion.

## Stage 2.6 research feeds

Migration 0005 exposes research.market_input and the five research views yc_company, census_cell, price, ipo_stat and energy to research_builder. Snapshot 3 inherits the full economic and SEC selection from snapshot 2. H1 consumes YC, H2 Census, H4 quotes and delisted histories, and H5 quotes, Ritter tables and OWID solar data. The notebook workers need a SQL connection but no provider credentials.

From the project root in the activated environment, check the existing snapshot with the retained private inputs and Step 1 archive available to the verifier.

```powershell
$env:THIEL_SQL_SNAPSHOT='3'
python tools/verify_market_rows.py 3
python tools/verify_markets.py 3
$env:THIEL_MARKET_TESTS='1'
python -m pytest tests/test_markets.py -q
```

The notebook check writes to build/markets-*/ and leaves publications untouched. It requires the frozen Windows replay archive and its hash. The permission test uses a temporary database user inside a rolled-back transaction.

On a new installation, apply migrations through 0005 and load the economic and SEC parents before running `python -m research_data.market_import` as an authorized operator with the private inventory and source files. Use the returned snapshot ID for verification. The loader checks file hashes, record counts, numeric types and business keys before loading. Repeated observations from distinct price providers and distinct adjustment bases remain separate. Empty price responses are retained as selected inputs with zero rows. Unavailable names raise lookup errors.

## Stage 2.7 labor data

Install through migration 0006. The local retained snapshot is 4. H8 reads employment, soc_link, occupation_score and ai_exposure through the research schema, using the same snapshot for six economic series. Select the snapshot before kernel startup. To compare against the Windows replay use the baseline environment and PYTHONHASHSEED=0 before launching Python.

```powershell
$env:THIEL_SQL_SNAPSHOT='4'
$env:THIEL_LABOR_TESTS='1'
python -m pytest tests/test_labor.py -q
python tools/verify_h8.py 4
```

The test suite requires retained files and a SQL operator account for the rolled-back permission probe. The verifier requires the private Windows replay archive, checksum and comparison record. Only the parent process reads baseline artifacts.

For a fresh installation after the market snapshot, an authorized database owner can run `python -m research_data.labor_import` with the private Stage 2.2 inventory and retained files. It validates business keys, pins the six upstream digests in input parameters and records a separate archive-only acquisition before sealing the six analytical sources. If analytical loading fails, the archived evidence remains available. Use the returned snapshot ID for verification.

## Stage 2.8 complete SQL rebuild

Run from the checkout root using the project environment and local Windows authentication. The working directory needs a sealed combined snapshot, the private Step 1 Windows replay ZIP and SHA-256 sidecar in build/step1, the original comparison CSV in docs, and the retained publications. The verification environment uses pdfplumber and pypdfium2.

```powershell
python tools/sql_rebuild.py 4
# Substitute the directory printed by the build.
python tools/verify_rebuild.py build/sql-rebuild-EXAMPLE 4
```

The first command starts a fresh build, with each notebook and the panel builder in a separate Python process. Only after they all succeed does the report consume their generated results. Workers use the retained Windows hash seed and a restricted environment, block provider and raw file access, and record their selected inputs. These guards are regression checks for trusted project code. No production release is changed.

The verifier checks the ten traces, frozen ZIP checksum, original publication hashes, verdicts, artifact inventory and panel manifest. It compares PDF text and rendered pages with the replay. Summary comparisons omit run provenance and panel manifest comparisons omit the write time. The historical provenance.json stays with the original publication. Inspect validation.json in the scratch directory. Differences from the published files are acceptable for migration parity only when they match the previously documented comparison and the fresh artifacts match the frozen replay. Do not promote scratch results based on this check alone.
