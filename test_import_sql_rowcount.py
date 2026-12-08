"""Static regression checks; they do not execute SQL Server."""

import re
import unittest
from pathlib import Path


class ImportInstallSqlTests(unittest.TestCase):
    def setUp(self):
        self.source = Path('inventory_import_sql.sql').read_text(encoding='utf-8')
        self.wrapper = Path('docs/carsm_test_ssms/04_import.sql').read_text(encoding='utf-8')

    def test_reserved_column_in_create_and_dynamic_insert(self):
        self.assertRegex(self.source, r'\[RowCount\]\s+int\s+NOT NULL')
        self.assertRegex(self.source, r'INSERT dbo\._INVENTORY_IMPORT_BATCH\([^\n]*\[RowCount\]\)')
        self.assertEqual(len(re.findall(r'(?<![@\[])\bRowCount\b(?!\])', self.source, re.I)), 0)
        self.assertIn('@@ROWCOUNT', self.source)

    def test_wrapper_contains_exact_current_source_and_target_guards(self):
        self.assertTrue(self.wrapper.endswith(self.source))
        self.assertIn("DB_NAME() COLLATE Latin1_General_100_BIN2 <> N'CARSM_TEST'", self.wrapper)
        self.assertIn("SERVERPROPERTY('ServerName')", self.wrapper)

    def test_existing_or_partial_objects_are_reported_and_refused_before_changes(self):
        self.assertIn('THROW 51413', self.source)
        refusal = self.source.index('THROW 51413')
        self.assertLess(refusal, self.source.index('BEGIN TRANSACTION;'))
        self.assertLess(refusal, self.source.index('CREATE TABLE dbo._INVENTORY_IMPORT_BATCH'))
        for item in ('_INVENTORY_IMPORT_BATCH', '_INVENTORY_IMPORT_ROW', 'vc_inventory_import'):
            self.assertIn("OBJECT_ID(N'dbo." + item + "') IS NOT NULL", self.source[:refusal])
        self.assertIn('sys.indexes', self.source[:refusal])
        self.assertIn('sys.columns', self.source[:refusal])


if __name__ == '__main__':
    unittest.main()
