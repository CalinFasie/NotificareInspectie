/* Inventory initial import draft. Never execute against CARSM.
   Requires reviewed Inventory revision 3 and a separately authorized target.
   Applies once only; no automatic replacement or migration repair.
   Use an autocommit session, set session contexts Import.TargetDatabase and
   Import.Confirm = APPLY_INVENTORY_IMPORT_V1. Not SQL-integration verified. */
IF @@TRANCOUNT <> 0 OR (2 & @@OPTIONS) = 2
BEGIN
    RAISERROR('Import installation requires autocommit.', 16, 1);
    RETURN;
END;
IF DB_NAME() COLLATE Latin1_General_100_CI_AS = N'CARSM'
    THROW 51400, 'CARSM is forbidden.', 1;
DECLARE @target nvarchar(4000) = TRY_CONVERT(nvarchar(4000), SESSION_CONTEXT(N'VehicleCheck.Import.TargetDatabase'));
DECLARE @confirm nvarchar(4000) = TRY_CONVERT(nvarchar(4000), SESSION_CONTEXT(N'VehicleCheck.Import.Confirm'));
IF @target IS NULL OR @target COLLATE Latin1_General_100_BIN2 <> DB_NAME() COLLATE Latin1_General_100_BIN2
   OR @confirm IS NULL OR @confirm COLLATE Latin1_General_100_BIN2 <> N'APPLY_INVENTORY_IMPORT_V1'
    THROW 51400, 'Exact target and explicit confirmation required.', 1;
