-- Stage 2.2 design. Run inside a transaction against the version 1 catalog.
SET NOCOUNT ON;
EXEC(N'CREATE SCHEMA ingest AUTHORIZATION dbo');
EXEC(N'CREATE SCHEMA stage AUTHORIZATION dbo');
EXEC(N'CREATE SCHEMA raw AUTHORIZATION dbo');
EXEC(N'CREATE SCHEMA research AUTHORIZATION dbo');
EXEC(N'CREATE SCHEMA analytics AUTHORIZATION dbo');
EXEC(N'CREATE SCHEMA quality AUTHORIZATION dbo');
EXEC(N'CREATE SCHEMA lineage AUTHORIZATION dbo');

-- One attempt to load data. A retry has a separate run ID.
CREATE TABLE ingest.run (
    run_id bigint IDENTITY PRIMARY KEY,
    mode varchar(10) NOT NULL CHECK (mode IN ('cache','refresh','manual')),
    state varchar(12) NOT NULL CHECK (state IN ('loading','failed','validated')),
    code_revision varchar(64) NOT NULL,
    started_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    ended_utc datetime2(3) NULL,
    CHECK (ended_utc >= started_utc)
);

-- One provider request or reference definition without credentials.
CREATE TABLE ingest.source_input (
    input_id int IDENTITY PRIMARY KEY,
    provider varchar(40) NOT NULL,
    request_key binary(32) NOT NULL,
    logical_name nvarchar(300) NOT NULL,
    parameters nvarchar(max) NOT NULL CHECK (ISJSON(parameters)=1),
    UNIQUE (provider, request_key)
);

-- One byte-exact payload per input and content digest, including empty responses.
CREATE TABLE ingest.asset (
    asset_id bigint IDENTITY PRIMARY KEY,
    input_id int NOT NULL REFERENCES ingest.source_input(input_id),
    content_hash binary(32) NOT NULL,
    payload varbinary(max) NOT NULL,
    media_type varchar(100) NOT NULL,
    UNIQUE (input_id, content_hash),
    CHECK (content_hash = HASHBYTES('SHA2_256', payload))
);

-- One acquisition event per run and asset. Cache acquisition dates can be unknown.
CREATE TABLE ingest.acquisition (
    run_id bigint NOT NULL REFERENCES ingest.run(run_id),
    asset_id bigint NOT NULL REFERENCES ingest.asset(asset_id),
    retrieved_utc datetime2(3) NULL,
    imported_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    PRIMARY KEY (run_id, asset_id)
);

-- One interpretation of an asset. Parser version incorporates extraction options.
CREATE TABLE ingest.parsed_asset (
    parse_id bigint IDENTITY PRIMARY KEY,
    asset_id bigint NOT NULL REFERENCES ingest.asset(asset_id),
    parser_version varchar(80) NOT NULL,
    encoding_name varchar(40) NOT NULL,
    source_rows bigint NOT NULL CHECK (source_rows >= 0),
    UNIQUE (asset_id, parser_version, encoding_name)
);

-- One pending source row before conversion. Discard only after reconciliation.
CREATE TABLE stage.input_row (
    run_id bigint NOT NULL,
    asset_id bigint NOT NULL,
    row_no bigint NOT NULL CHECK (row_no > 0),
    row_json nvarchar(max) NOT NULL CHECK (ISJSON(row_json)=1),
    PRIMARY KEY (run_id, asset_id, row_no),
    FOREIGN KEY (run_id, asset_id) REFERENCES ingest.acquisition(run_id, asset_id)
);

-- One check outcome per attempt, asset and rule.
CREATE TABLE quality.validation (
    run_id bigint NOT NULL,
    asset_id bigint NOT NULL,
    rule_name varchar(100) NOT NULL,
    passed bit NOT NULL,
    detail nvarchar(1000) NULL,
    PRIMARY KEY (run_id, asset_id, rule_name),
    FOREIGN KEY (run_id, asset_id) REFERENCES ingest.acquisition(run_id, asset_id)
);

