/* Guarded inventory migration v1. PRECHECK is read-only. APPLY requires an
   explicit target database and confirmation in the same SQL session.
   SQL integration and production deployment have not been verified. */
/* RAISERROR intentionally precedes every THROW and does not honor XACT_ABORT;
   an accidental invocation cannot roll back the caller's existing transaction. */
IF @@TRANCOUNT <> 0 OR (2 & @@OPTIONS) = 2
BEGIN
    RAISERROR('51009: Inventory migration requires no caller transaction and implicit transactions off; use an autocommit session.', 16, 1);
    RETURN;
END;
/* Session values must already be Unicode. sql_variant is limited to 8,000
   bytes, so nvarchar(4000) preserves the complete original value. */
DECLARE @mode_raw sql_variant = SESSION_CONTEXT(N'VehicleCheck.Inventory.Mode');
DECLARE @target_raw sql_variant = SESSION_CONTEXT(N'VehicleCheck.Inventory.TargetDatabase');
DECLARE @confirm_raw sql_variant = SESSION_CONTEXT(N'VehicleCheck.Inventory.Confirm');
DECLARE @mode nvarchar(4000) = TRY_CONVERT(nvarchar(4000), @mode_raw);
DECLARE @target nvarchar(4000) = TRY_CONVERT(nvarchar(4000), @target_raw);
DECLARE @confirm nvarchar(4000) = TRY_CONVERT(nvarchar(4000), @confirm_raw);
IF COALESCE(CONVERT(nvarchar(128), SQL_VARIANT_PROPERTY(@mode_raw, 'BaseType')), N'') <> N'nvarchar'
   OR @mode IS NULL OR NOT (
       (DATALENGTH(@mode) = DATALENGTH(N'PRECHECK') AND @mode COLLATE Latin1_General_100_BIN2 = N'PRECHECK' COLLATE Latin1_General_100_BIN2)
       OR (DATALENGTH(@mode) = DATALENGTH(N'APPLY') AND @mode COLLATE Latin1_General_100_BIN2 = N'APPLY' COLLATE Latin1_General_100_BIN2))
    THROW 51000, 'Explicit PRECHECK or APPLY session mode required.', 1;
IF @mode = N'APPLY' AND (
   COALESCE(CONVERT(nvarchar(128), SQL_VARIANT_PROPERTY(@target_raw, 'BaseType')), N'') <> N'nvarchar'
   OR @target IS NULL OR DATALENGTH(@target) <> DATALENGTH(DB_NAME())
   OR @target COLLATE Latin1_General_100_BIN2 <> DB_NAME() COLLATE Latin1_General_100_BIN2
   OR COALESCE(CONVERT(nvarchar(128), SQL_VARIANT_PROPERTY(@confirm_raw, 'BaseType')), N'') <> N'nvarchar'
   OR @confirm IS NULL OR DATALENGTH(@confirm) <> DATALENGTH(N'APPLY_INVENTORY_V1')
   OR @confirm COLLATE Latin1_General_100_BIN2 <> N'APPLY_INVENTORY_V1' COLLATE Latin1_General_100_BIN2)
    THROW 51000, 'APPLY requires exact target database and explicit confirmation.', 1;
