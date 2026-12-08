"""Opt-in SDV integration tests against the isolated local VC_TEST database.

Uses the safety guard and Windows identity configuration from
integration_equipment_sql. This module is excluded from default discovery.
"""

import json
import os
import threading
import unittest
import uuid
from datetime import datetime, time, timedelta
from unittest.mock import patch

import inventory_db
import pyodbc
from config import app_today
from integration_equipment_sql import test_scope


class SDVIntegration(unittest.TestCase):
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
            self.skipTest("Run SDV workflow with an authorized Windows identity")
        self.today = app_today()
        self.name = "synthetic-sdv-" + uuid.uuid4().hex
        self.data = {"PartName": self.name, "PartNumber": "001\nAB-2", "Position": "P1", "Custodian": "Synthetic custodian", "EntryDate": self.today - timedelta(days=100)}
        self.id = inventory_db.add_sdv(self.data)[0][0]
        self.handed = datetime.combine(self.today - timedelta(days=2), time(10))
        self.received = self.handed + timedelta(hours=2)

    def row(self):
        return next(row for row in inventory_db.list_sdv("all", self.name) if row.SDVID == self.id)

    def make_available(self):
        inventory_db.set_sdv_availability(self.id, "AVAILABLE")

    def handover(self):
        inventory_db.handover_sdv(self.id, "Synthetic custodian", "Synthetic technician", self.handed)

    def race(self, first, second, rejection_codes):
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
        threads = [threading.Thread(target=run, args=(action,)) for action in (first, second)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertCountEqual(outcomes, ["success", "rejected"])

    def test_lifecycle_filters_history_and_invalid_operations(self):
        self.assertEqual(self.row().OperationalAvailability, "UNCONFIRMED")
        self.assertEqual(self.row().PartNumber, "001\nAB-2")
        self.assertEqual(self.row().Custodian, "Synthetic custodian")
        duplicate = inventory_db.add_sdv(dict(self.data, PartName=self.name + "-second"))[0][0]
        self.assertNotEqual(duplicate, self.id)
        with self.assertRaisesRegex(pyodbc.Error, "51211"):
            inventory_db.add_sdv(dict(self.data, EntryDate=self.today))
        with self.assertRaisesRegex(pyodbc.Error, "51217"):
            inventory_db.set_sdv_exit(self.id, self.today + timedelta(days=1))
        with self.assertRaisesRegex(pyodbc.Error, "51220"):
            self.handover()
        with self.assertRaisesRegex(pyodbc.Error, "51222"):
            inventory_db.receive_sdv(self.id, self.received)
        self.make_available()
        self.handover()
        self.assertEqual(self.row().OperationalAvailability, "HANDED_OUT")
        self.assertEqual(self.row().MovementCustodian, "Synthetic custodian")
        self.assertTrue(any(row.SDVID == self.id for row in inventory_db.list_sdv("active", self.name, availability="HANDED_OUT", position="P1", technician="Synthetic technician")))
        with self.assertRaisesRegex(pyodbc.Error, "51220"):
            self.handover()
        with self.assertRaisesRegex(pyodbc.Error, "51218"):
            inventory_db.set_sdv_exit(self.id, self.today)
        with self.assertRaisesRegex(pyodbc.Error, "51210"):
            inventory_db.edit_sdv(self.id, dict(self.data, ExitDate=self.today.isoformat()))
        with self.assertRaisesRegex(pyodbc.Error, "51214"):
            inventory_db.set_sdv_availability(self.id, "UNAVAILABLE")
        with self.assertRaisesRegex(pyodbc.Error, "51223"):
            inventory_db.receive_sdv(self.id, self.handed - timedelta(minutes=1))
        inventory_db.receive_sdv(self.id, self.received)
        self.assertEqual(self.row().OperationalAvailability, "AVAILABLE")
        self.assertEqual(self.row().ReceivedAt, self.received)
        self.assertEqual(len(inventory_db.sdv_history(self.id)), 1)
        inventory_db.edit_sdv(self.id, dict(self.data, Custodian="Another synthetic custodian"))
        self.assertEqual(self.row().Custodian, "Another synthetic custodian")
        self.assertEqual(inventory_db.sdv_history(self.id)[0].Custodian, "Synthetic custodian")
        legacy_fields = {key: value for key, value in self.data.items() if key != "Custodian"}
        inventory_db.edit_sdv(self.id, legacy_fields)
        self.assertEqual(self.row().Custodian, "Another synthetic custodian")
        with self.assertRaisesRegex(pyodbc.Error, "51213"):
            inventory_db.edit_sdv(self.id, dict(self.data, EntryDate=self.today - timedelta(days=1)))
        with self.assertRaisesRegex(pyodbc.Error, "51219"):
            inventory_db.set_sdv_exit(self.id, self.today - timedelta(days=3))
        inventory_db.set_sdv_exit(self.id, self.today)
        self.assertEqual(self.row().OperationalAvailability, "NOT_APPLICABLE")
        inventory_db.set_sdv_exit(self.id, None)
        self.assertEqual(self.row().OperationalAvailability, "AVAILABLE")

    def test_two_handovers(self):
        self.make_available()
        self.race(self.handover, self.handover, ("51220",))
        history = inventory_db.sdv_history(self.id)
        self.assertEqual(len(history), 1)
        self.assertIsNone(history[0].ReceivedAt)
        self.assertEqual(self.row().OperationalAvailability, "HANDED_OUT")

    def test_handover_races_exit(self):
        self.make_available()
        self.race(self.handover, lambda: inventory_db.set_sdv_exit(self.id, self.today), ("51218", "51220"))
        history = inventory_db.sdv_history(self.id)
        status = self.row().OperationalAvailability
        self.assertIn((status, len(history)), (("HANDED_OUT", 1), ("NOT_APPLICABLE", 0)))
        if history:
            self.assertIsNone(history[0].ReceivedAt)

    def test_two_returns(self):
        self.make_available()
        self.handover()
        action = lambda: inventory_db.receive_sdv(self.id, self.received)
        self.race(action, action, ("51222",))
        history = inventory_db.sdv_history(self.id)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].ReceivedAt, self.received)
        self.assertEqual(self.row().OperationalAvailability, "AVAILABLE")

    def test_availability_races_handover(self):
        self.make_available()
        self.race(self.handover, lambda: inventory_db.set_sdv_availability(self.id, "UNAVAILABLE"), ("51214", "51220"))
        history = inventory_db.sdv_history(self.id)
        self.assertIn((self.row().OperationalAvailability, len(history)), (("HANDED_OUT", 1), ("UNAVAILABLE", 0)))
        if history:
            self.assertIsNone(history[0].ReceivedAt)

    def test_error_after_intermediate_handover_rolls_back(self):
        self.make_available()
        payload = json.dumps({"id": self.id, "custodian": "Test", "technician": "Test", "handed_at": self.handed.isoformat()})
        with test_scope() as connection:
            cursor = connection.cursor()
            cursor.execute("BEGIN TRANSACTION")
            cursor.execute(inventory_db._SQL, "SDV", "handover", None, None, payload)
            cursor.fetchall()
            try:
                with self.assertRaisesRegex(pyodbc.Error, "51999"):
                    cursor.execute("THROW 51999, 'synthetic test error', 1")
            finally:
                connection.rollback()
        self.assertEqual(len(inventory_db.sdv_history(self.id)), 0)
        self.assertEqual(self.row().OperationalAvailability, "AVAILABLE")


class SDVDenialIntegration(unittest.TestCase):
    def test_unauthorized_identity_is_denied(self):
        if os.environ.get("VC_EQUIPMENT_TEST_EXPECT") != "deny":
            self.skipTest("Run separately as an unauthorized Windows identity")
        with patch("inventory_db.db.connection_scope", test_scope):
            with self.assertRaisesRegex(pyodbc.Error, "51203"):
                inventory_db.list_sdv()
            with self.assertRaisesRegex(pyodbc.Error, "51203"):
                inventory_db.add_sdv({"PartName": "synthetic", "PartNumber": "001", "EntryDate": "2020-01-01"})
