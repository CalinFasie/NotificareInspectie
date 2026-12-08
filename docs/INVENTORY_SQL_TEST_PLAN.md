# Inventory SQL integration tests — not executed

Do not run the draft migration or these checks on CARSM. Provision a separate,
disposable SQL Server test instance and database, with a copy of the `_CONFIG`
schema and synthetic test users. Use Windows-integrated test identities with
individually verified SIDs; never copy production data or credentials. Keep
the migration guard intact and use its explicit session-context controls.

Record SQL Server version, database name, exact migration revision, test login
SID, and results. The executable `integration_equipment_sql.py` covers the
equipment lifecycle, denied access, invalid dates, rollback, and two races.
`integration_sdv_sql.py` covers the SDV lifecycle, denied access, rollback,
and the five SDV concurrency cases, including inspection of final state.
It requires a disposable local SQL Server database named `VC_TEST_*`, a
pre-provisioned synthetic account mapped to the current Windows SID, and an
authorized account with the module grant. To prepare that isolated test database,
review the complete migration, then use its guarded PRECHECK and APPLY on the
selected test database in an autocommit session without an open transaction.
Configure the
test identity and role in the test database, never in CARSM. The suite does not
create or delete the test database or clean up its synthetic rows.

Run the allowed and denied checks in separate Windows sessions after configuring
their respective synthetic identities:

```powershell
$env:VC_EQUIPMENT_TEST_DATABASE = 'VC_TEST_equipment'
$env:VC_EQUIPMENT_TEST_CONFIRM = 'isolated-local-test-only'
$env:VC_EQUIPMENT_TEST_EXPECT = 'allow' # Use 'deny' for the unauthorized session.
.\.venv\Scripts\python.exe -B -m unittest -v integration_equipment_sql
.\.venv\Scripts\python.exe -B -m unittest -v integration_sdv_sql
```

These executable tests have not been run. The cases below combine automated
fixtures and additional checks requiring operator preparation:

`integration_inventory_migration.py` additionally requires nine distinct,
pre-provisioned disposable local databases whose names begin with `VC_TEST_`.
Every fixture needs synthetic `_CONFIG` and the specific state indicated by its
scenario. Configure `VC_MIGRATION_TEST_CONFIRM` to `isolated-local-test-only`,
the synthetic administrator ConfigID in `VC_MIGRATION_TEST_ADMIN_CONFIG_ID`,
and the nine database names in `VC_MIGRATION_FRESH_DATABASE`,
`VC_MIGRATION_EXISTING_DATABASE`, `VC_MIGRATION_CONFLICT_DATABASE`,
`VC_MIGRATION_ROLLBACK_DATABASE`, `VC_MIGRATION_OWNER_DATABASE`,
`VC_MIGRATION_COLUMN_GRANT_DATABASE`, `VC_MIGRATION_TRIGGER_DATABASE`,
`VC_MIGRATION_LEGACY_DATABASE`, and `VC_MIGRATION_OLD_REVISION_DATABASE`.
The operator must inspect the test file and provision each fixture before
running `.\.venv\Scripts\python.exe -B -m unittest -v integration_inventory_migration`.
The test modifies these test databases and intentionally injects a fault into
an in-memory copy of the migration; it never creates or removes databases.
The fresh fixture still needs an independently created synthetic `_CONFIG`;
this migration does not create the VehicleCheck base schema. The suite also
checks rejection of an existing caller transaction, including `XACT_ABORT ON`,
and rejection of implicit transactions. These checks are prepared, not run.

`integration_inventory_security.py` uses the `VC_EQUIPMENT_TEST_*` test
database guard. Prepare distinct synthetic Windows identities for the `allow`,
`unmapped`, `inactive`, and `ungranted` cases; set `VC_INVENTORY_SECURITY_CASE`
in each corresponding Windows session. Provision the optional inherited grant
fixture and set `VC_INVENTORY_TEST_INHERITED_GRANTS=required` for that case.
Run `.\.venv\Scripts\python.exe -B -m unittest -v integration_inventory_security`
separately for each identity. These cases are not a substitute for inspecting
all effective production privileges before any deployment.

1. Apply the migration to the empty test database. Reapply it and confirm a safe
   refusal with no changes to any existing structure or grants. Create a test
   database with an intentionally incompatible existing object and confirm safe
   refusal before any object is changed.
