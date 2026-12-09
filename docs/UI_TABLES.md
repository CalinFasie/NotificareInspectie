# VehicleCheck tables

Every application `ttk.Treeview`, including history and user-configuration
dialogs, uses the shared presentation helpers in `table_ui.py`. The existing
tree column (`#0`) displays a narrow, centered `Nr. crt.` column. Its row
number is set from the current display order after loading or sorting; record
IIDs and the values returned by Treeview remain unchanged. This keeps the
number strictly visual and preserves record selection, filters, and exports.

Rows alternate between white (`#FFFFFF`) and light gray (`#F0F0F0`). The shared
`renumber_table()` helper assigns both the number and stripe from current
display order, while preserving existing row tags such as countdown and status
warnings. Refreshes, filters, and sorts therefore restart the pattern at row 1.

The shared style gives tables a consistent header, row height, selection
colors, and outer border. Existing per-row foreground tags remain active.
Column widths, resize behavior, and both scrollbar axes continue to be
controlled by each view.

## Tk 8.6 row-separator limitation

The application runtime currently uses Tk 8.6.15. The public `ttk.Treeview`
style options include row height, colors, and padding, but no border or
separator at the bottom of each row. The same limitation applies across the
seven tables using the shared helper, so there is no native style setting that
adds a thin horizontal line while preserving the existing rendering.

A real row line would need a custom theme element/layout or a separate overlay
that tracks scrolling, resizing, and row visibility. Both approaches add
theme-specific or synchronization code and risk selection and row-color
rendering. They are intentionally not used under the requirement to keep the
implementation simple and robust. The requested visual grouping is
implemented with alternating row fills instead of physical separator lines.
This uses existing Treeview tag support and requires no overlay or additional
widget.
