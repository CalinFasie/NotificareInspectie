"""Explicit, separately invoked initial import client; never connects by default."""

import argparse
import hashlib
import io
import json
from pathlib import Path

from inventory_import import preview_workbook


def _payload(kind, preview):
    result = []
    for row in preview["rows"]:
        value = row["normalized"]
        if kind == "equipment":
            fields = {destination: value.get(source) for destination, source in (
                ("Name", "DENUMIRE ECHIPAMENT"), ("Brand", "MARCA ECHIPAMENT"),
                ("SerialNumber", "SERIE"), ("InspectionType", "TIP VERIFICARI"),
                ("IntervalYears", "INTERVAL -ANI"), ("TechnicianWorkplace", "TEHNICIAN/POST LUCRU"),
                ("Location", "LOCATIE"), ("EntryDate", "EntryDate"))}
            checked, due = value.get("DATA EFECTUARE INSP"), value.get("DATA SCADENTA INSP")
            inspection = ({"InspectionType": fields["InspectionType"], "InspectionDate": checked,
                           "DueDate": due} if checked is not None and due is not None else None)
            result.append({"row_number": row["row"], "fields": fields, "inspection": inspection,
                           "exit_date": value.get("ExitDate")})
        else:
            fields = {destination: value.get(source) for destination, source in (
                ("PartName", "Part Name"), ("PartNumber", "Part number"),
                ("Position", "Pozitie"), ("Custodian", "Gestionar"), ("EntryDate", "EntryDate"))}
            handed, received = value.get("Data predare"), value.get("Data primire")
            movement = ({"custodian": value.get("Gestionar"), "technician": value.get("Tehnician"),
                         "handed_at": handed, "received_at": received} if handed else None)
            result.append({"row_number": row["row"], "fields": fields,
                           "availability": value.get("Availability", "UNCONFIRMED"),
                           "movement": movement, "exit_date": value.get("ExitDate")})
    return result


def import_workbook(kind, path, *, server, database, source_key, confirm, driver,
                    accept_warnings=False, allow_identical_rows=False, mapping=None,
                    source_bytes=None):
    """Validate offline first, then connect to the explicitly identified target."""
    if kind not in ("equipment", "sdv"):
        raise ValueError("Invalid module")
    for value in (server, database, driver):
        if not value or any(char in value for char in ";{}\r\n"):
            raise ValueError("Invalid target or driver")
    if database.casefold() == "carsm" or server.casefold().split("\\", 1)[0].split(",", 1)[0] == "srv-sql":
        raise ValueError("Production server and CARSM are forbidden")
    if not source_key or len(source_key) > 128 or not source_key.strip():
        raise ValueError("A stable source identifier of at most 128 characters is required")
    if confirm != "IMPORT":
        raise ValueError("Explicit IMPORT confirmation is required")
    path = Path(path)
    source_bytes = path.read_bytes() if source_bytes is None else source_bytes
    if not isinstance(source_bytes, bytes):
        raise ValueError("Source bytes must be immutable")
    before = hashlib.sha256(source_bytes).digest()
    preview = preview_workbook(io.BytesIO(source_bytes), kind, mapping=mapping)
    if not preview["count"] or any(d["severity"] == "ERROR" for d in preview["diagnostics"]):
        raise ValueError("Import blocked: offline validation errors or empty source")
    if any(d.get("row", 0) > 1 and d.get("reason", "").startswith("Coloane neinterpretate:")
           for d in preview["diagnostics"]):
        raise ValueError("Import blocked: populated source columns would be discarded")
    if preview["warning_count"] and not accept_warnings:
        raise ValueError("Warnings require explicit --accept-warnings")
    data = json.dumps(_payload(kind, preview), ensure_ascii=False, separators=(",", ":"))
    # Import is deliberately lazy: offline validation never opens a connection.
    import pyodbc
    connection = pyodbc.connect(f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};Trusted_Connection=yes;", autocommit=True)
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT CAST(SERVERPROPERTY('ServerName') AS nvarchar(128)), DB_NAME()")
        actual_server, actual_database = cursor.fetchone()
        if (not actual_server or actual_server.casefold() != server.casefold()
                or not actual_database or actual_database.casefold() != database.casefold()
                or actual_database.casefold() == "carsm"
                or actual_server.casefold().split("\\", 1)[0] == "srv-sql"):
            raise ValueError("Connected target does not exactly match the authorized target")
        cursor.execute("EXEC dbo.vc_inventory_import @module=?, @source_key=?, @file_hash=?, @rows=?, @allow_identical_rows=?",
                       kind.upper(), source_key, before, data, int(allow_identical_rows))
        answer = cursor.fetchone()
        if answer is None:
            raise RuntimeError("Import outcome unknown: no server result")
        return int(answer[0])
    finally:
        connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Explicit initial Inventory import (never CARSM)")
    parser.add_argument("kind", choices=("equipment", "sdv"))
    parser.add_argument("file")
    parser.add_argument("--server", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--source-key", required=True, help="Stable logical source identifier; never change on reimport")
    parser.add_argument("--driver", required=True, help="Installed SQL Server ODBC driver name")
    parser.add_argument("--confirm", required=True, choices=("IMPORT",))
    parser.add_argument("--mapping", help="JSON mapping from canonical names to source headers")
    parser.add_argument("--accept-warnings", action="store_true")
    parser.add_argument("--allow-identical-rows", action="store_true")
    args = parser.parse_args(argv)
    try:
        mapping = json.loads(args.mapping) if args.mapping else None
        source_bytes = Path(args.file).read_bytes()
        preview = preview_workbook(io.BytesIO(source_bytes), args.kind, mapping=mapping)
        for diagnostic in preview["diagnostics"]:
            diagnostic["file"] = args.file
        print(json.dumps(preview, ensure_ascii=True, indent=2, default=str))
        print(f"Target server: {args.server}; database: {args.database}")
        print("Previzualizare offline: duplicatele existente in baza de date nu au fost verificate.")
        if input("Scrie IMPORT pentru a confirma lotul afisat: ").strip() != "IMPORT":
            print("Import anulat.")
            return 1
        count = import_workbook(args.kind, args.file, server=args.server, database=args.database,
                                source_key=args.source_key, confirm=args.confirm, driver=args.driver,
                                accept_warnings=args.accept_warnings, allow_identical_rows=args.allow_identical_rows,
                                mapping=mapping, source_bytes=source_bytes)
    except Exception:
        # A connection or acknowledgement failure can occur after COMMIT.
        # Database exception details can contain connection or source data.
        print("Import neconfirmat. Verifica validarea, tinta si lotul inainte de reincercare; rezultatul poate fi necunoscut.")
        return 1
    print(f"Import confirmat: {count} inregistrari.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
