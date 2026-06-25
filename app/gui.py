from __future__ import annotations

import logging
import io
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import fitz
from PIL import Image, ImageTk

from app.database import Database
from app.ia_extractor import procesar_txt, ruta_json_ia
from app.ocr import image_to_text
from app.processor import DocumentProcessor
from app.templates import TemplateExtractionProcessor, normalize_rect
from app.utils import now_iso, open_with_default_app

logger = logging.getLogger(__name__)


class GestorDocumentalApp:
    FIELD_OPTIONS = (
        "proyecto",
        "titulo",
        "cliente",
        "proveedor",
        "fecha",
        "numero_documento",
        "numero_factura",
        "importe",
        "referencia",
        "descripcion",
        "otro",
    )

    def __init__(self, root: tk.Tk, database: Database, tesseract_available: bool) -> None:
        self.root = root
        self.database = database
        self.tesseract_available = tesseract_available
        self.processor = DocumentProcessor(database=database, tesseract_available=tesseract_available)
        self.template_processor = TemplateExtractionProcessor(database=database, tesseract_available=tesseract_available)
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.selected_document_id: int | None = None
        self.worker: threading.Thread | None = None
        self.current_document: dict[str, object] | None = None
        self.pdf_document: fitz.Document | None = None
        self.pdf_page_index = 0
        self.pdf_zoom = 1.2
        self.pdf_photo: ImageTk.PhotoImage | None = None
        self.selection_start: tuple[float, float] | None = None
        self.selection_rect_id: int | None = None
        self.current_selection: dict[str, object] | None = None
        self.template_fields: list[dict[str, object]] = []
        self.current_ia_json_path: Path | None = None

        self.root.title("GESTOR DOCUMENTAL OCR")
        self.root.geometry("1400x820")
        self.root.minsize(1100, 650)

        self._build_ui()
        self._load_results()
        self._poll_events()

    def run(self) -> None:
        self.root.mainloop()

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(3, weight=1)

        toolbar = ttk.Frame(self.root, padding=10)
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(8, weight=1)

        self.select_button = ttk.Button(toolbar, text="Seleccionar carpeta", command=self._select_folder)
        self.select_button.grid(row=0, column=0, padx=(0, 8))

        self.open_original_button = ttk.Button(toolbar, text="Abrir archivo original", command=self._open_original)
        self.open_original_button.grid(row=0, column=1, padx=(0, 8))

        self.open_txt_button = ttk.Button(toolbar, text="Abrir TXT generado", command=self._open_txt)
        self.open_txt_button.grid(row=0, column=2, padx=(0, 8))

        self.open_json_button = ttk.Button(toolbar, text="Abrir metadatos JSON", command=self._open_json)
        self.open_json_button.grid(row=0, column=3, padx=(0, 8))

        self.apply_template_button = ttk.Button(toolbar, text="Aplicar plantilla", command=self._show_apply_template_dialog)
        self.apply_template_button.grid(row=0, column=4, padx=(0, 8))

        self.extract_ia_button = ttk.Button(toolbar, text="Extraer con IA local", command=self._extract_ia_local)
        self.extract_ia_button.grid(row=0, column=5, padx=(0, 8))

        self.open_ia_json_button = ttk.Button(toolbar, text="Abrir JSON IA", command=self._open_ia_json)
        self.open_ia_json_button.grid(row=0, column=6, padx=(0, 8))

        self.delete_button = ttk.Button(toolbar, text="Eliminar documentos", command=self._delete_selected_documents)
        self.delete_button.grid(row=0, column=7, padx=(0, 8))

        self.status_label = ttk.Label(toolbar, text="Listo")
        self.status_label.grid(row=0, column=8, sticky="e")

        progress_frame = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        progress_frame.grid(row=1, column=0, sticky="ew")
        progress_frame.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(progress_frame, mode="determinate")
        self.progress.grid(row=0, column=0, sticky="ew")

        search_frame = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        search_frame.grid(row=2, column=0, sticky="ew")
        search_frame.columnconfigure(1, weight=1)
        ttk.Label(search_frame, text="Buscar").grid(row=0, column=0, padx=(0, 8))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var)
        self.search_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.search_entry.bind("<Return>", lambda _event: self._load_results())
        ttk.Button(search_frame, text="Buscar", command=self._load_results).grid(row=0, column=2)

        outer_pane = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        outer_pane.grid(row=3, column=0, sticky="nsew", padx=10, pady=(0, 10))

        work_pane = ttk.PanedWindow(outer_pane, orient=tk.HORIZONTAL)

        results_frame = ttk.LabelFrame(work_pane, text="Resultados", padding=6)
        results_frame.columnconfigure(0, weight=1)
        results_frame.rowconfigure(0, weight=1)
        columns = ("nombre", "proyecto", "tipo", "estado", "fecha", "ruta")
        self.table = ttk.Treeview(results_frame, columns=columns, show="headings", selectmode="extended")
        self.table.heading("nombre", text="Nombre")
        self.table.heading("proyecto", text="Proyecto")
        self.table.heading("tipo", text="Tipo")
        self.table.heading("estado", text="Estado")
        self.table.heading("fecha", text="Fecha")
        self.table.heading("ruta", text="Ruta")
        self.table.column("nombre", width=210, minwidth=150)
        self.table.column("proyecto", width=140, minwidth=90)
        self.table.column("tipo", width=60, minwidth=50, anchor="center")
        self.table.column("estado", width=80, minwidth=70, anchor="center")
        self.table.column("fecha", width=140, minwidth=120)
        self.table.column("ruta", width=340, minwidth=180)
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.bind("<<TreeviewSelect>>", self._on_select)

        scrollbar = ttk.Scrollbar(results_frame, orient=tk.VERTICAL, command=self.table.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scrollbar.set)

        right_notebook = ttk.Notebook(work_pane)

        detail_frame = ttk.Frame(right_notebook, padding=(6, 6, 0, 0))
        detail_frame.columnconfigure(0, weight=1)
        detail_frame.rowconfigure(0, weight=1)

        detail_pane = ttk.PanedWindow(detail_frame, orient=tk.VERTICAL)
        detail_pane.grid(row=0, column=0, sticky="nsew")

        text_frame = ttk.LabelFrame(detail_pane, text="Texto OCR", padding=6)
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)
        self.ocr_text = tk.Text(text_frame, wrap="word", state="disabled")
        self.ocr_text.grid(row=0, column=0, sticky="nsew")
        ocr_scrollbar = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=self.ocr_text.yview)
        ocr_scrollbar.grid(row=0, column=1, sticky="ns")
        self.ocr_text.configure(yscrollcommand=ocr_scrollbar.set)

        metadata_frame = ttk.LabelFrame(detail_pane, text="Metadatos estructurados", padding=6)
        metadata_frame.columnconfigure(0, weight=1)
        metadata_frame.rowconfigure(0, weight=1)
        self.metadata_text = tk.Text(metadata_frame, wrap="word", state="disabled")
        self.metadata_text.grid(row=0, column=0, sticky="nsew")
        metadata_y_scrollbar = ttk.Scrollbar(metadata_frame, orient=tk.VERTICAL, command=self.metadata_text.yview)
        metadata_y_scrollbar.grid(row=0, column=1, sticky="ns")
        self.metadata_text.configure(yscrollcommand=metadata_y_scrollbar.set)

        ia_frame = ttk.LabelFrame(detail_pane, text="Resultado IA", padding=6)
        ia_frame.columnconfigure(0, weight=1)
        ia_frame.rowconfigure(0, weight=1)
        self.ia_result_text = tk.Text(ia_frame, wrap="word", state="disabled", height=8)
        self.ia_result_text.grid(row=0, column=0, sticky="nsew")
        ia_y_scrollbar = ttk.Scrollbar(ia_frame, orient=tk.VERTICAL, command=self.ia_result_text.yview)
        ia_y_scrollbar.grid(row=0, column=1, sticky="ns")
        self.ia_result_text.configure(yscrollcommand=ia_y_scrollbar.set)

        detail_pane.add(text_frame, weight=1)
        detail_pane.add(metadata_frame, weight=1)
        detail_pane.add(ia_frame, weight=1)

        pdf_frame = ttk.Frame(right_notebook, padding=6)
        pdf_frame.columnconfigure(0, weight=1)
        pdf_frame.rowconfigure(1, weight=1)

        pdf_toolbar = ttk.Frame(pdf_frame)
        pdf_toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        pdf_toolbar.columnconfigure(4, weight=1)
        ttk.Button(pdf_toolbar, text="Anterior", command=self._previous_pdf_page).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(pdf_toolbar, text="Siguiente", command=self._next_pdf_page).grid(row=0, column=1, padx=(0, 6))
        ttk.Button(pdf_toolbar, text="-", width=3, command=self._zoom_pdf_out).grid(row=0, column=2, padx=(0, 6))
        ttk.Button(pdf_toolbar, text="+", width=3, command=self._zoom_pdf_in).grid(row=0, column=3, padx=(0, 6))
        self.pdf_status_label = ttk.Label(pdf_toolbar, text="Seleccione un PDF")
        self.pdf_status_label.grid(row=0, column=4, sticky="e")

        pdf_canvas_frame = ttk.Frame(pdf_frame)
        pdf_canvas_frame.grid(row=1, column=0, sticky="nsew")
        pdf_canvas_frame.columnconfigure(0, weight=1)
        pdf_canvas_frame.columnconfigure(2, weight=0)
        pdf_canvas_frame.rowconfigure(0, weight=1)
        self.pdf_canvas = tk.Canvas(pdf_canvas_frame, background="#f4f4f4", highlightthickness=0)
        self.pdf_canvas.grid(row=0, column=0, sticky="nsew")
        self.pdf_canvas.bind("<ButtonPress-1>", self._start_pdf_selection)
        self.pdf_canvas.bind("<B1-Motion>", self._drag_pdf_selection)
        self.pdf_canvas.bind("<ButtonRelease-1>", self._finish_pdf_selection)
        pdf_y_scrollbar = ttk.Scrollbar(pdf_canvas_frame, orient=tk.VERTICAL, command=self.pdf_canvas.yview)
        pdf_y_scrollbar.grid(row=0, column=1, sticky="ns")
        pdf_x_scrollbar = ttk.Scrollbar(pdf_canvas_frame, orient=tk.HORIZONTAL, command=self.pdf_canvas.xview)
        pdf_x_scrollbar.grid(row=1, column=0, sticky="ew")
        self.pdf_canvas.configure(yscrollcommand=pdf_y_scrollbar.set, xscrollcommand=pdf_x_scrollbar.set)

        template_frame = ttk.LabelFrame(pdf_canvas_frame, text="Plantilla", padding=8)
        template_frame.grid(row=0, column=2, rowspan=2, sticky="ns", padx=(8, 0))
        template_frame.columnconfigure(1, weight=1)

        ttk.Label(template_frame, text="Nombre").grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.template_name_var = tk.StringVar()
        ttk.Entry(template_frame, textvariable=self.template_name_var, width=28).grid(
            row=0, column=1, sticky="ew", pady=(0, 4)
        )

        ttk.Label(template_frame, text="Tipo").grid(row=1, column=0, sticky="w", pady=(0, 4))
        self.template_type_var = tk.StringVar()
        ttk.Entry(template_frame, textvariable=self.template_type_var).grid(row=1, column=1, sticky="ew", pady=(0, 4))

        ttk.Label(template_frame, text="Proveedor").grid(row=2, column=0, sticky="w", pady=(0, 4))
        self.template_provider_var = tk.StringVar()
        ttk.Entry(template_frame, textvariable=self.template_provider_var).grid(
            row=2, column=1, sticky="ew", pady=(0, 8)
        )

        ttk.Label(template_frame, text="Campo").grid(row=3, column=0, sticky="w", pady=(0, 4))
        self.field_name_var = tk.StringVar(value=self.FIELD_OPTIONS[0])
        self.field_combobox = ttk.Combobox(
            template_frame,
            textvariable=self.field_name_var,
            values=self.FIELD_OPTIONS,
            state="readonly",
        )
        self.field_combobox.grid(row=3, column=1, sticky="ew", pady=(0, 4))
        self.field_combobox.bind("<<ComboboxSelected>>", self._on_field_option_changed)

        ttk.Label(template_frame, text="Personalizado").grid(row=4, column=0, sticky="w", pady=(0, 4))
        self.custom_field_name_var = tk.StringVar()
        self.custom_field_entry = ttk.Entry(template_frame, textvariable=self.custom_field_name_var, state="disabled")
        self.custom_field_entry.grid(row=4, column=1, sticky="ew", pady=(0, 4))

        self.selection_info_var = tk.StringVar(value="Seleccione una zona en el PDF")
        ttk.Label(template_frame, textvariable=self.selection_info_var, wraplength=240).grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=(0, 8)
        )

        ttk.Button(template_frame, text="Anadir campo", command=self._add_template_field).grid(
            row=6, column=0, columnspan=2, sticky="ew", pady=(0, 8)
        )

        self.template_fields_table = ttk.Treeview(
            template_frame,
            columns=("campo", "pagina", "ejemplo"),
            show="headings",
            height=8,
            selectmode="browse",
        )
        self.template_fields_table.heading("campo", text="Campo")
        self.template_fields_table.heading("pagina", text="Pag.")
        self.template_fields_table.heading("ejemplo", text="Ejemplo")
        self.template_fields_table.column("campo", width=90, minwidth=70)
        self.template_fields_table.column("pagina", width=45, minwidth=40, anchor="center")
        self.template_fields_table.column("ejemplo", width=120, minwidth=80)
        self.template_fields_table.grid(row=7, column=0, columnspan=2, sticky="nsew", pady=(0, 8))

        ttk.Button(template_frame, text="Quitar campo", command=self._remove_template_field).grid(
            row=8, column=0, sticky="ew", padx=(0, 4)
        )
        ttk.Button(template_frame, text="Guardar plantilla", command=self._save_template).grid(
            row=8, column=1, sticky="ew"
        )

        right_notebook.add(detail_frame, text="Texto y metadatos")
        right_notebook.add(pdf_frame, text="Vista PDF")

        log_frame = ttk.LabelFrame(outer_pane, text="Registro", padding=6)
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=8, wrap="word", state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scrollbar = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        log_scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scrollbar.set)

        work_pane.add(results_frame, weight=1)
        work_pane.add(right_notebook, weight=1)
        outer_pane.add(work_pane, weight=5)
        outer_pane.add(log_frame, weight=1)

    def _select_folder(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Procesamiento activo", "Ya hay un procesamiento en curso.")
            return

        folder = filedialog.askdirectory(title="Seleccionar carpeta")
        if not folder:
            return

        self.select_button.configure(state="disabled")
        self.progress.configure(value=0, maximum=100)
        self._append_log(f"Procesando carpeta: {folder}")

        self.worker = threading.Thread(target=self._process_folder_worker, args=(Path(folder),), daemon=True)
        self.worker.start()

    def _process_folder_worker(self, folder: Path) -> None:
        try:
            self.processor.process_folder(
                folder=folder,
                progress_callback=lambda current, total, status: self.events.put(("progress", (current, total, status))),
                log_callback=lambda message: self.events.put(("log", message)),
            )
            self.events.put(("done", None))
        except Exception as exc:
            logger.error("Error no controlado en el procesamiento", exc_info=True)
            self.events.put(("error", str(exc)))

    def _poll_events(self) -> None:
        try:
            while True:
                event_type, payload = self.events.get_nowait()
                if event_type == "progress":
                    current, total, status = payload  # type: ignore[misc]
                    self._update_progress(int(current), int(total), str(status))
                elif event_type == "log":
                    self._append_log(str(payload))
                elif event_type == "done":
                    self.select_button.configure(state="normal")
                    self.apply_template_button.configure(state="normal")
                    self.extract_ia_button.configure(state="normal")
                    self.status_label.configure(text="OCR completado")
                    self._load_results()
                elif event_type == "ia_done":
                    self.select_button.configure(state="normal")
                    self.apply_template_button.configure(state="normal")
                    self.extract_ia_button.configure(state="normal")
                    json_path = Path(str(payload))
                    self.status_label.configure(text="Extraccion IA completada")
                    self._load_ia_result(json_path)
                    messagebox.showinfo("Extraccion IA completada", f"JSON IA generado:\n{json_path}")
                elif event_type == "ia_error":
                    self.select_button.configure(state="normal")
                    self.apply_template_button.configure(state="normal")
                    self.extract_ia_button.configure(state="normal")
                    self.status_label.configure(text="Error en extraccion IA")
                    self._append_log(f"Error en extraccion IA: {payload}")
                    messagebox.showerror(
                        "Error en extraccion IA",
                        f"No se pudo completar la extraccion IA local.\n\n{payload}",
                    )
                elif event_type == "error":
                    self.select_button.configure(state="normal")
                    self.apply_template_button.configure(state="normal")
                    self.extract_ia_button.configure(state="normal")
                    self.status_label.configure(text="Error detectado")
                    self._append_log(f"Error detectado: {payload}")
                    messagebox.showerror("Error", str(payload))
        except queue.Empty:
            pass
        self.root.after(150, self._poll_events)

    def _update_progress(self, current: int, total: int, status: str) -> None:
        if total > 0:
            self.progress.configure(maximum=total, value=current)
        else:
            self.progress.configure(maximum=100, value=0)
        self.status_label.configure(text=status)

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _load_results(self) -> None:
        query = self.search_var.get().strip() if hasattr(self, "search_var") else ""
        try:
            rows = self.database.search(query)
        except Exception as exc:
            messagebox.showerror("Error SQLite", str(exc))
            return

        self.table.delete(*self.table.get_children())
        self.selected_document_id = None
        self._clear_previews()
        for row in rows:
            metadata = self._read_metadata(row["json_path"])
            self.table.insert(
                "",
                "end",
                iid=str(row["id"]),
                values=(
                    row["filename"],
                    self._display_value(metadata.get("proyecto") if metadata else None),
                    row["extension"],
                    row["status"],
                    row["modified_at"],
                    row["original_path"],
                ),
            )

    def _on_select(self, _event: tk.Event) -> None:
        selection = self.table.selection()
        self.selected_document_id = int(selection[0]) if selection else None
        self._refresh_previews()

    def _selected_document_ids(self) -> list[int]:
        ids: list[int] = []
        for item_id in self.table.selection():
            try:
                ids.append(int(item_id))
            except ValueError:
                continue
        return ids

    def _delete_selected_documents(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Procesamiento activo", "Espere a que termine el procesamiento actual.")
            return

        document_ids = self._selected_document_ids()
        if not document_ids:
            messagebox.showinfo("Seleccion requerida", "Seleccione uno o varios documentos en la tabla.")
            return

        count = len(document_ids)
        message = (
            f"Se eliminaran {count} documento{'s' if count != 1 else ''} del gestor.\n\n"
            "Tambien se borraran los TXT y JSON generados por la aplicacion.\n"
            "Los archivos originales no se eliminaran.\n\n"
            "Desea continuar?"
        )
        if not messagebox.askyesno("Eliminar documentos", message):
            return

        try:
            rows = self.database.get_by_ids(document_ids)
            removed_files, file_errors = self._delete_generated_files(rows)
            deleted_rows = self.database.delete_documents(document_ids)
        except Exception as exc:
            logger.error("Error eliminando documentos", exc_info=True)
            messagebox.showerror("Error", str(exc))
            return

        self._append_log(
            f"Documentos eliminados: {deleted_rows}. Archivos generados borrados: {removed_files}."
        )
        for error in file_errors:
            self._append_log(error)
        self.status_label.configure(text=f"Eliminados {deleted_rows} documentos")
        self._load_results()
        if file_errors:
            messagebox.showwarning(
                "Eliminacion parcial",
                "Los documentos se eliminaron del gestor, pero algun archivo generado no se pudo borrar. "
                "Revise el registro.",
            )

    def _delete_generated_files(self, rows: list[object]) -> tuple[int, list[str]]:
        removed_files = 0
        errors: list[str] = []
        paths: set[Path] = set()
        for row in rows:
            for field in ("txt_path", "json_path"):
                path_value = row[field]  # type: ignore[index]
                if path_value:
                    paths.add(Path(path_value))

        for path in paths:
            try:
                if path.exists() and path.is_file():
                    path.unlink()
                    removed_files += 1
            except OSError as exc:
                errors.append(f"No se pudo borrar el archivo generado {path}: {exc}")
        return removed_files, errors

    def _open_original(self) -> None:
        self._open_selected_path("original_path", "No se pudo abrir el archivo original.")

    def _open_txt(self) -> None:
        self._open_selected_path("txt_path", "No hay TXT generado para este documento.")

    def _open_json(self) -> None:
        self._open_selected_path("json_path", "No hay metadatos JSON generados para este documento.")

    def _extract_ia_local(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Procesamiento activo", "Ya hay un procesamiento en curso.")
            return

        row = self._get_selected_document_row()
        if row is None:
            return

        txt_path_value = row["txt_path"]
        if not txt_path_value:
            messagebox.showwarning("TXT no disponible", "No hay TXT generado para este documento.")
            return

        txt_path = Path(txt_path_value)
        if not txt_path.exists():
            messagebox.showwarning("TXT no encontrado", f"No existe el TXT generado:\n{txt_path}")
            return

        self.select_button.configure(state="disabled")
        self.apply_template_button.configure(state="disabled")
        self.extract_ia_button.configure(state="disabled")
        self.status_label.configure(text="Extrayendo con IA local...")
        self._append_log(f"Extrayendo con IA local: {txt_path}")
        self.worker = threading.Thread(target=self._extract_ia_worker, args=(txt_path,), daemon=True)
        self.worker.start()

    def _extract_ia_worker(self, txt_path: Path) -> None:
        try:
            json_path = procesar_txt(txt_path)
            self.events.put(("ia_done", str(json_path)))
        except FileNotFoundError as exc:
            self.events.put(("ia_error", str(exc)))
        except Exception as exc:
            logger.error("Error ejecutando la extraccion IA local", exc_info=True)
            self.events.put(("ia_error", f"Ollama no respondio o devolvio un error: {exc}"))

    def _open_ia_json(self) -> None:
        row = self._get_selected_document_row()
        if row is None:
            return

        txt_path_value = row["txt_path"]
        if not txt_path_value:
            messagebox.showwarning("JSON IA no disponible", "No hay TXT generado para este documento.")
            return

        json_path = ruta_json_ia(txt_path_value)
        if not json_path.exists():
            messagebox.showwarning("JSON IA no encontrado", f"No existe el JSON IA:\n{json_path}")
            return

        open_with_default_app(json_path)

    def _get_selected_document_row(self):
        if self.selected_document_id is None:
            messagebox.showinfo("Seleccion requerida", "Seleccione un documento en la tabla.")
            return None
        try:
            row = self.database.get_by_id(self.selected_document_id)
        except Exception as exc:
            logger.error("Error obteniendo documento seleccionado", exc_info=True)
            messagebox.showerror("Error SQLite", str(exc))
            return None
        if row is None:
            messagebox.showwarning("Documento no encontrado", "El documento seleccionado ya no existe.")
            return None
        return row

    def _refresh_previews(self) -> None:
        if self.selected_document_id is None:
            self._clear_previews()
            return

        try:
            row = self.database.get_by_id(self.selected_document_id)
            if row is None:
                self._clear_previews()
                return
            self.current_document = dict(row)
            self._load_preview_file(self.ocr_text, row["txt_path"], "No hay TXT generado para este documento.")
            self._load_metadata_preview(row["json_path"])
            self._load_existing_ia_result(row["txt_path"])
            self._load_pdf_preview(row["original_path"])
        except Exception as exc:
            logger.error("Error cargando vista previa del documento", exc_info=True)
            self._set_text(self.ocr_text, "")
            self._set_text(self.metadata_text, f"Error cargando la vista previa: {exc}")
            self._set_text(self.ia_result_text, "")
            self._clear_pdf_preview()

    def _clear_previews(self) -> None:
        self.current_document = None
        self.current_ia_json_path = None
        self._set_text(self.ocr_text, "")
        self._set_text(self.metadata_text, "")
        self._set_text(self.ia_result_text, "")
        self._clear_pdf_preview()

    def _load_preview_file(self, widget: tk.Text, path_value: str | None, empty_message: str) -> None:
        if not path_value:
            self._set_text(widget, empty_message)
            return

        path = Path(path_value)
        if not path.exists():
            self._set_text(widget, f"Archivo no encontrado:\n{path}")
            return

        try:
            self._set_text(widget, path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            self._set_text(widget, path.read_text(encoding="latin-1", errors="replace"))

    def _set_text(self, widget: tk.Text, content: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="disabled")

    def _load_metadata_preview(self, path_value: str | None) -> None:
        if not path_value:
            self._set_text(self.metadata_text, "No hay metadatos JSON generados para este documento.")
            return

        metadata = self._read_metadata(path_value)
        if metadata is None:
            self._load_preview_file(
                self.metadata_text,
                path_value,
                "No hay metadatos JSON generados para este documento.",
            )
            return

        readable_lines = [
            "Ficha de metadatos",
            "",
            f"Archivo: {self._display_value(metadata.get('nombre_archivo'))}",
            f"Proyecto: {self._display_value(metadata.get('proyecto'))}",
            f"Cliente: {self._display_value(metadata.get('cliente'))}",
            f"Proveedor: {self._display_value(metadata.get('proveedor'))}",
            f"Numero de documento: {self._display_value(metadata.get('numero_documento'))}",
            f"Fecha del documento: {self._display_value(metadata.get('fecha'))}",
            f"Tipo: {self._display_value(metadata.get('tipo'))}",
            f"Tamano: {self._format_size(metadata.get('tamano_bytes'))}",
            f"Modificado: {self._display_value(metadata.get('fecha_modificacion'))}",
            f"Ruta: {self._display_value(metadata.get('ruta'))}",
            "",
            "JSON bruto",
            "",
            json.dumps(metadata, ensure_ascii=False, indent=2),
        ]
        self._set_text(self.metadata_text, "\n".join(readable_lines))

    def _load_existing_ia_result(self, txt_path_value: str | None) -> None:
        self.current_ia_json_path = None
        if not txt_path_value:
            self._set_text(self.ia_result_text, "")
            return

        json_path = ruta_json_ia(txt_path_value)
        if json_path.exists():
            self._load_ia_result(json_path)
        else:
            self._set_text(self.ia_result_text, "")

    def _load_ia_result(self, json_path: Path) -> None:
        self.current_ia_json_path = json_path
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._set_text(self.ia_result_text, f"No se pudo leer el JSON IA:\n{json_path}\n\n{exc}")
            return

        if not isinstance(data, dict):
            self._set_text(self.ia_result_text, f"El JSON IA no contiene un objeto valido:\n{json_path}")
            return

        fields = (
            "proyecto",
            "cliente",
            "proveedor",
            "fecha",
            "numero_documento",
            "tipo_documento",
            "descripcion",
        )
        readable_lines = ["Resultado IA", ""]
        readable_lines.extend(f"{field}: {self._display_ia_value(data.get(field))}" for field in fields)
        readable_lines.extend(("", f"archivo JSON generado: {json_path}"))
        self._set_text(self.ia_result_text, "\n".join(readable_lines))

    def _display_ia_value(self, value: object) -> str:
        if value is None:
            return ""
        return str(value)

    def _read_metadata(self, path_value: str | None) -> dict[str, object] | None:
        if not path_value:
            return None
        path = Path(path_value)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _display_value(self, value: object) -> str:
        if value is None or value == "":
            return "-"
        return str(value)

    def _format_size(self, value: object) -> str:
        try:
            size = int(value)
        except (TypeError, ValueError):
            return "-"
        units = ("bytes", "KB", "MB", "GB")
        amount = float(size)
        unit_index = 0
        while amount >= 1024 and unit_index < len(units) - 1:
            amount /= 1024
            unit_index += 1
        if unit_index == 0:
            return f"{size} bytes"
        return f"{amount:.1f} {units[unit_index]}"

    def _load_pdf_preview(self, path_value: str | None) -> None:
        self._close_pdf_document()
        if not path_value:
            self._show_pdf_message("No hay archivo seleccionado.")
            return

        path = Path(path_value)
        if path.suffix.lower() != ".pdf":
            self._show_pdf_message("La vista PDF solo esta disponible para documentos PDF.")
            return
        if not path.exists():
            self._show_pdf_message(f"Archivo no encontrado:\n{path}")
            return

        try:
            self.pdf_document = fitz.open(path)
            self.pdf_page_index = 0
            self._render_pdf_page()
        except Exception as exc:
            logger.error("Error cargando PDF", exc_info=True)
            self._show_pdf_message(f"No se pudo cargar el PDF:\n{exc}")

    def _render_pdf_page(self) -> None:
        if self.pdf_document is None or self.pdf_document.page_count == 0:
            self._show_pdf_message("PDF sin paginas.")
            return

        self.pdf_page_index = max(0, min(self.pdf_page_index, self.pdf_document.page_count - 1))
        page = self.pdf_document.load_page(self.pdf_page_index)
        pixmap = page.get_pixmap(matrix=fitz.Matrix(self.pdf_zoom, self.pdf_zoom), alpha=False)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        self.pdf_photo = ImageTk.PhotoImage(image)
        self.pdf_canvas.delete("all")
        self.selection_rect_id = None
        self.pdf_canvas.create_image(0, 0, anchor="nw", image=self.pdf_photo)
        self._draw_template_fields()
        self.pdf_canvas.configure(scrollregion=(0, 0, pixmap.width, pixmap.height))
        self.pdf_status_label.configure(
            text=f"Pagina {self.pdf_page_index + 1} de {self.pdf_document.page_count} - zoom {self.pdf_zoom:.1f}x"
        )

    def _start_pdf_selection(self, event: tk.Event) -> None:
        if self.pdf_document is None:
            return
        x = self.pdf_canvas.canvasx(event.x)
        y = self.pdf_canvas.canvasy(event.y)
        self.selection_start = (x, y)
        if self.selection_rect_id is not None:
            self.pdf_canvas.delete(self.selection_rect_id)
        self.selection_rect_id = self.pdf_canvas.create_rectangle(x, y, x, y, outline="#d62728", width=2, dash=(4, 2))

    def _drag_pdf_selection(self, event: tk.Event) -> None:
        if self.selection_start is None or self.selection_rect_id is None:
            return
        x = self.pdf_canvas.canvasx(event.x)
        y = self.pdf_canvas.canvasy(event.y)
        self.pdf_canvas.coords(self.selection_rect_id, self.selection_start[0], self.selection_start[1], x, y)

    def _finish_pdf_selection(self, event: tk.Event) -> None:
        if self.pdf_document is None or self.selection_start is None:
            return
        x1_canvas, y1_canvas = self.selection_start
        x2_canvas = self.pdf_canvas.canvasx(event.x)
        y2_canvas = self.pdf_canvas.canvasy(event.y)
        x1, y1, x2, y2 = normalize_rect(
            x1_canvas / self.pdf_zoom,
            y1_canvas / self.pdf_zoom,
            x2_canvas / self.pdf_zoom,
            y2_canvas / self.pdf_zoom,
        )
        if abs(x2 - x1) < 3 or abs(y2 - y1) < 3:
            self.current_selection = None
            self.selection_info_var.set("Seleccione una zona mas grande")
            return
        page = self.pdf_document.load_page(self.pdf_page_index)
        rect = fitz.Rect(x1, y1, x2, y2) & page.rect
        example_text = page.get_text("text", clip=rect).strip()
        if not example_text and self.tesseract_available:
            pixmap = page.get_pixmap(matrix=fitz.Matrix(3, 3), clip=rect, alpha=False)
            image_bytes = pixmap.tobytes("png")
            with Image.open(io.BytesIO(image_bytes)) as image:
                example_text = image_to_text(image)
        self.current_selection = {
            "pagina": self.pdf_page_index + 1,
            "x1": float(rect.x0),
            "y1": float(rect.y0),
            "x2": float(rect.x1),
            "y2": float(rect.y1),
            "texto_ejemplo": example_text,
        }
        preview = example_text.replace("\n", " ")[:80] or "sin texto detectado"
        self.selection_info_var.set(f"Zona pagina {self.pdf_page_index + 1}: {preview}")

    def _on_field_option_changed(self, _event: tk.Event | None = None) -> None:
        if self.field_name_var.get() == "otro":
            self.custom_field_entry.configure(state="normal")
            self.custom_field_entry.focus_set()
        else:
            self.custom_field_name_var.set("")
            self.custom_field_entry.configure(state="disabled")

    def _get_selected_field_name(self) -> str:
        if self.field_name_var.get() == "otro":
            return self.custom_field_name_var.get().strip()
        return self.field_name_var.get().strip()

    def _add_template_field(self) -> None:
        field_name = self._get_selected_field_name()
        if not field_name:
            messagebox.showwarning("Campo requerido", "Indique el nombre del campo.")
            return
        if self.current_selection is None:
            messagebox.showwarning("Zona requerida", "Seleccione una zona en el PDF.")
            return
        field = {"nombre_campo": field_name, **self.current_selection}
        self.template_fields.append(field)
        if self.selection_rect_id is not None:
            self.pdf_canvas.delete(self.selection_rect_id)
            self.selection_rect_id = None
        self.field_name_var.set(self.FIELD_OPTIONS[0])
        self.custom_field_name_var.set("")
        self.custom_field_entry.configure(state="disabled")
        self.current_selection = None
        self.selection_info_var.set("Seleccione otra zona en el PDF")
        self._refresh_template_fields_table()
        self._draw_template_fields()

    def _remove_template_field(self) -> None:
        selection = self.template_fields_table.selection()
        if not selection:
            return
        index = int(selection[0])
        if 0 <= index < len(self.template_fields):
            del self.template_fields[index]
            self._refresh_template_fields_table()
            self._render_pdf_page()

    def _refresh_template_fields_table(self) -> None:
        self.template_fields_table.delete(*self.template_fields_table.get_children())
        for index, field in enumerate(self.template_fields):
            example = str(field.get("texto_ejemplo") or "").replace("\n", " ")[:80]
            self.template_fields_table.insert(
                "",
                "end",
                iid=str(index),
                values=(field["nombre_campo"], field["pagina"], example),
            )

    def _draw_template_fields(self) -> None:
        if self.pdf_document is None:
            return
        for field in self.template_fields:
            if int(field["pagina"]) != self.pdf_page_index + 1:
                continue
            x1 = float(field["x1"]) * self.pdf_zoom
            y1 = float(field["y1"]) * self.pdf_zoom
            x2 = float(field["x2"]) * self.pdf_zoom
            y2 = float(field["y2"]) * self.pdf_zoom
            self.pdf_canvas.create_rectangle(x1, y1, x2, y2, outline="#1f77b4", width=2)
            self.pdf_canvas.create_text(
                x1 + 4,
                y1 + 4,
                anchor="nw",
                text=str(field["nombre_campo"]),
                fill="#1f77b4",
            )

    def _save_template(self) -> None:
        name = self.template_name_var.get().strip()
        document_type = self.template_type_var.get().strip()
        provider = self.template_provider_var.get().strip()
        if not name:
            messagebox.showwarning("Nombre requerido", "Indique el nombre de la plantilla.")
            return
        if not document_type:
            messagebox.showwarning("Tipo requerido", "Indique el tipo de documento.")
            return
        if not self.template_fields:
            messagebox.showwarning("Campos requeridos", "Anada al menos un campo a la plantilla.")
            return

        timestamp = now_iso()
        template = {
            "nombre": name,
            "tipo_documento": document_type,
            "proveedor": provider or None,
            "campos": self.template_fields,
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        try:
            template_id = self.database.upsert_template(template)
        except Exception as exc:
            logger.error("Error guardando plantilla", exc_info=True)
            messagebox.showerror("Error SQLite", str(exc))
            return
        messagebox.showinfo("Plantilla guardada", f"Plantilla guardada con id {template_id}.")

    def _show_apply_template_dialog(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Procesamiento activo", "Ya hay un procesamiento en curso.")
            return
        try:
            templates = self.database.list_templates()
        except Exception as exc:
            messagebox.showerror("Error SQLite", str(exc))
            return
        if not templates:
            messagebox.showinfo("Sin plantillas", "No hay plantillas guardadas.")
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Aplicar plantilla")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.columnconfigure(1, weight=1)

        ttk.Label(dialog, text="Plantilla").grid(row=0, column=0, sticky="w", padx=10, pady=(10, 6))
        template_by_name = {
            f"{row['nombre']} ({row['total_campos']} campos)": int(row["id"]) for row in templates
        }
        selected_template = tk.StringVar(value=next(iter(template_by_name)))
        ttk.Combobox(dialog, textvariable=selected_template, values=list(template_by_name), state="readonly").grid(
            row=0, column=1, sticky="ew", padx=(0, 10), pady=(10, 6)
        )

        ttk.Label(dialog, text="Carpeta").grid(row=1, column=0, sticky="w", padx=10, pady=6)
        folder_var = tk.StringVar()
        ttk.Entry(dialog, textvariable=folder_var).grid(row=1, column=1, sticky="ew", padx=(0, 6), pady=6)

        def choose_folder() -> None:
            folder = filedialog.askdirectory(title="Seleccionar carpeta de documentos", parent=dialog)
            if folder:
                folder_var.set(folder)

        ttk.Button(dialog, text="...", width=4, command=choose_folder).grid(row=1, column=2, padx=(0, 10), pady=6)

        def apply_selected() -> None:
            folder = Path(folder_var.get().strip())
            if not folder.exists() or not folder.is_dir():
                messagebox.showwarning("Carpeta requerida", "Seleccione una carpeta valida.", parent=dialog)
                return
            template_id = template_by_name[selected_template.get()]
            template = self.database.get_template(template_id)
            if template is None:
                messagebox.showerror("Plantilla no encontrada", "La plantilla seleccionada ya no existe.", parent=dialog)
                return
            dialog.destroy()
            self._start_template_processing(template, folder)

        ttk.Button(dialog, text="Cancelar", command=dialog.destroy).grid(row=2, column=1, sticky="e", padx=6, pady=10)
        ttk.Button(dialog, text="Aplicar", command=apply_selected).grid(row=2, column=2, sticky="e", padx=(0, 10), pady=10)

    def _start_template_processing(self, template: dict[str, object], folder: Path) -> None:
        self.select_button.configure(state="disabled")
        self.apply_template_button.configure(state="disabled")
        self.progress.configure(value=0, maximum=100)
        self._append_log(f"Aplicando plantilla {template['nombre']} a carpeta: {folder}")
        self.worker = threading.Thread(
            target=self._process_template_folder_worker,
            args=(template, folder),
            daemon=True,
        )
        self.worker.start()

    def _process_template_folder_worker(self, template: dict[str, object], folder: Path) -> None:
        try:
            self.template_processor.process_folder(
                template=template,
                folder=folder,
                progress_callback=lambda current, total, status: self.events.put(("progress", (current, total, status))),
                log_callback=lambda message: self.events.put(("log", message)),
            )
            self.events.put(("done", None))
        except Exception as exc:
            logger.error("Error no controlado aplicando plantilla", exc_info=True)
            self.events.put(("error", str(exc)))

    def _show_pdf_message(self, message: str) -> None:
        self.pdf_canvas.delete("all")
        self.pdf_canvas.configure(scrollregion=(0, 0, 0, 0))
        self.pdf_photo = None
        self.pdf_status_label.configure(text=message.splitlines()[0] if message else "")
        self.pdf_canvas.create_text(20, 20, anchor="nw", text=message, fill="#333333", width=520)

    def _clear_pdf_preview(self) -> None:
        self._close_pdf_document()
        self._show_pdf_message("Seleccione un PDF")

    def _close_pdf_document(self) -> None:
        if self.pdf_document is not None:
            self.pdf_document.close()
        self.pdf_document = None
        self.pdf_photo = None

    def _previous_pdf_page(self) -> None:
        if self.pdf_document is None:
            return
        self.pdf_page_index -= 1
        self._render_pdf_page()

    def _next_pdf_page(self) -> None:
        if self.pdf_document is None:
            return
        self.pdf_page_index += 1
        self._render_pdf_page()

    def _zoom_pdf_in(self) -> None:
        if self.pdf_document is None:
            return
        self.pdf_zoom = min(self.pdf_zoom + 0.2, 3.0)
        self._render_pdf_page()

    def _zoom_pdf_out(self) -> None:
        if self.pdf_document is None:
            return
        self.pdf_zoom = max(self.pdf_zoom - 0.2, 0.5)
        self._render_pdf_page()

    def _open_selected_path(self, field: str, error_message: str) -> None:
        if self.selected_document_id is None:
            messagebox.showinfo("Seleccion requerida", "Seleccione un documento en la tabla.")
            return
        try:
            row = self.database.get_by_id(self.selected_document_id)
            if row is None or not row[field]:
                messagebox.showwarning("Archivo no disponible", error_message)
                return
            path = Path(row[field])
            if not path.exists():
                messagebox.showwarning("Archivo no encontrado", str(path))
                return
            open_with_default_app(path)
        except Exception as exc:
            logger.error("Error abriendo archivo", exc_info=True)
            messagebox.showerror("Error", str(exc))
