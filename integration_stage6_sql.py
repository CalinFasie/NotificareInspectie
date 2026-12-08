"""Opt-in destructive-to-test-data import checks; never run against CARSM.

Provision Inventory revision 2 and the import procedure in a disposable local
VC_TEST_* database first. Direct table audits require a separately provisioned
privileged synthetic test identity, never direct grants to Inventory clients.
Set VC_STAGE7_PRIVILEGED_AUDIT=YES only for that identity.
Set VC_EQUIPMENT_TEST_CONFIRM=isolated-local-test-only,
VC_EQUIPMENT_TEST_DATABASE and VC_EQUIPMENT_TEST_EXPECT=allow or deny. Run
explicitly with unittest under distinct authorized and unauthorized Windows
identities. These tests insert synthetic rows and do not clean the database.
"""
import hashlib
import json
import os
import re
import threading
import unittest
import uuid
from contextlib import contextmanager

import db
import pyodbc


@contextmanager
def isolated_connection():
    name = os.environ.get("VC_EQUIPMENT_TEST_DATABASE", "")
    if os.environ.get("VC_EQUIPMENT_TEST_CONFIRM") != "isolated-local-test-only":
        raise RuntimeError("Explicit isolated test confirmation required")
    if not re.fullmatch(r"VC_TEST_[A-Za-z0-9_]+", name, flags=re.ASCII):
        raise RuntimeError("Test database must be named VC_TEST_*")
    connection = pyodbc.connect(
        f"DRIVER={{{db.get_sql_server_driver()}}};SERVER=localhost;DATABASE={name};Trusted_Connection=yes;",
        timeout=5, autocommit=True)
    try:
        actual = connection.cursor().execute("SELECT DB_NAME()").fetchone()[0]
        if actual.casefold() != name.casefold():
            raise RuntimeError("Unexpected database")
        yield connection
    finally:
        connection.close()


def perform_import(module, source, digest, rows, allow=0):
    with isolated_connection() as connection:
        cursor = connection.cursor()
        cursor.execute("EXEC dbo.vc_inventory_import @module=?, @source_key=?, @file_hash=?, @rows=?, @allow_identical_rows=?",
                       module, source, digest, json.dumps(rows), allow)
        return cursor.fetchone()[0]


class ImportSqlIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("VC_EQUIPMENT_TEST_CONFIRM") != "isolated-local-test-only":
            raise unittest.SkipTest("Isolated SQL test database not authorized")
        cls.mode = os.environ.get("VC_EQUIPMENT_TEST_EXPECT", "")
        if cls.mode not in ("allow", "deny", "no_module", "inactive"):
            raise RuntimeError("VC_EQUIPMENT_TEST_EXPECT must be allow, deny, no_module or inactive")

    def setUp(self):
        self.key = "synthetic-" + uuid.uuid4().hex
        self.digest = hashlib.sha256(self.key.encode()).digest()
        self.rows = [{"row_number": 2, "fields": {"Name": self.key,
                      "InspectionType": "METROLOGIE", "EntryDate": "2020-01-01"}}]

    def require_allow(self):
        if self.mode != "allow":
            self.skipTest("Requires authorized test identity")

    def test_import_rejects_repeated_source_hash_and_matching_rows(self):
        self.require_allow()
        self.assertEqual(perform_import("EQUIPMENT", self.key, self.digest, self.rows), 1)
        with self.assertRaisesRegex(pyodbc.Error, "51409"):
            perform_import("EQUIPMENT", self.key, self.digest, self.rows)
        with self.assertRaisesRegex(pyodbc.Error, "51409"):
            perform_import("EQUIPMENT", self.key + "-other", self.digest, self.rows)
        with self.assertRaisesRegex(pyodbc.Error, "51410"):
            perform_import("EQUIPMENT", self.key + "-other", hashlib.sha256(b"other" + self.digest).digest(), self.rows)

    def test_failure_rolls_back_batch_and_permits_retry(self):
        self.require_allow()
        invalid = {"row_number": 3, "fields": {"Name": self.key + "-bad",
                   "InspectionType": "METROLOGIE", "EntryDate": "2099-01-01"}}
        with isolated_connection() as connection:
            cursor = connection.cursor()
            with self.assertRaises(pyodbc.Error):
                cursor.execute("EXEC dbo.vc_inventory_import @module=?, @source_key=?, @file_hash=?, @rows=?, @allow_identical_rows=?",
                               "EQUIPMENT", self.key, self.digest, json.dumps(self.rows + [invalid]), 0)
            self.assertEqual(cursor.execute("SELECT XACT_STATE()").fetchone()[0], 0)
            cursor.execute("EXEC dbo.vc_inventory @module=?, @action=?, @filter=?, @search=?, @data=?",
                           "EQUIPMENT", "list", "all", self.key, None)
            self.assertEqual(cursor.fetchall(), [])
        self.assertEqual(perform_import("EQUIPMENT", self.key, self.digest, self.rows), 1)

    def test_identical_sdv_rows_need_confirmation(self):
        self.require_allow()
        fields = {"PartName": self.key, "PartNumber": "0001", "EntryDate": "2020-01-01"}
        rows = [{"row_number": row, "fields": fields, "availability": "UNCONFIRMED"} for row in (2, 3)]
        with self.assertRaisesRegex(pyodbc.Error, "51406"):
            perform_import("SDV", self.key, self.digest, rows)
        self.assertEqual(perform_import("SDV", self.key, self.digest, rows, 1), 2)

    def test_simultaneous_identical_imports_only_one_succeeds(self):
        self.require_allow()
        barrier = threading.Barrier(2)
        outcomes = []
        def worker():
            barrier.wait(timeout=10)
            try:
                outcomes.append(perform_import("EQUIPMENT", self.key, self.digest, self.rows))
            except Exception as exc:
                outcomes.append(exc)
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(sum(value == 1 for value in outcomes), 1)
        self.assertEqual(sum(isinstance(value, pyodbc.Error) and "51409" in str(value) for value in outcomes), 1)

    def test_unauthorized_identity_is_denied(self):
        if self.mode not in ("deny", "no_module", "inactive"):
            self.skipTest("Requires a separately provisioned unauthorized identity")
        with self.assertRaisesRegex(pyodbc.Error, "51407"):
            perform_import("EQUIPMENT", self.key, self.digest, self.rows)

    def test_batch_rollback_at_each_position_and_retry_with_table_audit(self):
        self.require_allow()
        if os.environ.get("VC_STAGE7_PRIVILEGED_AUDIT") != "YES":
            self.skipTest("Requires separately provisioned privileged test auditor")
        for failed in range(3):
            with self.subTest(failed=failed):
                key = self.key + str(failed)
                digest = hashlib.sha256(key.encode()).digest()
                rows = []
                for index in range(3):
                    rows.append({"row_number": index + 2,
                                 "fields": {"Name": key + str(index), "InspectionType": "METROLOGIE",
                                            "EntryDate": "2099-01-01" if index == failed else "2020-01-01"},
                                 "inspection": {"InspectionType": "METROLOGIE", "InspectionDate": "2021-01-01", "DueDate": "2022-01-01"}})
                with isolated_connection() as connection:
                    cursor = connection.cursor()
                    with self.assertRaises(pyodbc.Error) as caught:
                        cursor.execute("EXEC dbo.vc_inventory_import @module=?, @source_key=?, @file_hash=?, @rows=?, @allow_identical_rows=?",
                                       "EQUIPMENT", key, digest, json.dumps(rows), 0)
                    self.assertIn("511", str(caught.exception))
                    self.assertNotIn("3915", str(caught.exception))
                    self.assertEqual(cursor.execute("SELECT XACT_STATE(), @@TRANCOUNT").fetchone()[:], (0, 0))
                    counts = cursor.execute("""SELECT
                        (SELECT COUNT(*) FROM dbo._EQUIPMENT WHERE Name LIKE ?),
                        (SELECT COUNT(*) FROM dbo._EQUIPMENT_INSPECTIONS i JOIN dbo._EQUIPMENT e ON e.EquipmentID=i.EquipmentID WHERE e.Name LIKE ?),
                        (SELECT COUNT(*) FROM dbo._INVENTORY_IMPORT_BATCH WHERE ModuleName=N'EQUIPMENT' AND SourceKey=?),
                        (SELECT COUNT(*) FROM dbo._INVENTORY_IMPORT_ROW WHERE ModuleName=N'EQUIPMENT' AND SourceKey=?)""",
                        key + '%', key + '%', key, key).fetchone()
                    self.assertEqual(tuple(counts), (0, 0, 0, 0))
                rows[failed]["fields"]["EntryDate"] = "2020-01-01"
                self.assertEqual(perform_import("EQUIPMENT", key, digest, rows), 3)

    def test_valid_sdv_movement_history_and_ledger(self):
        self.require_allow()
        if os.environ.get("VC_STAGE7_PRIVILEGED_AUDIT") != "YES":
            self.skipTest("Requires separately provisioned privileged test auditor")
        rows = [{"row_number": 2, "fields": {"PartName": self.key, "PartNumber": "0001", "EntryDate": "2020-01-01"},
                 "availability": "AVAILABLE", "movement": {"custodian": "synthetic", "technician": "synthetic", "handed_at": "2021-01-01T10:00:00", "received_at": "2021-01-01T11:00:00"}}]
        self.assertEqual(perform_import("SDV", self.key, self.digest, rows), 1)
        with isolated_connection() as connection:
            cursor = connection.cursor()
            row = cursor.execute("""SELECT s.SDVID, b.FileHash, r.EntityID, r.SourceRow,
                (SELECT COUNT(*) FROM dbo._SDV_MOVEMENTS m WHERE m.SDVID=s.SDVID)
                FROM dbo._INVENTORY_IMPORT_BATCH b JOIN dbo._INVENTORY_IMPORT_ROW r
                  ON r.ModuleName=b.ModuleName AND r.SourceKey=b.SourceKey
                JOIN dbo._SDV s ON s.SDVID=r.EntityID
                WHERE b.ModuleName=N'SDV' AND b.SourceKey=?""", self.key).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual((row[0], row[2], row[3], row[4]), (row[0], row[0], 2, 1))
            self.assertEqual(bytes(row[1]), self.digest)
