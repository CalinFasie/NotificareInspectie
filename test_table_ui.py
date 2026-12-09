import unittest

from table_ui import configure_table, renumber_table


class FakeTree:
    def __init__(self):
        self.options = {}
        self.columns = {}
        self.headings = {}
        self.rows = {"record-a": {"text": "", "values": ("A",), "tags": ("countdown_warning",)},
                     "record-b": {"text": "", "values": ("B",), "tags": ()}}
        self.order = ["record-a", "record-b"]
        self.tags = {}

    def configure(self, **kwargs):
        self.options.update(kwargs)

    def column(self, name, **kwargs):
        self.columns[name] = kwargs

    def heading(self, name, **kwargs):
        self.headings[name] = kwargs

    def tag_configure(self, name, **kwargs):
        self.tags[name] = kwargs

    def get_children(self, _item=""):
        return tuple(self.order)

    def item(self, iid, key=None, **kwargs):
        self.rows[iid].update(kwargs)
        if key:
            return self.rows[iid].get(key)
        return self.rows[iid]


class TableUiTests(unittest.TestCase):
    def test_table_adds_centered_sequence_without_changing_record_values_or_ids(self):
        tree = FakeTree()

        configure_table(tree)
        renumber_table(tree)

        self.assertEqual(tree.options["show"], "tree headings")
        self.assertEqual(tree.headings["#0"]["text"], "Nr. crt.")
        self.assertEqual(tree.columns["#0"]["anchor"], "center")
        self.assertEqual(tree.rows["record-a"]["text"], "1")
        self.assertEqual(tree.rows["record-b"]["text"], "2")
        self.assertEqual(tree.rows["record-a"]["values"], ("A",))
        self.assertIn("countdown_warning", tree.rows["record-a"]["tags"])
        self.assertEqual(tree.get_children(), ("record-a", "record-b"))

    def test_renumbering_tracks_current_tree_order_after_sort_or_filter(self):
        tree = FakeTree()
        tree.order = ["record-b"]

        renumber_table(tree)

        self.assertEqual(tree.rows["record-b"]["text"], "1")

    def test_row_bands_follow_display_order_and_preserve_existing_tags(self):
        tree = FakeTree()

        configure_table(tree)
        renumber_table(tree)

        self.assertEqual(tree.tags["table_odd"]["background"], "#FFFFFF")
        self.assertEqual(tree.tags["table_even"]["background"], "#F0F0F0")
        self.assertIn("countdown_warning", tree.rows["record-a"]["tags"])
        self.assertIn("table_odd", tree.rows["record-a"]["tags"])
        self.assertIn("table_even", tree.rows["record-b"]["tags"])

        tree.order.reverse()
        renumber_table(tree)

        self.assertEqual(tree.rows["record-b"]["text"], "1")
        self.assertIn("table_odd", tree.rows["record-b"]["tags"])
        self.assertNotIn("table_even", tree.rows["record-b"]["tags"])
        self.assertIn("table_even", tree.rows["record-a"]["tags"])
        self.assertIn("countdown_warning", tree.rows["record-a"]["tags"])


if __name__ == "__main__":
    unittest.main()