-- One rejected record per source position and reason, independent of staging cleanup.
CREATE TABLE quality.rejection (
    run_id bigint NOT NULL,
    asset_id bigint NOT NULL,
    row_no bigint NOT NULL CHECK (row_no > 0),
    reason_code varchar(64) NOT NULL,
    PRIMARY KEY (run_id, asset_id, row_no, reason_code),
    FOREIGN KEY (run_id, asset_id) REFERENCES ingest.acquisition(run_id, asset_id)
);

-- One version of the complete selection of research inputs.
CREATE TABLE ingest.snapshot (
    snapshot_id bigint IDENTITY PRIMARY KEY,
    run_id bigint NOT NULL UNIQUE REFERENCES ingest.run(run_id),
    parent_id bigint NULL REFERENCES ingest.snapshot(snapshot_id),
    sealed_utc datetime2(3) NULL,
    manifest_hash binary(32) NULL,
    CHECK (parent_id < snapshot_id),
    CHECK ((sealed_utc IS NULL AND manifest_hash IS NULL) OR
           (sealed_utc IS NOT NULL AND manifest_hash IS NOT NULL))
);
CREATE UNIQUE INDEX ux_manifest ON ingest.snapshot(manifest_hash) WHERE manifest_hash IS NOT NULL;

-- One chosen parse per requested input. The resolved provider follows the asset.
CREATE TABLE ingest.selection (
    snapshot_id bigint NOT NULL REFERENCES ingest.snapshot(snapshot_id),
    requested_id int NOT NULL REFERENCES ingest.source_input(input_id),
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    resolution varchar(12) NOT NULL CHECK (resolution IN ('direct','fallback','empty')),
    reason nvarchar(500) NULL,
    PRIMARY KEY (snapshot_id, requested_id),
    CHECK (resolution='direct' OR reason IS NOT NULL)
);
CREATE INDEX ix_selection_parse ON ingest.selection(parse_id, snapshot_id);

-- One execution of a versioned method against a specific snapshot.
CREATE TABLE lineage.build (
    build_id bigint IDENTITY PRIMARY KEY,
    snapshot_id bigint NOT NULL REFERENCES ingest.snapshot(snapshot_id),
    code_hash binary(32) NOT NULL,
    environment_hash binary(32) NOT NULL,
    parameters nvarchar(max) NOT NULL CHECK (ISJSON(parameters)=1),
    started_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    UNIQUE (build_id, snapshot_id)
);

-- One artifact within a build. Shared artifacts can span multiple hypotheses.
CREATE TABLE lineage.artifact (
    build_id bigint NOT NULL REFERENCES lineage.build(build_id),
    output_path nvarchar(400) NOT NULL,
    content_hash binary(32) NOT NULL,
    row_count bigint NULL CHECK (row_count >= 0),
    PRIMARY KEY (build_id, output_path)
);

-- One dependency on an input selected by the same build's snapshot.
CREATE TABLE lineage.dependency (
    build_id bigint NOT NULL,
    output_path nvarchar(400) NOT NULL,
    snapshot_id bigint NOT NULL,
    requested_id int NOT NULL,
    selection_rule nvarchar(max) NOT NULL,
    PRIMARY KEY (build_id, output_path, requested_id),
    FOREIGN KEY (build_id, output_path) REFERENCES lineage.artifact(build_id, output_path),
    FOREIGN KEY (build_id, snapshot_id) REFERENCES lineage.build(build_id, snapshot_id),
    FOREIGN KEY (snapshot_id, requested_id) REFERENCES ingest.selection(snapshot_id, requested_id)
);

-- One immutable release identifier linked to the evidence build.
CREATE TABLE lineage.publication (
    release_id varchar(100) PRIMARY KEY,
    build_id bigint NOT NULL REFERENCES lineage.build(build_id),
    release_hash binary(32) NOT NULL UNIQUE
);

