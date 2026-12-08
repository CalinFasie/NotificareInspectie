"""Opt-in migration tests on separately provisioned local test databases.

No database is created, deleted, or connected without explicit test consent.
All fixtures must be synthetic. This file is excluded from default discovery.
"""

import json
import os
import re
import unittest
from contextlib import contextmanager
from pathlib import Path

import db
import pyodbc


GUARD_CONFIRM = "isolated-local-test-only"
CONTEXT_MODE = "VehicleCheck.Inventory.Mode"
CONTEXT_TARGET = "VehicleCheck.Inventory.TargetDatabase"
CONTEXT_CONFIRM = "VehicleCheck.Inventory.Confirm"
APPLY_CONFIRM = "APPLY_INVENTORY_V1"
INVENTORY_TABLES = (
    "_INVENTORY_MIGRATION_STATE", "_USER_MODULE_ACCESS", "_USER_MODULE_IDENTITY",
    "_EQUIPMENT", "_EQUIPMENT_INSPECTIONS", "_SDV", "_SDV_MOVEMENTS",
)
SCENARIOS = {
    "fresh": "VC_MIGRATION_FRESH_DATABASE",
    "existing": "VC_MIGRATION_EXISTING_DATABASE",
    "conflict": "VC_MIGRATION_CONFLICT_DATABASE",
    "rollback": "VC_MIGRATION_ROLLBACK_DATABASE",
    "owner": "VC_MIGRATION_OWNER_DATABASE",
    "column_grant": "VC_MIGRATION_COLUMN_GRANT_DATABASE",
    "trigger": "VC_MIGRATION_TRIGGER_DATABASE",
    "legacy": "VC_MIGRATION_LEGACY_DATABASE",
    "old_revision": "VC_MIGRATION_OLD_REVISION_DATABASE",
}


def checked_database(name):
    if os.environ.get("VC_MIGRATION_TEST_CONFIRM") != GUARD_CONFIRM:
        raise RuntimeError("Explicit isolated local SQL test confirmation required")
    if not re.fullmatch(r"VC_TEST_[A-Za-z0-9_]+", name or "", flags=re.ASCII):
        raise RuntimeError("Only explicitly named VC_TEST_* databases are allowed")
    return name


@contextmanager
def test_database(name):
    name = checked_database(name)
    driver = db.get_sql_server_driver()
    connection = pyodbc.connect(
        f"DRIVER={{{driver}}};SERVER=localhost;DATABASE={name};Trusted_Connection=yes;",
        timeout=5,
        autocommit=True,
    )
    connection.timeout = 20
    try:
        actual = connection.cursor().execute("SELECT DB_NAME()").fetchone()[0]
        if actual.casefold() != name.casefold():
            raise RuntimeError("Connected database differs from explicitly authorized target")
        yield connection
    finally:
        connection.close()


def set_context(connection, mode, database=None, confirmation=None):
    cursor = connection.cursor()
    for key, value in ((CONTEXT_MODE, mode), (CONTEXT_TARGET, database),
                       (CONTEXT_CONFIRM, confirmation)):
        cursor.execute("EXEC sys.sp_set_session_context @key=?, @value=?", key, value)


def execute_migration(connection, sql):
    cursor = connection.cursor()
    cursor.execute(sql)
    result = []
    while True:
        if cursor.description:
            result.extend(cursor.fetchall())
        if not cursor.nextset():
            break
    return result


def inventory_snapshot(connection):
    placeholders = ",".join("?" for _ in INVENTORY_TABLES)
    cursor = connection.cursor()
    cursor.execute(
        "SELECT name, object_id FROM sys.tables WHERE schema_id = SCHEMA_ID(N'dbo') "
        f"AND name IN ({placeholders}) ORDER BY name", *INVENTORY_TABLES
    )
    return [(row[0], row[1]) for row in cursor.fetchall()]


class InventoryMigrationSqlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("VC_MIGRATION_TEST_CONFIRM") != GUARD_CONFIRM:
            raise unittest.SkipTest("No authorized isolated SQL test databases configured")
        cls.databases = {scenario: checked_database(os.environ.get(key, ""))
                         for scenario, key in SCENARIOS.items()}
        if len({name.casefold() for name in cls.databases.values()}) != len(cls.databases):
            raise RuntimeError("Distinct disposable databases are required for every scenario")
        cls.script = Path("inventory_schema.sql").read_text(encoding="utf-8")

    def test_guard_precheck_apply_and_reapply_on_fresh_fixture(self):
        name = self.databases["fresh"]
        with test_database(name) as connection:
            before = inventory_snapshot(connection)
            self.assertEqual(before, [], "Fresh fixture must have no Inventory objects")
            with self.assertRaisesRegex(pyodbc.Error, "51000"):
                execute_migration(connection, self.script)
            self.assertEqual(inventory_snapshot(connection), before)
            set_context(connection, "APPLY", "VC_TEST_NOT_THE_TARGET", APPLY_CONFIRM)
            with self.assertRaisesRegex(pyodbc.Error, "51000"):
                execute_migration(connection, self.script)
            set_context(connection, "APPLY", name, None)
            with self.assertRaisesRegex(pyodbc.Error, "51000"):
                execute_migration(connection, self.script)
            invalid_contexts = (
                ("APPLY", name + " ", APPLY_CONFIRM),
                ("APPLY", name + "X" * 300, APPLY_CONFIRM),
                ("APPLY", name.swapcase(), APPLY_CONFIRM),
                ("APPLY", name, APPLY_CONFIRM + " "),
                ("APPLY ", name, APPLY_CONFIRM),
                ("apply", name, APPLY_CONFIRM),
            )
            for mode, target, confirmation in invalid_contexts:
                with self.subTest(mode=mode, target_case=target == name, confirmation=confirmation):
                    set_context(connection, mode, target, confirmation)
                    with self.assertRaisesRegex(pyodbc.Error, "51000"):
                        execute_migration(connection, self.script)
                    self.assertEqual(inventory_snapshot(connection), before)
            # Override one key at a time with an actual varchar SQL variant;
            # a Python string parameter alone would be bound as Unicode.
            for key, value in ((CONTEXT_MODE, "APPLY"), (CONTEXT_TARGET, name),
                               (CONTEXT_CONFIRM, APPLY_CONFIRM)):
                with self.subTest(nonunicode_key=key):
                    set_context(connection, "APPLY", name, APPLY_CONFIRM)
                    connection.cursor().execute(
                        "DECLARE @v varchar(4000)=?; "
                        "EXEC sys.sp_set_session_context @key=?, @value=@v", value, key
                    )
                    with self.assertRaisesRegex(pyodbc.Error, "51000"):
                        execute_migration(connection, self.script)
                    self.assertEqual(inventory_snapshot(connection), before)
            self.assertEqual(inventory_snapshot(connection), before)
            set_context(connection, "PRECHECK")
            precheck = execute_migration(connection, self.script)
            self.assertTrue(any(str(row.Mode).upper() == "PRECHECK" for row in precheck))
            self.assertTrue(any(row.ConfigObjectID is not None for row in precheck),
                            "Provision a synthetic _CONFIG prerequisite in this fresh database")
            self.assertEqual(inventory_snapshot(connection), before)
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            applied = execute_migration(connection, self.script)
            self.assertTrue(any(row.MigrationStatus == "APPLIED" and row.Version == 1 for row in applied))
            first = inventory_snapshot(connection)
            self.assertEqual(len(first), len(INVENTORY_TABLES))
            reapplied = execute_migration(connection, self.script)
            self.assertTrue(any(row.MigrationStatus == "ALREADY_APPLIED" and row.Version == 1 for row in reapplied))
            self.assertEqual(inventory_snapshot(connection), first)

    def test_existing_vehicle_data_survives_and_revocation_survives_reapply(self):
        name = self.databases["existing"]
        target_raw = os.environ.get("VC_MIGRATION_TEST_ADMIN_CONFIG_ID", "")
        if not target_raw.isdigit() or int(target_raw) <= 0:
            self.fail("Set the synthetic current Windows ADMIN's ConfigID as an explicit fixture")
        target = int(target_raw)
        with test_database(name) as connection:
            cursor = connection.cursor()
            before = {}
            for table, order in (("_CONFIG", "ConfigID"), ("_VEHICLES", "VehicleID"), ("_INSPECTIONS", "InspectionID")):
                rows = cursor.execute(f"SELECT * FROM dbo.[{table}] ORDER BY [{order}]").fetchall()
                before[table] = [tuple(row) for row in rows]
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            result = execute_migration(connection, self.script)
            self.assertTrue(any(row.MigrationStatus == "APPLIED" for row in result))
            # Bootstrap is privileged and explicitly scoped to this disposable
            # database. Resolve the actual authenticated test SID on the server;
            # never infer a domain or invent a SID from a client username.
            actor = cursor.execute(
                "SELECT ConfigID FROM dbo._CONFIG WHERE ConfigID=? AND Active=1 AND Role='ADMIN'", target
            ).fetchone()
            scheme, sid = cursor.execute(
                "SELECT CONNECTIONPROPERTY('auth_scheme'), SUSER_SID(ORIGINAL_LOGIN())"
            ).fetchone()
            if actor is None or scheme not in ("NTLM", "KERBEROS") or sid is None:
                self.fail("Synthetic active ADMIN or authenticated Windows test SID is unavailable")
            cursor.execute("INSERT dbo._USER_MODULE_IDENTITY(LoginSid, ConfigID) VALUES (?, ?)", sid, target)
            for enabled in (True, False):
                payload = json.dumps({"config_id": target, "enabled": enabled})
                cursor.execute("EXEC dbo.vc_inventory_access ?, ?, ?, ?, ?", "SDV", "set_access", None, None, payload)
                while cursor.nextset():
                    pass
            self.assertIsNone(cursor.execute(
                "SELECT ConfigID FROM dbo._USER_MODULE_ACCESS WHERE ConfigID=? AND ModuleName=N'SDV'", target
            ).fetchone())
            # The same authenticated session must observe revocation immediately
            # after the separate authorization procedure commits.
            with self.assertRaisesRegex(pyodbc.Error, "51203"):
                cursor.execute("EXEC dbo.vc_inventory ?, ?, ?, ?, ?", "SDV", "list", "active", "", None)
            result = execute_migration(connection, self.script)
            self.assertTrue(any(row.MigrationStatus == "ALREADY_APPLIED" for row in result))
            self.assertIsNone(cursor.execute(
                "SELECT ConfigID FROM dbo._USER_MODULE_ACCESS WHERE ConfigID=? AND ModuleName=N'SDV'", target
            ).fetchone())
            for table, order in (("_CONFIG", "ConfigID"), ("_VEHICLES", "VehicleID"), ("_INSPECTIONS", "InspectionID")):
                rows = cursor.execute(f"SELECT * FROM dbo.[{table}] ORDER BY [{order}]").fetchall()
                self.assertEqual([tuple(row) for row in rows], before[table])

    def test_incompatible_existing_object_is_not_overwritten(self):
        name = self.databases["conflict"]
        with test_database(name) as connection:
            before = inventory_snapshot(connection)
            self.assertTrue(any(row[0] == "_SDV" for row in before), "Pre-provision an incompatible synthetic _SDV fixture")
            cursor = connection.cursor()
            columns_before = [tuple(row) for row in cursor.execute(
                "SELECT column_id, name, system_type_id, max_length, is_nullable "
                "FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo._SDV') ORDER BY column_id"
            ).fetchall()]
            data_before = [tuple(row) for row in cursor.execute("SELECT * FROM dbo._SDV").fetchall()]
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            with self.assertRaises(pyodbc.Error):
                execute_migration(connection, self.script)
            self.assertEqual(inventory_snapshot(connection), before)
            self.assertEqual([tuple(row) for row in cursor.execute(
                "SELECT column_id, name, system_type_id, max_length, is_nullable "
                "FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo._SDV') ORDER BY column_id"
            ).fetchall()], columns_before)
            self.assertEqual([tuple(row) for row in cursor.execute("SELECT * FROM dbo._SDV").fetchall()], data_before)

    def test_injected_failure_rolls_back_all_inventory_objects(self):
        name = self.databases["rollback"]
        marker = "/* INVENTORY_V1_TEST_FAULT_POINT */"
        self.assertEqual(self.script.count(marker), 1, "Fault injection marker missing or ambiguous")
        injected = self.script.replace(marker, marker + "\nTHROW 51999, 'synthetic migration fault', 1;", 1)
        with test_database(name) as connection:
            before = inventory_snapshot(connection)
            self.assertEqual(before, [], "Rollback fixture must have no Inventory objects")
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            with self.assertRaisesRegex(pyodbc.Error, "51999"):
                execute_migration(connection, injected)
            state = connection.cursor().execute("SELECT XACT_STATE()").fetchone()[0]
            self.assertEqual(state, 0, "Migration must leave no active or uncommittable transaction")
            self.assertEqual(inventory_snapshot(connection), before)
        with test_database(name) as connection:
            self.assertEqual(inventory_snapshot(connection), before)

    def test_incompatible_config_owner_is_rejected(self):
        name = self.databases["owner"]
        with test_database(name) as connection:
            before = inventory_snapshot(connection)
            self.assertEqual(before, [], "Owner fixture must have no Inventory objects")
            set_context(connection, "PRECHECK")
            rows = execute_migration(connection, self.script)
            self.assertEqual(len(rows), 1)
            self.assertIsNotNone(rows[0].ConfigObjectID)
            self.assertNotEqual(rows[0].ConfigEffectiveOwnerID, rows[0].DboSchemaOwnerID,
                                "Pre-provision a synthetic _CONFIG with a different owner")
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            with self.assertRaisesRegex(pyodbc.Error, "51005"):
                execute_migration(connection, self.script)
            self.assertEqual(inventory_snapshot(connection), before)

    def test_existing_column_grant_is_reported_and_rejected(self):
        name = self.databases["column_grant"]
        with test_database(name) as connection:
            before = inventory_snapshot(connection)
            self.assertEqual(len(before), len(INVENTORY_TABLES), "Pre-provision an applied synthetic migration")
            set_context(connection, "PRECHECK")
            rows = execute_migration(connection, self.script)
            self.assertEqual(len(rows), 1)
            self.assertGreater(rows[0].InventoryColumnGrants, 0, "Pre-provision a synthetic column-level grant")
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            with self.assertRaisesRegex(pyodbc.Error, "51008"):
                execute_migration(connection, self.script)
            self.assertEqual(inventory_snapshot(connection), before)

    def test_existing_inventory_trigger_or_predicate_is_reported_and_rejected(self):
        name = self.databases["trigger"]
        with test_database(name) as connection:
            before = inventory_snapshot(connection)
            self.assertEqual(len(before), len(INVENTORY_TABLES), "Pre-provision an applied synthetic migration")
            set_context(connection, "PRECHECK")
            rows = execute_migration(connection, self.script)
            self.assertEqual(len(rows), 1)
            self.assertGreater(rows[0].InventoryTriggerCount + rows[0].InventorySecurityPredicateCount, 0,
                               "Pre-provision an inventory trigger or security predicate fixture")
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            with self.assertRaisesRegex(pyodbc.Error, "51011"):
                execute_migration(connection, self.script)
            self.assertEqual(inventory_snapshot(connection), before)

    def test_legacy_or_old_revision_marker_is_refused_without_mutation(self):
        for scenario in ("legacy", "old_revision"):
            name = self.databases[scenario]
            with self.subTest(scenario=scenario), test_database(name) as connection:
                before = inventory_snapshot(connection)
                self.assertEqual(len(before), len(INVENTORY_TABLES), "Pre-provision a synthetic older migration")
                cursor = connection.cursor()
                revision_column = cursor.execute(
                    "SELECT COL_LENGTH(N'dbo._INVENTORY_MIGRATION_STATE', N'ScriptRevision')"
                ).fetchone()[0]
                if scenario == "legacy":
                    self.assertIsNone(revision_column, "Legacy fixture must lack ScriptRevision")
                else:
                    self.assertIsNotNone(revision_column, "Older revision fixture requires ScriptRevision")
                    revision = cursor.execute("SELECT ScriptRevision FROM dbo._INVENTORY_MIGRATION_STATE WHERE Version=1").fetchone()
                    self.assertIsNotNone(revision)
                    self.assertNotEqual(revision[0], 2)
                marker_before = [tuple(row) for row in cursor.execute("SELECT * FROM dbo._INVENTORY_MIGRATION_STATE").fetchall()]
                set_context(connection, "APPLY", name, APPLY_CONFIRM)
                with self.assertRaisesRegex(pyodbc.Error, "51003"):
                    execute_migration(connection, self.script)
                self.assertEqual(inventory_snapshot(connection), before)
                self.assertEqual([tuple(row) for row in cursor.execute("SELECT * FROM dbo._INVENTORY_MIGRATION_STATE").fetchall()], marker_before)

    def test_existing_caller_transaction_is_not_rolled_back(self):
        name = self.databases["rollback"]
        for setting in ("OFF", "ON"):
            with self.subTest(xact_abort=setting), test_database(name) as connection:
                cursor = connection.cursor()
                cursor.execute("SET XACT_ABORT " + setting)
                cursor.execute("CREATE TABLE #vc_test_caller_transaction (Marker int NOT NULL)")
                cursor.execute("BEGIN TRANSACTION")
                cursor.execute("INSERT INTO #vc_test_caller_transaction(Marker) VALUES (123)")
                set_context(connection, "APPLY", name, APPLY_CONFIRM)
                try:
                    with self.assertRaisesRegex(pyodbc.Error, "51009.*requires no caller transaction"):
                        execute_migration(connection, self.script)
                    count, state = cursor.execute("SELECT @@TRANCOUNT, XACT_STATE()").fetchone()
                    self.assertEqual((count, state), (1, 1))
                    self.assertEqual(cursor.execute("SELECT Marker FROM #vc_test_caller_transaction").fetchone()[0], 123)
                finally:
                    cursor.execute("IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION")

    def test_implicit_transactions_are_refused_before_migration(self):
        name = self.databases["rollback"]
        with test_database(name) as connection:
            before = inventory_snapshot(connection)
        with test_database(name) as connection:
            set_context(connection, "APPLY", name, APPLY_CONFIRM)
            cursor = connection.cursor()
            cursor.execute("SET IMPLICIT_TRANSACTIONS ON")
            try:
                with self.assertRaisesRegex(pyodbc.Error, "51009.*implicit transactions off"):
                    execute_migration(connection, self.script)
            finally:
                cursor.execute("IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION")
                cursor.execute("SET IMPLICIT_TRANSACTIONS OFF")
        with test_database(name) as connection:
            self.assertEqual(inventory_snapshot(connection), before)


if __name__ == "__main__":
    unittest.main()
