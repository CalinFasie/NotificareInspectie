"""Real synthetic XLSX tests; skipped if openpyxl is not installed."""

import hashlib
import unittest
import uuid
from datetime import date
from pathlib import Path

try:
    import openpyxl
except ImportError:
    openpyxl = None

import inventory_import


@unittest.skipUnless(openpyxl is not None, "openpyxl unavailable: real XLSX tests not run")
class ImportSyntheticXlsxTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / ("vc_stage6_test_" + uuid.uuid4().hex)
        self.root.mkdir()
        self.addCleanup(self.clean_directory)

    def clean_directory(self):
        for path in self.root.iterdir():
            path.unlink()
        self.root.rmdir()

    def make_workbook(self, name, headers, rows):
        path = self.root / name
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Sheet1"
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
        book.save(path)
        book.close()
        return path

    def test_prepare_preserves_original_and_extra_columns(self):
        source = self.make_workbook("source.xlsx", ["Part Name", "Part number", "Extra"], [["Tool", "0001-A", "synthetic note"]])
        output = self.root / "prepared.xlsx"
        digest = hashlib.sha256(source.read_bytes()).digest()
        inventory_import.prepare_workbook(source, output, "sdv")
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), digest)
        book = openpyxl.load_workbook(output, data_only=False)
        self.addCleanup(book.close)
        sheet = book["Sheet1"]
        headers = [cell.value for cell in sheet[1]]
        for header in ("Part Name", "Part number", "Extra", "Data intrării în gestiune", "Data ieșirii din gestiune", "Disponibilitate"):
            self.assertIn(header, headers)
        self.assertEqual(sheet.cell(2, headers.index("Extra") + 1).value, "synthetic note")
        self.assertIsNone(sheet.cell(2, headers.index("Data intrării în gestiune") + 1).value)
        self.assertIsNone(sheet.cell(2, headers.index("Data ieșirii din gestiune") + 1).value)
        self.assertEqual(sheet.cell(2, headers.index("Disponibilitate") + 1).value, "Neconfirmat")

    def test_prepare_cannot_overwrite_source(self):
        source = self.make_workbook("source.xlsx", ["Part Name", "Part number"], [["Tool", "001"]])
        digest = hashlib.sha256(source.read_bytes()).digest()
        with self.assertRaises((ValueError, OSError)):
            inventory_import.prepare_workbook(source, source, "sdv")
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), digest)

    def test_preview_maps_columns_preserves_text_and_reports_extra(self):
        source = self.make_workbook("mapped.xlsx", ["Name alias", "Code alias", "EntryDate", "Extra"],
                                    [["Tool A", "001\nAB-2", date(2025, 1, 1), "synthetic"]])
        report = inventory_import.preview_workbook(source, "sdv", mapping={"Part Name": "Name alias", "Part number": "Code alias"}, today=date(2026, 12, 8))
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(report["rows"][0]["normalized"]["Part number"], "001\nAB-2")
        self.assertEqual(report["rows"][0]["normalized"]["EntryDate"], "2025-01-01")
        self.assertTrue(any("Extra" in str(item) for item in report["diagnostics"]))

    def test_preview_reports_missing_and_ambiguous_dates(self):
        source = self.make_workbook("invalid.xlsx", ["Part Name", "Part number", "EntryDate"],
                                    [["Tool A", "0001", None], ["Tool B", "AB-01", "05.16.2025"]])
        report = inventory_import.preview_workbook(source, "sdv", today=date(2026, 12, 8))
        self.assertEqual(report["count"], 2)
        self.assertEqual(report["error_count"], 2)
        self.assertTrue(all(row["errors"] for row in report["rows"]))

    def test_two_physical_tools_can_have_identical_part_number(self):
        source = self.make_workbook("tools.xlsx", ["Part Name", "Part number", "EntryDate"],
                                    [["Tool A", "0001", date(2025, 1, 1)],
                                     ["Tool B", "0001", date(2025, 1, 1)]])
        report = inventory_import.preview_workbook(source, "sdv", today=date(2026, 12, 8))
        self.assertEqual(report["count"], 2)
        self.assertEqual(report["error_count"], 0)
        self.assertEqual([row["normalized"]["Part number"] for row in report["rows"]], ["0001", "0001"])
