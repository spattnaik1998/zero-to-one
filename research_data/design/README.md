# Stage 2.2 | SQL Server data model

Historical design validated on 16 December 2026. Migration 2 installed this schema. See the [database guide](../README.md) for later changes.

[Migration 2 DDL](../sql/migrations/0002_research_schema.sql) · [Column dictionary](dictionary.md)

## Reading the model

A notebook selects a snapshot by ID. Each selection connects the requested input with the actual parsed response, which may come from a fallback provider. A research build consumes exactly one snapshot. Every release points back to a build. The chat agent keeps its read-only release tools and needs no SQL credentials.

### Input history and quality

~~~mermaid
erDiagram
    SOURCE_INPUT ||--o{ ASSET : versions
    RUN ||--o{ ACQUISITION : records
    ASSET ||--o{ ACQUISITION : observed
    ACQUISITION ||--o{ INPUT_ROW : stages
    ACQUISITION ||--o{ VALIDATION : checks
    ACQUISITION ||--o{ REJECTION : flags
    ASSET ||--o{ PARSED_ASSET : interprets
    RUN ||--o| SNAPSHOT : assembles
    SNAPSHOT o|--o{ SNAPSHOT : precedes
    SNAPSHOT ||--o{ SELECTION : contains
    SOURCE_INPUT ||--o{ SELECTION : requested
    PARSED_ASSET ||--o{ SELECTION : resolved
~~~

### Provider records

~~~mermaid
erDiagram
    PARSED_ASSET ||--o{ SERIES_OBSERVATION : economic
    PARSED_ASSET ||--o{ SEC_FACT : filings
    PARSED_ASSET ||--o{ SEC_INDUSTRY : quarterly
    PARSED_ASSET ||--o{ CENSUS_CELL : concentration
    PARSED_ASSET ||--o{ PRICE : quotes
    PARSED_ASSET ||--o{ YC_COMPANY : directory
    PARSED_ASSET ||--o{ IPO_STAT : cohorts
    PARSED_ASSET ||--o{ ENERGY : solar
    PARSED_ASSET ||--o{ EMPLOYMENT : surveys
    PARSED_ASSET ||--o{ SOC_LINK : crosswalk
    PARSED_ASSET ||--o{ OCCUPATION_SCORE : descriptors
    PARSED_ASSET ||--o{ AI_EXPOSURE : appendix
~~~

### Outputs and provenance

~~~mermaid
erDiagram
    SNAPSHOT ||--o{ BUILD : pins
    BUILD ||--o{ COMPANY : identifies
    COMPANY o|--o{ COMPANY : succeeds
    COMPANY ||--o{ FINANCIALS : reported
    COMPANY ||--o{ FLOAT_PANEL : screened
    COMPANY ||--o| SIC_CODES : classified
    COMPANY ||--o{ EXPENSE_TAGS : expenses
    BUILD ||--o{ ARTIFACT : produces
    BUILD ||--o{ PUBLICATION : supplies
    ARTIFACT ||--o{ DEPENDENCY : traces
    BUILD ||--o{ DEPENDENCY : constrains
    SELECTION ||--o{ DEPENDENCY : supplies
~~~

## Design decisions

| Schema | Purpose and controls |
|---|---|
| ingest | Preserve source bytes exactly, including negative responses. Deduplicate by input and content hash. A repeat acquisition can reuse a prior asset. Multiple parser or encoding versions can coexist. |
| stage | Isolate rows by attempt and asset. Normalize source positions from one, excluding headers. |
| quality | Record each validation outcome and row-level reason separately so evidence survives staging cleanup. |
| raw | Preserve input ordering and source identifiers. One economic table serves FRED and BLS. Use input parameters for file-wide metadata. Preserve exact original payloads when only selected columns are materialized. |
| research | Associate companies with successors within a build. The economic view exposes sealed selections. Explicitly order reads by row number or observation date. |
| analytics | Preserve the four retained panel contracts, including float precision, issuer keys and export order. H4–H6 and H8 use raw records and versioned Python methods until additional views demonstrate a need. |
| lineage | Require build, artifact and selected inputs to share the same snapshot. Selection rules identify cohort filters and replay instructions. Promotion remains separate from publication. |

### Scenarios and constraints

1. A provider revises a value for the same date. Create another asset, parse and snapshot. Both dated series remain independently readable. The per-parse date key assumes one vintage per file. Split multi-vintage feeds before loading.
2. A FRED series is empty. Retain the response and its acquisition record, then select the BLS parse for the requested ID with a reason. Store intermediate fallback attempts as acquisitions and record their ordered IDs in the resolution reason. Preserve suppression tokens, including the literal dash found in BLS files.
3. A SEC name decodes differently. Keep the original bytes and a separate parse for each encoding. For legacy comparison use the Windows CP1252 interpretation. Track the decoder, method and dependency revisions. Keep SIC and other codes as strings.
4. A Census or Ritter row has multiple measures. Expand into one record per variable or measure and retain the source position. Map benchmark year separately from NAICS edition. Preserve the geography dimension and source suppression markers.
5. A company changes identity. Keep as-filed CIKs in raw records. Load issuer keys before assigning successor links and reject cycles during validation. Panel rows remain ordered for deterministic tie breaking.
6. A source record repeats at a different position. The database prevents replaying the same position for a parse. The loader must distinguish intentional repeated facts from duplicate business keys before sealing. For prices compare symbol, date and basis. For SEC include accession, dates, taxonomy, measure and unit. Preserve distinct SOC edges in both directions.

### Deployment boundaries

Migration 0002 is the single copy of the reviewed SQL. The schema test pins the original digest. Migration 0003 adds ingestion controls. See the [current runbook](../README.md). The supplied verifier assumes the Stage 2.1 schema and always rolls back its own transactions. Never execute the DDL directly on a populated target.

The original Stage 2.2 requirements called for atomic sealing, expected-input coverage, sanitized request keys, verified row counts, fallback-chain validation, parser-specific numeric conversion checks and restricted write procedures. The proposed triggers freeze sealed selections and snapshot headers. They do not freeze arbitrary direct writes to underlying facts. Keep direct table writes unavailable to routine identities. Grant loaders controlled execution and staging access, builders approved snapshot reads and chat no SQL access. No new grants are part of this draft.

## Verification

The historical verifier requires a disposable version 1 development database. The verifier and dictionary generator read the same immutable migration. Never edit an applied migration. Use the database guide to verify a current installation.
