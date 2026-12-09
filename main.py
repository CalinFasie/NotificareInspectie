import getpass
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime, timedelta
from config import app_today
from version import APP_VERSION

import db
import inventory_db
import equipment_ui
import sdv_ui
import pyodbc
from table_ui import configure_table, renumber_table


DATE_FORMAT = "%Y-%m-%d"
VEHICLE_FILTERS = {
    "Toate": "all",
    "Active": "active",
    "Inactive": "inactive",
}

MANAGER_ROLES = {
    "SELLER_MANAGER",
    "ADVISOR_MANAGER",
    "GENERAL_MANAGER",
}
VALID_ROLES = MANAGER_ROLES | {"SELLER", "ADVISOR", "ADMIN"}


def get_windows_username():
    return getpass.getuser()


def load_current_user():
    username = get_windows_username()
    user = db.get_user_config(username)

    if user is None:
        raise PermissionError(
            f"Utilizatorul Windows '{username}' nu este configurat sau este inactiv."
        )
    if user.Role not in VALID_ROLES:
        raise PermissionError("Rolul utilizatorului nu este valid.")

    return user


def is_manager(user):
    return user.Role in MANAGER_ROLES


def can_add_vehicle(user):
    return (
        user.Role == "SELLER"
        or is_manager(user)
        or user.Role == "ADMIN"
    )


def can_enter_crp(user):
    return (
        user.Role == "ADVISOR"
        or is_manager(user)
        or user.Role == "ADMIN"
    )

def can_edit_vehicle(user):
    return user.Role in VALID_ROLES and user.Active == 1

def can_add_inspection(user):
    return (
        user.Role == "ADVISOR"
        or is_manager(user)
        or user.Role == "ADMIN"
    )


def can_edit_inspection(user):
    return is_manager(user) or user.Role == "ADMIN"


def can_invoice(user):
    return (
        user.Role == "SELLER"
        or is_manager(user)
        or user.Role == "ADMIN"
    )


def can_manage_config(user):
    return user.Role == "ADMIN"


class InventoryPermissionUpdateError(RuntimeError):
    def __init__(self, completed):
        super().__init__("Nu au putut fi salvate toate permisiunile Inventory.")
        self.completed = tuple(completed)


def update_inventory_permissions(config_id, previous, desired):
    completed = []
    for module in ("EQUIPMENT", "SDV"):
        if previous[module] != desired[module]:
            try:
                inventory_db.set_access(config_id, module, desired[module])
            except Exception as exc:
                raise InventoryPermissionUpdateError(completed) from exc
            completed.append(module)
    return tuple(completed)


def inventory_error_message(exc):
    unavailable = getattr(inventory_db, "InventoryUnavailable", ())
    if isinstance(exc, unavailable):
        return "Administrarea Inventory nu este disponibilă; migrarea lipsește."
    if isinstance(exc, PermissionError):
        return "Contul nu mai este activ sau nu are drepturile necesare."
    if isinstance(exc, pyodbc.Error):
        state = str(exc.args[0]) if exc.args else ""
        if state.startswith("08") or state.startswith("HYT"):
            return "Conexiunea la baza de date nu este disponibilă."
        if any(code in str(exc) for code in ("51011", "51012", "51013", "51104", "51203")):
            return "Identitatea sau drepturile Inventory au fost refuzate de server."
        return "Verificarea Inventory a eșuat pe serverul SQL."
    return "A apărut o eroare neașteptată la verificarea Inventory."


def parse_date(value):
    return datetime.strptime(
        value.strip(),
        DATE_FORMAT
    ).date()


def calculate_vehicle_status(vehicle, today=None):
    if today is None:
        today = app_today()

    if vehicle.InvoiceDate is not None:
        return {
            "last_inspection": None,
            "next_inspection": None,
            "countdown": "",
            "status": "CLOSED",
        }

    last_inspection = db.get_last_inspection(
        vehicle.VehicleID
    )

    if last_inspection:
        data_start = last_inspection.InspectionDate
        last_inspection_date = last_inspection.InspectionDate
    else:
        data_start = vehicle.ReceptionDate
        last_inspection_date = None

    due_date = data_start + timedelta(days=29)
    days_to_due = (due_date - today).days

    if days_to_due > 3:
        status = "NORMAL"
        countdown = f"{days_to_due} zile"

    elif days_to_due > 0:
        status = "WARNING"

        if days_to_due == 1:
            countdown = "1 zi"
        else:
            countdown = f"{days_to_due} zile"

    elif days_to_due == 0:
        status = "OVERDUE"
        countdown = "Termen astăzi"

    else:
        status = "OVERDUE"
        overdue_days = abs(days_to_due)

        if overdue_days == 1:
            countdown = "Întârziere: 1 zi"
        else:
            countdown = f"Întârziere: {overdue_days} zile"

    return {
        "last_inspection": last_inspection_date,
        "next_inspection": due_date,
        "countdown": countdown,
        "status": status,
    }


