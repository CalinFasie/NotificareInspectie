"""Opt-in SQL Server integration tests; never use a production database.

Run only against a separately provisioned local test instance and a database
named VC_TEST_*. The current Windows login must already be mapped by SID and
granted the required test role; run the denial test with a different login.
This module is deliberately excluded from normal unittest discovery.
"""

import os
import re
import threading
import unittest
import uuid
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

import db
import inventory_db
import pyodbc
from config import app_today


def test_scope():
    import pyodbc
    name = os.environ.get("VC_EQUIPMENT_TEST_DATABASE", "")
    if os.environ.get("VC_EQUIPMENT_TEST_CONFIRM") != "isolated-local-test-only":
        raise RuntimeError("Explicit isolated test confirmation required")
    if not re.fullmatch(r"VC_TEST_[A-Za-z0-9_]+", name):
        raise RuntimeError("Test database must be named VC_TEST_*")
    driver = db.get_sql_server_driver()
    connection = pyodbc.connect(
        f"DRIVER={{{driver}}};SERVER=localhost;DATABASE={name};Trusted_Connection=yes;",
        timeout=5,
    )
    connection.timeout = 10
    try:
        actual = connection.cursor().execute("SELECT DB_NAME()").fetchone()[0]
        if actual.casefold() != name.casefold():
            raise RuntimeError("Unexpected database")
        yield connection
    finally:
        connection.close()


test_scope = contextmanager(test_scope)


class EquipmentSqlIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("VC_EQUIPMENT_TEST_CONFIRM") != "isolated-local-test-only":
            raise unittest.SkipTest("No authorized isolated SQL test database configured")
        cls.mode = os.environ.get("VC_EQUIPMENT_TEST_EXPECT", "")
        if cls.mode not in ("allow", "deny"):
            raise RuntimeError("VC_EQUIPMENT_TEST_EXPECT must be allow or deny")
        cls.scope_patch = patch("inventory_db.db.connection_scope", test_scope)
        cls.scope_patch.start()
        cls.addClassCleanup(cls.scope_patch.stop)

    def setUp(self):
        if self.mode != "allow":
            self.skipTest("Run workflow tests with an authorized Windows identity")
        self.today = app_today()
        self.name = "synthetic-" + uuid.uuid4().hex
        self.data = {"Name": self.name, "InspectionType": "METROLOGIE",
                     "EntryDate": self.today - timedelta(days=100)}
        self.equipment_id = inventory_db.add_equipment(self.data)[0][0]

    def test_equipment_lifecycle_and_rollback(self):
        updated = dict(self.data, Brand="Test brand", SerialNumber="00-A")
        inventory_db.edit_equipment(self.equipment_id, updated)
        self.assertTrue(any(row.EquipmentID == self.equipment_id for row in inventory_db.list_equipment("active", self.name)))
        self.assertFalse(any(row.EquipmentID == self.equipment_id for row in inventory_db.list_equipment("inactive", self.name)))
        checked = self.today - timedelta(days=2)
        inventory_db.record_inspection(self.equipment_id, {"InspectionType": "METROLOGIE", "InspectionDate": checked, "DueDate": self.today})
        before = inventory_db.equipment_history(self.equipment_id)
        self.assertEqual(len(before), 1)
        with self.assertRaisesRegex(pyodbc.Error, "51117"):
            inventory_db.set_equipment_exit(self.equipment_id, checked - timedelta(days=1))
        self.assertEqual(len(inventory_db.equipment_history(self.equipment_id)), 1)
        with self.assertRaisesRegex(pyodbc.Error, "51112"):
            inventory_db.edit_equipment(self.equipment_id, dict(updated, EntryDate=self.today))
        after = [row for row in inventory_db.list_equipment("all", self.name) if row.EquipmentID == self.equipment_id][0]
        self.assertEqual(after.EntryDate, self.data["EntryDate"])
        self.assertEqual(after.Brand, "Test brand")
        with self.assertRaisesRegex(pyodbc.Error, "51120"):
            inventory_db.record_inspection(self.equipment_id, {"InspectionType": "METROLOGIE", "InspectionDate": checked, "DueDate": checked - timedelta(days=1)})
        self.assertEqual(len(inventory_db.equipment_history(self.equipment_id)), 1)
        inventory_db.set_equipment_exit(self.equipment_id, self.today)
        self.assertTrue(any(row.EquipmentID == self.equipment_id for row in inventory_db.list_equipment("inactive", self.name)))
        self.assertTrue(any(row.EquipmentID == self.equipment_id for row in inventory_db.list_equipment("all", self.name)))
        with self.assertRaisesRegex(pyodbc.Error, "51118"):
            inventory_db.record_inspection(self.equipment_id, {"InspectionType": "METROLOGIE", "InspectionDate": self.today, "DueDate": self.today})
        inventory_db.set_equipment_exit(self.equipment_id, None)
        self.assertTrue(any(row.EquipmentID == self.equipment_id for row in inventory_db.list_equipment("active", self.name)))
        if inventory_db.has_access("SDV"):
            inventory_db.list_sdv()
        else:
            with self.assertRaisesRegex(pyodbc.Error, "51203"):
                inventory_db.list_sdv()

    def run_race(self, actions, rejection_codes):
        barrier = threading.Barrier(2)
        outcomes = []
        def run(action):
            try:
                barrier.wait(timeout=10)
                action()
                outcomes.append("success")
            except pyodbc.Error as exc:
                outcomes.append("rejected" if any(code in str(exc) for code in rejection_codes) else "unexpected")
            except Exception:
                outcomes.append("unexpected")
        threads = [threading.Thread(target=run, args=(action,)) for action in actions]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertCountEqual(outcomes, ["success", "rejected"])

    def test_exit_races_with_inspection(self):
        actions = (
            lambda: inventory_db.set_equipment_exit(self.equipment_id, self.today - timedelta(days=1)),
            lambda: inventory_db.record_inspection(self.equipment_id, {"InspectionType": "METROLOGIE", "InspectionDate": self.today, "DueDate": self.today}),
        )
        self.run_race(actions, ("51117", "51118"))

    def test_entry_edit_races_with_inspection(self):
        actions = (
            lambda: inventory_db.edit_equipment(self.equipment_id, dict(self.data, EntryDate=self.today - timedelta(days=1))),
            lambda: inventory_db.record_inspection(self.equipment_id, {"InspectionType": "METROLOGIE", "InspectionDate": self.today - timedelta(days=2), "DueDate": self.today}),
        )
        self.run_race(actions, ("51114", "51120"))


class EquipmentSqlDenialIntegration(unittest.TestCase):
    def test_unmapped_or_ungranted_identity_cannot_list_or_write(self):
        if os.environ.get("VC_EQUIPMENT_TEST_EXPECT") != "deny":
            self.skipTest("Run separately as an unauthorized Windows identity")
        with patch("inventory_db.db.connection_scope", test_scope):
            with self.assertRaisesRegex(pyodbc.Error, "51104"):
                inventory_db.list_equipment()
            with self.assertRaisesRegex(pyodbc.Error, "51104"):
                inventory_db.add_equipment({"Name": "synthetic", "InspectionType": "METROLOGIE", "EntryDate": "2020-01-01"})


if __name__ == "__main__":
    unittest.main()
