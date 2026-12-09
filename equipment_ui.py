"""Equipment tab backed exclusively by the authorized Inventory API."""

import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

import inventory_db
import inventory_export
from inventory_export_ui import export_dialog
from config import app_today
from inventory_rules import equipment_status, validate_inspection_dates, validate_management_dates
from table_ui import configure_table, renumber_table


DATE_FORMAT = "%d.%m.%Y"
ALL = "Toate"
STATE_FILTERS = {"Active": "active", "Inactive": "inactive", "Toate": "all"}
INSPECTION_TYPES = ("ETALONARE", "METROLOGIE", "ISCIR", "NU NECESITA", "GAR 3 ANI")
STATUSES = ("Expirat", "Scadență apropiată", "Urmează verificarea", "Valabil", "Date incomplete", "Nu se aplică", "Ieșit din gestiune")
STATUS_TAGS = {"Expirat": "red", "Scadență apropiată": "orange", "Urmează verificarea": "blue", "Date incomplete": "purple", "Nu se aplică": "gray", "Ieșit din gestiune": "gray"}
COLUMNS = ("Name", "Brand", "SerialNumber", "InspectionType", "IntervalYears", "LastInspectionDate", "LastDueDate", "TechnicianWorkplace", "Location", "EntryDate", "ExitDate", "Countdown", "InspectionStatus", "ManagementStatus")
HEADINGS = ("Denumire", "Marcă", "Serie", "Tip verificare", "Interval ani", "Ultima verificare", "Scadență", "Tehnician / Post", "Locație", "Intrare gestiune", "Ieșire gestiune", "Countdown", "Stare verificare", "Stare gestiune")


def parse_date(text, required=True):
    value = text.strip()
    if not value and not required:
        return None
    try:
        parsed = datetime.strptime(value, DATE_FORMAT).date()
    except (ValueError, TypeError) as exc:
        raise ValueError("Introdu data în formatul ZZ.LL.AAAA.") from exc
    if parsed.strftime(DATE_FORMAT) != value:
        raise ValueError("Introdu data în formatul ZZ.LL.AAAA.")
    return parsed


def _date_text(value):
    return value.strftime(DATE_FORMAT) if value is not None else ""


def equipment_display(row, today):
    checked = row.LastInspectionDate
    due = row.LastDueDate
    inactive = row.ExitDate is not None
    status = equipment_status(row.InspectionType, checked, due, today, inactive=inactive)
    countdown = (due - today).days if due is not None else None
    values = (row.Name, row.Brand or "", row.SerialNumber or "", row.InspectionType,
              row.IntervalYears or "", _date_text(checked), _date_text(due),
              row.TechnicianWorkplace or "", row.Location or "", _date_text(row.EntryDate),
              _date_text(row.ExitDate), "" if countdown is None else countdown,
              status, "Inactiv" if inactive else "Activ")
    return {"values": values, "status": status, "countdown": countdown,
            "tag": STATUS_TAGS.get(status, "normal")}


def filter_equipment(rows, location, inspection_type, status, today):
    def matches(value, wanted):
        return wanted in (None, "", ALL) or value == wanted
    return [row for row in rows
            if matches(row.Location or "", location)
            and matches(row.InspectionType or "", inspection_type)
            and matches(equipment_display(row, today)["status"], status)]


class WriteOutcomeUnknown(RuntimeError):
    """The server may have committed even though the client saw an error."""