-- One dated observation of the resolved series.
CREATE TABLE raw.series_observation (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    series_id varchar(80) NOT NULL,
    observed_on date NOT NULL,
    frequency varchar(16) NULL,
    adjustment varchar(32) NULL,
    unit nvarchar(100) NULL,
    value_token nvarchar(128) NOT NULL,
    amount decimal(38,18) NULL,
    missing_reason nvarchar(100) NULL,
    PRIMARY KEY (parse_id, row_no),
    UNIQUE (parse_id, series_id, observed_on),
    CHECK ((amount IS NULL AND missing_reason IS NOT NULL) OR (amount IS NOT NULL AND missing_reason IS NULL))
);

-- One filed XBRL fact in frame order, before successor and scale corrections.
CREATE TABLE raw.sec_fact (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    cik bigint NOT NULL,
    company_name nvarchar(1024) NULL,
    accession varchar(32) NOT NULL,
    taxonomy varchar(40) NOT NULL,
    tag varchar(150) NOT NULL,
    frame_code varchar(20) NOT NULL,
    unit varchar(40) NOT NULL,
    period_start date NULL,
    period_end date NOT NULL,
    location_code varchar(30) NULL,
    value_token nvarchar(128) NOT NULL,
    amount decimal(38,10) NOT NULL,
    PRIMARY KEY (parse_id, row_no),
    CHECK (period_start <= period_end)
);
CREATE INDEX ix_sec_fact ON raw.sec_fact(parse_id, cik, tag, period_end);

-- One issuer record in a quarterly SIC extract.
CREATE TABLE raw.sec_industry (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    cik bigint NOT NULL,
    company_name nvarchar(1024) NULL,
    filing_quarter char(6) NOT NULL,
    sic varchar(4) NULL,
    PRIMARY KEY (parse_id, row_no)
);
CREATE INDEX ix_sec_industry ON raw.sec_industry(parse_id, cik, filing_quarter);

-- One Census variable per industry and concentration row.
CREATE TABLE raw.census_cell (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    survey_year smallint NOT NULL,
    geography varchar(40) NOT NULL,
    naics_edition smallint NOT NULL,
    industry_code varchar(30) NOT NULL,
    industry_label nvarchar(1024) NULL,
    concentration_code varchar(30) NULL,
    concentration_label nvarchar(512) NULL,
    variable varchar(40) NOT NULL,
    value_token nvarchar(128) NULL,
    amount decimal(38,10) NULL,
    suppression_code varchar(40) NULL,
    PRIMARY KEY (parse_id, row_no, variable)
);
CREATE INDEX ix_census_cell ON raw.census_cell(parse_id, survey_year, industry_code, variable);

-- One trading date and quote basis per symbol and provider file.
CREATE TABLE raw.price (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    symbol varchar(40) NOT NULL,
    traded_on date NOT NULL,
    price_basis varchar(20) NOT NULL,
    currency char(3) NULL,
    close_token nvarchar(100) NOT NULL,
    close_price decimal(38,20) NULL,
    reference_note nvarchar(2000) NULL,
    PRIMARY KEY (parse_id, row_no)
);
CREATE INDEX ix_price ON raw.price(parse_id, symbol, traded_on, price_basis);

-- One YC company as represented in a directory version.
CREATE TABLE raw.yc_company (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    yc_id bigint NOT NULL,
    company_name nvarchar(512) NOT NULL,
    batch nvarchar(128) NULL,
    team_size int NULL,
    top_company bit NULL,
    company_status nvarchar(80) NULL,
    industry nvarchar(512) NULL,
    launched_epoch bigint NULL,
    PRIMARY KEY (parse_id, row_no)
);
CREATE INDEX ix_yc_company ON raw.yc_company(parse_id, yc_id);

