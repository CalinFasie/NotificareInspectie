"""Offline inspection and preparation of Inventory spreadsheets.

No database connection is made by this module. Reports can contain source data;
the operator must choose a suitable location if redirecting them to a file.
"""

import argparse
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from config import app_today
from inventory_rules import validate_management_dates

EQUIPMENT_FIELDS = (
    "DENUMIRE ECHIPAMENT", "MARCA ECHIPAMENT", "SERIE", "TIP VERIFICARI",
    "INTERVAL -ANI", "DATA EFECTUARE INSP", "DATA SCADENTA INSP",
    "TEHNICIAN/POST LUCRU", "LOCATIE", "EntryDate", "ExitDate",
)
SDV_FIELDS = (
    "Part Name", "Part number", "Pozitie", "Gestionar", "Tehnician",
    "Data predare", "Data primire", "EntryDate", "ExitDate", "Availability",
)
ALIASES = {
    "EntryDate": ("EntryDate", "Data intrării în gestiune"),
    "ExitDate": ("ExitDate", "Data ieșirii din gestiune"),
    "Availability": ("Availability", "Disponibilitate"),
}
PREPARATION_HEADERS = {
    "EntryDate": "Data intrării în gestiune",
    "ExitDate": "Data ieșirii din gestiune",
    "Availability": "Disponibilitate",
}
LIMITS = {
    "DENUMIRE ECHIPAMENT": 250, "MARCA ECHIPAMENT": 200, "SERIE": 250,
    "TIP VERIFICARI": 100, "INTERVAL -ANI": 100, "TEHNICIAN/POST LUCRU": 250,
    "LOCATIE": 250, "Part Name": 250, "Part number": 1000, "Pozitie": 250,
    "Gestionar": 200, "Tehnician": 200,
}
INSPECTION_TYPES = {"ETALONARE", "METROLOGIE", "ISCIR", "NU NECESITA", "GAR 3 ANI"}
AVAILABILITY = {
    "NECONFIRMAT": "UNCONFIRMED", "UNCONFIRMED": "UNCONFIRMED",
    "DISPONIBIL": "AVAILABLE", "AVAILABLE": "AVAILABLE",
    "INDISPONIBIL": "UNAVAILABLE", "UNAVAILABLE": "UNAVAILABLE",
    "PREDAT": "HANDED_OUT", "HANDED_OUT": "HANDED_OUT",
}


def parse_source_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        value = value.strip()
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
        parts = value.split(".")
        if len(parts) == 3 and all(part.isdigit() for part in parts):
            day, month, year = map(int, parts)
            if day > 12 and month <= 12:
                try:
                    return date(year, month, day)
                except ValueError:
                    pass
    raise ValueError("Data este invalidă sau ambiguă; utilizați formatul ISO AAAA-LL-ZZ.")


def _parse_movement(value):
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            raise ValueError("Fusul orar nu este acceptat")
        # An Excel date-only cell is returned as midnight. Require a clear
        # explicit ISO time for midnight instead of inventing an unknown time.
        if value.time() == datetime.min.time():
            raise ValueError("Ora mișcării trebuie confirmată explicit în text ISO")
        return value.replace(microsecond=0)
    if isinstance(value, date):
        raise ValueError("Ora mișcării este obligatorie")
    if isinstance(value, str):
        value = value.strip()
        if len(value) < 16 or value[10] not in ("T", " ") or value[13] != ":":
            raise ValueError("Ora mișcării este obligatorie în format ISO")
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                raise ValueError("Fusul orar nu este acceptat")
            return parsed.replace(microsecond=0)
        except ValueError:
            raise ValueError("Data și ora mișcării sunt invalide")
    raise ValueError("Data este invalidă sau ambiguă")


