import unittest
from pathlib import Path
from unittest.mock import patch

import inventory_db


class SDVCustodianContractTests(unittest.TestCase):
    def test_sdv_payload_keeps_custodian_text(self):
        fields = {"PartName": "Test", "PartNumber": "001", "Custodian": "Gestionar", "EntryDate": "2025-01-01"}
        with patch("inventory_db._call") as call:
            inventory_db.add_sdv(fields)
            call.assert_called_once_with("SDV", "add", data=fields, write=True)

    def test_migration_supports_persistent_and_latest_movement_fields(self):
        sql = Path("inventory_schema.sql").read_text(encoding="utf-8")
        self.assertIn("s.Custodian", sql)
        self.assertIn("AS MovementCustodian", sql)
        self.assertIn("lastmove.ReceivedAt", sql)
        self.assertIn("JSON_VALUE(@fields, ''$.Custodian'')", sql)

    def test_edit_preserves_custodian_if_old_client_omits_field(self):
        sql = Path("inventory_schema.sql").read_text(encoding="utf-8")
        self.assertIn("CASE WHEN @has_sdv_custodian = 1 THEN @sdv_custodian ELSE Custodian END", sql)

    def test_migration_rejects_marker_from_older_script_revision(self):
        sql = Path("inventory_schema.sql").read_text(encoding="utf-8")
        self.assertIn("COL_LENGTH(N'dbo._INVENTORY_MIGRATION_STATE', N'ScriptRevision')", sql)
        self.assertIn("@stored_revision <> 3", sql)
        self.assertIn("ScriptRevision int NOT NULL", sql)
