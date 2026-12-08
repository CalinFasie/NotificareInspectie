import unittest
from unittest.mock import MagicMock, call, patch

import integration_inventory_migration as migration


class MigrationHarnessSafetyTests(unittest.TestCase):
    def test_requires_explicit_test_authorization_before_connecting(self):
        with patch.dict("os.environ", {"VC_MIGRATION_TEST_CONFIRM": ""}), patch("pyodbc.connect") as connect:
            with self.assertRaises(RuntimeError):
                with migration.test_database("VC_TEST_fixture"):
                    pass
            connect.assert_not_called()

    def test_rejects_production_and_sql_metacharacter_targets_before_connecting(self):
        with patch.dict("os.environ", {"VC_MIGRATION_TEST_CONFIRM": migration.GUARD_CONFIRM}), patch("pyodbc.connect") as connect:
            for name in ("CARSM", "carsm", "master", "VC_TEST_fixture;DATABASE=CARSM", "VC_TEST_"):
                with self.subTest(name=name), self.assertRaises(RuntimeError):
                    with migration.test_database(name):
                        pass
            connect.assert_not_called()

    def test_fixture_databases_must_be_distinct(self):
        env = {"VC_MIGRATION_TEST_CONFIRM": migration.GUARD_CONFIRM}
        env.update({key: "VC_TEST_same" for key in migration.SCENARIOS.values()})
        with patch.dict("os.environ", env), patch("pyodbc.connect") as connect:
            with self.assertRaises(RuntimeError):
                migration.InventoryMigrationSqlTests.setUpClass()
            connect.assert_not_called()

    def test_controlled_session_context_uses_bound_values(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value
        migration.set_context(connection, "APPLY", "VC_TEST_fixture", migration.APPLY_CONFIRM)
        cursor.execute.assert_has_calls([
            call("EXEC sys.sp_set_session_context @key=?, @value=?", migration.CONTEXT_MODE, "APPLY"),
            call("EXEC sys.sp_set_session_context @key=?, @value=?", migration.CONTEXT_TARGET, "VC_TEST_fixture"),
            call("EXEC sys.sp_set_session_context @key=?, @value=?", migration.CONTEXT_CONFIRM, migration.APPLY_CONFIRM),
        ])
