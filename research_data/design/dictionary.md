# Research data dictionary

Each heading identifies a proposed SQL Server table and its row grain. The SQL clauses below each field list specify keys, uniqueness, checks and indexes. Every primary and unique key also provides an index.

## Shared field meanings

| Field | Meaning |
|---|---|
| run_id | One acquisition attempt, including retries |
| input_id, requested_id | Registered logical input and the input a notebook asked for |
| asset_id, parse_id | Content version and a specific interpretation of its bytes |
| snapshot_id, parent_id | Selected input set and preceding version |
| build_id | One execution using the specified inputs, code and dependencies |
| row_no | One-based source or output position, retained for stable order |
| *_hash, request_key | SHA-256 digest in 32 binary bytes. Request keys exclude credentials |
| *_utc | UTC timestamp, millisecond precision |
| *_token | Provider text before conversion. Preserve missing markers |
| cik, sic | SEC issuer identifier and industry code. Pad CIK to ten digits for display |
| soc, soc2010, soc2018 | Occupational codes with punctuation and leading zeroes preserved |
| amount, score | Value in source units. Store percentages as published, recording scale in measure metadata |
| sm, rd, op_income | Selling and marketing expense, research and development expense, operating income in USD |
| float_usd, revenue, net_income, assets | Panel values in dollars, in the same binary64 form as the retained computations |

## ingest.run

One attempt to load data. A retry has a separate run ID.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| run_id | bigint | Yes | IDENTITY PRIMARY KEY |
| mode | varchar(10) | Yes | CHECK (mode IN ('cache','refresh','manual')) |
| state | varchar(12) | Yes | CHECK (state IN ('loading','failed','validated')) |
| code_revision | varchar(64) | Yes |  |
| started_utc | datetime2(3) | Yes | DEFAULT SYSUTCDATETIME() |
| ended_utc | datetime2(3) | No |  |

~~~sql
CHECK (ended_utc >= started_utc)
~~~

## ingest.source_input

One provider request or reference definition without credentials.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| input_id | int | Yes | IDENTITY PRIMARY KEY |
| provider | varchar(40) | Yes |  |
| request_key | binary(32) | Yes |  |
| logical_name | nvarchar(300) | Yes |  |
| parameters | nvarchar(max) | Yes | CHECK (ISJSON(parameters)=1) |

~~~sql
UNIQUE (provider, request_key)
~~~

## ingest.asset

One byte-exact payload per input and content digest, including empty responses.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| asset_id | bigint | Yes | IDENTITY PRIMARY KEY |
| input_id | int | Yes | REFERENCES ingest.source_input(input_id) |
| content_hash | binary(32) | Yes |  |
| payload | varbinary(max) | Yes |  |
| media_type | varchar(100) | Yes |  |

~~~sql
UNIQUE (input_id, content_hash)
CHECK (content_hash = HASHBYTES('SHA2_256', payload))
~~~

## ingest.acquisition

One acquisition event per run and asset. Cache acquisition dates can be unknown.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| run_id | bigint | Yes | REFERENCES ingest.run(run_id) |
| asset_id | bigint | Yes | REFERENCES ingest.asset(asset_id) |
| retrieved_utc | datetime2(3) | No |  |
| imported_utc | datetime2(3) | Yes | DEFAULT SYSUTCDATETIME() |

~~~sql
PRIMARY KEY (run_id, asset_id)
~~~

## ingest.parsed_asset

One interpretation of an asset. Parser version incorporates extraction options.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | IDENTITY PRIMARY KEY |
| asset_id | bigint | Yes | REFERENCES ingest.asset(asset_id) |
| parser_version | varchar(80) | Yes |  |
| encoding_name | varchar(40) | Yes |  |
| source_rows | bigint | Yes | CHECK (source_rows >= 0) |

~~~sql
UNIQUE (asset_id, parser_version, encoding_name)
~~~

## stage.input_row

One pending source row before conversion. Discard only after reconciliation.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| run_id | bigint | Yes |  |
| asset_id | bigint | Yes |  |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| row_json | nvarchar(max) | Yes | CHECK (ISJSON(row_json)=1) |

~~~sql
PRIMARY KEY (run_id, asset_id, row_no)
FOREIGN KEY (run_id, asset_id) REFERENCES ingest.acquisition(run_id, asset_id)
~~~

