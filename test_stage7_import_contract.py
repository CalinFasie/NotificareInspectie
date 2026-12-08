"""Static checks only; these do not verify SQL Server execution."""
import re
import unittest
from pathlib import Path


class ImportTransactionContractTests(unittest.TestCase):
    def test_import_avoids_insert_exec_and_uses_output(self):
        sql = Path('inventory_import_sql.sql').read_text(encoding='utf-8')
        self.assertNotRegex(sql, r'(?is)INSERT\s+@result\s+EXEC')
        self.assertRegex(sql, r'(?i)@result_id\s*=\s*@\w+\s+OUTPUT')
        self.assertIn('XACT_STATE()', sql)
        self.assertIn('ROLLBACK TRANSACTION', sql)

    def test_migration_uses_revision_three(self):
        sql = Path('inventory_schema.sql').read_text(encoding='utf-8')
        self.assertIn('@stored_revision <> 3', sql)
        self.assertIn('ScriptRevision = 3', sql)
