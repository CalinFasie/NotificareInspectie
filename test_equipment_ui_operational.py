"""Equipment GUI business-boundary tests; no live Tk window or SQL."""

import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import equipment_ui
from test_inventory_fake_tk import Tree, Variable, Widget


def equipment(equipment_id, *, location="Atelier", kind="METROLOGIE", due=date(2026, 12, 8), exit_date=None):
    return SimpleNamespace(EquipmentID=equipment_id, Name="Test equipment", Brand="Brand",
                           SerialNumber="001", InspectionType=kind, IntervalYears="1",
                           LastInspectionDate=date(2026, 1, 1), LastDueDate=due,
                           TechnicianWorkplace="Post", Location=location,
                           EntryDate=date(2025, 1, 1), ExitDate=exit_date)


class EquipmentDateAndDisplayTests(unittest.TestCase):
    def test_date_input_is_explicit_romanian_format(self):
        self.assertEqual(equipment_ui.parse_date("01.02.2026"), date(2026, 2, 1))
        self.assertIsNone(equipment_ui.parse_date("", required=False))
        for value in ("", "31.02.2026", "2026-02-01"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                equipment_ui.parse_date(value)

    def test_display_reuses_status_rules_at_boundaries(self):
        today = date(2026, 12, 8)
        cases = ((date(2026, 12, 7), "Expirat", "red", -1),
                 (date(2026, 12, 8), "Scadență apropiată", "orange", 0),
                 (date(2027, 1, 8), "Urmează verificarea", "blue", 31),
                 (date(2027, 2, 7), "Valabil", "normal", 61),
                 (None, "Date incomplete", "purple", None))
        for due, status, tag, countdown in cases:
            with self.subTest(due=due):
                display = equipment_ui.equipment_display(equipment(1, due=due), today)
                self.assertEqual((display["status"], display["tag"], display["countdown"]), (status, tag, countdown))
                self.assertEqual(len(display["values"]), 14)

    def test_inactive_and_no_inspection_are_gray(self):
        today = date(2026, 12, 8)
        self.assertEqual(equipment_ui.equipment_display(equipment(1, exit_date=date(2026, 1, 1)), today)["tag"], "gray")
        self.assertEqual(equipment_ui.equipment_display(equipment(2, kind="NU NECESITA"), today)["tag"], "gray")

    def test_location_type_and_status_filters_are_combined(self):
        today = date(2026, 12, 8)
        rows = [equipment(1), equipment(2, location="Altă locație"), equipment(3, kind="ISCIR")]
        result = equipment_ui.filter_equipment(rows, "Atelier", "METROLOGIE", "Scadență apropiată", today)
        self.assertEqual([row.EquipmentID for row in result], [1])
        self.assertEqual(equipment_ui.filter_equipment(rows, None, "Toate", "", today), rows)


class EquipmentWidgetTests(unittest.TestCase):
    def setUp(self):
        self.guard = MagicMock()
        self.backend = MagicMock()
        self.backend.list_equipment.return_value = [equipment(1), equipment(2, location="Altă locație")]
        ttk = SimpleNamespace(Frame=Widget, Label=Widget, Combobox=Widget, Entry=Widget,
                              Button=Widget, Treeview=Tree, Scrollbar=Widget)
        tk = SimpleNamespace(StringVar=Variable, Toplevel=Widget, TclError=RuntimeError)
        for name, value in (("ttk", ttk), ("tk", tk), ("inventory_db", self.backend),
                            ("messagebox", MagicMock()), ("app_today", lambda: date(2026, 12, 8))):
            item = patch.object(equipment_ui, name, value)
            item.start()
            self.addCleanup(item.stop)
        self.view = equipment_ui.create(Widget(), self.guard)

    def test_filter_selection_buttons_refresh_and_destroy(self):
        self.view.load()
        self.backend.list_equipment.assert_called_with("active", "")
        self.assertEqual(set(self.view.tree.get_children()), {"1", "2"})
        self.view.tree.selection_set("1")
        self.view._update_buttons()
        self.assertEqual(self.view.buttons["inspection"].cget("state"), "normal")
        self.view.location_var.set("Atelier")
        self.view.type_var.set("METROLOGIE")
        self.view.status_var.set("Scadență apropiată")
        self.view.refresh()
        self.assertEqual(self.view.tree.get_children(), ("1",))
        self.assertEqual(self.view.tree.selection(), ("1",))
        self.view.destroy()
        self.assertTrue(self.view.frame.destroyed)
        self.assertEqual(self.view.tree.get_children(), ())

    def test_revocation_after_dialog_open_blocks_write_and_destroy_closes_it(self):
        dialog = self.view.add_dialog()
        fields = [child for child in dialog.children if "textvariable" in child.options]
        for child, value in zip(fields, ("Name", "Brand", "001", "METROLOGIE", "1", "Post", "Place", "01.01.2025")):
            child.options["textvariable"].set(value)
        submit = next(child for child in dialog.children if child.options.get("text") == "Salvează")
        self.guard.side_effect = PermissionError("revoked")
        submit.options["command"]()
        self.backend.add_equipment.assert_not_called()
        self.view.destroy()
        self.assertTrue(dialog.destroyed)

    def open_valid_add(self):
        dialog = self.view.add_dialog()
        fields = [child for child in dialog.children if "textvariable" in child.options]
        for child, value in zip(fields, ("Name", "Brand", "001", "METROLOGIE", "1", "Post", "Place", "01.01.2025")):
            child.options["textvariable"].set(value)
        submit = next(child for child in dialog.children if child.options.get("text") == "Salvează")
        return dialog, submit.options["command"]

    def test_write_success_and_refresh_failure_is_not_retried(self):
        _dialog, submit = self.open_valid_add()
        self.backend.list_equipment.side_effect = OSError("synthetic refresh failure")
        submit()
        self.backend.add_equipment.assert_called_once()
        self.assertIn("confirmată", equipment_ui.messagebox.showwarning.call_args.args[1].lower())

    def test_write_exception_reports_uncertain_result_without_resending(self):
        _dialog, submit = self.open_valid_add()
        self.backend.add_equipment.side_effect = OSError("synthetic commit failure")
        submit()
        self.backend.add_equipment.assert_called_once()
        self.assertIn("necunoscut", equipment_ui.messagebox.showwarning.call_args.args[1].lower())

    def test_revocation_during_failed_write_closes_dialog_before_any_warning(self):
        dialog, submit = self.open_valid_add()
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_write(*args):
            self.guard.side_effect = revoked
            raise OSError("synthetic write failure")
        self.backend.add_equipment.side_effect = failed_write
        submit()
        self.backend.add_equipment.assert_called_once()
        self.assertTrue(dialog.destroyed)
        self.assertTrue(self.view.frame.destroyed)
        equipment_ui.messagebox.showwarning.assert_not_called()

    def test_revocation_during_failed_list_clears_view_before_error(self):
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_list(*args):
            self.guard.side_effect = revoked
            raise OSError("synthetic list failure")
        self.backend.list_equipment.side_effect = failed_list
        self.view._action(self.view.refresh)
        self.assertTrue(self.view.frame.destroyed)
        equipment_ui.messagebox.showerror.assert_not_called()

    def test_revocation_during_failed_history_clears_view_before_error(self):
        self.view.refresh()
        self.view.tree.selection_set("1")
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_history(*args):
            self.guard.side_effect = revoked
            raise OSError("synthetic history failure")
        self.backend.equipment_history.side_effect = failed_history
        self.view._action(self.view.history_dialog)
        self.assertTrue(self.view.frame.destroyed)
        equipment_ui.messagebox.showerror.assert_not_called()

    def test_revocation_during_failed_refresh_after_commit_prevents_warning(self):
        dialog, submit = self.open_valid_add()
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_list(*args):
            self.guard.side_effect = revoked
            raise OSError("synthetic post-commit refresh failure")
        self.backend.list_equipment.side_effect = failed_list
        submit()
        self.backend.add_equipment.assert_called_once()
        self.assertTrue(dialog.destroyed)
        self.assertTrue(self.view.frame.destroyed)
        equipment_ui.messagebox.showwarning.assert_not_called()

    def test_permission_revoked_during_backend_read_does_not_show_rows(self):
        self.guard.side_effect = [None, PermissionError("revoked")]
        with self.assertRaises(PermissionError):
            self.view.refresh()
        self.assertEqual(self.view.tree.get_children(), ())

    def test_edit_inspection_exit_history_and_reactivation_use_selected_id(self):
        self.view.refresh()
        self.view.tree.selection_set("1")
        dialog = self.view.edit_dialog()
        fields = [child for child in dialog.children if "textvariable" in child.options]
        fields[0].options["textvariable"].set("Edited")
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.assertEqual(self.backend.edit_equipment.call_args.args[0], 1)
        self.assertEqual(self.backend.edit_equipment.call_args.args[1]["Name"], "Edited")

        self.view.tree.selection_set("1")
        dialog = self.view.inspection_dialog()
        fields = [child for child in dialog.children if "textvariable" in child.options]
        fields[1].options["textvariable"].set("01.12.2026")
        fields[2].options["textvariable"].set("01.12.2027")
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.assertEqual(self.backend.record_inspection.call_args.args[0], 1)
        self.assertEqual(self.backend.record_inspection.call_args.args[1]["DueDate"], date(2027, 12, 1))

        self.view.tree.selection_set("1")
        self.backend.equipment_history.return_value = []
        self.view.history_dialog()
        self.backend.equipment_history.assert_called_with(1)
        self.view.tree.selection_set("1")
        equipment_ui.messagebox.askyesno.return_value = True
        dialog = self.view.exit_dialog()
        next(child for child in dialog.children if "textvariable" in child.options).options["textvariable"].set("01.12.2026")
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.backend.set_equipment_exit.assert_called_with(1, date(2026, 12, 1))

        self.backend.list_equipment.return_value = [equipment(1, exit_date=date(2026, 12, 1))]
        self.view.refresh()
        self.view.tree.selection_set("1")
        self.view.reactivate()
        self.backend.set_equipment_exit.assert_called_with(1, None)

    def test_invalid_entry_date_is_rejected_without_write(self):
        dialog = self.view.add_dialog()
        fields = [child for child in dialog.children if "textvariable" in child.options]
        for child, value in zip(fields, ("Name", "Brand", "001", "METROLOGIE", "1", "Post", "Place", "08.12.2026")):
            child.options["textvariable"].set(value)
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.backend.add_equipment.assert_not_called()
        equipment_ui.messagebox.showerror.assert_called()