-- One Ritter measure in a year or profitability and sales cohort.
CREATE TABLE raw.ipo_stat (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    table_code varchar(20) NOT NULL,
    cohort_year smallint NULL,
    profitability nvarchar(80) NULL,
    sales_group nvarchar(120) NULL,
    measure varchar(80) NOT NULL,
    amount decimal(38,12) NULL,
    unit varchar(40) NOT NULL,
    PRIMARY KEY (parse_id, row_no, measure)
);
CREATE INDEX ix_ipo_stat ON raw.ipo_stat(parse_id, table_code, cohort_year, measure);

-- One country or regional aggregate and year in OWID.
CREATE TABLE raw.energy (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    country nvarchar(180) NOT NULL,
    iso_code varchar(24) NULL,
    calendar_year smallint NOT NULL,
    solar_electricity decimal(38,15) NULL,
    solar_share_elec decimal(38,15) NULL,
    PRIMARY KEY (parse_id, row_no)
);
CREATE INDEX ix_energy ON raw.energy(parse_id, country, calendar_year);

-- One occupation in a national OEWS survey.
CREATE TABLE raw.employment (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    survey_year smallint NOT NULL,
    soc_edition smallint NOT NULL,
    soc varchar(20) NOT NULL,
    title nvarchar(512) NULL,
    employment bigint NULL,
    annual_wage decimal(20,4) NULL,
    PRIMARY KEY (parse_id, row_no)
);
CREATE INDEX ix_employment ON raw.employment(parse_id, soc, survey_year);

-- One crosswalk edge with multiple mappings permitted on both sides.
CREATE TABLE raw.soc_link (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    soc2010 varchar(20) NOT NULL,
    soc2018 varchar(20) NOT NULL,
    PRIMARY KEY (parse_id, row_no)
);
CREATE INDEX ix_soc_link ON raw.soc_link(parse_id, soc2010, soc2018);

-- One O*NET dimension per occupation.
CREATE TABLE raw.occupation_score (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    soc varchar(20) NOT NULL,
    dimension varchar(40) NOT NULL,
    score decimal(30,20) NULL,
    PRIMARY KEY (parse_id, row_no, dimension)
);
CREATE INDEX ix_occupation_score ON raw.occupation_score(parse_id, soc, dimension);

-- One Appendix A exposure score by occupation.
CREATE TABLE raw.ai_exposure (
    parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    row_no bigint NOT NULL CHECK (row_no > 0),
    soc varchar(20) NOT NULL,
    score decimal(30,20) NULL,
    PRIMARY KEY (parse_id, row_no)
);
CREATE INDEX ix_ai_exposure ON raw.ai_exposure(parse_id, soc);

-- One as-filed company identifier per build, including predecessors.
CREATE TABLE research.company (
    build_id bigint NOT NULL REFERENCES lineage.build(build_id),
    cik bigint NOT NULL,
    successor_cik bigint NULL,
    PRIMARY KEY (build_id, cik),
    FOREIGN KEY (build_id, successor_cik) REFERENCES research.company(build_id, cik),
    CHECK (successor_cik <> cik)
);

-- One row of screened and linked public float per build and issuer and year.
CREATE TABLE analytics.float_panel (
    build_id bigint NOT NULL,
    cik bigint NOT NULL,
    report_year smallint NOT NULL,
    row_no int NOT NULL CHECK (row_no > 0),
    company_name nvarchar(1024) NULL,
    period_end date NOT NULL,
    float_usd float(53) NOT NULL,
    PRIMARY KEY (build_id, cik, report_year),
    UNIQUE (build_id, row_no),
    FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
);

-- One row of as-filed annual financials before successor linking per build and issuer and year.
CREATE TABLE analytics.financials (
    build_id bigint NOT NULL,
    cik bigint NOT NULL,
    report_year smallint NOT NULL,
    row_no int NOT NULL CHECK (row_no > 0),
    company_name nvarchar(1024) NULL,
    revenue float(53) NULL,
    op_income float(53) NULL,
    net_income float(53) NULL,
    assets float(53) NULL,
    PRIMARY KEY (build_id, cik, report_year),
    UNIQUE (build_id, row_no),
    FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
);

