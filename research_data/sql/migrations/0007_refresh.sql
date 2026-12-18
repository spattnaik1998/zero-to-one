-- The loader can enumerate logical partitions without access to payloads or raw tables.
EXEC(N'CREATE VIEW ingest.refresh_scope AS
SELECT s.snapshot_id,s.requested_id,s.parse_id,s.resolution,s.reason,
       i.provider AS requested_provider,i.logical_name,i.parameters,
       actual.provider,p.destination,p.parser_version,p.encoding_name,
       p.source_rows,a.media_type,a.content_hash
FROM ingest.selection s
JOIN ingest.snapshot v ON s.snapshot_id=v.snapshot_id
JOIN ingest.source_input i ON i.input_id=s.requested_id
JOIN ingest.parsed_asset p ON p.parse_id=s.parse_id
JOIN ingest.asset a ON a.asset_id=p.asset_id
JOIN ingest.source_input actual ON actual.input_id=a.input_id
WHERE v.sealed_utc IS NOT NULL');
GRANT SELECT ON OBJECT::ingest.refresh_scope TO research_loader;

-- Check a replacement frame against inherited frames before the atomic publish.
EXEC(N'CREATE PROCEDURE ingest.check_sec_refresh @run bigint,@parent bigint,@requested int
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (
        SELECT 1 FROM stage.input_row t
        CROSS APPLY OPENJSON(t.row_json) WITH
          (cik bigint,accession varchar(64),period_start date,period_end date,
           taxonomy varchar(64),tag varchar(256),unit varchar(64)) x
        JOIN raw.sec_fact f ON f.cik=x.cik AND f.accession=x.accession
          AND f.period_end=x.period_end AND (f.period_start=x.period_start OR
              (f.period_start IS NULL AND x.period_start IS NULL))
          AND f.taxonomy=x.taxonomy AND f.tag=x.tag AND f.unit=x.unit
        JOIN ingest.selection s ON s.parse_id=f.parse_id
        WHERE t.run_id=@run AND s.snapshot_id=@parent AND s.requested_id<>@requested
    ) THROW 51120,''Duplicate SEC fact in inherited frame'',1;
END');
GRANT EXECUTE ON OBJECT::ingest.check_sec_refresh TO research_loader;

-- Only the historical empty FRED headers may be reused as BLS fallback evidence.
EXEC(N'CREATE VIEW ingest.refresh_empty AS
SELECT s.snapshot_id,s.requested_id,j.[key] AS ordinal,i.logical_name,a.payload
FROM ingest.selection s
JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
CROSS APPLY OPENJSON(CASE WHEN s.resolution=''fallback'' THEN s.reason ELSE ''[]'' END) j
JOIN ingest.asset a ON a.asset_id=TRY_CONVERT(bigint,j.value)
JOIN ingest.source_input i ON i.input_id=a.input_id
WHERE v.sealed_utc IS NOT NULL AND i.provider=''FRED'' AND DATALENGTH(a.payload)<=12
AND EXISTS(SELECT 1 FROM ingest.parsed_asset p WHERE p.asset_id=a.asset_id
           AND p.destination=''series_observation'' AND p.source_rows=0)');
GRANT SELECT ON OBJECT::ingest.refresh_empty TO research_loader;
