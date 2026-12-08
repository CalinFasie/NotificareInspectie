import json
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import inventory_db


class SDVContractTests(unittest.TestCase):
    def test_sdv_filters_are_bound_as_data(self):
        with patch("inventory_db._call") as call:
            inventory_db.list_sdv("all", "00-01", availability="HANDED_OUT", position="A1", technician="T")
            call.assert_called_once_with("SDV", "list", state="all", search="00-01", data={"availability": "HANDED_OUT", "position": "A1", "technician": "T"})

    def test_invalid_filters_are_rejected_before_connection(self):
        with patch("inventory_db._call") as call:
            for arguments in ({"state": "unknown"}, {"availability": "PREDAT"}):
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    inventory_db.list_sdv(**arguments)
            call.assert_not_called()

    def test_module_access_result_is_not_inferred_from_role(self):
        with patch("inventory_db._call", return_value=[(0,)]) as call:
            self.assertFalse(inventory_db.has_access("SDV"))
            call.assert_called_with("SDV", "has_access")
        with patch("inventory_db._call", return_value=[(1,)]):
            self.assertTrue(inventory_db.has_access("SDV"))

    def test_sdv_actions_keep_identity_server_side(self):
        with patch("inventory_db._call") as call:
            inventory_db.handover_sdv(1, "G", "T", datetime(2026, 1, 1, 10), "note")
            self.assertEqual(call.call_args.args, ("SDV", "handover"))
            payload = call.call_args.kwargs["data"]
            self.assertNotIn("username", payload)
            self.assertEqual(json.loads(json.dumps(payload, default=inventory_db._json_value))["handed_at"], "2026-01-01T10:00:00")
            inventory_db.receive_sdv(1, datetime(2026, 1, 2, 10))
            self.assertEqual(call.call_args.args, ("SDV", "receive"))
            inventory_db.set_sdv_exit(1, None)
            call.assert_called_with("SDV", "set_exit", data={"id": 1, "exit_date": None}, write=True)

    def test_sdv_management_operations_send_explicit_actions(self):
        fields = {"PartName": "Test", "PartNumber": "001\nAB", "EntryDate": "2025-01-01"}
        with patch("inventory_db._call") as call:
            inventory_db.add_sdv(fields)
            call.assert_called_with("SDV", "add", data=fields, write=True)
            inventory_db.edit_sdv(1, fields)
            call.assert_called_with("SDV", "edit", data={"id": 1, "fields": fields}, write=True)
            inventory_db.set_sdv_availability(1, "UNAVAILABLE")
            call.assert_called_with("SDV", "availability", data={"id": 1, "availability": "UNAVAILABLE"}, write=True)
            inventory_db.sdv_history(1)
            call.assert_called_with("SDV", "history", data={"id": 1})

    def test_sdv_sql_procedure_is_guarded_and_not_a_stub(self):
        script = Path("inventory_schema.sql").read_text(encoding="utf-8")
        self.assertIn("CREATE PROCEDURE dbo.vc_inventory_sdv\n", script)
        self.assertLess(script.index("THROW 51000"), script.index("CREATE PROCEDURE dbo.vc_inventory_sdv\n"))
        self.assertIn("UX_SDV_ONE_OPEN_MOVEMENT", script)
        self.assertNotIn("SDV operations are not implemented", script)
        procedure = script.split("CREATE PROCEDURE dbo.vc_inventory_sdv\n", 1)[1].split("END');", 1)[0]
        for action in ("list", "add", "edit", "availability", "handover", "receive", "history", "set_exit"):
            self.assertIn("N''" + action + "''", procedure)
        self.assertIn("SUSER_SID(ORIGINAL_LOGIN())", procedure)
        self.assertIn("WITH (UPDLOCK, HOLDLOCK)", procedure)
