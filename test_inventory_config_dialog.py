"""Configuration-dialog behavior using synthetic widgets and mocked SQL."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import inventory_db
import main


class Variable:
    def __init__(self, master=None, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Widget:
    def __init__(self, *args, **kwargs):
        self.options = dict(kwargs)

    def grid(self, *args, **kwargs):
        return self

    def configure(self, **kwargs):
        self.options.update(kwargs)

    def title(self, *args):
        pass

    def destroy(self):
        pass


class Tree(Widget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows = {}
        self.texts = {}
        self.tags = {}
        self.selected = ()
        self.callbacks = {}

    def heading(self, *args, **kwargs):
        pass

    def column(self, *args, **kwargs):
        pass

    def get_children(self):
        return list(self.rows)

    def delete(self, item):
        self.rows.pop(item, None)

    def insert(self, parent, index, iid, values):
        self.rows[iid] = values
        self.texts[iid] = ""
        self.tags[iid] = ()

    def item(self, iid, key=None, **kwargs):
        self.texts[iid] = kwargs.get("text", self.texts[iid])
        self.tags[iid] = kwargs.get("tags", self.tags[iid])
        if key == "tags":
            return self.tags.get(iid, ())

    def selection(self):
        return self.selected

    def selection_remove(self, *items):
        self.selected = ()

    def selection_set(self, item):
        self.selected = (item,)

    def bind(self, event, callback):
        self.callbacks[event] = callback


class ConfigDialogTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.window = Widget()
        self.tree = Tree()
        self.checks = {}
        self.buttons = {}
        self.app = main.VehicleCheckApp.__new__(main.VehicleCheckApp)
        self.app.root = MagicMock()
        self.app.user = SimpleNamespace(Username="synthetic-admin", Role="ADMIN")
        self.app.require_permission = MagicMock()
        self.app.sync_inventory_tabs = MagicMock()
        self.user = SimpleNamespace(ConfigID=7, Username="synthetic", FullName="Test User", Role="SELLER", Email="test@example.invalid", ManagerEmail=None, Active=True)
        self.permissions = SimpleNamespace(
            get_user_permissions=MagicMock(return_value=set()),
            set_access=MagicMock(), InventoryUnavailable=inventory_db.InventoryUnavailable,
        )
        self.stack.enter_context(patch.object(main, "inventory_db", self.permissions))
        self.get_users = self.stack.enter_context(patch.object(main.db, "get_config_users", return_value=[self.user]))
        self.update_user = self.stack.enter_context(patch.object(main.db, "update_config_user"))
        self.add_user = self.stack.enter_context(patch.object(main.db, "add_config_user"))
        self.showerror = self.stack.enter_context(patch.object(main.messagebox, "showerror"))
        self.showwarning = self.stack.enter_context(patch.object(main.messagebox, "showwarning"))
        self.stack.enter_context(patch.object(main.tk, "Toplevel", return_value=self.window))
        self.strings = []
        def string_factory(*args, **kwargs):
            value = Variable(*args, **kwargs)
            self.strings.append(value)
            return value
        self.stack.enter_context(patch.object(main.tk, "StringVar", side_effect=string_factory))
        self.stack.enter_context(patch.object(main.tk, "BooleanVar", Variable))
        self.stack.enter_context(patch.object(main.ttk, "Treeview", return_value=self.tree))
        for name in ("Label", "Entry", "Combobox"):
            self.stack.enter_context(patch.object(main.ttk, name, Widget))
        def check_factory(*args, **kwargs):
            widget = Widget(*args, **kwargs)
            self.checks[kwargs["text"]] = widget
            return widget
        def button_factory(*args, **kwargs):
            widget = Widget(*args, **kwargs)
            self.buttons[kwargs["text"]] = widget
            return widget
        self.stack.enter_context(patch.object(main.ttk, "Checkbutton", side_effect=check_factory))
        self.stack.enter_context(patch.object(main.ttk, "Button", side_effect=button_factory))

    def open_and_select(self):
        self.app.config_dialog()
        self.tree.selected = ("7",)
        self.tree.callbacks["<<TreeviewSelect>>"](None)

    def test_partial_permission_save_warns_and_reloads_actual_server_state(self):
        self.permissions.get_user_permissions.side_effect = [set(), {"EQUIPMENT"}]
        self.permissions.set_access.side_effect = [None, RuntimeError("synthetic failure")]
        self.open_and_select()
        self.checks["Acces Echipamente"].options["variable"].set(True)
        self.checks["Acces SDV"].options["variable"].set(True)
        self.buttons["Salvează"].options["command"]()
        self.update_user.assert_called_once()
        self.showwarning.assert_called_once()
        self.assertIn("parțial", self.showwarning.call_args.args[0].lower())
        self.assertEqual(self.permissions.get_user_permissions.call_count, 2)
        self.assertTrue(self.checks["Acces Echipamente"].options["variable"].get())
        self.assertFalse(self.checks["Acces SDV"].options["variable"].get())
        self.showerror.assert_not_called()

    def test_missing_migration_disables_controls_without_writing_grants(self):
        self.permissions.get_user_permissions.side_effect = inventory_db.InventoryUnavailable("absent")
        self.open_and_select()
        self.assertTrue(all(widget.options["state"] == "disabled" for widget in self.checks.values()))
        self.buttons["Salvează"].options["command"]()
        self.update_user.assert_called_once()
        self.permissions.set_access.assert_not_called()
        self.showerror.assert_not_called()

    def test_unexpected_permission_lookup_error_is_reported_and_controls_disabled(self):
        self.permissions.get_user_permissions.side_effect = OSError("synthetic network failure")
        self.open_and_select()
        self.showerror.assert_called_once()
        self.assertTrue(all(widget.options["state"] == "disabled" for widget in self.checks.values()))
        self.permissions.set_access.assert_not_called()

    def test_admin_revoked_before_save_cannot_modify_user_or_grants(self):
        self.open_and_select()
        self.app.require_permission.side_effect = PermissionError("revoked")
        self.buttons["Salvează"].options["command"]()
        self.update_user.assert_not_called()
        self.permissions.set_access.assert_not_called()
        self.showerror.assert_called_once()

    def test_creating_user_does_not_grant_module_access(self):
        self.app.config_dialog()
        for variable, value in zip(self.strings[:5], ("new-user", "New User", "SELLER", "new@example.invalid", "")):
            variable.set(value)
        self.buttons["Salvează"].options["command"]()
        self.add_user.assert_called_once()
        self.permissions.set_access.assert_not_called()
        self.permissions.get_user_permissions.assert_not_called()
        self.showerror.assert_not_called()
