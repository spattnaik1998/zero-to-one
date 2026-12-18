-- A refresh receipt is committed in the same transaction as its snapshot.
CREATE TABLE lineage.refresh_revision (
    run_id bigint PRIMARY KEY REFERENCES ingest.run(run_id),
    parent_id bigint NOT NULL REFERENCES ingest.snapshot(snapshot_id),
    snapshot_id bigint NOT NULL REFERENCES ingest.snapshot(snapshot_id),
    requested_id int NOT NULL REFERENCES ingest.source_input(input_id),
    previous_parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    current_parse_id bigint NOT NULL REFERENCES ingest.parsed_asset(parse_id),
    input_mode varchar(12) NOT NULL CHECK(input_mode IN ('full','delta','reparse','live')),
    delta_payload varbinary(max) NULL,
    delta_sha256 AS HASHBYTES('SHA2_256',delta_payload),
    unchanged bigint NOT NULL CHECK(unchanged>=0),
    recorded_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
CREATE TABLE lineage.fact_change (
    run_id bigint NOT NULL REFERENCES lineage.refresh_revision(run_id),
    change_no bigint NOT NULL,
    kind varchar(12) NOT NULL CHECK(kind IN ('added','revised','withdrawn')),
    business_key nvarchar(max) NOT NULL CHECK(ISJSON(business_key)=1),
    old_value nvarchar(max) NULL CHECK(ISJSON(old_value)=1),
    new_value nvarchar(max) NULL CHECK(ISJSON(new_value)=1),
    PRIMARY KEY(run_id,change_no)
);

EXEC(N'CREATE PROCEDURE ingest.revision_base @parent bigint,@requested int,@payload bit
AS
BEGIN
 SET NOCOUNT ON;
 DECLARE @parse bigint,@target sysname;
 SELECT @parse=parse_id,@target=destination FROM ingest.refresh_scope
 WHERE snapshot_id=@parent AND requested_id=@requested;
 IF @parse IS NULL THROW 51121,''Unknown partition'',1;
 IF @payload=1
    SELECT a.payload FROM ingest.parsed_asset p JOIN ingest.asset a ON a.asset_id=p.asset_id
    WHERE p.parse_id=@parse;
 ELSE IF @target=''series_observation'' SELECT * FROM raw.series_observation WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''sec_fact'' SELECT * FROM raw.sec_fact WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''sec_industry'' SELECT * FROM raw.sec_industry WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''census_cell'' SELECT * FROM raw.census_cell WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''price'' SELECT * FROM raw.price WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''yc_company'' SELECT * FROM raw.yc_company WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''ipo_stat'' SELECT * FROM raw.ipo_stat WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''energy'' SELECT * FROM raw.energy WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''employment'' SELECT * FROM raw.employment WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''soc_link'' SELECT * FROM raw.soc_link WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''occupation_score'' SELECT * FROM raw.occupation_score WHERE parse_id=@parse ORDER BY row_no;
 ELSE IF @target=''ai_exposure'' SELECT * FROM raw.ai_exposure WHERE parse_id=@parse ORDER BY row_no;
END');
GRANT EXECUTE ON OBJECT::ingest.revision_base TO research_loader;

EXEC(N'CREATE PROCEDURE ingest.reuse_selection @run bigint,@parent bigint,@requested int,
 @digest binary(32),@parser varchar(80),@received datetime2(3)
AS
BEGIN
 SET NOCOUNT ON;
 DECLARE @rc int,@asset bigint;
 EXEC @rc=sys.sp_getapplock @Resource=''research_publish'',@LockMode=''Exclusive'',
      @LockOwner=''Transaction'',@LockTimeout=15000;
 IF @rc<0 THROW 51101,''Publication lock unavailable'',1;
 IF @parent<>(SELECT MAX(snapshot_id) FROM ingest.snapshot WHERE sealed_utc IS NOT NULL)
    THROW 51102,''Snapshot parent changed'',1;
 SELECT @asset=p.asset_id FROM ingest.refresh_scope r JOIN ingest.parsed_asset p ON p.parse_id=r.parse_id
 WHERE r.snapshot_id=@parent AND r.requested_id=@requested AND r.content_hash=@digest AND r.parser_version=@parser;
 IF @asset IS NULL THROW 51122,''Invalid replay'',1;
 UPDATE ingest.run SET state=''validated'',result_snapshot_id=@parent,ended_utc=SYSUTCDATETIME()
 WHERE run_id=@run AND state=''loading'';
 IF @@ROWCOUNT<>1 THROW 51100,''Inactive run'',1;
 INSERT ingest.acquisition(run_id,asset_id,retrieved_utc) VALUES(@run,@asset,@received);
 INSERT quality.validation VALUES(@run,@asset,''ingestion'',1,''Reused unchanged parse'');
END');
GRANT EXECUTE ON OBJECT::ingest.reuse_selection TO research_loader;

EXEC(N'CREATE PROCEDURE ingest.record_revision @run bigint,@parent bigint,@snapshot bigint,
 @requested int,@mode varchar(12),@delta varbinary(max),@unchanged bigint,@changes nvarchar(max)
AS
BEGIN
 SET NOCOUNT ON;
 INSERT lineage.refresh_revision(run_id,parent_id,snapshot_id,requested_id,previous_parse_id,
      current_parse_id,input_mode,delta_payload,unchanged)
 SELECT @run,@parent,@snapshot,@requested,b.parse_id,a.parse_id,@mode,@delta,@unchanged
 FROM ingest.selection b JOIN ingest.selection a ON a.requested_id=b.requested_id
 JOIN ingest.run r ON r.run_id=@run AND r.result_snapshot_id=a.snapshot_id
 WHERE b.snapshot_id=@parent AND a.snapshot_id=@snapshot AND b.requested_id=@requested
   AND r.state=''validated'';
 IF @@ROWCOUNT<>1 THROW 51123,''Invalid revision scope'',1;
 INSERT lineage.fact_change
 SELECT @run,CONVERT(bigint,[key])+1,JSON_VALUE(value,''$.kind''),JSON_QUERY(value,''$.identity''),
        JSON_QUERY(value,''$.before''),JSON_QUERY(value,''$.after'')
 FROM OPENJSON(@changes);
END');
GRANT EXECUTE ON OBJECT::ingest.record_revision TO research_loader;

EXEC(N'CREATE VIEW lineage.revision_history AS
 SELECT r.run_id,r.parent_id,r.snapshot_id,r.requested_id,i.provider,i.logical_name,
 r.previous_parse_id,r.current_parse_id,r.input_mode,r.recorded_utc,r.unchanged,
 COUNT_BIG(CASE WHEN c.kind=''added'' THEN 1 END) added,
 COUNT_BIG(CASE WHEN c.kind=''revised'' THEN 1 END) revised,
 COUNT_BIG(CASE WHEN c.kind=''withdrawn'' THEN 1 END) withdrawn
 FROM lineage.refresh_revision r JOIN ingest.source_input i ON i.input_id=r.requested_id
 LEFT JOIN lineage.fact_change c ON c.run_id=r.run_id
 GROUP BY r.run_id,r.parent_id,r.snapshot_id,r.requested_id,i.provider,i.logical_name,
 r.previous_parse_id,r.current_parse_id,r.input_mode,r.recorded_utc,r.unchanged');
GRANT SELECT ON OBJECT::lineage.revision_history TO research_loader;

-- Protect historical evidence even against accidental operator DML.
EXEC(N'CREATE TRIGGER raw.freeze_series_observation ON raw.series_observation AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_sec_fact ON raw.sec_fact AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_sec_industry ON raw.sec_industry AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_census_cell ON raw.census_cell AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_price ON raw.price AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_yc_company ON raw.yc_company AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_ipo_stat ON raw.ipo_stat AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_energy ON raw.energy AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_employment ON raw.employment AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_soc_link ON raw.soc_link AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_occupation_score ON raw.occupation_score AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER raw.freeze_ai_exposure ON raw.ai_exposure AFTER INSERT,UPDATE,DELETE AS
BEGIN
 IF EXISTS (SELECT 1 FROM ingest.selection s JOIN ingest.snapshot v ON v.snapshot_id=s.snapshot_id
 JOIN (SELECT parse_id FROM inserted UNION SELECT parse_id FROM deleted) x ON x.parse_id=s.parse_id
 WHERE v.sealed_utc IS NOT NULL) THROW 51124,''Sealed facts are immutable'',1;
END');
EXEC(N'CREATE TRIGGER ingest.freeze_asset ON ingest.asset AFTER UPDATE,DELETE AS
BEGIN
 IF EXISTS(SELECT 1 FROM deleted) THROW 51125,''Immutable evidence'',1;
END');
EXEC(N'CREATE TRIGGER ingest.freeze_parsed_asset ON ingest.parsed_asset AFTER UPDATE,DELETE AS
BEGIN
 IF EXISTS(SELECT 1 FROM deleted) THROW 51125,''Immutable evidence'',1;
END');
EXEC(N'CREATE TRIGGER ingest.freeze_source_input ON ingest.source_input AFTER UPDATE,DELETE AS
BEGIN
 IF EXISTS(SELECT 1 FROM deleted) THROW 51125,''Immutable evidence'',1;
END');
EXEC(N'CREATE TRIGGER lineage.freeze_refresh_revision ON lineage.refresh_revision AFTER UPDATE,DELETE AS
BEGIN
 IF EXISTS(SELECT 1 FROM deleted) THROW 51125,''Immutable evidence'',1;
END');
EXEC(N'CREATE TRIGGER lineage.freeze_fact_change ON lineage.fact_change AFTER UPDATE,DELETE AS
BEGIN
 IF EXISTS(SELECT 1 FROM deleted) THROW 51125,''Immutable evidence'',1;
END');