def _issues(kind, row, today):
    """Return field, severity and reason; never infer identifiers or dates."""
    issues = []
    def add(field, severity, reason):
        issues.append((field, severity, reason))

    date_fields = ["EntryDate", "ExitDate"]
    date_fields += (["DATA EFECTUARE INSP", "DATA SCADENTA INSP"] if kind == "equipment"
                    else ["Data predare", "Data primire"])
    dates = {}
    for field in date_fields:
        value = row.get(field)
        if value is None or value == "":
            dates[field] = None
            continue
        try:
            dates[field] = (_parse_movement(value) if field in ("Data predare", "Data primire")
                            else parse_source_date(value))
        except (ValueError, TypeError, OverflowError):
            dates[field] = None
            add(field, "ERROR", f"{field}: dată invalidă sau ambiguă")
    if dates.get("EntryDate") is None:
        add("EntryDate", "ERROR", "EntryDate: data intrării este obligatorie")
    else:
        try:
            validate_management_dates(dates["EntryDate"], dates.get("ExitDate"), today)
        except ValueError as exc:
            add("EntryDate" if dates["EntryDate"] >= today else "ExitDate", "ERROR", str(exc))
    for field, max_units in LIMITS.items():
        value = row.get(field)
        if value is not None and len(str(value).encode("utf-16-le")) // 2 > max_units:
            add(field, "ERROR", f"{field}: depășește limita SQL de {max_units} caractere UTF-16")
    for field, value in row.items():
        if isinstance(value, str) and value.startswith("="):
            add(field, "ERROR", "Formulele Excel nu sunt acceptate ca valori de import")
    if kind == "equipment":
        if not str(row.get("DENUMIRE ECHIPAMENT") or "").strip():
            add("DENUMIRE ECHIPAMENT", "ERROR", "Denumirea echipamentului este obligatorie")
        serial = row.get("SERIE")
        if not str(serial or "").strip():
            add("SERIE", "WARNING", "SERIE: lipsă sau ambiguă")
        elif not isinstance(serial, str):
            add("SERIE", "WARNING", "SERIE numerică: zerourile inițiale nu pot fi garantate")
        inspection_type = str(row.get("TIP VERIFICARI") or "").strip().upper()
        # A missing type is reported by the complete workbook preview. Keeping
        # row inspection backward compatible permits callers to inspect fragments.
        if inspection_type and inspection_type not in INSPECTION_TYPES:
            add("TIP VERIFICARI", "ERROR", "Tip de verificare necunoscut")
        checked, due = dates.get("DATA EFECTUARE INSP"), dates.get("DATA SCADENTA INSP")
        if checked and due and due < checked:
            add("DATA SCADENTA INSP", "ERROR", "Scadența precedă data verificării")
        if checked and dates.get("EntryDate") and checked < dates["EntryDate"]:
            add("DATA EFECTUARE INSP", "ERROR", "Verificarea precedă intrarea în gestiune")
        if checked and dates.get("ExitDate") and checked > dates["ExitDate"]:
            add("DATA EFECTUARE INSP", "ERROR", "Verificarea urmează ieșirii din gestiune")
        if (checked is None or due is None) and inspection_type != "NU NECESITA":
            add("DATA EFECTUARE INSP", "WARNING", "Datele verificării sunt incomplete")
        if bool(checked) != bool(due):
            add("DATA SCADENTA INSP", "ERROR", "Verificarea și scadența trebuie completate împreună")
        if inspection_type == "NU NECESITA" and (checked or due):
            add("TIP VERIFICARI", "ERROR", "Tipul fără verificare nu poate avea date de verificare")
    else:
        if not str(row.get("Part Name") or "").strip():
            add("Part Name", "ERROR", "Part Name este obligatoriu")
        code = row.get("Part number")
        if code is None or str(code).strip() == "":
            add("Part number", "ERROR", "Part number este obligatoriu")
        elif not isinstance(code, str):
            add("Part number", "WARNING", "Part number este numeric; zerourile inițiale nu pot fi garantate")
        handed, received = dates.get("Data predare"), dates.get("Data primire")
        if received and (not handed or received < handed):
            add("Data primire", "ERROR", "Data primirii nu are o predare validă")
        if handed and (not str(row.get("Gestionar") or "").strip() or not str(row.get("Tehnician") or "").strip()):
            add("Data predare", "ERROR", "Predarea necesită gestionar și tehnician")
        if handed and dates.get("EntryDate") and handed.date() < dates["EntryDate"]:
            add("Data predare", "ERROR", "Predarea precedă intrarea în gestiune")
        if received and dates.get("ExitDate") and received.date() > dates["ExitDate"]:
            add("Data primire", "ERROR", "Primirea urmează ieșirii din gestiune")
        if handed and not received and dates.get("ExitDate"):
            add("ExitDate", "ERROR", "Un obiect predat nu poate fi ieșit din gestiune")
        state = str(row.get("Availability") or "Neconfirmat").strip().upper()
        if state not in AVAILABILITY:
            add("Availability", "ERROR", "Disponibilitate necunoscută")
        elif state in ("PREDAT", "HANDED_OUT") and (not handed or received):
            add("Availability", "ERROR", "Disponibilitatea predat necesită o predare deschisă")
        elif handed and not received and state not in ("PREDAT", "HANDED_OUT"):
            add("Availability", "ERROR", "Predarea deschisă necesită disponibilitatea Predat")
    return issues, dates


