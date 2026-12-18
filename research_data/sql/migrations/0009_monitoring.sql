-- Stage 2.9.4. Read-only monitoring for the latest sealed snapshot.
CREATE TABLE quality.freshness_policy (
    provider varchar(40) PRIMARY KEY,
    max_age_days int NULL CHECK(max_age_days > 0),
    change_pct decimal(9,2) NOT NULL DEFAULT 20 CHECK(change_pct>0),
    owner_name nvarchar(128) NULL
);
-- Provisional alert thresholds, not a download schedule. NULL means manual review.
INSERT quality.freshness_policy(provider,max_age_days) VALUES
 ('FRED',7),('BLS',31),('SEC',7),('YC',31),('Census',366),('Yahoo',3),('Stooq',3),
 ('Delisted',NULL),('Ritter',366),('OWID',31),('OEWS',366),('SOC',NULL),('ONET',92),('AIOE',NULL);

CREATE TABLE quality.partition_policy (
    requested_id int PRIMARY KEY REFERENCES ingest.source_input(input_id),
    required bit NOT NULL DEFAULT 1,
    allow_empty bit NOT NULL DEFAULT 0,
    min_rows bigint NULL CHECK(min_rows>=0),
    max_age_days int NULL CHECK(max_age_days>0)
);
CREATE TABLE quality.refresh_attempt (
    run_id bigint PRIMARY KEY REFERENCES ingest.run(run_id),
    requested_id int NOT NULL REFERENCES ingest.source_input(input_id),
    parent_id bigint NOT NULL REFERENCES ingest.snapshot(snapshot_id)
);
CREATE INDEX ix_attempt_input ON quality.refresh_attempt(requested_id,run_id DESC);

EXEC(N'CREATE PROCEDURE ingest.monitor_attempt @run bigint,@parent bigint,@requested int AS
BEGIN
 SET NOCOUNT ON;
 INSERT quality.refresh_attempt(run_id,requested_id,parent_id)
 SELECT @run,@requested,@parent FROM ingest.run WHERE run_id=@run AND state=''loading''
 AND EXISTS(SELECT 1 FROM ingest.selection WHERE snapshot_id=@parent AND requested_id=@requested);
 IF @@ROWCOUNT<>1 THROW 51126,''Invalid refresh attempt'',1;
END');
GRANT EXECUTE ON OBJECT::ingest.monitor_attempt TO research_loader;

EXEC(N'CREATE VIEW quality.fact_profile AS
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(amount) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,series_id,observed_on ORDER BY row_no) occurrence
      FROM raw.series_observation) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(amount) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,cik,accession,period_start,period_end,taxonomy,tag,unit ORDER BY row_no) occurrence
      FROM raw.sec_fact) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(sic) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,row_no ORDER BY row_no) occurrence
      FROM raw.sec_industry) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(DISTINCT row_no) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(amount) AS null_values,
       COUNT_BIG(*)-COUNT_BIG(DISTINCT row_no)*MAX(4) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,survey_year,geography,naics_edition,industry_code,concentration_code,variable ORDER BY row_no) occurrence
      FROM raw.census_cell) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(close_price) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,symbol,traded_on,price_basis ORDER BY row_no) occurrence
      FROM raw.price) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(team_size) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,yc_id ORDER BY row_no) occurrence
      FROM raw.yc_company) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(DISTINCT row_no) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(amount) AS null_values,
       COUNT_BIG(*)-COUNT_BIG(DISTINCT row_no)*MAX(CASE WHEN table_code=''t16b'' THEN 5 ELSE 2 END) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,table_code,cohort_year,profitability,sales_group,measure ORDER BY row_no) occurrence
      FROM raw.ipo_stat) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(solar_electricity) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,country,calendar_year ORDER BY row_no) occurrence
      FROM raw.energy) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(annual_wage) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,survey_year,soc_edition,soc ORDER BY row_no) occurrence
      FROM raw.employment) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       CAST(0 AS bigint) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,soc2010,soc2018 ORDER BY row_no) occurrence
      FROM raw.soc_link) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(DISTINCT row_no) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(score) AS null_values,
       COUNT_BIG(*)-COUNT_BIG(DISTINCT row_no)*MAX(3) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,soc,dimension ORDER BY row_no) occurrence
      FROM raw.occupation_score) AS d GROUP BY parse_id
