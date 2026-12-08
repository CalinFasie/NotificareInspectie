# Equipment and SDV: implemented and GUI v1.3.0 published

Inventory GUI and data workflows are included in the published GUI v1.3.0. The operator confirms migration revision 3, initial administrative import and functional checks on CARSM. SQL integration test suites were not run by the release process. The automatic import utility remains test-only; the initial production import was performed administratively in SSMS. The operator confirms SQL roles remain unchanged and accepts the db_owner privilege risk. These are operator-confirmed facts, not an independent SQL audit.

`inventory_rules.py` contains preliminary date and equipment status rules.
`inventory_import.py` reads `Sheet1` offline, reports errors and warnings as
JSON and accepts a JSON column mapping (`field name` to spreadsheet header).
Its preview includes normalized records and never connects to SQL. Ambiguous
dates must be resolved manually; use ISO dates and explicit movement times.

Install the project's declared dependencies in an appropriately authorized
development environment, then validate without database access:

```powershell
.\.venv\Scripts\python.exe -B inventory_import.py equipment 'C:\path\equipment.xlsx'
.\.venv\Scripts\python.exe -B inventory_import.py sdv 'C:\path\sdv.xlsx' --mapping 'C:\path\mapping.json'
```

`EntryDate` is required and must be provided in a separate spreadsheet column;
`ExitDate` is optional. The original source documents do not provide these
columns. Warning-free validation alone is not authorization for import.

`inventory_schema.sql` is a guarded migration. PRECHECK and APPLY require
explicit session context, and SQL integration has not been tested. A separate
draft import migration provides batch tracking. The filtered unique index is only one part of the
required concurrency controls. The intended initial user/module rows are seed
data, not Python authorization logic. Missing accounts require review.