def countdown_requires_red(countdown):
    if countdown is None or countdown == "":
        return False

    if isinstance(countdown, int):
        return countdown <= 3

    if countdown == "Termen astăzi" or countdown.startswith("Întârziere:"):
        return True

    try:
        return int(countdown.split(maxsplit=1)[0]) <= 3
    except ValueError:
        return False


def get_crp_display(vehicle):
    if vehicle.CRP:
        return vehicle.CRP

    if vehicle.InvoiceDate is not None:
        return ""

    created_date = vehicle.CreatedAt.date()
    crp_day = (app_today() - created_date).days + 1

    if crp_day >= 6:
        return "LIPSĂ - ÎNTÂRZIAT"

    return "LIPSĂ"


class VehicleCheckApp:

    def require_permission(self, permission):
        self.user = load_current_user()
        if not permission(self.user):
            raise PermissionError("Nu mai ai dreptul să efectuezi această operație.")

    def __init__(self, root, user):
        self.root = root
        self.user = user
        self.vehicle_filter_var = tk.StringVar(master=root, value="Active")

        self.root.title(f"VehicleCheck v{APP_VERSION}")
        self.root.geometry("1250x650")

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True)
        self.vehicle_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.vehicle_tab, text="Vehicule")
        self.notebook.select(self.vehicle_tab)
        self.inventory_tabs = {}
        self._inventory_error_notified = False
        self.notebook.bind("<<NotebookTabChanged>>", self.on_inventory_tab_changed)

        self.create_header()
        self.create_table()
        self.create_buttons()

        self.refresh()
        self.sync_inventory_tabs()
        self.root.after(30000, self._poll_inventory_tabs)

    def _remove_inventory_tab(self, module):
        tab = self.inventory_tabs.pop(module, None)
        if tab is not None:
            try:
                self.notebook.forget(tab.frame)
            finally:
                try:
                    tab.destroy()
                except Exception:
                    try:
                        tab.frame.destroy()
                    finally:
                        raise

    def _clear_inventory_tabs(self):
        failed = False
        for module in list(self.inventory_tabs):
            try:
                self._remove_inventory_tab(module)
            except Exception:
                failed = True
        return failed

    def sync_inventory_tabs(self):
        """Refresh authorized tabs; an error closes all Inventory views."""
        try:
            permissions = inventory_db.permission_snapshot()
            for module in list(self.inventory_tabs):
                if module not in permissions:
                    self._remove_inventory_tab(module)
            for module, label, implementation in (
                ("EQUIPMENT", "Echipamente", equipment_ui),
                ("SDV", "SDV", sdv_ui),
            ):
                if module in permissions and module not in self.inventory_tabs:
                    if module not in inventory_db.permission_snapshot():
                        continue
                    tab = implementation.create(
                        self.notebook, lambda current=module: self.require_inventory_access(current)
                    )
                    try:
                        self.notebook.add(tab.frame, text=label)
                    except Exception:
                        tab.destroy()
                        raise
                    self.inventory_tabs[module] = tab
            self._inventory_error_notified = False
        except Exception as exc:
            self._clear_inventory_tabs()
            if isinstance(exc, inventory_db.InventoryUnavailable):
                self._inventory_error_notified = False
                return
            if not getattr(self, "_inventory_error_notified", False):
                messagebox.showerror(
                    "Acces Inventory",
                    inventory_error_message(exc) + " Modulele Inventory au fost închise.",
                    parent=self.root,
                )
                self._inventory_error_notified = True

    def _poll_inventory_tabs(self):
        try:
            self.sync_inventory_tabs()
        finally:
            if self.root.winfo_exists():
                self.root.after(30000, self._poll_inventory_tabs)

    def require_inventory_access(self, module):
        try:
            allowed = module in inventory_db.permission_snapshot()
        except Exception:
            self._clear_inventory_tabs()
            raise
        if not allowed:
            self._remove_inventory_tab(module)
            raise PermissionError("Accesul la acest modul nu mai este disponibil.")

    def on_inventory_tab_changed(self, _event):
        selected = self.notebook.select()
        for module, tab in list(self.inventory_tabs.items()):
            if selected != str(tab.frame):
                continue
            try:
                self.require_inventory_access(module)
                tab.load()
            except PermissionError:
                self._remove_inventory_tab(module)
                return
            except inventory_db.InventoryUnavailable:
                return
            except Exception as exc:
                self._clear_inventory_tabs()
                messagebox.showerror(
                    "Acces Inventory",
                    inventory_error_message(exc) + " Modulele Inventory au fost închise.",
                    parent=self.root,
                )
            return

    def create_header(self):
        frame = ttk.Frame(self.vehicle_tab)
        frame.pack(
            fill="x",
            padx=10,
            pady=10,
        )

        ttk.Label(
            frame,
            text="VehicleCheck",
            font=("Segoe UI", 16, "bold"),
        ).pack(side="left")

        filter_frame = ttk.Frame(frame)
        filter_frame.pack(side="left", padx=24)

        ttk.Label(filter_frame, text="Mașini:").pack(side="left", padx=(0, 6))
        self.vehicle_filter = ttk.Combobox(
            filter_frame,
            textvariable=self.vehicle_filter_var,
            values=tuple(VEHICLE_FILTERS),
            state="readonly",
            width=12,
        )
        self.vehicle_filter.pack(side="left")
        self.vehicle_filter.bind("<<ComboboxSelected>>", self.refresh)

        ttk.Label(
            frame,
            text=f"{self.user.FullName} | {self.user.Role}",
        ).pack(side="right")

    def create_table(self):
        frame = ttk.Frame(self.vehicle_tab)
        frame.pack(
            fill="both",
            expand=True,
            padx=10,
        )

        columns = (
            "VIN",
            "Model",
            "Reception",
            "Seller",
            "CRP",
            "Advisor",
            "LastInspection",
            "NextInspection",
            "Countdown",
            "Status",
        )

        self.tree = ttk.Treeview(
            frame,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        configure_table(self.tree)
        self.tree.tag_configure("countdown_warning", foreground="red")

        headings = {
            "VIN": "VIN",
            "Model": "Model",
            "Reception": "Recepție",
            "Seller": "Seller",
            "CRP": "CRP",
            "Advisor": "Advisor",
            "LastInspection": "Ultima verificare",
            "NextInspection": "Următoarea verificare",
            "Countdown": "Countdown",
            "Status": "Status",
        }

        widths = {
            "VIN": 150,
            "Model": 120,
            "Reception": 90,
            "Seller": 100,
            "CRP": 130,
            "Advisor": 100,
            "LastInspection": 110,
            "NextInspection": 120,
            "Countdown": 130,
            "Status": 90,
        }

        for column in columns:
            self.tree.heading(
                column,
                text=headings[column],
            )

            self.tree.column(
                column,
                width=widths[column],
                anchor="center",
            )

        scrollbar = ttk.Scrollbar(
            frame,
            orient="vertical",
            command=self.tree.yview,
        )

        self.tree.configure(
            yscrollcommand=scrollbar.set
        )

        self.tree.pack(
            side="left",
            fill="both",
            expand=True,
        )

        scrollbar.pack(
            side="right",
            fill="y",
        )

    def create_buttons(self):
        frame = ttk.Frame(self.vehicle_tab)
        frame.pack(
            fill="x",
            padx=10,
            pady=10,
        )

        self.btn_add = ttk.Button(
            frame,
            text="Adaugă vehicul",
            command=self.add_vehicle_dialog,
        )

        self.btn_crp = ttk.Button(
            frame,
            text="Introdu CRP",
            command=self.crp_dialog,
        )

        self.btn_edit_vehicle = ttk.Button(
            frame,
            text="Modifică vehicul",
            command=self.edit_vehicle_dialog,
        )

        self.btn_inspection = ttk.Button(
            frame,
            text="Adaugă verificare",
            command=self.inspection_dialog,
        )

        self.btn_invoice = ttk.Button(
            frame,
            text="Facturează",
            command=self.invoice_dialog,
        )

        self.btn_history = ttk.Button(
            frame,
            text="Istoric verificări",
            command=self.history_dialog,
        )

        self.btn_refresh = ttk.Button(
            frame,
            text="Refresh",
            command=self.refresh,
        )

        buttons = [
            self.btn_add,
            self.btn_crp,
            self.btn_edit_vehicle, 
            self.btn_inspection,
            self.btn_invoice,
            self.btn_history,
            self.btn_refresh,
        ]

        for button in buttons:
            button.pack(
                side="left",
                padx=4,
            )

        if not can_add_vehicle(self.user):
            self.btn_add.configure(state="disabled")

        if not can_enter_crp(self.user):
            self.btn_crp.configure(state="disabled")

        if not can_add_inspection(self.user):
            self.btn_inspection.configure(state="disabled")

        if not can_invoice(self.user):
            self.btn_invoice.configure(state="disabled")

        if can_manage_config(self.user):
            ttk.Button(
                frame, text="Schimbă alocarea", command=self.assignment_dialog,
            ).pack(side="left", padx=4)
            ttk.Button(
                frame,
                text="Configurare",
                command=self.config_dialog,
            ).pack(
                side="right",
                padx=4,
            )

    def selected_vehicle_id(self):
        selection = self.tree.selection()

        if not selection:
            messagebox.showwarning(
                "VehicleCheck",
                "Selectează un vehicul.",
            )
            return None

        return int(selection[0])

    def refresh(self, event=None):
        for item in self.tree.get_children():
            self.tree.delete(item)

        try:
            status_filter = VEHICLE_FILTERS[self.vehicle_filter_var.get()]
            vehicles = db.get_vehicles(status_filter)

            for vehicle in vehicles:
                status = calculate_vehicle_status(
                    vehicle
                )

                last_inspection = (
                    status["last_inspection"].strftime(
                        DATE_FORMAT
                    )
                    if status["last_inspection"]
                    else ""
                )

                next_inspection = (
                    status["next_inspection"].strftime(
                        DATE_FORMAT
                    )
                    if status["next_inspection"]
                    else ""
                )

                self.tree.insert(
                    "",
                    "end",
                    iid=str(vehicle.VehicleID),
                    tags=("countdown_warning",)
                    if countdown_requires_red(status["countdown"])
                    else (),
                    values=(
                        vehicle.VIN,
                        vehicle.Model,
                        vehicle.ReceptionDate.strftime(
                            DATE_FORMAT
                        ),
                        vehicle.SellerUsername,
                        get_crp_display(vehicle),
                        vehicle.AdvisorUsername or "",
                        last_inspection,
                        next_inspection,
                        status["countdown"],
                        status["status"],
                    ),
                )
            renumber_table(self.tree)

        except Exception as exc:
            messagebox.showerror(
                "Eroare",
                str(exc),
            )

    def add_vehicle_dialog(self):
        window = tk.Toplevel(self.root)
        window.title("Adaugă vehicul")
        window.resizable(False, False)

        ttk.Label(window, text="VIN").grid(
            row=0,
            column=0,
            padx=10,
            pady=8,
            sticky="w",
        )

        vin_entry = ttk.Entry(
            window,
            width=30,
        )
        vin_entry.grid(
            row=0,
            column=1,
            padx=10,
            pady=8,
        )

        ttk.Label(window, text="Model").grid(
            row=1,
            column=0,
            padx=10,
            pady=8,
            sticky="w",
        )

        model_entry = ttk.Entry(
            window,
            width=30,
        )
        model_entry.grid(
            row=1,
            column=1,
            padx=10,
            pady=8,
        )

        ttk.Label(
            window,
            text="ReceptionDate",
        ).grid(
            row=2,
            column=0,
            padx=10,
            pady=8,
            sticky="w",
        )

        reception_entry = ttk.Entry(
            window,
            width=30,
        )

        reception_entry.insert(
            0,
            app_today().strftime(DATE_FORMAT),
        )

        reception_entry.grid(
            row=2,
            column=1,
            padx=10,
            pady=8,
        )

        def save():
            try:
                vin = vin_entry.get().strip().upper()
                self.require_permission(can_add_vehicle)
                model = model_entry.get().strip()

                if len(vin) != 17:
                    raise ValueError(
                        "VIN trebuie să aibă 17 caractere."
                    )

                if not model or len(model) > 100:
                    raise ValueError(
                        "Modelul este obligatoriu și poate avea cel mult 100 de caractere."
                    )

                reception_date = parse_date(
                    reception_entry.get()
                )

                db.add_vehicle(
                    vin,
                    model,
                    reception_date,
                    self.user.Username,
                )

                window.destroy()
                self.refresh()

            except Exception as exc:
                messagebox.showerror(
                    "Eroare",
                    str(exc),
                    parent=window,
                )

        ttk.Button(
            window,
            text="Salvează",
            command=save,
        ).grid(
            row=3,
            column=0,
            columnspan=2,
            pady=12,
        )

    def crp_dialog(self):
        vehicle_id = self.selected_vehicle_id()

        if vehicle_id is None:
            return

        vehicle = db.get_vehicle(vehicle_id)

        if vehicle.CRP:
            messagebox.showinfo(
                "VehicleCheck",
                "Vehiculul are deja CRP.",
            )
            return

        window = tk.Toplevel(self.root)
        window.title("Introdu CRP")
        window.resizable(False, False)

        ttk.Label(window, text="CRP").grid(
            row=0,
            column=0,
            padx=10,
            pady=10,
        )

        crp_entry = ttk.Entry(
            window,
            width=30,
        )

        crp_entry.grid(
            row=0,
            column=1,
            padx=10,
            pady=10,
        )

        advisor_map = {}
        advisor_combo = None

        if self.user.Role != "ADVISOR":
            advisors = db.get_active_advisors()

            for advisor in advisors:
                advisor_map[
                    f"{advisor.FullName} ({advisor.Username})"
                ] = advisor.Username

            ttk.Label(
                window,
                text="Advisor",
            ).grid(
                row=1,
                column=0,
                padx=10,
                pady=10,
            )

            advisor_combo = ttk.Combobox(
                window,
                values=list(advisor_map.keys()),
                state="readonly",
                width=27,
            )

            advisor_combo.grid(
                row=1,
                column=1,
                padx=10,
                pady=10,
            )

        def save():
            try:
                crp = crp_entry.get().strip()
                self.require_permission(can_enter_crp)

                if not crp or len(crp) > 50:
                    raise ValueError(
                        "CRP este obligatoriu și poate avea cel mult 50 de caractere."
                    )

                if self.user.Role == "ADVISOR":
                    selected_advisor = self.user.Username
                else:
                    if advisor_combo is None:
                        raise ValueError("Rolul s-a schimbat. Redeschide formularul CRP pentru a selecta Advisor.")
                    advisor_name = advisor_combo.get()

                    if not advisor_name:
                        raise ValueError(
                            "Selectează Advisor."
                        )

                    selected_advisor = advisor_map[
                        advisor_name
                    ]

                db.set_crp(
                    vehicle_id,
                    crp,
                    selected_advisor,
                )

                window.destroy()
                self.refresh()

            except Exception as exc:
                messagebox.showerror(
                    "Eroare",
                    str(exc),
                    parent=window,
                )

        ttk.Button(
            window,
            text="Salvează",
            command=save,
        ).grid(
            row=2,
            column=0,
            columnspan=2,
            pady=12,
        )

    def edit_vehicle_dialog(self):
        vehicle_id = self.selected_vehicle_id()

        if vehicle_id is None:
            return

        try:
            vehicle = db.get_vehicle(vehicle_id)

            if vehicle is None:
                raise ValueError("Vehiculul nu mai există.")

            if vehicle.InvoiceDate is not None:
                raise ValueError(
                    "Vehiculul este facturat și nu mai poate fi modificat."
                )

        except Exception as exc:
            messagebox.showerror(
                "Eroare",
                str(exc),
                parent=self.root,
            )
            return

        window = tk.Toplevel(self.root)
        window.title("Modifică vehicul")
        window.resizable(False, False)

        # VIN
        ttk.Label(
            window,
            text="VIN",
        ).grid(
            row=0,
            column=0,
            padx=10,
            pady=8,
            sticky="w",
        )

        vin_entry = ttk.Entry(
            window,
            width=30,
        )
        vin_entry.insert(
            0,
            vehicle.VIN or "",
        )
        vin_entry.grid(
            row=0,
            column=1,
            padx=10,
            pady=8,
        )

        # Model
        ttk.Label(
            window,
            text="Model",
        ).grid(
            row=1,
            column=0,
            padx=10,
            pady=8,
            sticky="w",
        )

        model_entry = ttk.Entry(
            window,
            width=30,
        )
        model_entry.insert(
            0,
            vehicle.Model or "",
        )
        model_entry.grid(
            row=1,
            column=1,
            padx=10,
            pady=8,
        )

        # CRP
        ttk.Label(
            window,
            text="CRP",
        ).grid(
            row=2,
            column=0,
            padx=10,
            pady=8,
            sticky="w",
        )

        crp_entry = ttk.Entry(
            window,
            width=30,
        )
        crp_entry.insert(
            0,
            vehicle.CRP or "",
        )
        crp_entry.grid(
            row=2,
            column=1,
            padx=10,
            pady=8,
        )

        def save():
            try:
                # Reverificăm drepturile utilizatorului
                self.require_permission(can_edit_vehicle)

                vin = vin_entry.get().strip().upper()
                model = model_entry.get().strip()
                crp = crp_entry.get().strip()

                if len(vin) != 17:
                    raise ValueError(
                        "VIN trebuie să aibă 17 caractere."
                    )

                if not model or len(model) > 100:
                    raise ValueError(
                        "Modelul este obligatoriu și poate avea "
                        "cel mult 100 de caractere."
                    )

                if len(crp) > 50:
                    raise ValueError(
                        "CRP poate avea cel mult 50 de caractere."
                    )

                db.update_vehicle_details(
                    vehicle_id,
                    vin,
                    model,
                    crp,
                )

                window.destroy()
                self.refresh()

            except Exception as exc:
                messagebox.showerror(
                    "Eroare",
                    str(exc),
                    parent=window,
                )

        ttk.Button(
            window,
            text="Salvează",
            command=save,
        ).grid(
            row=3,
            column=0,
            columnspan=2,
            pady=12,
        )

    def inspection_dialog(self):
        vehicle_id = self.selected_vehicle_id()

        if vehicle_id is None:
            return

        window = tk.Toplevel(self.root)
        window.title("Adaugă verificare")
        window.resizable(False, False)

        ttk.Label(
            window,
            text="Data verificării",
        ).grid(
            row=0,
            column=0,
            padx=10,
            pady=10,
        )

        date_entry = ttk.Entry(
            window,
            width=20,
        )

        date_entry.insert(
            0,
            app_today().strftime(DATE_FORMAT),
        )

        date_entry.grid(
            row=0,
            column=1,
            padx=10,
            pady=10,
        )

        if self.user.Role == "ADVISOR":
            date_entry.configure(
                state="disabled"
            )

        def save():
            try:
                self.require_permission(can_add_inspection)
                if self.user.Role == "ADVISOR":
                    inspection_date = app_today()
                else:
                    inspection_date = parse_date(
                        date_entry.get()
                    )

                    if inspection_date > app_today():
                        raise ValueError(
                            "Data verificării nu poate fi în viitor."
                        )

                db.add_inspection(
                    vehicle_id,
                    inspection_date,
                    self.user.Username,
                )

                window.destroy()
                self.refresh()

            except Exception as exc:
                messagebox.showerror(
                    "Eroare",
                    str(exc),
                    parent=window,
                )

        ttk.Button(
            window,
            text="Salvează",
            command=save,
        ).grid(
            row=1,
            column=0,
            columnspan=2,
            pady=12,
        )

    def invoice_dialog(self):
        vehicle_id = self.selected_vehicle_id()

        if vehicle_id is None:
            return

        window = tk.Toplevel(self.root)
        window.title("Facturare")
        window.resizable(False, False)

        ttk.Label(
            window,
            text="InvoiceDate",
        ).grid(
            row=0,
            column=0,
            padx=10,
            pady=10,
        )

        date_entry = ttk.Entry(
            window,
            width=20,
        )

        date_entry.insert(
            0,
            app_today().strftime(DATE_FORMAT),
        )

        date_entry.grid(
            row=0,
            column=1,
            padx=10,
            pady=10,
        )

        def save():
            try:
                self.require_permission(can_invoice)
                invoice_date = parse_date(
                    date_entry.get()
                )

                db.set_invoice_date(
                    vehicle_id,
                    invoice_date,
                )

                window.destroy()
                self.refresh()

            except Exception as exc:
                messagebox.showerror(
                    "Eroare",
                    str(exc),
                    parent=window,
                )

        ttk.Button(
            window,
            text="Facturează",
            command=save,
        ).grid(
            row=1,
            column=0,
            columnspan=2,
            pady=12,
        )

    def history_dialog(self):
        vehicle_id = self.selected_vehicle_id()

        if vehicle_id is None:
            return

        window = tk.Toplevel(self.root)
        window.title("Istoric verificări")
        window.geometry("650x400")

        tree = ttk.Treeview(
            window,
            columns=(
                "ID",
                "Date",
                "RecordedBy",
                "RecordedAt",
            ),
            show="headings",
        )
        configure_table(tree)

        tree.heading("ID", text="ID")
        tree.heading("Date", text="Data")
        tree.heading(
            "RecordedBy",
            text="Înregistrat de",
        )
        tree.heading(
            "RecordedAt",
            text="Înregistrat la",
        )

        tree.column("ID", width=60)
        tree.column("Date", width=120)
        tree.column("RecordedBy", width=150)
        tree.column("RecordedAt", width=180)

        tree.pack(
            fill="both",
            expand=True,
            padx=10,
            pady=10,
        )

        def load_history():
            for item in tree.get_children():
                tree.delete(item)

            inspections = db.get_inspections(
                vehicle_id
            )

            for inspection in inspections:
                tree.insert(
                    "",
                    "end",
                    iid=str(
                        inspection.InspectionID
                    ),
                    values=(
                        inspection.InspectionID,
                        inspection.InspectionDate.strftime(
                            DATE_FORMAT
                        ),
                        inspection.RecordedBy,
                        inspection.RecordedAt.strftime(
                            "%Y-%m-%d %H:%M"
                        ),
                    ),
                )
            renumber_table(tree)

        def edit():
            selection = tree.selection()

            if not selection:
                messagebox.showwarning(
                    "VehicleCheck",
                    "Selectează o verificare.",
                    parent=window,
                )
                return

            inspection_id = int(selection[0])

            current_values = tree.item(
                selection[0],
                "values",
            )

            edit_window = tk.Toplevel(window)
            edit_window.title(
                "Modifică verificare"
            )

            ttk.Label(
                edit_window,
                text="Data verificării",
            ).grid(
                row=0,
                column=0,
                padx=10,
                pady=10,
            )

            entry = ttk.Entry(
                edit_window,
                width=20,
            )

            entry.insert(
                0,
                current_values[1],
            )

            entry.grid(
                row=0,
                column=1,
                padx=10,
                pady=10,
            )

            def save_edit():
                try:
                    self.require_permission(can_edit_inspection)
                    new_date = parse_date(
                        entry.get()
                    )

                    if new_date > app_today():
                        raise ValueError(
                            "Data verificării nu poate fi în viitor."
                        )

                    db.update_inspection(
                        inspection_id,
                        new_date,
                    )

                    edit_window.destroy()
                    load_history()
                    self.refresh()

                except Exception as exc:
                    messagebox.showerror(
                        "Eroare",
                        str(exc),
                        parent=edit_window,
                    )

            ttk.Button(
                edit_window,
                text="Salvează",
                command=save_edit,
            ).grid(
                row=1,
                column=0,
                columnspan=2,
                pady=10,
            )

        load_history()

        if can_edit_inspection(self.user):
            ttk.Button(
                window,
                text="Modifică verificarea",
                command=edit,
            ).pack(pady=5)

    def assignment_dialog(self):
        try:
            self.require_permission(can_manage_config)
            vehicle_id = self.selected_vehicle_id()
            if vehicle_id is None:
                return
            vehicle = db.get_vehicle(vehicle_id)
            if vehicle is None or vehicle.InvoiceDate is not None:
                raise ValueError("Vehiculul nu mai este activ. Reîncarcă lista.")
            users = db.get_config_users()
            sellers = {f"{u.FullName} ({u.Username})": u.Username
                       for u in users if u.Active and can_add_vehicle(u)}
            advisors = {f"{u.FullName} ({u.Username})": u.Username
                        for u in users if u.Active and u.Role == "ADVISOR"}
        except Exception as exc:
            messagebox.showerror("Eroare", str(exc))
            return

        window = tk.Toplevel(self.root)
        window.title("Schimbă alocarea")
        seller = tk.StringVar(value=next((label for label, name in sellers.items()
                                         if name == vehicle.SellerUsername), ""))
        advisor = tk.StringVar(value=next((label for label, name in advisors.items()
                                          if name == vehicle.AdvisorUsername), ""))
        ttk.Label(window, text="Seller").grid(row=0, column=0, padx=10, pady=10)
        ttk.Combobox(window, textvariable=seller, values=list(sellers),
                     state="readonly", width=45).grid(row=0, column=1, padx=10)
        ttk.Label(window, text="Advisor").grid(row=1, column=0, padx=10, pady=10)
        ttk.Combobox(window, textvariable=advisor, values=[""] + list(advisors),
                     state="readonly", width=45).grid(row=1, column=1, padx=10)
        ttk.Label(window, text="Eliminarea consilierului șterge și CRP.").grid(
            row=2, column=0, columnspan=2, padx=10, pady=10)

        def save():
            try:
                self.require_permission(can_manage_config)
                if seller.get() not in sellers:
                    raise ValueError("Selectează Seller.")
                selected_advisor = advisors.get(advisor.get())
                if not selected_advisor and vehicle.CRP:
                    if not messagebox.askyesno("Confirmare", "Elimini consilierul și CRP?", parent=window):
                        return
                db.change_vehicle_assignment(vehicle_id, sellers[seller.get()], selected_advisor)
                window.destroy()
                self.refresh()
            except Exception as exc:
                messagebox.showerror("Eroare", str(exc), parent=window)

        ttk.Button(window, text="Salvează", command=save).grid(
            row=3, column=0, columnspan=2, pady=10)

    def config_dialog(self):
        try:
            self.require_permission(can_manage_config)
        except Exception as exc:
            messagebox.showerror("Acces refuzat", str(exc))
            return

        window = tk.Toplevel(self.root)
        window.title("Configurare utilizatori")
        fields = ("Username", "FullName", "Role", "Email", "ManagerEmail")
        roles = ("SELLER", "ADVISOR", "SELLER_MANAGER", "ADVISOR_MANAGER",
                 "GENERAL_MANAGER", "ADMIN")
        tree = ttk.Treeview(window, columns=fields + ("Active",), show="headings", height=10)
        configure_table(tree)
        for field in fields + ("Active",):
            tree.heading(field, text=field)
            tree.column(field, width=140)
        tree.grid(row=0, column=0, columnspan=3, padx=10, pady=10)
        values = {field: tk.StringVar() for field in fields}
        selected = {"id": None}
        users = {}
        entries = {}
        permission_values = {name: tk.BooleanVar(master=window, value=False)
                             for name in ("EQUIPMENT", "SDV")}
        permission_state = {"loaded": False, "original": {}}
        permission_status = tk.StringVar(master=window, value="Selectează un utilizator existent.")
        permission_checks = {}
        for row, field in enumerate(fields, start=1):
            ttk.Label(window, text=field).grid(row=row, column=0, sticky="e")
            if field == "Role":
                entry = ttk.Combobox(window, textvariable=values[field],
                                     values=roles, state="readonly")
            else:
                entry = ttk.Entry(window, textvariable=values[field], width=40)
            entry.grid(row=row, column=1, padx=8, pady=4, sticky="w")
            entries[field] = entry

        for row, (module, label) in enumerate((("EQUIPMENT", "Acces Echipamente"),
                                                ("SDV", "Acces SDV")), start=6):
            check = ttk.Checkbutton(window, text=label, variable=permission_values[module], state="disabled")
            check.grid(row=row, column=1, padx=8, pady=3, sticky="w")
            permission_checks[module] = check
        ttk.Label(window, textvariable=permission_status, wraplength=480).grid(
            row=8, column=0, columnspan=3, padx=8, sticky="w")

        def disable_permissions(message):
            permission_state["loaded"] = False
            permission_state["original"] = {}
            permission_status.set(message)
            for name in permission_values:
                permission_values[name].set(False)
                permission_checks[name].configure(state="disabled")

        def load_permissions(config_id):
            disable_permissions("Permisiunile Inventory nu sunt disponibile.")
            try:
                self.require_permission(can_manage_config)
                granted = inventory_db.get_user_permissions(config_id)
            except inventory_db.InventoryUnavailable:
                disable_permissions("Administrarea Inventory nu este disponibilă; migrarea lipsește.")
                return
            except Exception as exc:
                disable_permissions("Permisiunile Inventory nu au putut fi verificate.")
                messagebox.showerror("Acces Inventory", inventory_error_message(exc), parent=window)
                return
            original = {name: name in granted for name in permission_values}
            permission_state["original"] = original
            permission_state["loaded"] = True
            permission_status.set("Permisiunile se salvează separat de datele utilizatorului.")
            for name, enabled in original.items():
                permission_values[name].set(enabled)
                permission_checks[name].configure(state="normal")

        def refresh():
            rows = db.get_config_users()
            users.clear()
            for item in tree.get_children():
                tree.delete(item)
            for user in rows:
                users[str(user.ConfigID)] = user
                tree.insert("", "end", iid=str(user.ConfigID),
                            values=tuple(getattr(user, field) or "" for field in fields)
                            + ("Da" if user.Active else "Nu",))
            renumber_table(tree)

        def select(_event):
            selection = tree.selection()
            if selection:
                user = users[selection[0]]
                selected["id"] = user.ConfigID
                for field in fields:
                    values[field].set(getattr(user, field) or "")
                entries["Username"].configure(state="readonly")
                load_permissions(user.ConfigID)

        def new():
            selected["id"] = None
            entries["Username"].configure(state="normal")
            tree.selection_remove(*tree.selection())
            for value in values.values():
                value.set("")
            disable_permissions("Salvează utilizatorul nou înainte de a administra permisiunile.")

        def save():
            try:
                self.require_permission(can_manage_config)
                data = [values[field].get().strip() for field in fields]
                if not all(data[:4]) or data[2] not in roles:
                    raise ValueError("Completează Username, FullName, Role și Email.")
                for field, value, limit in zip(fields, data, (100, 150, 30, 255, 255)):
                    if len(value) > limit:
                        raise ValueError(f"{field}: maximum {limit} de caractere.")
                for email in (data[3], data[4]):
                    if email and ("@" not in email or any(c.isspace() for c in email)):
                        raise ValueError("Adresă email invalidă.")
                if any(u.Username.casefold() == data[0].casefold()
                       and u.ConfigID != selected["id"] for u in users.values()):
                    raise ValueError("Username există deja.")
                if selected["id"] is None:
                    db.add_config_user(*data[:4], data[4] or None)
                else:
                    current = users[str(selected["id"])]
                    if current.Username == self.user.Username and (
                        data[0] != current.Username or data[2] != "ADMIN"
                    ):
                        raise ValueError("Nu poți schimba propriul username sau rol în sesiunea curentă.")
                    db.update_config_user(selected["id"], *data[:4], data[4] or None)
                    if permission_state["loaded"]:
                        desired = {name: var.get() for name, var in permission_values.items()}
                        try:
                            update_inventory_permissions(selected["id"], permission_state["original"], desired)
                        except InventoryPermissionUpdateError as exc:
                            details = ", ".join(exc.completed) if exc.completed else "niciuna"
                            messagebox.showwarning(
                                "Salvare parțială",
                                "Datele utilizatorului au fost salvate, dar nu toate permisiunile "
                                f"Inventory au putut fi salvate. Modificări confirmate: {details}. "
                                "Verifică permisiunile reîncărcate înainte de a continua.",
                                parent=window,
                            )
                            self.sync_inventory_tabs()
                            refresh()
                            tree.selection_set(str(selected["id"]))
                            load_permissions(selected["id"])
                            return
                        self.sync_inventory_tabs()
                refresh()
                new()
            except Exception as exc:
                messagebox.showerror("Eroare", str(exc), parent=window)

        def toggle_active():
            if selected["id"] is None:
                return
            try:
                self.require_permission(can_manage_config)
                current = users[str(selected["id"])]
                if current.Username == self.user.Username:
                    raise ValueError("Nu poți dezactiva propriul cont.")
                db.set_config_user_active(current.ConfigID, not current.Active)
                refresh()
                new()
            except Exception as exc:
                messagebox.showerror("Eroare", str(exc), parent=window)

        tree.bind("<<TreeviewSelect>>", select)
        ttk.Button(window, text="Utilizator nou", command=new).grid(row=9, column=0, pady=10)
        ttk.Button(window, text="Salvează", command=save).grid(row=9, column=1, pady=10)
        ttk.Button(window, text="Activează / Dezactivează", command=toggle_active).grid(row=9, column=2)
        try:
            refresh()
        except Exception as exc:
            messagebox.showerror("Eroare", str(exc), parent=window)
            window.destroy()


def main():
    root = tk.Tk()

    try:
        user = load_current_user()

    except Exception as exc:
        root.withdraw()

        messagebox.showerror(
            "VehicleCheck",
            str(exc),
        )

        root.destroy()
        return

    def report_callback_error(_exception_type, exception, _traceback):
        messagebox.showerror("Eroare", str(exception), parent=root)

    root.report_callback_exception = report_callback_error
    VehicleCheckApp(root, user)

    root.mainloop()


if __name__ == "__main__":
    main()
