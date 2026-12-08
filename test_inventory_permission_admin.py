import unittest
from pathlib import Path
from unittest.mock import patch

import inventory_db
import pyodbc


class InventoryAdminPermissionTests(unittest.TestCase):
    def test_reads_selected_user_permissions_through_admin_procedure(self):
        with patch("inventory_db._call", return_value=[("SDV",), ("EQUIPMENT",)]) as call:
            self.assertEqual(inventory_db.get_user_permissions(42), {"SDV", "EQUIPMENT"})
            call.assert_called_once_with("EQUIPMENT", "get_user_permissions", data={"config_id": 42})

    def test_unavailable_migration_is_distinct_from_empty_permissions(self):
        error = pyodbc.ProgrammingError("42000", "procedure missing (2812)")
        with patch("inventory_db._call", side_effect=error):
            with self.assertRaises(inventory_db.InventoryUnavailable):
                inventory_db.get_user_permissions(42)
        with patch("inventory_db._call", return_value=[]):
            self.assertEqual(inventory_db.get_user_permissions(42), set())

    def test_unexpected_error_is_not_swallowed(self):
        error = pyodbc.Error("08001", "connection failed")
        with patch("inventory_db._call", side_effect=error), self.assertRaises(pyodbc.Error):
            inventory_db.get_user_permissions(42)

    def test_strict_snapshot_distinguishes_absent_schema(self):
        error = pyodbc.ProgrammingError("42000", "procedure missing (2812)")
        with patch("inventory_db._call", side_effect=error):
            with self.assertRaises(inventory_db.InventoryUnavailable):
                inventory_db.permission_snapshot()
        with patch("inventory_db._call", return_value=[]):
            self.assertEqual(inventory_db.permission_snapshot(), set())

    def test_strict_snapshot_propagates_connection_failure(self):
        with patch("inventory_db._call", side_effect=pyodbc.Error("08001", "connection failed")):
            with self.assertRaises(pyodbc.Error):
                inventory_db.permission_snapshot()

    def test_nonpositive_config_id_rejected_before_connection(self):
        for value in (0, -1, True, "1"):
            with self.subTest(value=value), patch("inventory_db._call") as call:
                with self.assertRaises(ValueError):
                    inventory_db.get_user_permissions(value)
                call.assert_not_called()

    def test_schema_has_admin_only_target_permission_action(self):
        schema = Path("inventory_schema.sql").read_text(encoding="utf-8")
        self.assertIn("N''get_user_permissions''", schema)
