"""SDV Tkinter view. Database authorization is rechecked for every operation."""

import re
import tkinter as tk
from datetime import date, datetime
from tkinter import messagebox, ttk

import inventory_db
import inventory_export
from inventory_export_ui import export_dialog
from config import app_today
from inventory_rules import validate_management_dates
from table_ui import configure_table, renumber_table

STATES = {"Active": "active", "Inactive": "inactive", "Toate": "all"}
AVAILABILITY = {"Toate": None, "Disponibil": "AVAILABLE", "Predat": "HANDED_OUT",
                "Indisponibil": "UNAVAILABLE", "Neconfirmat": "UNCONFIRMED",
                "Nu se aplică": "NOT_APPLICABLE"}
LABELS = {value: key for key, value in AVAILABILITY.items() if value is not None}
MANUAL_AVAILABILITY = {key: AVAILABILITY[key] for key in ("Disponibil", "Indisponibil", "Neconfirmat")}


def parse_date(value):
    if not isinstance(value, str):
        raise ValueError("Introdu data în formatul ZZ.LL.AAAA.")
    value = value.strip()
    if not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", value):
        raise ValueError("Introdu data în formatul ZZ.LL.AAAA.")
    try:
        return datetime.strptime(value, "%d.%m.%Y").date()
    except ValueError:
        raise ValueError("Data introdusă nu este validă.") from None


def parse_datetime(value):
    if not isinstance(value, str):
        raise ValueError("Introdu data și ora în formatul ZZ.LL.AAAA HH:MM.")
    value = value.strip()
    if not re.fullmatch(r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}", value):
        raise ValueError("Introdu data și ora în formatul ZZ.LL.AAAA HH:MM.")
    try:
        return datetime.strptime(value, "%d.%m.%Y %H:%M")
    except ValueError:
        raise ValueError("Data sau ora introdusă nu este validă.") from None


def format_date(value):
    return value.strftime("%d.%m.%Y") if value else ""


def format_datetime(value):
    return value.strftime("%d.%m.%Y %H:%M") if value else ""


def availability_label(value):
    return LABELS.get(value, "")


def sort_value(value):
    if value is None:
        return (1, "")
    if isinstance(value, (date, datetime)):
        return (0, value.isoformat())
    return (0, str(value).casefold())


