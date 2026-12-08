"""SDV GUI validation and lifecycle tests; no live Tk window or SQL."""

import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import sdv_ui
from test_inventory_fake_tk import Widget, simulated_module


class SDVDateAndAvailabilityTests(unittest.TestCase):
    def test_date_input_is_explicit_romanian_format(self):
        self.assertEqual(sdv_ui.parse_date("01.02.2026"), date(2026, 2, 1))
        for value in ("", "31.02.2026", "2026-02-01"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sdv_ui.parse_date(value)

    def test_datetime_input_is_naive_local_bucharest_time(self):
        result = sdv_ui.parse_datetime("01.02.2026 14:05")
        self.assertEqual(result, datetime(2026, 2, 1, 14, 5))
        self.assertIsNone(result.tzinfo)
        for value in ("", "01.02.2026", "01.02.2026 25:00", "2026-02-01T14:05+02:00"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sdv_ui.parse_datetime(value)

    def test_backend_availability_is_translated(self):
        for value, expected in (("AVAILABLE", "Disponibil"), ("HANDED_OUT", "Predat"),
                                ("UNAVAILABLE", "Indisponibil"), ("UNCONFIRMED", "Neconfirmat"),
                                ("NOT_APPLICABLE", "Nu se aplică")):
            with self.subTest(value=value):
                self.assertEqual(sdv_ui.availability_label(value), expected)


def sdv(sdv_id, availability="AVAILABLE", *, technician="", position="P1", exit_date=None):
    return SimpleNamespace(SDVID=sdv_id, PartName=f"Tool {sdv_id}", PartNumber=f"00{sdv_id}",
                           Position=position, Custodian="Manager", MovementCustodian="Manager",
                           Technician=technician, HandedAt=datetime(2026, 12, 1, 10), ReceivedAt=None,
                           EntryDate=date(2025, 1, 1), ExitDate=exit_date,
                           OperationalAvailability=availability)


class SDVWidgetTests(unittest.TestCase):
    def setUp(self):
        context = simulated_module(sdv_ui)
        self.backend = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.guard = MagicMock()
        self.backend.list_sdv.return_value = [sdv(1, technician="Mihai"), sdv(2, "HANDED_OUT", technician="Ion")]
        self.view = sdv_ui.create(Widget(), self.guard)

    def select(self, item):
        self.view.tree.selection_set(str(item))
        self.view.on_select()

    def open_handover(self):
        self.view.refresh()
        self.select(1)
        self.view.handover_dialog()
        dialog = next(iter(self.view.dialogs))
        fields = [child for child in dialog.children if "textvariable" in child.options]
        for field, value in zip(fields, ("Manager", "Technician", "01.12.2026 10:00")):
            field.options["textvariable"].set(value)
        submit = next(child for child in dialog.children if child.options.get("text") == "Salvează")
        return dialog, submit.options["command"]

    def test_filters_selection_button_states_sorting_and_destroy(self):
        self.view.load()
        self.select(1)
        self.assertEqual(self.view.buttons["handover"].cget("state"), "normal")
        self.assertEqual(self.view.buttons["receive"].cget("state"), "disabled")
        self.select(2)
        self.assertEqual(self.view.buttons["handover"].cget("state"), "disabled")
        self.assertEqual(self.view.buttons["receive"].cget("state"), "normal")
        self.assertEqual(self.view.buttons["exit"].cget("state"), "disabled")
        self.view.sort_by("PartNumber")
        self.assertEqual(self.view.tree.get_children(), ("1", "2"))
        self.view.technician_var.set("ion")
        self.view.position_var.set("P1")
        self.view.availability_var.set("Predat")
        self.view.refresh()
        self.backend.list_sdv.assert_called_with("active", "", availability="HANDED_OUT", position="P1")
        self.assertEqual(self.view.tree.get_children(), ("2",))
        self.assertEqual(self.view.tree.selection(), ("2",))
        self.view.destroy()
        self.assertTrue(self.view.frame.destroyed)
        self.assertEqual(self.view.tree.get_children(), ())

    def test_handover_validates_and_sends_selected_id(self):
        dialog, submit = self.open_handover()
        submit()
        self.backend.handover_sdv.assert_called_once_with(1, "Manager", "Technician", datetime(2026, 12, 1, 10), None)
        self.assertTrue(dialog.destroyed)

    def test_receive_and_history_use_selected_internal_id(self):
        self.view.refresh()
        self.select(2)
        self.view.receive_dialog()
        dialog = next(iter(self.view.dialogs))
        field = next(child for child in dialog.children if "textvariable" in child.options)
        field.options["textvariable"].set("01.12.2026 12:00")
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.backend.receive_sdv.assert_called_once_with(2, datetime(2026, 12, 1, 12), None)
        self.view.tree.selection_set("2")
        self.backend.sdv_history.return_value = []
        self.view.history_dialog()
        self.backend.sdv_history.assert_called_with(2)
        dialogs = list(self.view.dialogs)
        self.view.destroy()
        self.assertTrue(all(window.destroyed for window in dialogs))

    def test_add_and_edit_preserve_text_part_number(self):
        self.view.add_dialog()
        dialog = next(iter(self.view.dialogs))
        fields = [child for child in dialog.children if "textvariable" in child.options]
        for field, value in zip(fields, ("Tool", "P1", "Custodian", "01.01.2025")):
            field.options["textvariable"].set(value)
        code = next(child for child in dialog.children if child.options.get("height") == 3)
        code.options["value"] = "001\nAB"
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.assertEqual(self.backend.add_sdv.call_args.args[0]["PartNumber"], "001\nAB")
        self.view.tree.selection_set("1")
        self.view.edit_dialog()
        dialog = next(iter(self.view.dialogs))
        fields = [child for child in dialog.children if "textvariable" in child.options]
        fields[0].options["textvariable"].set("Edited")
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.assertEqual(self.backend.edit_sdv.call_args.args[0], 1)
        self.assertEqual(self.backend.edit_sdv.call_args.args[1]["PartName"], "Edited")

    def test_availability_exit_and_reactivation_use_selected_id(self):
        self.view.refresh()
        self.select(1)
        sdv_ui.messagebox.askyesno.return_value = True
        self.view.availability_dialog()
        dialog = next(iter(self.view.dialogs))
        next(child for child in dialog.children if "textvariable" in child.options).options["textvariable"].set("Indisponibil")
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.backend.set_sdv_availability.assert_called_once_with(1, "UNAVAILABLE")
        self.view.tree.selection_set("1")
        self.backend.sdv_history.return_value = []
        self.view.exit_dialog()
        dialog = next(iter(self.view.dialogs))
        next(child for child in dialog.children if "textvariable" in child.options).options["textvariable"].set("01.12.2026")
        next(child for child in dialog.children if child.options.get("text") == "Salvează").options["command"]()
        self.backend.set_sdv_exit.assert_called_with(1, date(2026, 12, 1))
        self.backend.list_sdv.return_value = [sdv(1, "NOT_APPLICABLE", exit_date=date(2026, 12, 1))]
        self.view.refresh()
        self.view.tree.selection_set("1")
        self.view.reactivate()
        self.backend.set_sdv_exit.assert_called_with(1, None)

    def test_revocation_after_dialog_open_blocks_write_and_destroy_closes_it(self):
        dialog, submit = self.open_handover()
        self.guard.side_effect = PermissionError("revoked")
        submit()
        self.backend.handover_sdv.assert_not_called()
        self.view.destroy()
        self.assertTrue(dialog.destroyed)

    def test_permission_revoked_during_backend_read_does_not_show_rows(self):
        self.guard.side_effect = [None, PermissionError("revoked")]
        with self.assertRaises(PermissionError):
            self.view.refresh()
        self.assertEqual(self.view.tree.get_children(), ())

    def test_write_success_then_refresh_error_is_reported_without_retrying_write(self):
        _dialog, submit = self.open_handover()
        self.backend.list_sdv.side_effect = OSError("synthetic refresh error")
        submit()
        self.backend.handover_sdv.assert_called_once()
        self.assertIn("salvat", sdv_ui.messagebox.showwarning.call_args.args[1].lower())

    def test_write_exception_reports_uncertain_result_without_resending(self):
        _dialog, submit = self.open_handover()
        self.backend.handover_sdv.side_effect = OSError("synthetic commit failure")
        submit()
        self.backend.handover_sdv.assert_called_once()
        self.assertIn("necunoscut", sdv_ui.messagebox.showwarning.call_args.args[1].lower())

    def test_revocation_during_failed_write_closes_dialog_before_any_warning(self):
        dialog, submit = self.open_handover()
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_write(*args):
            self.guard.side_effect = revoked
            raise OSError("synthetic write failure")
        self.backend.handover_sdv.side_effect = failed_write
        submit()
        self.backend.handover_sdv.assert_called_once()
        self.assertTrue(dialog.destroyed)
        self.assertTrue(self.view.frame.destroyed)
        sdv_ui.messagebox.showwarning.assert_not_called()

    def test_revocation_during_failed_list_clears_view_before_error(self):
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_list(*args, **kwargs):
            self.guard.side_effect = revoked
            raise OSError("synthetic list failure")
        self.backend.list_sdv.side_effect = failed_list
        self.view._safe_refresh()
        self.assertTrue(self.view.frame.destroyed)
        sdv_ui.messagebox.showerror.assert_not_called()

    def test_revocation_during_failed_history_clears_view_before_error(self):
        self.view.refresh()
        self.select(1)
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_history(*args):
            self.guard.side_effect = revoked
            raise OSError("synthetic history failure")
        self.backend.sdv_history.side_effect = failed_history
        self.view.history_dialog()
        self.assertTrue(self.view.frame.destroyed)
        sdv_ui.messagebox.showerror.assert_not_called()

    def test_revocation_during_failed_refresh_after_commit_prevents_warning(self):
        dialog, submit = self.open_handover()
        def revoked():
            self.view.destroy()
            raise PermissionError("revoked")
        def failed_list(*args, **kwargs):
            self.guard.side_effect = revoked
            raise OSError("synthetic post-commit refresh failure")
        self.backend.list_sdv.side_effect = failed_list
        submit()
        self.backend.handover_sdv.assert_called_once()
        self.assertTrue(dialog.destroyed)
        self.assertTrue(self.view.frame.destroyed)
        sdv_ui.messagebox.showwarning.assert_not_called()
