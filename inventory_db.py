"""Client for the inventory stored-procedure boundary (not yet deployed).

Authorization is the server procedure's responsibility. The caller cannot supply
an identity. Do not grant direct table access to module users.
"""

import json
import re
from datetime import date, datetime

import db
import pyodbc

_MODULES = frozenset(("EQUIPMENT", "SDV"))
_FILTERS = frozenset(("active", "inactive", "all"))
_SQL = "EXEC dbo.vc_inventory @module = ?, @action = ?, @filter = ?, @search = ?, @data = ?"
_AUTH_SQL = "EXEC dbo.vc_inventory_access @module = ?, @action = ?, @filter = ?, @search = ?, @data = ?"


class InventoryUnavailable(RuntimeError):
    """The Inventory authorization procedure has not been installed."""


def _json_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


def _call(module, action, *, state=None, search=None, data=None, write=False):
    if module not in _MODULES:
        raise ValueError("Invalid inventory module")
    payload = None if data is None else json.dumps(data, default=_json_value, ensure_ascii=True)
    with db.connection_scope() as connection:
        try:
            cursor = connection.cursor()
            query = _AUTH_SQL if action in ("permissions", "has_access", "set_access", "get_user_permissions") else _SQL
            cursor.execute(query, module, action, state, search, payload)
            rows = cursor.fetchall() if cursor.description else []
            if write:
                connection.commit()
            return rows
        except Exception:
            if write:
                connection.rollback()
            raise


def _list(module, state, search):
    if state not in _FILTERS:
        raise ValueError("Invalid management filter")
    return _call(module, "list", state=state, search=search)


def permissions():
    try:
        return _call("EQUIPMENT", "permissions")
    except pyodbc.ProgrammingError as exc:
        if _missing_procedure(exc):
            return []
        raise


def permission_snapshot():
    """Return current grants while reporting an absent migration distinctly."""
    try:
        return {row[0] for row in _call("EQUIPMENT", "permissions")}
    except pyodbc.ProgrammingError as exc:
        if _missing_procedure(exc):
            raise InventoryUnavailable("Inventory authorization is not installed") from exc
        raise


def has_access(module):
    try:
        rows = _call(module, "has_access")
    except pyodbc.ProgrammingError as exc:
        if _missing_procedure(exc):
            return False
        raise
    return bool(rows and rows[0][0])


def _missing_procedure(exc):
    return bool(exc.args and exc.args[0] == "42000" and
                any(re.search(r"\(2812\)", str(arg)) for arg in exc.args[1:]))


def set_access(config_id, module, enabled):
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a boolean")
    return _call(module, "set_access", data={"config_id": config_id, "enabled": enabled}, write=True)


def get_user_permissions(config_id):
    if type(config_id) is not int or config_id <= 0:
        raise ValueError("Invalid ConfigID")
    try:
        return {row[0] for row in _call("EQUIPMENT", "get_user_permissions", data={"config_id": config_id})}
    except pyodbc.ProgrammingError as exc:
        if _missing_procedure(exc):
            raise InventoryUnavailable("Inventory authorization is not installed") from exc
        raise


def list_equipment(state="active", search=""):
    return _list("EQUIPMENT", state, search)


def list_sdv(state="active", search="", *, availability=None, position=None, technician=None):
    if state not in _FILTERS:
        raise ValueError("Invalid management filter")
    if availability not in (None, "AVAILABLE", "HANDED_OUT", "UNAVAILABLE", "UNCONFIRMED", "NOT_APPLICABLE"):
        raise ValueError("Invalid SDV availability filter")
    filters = {"availability": availability, "position": position, "technician": technician}
    return _call("SDV", "list", state=state, search=search, data=filters if any(v is not None for v in filters.values()) else None)


def add_equipment(data):
    return _call("EQUIPMENT", "add", data=data, write=True)


def edit_equipment(equipment_id, data):
    return _call("EQUIPMENT", "edit", data={"id": equipment_id, "fields": data}, write=True)


def record_inspection(equipment_id, data):
    return _call("EQUIPMENT", "inspection", data={"id": equipment_id, "fields": data}, write=True)


def equipment_history(equipment_id):
    return _call("EQUIPMENT", "history", data={"id": equipment_id})


def set_equipment_exit(equipment_id, exit_date):
    return _call("EQUIPMENT", "set_exit", data={"id": equipment_id, "exit_date": exit_date}, write=True)


def add_sdv(data):
    return _call("SDV", "add", data=data, write=True)


def edit_sdv(sdv_id, data):
    return _call("SDV", "edit", data={"id": sdv_id, "fields": data}, write=True)


def set_sdv_availability(sdv_id, availability):
    return _call("SDV", "availability", data={"id": sdv_id, "availability": availability}, write=True)


def handover_sdv(sdv_id, custodian, technician, handed_at, notes=None):
    return _call("SDV", "handover", data={"id": sdv_id, "custodian": custodian,
                 "technician": technician, "handed_at": handed_at, "notes": notes}, write=True)


def receive_sdv(sdv_id, received_at, notes=None):
    return _call("SDV", "receive", data={"id": sdv_id, "received_at": received_at, "notes": notes}, write=True)


def sdv_history(sdv_id):
    return _call("SDV", "history", data={"id": sdv_id})


def set_sdv_exit(sdv_id, exit_date):
    return _call("SDV", "set_exit", data={"id": sdv_id, "exit_date": exit_date}, write=True)
