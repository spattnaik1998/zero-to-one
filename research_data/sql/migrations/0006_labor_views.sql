EXEC(N'CREATE VIEW research.labor_input AS
SELECT s.snapshot_id,s.requested_id,i.logical_name,i.provider,i.parameters,
       p.parse_id,p.source_rows,p.destination,a.content_hash
FROM ingest.selection s
JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
JOIN ingest.source_input i ON i.input_id=s.requested_id
JOIN ingest.parsed_asset p ON p.parse_id=s.parse_id
JOIN ingest.asset a ON a.asset_id=p.asset_id AND a.input_id=i.input_id
WHERE v.sealed_utc IS NOT NULL AND p.destination IN
(''employment'',''soc_link'',''occupation_score'',''ai_exposure'')');
GRANT SELECT ON OBJECT::research.labor_input TO research_builder;

EXEC(N'CREATE VIEW research.employment AS
SELECT i.snapshot_id,i.logical_name,f.*
FROM research.labor_input i JOIN raw.employment f ON i.parse_id=f.parse_id
WHERE i.destination=''employment''');
GRANT SELECT ON OBJECT::research.employment TO research_builder;

EXEC(N'CREATE VIEW research.soc_link AS
SELECT i.snapshot_id,i.logical_name,f.*
FROM research.labor_input i JOIN raw.soc_link f ON i.parse_id=f.parse_id
WHERE i.destination=''soc_link''');
GRANT SELECT ON OBJECT::research.soc_link TO research_builder;

EXEC(N'CREATE VIEW research.occupation_score AS
SELECT i.snapshot_id,i.logical_name,f.*
FROM research.labor_input i JOIN raw.occupation_score f ON i.parse_id=f.parse_id
WHERE i.destination=''occupation_score''');
GRANT SELECT ON OBJECT::research.occupation_score TO research_builder;

EXEC(N'CREATE VIEW research.ai_exposure AS
SELECT i.snapshot_id,i.logical_name,f.*
FROM research.labor_input i JOIN raw.ai_exposure f ON i.parse_id=f.parse_id
WHERE i.destination=''ai_exposure''');
GRANT SELECT ON OBJECT::research.ai_exposure TO research_builder;
