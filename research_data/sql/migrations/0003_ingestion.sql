-- Run and staging records survive a failed publication. Only procedures can write.
ALTER TABLE ingest.run ADD failure_code varchar(48) NULL, result_snapshot_id bigint NULL
    REFERENCES ingest.snapshot(snapshot_id);
ALTER TABLE ingest.parsed_asset ADD destination sysname NOT NULL, normalized_hash binary(32) NOT NULL;

EXEC(N'CREATE PROCEDURE ingest.begin_run @mode varchar(10), @revision varchar(64)
AS
BEGIN
    SET NOCOUNT ON;
    INSERT ingest.run(mode,state,code_revision) OUTPUT inserted.run_id
    VALUES (@mode,''loading'',@revision);
END');

EXEC(N'CREATE PROCEDURE ingest.capture
    @run bigint, @provider varchar(40), @name nvarchar(300), @params nvarchar(max),
    @payload varbinary(max), @media varchar(100), @retrieved datetime2(3)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @key binary(32)=HASHBYTES(''SHA2_256'',CONCAT(@name,N''|'',@params)),
            @hash binary(32)=HASHBYTES(''SHA2_256'',@payload), @input int, @asset bigint;
    BEGIN TRANSACTION;
    IF NOT EXISTS (SELECT 1 FROM ingest.run WITH (UPDLOCK) WHERE run_id=@run AND state=''loading'')
        THROW 51100,''Inactive run'',1;
    SELECT @input=input_id FROM ingest.source_input WITH (UPDLOCK,HOLDLOCK)
        WHERE provider=@provider AND request_key=@key;
    IF @input IS NULL
    BEGIN
        INSERT ingest.source_input(provider,request_key,logical_name,parameters)
            VALUES (@provider,@key,@name,@params);
        SET @input=SCOPE_IDENTITY();
    END
    SELECT @asset=asset_id FROM ingest.asset WITH (UPDLOCK,HOLDLOCK)
        WHERE input_id=@input AND content_hash=@hash;
    IF @asset IS NULL
    BEGIN
        INSERT ingest.asset(input_id,content_hash,payload,media_type)
            VALUES (@input,@hash,@payload,@media);
        SET @asset=SCOPE_IDENTITY();
    END
    IF NOT EXISTS (SELECT 1 FROM ingest.acquisition WHERE run_id=@run AND asset_id=@asset)
        INSERT ingest.acquisition(run_id,asset_id,retrieved_utc) VALUES (@run,@asset,@retrieved);
    COMMIT;
    SELECT @input, @asset;
END');

EXEC(N'CREATE PROCEDURE ingest.stage_batch @run bigint, @asset bigint, @offset bigint, @batch nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    IF NOT EXISTS (SELECT 1 FROM ingest.run WITH (UPDLOCK) WHERE run_id=@run AND state=''loading'')
        THROW 51100,''Inactive run'',1;
    INSERT stage.input_row(run_id,asset_id,row_no,row_json)
    SELECT @run,@asset,@offset+CONVERT(bigint,[key])+1,value FROM OPENJSON(@batch);
    COMMIT;
END');

EXEC(N'CREATE PROCEDURE ingest.fail_run @run bigint, @asset bigint, @row bigint, @code varchar(48)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    UPDATE ingest.run SET state=''failed'',ended_utc=SYSUTCDATETIME(),failure_code=@code
        WHERE run_id=@run AND state=''loading'';
    IF @@ROWCOUNT=1
    BEGIN
        IF @asset IS NOT NULL
        BEGIN
            INSERT quality.validation VALUES (@run,@asset,''ingestion'',0,@code);
            IF @row > 0 INSERT quality.rejection VALUES (@run,@asset,@row,@code);
        END
        DELETE FROM stage.input_row WHERE run_id=@run;
    END
    COMMIT;
END');

EXEC(N'CREATE PROCEDURE ingest.publish_run @run bigint, @parent bigint, @plan nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @rc int, @latest bigint, @snapshot bigint, @hash binary(32), @manifest nvarchar(max);
    BEGIN TRANSACTION;
    EXEC @rc=sys.sp_getapplock @Resource=''research_publish'', @LockMode=''Exclusive'',
         @LockOwner=''Transaction'', @LockTimeout=15000;
    IF @rc<0 THROW 51101,''Publication lock unavailable'',1;
    IF NOT EXISTS (SELECT 1 FROM ingest.run WITH (UPDLOCK) WHERE run_id=@run AND state=''loading'')
        THROW 51100,''Inactive run'',1;
    SELECT @latest=MAX(snapshot_id) FROM ingest.snapshot WHERE sealed_utc IS NOT NULL;
    IF ISNULL(@latest,0)<>ISNULL(@parent,0) THROW 51102,''Snapshot parent changed'',1;

    DECLARE @items TABLE (
        asset bigint PRIMARY KEY, target sysname NOT NULL, parser varchar(80) NOT NULL,
        encoding varchar(40) NOT NULL, n bigint NOT NULL, facts bigint NOT NULL,
        input_id int, parse_id bigint
    );
    INSERT @items(asset,target,parser,encoding,n,facts,input_id)
        SELECT j.asset,j.target,j.parser,j.encoding,j.n,j.facts,a.input_id
        FROM OPENJSON(@plan,''$.assets'') WITH (asset bigint,target sysname,parser varchar(80),
            encoding varchar(40),n bigint,facts bigint) j
        JOIN ingest.asset a ON a.asset_id=j.asset
        JOIN ingest.acquisition q ON q.asset_id=a.asset_id AND q.run_id=@run;
    IF (SELECT COUNT(*) FROM @items)<>(SELECT COUNT(*) FROM ingest.acquisition WHERE run_id=@run)
       OR NOT EXISTS(SELECT 1 FROM @items)
        THROW 51103,''Acquisition coverage mismatch'',1;

    DECLARE @asset bigint,@target sysname,@parser varchar(80),@encoding varchar(40),
            @n bigint,@facts bigint,@parse bigint,@count bigint,@digest binary(32);
    DECLARE assets CURSOR LOCAL FAST_FORWARD FOR SELECT asset,target,parser,encoding,n,facts FROM @items;
    OPEN assets;
    FETCH NEXT FROM assets INTO @asset,@target,@parser,@encoding,@n,@facts;
    WHILE @@FETCH_STATUS=0
    BEGIN
        IF @n<>(SELECT COUNT_BIG(*) FROM stage.input_row WHERE run_id=@run AND asset_id=@asset)
           OR EXISTS(SELECT 1 FROM stage.input_row WHERE run_id=@run AND asset_id=@asset
                      AND (row_no>@n OR ISNULL(JSON_QUERY(row_json,''$[0]''),'''')=''''))
            THROW 51104,''Invalid staged row coverage'',1;
        SELECT @digest=HASHBYTES(''SHA2_256'',COALESCE(STRING_AGG(
            CONVERT(varchar(max),HASHBYTES(''SHA2_256'',row_json),2),'''')
            WITHIN GROUP (ORDER BY row_no),''''))
        FROM stage.input_row WHERE run_id=@run AND asset_id=@asset;
        SET @parse=NULL;
        SELECT @parse=parse_id FROM ingest.parsed_asset
            WHERE asset_id=@asset AND parser_version=@parser AND encoding_name=@encoding;
        IF @parse IS NULL
        BEGIN
            INSERT ingest.parsed_asset(asset_id,parser_version,encoding_name,source_rows,destination,normalized_hash)
            VALUES (@asset,@parser,@encoding,@n,@target,@digest);
            SET @parse=SCOPE_IDENTITY();
            -- Each source position holds an array of one or more normalized facts.
            -- Only the twelve reviewed targets are accepted.
            IF @target=''series_observation''
            BEGIN
                INSERT raw.series_observation(parse_id,row_no,[series_id],[observed_on],[frequency],[adjustment],[unit],[value_token],[amount],[missing_reason])
                SELECT @parse,s.row_no,x.[series_id],x.[observed_on],x.[frequency],x.[adjustment],x.[unit],x.[value_token],x.[amount],x.[missing_reason]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([series_id] varchar(80), [observed_on] date, [frequency] varchar(16), [adjustment] varchar(32), [unit] nvarchar(100), [value_token] nvarchar(128), [amount] decimal(38,18), [missing_reason] nvarchar(100)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''sec_fact''
            BEGIN
                INSERT raw.sec_fact(parse_id,row_no,[cik],[company_name],[accession],[taxonomy],[tag],[frame_code],[unit],[period_start],[period_end],[location_code],[value_token],[amount])
                SELECT @parse,s.row_no,x.[cik],x.[company_name],x.[accession],x.[taxonomy],x.[tag],x.[frame_code],x.[unit],x.[period_start],x.[period_end],x.[location_code],x.[value_token],x.[amount]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([cik] bigint, [company_name] nvarchar(1024), [accession] varchar(32), [taxonomy] varchar(40), [tag] varchar(150), [frame_code] varchar(20), [unit] varchar(40), [period_start] date, [period_end] date, [location_code] varchar(30), [value_token] nvarchar(128), [amount] decimal(38,10)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''sec_industry''
            BEGIN
                INSERT raw.sec_industry(parse_id,row_no,[cik],[company_name],[filing_quarter],[sic])
                SELECT @parse,s.row_no,x.[cik],x.[company_name],x.[filing_quarter],x.[sic]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([cik] bigint, [company_name] nvarchar(1024), [filing_quarter] char(6), [sic] varchar(4)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''census_cell''
            BEGIN
                INSERT raw.census_cell(parse_id,row_no,[survey_year],[geography],[naics_edition],[industry_code],[industry_label],[concentration_code],[concentration_label],[variable],[value_token],[amount],[suppression_code])
                SELECT @parse,s.row_no,x.[survey_year],x.[geography],x.[naics_edition],x.[industry_code],x.[industry_label],x.[concentration_code],x.[concentration_label],x.[variable],x.[value_token],x.[amount],x.[suppression_code]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([survey_year] smallint, [geography] varchar(40), [naics_edition] smallint, [industry_code] varchar(30), [industry_label] nvarchar(1024), [concentration_code] varchar(30), [concentration_label] nvarchar(512), [variable] varchar(40), [value_token] nvarchar(128), [amount] decimal(38,10), [suppression_code] varchar(40)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''price''
            BEGIN
                INSERT raw.price(parse_id,row_no,[symbol],[traded_on],[price_basis],[currency],[close_token],[close_price],[reference_note])
                SELECT @parse,s.row_no,x.[symbol],x.[traded_on],x.[price_basis],x.[currency],x.[close_token],x.[close_price],x.[reference_note]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([symbol] varchar(40), [traded_on] date, [price_basis] varchar(20), [currency] char(3), [close_token] nvarchar(100), [close_price] decimal(38,20), [reference_note] nvarchar(2000)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''yc_company''
            BEGIN
                INSERT raw.yc_company(parse_id,row_no,[yc_id],[company_name],[batch],[team_size],[top_company],[company_status],[industry],[launched_epoch])
                SELECT @parse,s.row_no,x.[yc_id],x.[company_name],x.[batch],x.[team_size],x.[top_company],x.[company_status],x.[industry],x.[launched_epoch]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([yc_id] bigint, [company_name] nvarchar(512), [batch] nvarchar(128), [team_size] int, [top_company] bit, [company_status] nvarchar(80), [industry] nvarchar(512), [launched_epoch] bigint) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''ipo_stat''
            BEGIN
                INSERT raw.ipo_stat(parse_id,row_no,[table_code],[cohort_year],[profitability],[sales_group],[measure],[amount],[unit])
                SELECT @parse,s.row_no,x.[table_code],x.[cohort_year],x.[profitability],x.[sales_group],x.[measure],x.[amount],x.[unit]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([table_code] varchar(20), [cohort_year] smallint, [profitability] nvarchar(80), [sales_group] nvarchar(120), [measure] varchar(80), [amount] decimal(38,12), [unit] varchar(40)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''energy''
            BEGIN
                INSERT raw.energy(parse_id,row_no,[country],[iso_code],[calendar_year],[solar_electricity],[solar_share_elec])
                SELECT @parse,s.row_no,x.[country],x.[iso_code],x.[calendar_year],x.[solar_electricity],x.[solar_share_elec]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([country] nvarchar(180), [iso_code] varchar(24), [calendar_year] smallint, [solar_electricity] decimal(38,15), [solar_share_elec] decimal(38,15)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''employment''
            BEGIN
                INSERT raw.employment(parse_id,row_no,[survey_year],[soc_edition],[soc],[title],[employment],[annual_wage])
                SELECT @parse,s.row_no,x.[survey_year],x.[soc_edition],x.[soc],x.[title],x.[employment],x.[annual_wage]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([survey_year] smallint, [soc_edition] smallint, [soc] varchar(20), [title] nvarchar(512), [employment] bigint, [annual_wage] decimal(20,4)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''soc_link''
            BEGIN
                INSERT raw.soc_link(parse_id,row_no,[soc2010],[soc2018])
                SELECT @parse,s.row_no,x.[soc2010],x.[soc2018]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([soc2010] varchar(20), [soc2018] varchar(20)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''occupation_score''
            BEGIN
                INSERT raw.occupation_score(parse_id,row_no,[soc],[dimension],[score])
                SELECT @parse,s.row_no,x.[soc],x.[dimension],x.[score]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([soc] varchar(20), [dimension] varchar(40), [score] decimal(30,20)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE IF @target=''ai_exposure''
            BEGIN
                INSERT raw.ai_exposure(parse_id,row_no,[soc],[score])
                SELECT @parse,s.row_no,x.[soc],x.[score]
                FROM stage.input_row s CROSS APPLY OPENJSON(s.row_json)
                WITH ([soc] varchar(20), [score] decimal(30,20)) x
                WHERE s.run_id=@run AND s.asset_id=@asset;
                SET @count=@@ROWCOUNT;
            END
            ELSE THROW 51105,''Unknown target'',1;
            IF @count<>@facts THROW 51106,''Fact count mismatch'',1;
        END
        ELSE IF NOT EXISTS(SELECT 1 FROM ingest.parsed_asset WHERE parse_id=@parse AND
                            source_rows=@n AND destination=@target AND normalized_hash=@digest)
            THROW 51107,''Parser version conflict'',1;
        UPDATE @items SET parse_id=@parse WHERE asset=@asset;
        INSERT quality.validation VALUES (@run,@asset,''ingestion'',1,CONCAT(@n,'' source rows, '',@facts,'' facts''));
        FETCH NEXT FROM assets INTO @asset,@target,@parser,@encoding,@n,@facts;
    END
    CLOSE assets;
    DEALLOCATE assets;

    DECLARE @choices TABLE(requested int PRIMARY KEY, parsed bigint NOT NULL,
                            kind varchar(12) NOT NULL, reason nvarchar(500));
    IF (SELECT COUNT(*) FROM OPENJSON(@plan,''$.choices''))<>TRY_CONVERT(int,JSON_VALUE(@plan,''$.required''))
        THROW 51108,''Incomplete request set'',1;
    INSERT @choices
    SELECT j.requested,i.parse_id,
        CASE WHEN i.n=0 THEN ''empty'' WHEN i.input_id=j.requested THEN ''direct'' ELSE ''fallback'' END,
        CASE WHEN i.n=0 OR i.input_id<>j.requested THEN j.chain END
    FROM OPENJSON(@plan,''$.choices'') WITH (requested int, asset bigint, chain nvarchar(500), allow_empty bit) j
    JOIN @items i ON i.asset=j.asset
    WHERE (i.n>0 OR j.allow_empty=1)
      AND EXISTS (SELECT 1 FROM @items p WHERE p.input_id=j.requested AND (p.asset=i.asset OR p.n=0));
    IF @@ROWCOUNT<>CONVERT(int,JSON_VALUE(@plan,''$.required'')) OR NOT EXISTS(SELECT 1 FROM @choices)
        THROW 51108,''Incomplete request set'',1;
    INSERT @choices
        SELECT requested_id,parse_id,resolution,reason FROM ingest.selection s
        WHERE snapshot_id=@parent AND NOT EXISTS (SELECT 1 FROM @choices c WHERE c.requested=s.requested_id);
    UPDATE ingest.run SET state=''validated'',ended_utc=SYSUTCDATETIME() WHERE run_id=@run;
    IF NOT EXISTS (SELECT requested,parsed,kind,reason FROM @choices EXCEPT
                   SELECT requested_id,parse_id,resolution,reason FROM ingest.selection WHERE snapshot_id=@parent)
        SET @snapshot=@parent;
    ELSE
    BEGIN
        SET @manifest=(SELECT requested,parsed,kind,reason FROM @choices ORDER BY requested FOR JSON PATH);
        SET @hash=HASHBYTES(''SHA2_256'',CONCAT(ISNULL(@parent,0),'':'',@manifest));
        INSERT ingest.snapshot(run_id,parent_id) VALUES (@run,@parent);
        SET @snapshot=SCOPE_IDENTITY();
        INSERT ingest.selection SELECT @snapshot,requested,parsed,kind,reason FROM @choices;
        UPDATE ingest.snapshot SET manifest_hash=@hash,sealed_utc=SYSUTCDATETIME() WHERE snapshot_id=@snapshot;
    END
    UPDATE ingest.run SET result_snapshot_id=@snapshot WHERE run_id=@run;
    DELETE FROM stage.input_row WHERE run_id=@run;
    COMMIT;
    SELECT @snapshot;
END');

EXEC(N'CREATE VIEW ingest.run_status AS
SELECT run_id,mode,state,code_revision,started_utc,ended_utc,failure_code,result_snapshot_id
FROM ingest.run');
GRANT SELECT ON OBJECT::ingest.run_status TO research_loader;
GRANT EXECUTE ON OBJECT::ingest.begin_run TO research_loader;
GRANT EXECUTE ON OBJECT::ingest.capture TO research_loader;
GRANT EXECUTE ON OBJECT::ingest.stage_batch TO research_loader;
GRANT EXECUTE ON OBJECT::ingest.fail_run TO research_loader;
GRANT EXECUTE ON OBJECT::ingest.publish_run TO research_loader;
GRANT SELECT ON OBJECT::ingest.snapshot TO research_loader;
GRANT SELECT ON OBJECT::research.economic_indicator TO research_builder;

