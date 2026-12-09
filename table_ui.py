"""Shared presentation helpers for VehicleCheck Treeview tables."""

from tkinter import ttk


TREEVIEW_STYLE = "VehicleCheck.Treeview"
HEADING_STYLE = "Treeview.Heading"
ODD_ROW_TAG = "table_odd"
EVEN_ROW_TAG = "table_even"
ROW_BAND_TAGS = {ODD_ROW_TAG, EVEN_ROW_TAG}


def configure_table(tree):
    """Show a narrow visual row number and apply the shared table styles."""
    tree.configure(show="tree headings", style=TREEVIEW_STYLE)
    tree.heading("#0", text="Nr. crt.")
    tree.column("#0", width=58, minwidth=58, stretch=False, anchor="center")
    if hasattr(tree, "tag_configure"):
        tree.tag_configure(ODD_ROW_TAG, background="#FFFFFF")
        tree.tag_configure(EVEN_ROW_TAG, background="#F0F0F0")

    # Fake widgets used by unit tests do not have a Tcl interpreter.
    if hasattr(tree, "tk"):
        style = ttk.Style(tree)
        style.configure(
            TREEVIEW_STYLE,
            rowheight=24,
            bordercolor="#9AA4AE",
            lightcolor="#9AA4AE",
            darkcolor="#9AA4AE",
            borderwidth=1,
            relief="solid",
        )
        style.configure(
            HEADING_STYLE,
            background="#DCE6F1",
            foreground="#202124",
            bordercolor="#8793A0",
            lightcolor="#8793A0",
            darkcolor="#8793A0",
            borderwidth=1,
            relief="raised",
            padding=(5, 4),
        )


def renumber_table(tree):
    """Refresh row numbers and alternating backgrounds in display order."""
    for number, item_id in enumerate(tree.get_children(), start=1):
        tags = tuple(tree.item(item_id, "tags") or ())
        tags = tuple(tag for tag in tags if tag not in ROW_BAND_TAGS)
        band = ODD_ROW_TAG if number % 2 else EVEN_ROW_TAG
        tree.item(item_id, text=str(number), tags=tags + (band,))
