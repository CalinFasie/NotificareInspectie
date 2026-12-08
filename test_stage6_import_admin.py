"""Import client safety using synthetic inputs and a mocked SQL connection."""

import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import inventory_import_admin
import pyodbc


class ImportAdminTests(unittest.TestCase):
    def setUp(self):
        self.args = dict(kind="sdv", path="synthetic.xlsx", server="TEST-SERVER", database="VC_TEST_DB",
                         source_key="synthetic-source", confirm="IMPORT", driver="Synthetic driver")
        self.preview = {"count": 1, "warning_count": 0, "diagnostics": [], "rows": [
            {"row": 2, "normalized": {"Part Name": "Synthetic", "Part number": "001\nAB",
                                         "EntryDate": "2025-01-01", "Availability": "UNCONFIRMED"}}]}

    def test_production_database_or_server_is_rejected_before_connection(self):
        with patch.object(pyodbc, "connect") as connect, patch.object(inventory_import_admin, "preview_workbook") as preview:
            for override in ({"database": "CARSM"}, {"server": "srv-sql"}, {"confirm": ""}):
                with self.subTest(override=override), self.assertRaises(ValueError):
                    inventory_import_admin.import_workbook(**dict(self.args, **override))
            connect.assert_not_called()
            preview.assert_not_called()

    def test_errors_and_unaccepted_warnings_block_before_connection(self):
        for preview in (dict(self.preview, diagnostics=[{"severity": "ERROR"}]),
                        dict(self.preview, warning_count=1)):
            with self.subTest(preview=preview), patch.object(Path, "read_bytes", return_value=b"synthetic"), patch.object(inventory_import_admin, "preview_workbook", return_value=preview), patch.object(pyodbc, "connect") as connect:
                with self.assertRaises(ValueError):
                    inventory_import_admin.import_workbook(**self.args)
                connect.assert_not_called()

    def test_preview_and_hash_use_same_single_immutable_snapshot(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value
        cursor.fetchone.side_effect = [("TEST-SERVER", "VC_TEST_DB"), (1,)]
        captured = []
        def preview(stream, kind, mapping=None):
            captured.append(stream.read())
            return self.preview
        with patch.object(Path, "read_bytes", side_effect=[b"before", b"after"]) as read, patch.object(inventory_import_admin, "preview_workbook", side_effect=preview), patch.object(pyodbc, "connect", return_value=connection):
            self.assertEqual(inventory_import_admin.import_workbook(**self.args), 1)
        read.assert_called_once()
        self.assertEqual(captured, [b"before"])
        self.assertEqual(cursor.execute.call_args.args[3], hashlib.sha256(b"before").digest())

    def test_populated_uninterpreted_column_blocks_even_accepted_warnings(self):
        preview = dict(self.preview, warning_count=1, diagnostics=[
            {"severity": "WARNING", "row": 2, "reason": "Coloane neinterpretate: Extra"}])
        with patch.object(Path, "read_bytes", return_value=b"synthetic"), patch.object(inventory_import_admin, "preview_workbook", return_value=preview), patch.object(pyodbc, "connect") as connect:
            with self.assertRaisesRegex(ValueError, "discarded"):
                inventory_import_admin.import_workbook(**self.args, accept_warnings=True)
            connect.assert_not_called()

    def test_import_uses_authorized_procedure_and_parameterized_payload(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value
        cursor.fetchone.side_effect = [("TEST-SERVER", "VC_TEST_DB"), (1,)]
        with patch.object(Path, "read_bytes", return_value=b"synthetic"), patch.object(inventory_import_admin, "preview_workbook", return_value=self.preview), patch.object(pyodbc, "connect", return_value=connection) as connect:
            self.assertEqual(inventory_import_admin.import_workbook(**self.args), 1)
        self.assertTrue(connect.call_args.kwargs["autocommit"])
        statement, module, source, digest, payload, allow_duplicates = cursor.execute.call_args.args
        self.assertIn("dbo.vc_inventory_import", statement)
        self.assertNotIn("Synthetic", statement)
        self.assertEqual((module, source, allow_duplicates), ("SDV", "synthetic-source", 0))
        self.assertEqual(len(digest), 32)
        self.assertEqual(json.loads(payload)[0]["fields"]["PartNumber"], "001\nAB")
        connection.close.assert_called_once()

    def test_unauthorized_server_rejection_is_propagated_without_retry(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = ("TEST-SERVER", "VC_TEST_DB")
        cursor.execute.side_effect = [None, pyodbc.Error("42000", "synthetic 51407")]
        with patch.object(Path, "read_bytes", return_value=b"synthetic"), patch.object(inventory_import_admin, "preview_workbook", return_value=self.preview), patch.object(pyodbc, "connect", return_value=connection):
            with self.assertRaises(pyodbc.Error):
                inventory_import_admin.import_workbook(**self.args)
        self.assertEqual(cursor.execute.call_count, 2)
        connection.close.assert_called_once()
