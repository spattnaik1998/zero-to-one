-- A validated ingestion is not automatically the builder default.
CREATE TABLE research.snapshot_approval (
 snapshot_id bigint PRIMARY KEY REFERENCES ingest.snapshot(snapshot_id),
 evidence_hash binary(32) NOT NULL,
 approved_by sysname NOT NULL DEFAULT ORIGINAL_LOGIN(),
 approved_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
CREATE TABLE research.snapshot_activation (
 activation_id bigint IDENTITY PRIMARY KEY,
 snapshot_id bigint NOT NULL REFERENCES research.snapshot_approval(snapshot_id),
 previous_id bigint NULL REFERENCES research.snapshot_approval(snapshot_id),
 changed_by sysname NOT NULL DEFAULT ORIGINAL_LOGIN(),
 changed_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
EXEC(N'CREATE VIEW research.active_snapshot AS
 SELECT TOP(1) a.activation_id,a.snapshot_id,a.previous_id,a.changed_utc,p.evidence_hash
 FROM research.snapshot_activation a JOIN research.snapshot_approval p ON p.snapshot_id=a.snapshot_id
 ORDER BY activation_id DESC');
GRANT SELECT ON OBJECT::research.active_snapshot TO research_builder;

EXEC(N'CREATE PROCEDURE research.activate_snapshot
 @target bigint,@expected bigint,@evidence binary(32)=NULL
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 BEGIN TRANSACTION;
 DECLARE @lock int,@current bigint;
 EXEC @lock=sys.sp_getapplock @Resource=''research_activation'',@LockMode=''Exclusive'',
     @LockOwner=''Transaction'',@LockTimeout=15000;
 IF @lock<0 THROW 51130,''Activation lock unavailable'',1;
 SELECT @current=snapshot_id FROM research.active_snapshot;
 IF ISNULL(@current,0)<>ISNULL(@expected,0) THROW 51131,''Active snapshot changed'',1;
 IF NOT EXISTS(SELECT 1 FROM ingest.snapshot WHERE snapshot_id=@target AND sealed_utc IS NOT NULL)
    THROW 51132,''Snapshot is not sealed'',1;
 IF NOT EXISTS(SELECT 1 FROM research.snapshot_approval WHERE snapshot_id=@target)
 BEGIN
    IF @evidence IS NULL THROW 51133,''Not previously approved'',1;
    INSERT research.snapshot_approval(snapshot_id,evidence_hash) VALUES(@target,@evidence);
 END;
 IF @current IS NULL OR @target<>@current
    INSERT research.snapshot_activation(snapshot_id,previous_id) VALUES(@target,@current);
 COMMIT;
END');
EXEC(N'CREATE TRIGGER research.freeze_approval ON research.snapshot_approval AFTER UPDATE,DELETE AS
 BEGIN THROW 51134,''Approval history is immutable'',1; END');
EXEC(N'CREATE TRIGGER research.freeze_activation ON research.snapshot_activation AFTER UPDATE,DELETE AS
 BEGIN THROW 51135,''Activation history is immutable'',1; END');
