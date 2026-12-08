"""Opt-in security checks using synthetic Windows identities on a local test DB.

Run with the same VC_EQUIPMENT_TEST_* safety guard as the other SQL tests.
Fixture identities and their role membership must be prepared separately by the
test DBA. No credentials, real usernames, or source data are embedded here.
"""

import os
import unittest
from unittest.mock import patch

import inventory_db
import pyodbc
from integration_equipment_sql import test_scope


# Each DML statement has an empty input or predicate: it can never alter data,
# including if the test account unexpectedly has direct table permissions.
DIRECT_TESTS = {
    "migration_state": (
        "SELECT TOP (0) Version FROM dbo._INVENTORY_MIGRATION_STATE",
        "INSERT INTO dbo._INVENTORY_MIGRATION_STATE(Version, StructureSignature) SELECT CAST(NULL AS int), CAST(NULL AS varbinary(32)) WHERE 1=0",
        "UPDATE dbo._INVENTORY_MIGRATION_STATE SET Version=Version WHERE 1=0",
        "DELETE FROM dbo._INVENTORY_MIGRATION_STATE WHERE 1=0",
    ),
    "access": (
        "SELECT TOP (0) ConfigID FROM dbo._USER_MODULE_ACCESS",
        "INSERT INTO dbo._USER_MODULE_ACCESS(ConfigID, ModuleName) SELECT CAST(NULL AS int), CAST(NULL AS nvarchar(20)) WHERE 1=0",
        "UPDATE dbo._USER_MODULE_ACCESS SET ModuleName=ModuleName WHERE 1=0",
        "DELETE FROM dbo._USER_MODULE_ACCESS WHERE 1=0",
    ),
    "identity": (
        "SELECT TOP (0) ConfigID FROM dbo._USER_MODULE_IDENTITY",
        "INSERT INTO dbo._USER_MODULE_IDENTITY(LoginSid, ConfigID) SELECT CAST(NULL AS varbinary(85)), CAST(NULL AS int) WHERE 1=0",
        "UPDATE dbo._USER_MODULE_IDENTITY SET ConfigID=ConfigID WHERE 1=0",
        "DELETE FROM dbo._USER_MODULE_IDENTITY WHERE 1=0",
    ),
    "equipment": (
        "SELECT TOP (0) EquipmentID FROM dbo._EQUIPMENT",
        "INSERT INTO dbo._EQUIPMENT(Name, InspectionType, EntryDate) SELECT CAST(NULL AS nvarchar(250)), CAST(NULL AS nvarchar(100)), CAST(NULL AS date) WHERE 1=0",
        "UPDATE dbo._EQUIPMENT SET Name=Name WHERE 1=0",
        "DELETE FROM dbo._EQUIPMENT WHERE 1=0",
    ),
    "inspections": (
        "SELECT TOP (0) InspectionID FROM dbo._EQUIPMENT_INSPECTIONS",
        "INSERT INTO dbo._EQUIPMENT_INSPECTIONS(EquipmentID, InspectionType, RecordedByConfigID) SELECT CAST(NULL AS int), CAST(NULL AS nvarchar(100)), CAST(NULL AS int) WHERE 1=0",
        "UPDATE dbo._EQUIPMENT_INSPECTIONS SET InspectionType=InspectionType WHERE 1=0",
        "DELETE FROM dbo._EQUIPMENT_INSPECTIONS WHERE 1=0",
    ),
    "sdv": (
        "SELECT TOP (0) SDVID FROM dbo._SDV",
        "INSERT INTO dbo._SDV(PartName, PartNumber, EntryDate) SELECT CAST(NULL AS nvarchar(250)), CAST(NULL AS nvarchar(1000)), CAST(NULL AS date) WHERE 1=0",
        "UPDATE dbo._SDV SET PartName=PartName WHERE 1=0",
        "DELETE FROM dbo._SDV WHERE 1=0",
    ),
    "movements": (
        "SELECT TOP (0) MovementID FROM dbo._SDV_MOVEMENTS",
        "INSERT INTO dbo._SDV_MOVEMENTS(SDVID, Custodian, Technician, HandedAt, HandedByConfigID) SELECT CAST(NULL AS int), CAST(NULL AS nvarchar(200)), CAST(NULL AS nvarchar(200)), CAST(NULL AS datetime2), CAST(NULL AS int) WHERE 1=0",
        "UPDATE dbo._SDV_MOVEMENTS SET Custodian=Custodian WHERE 1=0",
        "DELETE FROM dbo._SDV_MOVEMENTS WHERE 1=0",
    ),
}

COLUMN_TESTS = (
    "SELECT TOP (0) Name FROM dbo._EQUIPMENT",
    "UPDATE dbo._EQUIPMENT SET Name=Name WHERE 1=0",
    "SELECT TOP (0) PartNumber FROM dbo._SDV",
    "UPDATE dbo._SDV SET PartNumber=PartNumber WHERE 1=0",
)


class InventorySecuritySqlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("VC_EQUIPMENT_TEST_CONFIRM") != "isolated-local-test-only":
            raise unittest.SkipTest("No authorized isolated SQL test database configured")
        cls.case = os.environ.get("VC_INVENTORY_SECURITY_CASE", "")
        if cls.case not in ("allow", "unmapped", "inactive", "ungranted"):
            raise RuntimeError("Choose a prepared test identity: allow, unmapped, inactive, or ungranted")
        cls.scope_patch = patch("inventory_db.db.connection_scope", test_scope)
        cls.scope_patch.start()
        cls.addClassCleanup(cls.scope_patch.stop)
        with test_scope() as connection:
            row = connection.cursor().execute(
                "SELECT IS_SRVROLEMEMBER('sysadmin'), IS_ROLEMEMBER('db_owner')"
            ).fetchone()
            if row[0] != 0 or row[1] != 0:
                raise RuntimeError("Use a non-privileged, explicitly mapped test Windows identity")

    def test_module_authorization_matches_fixture(self):
        if self.case == "allow":
            self.assertTrue(inventory_db.has_access("EQUIPMENT"))
            self.assertTrue(inventory_db.has_access("SDV"))
            inventory_db.list_equipment()
            inventory_db.list_sdv()
        elif self.case == "ungranted":
            self.assertFalse(inventory_db.has_access("EQUIPMENT"))
            self.assertFalse(inventory_db.has_access("SDV"))
            with self.assertRaisesRegex(pyodbc.Error, "51104"):
                inventory_db.list_equipment()
            with self.assertRaisesRegex(pyodbc.Error, "51203"):
                inventory_db.list_sdv()
        else:
            with self.assertRaisesRegex(pyodbc.Error, "51012"):
                inventory_db.has_access("EQUIPMENT")
            with self.assertRaisesRegex(pyodbc.Error, "51104"):
                inventory_db.list_equipment()
            with self.assertRaisesRegex(pyodbc.Error, "51203"):
                inventory_db.list_sdv()

    def test_direct_inventory_table_access_is_denied(self):
        for table, commands in DIRECT_TESTS.items():
            for operation, sql in zip(("SELECT", "INSERT", "UPDATE", "DELETE"), commands):
                with self.subTest(table=table, operation=operation), test_scope() as connection:
                    with self.assertRaisesRegex(pyodbc.Error, r"\b229\b"):
                        connection.cursor().execute(sql)
                    connection.rollback()

    def test_column_grants_do_not_bypass_the_boundary(self):
        # The DBA may grant SELECT/UPDATE at column level to the synthetic
        # identity or its inherited test role to exercise SQL Server's
        # column-versus-table precedence. Unexpected success is a real failure.
        for sql in COLUMN_TESTS:
            with self.subTest(sql=sql), test_scope() as connection:
                with self.assertRaisesRegex(pyodbc.Error, r"\b229\b"):
                    connection.cursor().execute(sql)
                connection.rollback()

    def test_inherited_role_fixture_has_explicit_table_or_column_grants(self):
        if os.environ.get("VC_INVENTORY_TEST_INHERITED_GRANTS") != "required":
            self.skipTest("Provision the separate inherited-grant identity fixture to run this case")
        with test_scope() as connection:
            cursor = connection.cursor()
            self.assertEqual(cursor.execute("SELECT IS_ROLEMEMBER('VC_TEST_InheritedInventory')").fetchone()[0], 1)
            grants = cursor.execute("""
                SELECT p.permission_name, p.minor_id
                FROM sys.database_permissions AS p
                JOIN sys.database_principals AS r ON r.principal_id=p.grantee_principal_id
                WHERE r.name=N'VC_TEST_InheritedInventory'
                  AND p.class=1 AND p.major_id=OBJECT_ID(N'dbo._EQUIPMENT')
                  AND p.state IN ('G', 'W') AND p.permission_name IN ('SELECT', 'UPDATE')
            """).fetchall()
            self.assertTrue(any(row[0] == "SELECT" and row[1] > 0 for row in grants), "Synthetic inherited role needs a column SELECT grant")
            self.assertTrue(any(row[0] == "UPDATE" and row[1] > 0 for row in grants), "Synthetic inherited role needs a column UPDATE grant")

    def test_account_cannot_create_a_dbo_owned_bypass_module(self):
        # A caller with both permissions can create an ownership-chain bypass;
        # inspect the effective permissions without creating a bypass object.
        with test_scope() as connection:
            row = connection.cursor().execute(
                "SELECT HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE PROCEDURE'), "
                "HAS_PERMS_BY_NAME('dbo', 'SCHEMA', 'ALTER')"
            ).fetchone()
            self.assertIn(row[0], (0, 1))
            self.assertIn(row[1], (0, 1))
            self.assertFalse(row[0] == 1 and row[1] == 1,
                             "Test principal can create a dbo-owned bypass module")


if __name__ == "__main__":
    unittest.main()
