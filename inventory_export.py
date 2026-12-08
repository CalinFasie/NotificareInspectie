"""Excel exports for already-authorized Inventory data.

This module never connects to SQL. Callers must acquire current rows and
check permissions; the save helper checks again immediately before publishing.
"""

import os
import tempfile
from datetime import date, datetime
from pathlib import Path

from inventory_rules import equipment_status


class ExcelDependencyError(RuntimeError):
    """The optional Excel dependency is unavailable."""


def _workbook(title, columns, rows):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise ExcelDependencyError("Exportul Excel necesită pachetul openpyxl.") from exc

    book = Workbook()
    sheet = book.active
    sheet.title = title
    for index, (heading, _key, _kind) in enumerate(columns, 1):
        cell = sheet.cell(1, index, heading)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="315A82")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row_index, row in enumerate(rows, 2):
        for col_index, (_heading, key, kind) in enumerate(columns, 1):
            value = row.get(key) if isinstance(row, dict) else getattr(row, key, None)
            cell = sheet.cell(row_index, col_index)
            if value is None:
                continue
            if kind == "text":
                # Explicit string cells prevent =, +, -, @ and similar input
                # from being interpreted as Excel formulas; no apostrophe is
                # added to the user's data.
                cell.value = str(value)
                cell.data_type = "s"
                cell.number_format = "@"
            elif kind in ("date", "datetime"):
                if not isinstance(value, (date, datetime)):
                    raise ValueError(f"Valoare calendaristică invalidă pentru {key}.")
                cell.value = value
                cell.number_format = "DD.MM.YYYY HH:MM:SS" if kind == "datetime" else "DD.MM.YYYY"
            else:
                cell.value = value
            if isinstance(value, str) and "\n" in value:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for index, (heading, key, _kind) in enumerate(columns, 1):
        max_width = max([len(heading)] + [
            min(45, max((len(line) for line in str(sheet.cell(i, index).value or "").splitlines()), default=0))
            for i in range(2, sheet.max_row + 1)
        ])
        sheet.column_dimensions[get_column_letter(index)].width = min(48, max(14, max_width + 2))
    return book


_EQUIPMENT_COLUMNS = (
    ("Denumire", "Name", "text"), ("Marcă", "Brand", "text"),
    ("Serie", "SerialNumber", "text"), ("Tip verificare", "InspectionType", "text"),
    ("Interval ani", "IntervalYears", "text"), ("Ultima verificare", "LastInspectionDate", "date"),
    ("Scadență", "LastDueDate", "date"), ("Tehnician / Post", "TechnicianWorkplace", "text"),
    ("Locație", "Location", "text"), ("Intrare gestiune", "EntryDate", "date"),
    ("Ieșire gestiune", "ExitDate", "date"), ("Countdown", "Countdown", "number"),
    ("Stare verificare", "InspectionStatus", "text"), ("Stare gestiune", "ManagementStatus", "text"),
)
_SDV_COLUMNS = (
    ("Part Name", "PartName", "text"), ("Part number", "PartNumber", "text"),
    ("Poziție", "Position", "text"), ("Gestionar", "Custodian", "text"),
    ("Tehnician", "Technician", "text"), ("Data predării", "HandedAt", "datetime"),
    ("Data primirii", "ReceivedAt", "datetime"), ("Intrare gestiune", "EntryDate", "date"),
    ("Ieșire gestiune", "ExitDate", "date"), ("Disponibilitate", "AvailabilityLabel", "text"),
    ("Stare gestiune", "ManagementStatus", "text"),
)
_EQUIPMENT_HISTORY_COLUMNS = (
    ("Tip", "InspectionType", "text"), ("Data verificării", "InspectionDate", "date"),
    ("Scadență", "DueDate", "date"), ("Document", "DocumentNumber", "text"),
    ("Observații", "Notes", "text"), ("ID utilizator", "RecordedByConfigID", "number"),
    ("Înregistrat la", "RecordedAt", "datetime"),
)
_SDV_HISTORY_COLUMNS = (
    ("Gestionar", "Custodian", "text"), ("Tehnician", "Technician", "text"),
    ("Predare", "HandedAt", "datetime"), ("Înregistrat de (ID)", "HandedByConfigID", "number"),
    ("Observații predare", "HandedNotes", "text"), ("Primire", "ReceivedAt", "datetime"),
    ("Înregistrat de (ID)", "ReceivedByConfigID", "number"), ("Observații primire", "ReceivedNotes", "text"),
)
_AVAILABILITY = {"AVAILABLE": "Disponibil", "HANDED_OUT": "Predat", "UNAVAILABLE": "Indisponibil",
                 "UNCONFIRMED": "Neconfirmat", "NOT_APPLICABLE": "Nu se aplică"}


def _value(row, name):
    return row.get(name) if isinstance(row, dict) else getattr(row, name, None)


def build_equipment_workbook(rows, today):
    prepared = []
    for row in rows:
        item = {key: _value(row, key) for _, key, _ in _EQUIPMENT_COLUMNS}
        due, checked, exit_date = item["LastDueDate"], item["LastInspectionDate"], item["ExitDate"]
        item["Countdown"] = (due - today).days if due is not None else None
        item["InspectionStatus"] = equipment_status(item["InspectionType"], checked, due, today, inactive=exit_date is not None)
        item["ManagementStatus"] = "Inactiv" if exit_date is not None else "Activ"
        prepared.append(item)
    return _workbook("Echipamente", _EQUIPMENT_COLUMNS, prepared)


def build_sdv_workbook(rows):
    prepared = []
    for row in rows:
        item = {key: _value(row, key) for _, key, _ in _SDV_COLUMNS}
        item["AvailabilityLabel"] = _AVAILABILITY.get(_value(row, "OperationalAvailability"), "")
        item["ManagementStatus"] = "Inactiv" if item["ExitDate"] is not None else "Activ"
        prepared.append(item)
    return _workbook("SDV", _SDV_COLUMNS, prepared)


def build_equipment_history_workbook(rows):
    return _workbook("Istoric echipament", _EQUIPMENT_HISTORY_COLUMNS, rows)


def build_sdv_history_workbook(rows):
    return _workbook("Istoric SDV", _SDV_HISTORY_COLUMNS, rows)


def file_identity(path):
    stat = os.stat(path)
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def save_workbook(workbook, path, require_access=None, *, overwrite=False, expected_identity=None):
    """Publish a completed workbook atomically after the last access check.

    Existing files are replaced only when overwrite was explicitly confirmed.
    A failed or revoked save removes the temporary file and preserves the target.
    """
    destination = Path(path)
    if overwrite and expected_identity is None:
        raise ValueError("Destination identity is required for overwrite")
    fd, temporary = tempfile.mkstemp(prefix=".vehiclecheck-", suffix=".xlsx", dir=destination.parent)
    os.close(fd)
    try:
        workbook.save(temporary)
        if require_access is not None:
            require_access()
        if overwrite:
            if expected_identity is not None and file_identity(destination) != expected_identity:
                raise FileExistsError("Destination changed after confirmation")
            os.replace(temporary, destination)
        else:
            # A hard link is atomic and refuses an existing destination, even
            # if another process creates the file after the save dialog.
            os.link(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
