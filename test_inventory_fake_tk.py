"""Small deterministic widget doubles for Inventory GUI unit tests."""

from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


class Variable:
    def __init__(self, master=None, value=""):
        self.value = value

    def get(self, *args):
        return self.value

    def set(self, value):
        self.value = value

    def trace_add(self, *args):
        pass


class Widget:
    def __init__(self, parent=None, *args, **kwargs):
        self.parent = parent
        self.children = []
        self.options = dict(kwargs)
        self.destroyed = False
        self.bindings = {}
        if isinstance(parent, Widget):
            parent.children.append(self)

    def pack(self, *args, **kwargs):
        return self

    def grid(self, *args, **kwargs):
        return self

    def configure(self, **kwargs):
        self.options.update(kwargs)

    config = configure

    def cget(self, key):
        return self.options.get(key)

    def __getitem__(self, key):
        return self.options[key]

    def __setitem__(self, key, value):
        self.options[key] = value

    def bind(self, event, callback, *args, **kwargs):
        self.bindings[event] = callback

    def columnconfigure(self, *args, **kwargs):
        pass

    def rowconfigure(self, *args, **kwargs):
        pass

    grid_columnconfigure = columnconfigure
    grid_rowconfigure = rowconfigure

    def set(self, *args):
        if args and "textvariable" in self.options:
            self.options["textvariable"].set(args[0])

    def get(self, *args):
        variable = self.options.get("textvariable")
        return variable.get() if variable is not None else self.options.get("value", "")

    def insert(self, index, value):
        if "textvariable" in self.options:
            self.options["textvariable"].set(value)
        else:
            self.options["value"] = value

    def delete(self, *args):
        if "textvariable" in self.options:
            self.options["textvariable"].set("")
        else:
            self.options["value"] = ""

    def title(self, *args):
        pass

    def transient(self, *args):
        pass

    def grab_set(self):
        pass

    def grab_release(self):
        pass

    def protocol(self, *args):
        pass

    def geometry(self, *args):
        pass

    def resizable(self, *args):
        pass

    def destroy(self):
        self.destroyed = True
        for child in self.children:
            child.destroy()

    def winfo_exists(self):
        return not self.destroyed

    def winfo_toplevel(self):
        return self

    def winfo_children(self):
        return list(self.children)

    def focus_set(self):
        pass

    def after_cancel(self, *args):
        pass

    def state(self, states=None):
        if states is not None:
            for value in states:
                self.options["state"] = "normal" if value == "!disabled" else value
        return (self.options.get("state", "normal"),)


class Tree(Widget):
    def __init__(self, parent=None, *args, **kwargs):
        super().__init__(parent, *args, **kwargs)
        self.rows = {}
        self.selected = ()
        self.headers = {}

    def heading(self, column, **kwargs):
        self.headers[column] = kwargs

    def column(self, *args, **kwargs):
        pass

    def tag_configure(self, *args, **kwargs):
        pass

    def get_children(self, *args):
        return tuple(self.rows)

    def insert(self, parent, index, iid=None, **kwargs):
        self.rows[str(iid)] = kwargs
        return str(iid)

    def delete(self, *items):
        for item in items:
            self.rows.pop(str(item), None)

    def selection(self):
        return self.selected

    def selection_set(self, item):
        self.selected = (str(item),)

    def selection_remove(self, *items):
        self.selected = ()

    def exists(self, item):
        return str(item) in self.rows

    def item(self, item, key=None, **kwargs):
        row = self.rows[str(item)]
        row.update(kwargs)
        return row.get(key) if key else row

    def move(self, item, parent, index):
        pairs = list(self.rows.items())
        entry = next(pair for pair in pairs if pair[0] == str(item))
        pairs.remove(entry)
        pairs.insert(index, entry)
        self.rows = dict(pairs)

    def set(self, item, column):
        columns = self.options.get("columns", ())
        return self.rows[str(item)]["values"][columns.index(column)]

    def focus(self, *args):
        pass

    def see(self, *args):
        pass

    def yview(self, *args):
        pass

    def xview(self, *args):
        pass

    def destroy(self):
        self.rows.clear()
        self.selected = ()
        super().destroy()


@contextmanager
def simulated_module(module):
    ttk = SimpleNamespace(Frame=Widget, Label=Widget, Combobox=Widget, Entry=Widget,
                          Button=Widget, Treeview=Tree, Scrollbar=Widget)
    tk = SimpleNamespace(StringVar=Variable, Toplevel=Widget, Text=Widget, TclError=RuntimeError)
    backend = MagicMock()
    backend.list_equipment.return_value = []
    backend.list_sdv.return_value = []
    with patch.object(module, "ttk", ttk), patch.object(module, "tk", tk), \
         patch.object(module, "inventory_db", backend), patch.object(module, "messagebox", MagicMock()), \
         patch.object(module, "app_today", return_value=date(2026, 12, 8)):
        yield backend
