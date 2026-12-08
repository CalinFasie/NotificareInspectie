"""GUI access tests without a Tk window or live SQL/SMTP."""

import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, patch

import main
import inventory_db
import equipment_ui
import sdv_ui
from test_inventory_fake_tk import Widget, simulated_module


class InventoryTabAccessTests(unittest.TestCase):
    def setUp(self):
        self.app = main.VehicleCheckApp.__new__(main.VehicleCheckApp)
        self.app.root = MagicMock()
        self.app.user = SimpleNamespace(Username="synthetic", Role="ADMIN", Active=True)
        self.app.notebook = MagicMock()
        self.app.inventory_tabs = {}
        self.equipment = MagicMock()
        self.equipment.frame = "frame-equipment"
        self.sdv = MagicMock()
        self.sdv.frame = "frame-sdv"
        self.equipment_ui = SimpleNamespace(create=MagicMock(return_value=self.equipment))
        self.sdv_ui = SimpleNamespace(create=MagicMock(return_value=self.sdv))
        self.db = SimpleNamespace(permission_snapshot=MagicMock(return_value=set()),
                                  InventoryUnavailable=inventory_db.InventoryUnavailable)
        self.showerror = patch.object(main.messagebox, "showerror")
        self.showerror_mock = self.showerror.start()
        self.addCleanup(self.showerror.stop)
        for name, value in (("inventory_db", self.db), ("equipment_ui", self.equipment_ui), ("sdv_ui", self.sdv_ui)):
            item = patch.object(main, name, value, create=True)
            item.start()
            self.addCleanup(item.stop)

    def test_tab_matrix_is_driven_by_module_grants_not_username_or_admin_role(self):
        for grants in ((), ("EQUIPMENT",), ("SDV",), ("EQUIPMENT", "SDV")):
            with self.subTest(grants=grants):
                self.app.inventory_tabs = {}
                self.equipment_ui.create.reset_mock()
                self.sdv_ui.create.reset_mock()
                self.equipment.reset_mock()
                self.sdv.reset_mock()
                self.db.permission_snapshot.return_value = set(grants)
                self.app.sync_inventory_tabs()
                self.assertEqual(set(self.app.inventory_tabs), set(grants))
                self.assertEqual(self.equipment_ui.create.call_count, int("EQUIPMENT" in grants))
                self.assertEqual(self.sdv_ui.create.call_count, int("SDV" in grants))
                self.equipment.load.assert_not_called()
                self.sdv.load.assert_not_called()

    def test_revocation_destroys_module_and_removes_tab(self):
        self.app.inventory_tabs = {"EQUIPMENT": self.equipment, "SDV": self.sdv}
        self.db.permission_snapshot.return_value = {"SDV"}
        self.app.sync_inventory_tabs()
        self.assertNotIn("EQUIPMENT", self.app.inventory_tabs)
        self.assertIn("SDV", self.app.inventory_tabs)
        self.equipment.destroy.assert_called_once()
        self.equipment.load.assert_not_called()

    def test_missing_migration_and_inactive_user_fail_closed(self):
        for error in (inventory_db.InventoryUnavailable("not installed"), PermissionError("inactive")):
            with self.subTest(error=error):
                self.app.inventory_tabs = {"EQUIPMENT": self.equipment, "SDV": self.sdv}
                self.db.permission_snapshot.side_effect = error
                self.app.sync_inventory_tabs()
                self.assertEqual(self.app.inventory_tabs, {})
                self.equipment.load.assert_not_called()
                self.sdv.load.assert_not_called()

    def test_missing_migration_is_silent_and_does_not_initialize_modules(self):
        self.db.permission_snapshot.side_effect = inventory_db.InventoryUnavailable("not installed")
        self.app.sync_inventory_tabs()
        self.assertEqual(self.app.inventory_tabs, {})
        self.equipment_ui.create.assert_not_called()
        self.sdv_ui.create.assert_not_called()
        self.showerror_mock.assert_not_called()

    def test_permission_lookup_error_removes_previously_visible_tabs(self):
        self.app.inventory_tabs = {"SDV": self.sdv}
        self.db.permission_snapshot.side_effect = OSError("simulated database failure")
        self.app.sync_inventory_tabs()
        self.assertEqual(self.app.inventory_tabs, {})
        self.sdv.destroy.assert_called_once()
        self.sdv.load.assert_not_called()
        self.showerror_mock.assert_called()

    def test_access_revoked_before_select_cannot_load(self):
        self.app.inventory_tabs = {"SDV": self.sdv}
        self.app.notebook.select.return_value = "frame-sdv"
        self.db.permission_snapshot.return_value = set()
        self.app.on_inventory_tab_changed(None)
        self.db.permission_snapshot.assert_called()
        self.sdv.load.assert_not_called()
        self.assertNotIn("SDV", self.app.inventory_tabs)

    def test_authorized_tab_loads_only_after_revalidation(self):
        self.app.inventory_tabs = {"SDV": self.sdv}
        self.app.notebook.select.return_value = "frame-sdv"
        self.db.permission_snapshot.return_value = {"SDV"}
        self.app.on_inventory_tab_changed(None)
        self.db.permission_snapshot.assert_called()
        self.sdv.load.assert_called_once()

    def test_error_on_revalidation_does_not_load_module(self):
        self.app.inventory_tabs = {"SDV": self.sdv}
        self.app.notebook.select.return_value = "frame-sdv"
        self.db.permission_snapshot.side_effect = OSError("simulated access failure")
        self.app.on_inventory_tab_changed(None)
        self.sdv.load.assert_not_called()
        self.assertNotIn("SDV", self.app.inventory_tabs)
        self.showerror_mock.assert_called()

    def test_failure_during_one_module_cleanup_does_not_leave_other_module_visible(self):
        self.app.inventory_tabs = {"EQUIPMENT": self.equipment, "SDV": self.sdv}
        self.equipment.destroy.side_effect = RuntimeError("synthetic cleanup failure")
        self.db.permission_snapshot.return_value = set()
        self.app.sync_inventory_tabs()
        self.assertEqual(self.app.inventory_tabs, {})
        self.sdv.destroy.assert_called_once()
        self.app.notebook.forget.assert_any_call("frame-equipment")


