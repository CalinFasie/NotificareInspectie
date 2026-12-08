import unittest
from unittest.mock import MagicMock, patch

import equipment_ui
import sdv_ui
from test_inventory_fake_tk import Widget, simulated_module


class InventoryUiModuleTests(unittest.TestCase):
    def test_module_lifecycle_checks_permission_and_destroys_frame(self):
        for module in (equipment_ui, sdv_ui):
            with self.subTest(module=module.__name__), simulated_module(module) as backend:
                require = MagicMock()
                view = module.create(Widget(), require)
                require.assert_not_called()
                view.load()
                view.refresh()
                self.assertGreaterEqual(require.call_count, 4)
                reader = backend.list_equipment if module is equipment_ui else backend.list_sdv
                self.assertEqual(reader.call_count, 2)
                view.destroy()
                self.assertTrue(view.frame.destroyed)

    def test_denial_is_propagated_without_loading_data(self):
        for module in (equipment_ui, sdv_ui):
            with self.subTest(module=module.__name__), simulated_module(module) as backend:
                view = module.create(Widget(), MagicMock(side_effect=PermissionError("revoked")))
                with self.assertRaises(PermissionError):
                    view.load()
                reader = backend.list_equipment if module is equipment_ui else backend.list_sdv
                reader.assert_not_called()
