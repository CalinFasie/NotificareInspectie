"""Offline row validation tests using synthetic values only."""

import unittest
from datetime import date
from unittest.mock import patch

import inventory_db
import inventory_import


class ImportOfflineValidationTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 8)

    def test_sdv_text_code_is_preserved_and_no_sql_is_called(self):
        row = {"Part Name": "Synthetic tool", "Part number": "001\nAB-2", "EntryDate": "2025-01-01"}
        with patch.object(inventory_db, "_call", side_effect=AssertionError("SQL must not be used")):
            errors, _warnings = inventory_import.inspect_row("sdv", row, self.today)
        self.assertEqual(errors, [])
        self.assertEqual(row["Part number"], "001\nAB-2")

    def test_management_dates_and_numeric_code_are_reported(self):
        row = {"Part Name": "Tool", "Part number": 123, "EntryDate": "2026-12-08", "ExitDate": "2026-12-09"}
        errors, warnings = inventory_import.inspect_row("sdv", row, self.today)
        self.assertTrue(errors)
        self.assertTrue(any("Part number" in warning for warning in warnings))

    def test_equipment_due_before_inspection_is_error(self):
        row = {"DENUMIRE ECHIPAMENT": "Synthetic", "TIP VERIFICARI": "METROLOGIE", "SERIE": "001",
               "EntryDate": "2025-01-01", "DATA EFECTUARE INSP": "2026-06-02", "DATA SCADENTA INSP": "2026-06-01"}
        errors, _warnings = inventory_import.inspect_row("equipment", row, self.today)
        self.assertTrue(errors)
