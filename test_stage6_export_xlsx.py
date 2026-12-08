"""Synthetic real-XLSX export and atomic-publication tests."""

import unittest
import uuid
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

try:
    import openpyxl
except ImportError:
    openpyxl = None

import inventory_export


@unittest.skipUnless(openpyxl is not None, "openpyxl unavailable: real XLSX tests not run")
class ExportSyntheticXlsxTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / ("vc_stage6_export_" + uuid.uuid4().hex)
        self.root.mkdir()
        self.addCleanup(self.clean_directory)

    def clean_directory(self):
        for path in self.root.iterdir():
            path.unlink()
        self.root.rmdir()

    def save_and_read(self, workbook, filename):
        path = self.root / filename
        inventory_export.save_workbook(workbook, path, lambda: None)
        workbook.close()
        loaded = openpyxl.load_workbook(path, data_only=False)
        self.addCleanup(loaded.close)
        return loaded.active

    def test_equipment_export_preserves_dates_text_formula_safety_and_format(self):
        row = {"Name": "=SUM(1,1)", "Brand": "+cmd", "SerialNumber": "001\nAB-2",
               "InspectionType": "METROLOGIE", "EntryDate": date(2025, 1, 1), "ExitDate": None,
               "LastInspectionDate": date(2026, 1, 1), "LastDueDate": date(2026, 12, 8)}
        sheet = self.save_and_read(inventory_export.build_equipment_workbook([row], date(2026, 12, 8)), "equipment.xlsx")
        self.assertEqual(sheet.title, "Echipamente")
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertTrue(sheet.auto_filter.ref)
        self.assertTrue(sheet["A1"].font.bold)
        self.assertEqual(sheet["A2"].value, "=SUM(1,1)")
        self.assertEqual(sheet["A2"].data_type, "s")
        self.assertEqual(sheet["B2"].data_type, "s")
        self.assertEqual(sheet["C2"].value, "001\nAB-2")
        self.assertEqual(sheet["C2"].data_type, "s")
        self.assertEqual(sheet["C2"].number_format, "@")
        self.assertTrue(sheet["J2"].is_date)
        self.assertEqual(sheet["J2"].number_format, "DD.MM.YYYY")
        self.assertIsNone(sheet["K2"].value)
        self.assertEqual(sheet["L2"].value, 0)
        self.assertEqual(sheet["M2"].value, "Scadență apropiată")

    def test_sdv_export_and_history_keep_typed_values(self):
        row = {"PartName": "-cmd", "PartNumber": "00017", "Position": "@cmd", "Custodian": "Test",
               "HandedAt": datetime(2026, 1, 2, 10, 30), "ReceivedAt": None,
               "EntryDate": date(2025, 1, 1), "ExitDate": None, "OperationalAvailability": "HANDED_OUT"}
        sheet = self.save_and_read(inventory_export.build_sdv_workbook([row]), "sdv.xlsx")
        self.assertEqual(sheet["B2"].value, "00017")
        self.assertEqual(sheet["B2"].data_type, "s")
        self.assertEqual(sheet["A2"].data_type, "s")
        self.assertEqual(sheet["C2"].data_type, "s")
        self.assertTrue(sheet["F2"].is_date)
        self.assertEqual(sheet["F2"].number_format, "DD.MM.YYYY HH:MM:SS")
        self.assertIsNone(sheet["G2"].value)
        self.assertEqual(sheet["J2"].value, "Predat")
        history = [{"Custodian": "=TEST()", "HandedAt": datetime(2026, 1, 2, 10, 30), "ReceivedAt": None}]
        history_sheet = self.save_and_read(inventory_export.build_sdv_history_workbook(history), "sdv-history.xlsx")
        self.assertEqual(history_sheet["A2"].value, "=TEST()")
        self.assertEqual(history_sheet["A2"].data_type, "s")
        self.assertTrue(history_sheet["C2"].is_date)
        self.assertIsNone(history_sheet["F2"].value)

    def test_equipment_history_keeps_dates_and_user_id(self):
        rows = [{"InspectionType": "ISCIR", "InspectionDate": date(2025, 2, 1), "DueDate": date(2026, 2, 1),
                 "DocumentNumber": "0001", "RecordedByConfigID": 7}]
        sheet = self.save_and_read(inventory_export.build_equipment_history_workbook(rows), "equipment-history.xlsx")
        self.assertTrue(sheet["B2"].is_date)
        self.assertEqual(sheet["D2"].value, "0001")
        self.assertEqual(sheet["D2"].data_type, "s")
        self.assertEqual(sheet["F2"].value, 7)

    def test_revocation_preserves_destination_and_removes_temporary_file(self):
        target = self.root / "existing.xlsx"
        target.write_bytes(b"synthetic existing bytes")
        workbook = inventory_export.build_sdv_workbook([])
        def revoked():
            raise PermissionError("revoked")
        with self.assertRaises(PermissionError):
            inventory_export.save_workbook(workbook, target, revoked, overwrite=True,
                                           expected_identity=inventory_export.file_identity(target))
        workbook.close()
        self.assertEqual(target.read_bytes(), b"synthetic existing bytes")
        self.assertEqual([path.name for path in self.root.iterdir()], ["existing.xlsx"])

    def test_write_failure_or_unconfirmed_overwrite_preserves_target(self):
        target = self.root / "existing.xlsx"
        target.write_bytes(b"original")
        workbook = inventory_export.build_sdv_workbook([])
        with self.assertRaises(FileExistsError):
            inventory_export.save_workbook(workbook, target, lambda: None)
        with self.assertRaises((ValueError, FileExistsError)):
            inventory_export.save_workbook(workbook, target, lambda: None, overwrite=True)
        with patch.object(inventory_export.os, "replace", side_effect=PermissionError("synthetic write failure")):
            with self.assertRaises(PermissionError):
                inventory_export.save_workbook(workbook, target, lambda: None, overwrite=True,
                                               expected_identity=inventory_export.file_identity(target))
        workbook.close()
        self.assertEqual(target.read_bytes(), b"original")
        self.assertEqual([path.name for path in self.root.iterdir()], ["existing.xlsx"])

    def test_changed_destination_after_confirmation_is_not_overwritten(self):
        target = self.root / "existing.xlsx"
        target.write_bytes(b"old")
        identity = inventory_export.file_identity(target)
        target.write_bytes(b"changed by another process")
        workbook = inventory_export.build_sdv_workbook([])
        with self.assertRaises(FileExistsError):
            inventory_export.save_workbook(workbook, target, lambda: None,
                                           overwrite=True, expected_identity=identity)
        workbook.close()
        self.assertEqual(target.read_bytes(), b"changed by another process")
        self.assertEqual([path.name for path in self.root.iterdir()], ["existing.xlsx"])