## quality.validation

One check outcome per attempt, asset and rule.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| run_id | bigint | Yes |  |
| asset_id | bigint | Yes |  |
| rule_name | varchar(100) | Yes |  |
| passed | bit | Yes |  |
| detail | nvarchar(1000) | No |  |

~~~sql
PRIMARY KEY (run_id, asset_id, rule_name)
FOREIGN KEY (run_id, asset_id) REFERENCES ingest.acquisition(run_id, asset_id)
~~~

## quality.rejection

One rejected record per source position and reason, independent of staging cleanup.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| run_id | bigint | Yes |  |
| asset_id | bigint | Yes |  |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| reason_code | varchar(64) | Yes |  |

~~~sql
PRIMARY KEY (run_id, asset_id, row_no, reason_code)
FOREIGN KEY (run_id, asset_id) REFERENCES ingest.acquisition(run_id, asset_id)
~~~

## ingest.snapshot

One version of the complete selection of research inputs.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| snapshot_id | bigint | Yes | IDENTITY PRIMARY KEY |
| run_id | bigint | Yes | UNIQUE REFERENCES ingest.run(run_id) |
| parent_id | bigint | No | REFERENCES ingest.snapshot(snapshot_id) |
| sealed_utc | datetime2(3) | No |  |
| manifest_hash | binary(32) | No |  |

~~~sql
CHECK (parent_id < snapshot_id)
CHECK ((sealed_utc IS NULL AND manifest_hash IS NULL) OR
(sealed_utc IS NOT NULL AND manifest_hash IS NOT NULL))
CREATE UNIQUE INDEX ux_manifest ON ingest.snapshot(manifest_hash) WHERE manifest_hash IS NOT NULL;
~~~

## ingest.selection

One chosen parse per requested input. The resolved provider follows the asset.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| snapshot_id | bigint | Yes | REFERENCES ingest.snapshot(snapshot_id) |
| requested_id | int | Yes | REFERENCES ingest.source_input(input_id) |
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| resolution | varchar(12) | Yes | CHECK (resolution IN ('direct','fallback','empty')) |
| reason | nvarchar(500) | No |  |

~~~sql
PRIMARY KEY (snapshot_id, requested_id)
CHECK (resolution='direct' OR reason IS NOT NULL)
CREATE INDEX ix_selection_parse ON ingest.selection(parse_id, snapshot_id);
~~~

## lineage.build

One execution of a versioned method against a specific snapshot.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes | IDENTITY PRIMARY KEY |
| snapshot_id | bigint | Yes | REFERENCES ingest.snapshot(snapshot_id) |
| code_hash | binary(32) | Yes |  |
| environment_hash | binary(32) | Yes |  |
| parameters | nvarchar(max) | Yes | CHECK (ISJSON(parameters)=1) |
| started_utc | datetime2(3) | Yes | DEFAULT SYSUTCDATETIME() |

~~~sql
UNIQUE (build_id, snapshot_id)
~~~

## lineage.artifact

One artifact within a build. Shared artifacts can span multiple hypotheses.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes | REFERENCES lineage.build(build_id) |
| output_path | nvarchar(400) | Yes |  |
| content_hash | binary(32) | Yes |  |
| row_count | bigint | No | CHECK (row_count >= 0) |

~~~sql
PRIMARY KEY (build_id, output_path)
~~~

## lineage.dependency

One dependency on an input selected by the same build's snapshot.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes |  |
| output_path | nvarchar(400) | Yes |  |
| snapshot_id | bigint | Yes |  |
| requested_id | int | Yes |  |
| selection_rule | nvarchar(max) | Yes |  |

~~~sql
PRIMARY KEY (build_id, output_path, requested_id)
FOREIGN KEY (build_id, output_path) REFERENCES lineage.artifact(build_id, output_path)
FOREIGN KEY (build_id, snapshot_id) REFERENCES lineage.build(build_id, snapshot_id)
FOREIGN KEY (snapshot_id, requested_id) REFERENCES ingest.selection(snapshot_id, requested_id)
~~~

## lineage.publication

One immutable release identifier linked to the evidence build.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| release_id | varchar(100) | Yes | PRIMARY KEY |
| build_id | bigint | Yes | REFERENCES lineage.build(build_id) |
| release_hash | binary(32) | Yes | UNIQUE |

## raw.series_observation