IF @mode = N'PRECHECK'
BEGIN
    SELECT DB_NAME() AS DatabaseName, N'PRECHECK' AS Mode,
           OBJECT_ID(N'dbo._CONFIG', N'U') AS ConfigObjectID,
           OBJECT_ID(N'dbo._INVENTORY_MIGRATION_STATE') AS MigrationStateObjectID,
           OBJECT_ID(N'dbo._USER_MODULE_ACCESS') AS AccessObjectID,
           OBJECT_ID(N'dbo._USER_MODULE_IDENTITY') AS IdentityObjectID,
           OBJECT_ID(N'dbo._EQUIPMENT') AS EquipmentObjectID,
           OBJECT_ID(N'dbo._EQUIPMENT_INSPECTIONS') AS EquipmentHistoryObjectID,
           OBJECT_ID(N'dbo._SDV') AS SdvObjectID,
           OBJECT_ID(N'dbo._SDV_MOVEMENTS') AS SdvHistoryObjectID,
           OBJECT_ID(N'dbo.vc_inventory_access') AS AccessProcedureObjectID,
           OBJECT_ID(N'dbo.vc_inventory_sdv') AS SdvProcedureObjectID,
           OBJECT_ID(N'dbo.vc_inventory') AS InventoryProcedureObjectID,
           DATABASE_PRINCIPAL_ID(N'VehicleCheckInventoryClient') AS InventoryRolePrincipalID,
           (SELECT compatibility_level FROM sys.databases WHERE database_id = DB_ID()) AS CompatibilityLevel,
           (SELECT COUNT(*) FROM sys.time_zone_info WHERE name = N'GTB Standard Time') AS BucharestTimeZoneCount,
           (SELECT COALESCE(o.principal_id, s.principal_id) FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
            WHERE o.object_id = OBJECT_ID(N'dbo._CONFIG', N'U')) AS ConfigEffectiveOwnerID,
           (SELECT principal_id FROM sys.schemas WHERE name = N'dbo') AS DboSchemaOwnerID,
           (SELECT COUNT(*) FROM sys.database_permissions p JOIN sys.objects o ON o.object_id = p.major_id
            WHERE p.class = 1 AND p.minor_id > 0 AND p.state IN ('G', 'W') AND o.schema_id = SCHEMA_ID(N'dbo')
              AND o.name IN (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE')) AS InventoryColumnGrants,
           (SELECT COUNT(*) FROM sys.database_permissions p WHERE p.state IN ('G', 'W') AND
             ((p.class = 3 AND p.major_id = SCHEMA_ID(N'dbo') AND p.permission_name IN ('ALTER', 'CONTROL', 'TAKE OWNERSHIP')) OR
              (p.class = 0 AND p.permission_name IN ('CREATE PROCEDURE', 'CREATE FUNCTION', 'ALTER ANY SCHEMA', 'CONTROL', 'IMPERSONATE', 'ALTER ANY USER', 'ALTER ANY ROLE')))) AS ElevatedGrantCount,
           (SELECT COUNT(*) FROM sys.triggers t JOIN sys.objects o ON o.object_id = t.parent_id
            WHERE o.schema_id = SCHEMA_ID(N'dbo') AND o.name IN
             (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE')) AS InventoryTriggerCount,
           (SELECT COUNT(*) FROM sys.security_predicates p JOIN sys.objects o ON o.object_id = p.target_object_id
            WHERE o.schema_id = SCHEMA_ID(N'dbo') AND o.name IN
             (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE')) AS InventorySecurityPredicateCount;
    RETURN;
END;
IF COALESCE(IS_ROLEMEMBER(N'db_owner'), 0) <> 1 AND COALESCE(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1
    THROW 51010, 'APPLY requires db_owner or sysadmin for complete metadata visibility.', 1;
SET XACT_ABORT ON;
/* Snapshot definitions and permissions; business data and role membership are excluded. */
DECLARE @signature_sql nvarchar(max) = N'DECLARE @doc nvarchar(max);
SELECT @doc = (
 SELECT o.name, o.type, USER_NAME(COALESCE(o.principal_id, s.principal_id)) AS effective_owner,
        OBJECT_DEFINITION(o.object_id) AS procedure_definition,
  JSON_QUERY((SELECT c.column_id, c.name, TYPE_NAME(c.user_type_id) AS type_name,
      c.max_length, c.precision, c.scale, c.is_nullable, c.is_identity, c.collation_name,
      c.is_rowguidcol, c.is_sparse, c.is_computed,
      CONVERT(nvarchar(128), idc.seed_value) AS identity_seed,
      CONVERT(nvarchar(128), idc.increment_value) AS identity_increment,
      OBJECT_DEFINITION(c.default_object_id) AS default_definition,
      cc.definition AS computed_definition
    FROM sys.columns c LEFT JOIN sys.computed_columns cc
      ON cc.object_id=c.object_id AND cc.column_id=c.column_id
    LEFT JOIN sys.identity_columns idc ON idc.object_id=c.object_id AND idc.column_id=c.column_id
    WHERE c.object_id=o.object_id ORDER BY c.column_id FOR JSON PATH)) AS [columns],
  JSON_QUERY((SELECT ix.name, ix.type, ix.is_unique, ix.is_primary_key, ix.is_unique_constraint,
      ix.is_disabled, ix.has_filter, ix.filter_definition,
      JSON_QUERY((SELECT ic.index_column_id, c.name, ic.key_ordinal, ic.is_descending_key, ic.is_included_column
        FROM sys.index_columns ic JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
        WHERE ic.object_id=ix.object_id AND ic.index_id=ix.index_id
        ORDER BY ic.index_column_id FOR JSON PATH)) AS [columns]
    FROM sys.indexes ix WHERE ix.object_id=o.object_id ORDER BY ix.index_id FOR JSON PATH)) AS [indexes],
  JSON_QUERY((SELECT ck.name, ck.definition, ck.is_disabled, ck.is_not_trusted
    FROM sys.check_constraints ck WHERE ck.parent_object_id=o.object_id ORDER BY ck.name FOR JSON PATH)) AS [checks],
  JSON_QUERY((SELECT fk.name, fk.is_disabled, fk.is_not_trusted, fk.delete_referential_action,
      fk.update_referential_action, OBJECT_SCHEMA_NAME(fk.referenced_object_id) AS ref_schema,
      OBJECT_NAME(fk.referenced_object_id) AS ref_table,
      JSON_QUERY((SELECT fkc.constraint_column_id, pc.name AS parent_column, rc.name AS referenced_column
        FROM sys.foreign_key_columns fkc
        JOIN sys.columns pc ON pc.object_id=fkc.parent_object_id AND pc.column_id=fkc.parent_column_id
        JOIN sys.columns rc ON rc.object_id=fkc.referenced_object_id AND rc.column_id=fkc.referenced_column_id
        WHERE fkc.constraint_object_id=fk.object_id ORDER BY fkc.constraint_column_id FOR JSON PATH)) AS [columns]
    FROM sys.foreign_keys fk WHERE fk.parent_object_id=o.object_id ORDER BY fk.name FOR JSON PATH)) AS [foreign_keys],
  JSON_QUERY((SELECT r.name AS grantee, p.permission_name, p.state, p.minor_id
    FROM sys.database_permissions p JOIN sys.database_principals r ON r.principal_id=p.grantee_principal_id
    WHERE p.class=1 AND p.major_id=o.object_id
    ORDER BY r.name, p.permission_name, p.state, p.minor_id FOR JSON PATH)) AS [role_permissions]
 FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
 WHERE o.schema_id=SCHEMA_ID(N''dbo'') AND o.name IN
   (N''_USER_MODULE_ACCESS'', N''_USER_MODULE_IDENTITY'', N''_EQUIPMENT'', N''_EQUIPMENT_INSPECTIONS'',
    N''_SDV'', N''_SDV_MOVEMENTS'', N''_INVENTORY_MIGRATION_STATE'', N''vc_inventory_access'', N''vc_inventory_sdv'', N''vc_inventory'')
 ORDER BY o.name FOR JSON PATH, INCLUDE_NULL_VALUES);
SET @doc = COALESCE(@doc, N'''') + N''|role-owner:'' + COALESCE((SELECT USER_NAME(owning_principal_id)
 FROM sys.database_principals WHERE name = N''VehicleCheckInventoryClient''), N''<missing>'');
SELECT @out = HASHBYTES(''SHA2_256'', CONVERT(varbinary(max), @doc));';
DECLARE @current_signature varbinary(32), @stored_signature varbinary(32), @stored_version int, @stored_revision int;
BEGIN TRY
BEGIN TRANSACTION;
DECLARE @lock_result int;
EXEC @lock_result = sys.sp_getapplock @Resource = N'VehicleCheck.inventory.migration.v1',
    @LockMode = N'Exclusive', @LockOwner = N'Transaction', @LockTimeout = 0;
IF @lock_result < 0 THROW 51002, 'Inventory migration lock unavailable.', 1;
IF EXISTS (SELECT 1 FROM sys.triggers t JOIN sys.objects o ON o.object_id = t.parent_id
           WHERE o.schema_id = SCHEMA_ID(N'dbo') AND o.name IN
            (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE'))
   OR EXISTS (SELECT 1 FROM sys.security_predicates p JOIN sys.objects o ON o.object_id = p.target_object_id
              WHERE o.schema_id = SCHEMA_ID(N'dbo') AND o.name IN
               (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE'))
    THROW 51011, 'Inventory triggers or security predicates require review.', 1;
IF OBJECT_ID(N'dbo._CONFIG', N'U') IS NULL OR
   COL_LENGTH(N'dbo._CONFIG', N'ConfigID') IS NULL OR COL_LENGTH(N'dbo._CONFIG', N'Username') IS NULL OR
   COL_LENGTH(N'dbo._CONFIG', N'Active') IS NULL OR COL_LENGTH(N'dbo._CONFIG', N'Role') IS NULL
    THROW 51004, 'The required dbo._CONFIG schema is missing or incompatible.', 1;
IF EXISTS (SELECT 1 FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
           WHERE o.object_id = OBJECT_ID(N'dbo._CONFIG', N'U')
             AND COALESCE(o.principal_id, s.principal_id) <> s.principal_id)
    THROW 51005, 'dbo._CONFIG must share the dbo schema owner for ownership chaining.', 1;
IF NOT EXISTS (SELECT 1 FROM sys.databases WHERE database_id = DB_ID() AND compatibility_level >= 130)
   OR NOT EXISTS (SELECT 1 FROM sys.time_zone_info WHERE name = N'GTB Standard Time')
    THROW 51006, 'Database compatibility level or Bucharest timezone unavailable.', 1;
IF OBJECT_ID(N'dbo._INVENTORY_MIGRATION_STATE', N'U') IS NOT NULL
BEGIN
    IF COL_LENGTH(N'dbo._INVENTORY_MIGRATION_STATE', N'Version') IS NULL OR
       COL_LENGTH(N'dbo._INVENTORY_MIGRATION_STATE', N'StructureSignature') IS NULL OR
       COL_LENGTH(N'dbo._INVENTORY_MIGRATION_STATE', N'ScriptRevision') IS NULL
        THROW 51003, 'Incompatible inventory migration state.', 1;
    EXEC sys.sp_executesql N'SELECT @v = Version, @s = StructureSignature, @r = ScriptRevision FROM dbo._INVENTORY_MIGRATION_STATE WHERE Version = 1',
        N'@v int OUTPUT, @s varbinary(32) OUTPUT, @r int OUTPUT', @stored_version OUTPUT, @stored_signature OUTPUT, @stored_revision OUTPUT;
    EXEC sys.sp_executesql @signature_sql, N'@out varbinary(32) OUTPUT', @current_signature OUTPUT;
    IF EXISTS (SELECT 1 FROM sys.database_permissions p JOIN sys.objects o ON o.object_id = p.major_id
               WHERE p.class = 1 AND p.minor_id > 0 AND p.state IN ('G', 'W') AND o.schema_id = SCHEMA_ID(N'dbo')
                 AND o.name IN (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE'))
        THROW 51008, 'Inventory column-level grants require security review.', 1;
    IF @stored_version IS NULL OR @stored_revision IS NULL OR @stored_revision <> 3 OR @stored_signature IS NULL OR @current_signature IS NULL OR @current_signature <> @stored_signature
       OR DATABASE_PRINCIPAL_ID(N'VehicleCheckInventoryClient') IS NULL
        THROW 51003, 'Installed inventory objects differ from recorded structure; inspect manually.', 1;
    COMMIT TRANSACTION;
    SELECT N'ALREADY_APPLIED' AS MigrationStatus, @stored_version AS Version;
    RETURN;
END;
IF OBJECT_ID(N'dbo._INVENTORY_MIGRATION_STATE') IS NOT NULL
    THROW 51003, 'An incompatible inventory state object already exists.', 1;
IF OBJECT_ID(N'dbo._USER_MODULE_ACCESS') IS NOT NULL
 OR OBJECT_ID(N'dbo._USER_MODULE_IDENTITY') IS NOT NULL
 OR OBJECT_ID(N'dbo._EQUIPMENT') IS NOT NULL
 OR OBJECT_ID(N'dbo._EQUIPMENT_INSPECTIONS') IS NOT NULL
 OR OBJECT_ID(N'dbo._SDV') IS NOT NULL
 OR OBJECT_ID(N'dbo._SDV_MOVEMENTS') IS NOT NULL
 OR OBJECT_ID(N'dbo.vc_inventory_access') IS NOT NULL
 OR OBJECT_ID(N'dbo.vc_inventory_sdv') IS NOT NULL
 OR OBJECT_ID(N'dbo.vc_inventory') IS NOT NULL
 OR DATABASE_PRINCIPAL_ID(N'VehicleCheckInventoryClient') IS NOT NULL
    THROW 51001, 'Unregistered inventory objects already exist: inspect before retrying.', 1;

CREATE TABLE dbo._USER_MODULE_ACCESS (
    ConfigID int NOT NULL,
    ModuleName nvarchar(20) NOT NULL,
    CONSTRAINT PK_USER_MODULE_ACCESS PRIMARY KEY (ConfigID, ModuleName),
    CONSTRAINT FK_USER_MODULE_CONFIG FOREIGN KEY (ConfigID) REFERENCES dbo._CONFIG(ConfigID),
    CONSTRAINT CK_USER_MODULE_NAME CHECK (ModuleName IN (N'EQUIPMENT', N'SDV'))
);

CREATE TABLE dbo._EQUIPMENT (
    EquipmentID int IDENTITY(1,1) NOT NULL PRIMARY KEY,
    Name nvarchar(250) NOT NULL,
    Brand nvarchar(200) NULL,
    SerialNumber nvarchar(250) NULL,
    InspectionType nvarchar(100) NOT NULL,
    IntervalYears nvarchar(100) NULL,
    TechnicianWorkplace nvarchar(250) NULL,
    Location nvarchar(250) NULL,
    EntryDate date NOT NULL,
    ExitDate date NULL,
    CONSTRAINT CK_EQUIPMENT_MANAGEMENT_DATES CHECK (ExitDate IS NULL OR ExitDate >= EntryDate)
);

CREATE TABLE dbo._EQUIPMENT_INSPECTIONS (
    InspectionID int IDENTITY(1,1) NOT NULL PRIMARY KEY,
    EquipmentID int NOT NULL,
    InspectionType nvarchar(100) NOT NULL,
    InspectionDate date NULL,
    DueDate date NULL,
    DocumentNumber nvarchar(200) NULL,
    Notes nvarchar(max) NULL,
    RecordedByConfigID int NOT NULL,
    RecordedAt datetime2(0) NOT NULL DEFAULT (SYSDATETIME()),
    CONSTRAINT FK_EQUIPMENT_INSPECTION_EQUIPMENT FOREIGN KEY (EquipmentID) REFERENCES dbo._EQUIPMENT(EquipmentID),
    CONSTRAINT FK_EQUIPMENT_INSPECTION_USER FOREIGN KEY (RecordedByConfigID) REFERENCES dbo._CONFIG(ConfigID),
    CONSTRAINT CK_EQUIPMENT_INSPECTION_DATES CHECK (InspectionDate IS NULL OR DueDate IS NULL OR DueDate >= InspectionDate)
);
CREATE INDEX IX_EQUIPMENT_INSPECTIONS_EQUIPMENT ON dbo._EQUIPMENT_INSPECTIONS(EquipmentID, InspectionDate DESC);

CREATE TABLE dbo._SDV (
    SDVID int IDENTITY(1,1) NOT NULL PRIMARY KEY,
    PartName nvarchar(250) NOT NULL,
    PartNumber nvarchar(1000) NOT NULL,
    Position nvarchar(250) NULL,
    Custodian nvarchar(200) NULL,
    Availability nvarchar(20) NOT NULL DEFAULT N'UNCONFIRMED',
    EntryDate date NOT NULL,
    ExitDate date NULL,
    CONSTRAINT CK_SDV_MANAGEMENT_DATES CHECK (ExitDate IS NULL OR ExitDate >= EntryDate),
    CONSTRAINT CK_SDV_AVAILABILITY CHECK (Availability IN (N'AVAILABLE', N'UNAVAILABLE', N'UNCONFIRMED'))
);

CREATE TABLE dbo._SDV_MOVEMENTS (
    MovementID int IDENTITY(1,1) NOT NULL PRIMARY KEY,
    SDVID int NOT NULL,
    Custodian nvarchar(200) NOT NULL,
    Technician nvarchar(200) NOT NULL,
    HandedAt datetime2(0) NOT NULL,
    HandedByConfigID int NOT NULL,
    HandedNotes nvarchar(max) NULL,
    ReceivedAt datetime2(0) NULL,
    ReceivedByConfigID int NULL,
    ReceivedNotes nvarchar(max) NULL,
    CONSTRAINT FK_SDV_MOVEMENT_SDV FOREIGN KEY (SDVID) REFERENCES dbo._SDV(SDVID),
    CONSTRAINT FK_SDV_MOVEMENT_HAND_USER FOREIGN KEY (HandedByConfigID) REFERENCES dbo._CONFIG(ConfigID),
    CONSTRAINT FK_SDV_MOVEMENT_RECEIVE_USER FOREIGN KEY (ReceivedByConfigID) REFERENCES dbo._CONFIG(ConfigID),
    CONSTRAINT CK_SDV_MOVEMENT_RECEIVE CHECK ((ReceivedAt IS NULL AND ReceivedByConfigID IS NULL AND ReceivedNotes IS NULL) OR
        (ReceivedAt IS NOT NULL AND ReceivedByConfigID IS NOT NULL AND ReceivedAt >= HandedAt))
);
CREATE UNIQUE INDEX UX_SDV_ONE_OPEN_MOVEMENT ON dbo._SDV_MOVEMENTS(SDVID) WHERE ReceivedAt IS NULL;
CREATE INDEX IX_SDV_MOVEMENTS_SDV ON dbo._SDV_MOVEMENTS(SDVID, HandedAt DESC);

/* Initial grants are created only for matching active users; no role implies
   module access. Existing or missing accounts require operator review. */
INSERT INTO dbo._USER_MODULE_ACCESS(ConfigID, ModuleName)
SELECT c.ConfigID, m.ModuleName
FROM dbo._CONFIG AS c
CROSS JOIN (VALUES (N'EQUIPMENT'), (N'SDV')) AS m(ModuleName)
WHERE c.Active = 1 AND LOWER(c.Username) IN (N'calin', N'itc', N'nelu', N'romeo');
INSERT INTO dbo._USER_MODULE_ACCESS(ConfigID, ModuleName)
SELECT c.ConfigID, N'SDV' FROM dbo._CONFIG AS c
WHERE c.Active = 1 AND LOWER(c.Username) = N'itp1';

/* Explicitly provisioned login SIDs: no assumption about domain or username.
   No SID mappings or role memberships are created automatically. */
CREATE TABLE dbo._USER_MODULE_IDENTITY (
    LoginSid varbinary(85) NOT NULL PRIMARY KEY,
    ConfigID int NOT NULL,
    CONSTRAINT UQ_USER_MODULE_IDENTITY_CONFIG UNIQUE (ConfigID),
    CONSTRAINT FK_USER_MODULE_IDENTITY_CONFIG FOREIGN KEY (ConfigID) REFERENCES dbo._CONFIG(ConfigID)
);
CREATE ROLE VehicleCheckInventoryClient AUTHORIZATION dbo;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._USER_MODULE_ACCESS TO VehicleCheckInventoryClient;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._USER_MODULE_IDENTITY TO VehicleCheckInventoryClient;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._EQUIPMENT TO VehicleCheckInventoryClient;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._EQUIPMENT_INSPECTIONS TO VehicleCheckInventoryClient;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._SDV TO VehicleCheckInventoryClient;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._SDV_MOVEMENTS TO VehicleCheckInventoryClient;
/* Apply only to new objects, not to the existing VehicleCheck tables.
   Verify ownership chains and column grants independently before deployment. */
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._USER_MODULE_ACCESS TO public;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._USER_MODULE_IDENTITY TO public;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._EQUIPMENT TO public;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._EQUIPMENT_INSPECTIONS TO public;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._SDV TO public;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._SDV_MOVEMENTS TO public;

/* The procedure is created dynamically to keep the draft in a single batch.
   No client identity is accepted; both auth scheme and original login are
   checked. Privileged SQL principals are outside this role-based boundary. */
EXEC(N'CREATE PROCEDURE dbo.vc_inventory_access
    @module nvarchar(20), @action nvarchar(20), @filter nvarchar(20) = NULL,
    @search nvarchar(4000) = NULL, @data nvarchar(max) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF @module IS NULL OR @module NOT IN (N''EQUIPMENT'', N''SDV'')
        THROW 51010, ''Invalid module.'', 1;
    IF COALESCE(CONNECTIONPROPERTY(''auth_scheme''), N'''') NOT IN (N''NTLM'', N''KERBEROS'')
        THROW 51011, ''Windows authentication required.'', 1;
    DECLARE @actor int, @role varchar(30);
    SELECT @actor = c.ConfigID, @role = c.Role
      FROM dbo._USER_MODULE_IDENTITY AS i
      JOIN dbo._CONFIG AS c ON c.ConfigID = i.ConfigID
     WHERE i.LoginSid = SUSER_SID(ORIGINAL_LOGIN()) AND c.Active = 1;
    IF @actor IS NULL
        THROW 51012, ''No active identity mapping.'', 1;
    IF @action = N''permissions''
    BEGIN
        SELECT ModuleName FROM dbo._USER_MODULE_ACCESS WHERE ConfigID = @actor;
        RETURN;
    END;
    IF @action = N''has_access''
    BEGIN
        SELECT CAST(CASE WHEN EXISTS (SELECT 1 FROM dbo._USER_MODULE_ACCESS
          WHERE ConfigID = @actor AND ModuleName = @module) THEN 1 ELSE 0 END AS bit);
        RETURN;
    END;
    IF @action = N''get_user_permissions''
    BEGIN
        BEGIN TRANSACTION;
        DECLARE @reader int, @reader_role varchar(30), @read_target int;
        SELECT @reader = c.ConfigID, @reader_role = c.Role
          FROM dbo._USER_MODULE_IDENTITY AS i WITH (HOLDLOCK)
          JOIN dbo._CONFIG AS c WITH (HOLDLOCK) ON c.ConfigID = i.ConfigID
         WHERE i.LoginSid = SUSER_SID(ORIGINAL_LOGIN()) AND c.Active = 1;
        IF @reader IS NULL THROW 51012, ''No active identity mapping.'', 1;
        IF COALESCE(@reader_role, N'''') <> N''ADMIN'' THROW 51013, ''Administrator required.'', 1;
        IF @data IS NULL OR ISJSON(@data) <> 1 THROW 51014, ''Invalid request.'', 1;
        SET @read_target = TRY_CONVERT(int, JSON_VALUE(@data, ''$.config_id''));
        IF @read_target IS NULL OR @read_target <= 0 THROW 51014, ''Invalid request.'', 1;
        IF NOT EXISTS (SELECT 1 FROM dbo._CONFIG WITH (HOLDLOCK) WHERE ConfigID = @read_target)
            THROW 51015, ''Target not found.'', 1;
        SELECT ModuleName FROM dbo._USER_MODULE_ACCESS WITH (HOLDLOCK) WHERE ConfigID = @read_target;
        COMMIT TRANSACTION;
        RETURN;
    END;
    IF @action = N''set_access''
    BEGIN
        BEGIN TRANSACTION;
        SET @actor = NULL;
        SET @role = NULL;
        SELECT @actor = c.ConfigID, @role = c.Role
          FROM dbo._USER_MODULE_IDENTITY AS i WITH (UPDLOCK, HOLDLOCK)
          JOIN dbo._CONFIG AS c WITH (UPDLOCK, HOLDLOCK) ON c.ConfigID = i.ConfigID
         WHERE i.LoginSid = SUSER_SID(ORIGINAL_LOGIN()) AND c.Active = 1;
        IF @actor IS NULL THROW 51012, ''No active identity mapping.'', 1;
        IF COALESCE(@role, N'''') <> N''ADMIN'' THROW 51013, ''Administrator required.'', 1;
        IF ISJSON(@data) <> 1 THROW 51014, ''Invalid request.'', 1;
        DECLARE @target int = TRY_CONVERT(int, JSON_VALUE(@data, ''$.config_id''));
        DECLARE @enabled nvarchar(5) = JSON_VALUE(@data, ''$.enabled'');
        IF @target IS NULL OR @enabled IS NULL OR @enabled NOT IN (N''true'', N''false'')
            THROW 51014, ''Invalid request.'', 1;
        IF NOT EXISTS (SELECT 1 FROM dbo._CONFIG WITH (UPDLOCK, HOLDLOCK) WHERE ConfigID = @target AND (@enabled = N''false'' OR Active = 1))
            THROW 51015, ''Target not found or inactive.'', 1;
        IF @enabled = N''true'' AND NOT EXISTS (SELECT 1 FROM dbo._USER_MODULE_ACCESS WITH (UPDLOCK, HOLDLOCK)
            WHERE ConfigID = @target AND ModuleName = @module)
            INSERT dbo._USER_MODULE_ACCESS(ConfigID, ModuleName) VALUES (@target, @module);
        IF @enabled = N''false''
            DELETE dbo._USER_MODULE_ACCESS WHERE ConfigID = @target AND ModuleName = @module;
        COMMIT TRANSACTION;
        RETURN;
    END;
    THROW 51016, ''Invalid action.'', 1;
END');
GRANT EXECUTE ON dbo.vc_inventory_access TO VehicleCheckInventoryClient;
EXEC(N'CREATE PROCEDURE dbo.vc_inventory_sdv
    @action nvarchar(20), @filter nvarchar(20) = NULL,
    @search nvarchar(4000) = NULL, @data nvarchar(max) = NULL,
    @result_id int = NULL OUTPUT, @suppress_result bit = 0
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF @action IS NULL OR @action NOT IN (N''list'', N''add'', N''edit'', N''availability'', N''handover'', N''receive'', N''history'', N''set_exit'')
        THROW 51201, ''Invalid SDV action.'', 1;
    IF COALESCE(CONNECTIONPROPERTY(''auth_scheme''), N'''') NOT IN (N''NTLM'', N''KERBEROS'')
        THROW 51202, ''Windows authentication required.'', 1;
    BEGIN TRY
        BEGIN TRANSACTION;
        DECLARE @actor int;
        SELECT @actor = c.ConfigID
          FROM dbo._USER_MODULE_IDENTITY AS i WITH (HOLDLOCK)
          JOIN dbo._CONFIG AS c WITH (HOLDLOCK) ON c.ConfigID = i.ConfigID
          JOIN dbo._USER_MODULE_ACCESS AS a WITH (HOLDLOCK) ON a.ConfigID = c.ConfigID
         WHERE i.LoginSid = SUSER_SID(ORIGINAL_LOGIN())
           AND c.Active = 1 AND a.ModuleName = N''SDV'';
        IF @actor IS NULL THROW 51203, ''SDV access denied.'', 1;
        IF @data IS NOT NULL AND (ISJSON(@data) <> 1 OR LEFT(LTRIM(@data), 1) <> N''{'')
            THROW 51204, ''Invalid JSON object.'', 1;

        IF @action = N''list''
        BEGIN
            IF @filter IS NULL OR @filter NOT IN (N''active'', N''inactive'', N''all'')
                THROW 51205, ''Invalid management filter.'', 1;
            IF @data IS NOT NULL AND (
                EXISTS (SELECT [key] FROM OPENJSON(@data) WHERE [key] IN (N''availability'', N''position'', N''technician'')
                        GROUP BY [key] HAVING COUNT(*) > 1)
                OR EXISTS (SELECT 1 FROM OPENJSON(@data) WHERE [key] IN (N''availability'', N''position'', N''technician'')
                           AND ([type] NOT IN (0, 1) OR LEN([value]) > 4000)))
                THROW 51206, ''Invalid SDV filter values.'', 1;
            DECLARE @listavailability nvarchar(30) = JSON_VALUE(@data, ''$.availability''),
                    @positionfilter nvarchar(4000) = JSON_VALUE(@data, ''$.position''),
                    @technicianfilter nvarchar(4000) = JSON_VALUE(@data, ''$.technician'');
            IF @listavailability IS NOT NULL AND @listavailability NOT IN
                (N''AVAILABLE'', N''HANDED_OUT'', N''UNAVAILABLE'', N''UNCONFIRMED'', N''NOT_APPLICABLE'')
                THROW 51206, ''Invalid availability filter.'', 1;
            SELECT s.SDVID, s.PartName, s.PartNumber, s.Position, s.Custodian, s.EntryDate, s.ExitDate,
                   v.OperationalAvailability, lastmove.Custodian AS MovementCustodian,
                   lastmove.Technician, lastmove.HandedAt, lastmove.ReceivedAt
              FROM dbo._SDV AS s
              OUTER APPLY (SELECT TOP (1) Custodian, Technician, HandedAt
                  FROM dbo._SDV_MOVEMENTS WHERE SDVID = s.SDVID AND ReceivedAt IS NULL) AS m
              OUTER APPLY (SELECT TOP (1) Custodian, Technician, HandedAt, ReceivedAt
                  FROM dbo._SDV_MOVEMENTS WHERE SDVID = s.SDVID
                  ORDER BY HandedAt DESC, MovementID DESC) AS lastmove
              CROSS APPLY (SELECT CASE WHEN s.ExitDate IS NOT NULL THEN N''NOT_APPLICABLE''
                   WHEN m.HandedAt IS NOT NULL THEN N''HANDED_OUT'' ELSE s.Availability END AS OperationalAvailability) AS v
             WHERE (@filter = N''all'' OR (@filter = N''active'' AND s.ExitDate IS NULL)
                 OR (@filter = N''inactive'' AND s.ExitDate IS NOT NULL))
               AND (COALESCE(@search, N'''') = N'''' OR CHARINDEX(@search, s.PartName) > 0 OR CHARINDEX(@search, s.PartNumber) > 0)
               AND (@listavailability IS NULL OR v.OperationalAvailability = @listavailability)
               AND (@positionfilter IS NULL OR s.Position = @positionfilter)
               AND (@technicianfilter IS NULL OR m.Technician = @technicianfilter)
             ORDER BY s.PartName, s.SDVID;
            COMMIT TRANSACTION;
            RETURN;
        END;

        IF @data IS NULL OR ISJSON(@data) <> 1 THROW 51204, ''Valid JSON data required.'', 1;
        DECLARE @today date = CONVERT(date, SYSUTCDATETIME() AT TIME ZONE ''UTC'' AT TIME ZONE ''GTB Standard Time'');
        DECLARE @id int = TRY_CONVERT(int, JSON_VALUE(@data, ''$.id'')),
                @entry date, @exit date, @oldentry date, @oldexit date, @baseavailability nvarchar(20),
                @fields nvarchar(max), @exists bit = 0, @movementid int, @handed datetime2(0);
        IF @action <> N''add''
        BEGIN
            IF @id IS NULL OR @id <= 0 THROW 51207, ''Valid SDV ID required.'', 1;
            SELECT @exists = 1, @oldentry = EntryDate, @oldexit = ExitDate, @baseavailability = Availability
              FROM dbo._SDV WITH (UPDLOCK, HOLDLOCK) WHERE SDVID = @id;
            IF @exists = 0 THROW 51208, ''SDV not found.'', 1;
            SELECT @movementid = MovementID, @handed = HandedAt
              FROM dbo._SDV_MOVEMENTS WITH (UPDLOCK, HOLDLOCK)
             WHERE SDVID = @id AND ReceivedAt IS NULL;
        END;
        IF @action = N''history''
        BEGIN
            SELECT MovementID, SDVID, Custodian, Technician, HandedAt, HandedByConfigID, HandedNotes,
                   ReceivedAt, ReceivedByConfigID, ReceivedNotes
              FROM dbo._SDV_MOVEMENTS WHERE SDVID = @id ORDER BY HandedAt DESC, MovementID DESC;
            COMMIT TRANSACTION;
            RETURN;
        END;
        IF @action IN (N''add'', N''edit'')
        BEGIN
            SET @fields = CASE WHEN @action = N''add'' THEN @data ELSE JSON_QUERY(@data, ''$.fields'') END;
            IF @fields IS NULL OR ISJSON(@fields) <> 1 THROW 51209, ''SDV fields required.'', 1;
            IF EXISTS (SELECT [key] FROM OPENJSON(@fields) GROUP BY [key] HAVING COUNT(*) > 1)
               OR EXISTS (SELECT 1 FROM OPENJSON(@fields) WHERE [key] IN (N''ExitDate'', N''Availability''))
               OR EXISTS (SELECT 1 FROM OPENJSON(@fields) WHERE [key] IN (N''PartName'', N''PartNumber'', N''Position'', N''Custodian'', N''EntryDate'')
                          AND ([type] NOT IN (0, 1) OR LEN([value]) > 4000))
                THROW 51210, ''Invalid SDV fields.'', 1;
            DECLARE @name nvarchar(4000) = JSON_VALUE(@fields, ''$.PartName''),
                    @number nvarchar(4000) = JSON_VALUE(@fields, ''$.PartNumber''),
                    @position nvarchar(4000) = JSON_VALUE(@fields, ''$.Position''),
                    @sdv_custodian nvarchar(4000) = JSON_VALUE(@fields, ''$.Custodian'');
            DECLARE @has_sdv_custodian bit = CASE WHEN EXISTS
                (SELECT 1 FROM OPENJSON(@fields) WHERE [key] = N''Custodian'') THEN 1 ELSE 0 END;
            SET @entry = TRY_CONVERT(date, JSON_VALUE(@fields, ''$.EntryDate''), 23);
            IF NULLIF(LTRIM(RTRIM(@name)), N'''') IS NULL OR LEN(@name) > 250
               OR NULLIF(LTRIM(RTRIM(@number)), N'''') IS NULL OR LEN(@number) > 1000 OR LEN(@position) > 250 OR LEN(@sdv_custodian) > 200
                THROW 51210, ''Invalid SDV fields.'', 1;
            IF @entry IS NULL OR @entry >= @today THROW 51211, ''Invalid entry date.'', 1;
            IF @action = N''edit'' AND @oldexit IS NOT NULL AND @entry > @oldexit
                THROW 51212, ''Entry date follows exit.'', 1;
            IF @action = N''edit'' AND @entry <> @oldentry AND EXISTS
               (SELECT 1 FROM dbo._SDV_MOVEMENTS WHERE SDVID = @id AND CONVERT(date, HandedAt) < @entry)
                THROW 51213, ''Entry date conflicts with movement history.'', 1;
            IF @action = N''add''
            BEGIN
                INSERT dbo._SDV(PartName, PartNumber, Position, Custodian, Availability, EntryDate, ExitDate)
                VALUES (@name, @number, @position, @sdv_custodian, N''UNCONFIRMED'', @entry, NULL);
                SET @id = CONVERT(int, SCOPE_IDENTITY());
            END
            ELSE UPDATE dbo._SDV SET PartName = @name, PartNumber = @number, Position = @position,
                Custodian = CASE WHEN @has_sdv_custodian = 1 THEN @sdv_custodian ELSE Custodian END,
                EntryDate = @entry WHERE SDVID = @id;
            COMMIT TRANSACTION;
            SET @result_id = @id;
            IF @suppress_result = 0 SELECT @id AS SDVID;
            RETURN;
        END;
        IF @action = N''availability''
        BEGIN
            DECLARE @newavailability nvarchar(4000) = JSON_VALUE(@data, ''$.availability'');
            IF @oldexit IS NOT NULL OR @movementid IS NOT NULL
                THROW 51214, ''Availability cannot change while inactive or handed out.'', 1;
            IF @newavailability IS NULL OR @newavailability NOT IN (N''AVAILABLE'', N''UNAVAILABLE'', N''UNCONFIRMED'')
                THROW 51215, ''Invalid availability.'', 1;
            UPDATE dbo._SDV SET Availability = @newavailability WHERE SDVID = @id;
            COMMIT TRANSACTION;
            SET @result_id = @id;
            IF @suppress_result = 0 SELECT @id AS SDVID;
            RETURN;
        END;
        IF @action = N''set_exit''
        BEGIN
            IF (SELECT COUNT(*) FROM OPENJSON(@data) WHERE [key] = N''exit_date'') <> 1
               OR EXISTS (SELECT 1 FROM OPENJSON(@data) WHERE [key] = N''exit_date'' AND ([type] NOT IN (0, 1) OR LEN([value]) > 4000))
                THROW 51216, ''Exit date or explicit null is required.'', 1;
            DECLARE @exittext nvarchar(4000) = JSON_VALUE(@data, ''$.exit_date'');
            SET @exit = TRY_CONVERT(date, @exittext, 23);
            IF (@exittext IS NOT NULL AND @exit IS NULL) OR (@exit IS NOT NULL AND (@exit < @oldentry OR @exit > @today))
                THROW 51217, ''Invalid exit date.'', 1;
            IF @exit IS NOT NULL AND @movementid IS NOT NULL
                THROW 51218, ''Cannot exit while handed out.'', 1;
            IF @exit IS NOT NULL AND EXISTS (SELECT 1 FROM dbo._SDV_MOVEMENTS WHERE SDVID = @id
                AND (CONVERT(date, HandedAt) > @exit OR CONVERT(date, ReceivedAt) > @exit))
                THROW 51219, ''Exit date conflicts with movement history.'', 1;
            UPDATE dbo._SDV SET ExitDate = @exit WHERE SDVID = @id;
            COMMIT TRANSACTION;
            SET @result_id = @id;
            IF @suppress_result = 0 SELECT @id AS SDVID;
            RETURN;
        END;
        IF @action = N''handover''
        BEGIN
            IF @oldexit IS NOT NULL OR @baseavailability <> N''AVAILABLE'' OR @movementid IS NOT NULL
                THROW 51220, ''SDV is not available for handover.'', 1;
            IF EXISTS (SELECT [key] FROM OPENJSON(@data) GROUP BY [key] HAVING COUNT(*) > 1)
               OR EXISTS (SELECT 1 FROM OPENJSON(@data) WHERE [key] IN
                   (N''custodian'', N''technician'', N''handed_at'', N''notes'') AND [type] NOT IN (0, 1))
                THROW 51221, ''Invalid handover fields.'', 1;
            DECLARE @custodian nvarchar(4000) = JSON_VALUE(@data, ''$.custodian''),
                    @technician nvarchar(4000) = JSON_VALUE(@data, ''$.technician''),
                    @handedtext nvarchar(4000) = JSON_VALUE(@data, ''$.handed_at''),
                    @handnotes nvarchar(max);
            SELECT @handnotes = [value] FROM OPENJSON(@data) WHERE [key] = N''notes'' AND [type] = 1;
            SET @handed = TRY_CONVERT(datetime2(0), @handedtext, 126);
            IF NULLIF(LTRIM(RTRIM(@custodian)), N'''') IS NULL OR LEN(@custodian) > 200
               OR NULLIF(LTRIM(RTRIM(@technician)), N'''') IS NULL OR LEN(@technician) > 200
               OR @handed IS NULL OR CONVERT(date, @handed) < @oldentry
               OR LEN(@handedtext) < 16 OR SUBSTRING(@handedtext, 11, 1) NOT IN (N''T'', N'' '')
               OR CHARINDEX(N''+'', SUBSTRING(@handedtext, 11, 4000)) > 0
               OR CHARINDEX(N''-'', SUBSTRING(@handedtext, 11, 4000)) > 0 OR RIGHT(@handedtext, 1) IN (N''Z'', N''z'')
                THROW 51221, ''Invalid handover fields or local time.'', 1;
            IF EXISTS (SELECT 1 FROM dbo._SDV_MOVEMENTS WHERE SDVID = @id AND ReceivedAt > @handed)
                THROW 51224, ''Handover conflicts with movement history.'', 1;
            INSERT dbo._SDV_MOVEMENTS(SDVID, Custodian, Technician, HandedAt, HandedByConfigID, HandedNotes)
            VALUES (@id, @custodian, @technician, @handed, @actor, @handnotes);
            SET @movementid = CONVERT(int, SCOPE_IDENTITY());
            COMMIT TRANSACTION;
            SET @result_id = @movementid;
            IF @suppress_result = 0 SELECT @movementid AS MovementID;
            RETURN;
        END;
        IF @action = N''receive''
        BEGIN
            IF @oldexit IS NOT NULL OR @movementid IS NULL OR @baseavailability <> N''AVAILABLE''
                THROW 51222, ''No valid open handover.'', 1;
            IF EXISTS (SELECT [key] FROM OPENJSON(@data) GROUP BY [key] HAVING COUNT(*) > 1)
               OR EXISTS (SELECT 1 FROM OPENJSON(@data) WHERE [key] IN
                   (N''received_at'', N''notes'') AND [type] NOT IN (0, 1))
                THROW 51223, ''Invalid return fields.'', 1;
            DECLARE @receivedtext nvarchar(4000) = JSON_VALUE(@data, ''$.received_at''),
                    @received datetime2(0), @receivednotes nvarchar(max);
            SELECT @receivednotes = [value] FROM OPENJSON(@data) WHERE [key] = N''notes'' AND [type] = 1;
            SET @received = TRY_CONVERT(datetime2(0), @receivedtext, 126);
            IF @received IS NULL OR @received < @handed
               OR LEN(@receivedtext) < 16 OR SUBSTRING(@receivedtext, 11, 1) NOT IN (N''T'', N'' '')
               OR CHARINDEX(N''+'', SUBSTRING(@receivedtext, 11, 4000)) > 0
               OR CHARINDEX(N''-'', SUBSTRING(@receivedtext, 11, 4000)) > 0 OR RIGHT(@receivedtext, 1) IN (N''Z'', N''z'')
                THROW 51223, ''Invalid return time.'', 1;
            UPDATE dbo._SDV_MOVEMENTS SET ReceivedAt = @received, ReceivedByConfigID = @actor, ReceivedNotes = @receivednotes
             WHERE MovementID = @movementid AND ReceivedAt IS NULL;
            IF @@ROWCOUNT <> 1 THROW 51222, ''No valid open handover.'', 1;
            COMMIT TRANSACTION;
            SET @result_id = @movementid;
            IF @suppress_result = 0 SELECT @movementid AS MovementID;
            RETURN;
        END;
    END TRY
    BEGIN CATCH
        IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;
END');
EXEC(N'CREATE PROCEDURE dbo.vc_inventory
    @module nvarchar(20), @action nvarchar(20), @filter nvarchar(20) = NULL,
    @search nvarchar(4000) = NULL, @data nvarchar(max) = NULL,
    @result_id int = NULL OUTPUT, @suppress_result bit = 0
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF @module = N''SDV''
    BEGIN
        EXEC dbo.vc_inventory_sdv @action, @filter, @search, @data, @result_id OUTPUT, @suppress_result;
        RETURN;
    END;
    IF @module IS NULL OR @module <> N''EQUIPMENT'' THROW 51101, ''Invalid module.'', 1;
    IF @action IS NULL OR @action NOT IN (N''list'', N''add'', N''edit'', N''inspection'', N''history'', N''set_exit'')
        THROW 51102, ''Invalid equipment action.'', 1;
    IF COALESCE(CONNECTIONPROPERTY(''auth_scheme''), N'''') NOT IN (N''NTLM'', N''KERBEROS'')
        THROW 51103, ''Windows authentication required.'', 1;
    BEGIN TRY
        BEGIN TRANSACTION;
        DECLARE @actor int;
        SELECT @actor = c.ConfigID
          FROM dbo._USER_MODULE_IDENTITY AS i WITH (HOLDLOCK)
          JOIN dbo._CONFIG AS c WITH (HOLDLOCK) ON c.ConfigID = i.ConfigID
          JOIN dbo._USER_MODULE_ACCESS AS a WITH (HOLDLOCK) ON a.ConfigID = c.ConfigID
         WHERE i.LoginSid = SUSER_SID(ORIGINAL_LOGIN())
           AND c.Active = 1 AND a.ModuleName = N''EQUIPMENT'';
        IF @actor IS NULL THROW 51104, ''Equipment access denied.'', 1;

        IF @action = N''list''
        BEGIN
            IF @filter IS NULL OR @filter NOT IN (N''active'', N''inactive'', N''all'')
                THROW 51105, ''Invalid management filter.'', 1;
            SELECT e.*, i.InspectionDate AS LastInspectionDate, i.DueDate AS LastDueDate
              FROM dbo._EQUIPMENT AS e
              OUTER APPLY (SELECT TOP (1) InspectionDate, DueDate
                  FROM dbo._EQUIPMENT_INSPECTIONS WHERE EquipmentID = e.EquipmentID
                  ORDER BY InspectionDate DESC, InspectionID DESC) AS i
             WHERE (@filter = N''all'' OR (@filter = N''active'' AND e.ExitDate IS NULL)
                 OR (@filter = N''inactive'' AND e.ExitDate IS NOT NULL))
               AND (COALESCE(@search, N'''') = N'''' OR
                    CHARINDEX(@search, e.Name) > 0 OR CHARINDEX(@search, COALESCE(e.Brand, N'''')) > 0
                    OR CHARINDEX(@search, COALESCE(e.SerialNumber, N'''')) > 0)
             ORDER BY e.Name, e.EquipmentID;
            COMMIT TRANSACTION;
            RETURN;
        END;

        IF ISJSON(@data) IS NULL OR ISJSON(@data) <> 1
            THROW 51106, ''Valid JSON data is required.'', 1;
        DECLARE @today date = CONVERT(date, SYSUTCDATETIME() AT TIME ZONE ''UTC'' AT TIME ZONE ''GTB Standard Time'');
        DECLARE @id int = TRY_CONVERT(int, JSON_VALUE(@data, ''$.id''));
        DECLARE @entry date, @exit date, @oldentry date, @oldexit date, @fields nvarchar(max);
        DECLARE @name nvarchar(4000), @brand nvarchar(4000), @serial nvarchar(4000),
                @type nvarchar(4000), @interval nvarchar(4000), @workplace nvarchar(4000),
                @location nvarchar(4000), @entrytext nvarchar(4000);
        DECLARE @exists bit = 0;

        IF @action <> N''add''
        BEGIN
            IF @id IS NULL OR @id <= 0 THROW 51107, ''Valid equipment ID required.'', 1;
            SELECT @exists = 1, @oldentry = EntryDate, @oldexit = ExitDate
              FROM dbo._EQUIPMENT WITH (UPDLOCK, HOLDLOCK) WHERE EquipmentID = @id;
            IF @exists = 0 THROW 51108, ''Equipment not found.'', 1;
        END;

        IF @action = N''history''
        BEGIN
            SELECT InspectionID, EquipmentID, InspectionType, InspectionDate, DueDate,
                   DocumentNumber, Notes, RecordedByConfigID, RecordedAt
              FROM dbo._EQUIPMENT_INSPECTIONS WHERE EquipmentID = @id
             ORDER BY InspectionDate DESC, InspectionID DESC;
            COMMIT TRANSACTION;
            RETURN;
        END;

        IF @action IN (N''add'', N''edit'')
        BEGIN
            SET @fields = CASE WHEN @action = N''add'' THEN @data ELSE JSON_QUERY(@data, ''$.fields'') END;
            IF @fields IS NULL OR ISJSON(@fields) <> 1 THROW 51109, ''Equipment fields required.'', 1;
            IF EXISTS (SELECT [key] FROM OPENJSON(@fields) GROUP BY [key] HAVING COUNT(*) > 1)
                THROW 51109, ''Duplicate equipment fields.'', 1;
            IF EXISTS (SELECT 1 FROM OPENJSON(@fields) WHERE [key] IN
                (N''Name'', N''Brand'', N''SerialNumber'', N''InspectionType'', N''IntervalYears'',
                 N''TechnicianWorkplace'', N''Location'', N''EntryDate'') AND [type] NOT IN (0, 1))
                THROW 51111, ''Invalid equipment field type.'', 1;
            IF EXISTS (SELECT 1 FROM OPENJSON(@fields) WHERE [key] IN
                (N''Name'', N''Brand'', N''SerialNumber'', N''InspectionType'', N''IntervalYears'',
                 N''TechnicianWorkplace'', N''Location'', N''EntryDate'') AND LEN([value]) > 4000)
                THROW 51111, ''Equipment field too long.'', 1;
            IF EXISTS (SELECT 1 FROM OPENJSON(@fields) WHERE [key] = N''ExitDate'')
                THROW 51110, ''Use set_exit to change the exit date.'', 1;
            SELECT @name = JSON_VALUE(@fields, ''$.Name''),
                   @brand = JSON_VALUE(@fields, ''$.Brand''),
                   @serial = JSON_VALUE(@fields, ''$.SerialNumber''),
                   @type = JSON_VALUE(@fields, ''$.InspectionType''),
                   @interval = JSON_VALUE(@fields, ''$.IntervalYears''),
                   @workplace = JSON_VALUE(@fields, ''$.TechnicianWorkplace''),
                   @location = JSON_VALUE(@fields, ''$.Location''),
                   @entrytext = JSON_VALUE(@fields, ''$.EntryDate'');
            SET @entry = TRY_CONVERT(date, @entrytext, 23);
            IF NULLIF(LTRIM(RTRIM(@name)), N'''') IS NULL OR LEN(@name) > 250
               OR NULLIF(LTRIM(RTRIM(@type)), N'''') IS NULL OR LEN(@type) > 100
               OR LEN(@brand) > 200 OR LEN(@serial) > 250 OR LEN(@interval) > 100
               OR LEN(@workplace) > 250 OR LEN(@location) > 250
                THROW 51111, ''Invalid equipment fields.'', 1;
            IF @entry IS NULL OR @entry >= @today THROW 51112, ''Invalid entry date.'', 1;
            IF @action = N''edit'' AND @oldexit IS NOT NULL AND @oldexit < @entry
                THROW 51113, ''Entry date follows exit date.'', 1;
            IF @action = N''edit'' AND @entry <> @oldentry AND EXISTS
               (SELECT 1 FROM dbo._EQUIPMENT_INSPECTIONS
                 WHERE EquipmentID = @id AND (InspectionDate IS NULL OR InspectionDate < @entry))
                THROW 51114, ''Entry date conflicts with inspection history.'', 1;
            IF @action = N''add''
            BEGIN
                INSERT dbo._EQUIPMENT(Name, Brand, SerialNumber, InspectionType, IntervalYears,
                                      TechnicianWorkplace, Location, EntryDate, ExitDate)
                VALUES (@name, @brand, @serial, @type, @interval, @workplace, @location, @entry, NULL);
                SET @id = CONVERT(int, SCOPE_IDENTITY());
            END
            ELSE
                UPDATE dbo._EQUIPMENT SET Name = @name, Brand = @brand, SerialNumber = @serial,
                    InspectionType = @type, IntervalYears = @interval, TechnicianWorkplace = @workplace,
                    Location = @location, EntryDate = @entry WHERE EquipmentID = @id;
            COMMIT TRANSACTION;
            SET @result_id = @id;
            IF @suppress_result = 0 SELECT @id AS EquipmentID;
            RETURN;
        END;

        IF @action = N''set_exit''
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM OPENJSON(@data) WHERE [key] = N''exit_date'')
                THROW 51115, ''Exit date must be supplied, or null to reactivate.'', 1;
            IF (SELECT COUNT(*) FROM OPENJSON(@data) WHERE [key] = N''exit_date'') <> 1
                OR EXISTS (SELECT 1 FROM OPENJSON(@data) WHERE [key] = N''exit_date''
                           AND ([type] NOT IN (0, 1) OR LEN([value]) > 4000))
                THROW 51116, ''Invalid exit date.'', 1;
            DECLARE @exittext nvarchar(4000) = JSON_VALUE(@data, ''$.exit_date'');
            SET @exit = TRY_CONVERT(date, @exittext, 23);
            IF @exittext IS NOT NULL AND @exit IS NULL THROW 51116, ''Invalid exit date.'', 1;
            IF @exit IS NOT NULL AND (@exit < @oldentry OR @exit > @today)
                THROW 51116, ''Invalid exit date.'', 1;
            IF @exit IS NOT NULL AND EXISTS (SELECT 1 FROM dbo._EQUIPMENT_INSPECTIONS
                 WHERE EquipmentID = @id AND (InspectionDate IS NULL OR InspectionDate > @exit))
                THROW 51117, ''Exit date conflicts with inspection history.'', 1;
            UPDATE dbo._EQUIPMENT SET ExitDate = @exit WHERE EquipmentID = @id;
            COMMIT TRANSACTION;
            SET @result_id = @id;
            IF @suppress_result = 0 SELECT @id AS EquipmentID;
            RETURN;
        END;

        IF @action = N''inspection''
        BEGIN
            IF @oldexit IS NOT NULL THROW 51118, ''Inactive equipment cannot be inspected.'', 1;
            SET @fields = JSON_QUERY(@data, ''$.fields'');
            IF @fields IS NULL OR ISJSON(@fields) <> 1 THROW 51119, ''Inspection fields required.'', 1;
            IF EXISTS (SELECT [key] FROM OPENJSON(@fields) GROUP BY [key] HAVING COUNT(*) > 1)
                OR EXISTS (SELECT 1 FROM OPENJSON(@fields) WHERE [key] IN
                    (N''InspectionDate'', N''DueDate'', N''InspectionType'', N''DocumentNumber'', N''Notes'')
                    AND ([type] NOT IN (0, 1) OR LEN([value]) > 4000))
                THROW 51119, ''Invalid inspection fields.'', 1;
            DECLARE @checked date = TRY_CONVERT(date, JSON_VALUE(@fields, ''$.InspectionDate''), 23),
                    @due date = TRY_CONVERT(date, JSON_VALUE(@fields, ''$.DueDate''), 23),
                    @inspectiontype nvarchar(4000) = JSON_VALUE(@fields, ''$.InspectionType''),
                    @document nvarchar(4000) = JSON_VALUE(@fields, ''$.DocumentNumber''),
                    @notes nvarchar(4000) = JSON_VALUE(@fields, ''$.Notes'');
            IF @checked IS NULL OR @due IS NULL OR @checked < @oldentry OR @due < @checked
                THROW 51120, ''Invalid inspection dates.'', 1;
            IF NULLIF(LTRIM(RTRIM(@inspectiontype)), N'''') IS NULL OR LEN(@inspectiontype) > 100 OR LEN(@document) > 200
                THROW 51121, ''Invalid inspection fields.'', 1;
            INSERT dbo._EQUIPMENT_INSPECTIONS(EquipmentID, InspectionType, InspectionDate, DueDate,
                  DocumentNumber, Notes, RecordedByConfigID)
            VALUES (@id, @inspectiontype, @checked, @due, @document, @notes, @actor);
            DECLARE @inspectionid int = CONVERT(int, SCOPE_IDENTITY());
            COMMIT TRANSACTION;
            SET @result_id = @inspectionid;
            IF @suppress_result = 0 SELECT @inspectionid AS InspectionID;
            RETURN;
        END;
    END TRY
    BEGIN CATCH
        IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;
END');
GRANT EXECUTE ON dbo.vc_inventory TO VehicleCheckInventoryClient;
CREATE TABLE dbo._INVENTORY_MIGRATION_STATE (
    Version int NOT NULL CONSTRAINT PK_INVENTORY_MIGRATION_STATE PRIMARY KEY,
    ScriptRevision int NOT NULL,
    StructureSignature varbinary(32) NOT NULL,
    AppliedAt datetime2(0) NOT NULL CONSTRAINT DF_INVENTORY_MIGRATION_STATE_AppliedAt DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_INVENTORY_MIGRATION_STATE_Version CHECK (Version = 1),
    CONSTRAINT CK_INVENTORY_MIGRATION_STATE_Revision CHECK (ScriptRevision = 3)
);
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._INVENTORY_MIGRATION_STATE TO VehicleCheckInventoryClient;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo._INVENTORY_MIGRATION_STATE TO public;
IF (SELECT COUNT(*) FROM sys.objects WHERE schema_id = SCHEMA_ID(N'dbo') AND name IN
   (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS',
    N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE', N'vc_inventory_access',
    N'vc_inventory_sdv', N'vc_inventory')) <> 10
    THROW 51007, 'Inventory object creation or metadata verification failed.', 1;
EXEC sys.sp_executesql @signature_sql, N'@out varbinary(32) OUTPUT', @current_signature OUTPUT;
IF @current_signature IS NULL THROW 51007, 'Inventory structure signature unavailable.', 1;
IF EXISTS (SELECT 1 FROM sys.triggers t JOIN sys.objects o ON o.object_id = t.parent_id
           WHERE o.schema_id = SCHEMA_ID(N'dbo') AND o.name IN
            (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE'))
   OR EXISTS (SELECT 1 FROM sys.security_predicates p JOIN sys.objects o ON o.object_id = p.target_object_id
              WHERE o.schema_id = SCHEMA_ID(N'dbo') AND o.name IN
               (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE'))
    THROW 51011, 'Inventory triggers or security predicates require review.', 1;
IF EXISTS (SELECT 1 FROM sys.database_permissions p JOIN sys.objects o ON o.object_id = p.major_id
           WHERE p.class = 1 AND p.minor_id > 0 AND p.state IN ('G', 'W') AND o.schema_id = SCHEMA_ID(N'dbo')
             AND o.name IN (N'_USER_MODULE_ACCESS', N'_USER_MODULE_IDENTITY', N'_EQUIPMENT', N'_EQUIPMENT_INSPECTIONS', N'_SDV', N'_SDV_MOVEMENTS', N'_INVENTORY_MIGRATION_STATE'))
    THROW 51008, 'Inventory column-level grants require security review.', 1;
INSERT INTO dbo._INVENTORY_MIGRATION_STATE(Version, ScriptRevision, StructureSignature) VALUES (1, 3, @current_signature);
/* INVENTORY_V1_TEST_FAULT_POINT */
COMMIT TRANSACTION;
SELECT N'APPLIED' AS MigrationStatus, 1 AS Version;
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
