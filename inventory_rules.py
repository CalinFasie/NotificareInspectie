"""Shared, database-independent rules for equipment and tools."""


def validate_management_dates(entry_date, exit_date, today):
    if entry_date is None or entry_date >= today:
        raise ValueError("Data intrării trebuie să fie anterioară zilei curente.")
    if exit_date is not None and (exit_date < entry_date or exit_date > today):
        raise ValueError("Data ieșirii trebuie să fie între data intrării și ziua curentă.")


def validate_inspection_dates(checked_date, due_date, entry_date, exit_date):
    if checked_date is None or due_date is None:
        raise ValueError("Data verificării și scadența sunt obligatorii.")
    if checked_date < entry_date or (exit_date is not None and checked_date > exit_date):
        raise ValueError("Data verificării trebuie să fie în intervalul de gestiune.")
    if due_date < checked_date:
        raise ValueError("Scadența nu poate preceda verificarea.")


def equipment_status(inspection_type, checked_date, due_date, today, inactive=False):
    if inactive:
        return "Ieșit din gestiune"
    if (inspection_type or "").strip().upper() == "NU NECESITA":
        return "Nu se aplică"
    if checked_date is None or due_date is None:
        return "Date incomplete"
    days = (due_date - today).days
    if days < 0:
        return "Expirat"
    if days <= 30:
        return "Scadență apropiată"
    if days <= 60:
        return "Urmează verificarea"
    return "Valabil"