IF COALESCE(IS_ROLEMEMBER(N'db_owner'), 0) <> 1 AND COALESCE(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1
    THROW 51400, 'Import installation requires db_owner or sysadmin for complete metadata visibility.', 1;
IF OBJECT_ID(N'dbo.vc_inventory', N'P') IS NULL OR OBJECT_ID(N'dbo._USER_MODULE_IDENTITY', N'U') IS NULL
   OR OBJECT_ID(N'dbo._USER_MODULE_ACCESS', N'U') IS NULL
   OR OBJECT_ID(N'dbo._INVENTORY_MIGRATION_STATE', N'U') IS NULL
    THROW 51400, 'Missing Inventory prerequisites.', 1;
/* Never assume a partial installation is compatible. Report metadata and stop
   without changing tables, constraints, indexes, permissions or data. */
IF OBJECT_ID(N'dbo._INVENTORY_IMPORT_BATCH') IS NOT NULL
   OR OBJECT_ID(N'dbo._INVENTORY_IMPORT_ROW') IS NOT NULL
   OR OBJECT_ID(N'dbo.vc_inventory_import') IS NOT NULL
BEGIN
    SELECT o.name AS ObjectName, o.type_desc AS ObjectType,
           c.name AS ColumnName, TYPE_NAME(c.user_type_id) AS ColumnType,
           c.max_length AS MaxLength, c.is_nullable AS IsNullable
      FROM sys.objects AS o LEFT JOIN sys.columns AS c ON c.object_id=o.object_id
     WHERE o.schema_id=SCHEMA_ID(N'dbo') AND o.name IN
           (N'_INVENTORY_IMPORT_BATCH', N'_INVENTORY_IMPORT_ROW', N'vc_inventory_import')
     ORDER BY o.name, c.column_id;
    SELECT OBJECT_NAME(i.object_id) AS TableName, i.name AS IndexName,
           i.is_unique AS IsUnique, i.is_primary_key AS IsPrimaryKey,
           i.is_disabled AS IsDisabled
      FROM sys.indexes AS i WHERE i.object_id IN
           (OBJECT_ID(N'dbo._INVENTORY_IMPORT_BATCH'), OBJECT_ID(N'dbo._INVENTORY_IMPORT_ROW'));
    SELECT OBJECT_NAME(k.parent_object_id) AS TableName, k.name AS ConstraintName,
           k.type_desc AS ConstraintType, OBJECT_DEFINITION(k.object_id) AS Definition
      FROM sys.objects AS k WHERE k.parent_object_id IN
           (OBJECT_ID(N'dbo._INVENTORY_IMPORT_BATCH'), OBJECT_ID(N'dbo._INVENTORY_IMPORT_ROW'))
           AND k.type IN (N'PK', N'UQ', N'F', N'C', N'D');
    THROW 51413, 'Existing import objects may be partial or incompatible; no changes made. Inspect metadata before any separate recovery.', 1;
END;
IF NOT EXISTS (SELECT 1 FROM dbo._INVENTORY_MIGRATION_STATE WHERE Version = 1 AND ScriptRevision = 3)
    THROW 51400, 'Inventory revision 3 is required.', 1;
SET XACT_ABORT ON;
BEGIN TRY
BEGIN TRANSACTION;
CREATE TABLE dbo._INVENTORY_IMPORT_BATCH (
    ModuleName nvarchar(20) NOT NULL,
    SourceKey nvarchar(128) NOT NULL,
    FileHash binary(32) NOT NULL,
    ImportedBy int NOT NULL REFERENCES dbo._CONFIG(ConfigID),
    ImportedAt datetime2(0) NOT NULL DEFAULT SYSDATETIME(),
    [RowCount] int NOT NULL,
    CONSTRAINT PK_INVENTORY_IMPORT_BATCH PRIMARY KEY (ModuleName, SourceKey),
    CONSTRAINT UQ_INVENTORY_IMPORT_HASH UNIQUE (ModuleName, FileHash)
);
CREATE TABLE dbo._INVENTORY_IMPORT_ROW (
    ModuleName nvarchar(20) NOT NULL,
    SourceKey nvarchar(128) NOT NULL,
    SourceRow int NOT NULL,
    RowHash binary(32) NOT NULL,
    EntityID int NOT NULL,
    CONSTRAINT PK_INVENTORY_IMPORT_ROW PRIMARY KEY (ModuleName, SourceKey, SourceRow),
    CONSTRAINT FK_INVENTORY_IMPORT_ROW_BATCH FOREIGN KEY (ModuleName, SourceKey)
        REFERENCES dbo._INVENTORY_IMPORT_BATCH(ModuleName, SourceKey)
);
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._INVENTORY_IMPORT_BATCH TO public;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._INVENTORY_IMPORT_ROW TO public;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._INVENTORY_IMPORT_BATCH TO VehicleCheckInventoryClient;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._INVENTORY_IMPORT_ROW TO VehicleCheckInventoryClient;
EXEC(N'CREATE PROCEDURE dbo.vc_inventory_import
    @module nvarchar(20), @source_key nvarchar(128), @file_hash varbinary(32),
    @rows nvarchar(max), @allow_identical_rows bit = 0
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF @@TRANCOUNT <> 0 OR (2 & @@OPTIONS) = 2
    BEGIN
        RAISERROR(''Import requires autocommit and no caller transaction.'', 16, 1);
        RETURN;
    END;
    IF COALESCE(CONNECTIONPROPERTY(''auth_scheme''), N'''') NOT IN (N''NTLM'', N''KERBEROS'')
        THROW 51401, ''Windows authentication required.'', 1;
    IF @module IS NULL OR @module NOT IN (N''EQUIPMENT'', N''SDV'')
       OR @source_key IS NULL OR LEN(LTRIM(RTRIM(@source_key))) = 0 OR @file_hash IS NULL OR DATALENGTH(@file_hash) <> 32
       OR ISJSON(@rows) <> 1 OR LEFT(LTRIM(@rows), 1) <> N''[''
       OR @allow_identical_rows IS NULL
        THROW 51402, ''Invalid import request.'', 1;
    IF DB_NAME() COLLATE Latin1_General_100_CI_AS = N''CARSM''
        THROW 51403, ''CARSM is forbidden.'', 1;
    DECLARE @count int = (SELECT COUNT(*) FROM OPENJSON(@rows));
    IF @count = 0 OR @count > 5000 OR EXISTS (SELECT 1 FROM OPENJSON(@rows) WHERE type <> 5)
        THROW 51404, ''Invalid batch size or row.'', 1;
    DECLARE @items TABLE (ordinal int PRIMARY KEY, source_row int NOT NULL UNIQUE,
                          item nvarchar(max) NOT NULL, row_hash binary(32) NOT NULL);
    INSERT @items(ordinal, source_row, item, row_hash)
    SELECT TRY_CONVERT(int, [key]), TRY_CONVERT(int, JSON_VALUE([value], ''$.row_number'')), [value],
           HASHBYTES(''SHA2_256'', CONVERT(varbinary(max), COALESCE(JSON_QUERY([value], ''$.fields''), N'''')
               + N''|'' + COALESCE(JSON_QUERY([value], ''$.inspection''), N'''')
               + N''|'' + COALESCE(JSON_VALUE([value], ''$.exit_date''), N'''')
               + N''|'' + COALESCE(JSON_VALUE([value], ''$.availability''), N'''')
               + N''|'' + COALESCE(JSON_QUERY([value], ''$.movement''), N'''')))
      FROM OPENJSON(@rows);
    IF EXISTS (SELECT 1 FROM @items WHERE source_row < 2 OR ISJSON(JSON_QUERY(item, ''$.fields'')) <> 1)
        THROW 51405, ''Invalid source row or fields.'', 1;
    IF @allow_identical_rows = 0 AND EXISTS (SELECT row_hash FROM @items GROUP BY row_hash HAVING COUNT(*) > 1)
        THROW 51406, ''Identical source rows require explicit confirmation.'', 1;
    BEGIN TRY
        BEGIN TRANSACTION;
        DECLARE @actor int, @role nvarchar(30), @lock int;
        SELECT @actor = c.ConfigID, @role = c.Role
          FROM dbo._USER_MODULE_IDENTITY AS i WITH (HOLDLOCK)
          JOIN dbo._CONFIG AS c WITH (HOLDLOCK) ON c.ConfigID = i.ConfigID
          JOIN dbo._USER_MODULE_ACCESS AS a WITH (HOLDLOCK) ON a.ConfigID = c.ConfigID
         WHERE i.LoginSid = SUSER_SID(ORIGINAL_LOGIN()) AND c.Active = 1 AND a.ModuleName = @module;
        IF @actor IS NULL OR COALESCE(@role, N'''') <> N''ADMIN''
            THROW 51407, ''Administrator and module grant required.'', 1;
        EXEC @lock = sys.sp_getapplock @Resource = N''VehicleCheck.Inventory.Import'',
             @LockMode = ''Exclusive'', @LockOwner = ''Transaction'', @LockTimeout = 30000;
        IF @lock < 0 THROW 51408, ''Could not acquire import lock.'', 1;
        IF EXISTS (SELECT 1 FROM dbo._INVENTORY_IMPORT_BATCH
                    WHERE ModuleName = @module AND (SourceKey = @source_key OR FileHash = @file_hash))
            THROW 51409, ''This source or file was already imported.'', 1;
        IF EXISTS (SELECT 1 FROM @items AS i JOIN dbo._INVENTORY_IMPORT_ROW AS r
                    ON r.ModuleName = @module AND r.RowHash = i.row_hash)
            THROW 51410, ''A matching previously imported row exists; review required.'', 1;
        INSERT dbo._INVENTORY_IMPORT_BATCH(ModuleName, SourceKey, FileHash, ImportedBy, [RowCount])
        VALUES (@module, @source_key, @file_hash, @actor, @count);
        DECLARE @ordinal int = 0, @source_row int, @item nvarchar(max), @hash binary(32),
                @fields nvarchar(max), @id int, @data nvarchar(max), @inspection nvarchar(max),
                @exit nvarchar(100), @availability nvarchar(40), @movement nvarchar(max), @action nvarchar(20);
        WHILE 1 = 1
        BEGIN
            SELECT TOP (1) @ordinal = ordinal, @source_row = source_row, @item = item, @hash = row_hash
              FROM @items WHERE ordinal >= @ordinal ORDER BY ordinal;
            IF @@ROWCOUNT = 0 BREAK;
            SET @ordinal = @ordinal + 1;
            SET @fields = JSON_QUERY(@item, ''$.fields'');
            SET @exit = JSON_VALUE(@item, ''$.exit_date'');
            SET @inspection = JSON_QUERY(@item, ''$.inspection'');
            SET @availability = JSON_VALUE(@item, ''$.availability'');
            SET @movement = JSON_QUERY(@item, ''$.movement'');
            SET @id = NULL;
            EXEC dbo.vc_inventory @module = @module, @action = N''add'', @data = @fields,
                 @result_id = @id OUTPUT, @suppress_result = 1;
            IF @id IS NULL THROW 51411, ''Import did not receive an identifier.'', 1;
            IF @module = N''EQUIPMENT'' AND @inspection IS NOT NULL
            BEGIN
                SET @data = (SELECT @id AS id, JSON_QUERY(@inspection) AS fields FOR JSON PATH, WITHOUT_ARRAY_WRAPPER);
                EXEC dbo.vc_inventory @module = @module, @action = N''inspection'', @data = @data, @suppress_result = 1;
            END;
            IF @module = N''SDV''
            BEGIN
                IF @availability NOT IN (N''UNCONFIRMED'', N''AVAILABLE'', N''UNAVAILABLE'', N''HANDED_OUT'')
                   OR @availability IS NULL THROW 51412, ''Invalid import availability.'', 1;
                IF (@movement IS NULL AND @availability = N''HANDED_OUT'')
                   OR (@movement IS NOT NULL AND JSON_VALUE(@movement, ''$.received_at'') IS NULL AND @availability <> N''HANDED_OUT'')
                   OR (@movement IS NOT NULL AND JSON_VALUE(@movement, ''$.received_at'') IS NOT NULL AND @availability = N''HANDED_OUT'')
                    THROW 51412, ''Availability and movement conflict.'', 1;
                IF @movement IS NOT NULL OR @availability <> N''UNCONFIRMED''
                BEGIN
                    SET @data = (SELECT @id AS id, CASE WHEN @movement IS NOT NULL
                                 THEN N''AVAILABLE'' ELSE @availability END AS availability FOR JSON PATH, WITHOUT_ARRAY_WRAPPER);
                    EXEC dbo.vc_inventory @module = @module, @action = N''availability'', @data = @data, @suppress_result = 1;
                END;
                IF @movement IS NOT NULL
                BEGIN
                    SET @data = JSON_MODIFY(@movement, ''$.id'', @id);
                    EXEC dbo.vc_inventory @module = @module, @action = N''handover'', @data = @data, @suppress_result = 1;
                    IF JSON_VALUE(@movement, ''$.received_at'') IS NOT NULL
                    BEGIN
                        SET @data = (SELECT @id AS id, JSON_VALUE(@movement, ''$.received_at'') AS received_at
                                     FOR JSON PATH, WITHOUT_ARRAY_WRAPPER);
                        EXEC dbo.vc_inventory @module = @module, @action = N''receive'', @data = @data, @suppress_result = 1;
                        IF @availability <> N''AVAILABLE''
                        BEGIN
                            SET @data = (SELECT @id AS id, @availability AS availability FOR JSON PATH, WITHOUT_ARRAY_WRAPPER);
                            EXEC dbo.vc_inventory @module = @module, @action = N''availability'', @data = @data, @suppress_result = 1;
                        END;
                    END;
                END;
            END;
            IF @exit IS NOT NULL
            BEGIN
                SET @data = (SELECT @id AS id, @exit AS exit_date FOR JSON PATH, WITHOUT_ARRAY_WRAPPER);
                EXEC dbo.vc_inventory @module = @module, @action = N''set_exit'', @data = @data, @suppress_result = 1;
            END;
            INSERT dbo._INVENTORY_IMPORT_ROW(ModuleName, SourceKey, SourceRow, RowHash, EntityID)
            VALUES (@module, @source_key, @source_row, @hash, @id);
        END;
        COMMIT TRANSACTION;
        SELECT @count AS ImportedCount;
    END TRY
    BEGIN CATCH
        IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;
END');
GRANT EXECUTE ON dbo.vc_inventory_import TO VehicleCheckInventoryClient;
COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