class InventoryPermissionAdministrationTests(unittest.TestCase):
    def setUp(self):
        self.db = SimpleNamespace(set_access=MagicMock())
        item = patch.object(main, "inventory_db", self.db, create=True)
        item.start()
        self.addCleanup(item.stop)

    def test_grant_and_revoke_only_changed_values(self):
        main.update_inventory_permissions(7, {"EQUIPMENT": False, "SDV": True}, {"EQUIPMENT": True, "SDV": False})
        self.db.set_access.assert_any_call(7, "EQUIPMENT", True)
        self.db.set_access.assert_any_call(7, "SDV", False)
        self.assertEqual(self.db.set_access.call_count, 2)

    def test_unchanged_permissions_are_not_written(self):
        values = {"EQUIPMENT": False, "SDV": True}
        main.update_inventory_permissions(7, values, values.copy())
        self.db.set_access.assert_not_called()

    def test_partial_failure_is_not_reported_as_success(self):
        failure = RuntimeError("synthetic SQL failure")
        self.db.set_access.side_effect = [None, failure]
        with self.assertRaises(main.InventoryPermissionUpdateError) as caught:
            main.update_inventory_permissions(7, {"EQUIPMENT": False, "SDV": False}, {"EQUIPMENT": True, "SDV": True})
        self.assertEqual(caught.exception.completed, ("EQUIPMENT",))
        self.assertIs(caught.exception.__cause__, failure)

    def test_nonadministrator_cannot_open_user_configuration(self):
        app = main.VehicleCheckApp.__new__(main.VehicleCheckApp)
        app.require_permission = MagicMock(side_effect=PermissionError("denied"))
        with patch.object(main.tk, "Toplevel") as toplevel, patch.object(main.messagebox, "showerror"):
            app.config_dialog()
        app.require_permission.assert_called_once_with(main.can_manage_config)
        toplevel.assert_not_called()


class VehicleRegressionTests(unittest.TestCase):
    def test_existing_vehicle_filter_and_red_countdown_are_preserved(self):
        app = main.VehicleCheckApp.__new__(main.VehicleCheckApp)
        app.tree = MagicMock()
        app.tree.get_children.return_value = []
        app.vehicle_filter_var = MagicMock()
        vehicle = SimpleNamespace(VehicleID=42, VIN="SYNTHETIC", Model="Test", ReceptionDate=date(2026, 1, 1), SellerUsername="Seller", AdvisorUsername=None, CRP=None)
        status = {"last_inspection": None, "next_inspection": None, "countdown": "3 zile", "status": "WARNING"}
        with patch.object(main.db, "get_vehicles", return_value=[vehicle]) as get_vehicles, patch.object(main, "calculate_vehicle_status", return_value=status), patch.object(main, "get_crp_display", return_value=""), patch.object(main.messagebox, "showerror") as showerror:
            for label, expected in (("Active", "active"), ("Inactive", "inactive"), ("Toate", "all")):
                app.vehicle_filter_var.get.return_value = label
                app.refresh()
                get_vehicles.assert_called_with(expected)
                self.assertEqual(app.tree.insert.call_args.kwargs["tags"], ("countdown_warning",))
            showerror.assert_not_called()

    def test_selected_vehicle_id_is_unchanged(self):
        app = main.VehicleCheckApp.__new__(main.VehicleCheckApp)
        app.tree = MagicMock()
        app.tree.selection.return_value = ("42",)
        self.assertEqual(app.selected_vehicle_id(), 42)


class InventoryViewContractTests(unittest.TestCase):
    def test_informational_views_revalidate_on_load_and_refresh(self):
        for module in (equipment_ui, sdv_ui):
            with self.subTest(module=module.__name__):
                guard = MagicMock()
                with simulated_module(module) as backend:
                    view = module.create(Widget(), guard)
                    reader = backend.list_equipment if module is equipment_ui else backend.list_sdv
                    observed = []
                    reader.side_effect = lambda *args, **kwargs: observed.append(guard.call_count) or []
                    view.load()
                    self.assertGreaterEqual(guard.call_count, observed[-1] + 1)
                    view.refresh()
                    self.assertGreaterEqual(guard.call_count, observed[-1] + 1)
                    self.assertEqual(reader.call_count, 2)
                    self.assertTrue(all(count >= 1 for count in observed))
                    view.destroy()
                    self.assertTrue(view.frame.destroyed)

    def test_revoked_view_load_and_refresh_raise_without_data_read(self):
        for module in (equipment_ui, sdv_ui):
            with self.subTest(module=module.__name__):
                guard = MagicMock(side_effect=PermissionError("revoked"))
                with simulated_module(module) as backend:
                    view = module.create(Widget(), guard)
                    with self.assertRaises(PermissionError):
                        view.load()
                    with self.assertRaises(PermissionError):
                        view.refresh()
                    reader = backend.list_equipment if module is equipment_ui else backend.list_sdv
                    reader.assert_not_called()