2. Map synthetic active and inactive users to distinct Windows SIDs. Verify both
   modules for the four seeded names, SDV only for `itp1`, and no access for an
   ordinary unlisted user or an administrator without an explicit module grant.
   A mapped inactive user must be denied. A SQL-authenticated login, an unmapped
   Windows login and a caller-supplied username must not gain module access.
3. As a mapped administrator, grant and revoke each module and verify access on
   a new operation after each change. A non-administrator must fail to change
   grants. Verify access after role change or account deactivation.
4. As a module user, attempt direct `SELECT`, `INSERT`, `UPDATE` and `DELETE`
   on each new table and verify denial. Verify authorized procedure access and
   that privileged SQL principals are documented as outside this boundary.
5. Test entry, exit, correction and reactivation at Bucharest date boundaries;
   verify inconsistent dates and changes conflicting with existing history fail
   without deleting or rewriting history. Verify invalid writes roll back.
6. With two separate connections synchronized before execution, attempt two
   handovers of the same available SDV. Exactly one must commit and exactly one
   open movement must remain. Repeat with handover racing with exit and with
   return racing with exit. Inspect committed rows from a third connection.
   The first two races are implemented in `integration_sdv_sql.py`; the
   return-versus-exit race remains manual.
7. Test handover of inactive, unavailable, unconfirmed and already handed-out
   tools; return without an open handover; return before handover; and exit
   while a handover is open. Verify all are rejected and history is unchanged.
   Several of these paths are covered in `integration_sdv_sql.py`.
8. Test missing module objects using a separate pre-migration database: vehicle
   operations remain usable and access checks deny the new modules. Exercise
   only synthetic data and verify no SQL or SMTP production services are used.

Do not label any case integration verified without recording its actual result.
# Stage 6 initial import: required separate integration verification

Do not run against CARSM or the production server. On a disposable `VC_TEST_*`
database, first review and install Inventory revision 3 and the separate import
draft with a DBA. Test a mapped active administrator with the module grant,
an administrator without that grant, an ordinary granted user, a revoked login,
and a login with no mapping; inspect effective permissions independently.

Verify both modules with synthetic Excel values, initial equipment inspection,
SDV handover and return, exit dates, empty values and text identifiers. Check
batch/row/entity counts and authorization, and verify that no direct table grants
are needed. Repeat the same bytes under another source key, change the file under
the same source key, and submit overlapping rows under a new key. Check that
distinct items with a shared part number work and that identical rows require
explicit confirmation. Race two imports of the same batch and assert exactly
one succeeds. Verify the complete transaction and ledger are rolled back when
the second row fails, including `XACT_STATE() = 0` after the call. In particular,
the previous `INSERT ... EXEC` path has been replaced by OUTPUT parameters;
verify that errors retain their original code and that rollback is complete.
Also test lost acknowledgements and require batch inspection before any retry.
No SQL integration test has been executed in this stage.

## Stage 7A local environment and provisioning

Local read-only inspection found the ODBC Driver 18 for SQL Server and the
legacy SQL Server ODBC driver, but no SQL Server service or instance in the
inspected registry locations and no sqlcmd, SqlLocalDB or SSMS in PATH. This
does not exclude installations outside those locations. No suitable local
instance or separate Windows test identities were verified. A DBA must install
or designate an isolated local SQL Server Developer or Express instance and
provision distinct Windows test accounts; LocalDB alone does not establish a
representative multi-identity Windows authorization environment.

After separate authorization, a DBA can create disposable fixtures from a local
administrative SQL session, for example `CREATE DATABASE [VC_TEST_fresh];`,
repeating with a distinct name for each scenario. This requires CREATE DATABASE
or sysadmin privileges. The test scripts require nine distinct migration fixture
databases, since they contain conflicting, rollback, security and legacy states;
reusing databases requires a separately designed reset process and must not
reduce coverage. Provision the synthetic application prerequisites and required
test principals, roles, SIDs and grants as described above before running tests.
DDL, security setup and metadata inspection require appropriate DBA privileges;
tests of denial must run under separate restricted Windows identities. The
import workflow can use a separate disposable VC_TEST_* database after installing
the reviewed scripts. None of these provisioning steps has been performed.

## Release v1.3.0 status

The operator confirms Inventory revision 3, administrative initial import, and functional verification on CARSM. Those operator-run checks are distinct from the SQL integration suites documented above, which were not executed as part of the release. The v1.3.0 GUI is published; automatic import remains test-only. Existing SQL roles remain unchanged, and the operator accepts the db_owner privilege risk. Do not mark the prepared rollback, concurrency, or identity scenarios as SQL integration verified until their recorded execution results are available.