class EquipmentView:
    def __init__(self, parent, require_access):
        self.require_access = require_access
        self.frame = ttk.Frame(parent)
        self._destroyed = False
        self._dialogs = set()
        self._rows = {}
        self._sort_reverse = {}
        self._active_sort = None
        self.state_var = tk.StringVar(master=self.frame, value="Active")
        self.search_var = tk.StringVar(master=self.frame)
        self.location_var = tk.StringVar(master=self.frame, value=ALL)
        self.type_var = tk.StringVar(master=self.frame, value=ALL)
        self.status_var = tk.StringVar(master=self.frame, value=ALL)

        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1)
        filters = ttk.Frame(self.frame)
        filters.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        ttk.Label(filters, text="Gestiune").pack(side="left")
        self.state_filter = ttk.Combobox(filters, textvariable=self.state_var, values=tuple(STATE_FILTERS), state="readonly", width=10)
        self.state_filter.pack(side="left", padx=3)
        ttk.Label(filters, text="Căutare").pack(side="left")
        search = ttk.Entry(filters, textvariable=self.search_var, width=20)
        search.pack(side="left", padx=3)
        search.bind("<Return>", lambda _event: self._action(self.refresh))
        ttk.Button(filters, text="Caută", command=lambda: self._action(self.refresh)).pack(side="left", padx=3)
        self.location_filter = self._filter(filters, "Locație", self.location_var, (ALL,))
        self.type_filter = self._filter(filters, "Tip", self.type_var, (ALL,))
        self.status_filter = self._filter(filters, "Stare", self.status_var, (ALL,) + STATUSES)
        self.state_filter.bind("<<ComboboxSelected>>", lambda _event: self._action(self.refresh))

        table = ttk.Frame(self.frame)
        table.grid(row=1, column=0, sticky="nsew", padx=8)
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=COLUMNS, show="headings", selectmode="browse")
        configure_table(self.tree)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        for column, heading in zip(COLUMNS, HEADINGS):
            self.tree.heading(column, text=heading, command=lambda name=column: self.sort_column(name))
            self.tree.column(column, width=125, minwidth=80, anchor="center", stretch=True)
        for tag, color in (("red", "red"), ("orange", "#b85c00"), ("blue", "blue"), ("purple", "purple"), ("gray", "gray")):
            self.tree.tag_configure(tag, foreground=color)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        actions = ttk.Frame(self.frame)
        actions.grid(row=2, column=0, sticky="ew", padx=8, pady=8)
        self.buttons = {}
        for key, text, callback in (
            ("add", "Adaugă", self.add_dialog), ("edit", "Editează", self.edit_dialog),
            ("inspection", "Înregistrează verificare", self.inspection_dialog),
            ("history", "Istoric verificări", self.history_dialog),
            ("exit", "Ieșire din gestiune", self.exit_dialog),
            ("reactivate", "Reactivează", self.reactivate), ("reload", "Reîncarcă", self.refresh),
            ("export", "Export Excel", self.export_excel),
        ):
            button = ttk.Button(actions, text=text, command=lambda fn=callback: self._action(fn))
            button.pack(side="left", padx=3)
            self.buttons[key] = button
        self._update_buttons()

    def _filter(self, parent, label, variable, values):
        ttk.Label(parent, text=label).pack(side="left", padx=(6, 0))
        box = ttk.Combobox(parent, textvariable=variable, values=values, state="readonly", width=14)
        box.pack(side="left", padx=3)
        box.bind("<<ComboboxSelected>>", lambda _event: self._action(self.refresh))
        return box

    def _check(self):
        if self._destroyed:
            raise PermissionError("Modulul nu mai este disponibil.")
        self.require_access()

    def _close_after_denial(self):
        if not self._destroyed:
            try:
                self.destroy()
            except Exception:
                pass

    def _can_report(self):
        if self._destroyed:
            return False
        try:
            self._check()
        except Exception:
            self._close_after_denial()
            return False
        return not self._destroyed

    def _action(self, callback):
        try:
            self._check()
            return callback()
        except PermissionError:
            self._close_after_denial()
            return None
        except Exception as exc:
            if self._can_report():
                message = str(exc) if isinstance(exc, ValueError) else "Operațiunea nu a reușit. Reîncarcă datele și încearcă din nou."
                messagebox.showerror("Echipamente", message, parent=self.frame)
                if not isinstance(exc, ValueError):
                    try:
                        self.refresh()
                    except Exception:
                        pass
            return None

    def _write(self, operation):
        self._check()
        try:
            return operation()
        except Exception as exc:
            raise WriteOutcomeUnknown() from exc

    def _reload_after_write(self, confirmed):
        try:
            self.refresh()
        except PermissionError:
            self._close_after_denial()
            return
        except Exception:
            if self._can_report():
                message = ("Salvarea a fost confirmată, dar reîncărcarea nu a reușit. "
                           "Reîncarcă datele înainte de a continua." if confirmed else
                           "Reîncărcarea nu a reușit. Verifică datele înainte de a repeta operațiunea.")
                messagebox.showwarning("Echipamente", message, parent=self.frame)

    def _unknown_write(self):
        if not self._can_report():
            return
        messagebox.showwarning(
            "Echipamente",
            "Rezultatul salvării este necunoscut. Verifică datele înainte de a repeta operațiunea.",
            parent=self.frame,
        )
        self._reload_after_write(confirmed=False)

    def load(self):
        self.refresh()

    def refresh(self):
        self._check()
        state = STATE_FILTERS[self.state_var.get()]
        selected = self.tree.selection()
        selected_id = selected[0] if selected else None
        rows = inventory_db.list_equipment(state, self.search_var.get().strip())
        self._check()
        today = app_today()
        visible = filter_equipment(rows, self.location_var.get(), self.type_var.get(), self.status_var.get(), today)
        self.location_filter.configure(values=(ALL,) + tuple(sorted({r.Location for r in rows if r.Location})))
        self.type_filter.configure(values=(ALL,) + tuple(sorted({r.InspectionType for r in rows if r.InspectionType})))
        self.tree.delete(*self.tree.get_children())
        self._active_sort = None
        self._rows = {str(row.EquipmentID): row for row in visible}
        for row in visible:
            display = equipment_display(row, today)
            self.tree.insert("", "end", iid=str(row.EquipmentID), values=display["values"], tags=(display["tag"],))
        renumber_table(self.tree)
        if selected_id in self._rows:
            self.tree.selection_set(selected_id)
            self.tree.focus(selected_id)
            self.tree.see(selected_id)
        self._update_buttons()

    def _selected(self):
        selection = self.tree.selection()
        if not selection or selection[0] not in self._rows:
            raise ValueError("Selectează un echipament.")
        return self._rows[selection[0]]

    def _on_select(self, _event=None):
        self._action(self._update_buttons)

    def _update_buttons(self):
        selection = self.tree.selection()
        row = self._rows.get(selection[0]) if selection else None
        for name in ("edit", "history", "exit"):
            self.buttons[name].configure(state="normal" if row else "disabled")
        self.buttons["inspection"].configure(state="normal" if row and row.ExitDate is None else "disabled")
        self.buttons["reactivate"].configure(state="normal" if row and row.ExitDate is not None else "disabled")

    def sort_column(self, column):
        def sort():
            reverse = self._sort_reverse.get(column, False)
            def key(iid):
                value = self.tree.set(iid, column)
                if not value:
                    return (1, "")
                if column in ("EntryDate", "ExitDate", "LastInspectionDate", "LastDueDate"):
                    return (0, parse_date(value).toordinal())
                if column == "Countdown":
                    return (0, int(value))
                return (0, value.casefold())
            for index, iid in enumerate(sorted(self.tree.get_children(""), key=key, reverse=reverse)):
                self.tree.move(iid, "", index)
            renumber_table(self.tree)
            self._sort_reverse[column] = not reverse
            self._active_sort = (column, reverse)
        self._action(sort)

    def _dialog(self, title):
        self._check()
        window = tk.Toplevel(self.frame)
        window.title(title)
        window.transient(self.frame.winfo_toplevel())
        window.grab_set()
        self._dialogs.add(window)
        def close():
            self._dialogs.discard(window)
            window.destroy()
        window.protocol("WM_DELETE_WINDOW", close)
        return window, close

    def _form(self, title, fields, save):
        window, close = self._dialog(title)
        values = {}
        for index, (name, label, initial) in enumerate(fields):
            ttk.Label(window, text=label).grid(row=index, column=0, sticky="e", padx=6, pady=3)
            variable = tk.StringVar(master=window, value=initial or "")
            values[name] = variable
            if name == "InspectionType":
                widget = ttk.Combobox(window, textvariable=variable, values=INSPECTION_TYPES, width=37)
            else:
                widget = ttk.Entry(window, textvariable=variable, width=40)
            widget.grid(row=index, column=1, sticky="ew", padx=6, pady=3)
        window.columnconfigure(1, weight=1)
        def submit():
            def execute():
                try:
                    result = save({key: value.get() for key, value in values.items()})
                except WriteOutcomeUnknown:
                    close()
                    self._unknown_write()
                    return
                if result is False:
                    return
                close()
                self._reload_after_write(confirmed=True)
            self._action(execute)
        ttk.Button(window, text="Salvează", command=submit).grid(row=len(fields), column=0, columnspan=2, pady=10)
        return window

    def _equipment_form(self, row=None):
        fields = (("Name", "Denumire", row.Name if row else ""),
                  ("Brand", "Marcă", row.Brand if row else ""),
                  ("SerialNumber", "Serie", row.SerialNumber if row else ""),
                  ("InspectionType", "Tip verificare", row.InspectionType if row else ""),
                  ("IntervalYears", "Interval ani", row.IntervalYears if row else ""),
                  ("TechnicianWorkplace", "Tehnician / Post", row.TechnicianWorkplace if row else ""),
                  ("Location", "Locație", row.Location if row else ""),
                  ("EntryDate", "Intrare gestiune (ZZ.LL.AAAA)", _date_text(row.EntryDate) if row else ""))
        def save(data):
            entry_date = parse_date(data["EntryDate"])
            validate_management_dates(entry_date, row.ExitDate if row else None, app_today())
            if not data["Name"].strip() or not data["InspectionType"].strip():
                raise ValueError("Denumirea și tipul verificării sunt obligatorii.")
            data = {key: value.strip() for key, value in data.items()}
            data["EntryDate"] = entry_date
            if row:
                self._write(lambda: inventory_db.edit_equipment(row.EquipmentID, data))
            else:
                self._write(lambda: inventory_db.add_equipment(data))
        return self._form("Editează echipament" if row else "Adaugă echipament", fields, save)

    def add_dialog(self):
        self._check()
        return self._equipment_form()

    def edit_dialog(self):
        self._check()
        return self._equipment_form(self._selected())

    def inspection_dialog(self):
        self._check()
        row = self._selected()
        if row.ExitDate is not None:
            raise ValueError("Echipamentul inactiv nu poate primi verificări noi.")
        fields = (("InspectionType", "Tip verificare", row.InspectionType),
                  ("InspectionDate", "Data verificării (ZZ.LL.AAAA)", ""),
                  ("DueDate", "Scadență (ZZ.LL.AAAA)", ""),
                  ("DocumentNumber", "Număr document", ""), ("Notes", "Observații", ""))
        def save(data):
            checked, due = parse_date(data["InspectionDate"]), parse_date(data["DueDate"])
            validate_inspection_dates(checked, due, row.EntryDate, row.ExitDate)
            if not data["InspectionType"].strip():
                raise ValueError("Tipul verificării este obligatoriu.")
            data.update(InspectionDate=checked, DueDate=due, InspectionType=data["InspectionType"].strip())
            self._write(lambda: inventory_db.record_inspection(row.EquipmentID, data))
        return self._form("Înregistrează verificare", fields, save)

    def history_dialog(self):
        self._check()
        row = self._selected()
        history = inventory_db.equipment_history(row.EquipmentID)
        self._check()
        window, _close = self._dialog("Istoric verificări")
        window.columnconfigure(0, weight=1)
        window.rowconfigure(0, weight=1)
        names = ("InspectionType", "InspectionDate", "DueDate", "DocumentNumber", "Notes", "RecordedByConfigID", "RecordedAt")
        tree = ttk.Treeview(window, columns=names, show="headings")
        configure_table(tree)
        tree.grid(row=0, column=0, sticky="nsew")
        for name, label in zip(names, ("Tip", "Data verificării", "Scadență", "Document", "Observații", "ID utilizator", "Înregistrat la")):
            tree.heading(name, text=label)
            tree.column(name, width=130)
        vs = ttk.Scrollbar(window, orient="vertical", command=tree.yview)
        hs = ttk.Scrollbar(window, orient="horizontal", command=tree.xview)
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        for item in history:
            recorded = item.RecordedAt.strftime("%d.%m.%Y %H:%M:%S") if item.RecordedAt else ""
            tree.insert("", "end", values=(item.InspectionType, _date_text(item.InspectionDate), _date_text(item.DueDate), item.DocumentNumber or "", item.Notes or "", item.RecordedByConfigID, recorded))
        renumber_table(tree)
        def export_history():
            def build():
                self._check()
                current = inventory_db.equipment_history(row.EquipmentID)
                self._check()
                return inventory_export.build_equipment_history_workbook(current)
            export_dialog(window, self._check, build)
        ttk.Button(window, text="Export Excel", command=export_history).grid(row=2, column=0, pady=4)
        return window

    def export_excel(self):
        def build():
            self._check()
            current = inventory_db.list_equipment(STATE_FILTERS[self.state_var.get()], self.search_var.get().strip())
            self._check()
            visible = filter_equipment(current, self.location_var.get(), self.type_var.get(), self.status_var.get(), app_today())
            ordered = list(visible)
            if self._active_sort:
                column, reverse = self._active_sort
                index = COLUMNS.index(column)
                def key(row):
                    value = equipment_display(row, app_today())["values"][index]
                    if value == "":
                        return (1, "")
                    if column in ("EntryDate", "ExitDate", "LastInspectionDate", "LastDueDate"):
                        return (0, parse_date(value).toordinal())
                    if column == "Countdown":
                        return (0, int(value))
                    return (0, str(value).casefold())
                ordered.sort(key=key, reverse=reverse)
            return inventory_export.build_equipment_workbook(ordered, app_today())
        return export_dialog(self.frame, self._check, build)

    def exit_dialog(self):
        self._check()
        row = self._selected()
        fields = (("ExitDate", "Ieșire gestiune (ZZ.LL.AAAA)", _date_text(row.ExitDate)),)
        def save(data):
            exit_date = parse_date(data["ExitDate"])
            validate_management_dates(row.EntryDate, exit_date, app_today())
            history = inventory_db.equipment_history(row.EquipmentID)
            self._check()
            if any(item.InspectionDate is None or item.InspectionDate > exit_date for item in history):
                raise ValueError("Data ieșirii este incompatibilă cu istoricul verificărilor.")
            if not messagebox.askyesno("Confirmare", "Salvezi data ieșirii din gestiune?", parent=self.frame):
                return False
            self._write(lambda: inventory_db.set_equipment_exit(row.EquipmentID, exit_date))
        return self._form("Ieșire / corectare dată", fields, save)

    def reactivate(self):
        self._check()
        row = self._selected()
        if row.ExitDate is None:
            raise ValueError("Echipamentul este deja activ.")
        if not messagebox.askyesno("Confirmare", "Reactivezi echipamentul?", parent=self.frame):
            return
        try:
            self._write(lambda: inventory_db.set_equipment_exit(row.EquipmentID, None))
        except WriteOutcomeUnknown:
            self._unknown_write()
            return
        self._reload_after_write(confirmed=True)

    def destroy(self):
        if self._destroyed:
            return
        self._destroyed = True
        for window in list(self._dialogs):
            try:
                window.destroy()
            except Exception:
                pass
        self._dialogs.clear()
        self._rows.clear()
        try:
            self.tree.delete(*self.tree.get_children())
        except tk.TclError:
            pass
        self.frame.destroy()


def create(parent, require_access):
    return EquipmentView(parent, require_access)