class SDVView:
    def __init__(self, parent, require_access):
        self.require_access = require_access
        self.frame = ttk.Frame(parent)
        self.alive = True
        self.dialogs = set()
        self.rows = {}
        self._sort_column = None
        self._sort_reverse = False
        self.state_var = tk.StringVar(master=self.frame, value="Active")
        self.search_var = tk.StringVar(master=self.frame)
        self.availability_var = tk.StringVar(master=self.frame, value="Toate")
        self.position_var = tk.StringVar(master=self.frame)
        self.technician_var = tk.StringVar(master=self.frame)
        self._build()

    def _access(self):
        if not self.alive:
            raise PermissionError("Modulul SDV a fost închis.")
        self.require_access()
        if not self.alive:
            raise PermissionError("Modulul SDV a fost închis.")

    def _guard(self):
        try:
            self._access()
            return True
        except Exception:
            return False

    def _build(self):
        controls = ttk.Frame(self.frame)
        controls.pack(fill="x", padx=8, pady=6)
        for index, (label, variable, values, width) in enumerate((
            ("Gestiune", self.state_var, tuple(STATES), 10),
            ("Disponibilitate", self.availability_var, tuple(AVAILABILITY), 15),
        )):
            ttk.Label(controls, text=label).grid(row=0, column=index * 2, padx=(4, 2), sticky="w")
            combo = ttk.Combobox(controls, textvariable=variable, values=values, state="readonly", width=width)
            combo.grid(row=0, column=index * 2 + 1, sticky="ew", padx=2, pady=2)
            combo.bind("<<ComboboxSelected>>", lambda _event: self._safe_refresh())
        for index, (label, variable) in enumerate((("Poziție", self.position_var), ("Tehnician", self.technician_var),
                                                   ("Caută", self.search_var))):
            ttk.Label(controls, text=label).grid(row=1, column=index * 2, padx=(6, 2), sticky="w")
            field = ttk.Entry(controls, textvariable=variable, width=15)
            field.grid(row=1, column=index * 2 + 1, sticky="ew", padx=2, pady=2)
            field.bind("<Return>", lambda _event: self._safe_refresh())
        for column in (1, 3, 5):
            controls.columnconfigure(column, weight=1)
        ttk.Button(controls, text="Aplică", command=self._safe_refresh).grid(row=0, column=5, sticky="e", padx=4)

        table = ttk.Frame(self.frame)
        table.pack(fill="both", expand=True, padx=8)
        self.columns = ("PartName", "PartNumber", "Position", "Custodian", "Technician",
                        "HandedAt", "ReceivedAt", "EntryDate", "ExitDate", "Availability", "Management")
        headings = ("Denumire", "Cod piesă", "Poziție", "Gestionar", "Tehnician", "Predare", "Primire",
                    "Intrare gestiune", "Ieșire gestiune", "Disponibilitate", "Stare gestiune")
        self.tree = ttk.Treeview(table, columns=self.columns, show="headings", selectmode="browse")
        configure_table(self.tree)
        for column, heading in zip(self.columns, headings):
            self.tree.heading(column, text=heading, command=lambda name=column: self.sort_by(name))
            self.tree.column(column, width=145, minwidth=80, stretch=True)
        vertical = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        bar = ttk.Frame(self.frame)
        bar.pack(fill="x", padx=8, pady=8)
        self.buttons = {}
        for index, (key, label, callback) in enumerate((
            ("add", "Adaugă", self.add_dialog), ("edit", "Editează", self.edit_dialog),
            ("availability", "Disponibilitate", self.availability_dialog),
            ("handover", "Predare", self.handover_dialog), ("receive", "Primire", self.receive_dialog),
            ("history", "Istoric", self.history_dialog), ("exit", "Ieșire gestiune", self.exit_dialog),
            ("reactivate", "Reactivează", self.reactivate), ("refresh", "Reîncarcă", self._safe_refresh),
            ("export", "Export Excel", self.export_excel),
        )):
            button = ttk.Button(bar, text=label, command=callback)
            button.grid(row=index // 5, column=index % 5, padx=2, pady=2, sticky="ew")
            self.buttons[key] = button
        for column in range(5):
            bar.columnconfigure(column, weight=1)
        self.on_select()

    def _selected(self):
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def _selected_id(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection and selection[0] in self.rows else None

    def on_select(self, _event=None):
        row = self._selected()
        active = row is not None and row.ExitDate is None
        handed = active and row.OperationalAvailability == "HANDED_OUT"
        available = active and row.OperationalAvailability == "AVAILABLE"
        states = {"edit": row is not None, "history": row is not None,
                  "availability": active and not handed, "handover": available,
                  "receive": handed, "exit": row is not None and not handed,
                  "reactivate": row is not None and not active}
        for name, enabled in states.items():
            self.buttons[name].configure(state="normal" if enabled else "disabled")

    def load(self):
        self.refresh()

    def _safe_refresh(self, *, saved=False):
        try:
            self.refresh()
        except Exception:
            if self.alive:
                # The permission may have changed during the failed read. The
                # host closes the tab and dialogs if it can no longer verify it.
                self._guard()
            if self.alive:
                self.tree.delete(*self.tree.get_children())
                self.rows.clear()
                self.on_select()
                if saved:
                    messagebox.showwarning("SDV", "Operația a fost salvată, dar reîncărcarea a eșuat. Reîncarcă datele înainte de a continua.", parent=self.frame)
                else:
                    messagebox.showerror("SDV", "Datele nu au putut fi încărcate. Verifică drepturile și conexiunea.", parent=self.frame)
            return False
        return True

    def refresh(self):
        self._access()
        selected = self._selected_id()
        rows = inventory_db.list_sdv(STATES[self.state_var.get()], self.search_var.get().strip(),
                                     availability=AVAILABILITY[self.availability_var.get()],
                                     position=self.position_var.get().strip() or None)
        self._access()
        technician = self.technician_var.get().strip().casefold()
        if technician:
            rows = [row for row in rows if (row.Technician or "").strip().casefold() == technician]
        self.tree.delete(*self.tree.get_children())
        self.rows = {str(row.SDVID): row for row in rows}
        for iid, row in self.rows.items():
            self.tree.insert("", "end", iid=iid, values=self._display(row))
        renumber_table(self.tree)
        if selected is not None and str(selected) in self.rows:
            self.tree.selection_set(str(selected))
            self.tree.focus(str(selected))
        if self._sort_column:
            self._apply_sort(self._sort_column, self._sort_reverse)
        self.on_select()

    @staticmethod
    def _display(row):
        return (row.PartName, row.PartNumber, row.Position or "", getattr(row, "Custodian", None) or "",
                row.Technician or "", format_datetime(row.HandedAt), format_datetime(getattr(row, "ReceivedAt", None)),
                format_date(row.EntryDate), format_date(row.ExitDate), availability_label(row.OperationalAvailability),
                "Activ" if row.ExitDate is None else "Inactiv")

    def sort_by(self, column):
        if not self._guard():
            return
        self._sort_reverse = not self._sort_reverse if self._sort_column == column else False
        self._sort_column = column
        self._apply_sort(column, self._sort_reverse)

    def _apply_sort(self, column, reverse):
        def key(item):
            row = self.rows[item]
            if column == "Availability":
                value = row.OperationalAvailability
            elif column == "Management":
                value = row.ExitDate is not None
            else:
                value = getattr(row, column, None)
            return sort_value(value)
        for index, iid in enumerate(sorted(self.tree.get_children(), key=key, reverse=reverse)):
            self.tree.move(iid, "", index)
        renumber_table(self.tree)

    def _new_dialog(self, title):
        if not self._guard():
            return None
        window = tk.Toplevel(self.frame)
        window.title(title)
        window.transient(self.frame.winfo_toplevel())
        window.grab_set()
        self.dialogs.add(window)
        window.protocol("WM_DELETE_WINDOW", lambda: self._close_dialog(window))
        return window

    def _close_dialog(self, window):
        self.dialogs.discard(window)
        try:
            window.grab_release()
        except tk.TclError:
            pass
        window.destroy()

    def _form(self, title, fields, submit, initial=None, extra=None):
        window = self._new_dialog(title)
        if window is None:
            return
        initial = initial or {}
        variables, text_widgets = {}, {}
        for index, (key, label, kind, choices) in enumerate(fields):
            ttk.Label(window, text=label).grid(row=index, column=0, sticky="e", padx=6, pady=4)
            if kind == "multiline":
                widget = tk.Text(window, width=45, height=3)
                widget.insert("1.0", initial.get(key, "") or "")
                text_widgets[key] = widget
            else:
                variable = tk.StringVar(master=window, value=initial.get(key, "") or "")
                variables[key] = variable
                if kind in ("combo", "choice"):
                    widget = ttk.Combobox(window, textvariable=variable, values=choices,
                                          state="readonly" if kind == "choice" else "normal", width=42)
                else:
                    widget = ttk.Entry(window, textvariable=variable, width=45)
            widget.grid(row=index, column=1, sticky="ew", padx=6, pady=4)
        if extra:
            ttk.Label(window, text=extra, wraplength=480).grid(row=len(fields), column=0, columnspan=2, padx=6, pady=4)
        window.columnconfigure(1, weight=1)

        def save():
            if not self._guard():
                return
            values = {key: value.get() for key, value in variables.items()}
            values.update({key: widget.get("1.0", "end-1c") for key, widget in text_widgets.items()})
            try:
                if submit(values, window) is False:
                    return
            except PermissionError:
                return
            except ValueError as exc:
                if self.alive:
                    messagebox.showerror("SDV", str(exc), parent=window)
                return
            except Exception:
                # A server-side denial can race the earlier permission check.
                # Close revoked views before opening a modal warning.
                if self.alive and self._guard():
                    messagebox.showwarning("SDV", "Rezultatul operației este necunoscut. Reîncarcă și verifică starea înainte de a încerca din nou.", parent=window)
                    self._safe_refresh()
                return
            if self.alive:
                self._close_dialog(window)
                self._safe_refresh(saved=True)

        ttk.Button(window, text="Salvează", command=save).grid(row=len(fields) + 1, column=0, columnspan=2, pady=8)
        return window

    @staticmethod
    def _sdv_fields():
        return (("PartName", "Denumire *", "text", ()), ("PartNumber", "Cod piesă *", "multiline", ()),
                ("Position", "Poziție", "text", ()), ("Custodian", "Gestionar", "text", ()),
                ("EntryDate", "Intrare în gestiune * (ZZ.LL.AAAA)", "text", ()))

    @staticmethod
    def _sdv_data(values, exit_date=None):
        name, number = values["PartName"].strip(), values["PartNumber"]
        if not name or not number.strip():
            raise ValueError("Denumirea și codul piesei sunt obligatorii.")
        if (len(name) > 250 or len(number) > 1000 or len(values["Position"].strip()) > 250
                or len(values["Custodian"].strip()) > 200):
            raise ValueError("Un câmp depășește lungimea maximă permisă.")
        entry = parse_date(values["EntryDate"])
        validate_management_dates(entry, exit_date, app_today())
        return {"PartName": name, "PartNumber": number, "Position": values["Position"].strip() or None,
                "Custodian": values["Custodian"].strip() or None, "EntryDate": entry}

    def add_dialog(self):
        def submit(values, _window):
            self._access()
            data = self._sdv_data(values)
            self._access()
            inventory_db.add_sdv(data)
        self._form("Adaugă SDV", self._sdv_fields(), submit)

    def edit_dialog(self):
        if not self._guard():
            return
        row, sdv_id = self._selected(), self._selected_id()
        if row is None:
            return
        initial = {"PartName": row.PartName, "PartNumber": row.PartNumber, "Position": row.Position or "",
                   "Custodian": getattr(row, "Custodian", None) or "", "EntryDate": format_date(row.EntryDate)}
        def submit(values, _window):
            self._access()
            data = self._sdv_data(values, row.ExitDate)
            self._access()
            inventory_db.edit_sdv(sdv_id, data)
        self._form("Editează SDV", self._sdv_fields(), submit, initial)

    def availability_dialog(self):
        if not self._guard():
            return
        row, sdv_id = self._selected(), self._selected_id()
        if row is None or row.ExitDate is not None or row.OperationalAvailability == "HANDED_OUT":
            return
        def submit(values, window):
            self._access()
            if values["availability"] not in MANUAL_AVAILABILITY:
                raise ValueError("Selectează disponibilitatea.")
            if not messagebox.askyesno("Confirmare", "Confirmi schimbarea disponibilității?", parent=window):
                return False
            self._access()
            inventory_db.set_sdv_availability(sdv_id, MANUAL_AVAILABILITY[values["availability"]])
        self._form("Disponibilitate SDV", (("availability", "Disponibilitate", "choice", tuple(MANUAL_AVAILABILITY)),),
                   submit, {"availability": availability_label(row.OperationalAvailability)})

    def _people(self):
        custodians, technicians = set(), set()
        for row in self.rows.values():
            for value in (getattr(row, "Custodian", None), getattr(row, "MovementCustodian", None)):
                if value:
                    custodians.add(value)
            if row.Technician:
                technicians.add(row.Technician)
        return tuple(sorted(custodians)), tuple(sorted(technicians))

    def handover_dialog(self):
        if not self._guard():
            return
        row, sdv_id = self._selected(), self._selected_id()
        if row is None or row.ExitDate is not None or row.OperationalAvailability != "AVAILABLE":
            return
        custodians, technicians = self._people()
        fields = (("custodian", "Gestionar *", "combo", custodians),
                  ("technician", "Tehnician *", "combo", technicians),
                  ("handed", "Predare * (ZZ.LL.AAAA HH:MM)", "text", ()),
                  ("notes", "Observații", "multiline", ()))
        def submit(values, window):
            self._access()
            custodian, technician = values["custodian"].strip(), values["technician"].strip()
            if not custodian or not technician:
                raise ValueError("Gestionarul și tehnicianul sunt obligatorii.")
            handed = parse_datetime(values["handed"])
            if handed.date() < row.EntryDate:
                raise ValueError("Predarea nu poate preceda intrarea în gestiune.")
            if not messagebox.askyesno("Confirmare", "Confirmi predarea SDV?", parent=window):
                return False
            self._access()
            inventory_db.handover_sdv(sdv_id, custodian, technician, handed, values["notes"].strip() or None)
        self._form("Predare SDV", fields, submit, {"custodian": getattr(row, "Custodian", None) or ""})

    def receive_dialog(self):
        if not self._guard():
            return
        row, sdv_id = self._selected(), self._selected_id()
        if row is None or row.ExitDate is not None or row.OperationalAvailability != "HANDED_OUT":
            return
        fields = (("received", "Primire * (ZZ.LL.AAAA HH:MM)", "text", ()),
                  ("notes", "Observații", "multiline", ()))
        extra = (f"Predat de: {getattr(row, 'MovementCustodian', None) or ''} | "
                 f"Tehnician: {row.Technician or ''} | Data: {format_datetime(row.HandedAt)}")
        def submit(values, window):
            self._access()
            received = parse_datetime(values["received"])
            if row.HandedAt and received < row.HandedAt:
                raise ValueError("Primirea nu poate preceda predarea.")
            if not messagebox.askyesno("Confirmare", "Confirmi primirea SDV?", parent=window):
                return False
            self._access()
            inventory_db.receive_sdv(sdv_id, received, values["notes"].strip() or None)
        self._form("Primire SDV", fields, submit, extra=extra)

    def history_dialog(self):
        if not self._guard():
            return
        sdv_id = self._selected_id()
        if sdv_id is None:
            return
        try:
            self._access()
            rows = inventory_db.sdv_history(sdv_id)
        except Exception:
            if self.alive and self._guard():
                messagebox.showerror("SDV", "Istoricul nu a putut fi încărcat.", parent=self.frame)
            return
        window = self._new_dialog("Istoric SDV")
        if window is None:
            return
        columns = ("Custodian", "Technician", "HandedAt", "HandedByConfigID", "HandedNotes", "ReceivedAt", "ReceivedByConfigID", "ReceivedNotes")
        tree = ttk.Treeview(window, columns=columns, show="headings")
        configure_table(tree)
        labels = ("Gestionar", "Tehnician", "Predare", "Înregistrat de (ID)", "Observații predare", "Primire", "Înregistrat de (ID)", "Observații primire")
        for column, label in zip(columns, labels):
            tree.heading(column, text=label)
            tree.column(column, width=140)
        for row in rows:
            tree.insert("", "end", values=(row.Custodian, row.Technician, format_datetime(row.HandedAt),
                        row.HandedByConfigID, row.HandedNotes or "", format_datetime(row.ReceivedAt),
                        row.ReceivedByConfigID or "", row.ReceivedNotes or ""))
        renumber_table(tree)
        vertical = ttk.Scrollbar(window, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(window, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        window.rowconfigure(0, weight=1)
        window.columnconfigure(0, weight=1)
        def export_history():
            def build():
                self._access()
                current = inventory_db.sdv_history(sdv_id)
                self._access()
                return inventory_export.build_sdv_history_workbook(current)
            export_dialog(window, self._access, build)
        ttk.Button(window, text="Export Excel", command=export_history).grid(row=2, column=0, pady=4)

    def export_excel(self):
        def build():
            self._access()
            current = inventory_db.list_sdv(STATES[self.state_var.get()], self.search_var.get().strip(),
                availability=AVAILABILITY[self.availability_var.get()], position=self.position_var.get().strip() or None)
            self._access()
            technician = self.technician_var.get().strip().casefold()
            if technician:
                current = [row for row in current if (row.Technician or "").strip().casefold() == technician]
            ordered = list(current)
            if self._sort_column:
                def key(row):
                    if self._sort_column == "Availability":
                        value = row.OperationalAvailability
                    elif self._sort_column == "Management":
                        value = row.ExitDate is not None
                    else:
                        value = getattr(row, self._sort_column, None)
                    return sort_value(value)
                ordered.sort(key=key, reverse=self._sort_reverse)
            return inventory_export.build_sdv_workbook(ordered)
        return export_dialog(self.frame, self._access, build)

    def exit_dialog(self):
        if not self._guard():
            return
        row, sdv_id = self._selected(), self._selected_id()
        if row is None or (row.ExitDate is None and row.OperationalAvailability == "HANDED_OUT"):
            return
        def submit(values, window):
            self._access()
            exit_date = parse_date(values["exit"])
            validate_management_dates(row.EntryDate, exit_date, app_today())
            history = inventory_db.sdv_history(sdv_id)
            self._access()
            for movement in history:
                if movement.ReceivedAt is None:
                    raise ValueError("Nu poți înregistra ieșirea cât timp există o predare deschisă.")
                if ((movement.HandedAt and movement.HandedAt.date() > exit_date)
                        or (movement.ReceivedAt and movement.ReceivedAt.date() > exit_date)):
                    raise ValueError("Data ieșirii este incompatibilă cu istoricul mișcărilor.")
            if not messagebox.askyesno("Confirmare", "Confirmi data ieșirii din gestiune?", parent=window):
                return False
            self._access()
            inventory_db.set_sdv_exit(sdv_id, exit_date)
        self._form("Ieșire / corectare", (("exit", "Data ieșirii * (ZZ.LL.AAAA)", "text", ()),),
                   submit, {"exit": format_date(row.ExitDate)})

    def reactivate(self):
        if not self._guard():
            return
        row, sdv_id = self._selected(), self._selected_id()
        if row is None or row.ExitDate is None:
            return
        if not messagebox.askyesno("Confirmare", "Reactivezi acest SDV?", parent=self.frame):
            return
        if not self._guard():
            return
        try:
            inventory_db.set_sdv_exit(sdv_id, None)
        except Exception:
            if self.alive and self._guard():
                messagebox.showwarning("SDV", "Rezultatul reactivării este necunoscut. Reîncarcă și verifică starea înainte de a încerca din nou.", parent=self.frame)
                self._safe_refresh()
            return
        self._safe_refresh(saved=True)

    def destroy(self):
        self.alive = False
        for window in list(self.dialogs):
            try:
                self._close_dialog(window)
            except Exception:
                try:
                    window.destroy()
                except Exception:
                    pass
        self.dialogs.clear()
        self.rows.clear()
        self.frame.destroy()


def create(parent, require_access):
    return SDVView(parent, require_access)
