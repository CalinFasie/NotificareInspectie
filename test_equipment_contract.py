import json
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import inventory_db
import integration_equipment_sql


class EquipmentContractTests(unittest.TestCase):
    def test_sql_procedure_is_part_of_guarded_migration(self):
        script = Path("inventory_schema.sql").read_text(encoding="utf-8")
        self.assertIn("CREATE PROCEDURE dbo.vc_inventory\n", script.replace("\r\n", "\n"))
        self.assertLess(script.index("THROW 51000"), script.index("CREATE PROCEDURE dbo.vc_inventory\n"))

    def test_sql_action_contract_and_sdv_dispatch(self):
        script = Path("inventory_schema.sql").read_text(encoding="utf-8")
        procedure = script.split("CREATE PROCEDURE dbo.vc_inventory\n", 1)[1]
        for action in ("list", "add", "edit", "inspection", "history", "set_exit"):
            self.assertIn("N''" + action + "''", procedure)
        self.assertIn("EXEC dbo.vc_inventory_sdv", procedure)
        self.assertIn("SUSER_SID(ORIGINAL_LOGIN())", procedure)
        self.assertIn("WITH (UPDLOCK, HOLDLOCK)", procedure)

    def test_equipment_operations_encode_expected_requests(self):
        values = {"Name": "Test", "InspectionType": "METROLOGIE", "EntryDate": date(2025, 1, 1)}
        with patch("inventory_db._call") as call:
            inventory_db.add_equipment(values)
            call.assert_called_with("EQUIPMENT", "add", data=values, write=True)
            inventory_db.edit_equipment(5, values)
            call.assert_called_with("EQUIPMENT", "edit", data={"id": 5, "fields": values}, write=True)
            inventory_db.record_inspection(5, {"InspectionDate": date(2025, 2, 1), "DueDate": date(2026, 2, 1)})
            self.assertEqual(call.call_args.args, ("EQUIPMENT", "inspection"))
            inventory_db.equipment_history(5)
            call.assert_called_with("EQUIPMENT", "history", data={"id": 5})
            inventory_db.set_equipment_exit(5, None)
            call.assert_called_with("EQUIPMENT", "set_exit", data={"id": 5, "exit_date": None}, write=True)
        self.assertEqual(json.loads(json.dumps(values, default=inventory_db._json_value))["EntryDate"], "2025-01-01")

    def test_integration_harness_rejects_production_database_before_connecting(self):
        with patch.dict("os.environ", {"VC_EQUIPMENT_TEST_CONFIRM": "isolated-local-test-only", "VC_EQUIPMENT_TEST_DATABASE": "CARSM"}), patch("pyodbc.connect") as connect:
            with self.assertRaises(RuntimeError):
                with integration_equipment_sql.test_scope():
                    pass
            connect.assert_not_called()

    def test_integration_harness_requires_explicit_confirmation(self):
        with patch.dict("os.environ", {"VC_EQUIPMENT_TEST_CONFIRM": "", "VC_EQUIPMENT_TEST_DATABASE": "VC_TEST_fixture"}), patch("pyodbc.connect") as connect:
            with self.assertRaises(RuntimeError):
                with integration_equipment_sql.test_scope():
                    pass
            connect.assert_not_called()
