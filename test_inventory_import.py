import unittest
import io
import sys
from types import SimpleNamespace
from unittest.mock import patch
from datetime import date

from inventory_import import inspect_row, parse_source_date, main, validate_workbook


class ImportValidationTests(unittest.TestCase):
    def test_cli_json_works_with_legacy_windows_encoding(self):
        output = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with patch("inventory_import.validate_workbook", return_value=[{"row": 2, "errors": ["Scadența"], "warnings": []}]), patch("sys.stdout", output):
            self.assertEqual(main(["equipment", "sample.xlsx"]), 1)
            output.flush()

    def test_dates_are_not_guessed(self):
        self.assertEqual(parse_source_date("2025-05-16"), date(2025, 5, 16))
        self.assertEqual(parse_source_date("16.05.2025"), date(2025, 5, 16))
        for value in ("05.16.2025", "04.05.2025", "not-a-date"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_source_date(value)

    def test_missing_entry_and_numeric_part_number_are_reported(self):
        row = {"Part Name": "Instrument", "Part number": 123}
        errors, warnings = inspect_row("sdv", row, date(2026, 12, 8))
        self.assertTrue(any("EntryDate" in error for error in errors))
        self.assertTrue(any("Part number" in warning for warning in warnings))

    def test_sdv_text_codes_are_preserved(self):
        row = {"Part Name": "Instrument", "Part number": "001\nAB-2",
               "EntryDate": "2026-01-01"}
        errors, warnings = inspect_row("sdv", row, date(2026, 12, 8))
        self.assertEqual(errors, [])
        self.assertFalse(any("Part number" in warning for warning in warnings))
        self.assertEqual(row["Part number"], "001\nAB-2")

    def test_inspection_due_before_check_is_reported(self):
        row = {"DENUMIRE ECHIPAMENT": "Instrument", "SERIE": "123", "EntryDate": "2026-01-01",
               "DATA EFECTUARE INSP": "2026-04-02", "DATA SCADENTA INSP": "2026-04-01"}
        errors, _ = inspect_row("equipment", row, date(2026, 12, 8))
        self.assertTrue(any("scadența" in error.lower() for error in errors))

    def test_numeric_serial_and_missing_inspection_dates_are_reported(self):
        row = {"DENUMIRE ECHIPAMENT": "Instrument", "SERIE": 42,
               "EntryDate": "2026-01-01", "TIP VERIFICARI": "METROLOGIE"}
        _, warnings = inspect_row("equipment", row, date(2026, 12, 8))
        self.assertTrue(any("SERIE" in warning for warning in warnings))
        self.assertTrue(any("verificării" in warning for warning in warnings))

    def test_column_mapping_duplicates_and_uninterpreted_column(self):
        rows = [("Name", "Code", "EntryDate", "Extra"),
                ("Tool", "001", "2026-01-01", "note"),
                ("Tool", "001", "2026-01-01", None)]
        sheet = SimpleNamespace(iter_rows=lambda values_only: iter(rows))
        class Book:
            closed = False
            def __getitem__(self, key):
                self.assert_sheet = key
                return sheet
            def close(self):
                self.closed = True
        book = Book()
        fake = SimpleNamespace(load_workbook=lambda *args, **kwargs: book)
        with patch.dict(sys.modules, {"openpyxl": fake}):
            report = validate_workbook("example.xlsx", "sdv", {"Part Name": "Name", "Part number": "Code"}, date(2026, 12, 8))
        self.assertTrue(book.closed)
        self.assertEqual(len(report), 2)
        self.assertEqual(report[0]["errors"], [])
        self.assertTrue(any("neinterpretate" in item for item in report[0]["warnings"]))
        self.assertTrue(all(any("duplicat" in item for item in row["warnings"]) for row in report))