One dated observation of the resolved series.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| series_id | varchar(80) | Yes |  |
| observed_on | date | Yes |  |
| frequency | varchar(16) | No |  |
| adjustment | varchar(32) | No |  |
| unit | nvarchar(100) | No |  |
| value_token | nvarchar(128) | Yes |  |
| amount | decimal(38,18) | No |  |
| missing_reason | nvarchar(100) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
UNIQUE (parse_id, series_id, observed_on)
CHECK ((amount IS NULL AND missing_reason IS NOT NULL) OR (amount IS NOT NULL AND missing_reason IS NULL))
~~~

## raw.sec_fact

One filed XBRL fact in frame order, before successor and scale corrections.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| cik | bigint | Yes |  |
| company_name | nvarchar(1024) | No |  |
| accession | varchar(32) | Yes |  |
| taxonomy | varchar(40) | Yes |  |
| tag | varchar(150) | Yes |  |
| frame_code | varchar(20) | Yes |  |
| unit | varchar(40) | Yes |  |
| period_start | date | No |  |
| period_end | date | Yes |  |
| location_code | varchar(30) | No |  |
| value_token | nvarchar(128) | Yes |  |
| amount | decimal(38,10) | Yes |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CHECK (period_start <= period_end)
CREATE INDEX ix_sec_fact ON raw.sec_fact(parse_id, cik, tag, period_end);
~~~

## raw.sec_industry

One issuer record in a quarterly SIC extract.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| cik | bigint | Yes |  |
| company_name | nvarchar(1024) | No |  |
| filing_quarter | char(6) | Yes |  |
| sic | varchar(4) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CREATE INDEX ix_sec_industry ON raw.sec_industry(parse_id, cik, filing_quarter);
~~~

## raw.census_cell

One Census variable per industry and concentration row.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| survey_year | smallint | Yes |  |
| geography | varchar(40) | Yes |  |
| naics_edition | smallint | Yes |  |
| industry_code | varchar(30) | Yes |  |
| industry_label | nvarchar(1024) | No |  |
| concentration_code | varchar(30) | No |  |
| concentration_label | nvarchar(512) | No |  |
| variable | varchar(40) | Yes |  |
| value_token | nvarchar(128) | No |  |
| amount | decimal(38,10) | No |  |
| suppression_code | varchar(40) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no, variable)
CREATE INDEX ix_census_cell ON raw.census_cell(parse_id, survey_year, industry_code, variable);
~~~

## raw.price

One trading date and quote basis per symbol and provider file.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| symbol | varchar(40) | Yes |  |
| traded_on | date | Yes |  |
| price_basis | varchar(20) | Yes |  |
| currency | char(3) | No |  |
| close_token | nvarchar(100) | Yes |  |
| close_price | decimal(38,20) | No |  |
| reference_note | nvarchar(2000) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CREATE INDEX ix_price ON raw.price(parse_id, symbol, traded_on, price_basis);
~~~

## raw.yc_company

One YC company as represented in a directory version.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| yc_id | bigint | Yes |  |
| company_name | nvarchar(512) | Yes |  |
| batch | nvarchar(128) | No |  |
| team_size | int | No |  |
| top_company | bit | No |  |
| company_status | nvarchar(80) | No |  |
| industry | nvarchar(512) | No |  |
| launched_epoch | bigint | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CREATE INDEX ix_yc_company ON raw.yc_company(parse_id, yc_id);
~~~

## raw.ipo_stat

One Ritter measure in a year or profitability and sales cohort.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| table_code | varchar(20) | Yes |  |
| cohort_year | smallint | No |  |
| profitability | nvarchar(80) | No |  |
| sales_group | nvarchar(120) | No |  |
| measure | varchar(80) | Yes |  |
| amount | decimal(38,12) | No |  |
| unit | varchar(40) | Yes |  |

~~~sql
PRIMARY KEY (parse_id, row_no, measure)
CREATE INDEX ix_ipo_stat ON raw.ipo_stat(parse_id, table_code, cohort_year, measure);
~~~

## raw.energy

One country or regional aggregate and year in OWID.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| country | nvarchar(180) | Yes |  |
| iso_code | varchar(24) | No |  |
| calendar_year | smallint | Yes |  |
| solar_electricity | decimal(38,15) | No |  |
| solar_share_elec | decimal(38,15) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CREATE INDEX ix_energy ON raw.energy(parse_id, country, calendar_year);
~~~