UNION ALL
SELECT parse_id,COUNT_BIG(*) AS facts,COUNT_BIG(*) AS source_rows,
       COUNT_BIG(CASE WHEN occurrence>1 THEN 1 END) AS duplicate_keys,
       COUNT_BIG(*)-COUNT_BIG(score) AS null_values,
       CAST(0 AS bigint) AS measure_gap
FROM (SELECT *,ROW_NUMBER() OVER(PARTITION BY parse_id,soc ORDER BY row_no) occurrence
      FROM raw.ai_exposure) AS d GROUP BY parse_id');

EXEC(N'CREATE VIEW quality.validation_result AS
SELECT r.run_id,r.mode,r.state,r.started_utc,r.ended_utc,
       DATEDIFF_BIG(millisecond,r.started_utc,r.ended_utc) duration_ms,
       r.result_snapshot_id,r.failure_code,t.requested_id,i.logical_name AS requested_name,
       v.asset_id,v.rule_name,v.passed,v.detail,COALESCE(q.rejected_rows,0) rejected_rows
FROM ingest.run r
LEFT JOIN quality.refresh_attempt t ON t.run_id=r.run_id
LEFT JOIN ingest.source_input i ON i.input_id=t.requested_id
LEFT JOIN quality.validation v ON r.run_id=v.run_id
LEFT JOIN (SELECT run_id,asset_id,COUNT_BIG(*) rejected_rows FROM quality.rejection
           GROUP BY run_id,asset_id) q ON q.run_id=r.run_id AND q.asset_id=v.asset_id');

EXEC(N'CREATE VIEW quality.source_status AS
WITH latest AS (
 SELECT TOP (1) snapshot_id,parent_id FROM ingest.snapshot WHERE sealed_utc IS NOT NULL ORDER BY snapshot_id DESC
), expected AS (
 SELECT requested_id,MIN(s.snapshot_id) first_id FROM ingest.selection s JOIN ingest.snapshot v
 ON v.snapshot_id=s.snapshot_id WHERE v.sealed_utc IS NOT NULL GROUP BY requested_id
), base AS (
 SELECT l.snapshot_id,COALESCE(e.requested_id,pp.requested_id) requested_id,
        COALESCE(cur.provider,i.provider) provider,i.logical_name,cur.parse_id,
        cur.destination,cur.resolution,cur.source_rows,cur.parser_version,
        origin.source_rows AS baseline_rows,prior.source_rows AS previous_rows,
        COALESCE(pp.allow_empty,CONVERT(bit,CASE WHEN origin.resolution=''empty'' THEN 1 ELSE 0 END)) allow_empty,
        pp.min_rows,COALESCE(pp.max_age_days,policy.max_age_days) max_age_days,
        policy.owner_name,COALESCE(policy.change_pct,20) change_pct,
        times.imported_utc,times.retrieved_utc,times.last_refresh_utc,
        attempt.run_id AS last_attempt_id,attempt.state AS last_attempt_state,
        attempt.failure_code,attempt.ended_utc AS last_attempt_end,
        COALESCE(rej.rejected_rows,0) AS last_rejected_rows
 FROM expected e FULL JOIN quality.partition_policy pp ON pp.requested_id=e.requested_id
 CROSS JOIN latest l
 JOIN ingest.source_input i ON i.input_id=COALESCE(e.requested_id,pp.requested_id)
 LEFT JOIN ingest.refresh_scope cur ON cur.snapshot_id=l.snapshot_id AND cur.requested_id=i.input_id
 LEFT JOIN ingest.refresh_scope origin ON origin.snapshot_id=e.first_id AND origin.requested_id=i.input_id
 LEFT JOIN ingest.refresh_scope prior ON prior.snapshot_id=l.parent_id AND prior.requested_id=i.input_id
 LEFT JOIN quality.freshness_policy policy ON policy.provider=COALESCE(cur.provider,i.provider)
 OUTER APPLY (
  SELECT MAX(a.imported_utc) imported_utc, MAX(a.retrieved_utc) retrieved_utc,
         MAX(CASE WHEN r.mode=''refresh'' AND ISNULL(rv.input_mode,'''')<>''reparse'' THEN r.ended_utc END) last_refresh_utc
  FROM ingest.parsed_asset p JOIN ingest.acquisition a ON p.asset_id=a.asset_id
  JOIN ingest.run r ON a.run_id=r.run_id LEFT JOIN lineage.refresh_revision rv ON rv.run_id=r.run_id
  WHERE p.parse_id=cur.parse_id AND r.state=''validated''
 ) times
 OUTER APPLY (
  SELECT TOP (1) r.run_id,r.state,r.failure_code,r.ended_utc
  FROM quality.refresh_attempt a JOIN ingest.run r ON r.run_id=a.run_id
  WHERE a.requested_id=i.input_id ORDER BY a.run_id DESC
 ) attempt
 OUTER APPLY (SELECT COUNT_BIG(*) rejected_rows FROM quality.rejection q WHERE q.run_id=attempt.run_id) rej
 WHERE ISNULL(pp.required,1)=1 OR cur.parse_id IS NOT NULL
)
SELECT *,DATEDIFF_BIG(second,retrieved_utc,SYSUTCDATETIME())/86400 AS source_age_days,
       DATEADD(day,max_age_days,retrieved_utc) AS due_utc,
       CASE WHEN parse_id IS NULL THEN ''MISSING''
            WHEN retrieved_utc IS NULL THEN ''UNKNOWN''
            WHEN retrieved_utc>SYSUTCDATETIME() THEN ''INVALID_DATE''
            WHEN max_age_days IS NULL THEN ''MANUAL''
            WHEN DATEADD(day,max_age_days,retrieved_utc)<SYSUTCDATETIME() THEN ''STALE''
            ELSE ''FRESH'' END AS freshness
FROM base');

EXEC(N'CREATE VIEW research.data_health AS
WITH checked AS (
 SELECT s.*,ISNULL(f.facts,0) AS fact_count,ISNULL(f.source_rows,0) AS observed_rows,
        ISNULL(f.duplicate_keys,0) AS duplicate_keys,ISNULL(f.null_values,0) AS null_values,
        ISNULL(f.measure_gap,0) AS measure_gap,
        CONVERT(decimal(18,2),100.0*(s.source_rows-s.baseline_rows)/NULLIF(s.baseline_rows,0)) AS row_change_pct
 FROM quality.source_status s LEFT JOIN quality.fact_profile f ON f.parse_id=s.parse_id
), classified AS (
 SELECT *,CASE WHEN parse_id IS NULL THEN ''MISSING''
               WHEN observed_rows<>source_rows OR measure_gap<>0 OR source_rows<min_rows THEN ''INCOMPLETE''
               WHEN duplicate_keys>0 THEN ''DUPLICATE''
               WHEN source_rows=0 AND allow_empty=0 THEN ''EMPTY''
               WHEN source_rows=0 THEN ''EXPECTED_EMPTY''
               WHEN ABS(row_change_pct)>=change_pct THEN ''ROW_CHANGE''
               ELSE ''PASS'' END AS quality_status
 FROM checked
)
SELECT snapshot_id,provider,logical_name,
       CASE WHEN quality_status IN (''MISSING'',''DUPLICATE'',''INCOMPLETE'',''EMPTY'') THEN quality_status
            WHEN last_attempt_state=''failed'' THEN ''REFRESH_FAILED''
            WHEN quality_status=''ROW_CHANGE'' THEN quality_status
            WHEN freshness IN (''STALE'',''INVALID_DATE'') THEN freshness
            WHEN quality_status=''EXPECTED_EMPTY'' THEN quality_status
            WHEN freshness=''FRESH'' THEN ''HEALTHY''
            ELSE freshness END AS health_status,
       quality_status,freshness,source_rows,observed_rows,fact_count,duplicate_keys,null_values,
       measure_gap,baseline_rows,previous_rows,row_change_pct,change_pct,min_rows,allow_empty,
       retrieved_utc,source_age_days,max_age_days,due_utc,imported_utc,last_refresh_utc,
       last_attempt_id,last_attempt_state,last_attempt_end,failure_code,last_rejected_rows,
       destination,resolution,parser_version,requested_id,parse_id,owner_name
FROM classified');

GRANT SELECT ON OBJECT::research.data_health TO research_builder;
GRANT SELECT ON OBJECT::quality.source_status TO research_builder;
GRANT SELECT ON OBJECT::quality.validation_result TO research_builder;
GRANT SELECT ON OBJECT::quality.freshness_policy TO research_builder;
