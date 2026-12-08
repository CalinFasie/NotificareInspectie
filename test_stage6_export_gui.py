"""Export GUI safety and visible-row selection without SQL or Tk windows."""

import unittest
from datetime import date
from unittest.mock import MagicMock, patch

import equipment_ui
import inventory_export_ui
import sdv_ui
from test_equipment_ui_operational import equipment
from test_inventory_fake_tk import Widget, simulated_module
from test_sdv_ui_operational import sdv


class ExportDialogTests(unittest.TestCase):
    def setUp(self):
        self.guard = MagicMock()
        self.builder = MagicMock(return_value=MagicMock())
        self.path = patch.object(inventory_export_ui.filedialog, "asksaveasfilename", return_value="synthetic.xlsx")
        self.path_mock = self.path.start()
        self.addCleanup(self.path.stop)
        self.dialogs = patch.object(inventory_export_ui, "messagebox", MagicMock())
        self.messages = self.dialogs.start()
        self.addCleanup(self.dialogs.stop)
        self.exists = patch.object(inventory_export_ui.os.path, "exists", return_value=False)
        self.exists_mock = self.exists.start()
        self.addCleanup(self.exists.stop)
        self.save = patch.object(inventory_export_ui.inventory_export, "save_workbook")
        self.save_mock = self.save.start()
        self.addCleanup(self.save.stop)
        self.identity = patch.object(inventory_export_ui.inventory_export, "file_identity", return_value=(1, 2, 3, 4, 5))
        self.identity_mock = self.identity.start()
        self.addCleanup(self.identity.stop)

    def test_cancel_does_not_read_or_write(self):
        self.path_mock.return_value = ""
        self.assertFalse(inventory_export_ui.export_dialog(Widget(), self.guard, self.builder))
        self.builder.assert_not_called()
        self.save_mock.assert_not_called()
        self.messages.showinfo.assert_not_called()

    def test_existing_destination_requires_confirmation(self):
        self.exists_mock.return_value = True
        self.messages.askyesno.return_value = False
        self.assertFalse(inventory_export_ui.export_dialog(Widget(), self.guard, self.builder))
        self.builder.assert_not_called()
        self.save_mock.assert_not_called()

    def test_confirmed_overwrite_passes_observed_file_identity(self):
        self.exists_mock.return_value = True
        self.messages.askyesno.return_value = True
        self.assertTrue(inventory_export_ui.export_dialog(Widget(), self.guard, self.builder))
        self.identity_mock.assert_called_once_with("synthetic.xlsx")
        self.assertTrue(self.save_mock.call_args.kwargs["overwrite"])
        self.assertEqual(self.save_mock.call_args.kwargs["expected_identity"], (1, 2, 3, 4, 5))

    def test_revocation_after_build_prevents_publication(self):
        self.guard.side_effect = [None, None, PermissionError("revoked"), PermissionError("revoked")]
        self.assertFalse(inventory_export_ui.export_dialog(Widget(), self.guard, self.builder))
        self.builder.assert_called_once()
        self.save_mock.assert_not_called()
        self.messages.showinfo.assert_not_called()

    def test_write_failure_is_not_reported_as_success(self):
        self.save_mock.side_effect = OSError("synthetic write failure")
        self.assertFalse(inventory_export_ui.export_dialog(Widget(), self.guard, self.builder))
        self.messages.showerror.assert_called_once()
        self.messages.showinfo.assert_not_called()

    def test_revocation_during_failed_write_prevents_error_dialog(self):
        def failed_write(*args, **kwargs):
            self.guard.side_effect = PermissionError("revoked")
            raise OSError("synthetic write failure")
        self.save_mock.side_effect = failed_write
        self.assertFalse(inventory_export_ui.export_dialog(Widget(), self.guard, self.builder))
        self.messages.showerror.assert_not_called()
        self.messages.showinfo.assert_not_called()


class ExportVisibleRowsTests(unittest.TestCase):
    def test_equipment_export_uses_filters_and_current_sort_order(self):
        with simulated_module(equipment_ui) as backend:
            first, second, other = equipment(1), equipment(2), equipment(3, location="Other")
            first.Name, second.Name = "Zulu", "Alpha"
            backend.list_equipment.return_value = [first, other, second]
            view = equipment_ui.create(Widget(), MagicMock())
            view.location_var.set("Atelier")
            view.refresh()
            view.sort_column("Name")
            with patch.object(equipment_ui, "export_dialog", side_effect=lambda _parent, _guard, build: build()), patch.object(equipment_ui.inventory_export, "build_equipment_workbook") as build:
                view.export_excel()
            self.assertEqual([row.EquipmentID for row in build.call_args.args[0]], [2, 1])
            backend.list_equipment.assert_called_with("active", "")

    def test_sdv_export_uses_local_technician_filter_and_current_sort_order(self):
        with simulated_module(sdv_ui) as backend:
            first, second, other = sdv(1, technician="Ion"), sdv(2, technician="Ion"), sdv(3, technician="Other")
            first.PartName, second.PartName = "Zulu", "Alpha"
            backend.list_sdv.return_value = [first, other, second]
            view = sdv_ui.create(Widget(), MagicMock())
            view.technician_var.set("ion")
            view.refresh()
            view.sort_by("PartName")
            with patch.object(sdv_ui, "export_dialog", side_effect=lambda _parent, _guard, build: build()), patch.object(sdv_ui.inventory_export, "build_sdv_workbook") as build:
                view.export_excel()
            self.assertEqual([row.SDVID for row in build.call_args.args[0]], [2, 1])
            backend.list_sdv.assert_called_with("active", "", availability=None, position=None)