Before a future migration or deployment, implement and test access using the
authenticated Windows SQL login and a verified mapping to `_CONFIG.ConfigID`.
Do not accept a client-supplied username as proof of identity. Audit actual
logins, database roles, effective direct table permissions, ownership chains,
and administrative access, including inherited privileges and the Agent
identity. Verify grants and revocation on a separate test database using
representative Windows accounts before considering a production change.
The draft now includes `_USER_MODULE_IDENTITY`, a database role with explicit
denials on the new tables, and `vc_inventory_access`. The intended mapping is an
operator-provisioned Windows login SID to an active `_CONFIG.ConfigID`; nothing
is mapped automatically. The procedure checks the original SQL login and
Windows authentication and allows only an active mapped administrator to change
module grants. These statements have not been executed or integration tested.
Privileged principals such as `sysadmin`, database owners, or principals able to
alter security or impersonate trusted identities can bypass this boundary.
The draft accepts only NTLM and Kerberos; other Windows authentication schemes
are denied until evaluated. SQL Server's documentation describes
[`ORIGINAL_LOGIN`](https://learn.microsoft.com/en-us/sql/t-sql/functions/original-login-transact-sql),
[`SUSER_SID`](https://learn.microsoft.com/en-us/sql/t-sql/functions/suser-sid-transact-sql),
and [`CONNECTIONPROPERTY`](https://learn.microsoft.com/en-us/sql/t-sql/functions/connectionproperty-transact-sql).

`inventory_db.py` calls `vc_inventory_access` for permissions and `vc_inventory`
for data operations. The guarded migration now contains the equipment actions
`list`, `add`, `edit`, `inspection`, `history`, and `set_exit`. SDV actions are
dispatched to `vc_inventory_sdv`. Equipment access is checked inside the procedure against the active
SID mapping and explicit module grant. Writes lock the equipment row and reject
management dates that conflict with inspection history. SQL exceptions roll
back the connection's transaction; the Python client uses a dedicated connection
per call and commits a successful write. This contract does not support caller
transactions containing unrelated work. None of this has been integration tested.

For `add_equipment`, pass a dictionary with `Name`, `InspectionType`, `EntryDate`
and optional `Brand`, `SerialNumber`, `IntervalYears`, `TechnicianWorkplace`, and
`Location`. `edit_equipment` takes a complete replacement dictionary with the
same fields; omitted optional fields become NULL. Use `set_equipment_exit` with
a date to exit/correct and `None` to reactivate. Inspection fields are
`InspectionType`, `InspectionDate`, `DueDate`, and optional `DocumentNumber`
and `Notes`. Dates are ISO dates or Python `date` values. Write actions return
the affected equipment or inspection ID. Lists include `LastInspectionDate`
and `LastDueDate` from history; the latter is not recalculated.

For `add_sdv`, supply `PartName`, `PartNumber`, `EntryDate`, and optional
`Position` and `Custodian`. `edit_sdv` takes the same fields; omitted `Position`
becomes NULL, while omitted `Custodian` preserves the old value and explicit
NULL clears it. The list also returns the most recent movement's custodian,
technician, handover and return times. Part numbers are text and are not unique.
New SDVs start as `UNCONFIRMED`. Availability is changed explicitly between
`AVAILABLE`, `UNAVAILABLE`, and `UNCONFIRMED`; `HANDED_OUT` is derived from
an open movement, and inactive SDVs show `NOT_APPLICABLE`. Availability cannot
be changed while a movement is open. Handover and return accept local Bucharest
naive date-times; timestamps with offsets are rejected. Custodian and technician
are recorded as text and do not require application accounts. Handover uses
editable selection lists built from the authorized rows currently loaded; these
are not a complete personnel directory.

SDV writes recheck the active SID mapping and module grant and lock the SDV row
before checking or changing its movement history. The filtered unique index
also limits open movements to one. The list API accepts `availability`,
`position`, and `technician` filters; technician matches the open handover.
These SQL paths and the concurrency behavior have not been integration tested.

The separate `integration_equipment_sql.py` and `integration_sdv_sql.py` provide executable tests for a
pre-provisioned disposable local SQL Server database named `VC_TEST_*` and
explicit test identities. It was not run. The absent permission procedure is
treated as no module permission by permission queries; other connection errors
propagate. Do not treat this draft as deployed or production verified.

Excel preview, preparation, administrative import tooling and GUI export are implemented and included in GUI v1.3.0. Operator-confirmed production state is recorded above. The SQL integration suites for transaction rollback, concurrency, and authorization were not run. GUI distribution to all workstations is unconfirmed.

## Stage 6 Excel draft

Release verification: 192 unit tests passed, with 0 failures, 0 errors and 0
skipped. These include real synthetic XLSX read/write tests and simulated GUI,
SQL client and authorization behavior. `pip check` reported no broken
requirements. `integration_stage6_sql.py` is prepared but was not run.

`openpyxl` is a GUI dependency declared in `requirements.txt`; the GUI imports
the export module, while the notification runner does not. The published GUI build includes the required Excel support dependency.
Examples for offline inspection and preparing a new file (neither command
connects to SQL; preview output may contain source data):

```powershell
.\.venv\Scripts\python.exe -B inventory_import.py equipment 'C:\path\source.xlsx' --preview
.\.venv\Scripts\python.exe -B inventory_import.py sdv 'C:\path\source.xlsx' --prepare 'C:\path\prepared.xlsx'
```

Complete the entry dates manually. Optional `--mapping` accepts a JSON file.
The originals have 41 equipment records and 323 SDV records, all without
entry dates; other problems require manual resolution. Preparation preserves
the source columns and refuses an existing output. No actual records were imported.
The Excel exporter reads authorized current data and checks access again before
publishing; output text cells are explicitly strings and temporary files are
removed on failure. Export requires a filesystem supporting same-directory hard
links for creating a new output. For replacement, the GUI compares the target's
identity and timestamps with the file confirmed by the user immediately before
replacement; this is not an atomic compare-and-replace and a small race remains.
Permission checking and filesystem publication are also separate operations: a
revocation after the final check can race publication. Temporary-file cleanup
can fail if the operating system denies deletion.

The guarded `inventory_import_sql.sql` utility is for explicit administrative/test use and was not used for the operator-confirmed initial production import. Automated import remains restricted to testing. For that separate future installation, in
the same autocommit SQL session on the independently verified test database,
set the following values and then run `inventory_import_sql.sql`:

```sql
EXEC sys.sp_set_session_context @key=N'VehicleCheck.Import.TargetDatabase', @value=N'<verified test database>';
EXEC sys.sp_set_session_context @key=N'VehicleCheck.Import.Confirm', @value=N'APPLY_INVENTORY_IMPORT_V1';
```

Example after offline review, using a stable
source identifier chosen and retained by the operator:

```powershell
.\.venv\Scripts\python.exe -B inventory_import_admin.py sdv 'C:\path\prepared.xlsx' --server '<test server>' --database '<test database>' --driver '<installed ODBC driver>' --source-key '<stable source identifier>' --confirm IMPORT
```

Warnings require `--accept-warnings`; identical source rows require separate
`--allow-identical-rows` confirmation after reviewing the physical items. The
import refuses rows containing unrecognized, unimported source columns even when
warnings are accepted; review the mapping or preserve and resolve those values.
procedure requires a mapped active Windows administrator with the module grant,
serializes the batch and stores file hash, source ID, row hashes and entity IDs.
An existing source ID, identical file hash or matching previously imported row
blocks import. Reuse the same source ID for a corrected version: choosing a new
ID and modifying every row can evade duplicate detection, so this is not a
universal physical identity. Part number and serial are not global keys. The
row digest also depends on JSON serialization; reordered properties or whitespace
from another SQL client can evade the cross-batch digest check. The Python client
uses a fixed serialization, but stable source identifiers and operator review
remain necessary; the digest is not a universal deduplication guarantee. The
cross-batch hash check can also reject a legitimate distinct physical item with
identical descriptive values. A future design should use a stable, explicitly
assigned source-row identity within a persistent source lineage, retaining row
hashes for change detection rather than treating content as physical identity.
outer SQL transaction invokes the existing authorized procedures, whose nested
transactions must be verified with rollback and concurrency tests. After a lost
acknowledgement, do not retry before checking the batch outcome. The import procedure explicitly forbids CARSM; the CLI also rejects the known production host. SQL behavior including rollback and transaction ownership remains unverified. Import uses OUTPUT parameters instead of `INSERT ... EXEC`.
The client requires the supplied server name to equal SQL Server's canonical
`SERVERPROPERTY('ServerName')` value; aliases, FQDNs or ports that do not match
that value are refused, including common `localhost` configurations.

## Modular GUI and permissions

The main window uses a `ttk.Notebook`, with the existing Vehicles view selected
initially. Equipment and SDV tabs are created only after the current server-side
permission snapshot authorizes them. Each tab loads data through `inventory_db`
and checks access before and after reads and before writes. The GUI checks permissions on tab selection and
polls every 30 seconds; a revoked tab is removed and its frame destroyed. A
verification error closes all Inventory tabs. Missing migration is handled as
unavailable; connection, identity, authorization and unexpected failures are
reported separately and do not grant access. A polling interval means revocation
of an already displayed tab is detected on the next poll or selection.

Each independent `equipment_ui` / `sdv_ui` module exposes
`create(parent, require_access)`, returning an object with `frame`, `load()`,
`refresh()`, and `destroy()`. The no-argument `require_access` callback must be
called before every future data load or operation; `destroy()` must discard
displayed data and release resources. The main window rechecks before creating
or accessing a tab. SQL procedures remain the authorization boundary for every
data operation; the GUI checks do not replace them.

The user configuration dialog reads a selected user's grants through the
server-side `get_user_permissions` action, which requires an active mapped
administrator but does not require that administrator to hold module grants.
Inventory checkboxes are disabled when the migration is absent, and a new user
receives no automatic Inventory grant. Vehicle user changes and each Inventory
grant are separate commits: if a grant update fails, the dialog reports the
partial save and reloads the permissions rather than reporting full success.

The admin-read action and SDV custodian field change the original Inventory v1
contract. The migration now records `ScriptRevision = 3` and refuses a previous
marker without this revision or with a different revision. An earlier v1
installation therefore needs a separately designed upgrade migration; do not
reset its marker or overwrite objects. No Inventory migration has been applied
in production in this task.

Stage 3 local verification: 124 unit tests passed, with 0 failures, 0 errors,
and 0 skipped. The GUI tests simulate Tkinter and SQL; no visual GUI check or
SQL Server integration check was performed.

Stages 4 and 5 local verification: 159 unit tests passed with 0 failures,
0 errors and 0 skipped, using simulated SQL/Tk in the unit tests. A separate
real Tk run used synthetic rows and a simulated backend: both tables were
visually inspected, resize and both scrollbar axes were exercised with 60 rows,
and add dialogs were confirmed to open with a modal grab. The dialog capture
did not render its content, so their appearance was not visually verified.
Neither SQL Server integration nor production deployment was performed.
Optimistic concurrency is not implemented for descriptive edits; concurrent
changes can therefore be overwritten even when no server error is raised.

## Controlled migration and identity setup

The operator must use an explicitly authorized test database and review the
entire migration and its preflight output. Do not execute it against CARSM in
this development task. Use a privileged SQL Server session with complete
metadata visibility, autocommit enabled and no existing transaction; implicit
transactions must be off. `PRECHECK` is read-only. In the same SQL connection,
set the following session context and run `inventory_schema.sql`:

```sql
EXEC sys.sp_set_session_context @key=N'VehicleCheck.Inventory.Mode', @value=N'PRECHECK';
```

For a separately authorized application, use the actual selected database name
as `TargetDatabase` and the explicit confirmation below, then execute the same
script in that connection. A DBA must verify the database and backup before
application. Do not substitute the production database during development.

```sql
EXEC sys.sp_set_session_context @key=N'VehicleCheck.Inventory.Mode', @value=N'APPLY';
EXEC sys.sp_set_session_context @key=N'VehicleCheck.Inventory.TargetDatabase', @value=N'<verified database name>';
EXEC sys.sp_set_session_context @key=N'VehicleCheck.Inventory.Confirm', @value=N'APPLY_INVENTORY_V1';
```

`APPLIED` identifies first application; `ALREADY_APPLIED` identifies a validated
reexecution. Initial grants are seeded only at first application for matching
active accounts; missing accounts are reviewed and granted separately. A
reexecution must never regrant a later revocation. After application, run
preflight again and verify all objects, owner relationships, and migration
status before configuring users. Its metadata and grant counts do not prove
effective permissions or the absence of inherited privileges.

Identity setup is a separate privileged DBA operation. Independently verify the
actual authenticated Windows login and SID and its intended active
`_CONFIG.ConfigID`; the schema does not infer a domain or SID from a username.
For the first administrator, a DBA must map the verified SID to an active
`ADMIN` account and grant that identity membership in
`VehicleCheckInventoryClient`. This is a one-time operator action; it does not
automatically grant either module. The mapped administrator can then grant or
revoke module access through `vc_inventory_access` / `inventory_db.set_access`.
That administrator can also explicitly grant access to their own account; this
design does not enforce separation of duties between grant administration and
module use.
Only authorized DBA principals should manage identity mappings and SQL role
membership. Recheck effective permissions, including inherited rights, before
allowing a login to use the application.

For a synthetic test identity, the DBA can resolve its actual Windows SID and
associate it with the independently verified ConfigID in the selected test
database. Replace both placeholders only after checking the actual account:

```sql
DECLARE @verified_login sysname = N'<verified Windows domain and login>';
DECLARE @verified_config_id int = <verified synthetic ConfigID>;
DECLARE @verified_sid varbinary(85) = SUSER_SID(@verified_login);
IF @verified_sid IS NULL THROW 51020, 'Windows SID could not be resolved.', 1;
IF NOT EXISTS (SELECT 1 FROM dbo._CONFIG WHERE ConfigID = @verified_config_id AND Active = 1)
    THROW 51021, 'Active application user not found.', 1;
INSERT dbo._USER_MODULE_IDENTITY(LoginSid, ConfigID) VALUES (@verified_sid, @verified_config_id);
-- Separately, add the verified database principal to VehicleCheckInventoryClient.
```

For the first administrator, also verify `Role = 'ADMIN'` before inserting the
mapping. Inspect and confirm the SQL database principal and group memberships
before using `ALTER ROLE VehicleCheckInventoryClient ADD MEMBER [verified principal]`;
the actual name is infrastructure-specific. The DBA must also review duplicate
or existing mappings rather than overwrite them. An administrator may then call
`inventory_db.set_access(config_id, 'EQUIPMENT', True)` or use `False` to revoke;
the same mechanism applies to `SDV`. This configures application grants, not
Windows SID mappings or SQL role membership.

The table `DENY` statements target `public` and the Inventory client role, but
do not establish protection against every inherited or privileged path. Verify `SELECT`, `INSERT`, `UPDATE`,
and `DELETE` denial on each Inventory table from each representative actual
Windows login, including inherited memberships, and verify allowed procedure
calls separately. Test the effective ownership chain, including `_CONFIG`.
`sysadmin`, `db_owner`, and principals with sufficiently broad control, alter,
impersonation, or ownership permissions are outside this boundary. Do not mark
the authorization or production deployment verified until these checks and the
separate SQL integration tests have actually passed.

Audit column-level grants as well as table permissions: SQL Server has special
precedence rules for column permissions, so a table-level `DENY` is not a
sufficient standalone proof. Inspect applicable `sys.database_permissions`
rows with `minor_id > 0`, and test effective access under the real identities.
See [Microsoft's column permission considerations](https://learn.microsoft.com/en-us/sql/relational-databases/security/permissions-database-engine#special-considerations-for-column-level-permissions).

In particular, assess inherited `ALTER` on schema `dbo` together with
`CREATE PROCEDURE` or `CREATE FUNCTION`, as ownership chaining can provide an
indirect path around table permissions. Also assess `CONTROL`, `TAKE OWNERSHIP`,
`IMPERSONATE`, fixed roles, and schema/object alteration rights. Denying table
`DELETE` alone does not prevent privileged DDL such as `TRUNCATE TABLE`.
See [Microsoft's schema permission guidance](https://learn.microsoft.com/en-us/sql/t-sql/statements/grant-schema-permissions-transact-sql).