## raw.employment

One occupation in a national OEWS survey.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| survey_year | smallint | Yes |  |
| soc_edition | smallint | Yes |  |
| soc | varchar(20) | Yes |  |
| title | nvarchar(512) | No |  |
| employment | bigint | No |  |
| annual_wage | decimal(20,4) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CREATE INDEX ix_employment ON raw.employment(parse_id, soc, survey_year);
~~~

## raw.soc_link

One crosswalk edge with multiple mappings permitted on both sides.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| soc2010 | varchar(20) | Yes |  |
| soc2018 | varchar(20) | Yes |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CREATE INDEX ix_soc_link ON raw.soc_link(parse_id, soc2010, soc2018);
~~~

## raw.occupation_score

One O*NET dimension per occupation.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| soc | varchar(20) | Yes |  |
| dimension | varchar(40) | Yes |  |
| score | decimal(30,20) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no, dimension)
CREATE INDEX ix_occupation_score ON raw.occupation_score(parse_id, soc, dimension);
~~~

## raw.ai_exposure

One Appendix A exposure score by occupation.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| parse_id | bigint | Yes | REFERENCES ingest.parsed_asset(parse_id) |
| row_no | bigint | Yes | CHECK (row_no > 0) |
| soc | varchar(20) | Yes |  |
| score | decimal(30,20) | No |  |

~~~sql
PRIMARY KEY (parse_id, row_no)
CREATE INDEX ix_ai_exposure ON raw.ai_exposure(parse_id, soc);
~~~

## research.company

One as-filed company identifier per build, including predecessors.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes | REFERENCES lineage.build(build_id) |
| cik | bigint | Yes |  |
| successor_cik | bigint | No |  |

~~~sql
PRIMARY KEY (build_id, cik)
FOREIGN KEY (build_id, successor_cik) REFERENCES research.company(build_id, cik)
CHECK (successor_cik <> cik)
~~~

## analytics.float_panel

One row of screened and linked public float per build and issuer and year.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes |  |
| cik | bigint | Yes |  |
| report_year | smallint | Yes |  |
| row_no | int | Yes | CHECK (row_no > 0) |
| company_name | nvarchar(1024) | No |  |
| period_end | date | Yes |  |
| float_usd | float(53) | Yes |  |

~~~sql
PRIMARY KEY (build_id, cik, report_year)
UNIQUE (build_id, row_no)
FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
~~~

## analytics.financials

One row of as-filed annual financials before successor linking per build and issuer and year.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes |  |
| cik | bigint | Yes |  |
| report_year | smallint | Yes |  |
| row_no | int | Yes | CHECK (row_no > 0) |
| company_name | nvarchar(1024) | No |  |
| revenue | float(53) | No |  |
| op_income | float(53) | No |  |
| net_income | float(53) | No |  |
| assets | float(53) | No |  |

~~~sql
PRIMARY KEY (build_id, cik, report_year)
UNIQUE (build_id, row_no)
FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
~~~

## analytics.sic_codes

One row of selected SIC classification per build and issuer.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes |  |
| cik | bigint | Yes |  |
| row_no | int | Yes | CHECK (row_no > 0) |
| sic | varchar(4) | No |  |

~~~sql
PRIMARY KEY (build_id, cik)
UNIQUE (build_id, row_no)
FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
~~~

## analytics.expense_tags

One row of as-filed annual expenses per build and issuer and year.

| Column | SQL type | Required | Definition |
|---|---|---|---|
| build_id | bigint | Yes |  |
| cik | bigint | Yes |  |
| report_year | smallint | Yes |  |
| row_no | int | Yes | CHECK (row_no > 0) |
| sm | float(53) | No |  |
| rd | float(53) | No |  |

~~~sql
PRIMARY KEY (build_id, cik, report_year)
UNIQUE (build_id, row_no)
FOREIGN KEY (build_id, cik) REFERENCES research.company(build_id, cik)
~~~

## research.economic_indicator

One observation per selected request and date from a sealed snapshot. The view exposes the requested logical name and actual provider and series together. Always filter by snapshot_id and requested_id.

~~~sql
CREATE VIEW research.economic_indicator AS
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
WHERE v.sealed_utc IS NOT NULL
~~~
