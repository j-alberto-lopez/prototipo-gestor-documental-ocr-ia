from __future__ import annotations

import tkinter as tk
import os
from tkinter import messagebox

from app.config import configure_logging, ensure_directories
from app.database import Database
from app.gui import GestorDocumentalApp
from app.ocr import configure_tesseract


def main() -> None:
    ensure_directories()
    configure_logging()

    tesseract_ok, tesseract_message = configure_tesseract()

    db = Database()
    db.initialize()

    if os.environ.get("GESTOR_DOCUMENTAL_SMOKE") == "1":
        print("GESTOR DOCUMENTAL OCR inicializado correctamente.")
        if not tesseract_ok:
            print(tesseract_message)
        return

    root = tk.Tk()
    app = GestorDocumentalApp(root=root, database=db, tesseract_available=tesseract_ok)

    if not tesseract_ok:
        messagebox.showwarning("Tesseract no encontrado", tesseract_message)

    app.run()


if __name__ == "__main__":
    main()
