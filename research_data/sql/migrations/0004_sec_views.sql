-- Builder access is limited to SEC data selected by sealed research snapshots.
EXEC(N'CREATE VIEW research.sec_input AS
SELECT s.snapshot_id, s.requested_id, i.logical_name, p.parse_id, p.source_rows,
       p.destination, a.content_hash
FROM ingest.selection s
JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
JOIN ingest.source_input i ON i.input_id=s.requested_id
JOIN ingest.parsed_asset p ON p.parse_id=s.parse_id
JOIN ingest.asset a ON a.asset_id=p.asset_id AND a.input_id=i.input_id
WHERE v.sealed_utc IS NOT NULL AND i.provider=''SEC''
AND p.destination IN (''sec_fact'',''sec_industry'')');

EXEC(N'CREATE VIEW research.sec_frame AS
SELECT i.snapshot_id, i.logical_name, f.*
FROM research.sec_input i JOIN raw.sec_fact f ON i.parse_id=f.parse_id
WHERE i.destination=''sec_fact''');

EXEC(N'CREATE VIEW research.sec_classification AS
SELECT i.snapshot_id, i.logical_name, c.*
FROM research.sec_input i JOIN raw.sec_industry c ON i.parse_id=c.parse_id
WHERE i.destination=''sec_industry''');

GRANT SELECT ON OBJECT::research.sec_input TO research_builder;
GRANT SELECT ON OBJECT::research.sec_frame TO research_builder;
GRANT SELECT ON OBJECT::research.sec_classification TO research_builder;