-- One row of selected SIC classification per build and issuer.
CREATE TABLE analytics.sic_codes (
    build_id bigint NOT NULL,
    cik bigint NOT NULL,
    row_no int NOT NULL CHECK (row_no > 0),
    sic varchar(4) NULL,
    PRIMARY KEY (build_id, cik),
    UNIQUE (build_id, row_no),
    FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
);

-- One row of as-filed annual expenses per build and issuer and year.
CREATE TABLE analytics.expense_tags (
    build_id bigint NOT NULL,
    cik bigint NOT NULL,
    report_year smallint NOT NULL,
    row_no int NOT NULL CHECK (row_no > 0),
    sm float(53) NULL,
    rd float(53) NULL,
    PRIMARY KEY (build_id, cik, report_year),
    UNIQUE (build_id, row_no),
    FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
);

-- One resolved series observation per selected request in a sealed snapshot.
EXEC(N'CREATE VIEW research.economic_indicator AS
SELECT s.snapshot_id, s.requested_id, i.logical_name, r.provider, o.series_id,
       o.observed_on, o.frequency, o.adjustment, o.unit, o.amount, o.value_token,
       o.missing_reason, o.parse_id, o.row_no
FROM ingest.selection s
JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
JOIN ingest.source_input i ON i.input_id=s.requested_id
JOIN ingest.parsed_asset p ON p.parse_id=s.parse_id
JOIN ingest.asset a ON a.asset_id=p.asset_id
JOIN ingest.source_input r ON r.input_id=a.input_id
JOIN raw.series_observation o ON o.parse_id=s.parse_id
WHERE v.sealed_utc IS NOT NULL');

EXEC(N'CREATE TRIGGER ingest.freeze_selection ON ingest.selection
AFTER INSERT, UPDATE, DELETE AS
BEGIN
    IF EXISTS (SELECT 1 FROM ingest.snapshot s
        JOIN (SELECT snapshot_id FROM inserted UNION SELECT snapshot_id FROM deleted) x
        ON s.snapshot_id=x.snapshot_id WHERE s.sealed_utc IS NOT NULL)
        THROW 51002, ''Snapshot is sealed'', 1;
    IF EXISTS (SELECT 1 FROM inserted i JOIN ingest.parsed_asset p ON p.parse_id=i.parse_id
        JOIN ingest.asset a ON a.asset_id=p.asset_id
        WHERE (i.resolution=''direct'' AND a.input_id<>i.requested_id)
           OR (i.resolution=''empty'' AND p.source_rows<>0)
           OR (i.resolution<>''empty'' AND p.source_rows=0))
        THROW 51003, ''Invalid resolution'', 1;
END');

EXEC(N'CREATE TRIGGER ingest.freeze_snapshot ON ingest.snapshot
AFTER INSERT, UPDATE, DELETE AS
BEGIN
    IF EXISTS (SELECT 1 FROM deleted WHERE sealed_utc IS NOT NULL)
        THROW 51004, ''Cannot modify a sealed snapshot'', 1;
    IF EXISTS (SELECT 1 FROM inserted i JOIN ingest.run r ON r.run_id=i.run_id
        WHERE i.sealed_utc IS NOT NULL AND (r.state<>''validated'' OR NOT EXISTS
        (SELECT 1 FROM ingest.selection s WHERE s.snapshot_id=i.snapshot_id)))
        THROW 51005, ''Cannot seal an unvalidated or empty snapshot'', 1;
END');

EXEC(N'CREATE TRIGGER lineage.sealed_build ON lineage.build
AFTER INSERT, UPDATE AS
BEGIN
    IF EXISTS (SELECT 1 FROM inserted i JOIN ingest.snapshot s ON s.snapshot_id=i.snapshot_id
        WHERE s.sealed_utc IS NULL)
        THROW 51006, ''Build requires a sealed snapshot'', 1;
END');

