import unittest
from datetime import date

from inventory_rules import equipment_status, validate_management_dates, validate_inspection_dates


class InventoryRulesTests(unittest.TestCase):
    def test_management_dates(self):
        today = date(2026, 12, 8)
        validate_management_dates(date(2026, 12, 7), None, today)
        validate_management_dates(date(2026, 12, 7), today, today)
        for entry, exit_date in ((None, None), (today, None),
                                 (date(2026, 12, 7), date(2026, 12, 6)),
                                 (date(2026, 12, 7), date(2026, 12, 9))):
            with self.subTest(entry=entry, exit=exit_date):
                with self.assertRaises(ValueError):
                    validate_management_dates(entry, exit_date, today)

    def test_equipment_status_boundaries(self):
        today = date(2026, 12, 8)
        for due, expected in ((date(2026, 12, 7), "Expirat"),
                              (today, "Scadență apropiată"),
                              (date(2027, 1, 7), "Scadență apropiată"),
                              (date(2027, 1, 8), "Urmează verificarea"),
                              (date(2027, 2, 6), "Urmează verificarea"),
                              (date(2027, 2, 7), "Valabil"),
                              (None, "Date incomplete")):
            with self.subTest(due=due):
                self.assertEqual(equipment_status("METROLOGIE", date(2026, 1, 1), due, today), expected)
        self.assertEqual(equipment_status("METROLOGIE", None, today, today), "Date incomplete")
        self.assertEqual(equipment_status("NU NECESITA", None, None, today), "Nu se aplică")
        self.assertEqual(equipment_status("METROLOGIE", None, today, today, inactive=True), "Ieșit din gestiune")

    def test_inspection_requires_dates_in_order_and_inside_management_interval(self):
        entry = date(2026, 1, 1)
        validate_inspection_dates(date(2026, 2, 1), date(2026, 3, 1), entry, None)
        for checked, due, exit_date in ((None, date(2026, 3, 1), None),
                                        (date(2025, 12, 31), date(2026, 3, 1), None),
                                        (date(2026, 2, 1), date(2026, 1, 31), None),
                                        (date(2026, 2, 1), date(2026, 3, 1), date(2026, 1, 31))):
            with self.subTest(checked=checked, due=due, exit_date=exit_date):
                with self.assertRaises(ValueError):
                    validate_inspection_dates(checked, due, entry, exit_date)