def inspect_row(kind, row, today):
    issues, _ = _issues(kind, row, today)
    return ([reason for _, severity, reason in issues if severity == "ERROR"],
            [reason for _, severity, reason in issues if severity == "WARNING"])


def _load_openpyxl():
    try:
        import openpyxl
        return openpyxl
    except ImportError as exc:
        raise RuntimeError("Instalați openpyxl în mediul aplicației pentru a citi fișiere Excel.") from exc


def _fields(kind):
    if kind not in ("equipment", "sdv"):
        raise ValueError("Modul Inventory necunoscut")
    return EQUIPMENT_FIELDS if kind == "equipment" else SDV_FIELDS


def _source_sheet(workbook):
    # Existing workbooks use Sheet1; accept renamed workbooks as well.
    names = getattr(workbook, "sheetnames", None)
    return workbook["Sheet1"] if names is None or "Sheet1" in names else workbook.active


def preview_workbook(path, kind, mapping=None, today=None):
    fields = _fields(kind)
    mapping = mapping or {}
    if any(field not in fields for field in mapping):
        raise ValueError("Maparea conține câmpuri necunoscute")
    workbook = _load_openpyxl().load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        sheet = _source_sheet(workbook)
        sheet_name = getattr(sheet, "title", "Sheet1")
        iterator = sheet.iter_rows(values_only=True)
        headers = next(iterator, ())
        labels = [str(value).strip() if value is not None else "" for value in headers]
        diagnostics, positions, mapped = [], {}, {}
        def diagnostic(severity, number, field, value, reason):
            if isinstance(value, (date, datetime)):
                value = value.isoformat()
            diagnostics.append(dict(severity=severity, file=str(path), sheet=sheet_name,
                                    row=number, column=field, value=value, reason=reason))
        required = ({"DENUMIRE ECHIPAMENT", "TIP VERIFICARI", "EntryDate"} if kind == "equipment"
                    else {"Part Name", "Part number", "EntryDate"})
        # Repeated labels and aliases are ambiguous, even if only one mapped field uses them.
        for label, count in Counter(label for label in labels if label).items():
            if count > 1:
                diagnostic("ERROR", 1, label, label, "Antet duplicat")
        for field in fields:
            names = (mapping[field],) if field in mapping else ALIASES.get(field, (field,))
            matches = [i for i, label in enumerate(labels) if label in names]
            if len(matches) > 1:
                diagnostic("ERROR", 1, field, [labels[i] for i in matches], "Mapare ambiguă sau antet duplicat")
            if matches:
                positions[field] = matches[0]
                mapped[field] = labels[matches[0]]
            elif field in required:
                diagnostic("ERROR", 1, field, None, "Coloană obligatorie lipsă")
        for label in set(mapped.values()):
            if list(mapped.values()).count(label) > 1:
                diagnostic("ERROR", 1, label, label, "O coloană nu poate fi mapată la mai multe câmpuri")
        known = set(positions.values())
        for i, label in enumerate(labels):
            if i not in known and label:
                diagnostic("WARNING", 1, label, label, "Coloană necunoscută sau nemapată; verificați manual")
        rows, identities = [], []
        for number, values in enumerate(iterator, 2):
            if not any(value is not None and value != "" for value in values):
                continue
            row = {field: values[pos] if pos < len(values) else None for field, pos in positions.items()}
            issues, parsed_dates = _issues(kind, row, today or app_today())
            if kind == "equipment" and not str(row.get("TIP VERIFICARI") or "").strip():
                issues.append(("TIP VERIFICARI", "ERROR", "Tipul de verificare este obligatoriu"))
            extra = [labels[i] or f"coloana {i + 1}" for i, value in enumerate(values)
                     if i not in known and value is not None and value != ""]
            if extra:
                issues.append((", ".join(extra), "WARNING", "Coloane neinterpretate: " + ", ".join(extra)))
            normalized = dict(row)
            for field, value in parsed_dates.items():
                normalized[field] = value.isoformat() if value is not None else None
            for field in LIMITS:
                if field in normalized and normalized[field] is not None:
                    normalized[field] = str(normalized[field])
            if kind == "sdv":
                normalized["Availability"] = AVAILABILITY.get(str(row.get("Availability") or "Neconfirmat").strip().upper())
            else:
                normalized["TIP VERIFICARI"] = str(row.get("TIP VERIFICARI") or "").strip().upper()
            identity = (row.get("DENUMIRE ECHIPAMENT"), row.get("SERIE")) if kind == "equipment" else (row.get("Part Name"), row.get("Part number"))
            identities.append(tuple(str(v or "").strip().casefold() for v in identity))
            for field, severity, reason in issues:
                diagnostic(severity, number, field, row.get(field), reason)
            rows.append(dict(row=number, errors=[r for _, s, r in issues if s == "ERROR"],
                             warnings=[r for _, s, r in issues if s == "WARNING"], normalized=normalized))
        counts = Counter(identities)
        duplicates = []
        for item, identity in zip(rows, identities):
            if counts[identity] > 1:
                reason = "Posibil duplicat; verificați manual exemplarele"
                item["warnings"].append(reason)
                diagnostic("WARNING", item["row"], "identitate", None, reason)
                duplicates.append(item["row"])
        return dict(rows=rows, count=len(rows), valid_count=sum(not r["errors"] for r in rows),
                    error_count=sum(bool(r["errors"]) for r in rows),
                    warning_count=sum(d["severity"] == "WARNING" for d in diagnostics),
                    header_error_count=sum(d["row"] == 1 and d["severity"] == "ERROR" for d in diagnostics),
                    mapping=mapped, diagnostics=diagnostics, possible_duplicates=duplicates,
                    database_duplicates_checked=False)
    finally:
        workbook.close()


