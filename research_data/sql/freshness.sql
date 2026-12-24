-- Run in the research database. Uses only research_builder views and session temp tables.
-- data_health describes the latest sealed snapshot, which may not be active.
SET NOCOUNT ON;
DROP TABLE IF EXISTS #O01Health, #O01Detail;
SELECT * INTO #O01Health FROM research.data_health OPTION (MAXDOP 1);
DECLARE @sealed bigint=(SELECT MAX(snapshot_id) FROM #O01Health),
        @active bigint=(SELECT snapshot_id FROM research.active_snapshot),
        @checked datetime2(3)=SYSUTCDATETIME();
IF @sealed IS NULL OR EXISTS (SELECT 1 FROM #O01Health WHERE snapshot_id<>@sealed)
    THROW 51201, 'Missing or inconsistent sealed snapshot. Check ingestion.', 1;
CREATE UNIQUE CLUSTERED INDEX ix_o01_requested ON #O01Health(requested_id);

-- Preserve native granularity. Latest period may contain missing values.
WITH periods AS (
    SELECT parse_id, 'Observation date' AS period_kind,
           CONVERT(varchar(20),MAX(observed_on),23) AS latest_period
    FROM research.economic_indicator WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,'Period end',CONVERT(varchar(20),MAX(period_end),23)
    FROM research.sec_frame WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,'Filing quarter',MAX(filing_quarter)
    FROM research.sec_classification WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,'Trading date',CONVERT(varchar(20),MAX(traded_on),23)
    FROM research.price WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,'Survey year',CONVERT(varchar(20),MAX(survey_year))
    FROM research.census_cell WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,'Survey year',CONVERT(varchar(20),MAX(survey_year))
    FROM research.employment WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,CASE WHEN MIN(table_code)='t16b' AND MAX(table_code)='t16b'
                              AND COUNT(cohort_year)=0 THEN 'Profitability group'
                         ELSE 'Cohort year' END,CONVERT(varchar(20),MAX(cohort_year))
    FROM research.ipo_stat WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,'Calendar year',CONVERT(varchar(20),MAX(calendar_year))
    FROM research.energy WHERE snapshot_id=@sealed GROUP BY parse_id
    UNION ALL
    SELECT parse_id,'Company launch UTC',CONVERT(varchar(20),
           DATEADD(day,CONVERT(int,MAX(launched_epoch)/86400),CONVERT(date,'19700101')),23)
    FROM research.yc_company WHERE snapshot_id=@sealed GROUP BY parse_id
)
SELECT h.*, p.period_kind, p.latest_period,
       CASE WHEN h.parse_id IS NULL THEN 'MISSING_SELECTION'
            WHEN h.source_rows=0 THEN 'NO_ROWS'
            WHEN h.destination IN ('soc_link','occupation_score','ai_exposure') THEN 'REFERENCE'
            WHEN p.period_kind='Profitability group' THEN 'GROUPED'
            WHEN p.latest_period IS NULL THEN 'NO_PERIOD'
            ELSE 'OBSERVED' END AS coverage,
       CASE WHEN h.parse_id IS NULL THEN 'NO_SELECTION'
            WHEN h.retrieved_utc IS NULL THEN 'NO_RETRIEVAL_TIME'
            WHEN h.freshness='INVALID_DATE' THEN 'CHECK_CLOCK'
            ELSE 'RECORDED' END AS retrieval_evidence,
       CASE WHEN h.max_age_days IS NOT NULL THEN 'AGE_LIMIT'
            WHEN fp.provider IS NULL THEN 'NO_POLICY'
            ELSE 'MANUAL_REVIEW' END AS policy_mode,
       CASE WHEN NULLIF(LTRIM(RTRIM(h.owner_name)),'') IS NULL THEN 1 ELSE 0 END AS needs_owner,
       CASE WHEN h.last_attempt_state='failed' THEN 1 ELSE 0 END AS failed_latest_attempt
INTO #O01Detail
FROM #O01Health h
LEFT JOIN periods p ON p.parse_id=h.parse_id
LEFT JOIN quality.freshness_policy fp ON fp.provider=h.provider
OPTION (MAXDOP 1);
CREATE UNIQUE CLUSTERED INDEX ix_o01_detail ON #O01Detail(requested_id);

SELECT @checked AS checked_utc,@active AS active_id,@sealed AS sealed_id,
       CASE WHEN @active=@sealed THEN 'ACTIVE' ELSE 'REVIEW_CANDIDATE' END AS scope_status,
       COUNT(*) AS monitored,COUNT(parse_id) AS selected,COUNT(retrieved_utc) AS dated_retrievals,
       SUM(CASE WHEN coverage='OBSERVED' THEN 1 ELSE 0 END) AS with_period,
       SUM(CASE WHEN quality_status='EXPECTED_EMPTY' THEN 1 ELSE 0 END) AS expected_empty,
       SUM(failed_latest_attempt) AS failed_latest_attempts, SUM(needs_owner) AS missing_owners
FROM #O01Detail;

SELECT provider,policy_mode,max_age_days,owner_name,COUNT(*) AS monitored,
       SUM(CASE WHEN quality_status='EXPECTED_EMPTY' THEN 1 ELSE 0 END) AS expected_empty,
       SUM(CASE WHEN freshness='UNKNOWN' THEN 1 ELSE 0 END) AS unknown_age,
       SUM(CASE WHEN freshness='STALE' THEN 1 ELSE 0 END) AS stale,
       SUM(failed_latest_attempt) AS failed_latest_attempts,SUM(needs_owner) AS missing_owners
FROM #O01Detail GROUP BY provider,policy_mode,max_age_days,owner_name ORDER BY provider,max_age_days;

SELECT snapshot_id,requested_id,parse_id,provider,logical_name,destination,resolution,
       health_status,quality_status,freshness,coverage,period_kind,latest_period,
       retrieval_evidence,imported_utc,retrieved_utc,last_refresh_utc,source_age_days,
       policy_mode,max_age_days,due_utc,owner_name,needs_owner,failed_latest_attempt,
       last_attempt_id,last_attempt_state,last_attempt_end,failure_code,last_rejected_rows,
       source_rows,fact_count
FROM #O01Detail ORDER BY failed_latest_attempt DESC,provider,logical_name,requested_id;
DROP TABLE #O01Health, #O01Detail;
