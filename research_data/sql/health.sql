USE [ZeroToOneResearch];
SET NOCOUNT ON;
SELECT * FROM research.active_snapshot;
SELECT * INTO #DatasetHealth FROM research.data_health OPTION (MAXDOP 1);

SELECT snapshot_id, quality_status, freshness, COUNT(*) AS datasets,
       SUM(source_rows) AS source_rows, SUM(fact_count) AS facts,
       SUM(duplicate_keys) AS duplicates, SUM(null_values) AS nulls
FROM #DatasetHealth GROUP BY snapshot_id, quality_status, freshness;

SELECT provider, COUNT(*) AS datasets, SUM(fact_count) AS facts,
       SUM(CASE WHEN freshness='UNKNOWN' THEN 1 ELSE 0 END) AS unknown_age,
       SUM(CASE WHEN freshness='STALE' THEN 1 ELSE 0 END) AS stale,
       SUM(CASE WHEN last_attempt_state='failed' THEN 1 ELSE 0 END) AS failed
FROM #DatasetHealth GROUP BY provider ORDER BY provider;

SELECT provider,logical_name,health_status,quality_status,freshness,source_rows,
       source_age_days,max_age_days,due_utc,retrieved_utc,last_refresh_utc,
       last_attempt_state,failure_code,last_rejected_rows,baseline_rows,row_change_pct,
       duplicate_keys,null_values,parser_version,requested_id,parse_id
FROM #DatasetHealth ORDER BY health_status,provider,logical_name;

SELECT * FROM quality.validation_result WHERE state='failed' OR passed=0 ORDER BY run_id DESC;
DROP TABLE #DatasetHealth;
