import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import inventory_db
import pyodbc


class InventoryDBTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value
        self.cursor.fetchall.return_value = [(1,)]

        @contextmanager
        def fake_scope():
            yield self.connection

        self.scope = patch("inventory_db.db.connection_scope", fake_scope)
        self.scope.start()
        self.addCleanup(self.scope.stop)

    def test_list_filters_and_search_are_parameters(self):
        self.assertEqual(inventory_db.list_equipment("inactive", "' OR 1=1 --"), [(1,)])
        sql, *params = self.cursor.execute.call_args.args
        self.assertNotIn("OR 1=1", sql)
        self.assertEqual(params, ["EQUIPMENT", "list", "inactive", "' OR 1=1 --", None])

    def test_invalid_filter_never_calls_database(self):
        with self.assertRaises(ValueError):
            inventory_db.list_sdv("invalid")
        self.connection.cursor.assert_not_called()

    def test_write_commits_only_on_success(self):
        inventory_db.receive_sdv(1, "2026-01-01T10:00:00")
        self.connection.commit.assert_called_once()
        self.connection.rollback.assert_not_called()

    def test_write_error_rolls_back(self):
        self.cursor.execute.side_effect = RuntimeError("rejected")
        with self.assertRaises(RuntimeError):
            inventory_db.handover_sdv(3, "Custodian", "Technician", "2026-01-01T10:00:00")
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

    def test_no_client_identity_is_accepted(self):
        with self.assertRaises(TypeError):
            inventory_db.permissions(username="admin")

    def test_invalid_module_is_rejected(self):
        with self.assertRaises(ValueError):
            inventory_db.has_access("ADMIN")
        self.connection.cursor.assert_not_called()

    def test_missing_procedure_denies_module_access(self):
        self.cursor.execute.side_effect = pyodbc.ProgrammingError("42000", "[42000] procedure missing (2812)")
        self.assertFalse(inventory_db.has_access("SDV"))
        self.assertEqual(inventory_db.permissions(), [])

    def test_other_database_errors_are_not_hidden(self):
        self.cursor.execute.side_effect = pyodbc.Error("08001", "connection failed")
        with self.assertRaises(pyodbc.Error):
            inventory_db.has_access("SDV")

    def test_access_changes_use_authorization_procedure_and_parameters(self):
        import json
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                inventory_db.set_access(12, "SDV", enabled)
                sql, module, action, state, search, data = self.cursor.execute.call_args.args
                self.assertIn("dbo.vc_inventory_access", sql)
                self.assertEqual((module, action, state, search), ("SDV", "set_access", None, None))
                self.assertEqual(json.loads(data), {"config_id": 12, "enabled": enabled})

    def test_permissions_use_authorization_procedure(self):
        inventory_db.permissions()
        self.assertIn("dbo.vc_inventory_access", self.cursor.execute.call_args.args[0])
