"""Shared save dialog for authorized inventory exports."""

import os
from tkinter import filedialog, messagebox

import inventory_export


def export_dialog(parent, require_access, build):
    try:
        require_access()
        path = filedialog.asksaveasfilename(parent=parent, defaultextension=".xlsx",
                                           filetypes=(("Excel", "*.xlsx"),),
                                           confirmoverwrite=False)
        if not path:
            return False
        overwrite = os.path.exists(path)
        identity = inventory_export.file_identity(path) if overwrite else None
        if overwrite and not messagebox.askyesno(
                "Confirmare", "Înlocuiești fișierul existent?", parent=parent):
            return False
        require_access()
        workbook = build()
        require_access()
        inventory_export.save_workbook(workbook, path, require_access=require_access, overwrite=overwrite,
                                       expected_identity=identity)
        messagebox.showinfo("Export Excel", "Exportul a fost salvat.", parent=parent)
        return True
    except PermissionError:
        try:
            require_access()
        except Exception:
            return False
        messagebox.showerror("Export Excel", "Fișierul nu poate fi salvat. Verifică drepturile și dacă este deschis în Excel.", parent=parent)
    except (ImportError, inventory_export.ExcelDependencyError):
        try:
            require_access()
        except Exception:
            return False
        messagebox.showerror("Export Excel", "Lipsește biblioteca openpyxl.", parent=parent)
    except OSError:
        try:
            require_access()
        except Exception:
            return False
        messagebox.showerror("Export Excel", "Fișierul nu poate fi salvat. Verifică drepturile și dacă este deschis în Excel.", parent=parent)
    except Exception:
        try:
            require_access()
        except Exception:
            return False
        messagebox.showerror("Export Excel", "Exportul nu a putut fi finalizat.", parent=parent)
    return False