def validate_workbook(path, kind, mapping=None, today=None):
    report = preview_workbook(path, kind, mapping, today)
    headers = [d["reason"] + ": " + str(d["column"]) for d in report["diagnostics"]
               if d["row"] == 1 and d["severity"] == "ERROR"]
    if headers:
        if not report["rows"]:
            return [dict(row=1, errors=headers, warnings=[], normalized={})]
        for row in report["rows"]:
            row["errors"].extend(headers)
    return report["rows"]


def prepare_workbook(path, destination, kind):
    _fields(kind)
    source, destination = Path(path), Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError("Fișierul original nu poate fi suprascris")
    if destination.suffix.lower() != ".xlsx" or source.suffix.lower() != ".xlsx":
        raise ValueError("Sunt acceptate numai fișiere .xlsx")
    workbook = _load_openpyxl().load_workbook(source, keep_links=True)
    try:
        sheet = _source_sheet(workbook)
        labels = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet[1]]
        wanted = ["EntryDate", "ExitDate"] + (["Availability"] if kind == "sdv" else [])
        for field in wanted:
            matches = [index for index, value in enumerate(labels, 1) if value in ALIASES[field]]
            if len(matches) > 1:
                raise ValueError(f"Antet ambiguu pentru {field}")
            if matches:
                continue
            index = len(labels) + 1
            sheet.cell(1, index, PREPARATION_HEADERS[field])
            labels.append(PREPARATION_HEADERS[field])
            if field == "Availability":
                for number in range(2, sheet.max_row + 1):
                    if any(sheet.cell(number, col).value is not None for col in range(1, index)):
                        sheet.cell(number, index, "Neconfirmat")
        created = False
        try:
            with destination.open("xb") as output:
                created = True
                workbook.save(output)
        except Exception:
            if created:
                destination.unlink(missing_ok=True)
            raise
    finally:
        workbook.close()
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validare offline; nu importă în SQL.")
    parser.add_argument("kind", choices=("equipment", "sdv"))
    parser.add_argument("file", type=Path)
    parser.add_argument("--mapping", type=Path, help="JSON: câmp intern -> nume coloană Excel")
    parser.add_argument("--prepare", type=Path, help="Creează o copie XLSX pentru completare")
    parser.add_argument("--preview", action="store_true", help="Afișează sumarul și diagnosticele detaliate")
    args = parser.parse_args(argv)
    if args.prepare:
        prepare_workbook(args.file, args.prepare, args.kind)
        print(json.dumps({"prepared": str(args.prepare)}, ensure_ascii=True))
        return 0
    mapping = json.loads(args.mapping.read_text(encoding="utf-8")) if args.mapping else None
    if args.preview:
        report = preview_workbook(args.file, args.kind, mapping)
        print(json.dumps(report, ensure_ascii=True, indent=2))
        return int(not report["rows"] or any(d["severity"] == "ERROR" for d in report["diagnostics"]))
    rows = validate_workbook(args.file, args.kind, mapping)
    print(json.dumps(rows, ensure_ascii=True, indent=2))
    return int(not rows or any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
