-- Only selected inputs from sealed snapshots are visible to builders.
EXEC(N'CREATE VIEW research.market_input AS
SELECT s.snapshot_id, s.requested_id, i.logical_name, i.provider, p.parse_id,
       p.source_rows, p.destination, a.content_hash
FROM ingest.selection s
JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
JOIN ingest.source_input i ON i.input_id=s.requested_id
JOIN ingest.parsed_asset p ON p.parse_id=s.parse_id
JOIN ingest.asset a ON a.asset_id=p.asset_id AND a.input_id=i.input_id
WHERE v.sealed_utc IS NOT NULL AND p.destination IN
(''yc_company'',''census_cell'',''price'',''ipo_stat'',''energy'')');
GRANT SELECT ON OBJECT::research.market_input TO research_builder;

EXEC(N'CREATE VIEW research.yc_company AS
SELECT i.snapshot_id, i.logical_name, f.*
FROM research.market_input i JOIN raw.yc_company f ON i.parse_id=f.parse_id
WHERE i.destination=''yc_company''');
GRANT SELECT ON OBJECT::research.yc_company TO research_builder;

EXEC(N'CREATE VIEW research.census_cell AS
SELECT i.snapshot_id, i.logical_name, f.*
FROM research.market_input i JOIN raw.census_cell f ON i.parse_id=f.parse_id
WHERE i.destination=''census_cell''');
GRANT SELECT ON OBJECT::research.census_cell TO research_builder;

EXEC(N'CREATE VIEW research.price AS
SELECT i.snapshot_id, i.logical_name, f.*
FROM research.market_input i JOIN raw.price f ON i.parse_id=f.parse_id
WHERE i.destination=''price''');
GRANT SELECT ON OBJECT::research.price TO research_builder;

EXEC(N'CREATE VIEW research.ipo_stat AS
SELECT i.snapshot_id, i.logical_name, f.*
FROM research.market_input i JOIN raw.ipo_stat f ON i.parse_id=f.parse_id
WHERE i.destination=''ipo_stat''');
GRANT SELECT ON OBJECT::research.ipo_stat TO research_builder;

EXEC(N'CREATE VIEW research.energy AS
SELECT i.snapshot_id, i.logical_name, f.*
FROM research.market_input i JOIN raw.energy f ON i.parse_id=f.parse_id
WHERE i.destination=''energy''');
GRANT SELECT ON OBJECT::research.energy TO research_builder;
