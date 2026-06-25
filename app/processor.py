from __future__ import annotations

import io
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import fitz
from PIL import Image

from app.config import METADATA_DIR, TEXT_DIR
from app.database import Database
from app.metadata import build_metadata
from app.ocr import image_file_to_text, image_to_text
from app.utils import file_modified_at, find_supported_files, now_iso, safe_output_stem

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, str], None]
LogCallback = Callable[[str], None]


class DocumentProcessor:
    def __init__(self, database: Database, tesseract_available: bool) -> None:
        self.database = database
        self.tesseract_available = tesseract_available

    def process_folder(
        self,
        folder: Path,
        progress_callback: ProgressCallback,
        log_callback: LogCallback,
    ) -> None:
        files = find_supported_files(folder)
        total = len(files)
        if total == 0:
            log_callback("No se encontraron documentos soportados.")
            progress_callback(0, 0, "Sin documentos")
            return

        for index, path in enumerate(files, start=1):
            progress_callback(index - 1, total, f"Procesando {path.name}")
            log_callback(f"Procesando... {path}")
            try:
                self.process_file(path)
                log_callback(f"Documento procesado: {path.name}")
            except Exception as exc:
                logger.error("Error detectado procesando %s", path, exc_info=True)
                self._store_error(path, str(exc))
                log_callback(f"Error detectado: {path.name} - {exc}")
            progress_callback(index, total, f"Procesado {index}/{total}")

        log_callback("OCR completado")

    def process_file(self, path: Path) -> None:
        extension = path.suffix.lower()
        if extension == ".pdf":
            text = self._process_pdf(path)
        else:
            self._require_tesseract()
            text = image_file_to_text(path)

        txt_path, json_path = self._write_outputs(path, text)
        metadata = build_metadata(path, text)
        json_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

        stat = path.stat()
        self.database.insert_document(
            {
                "filename": path.name,
                "original_path": str(path),
                "extension": extension.lstrip("."),
                "size_bytes": stat.st_size,
                "modified_at": file_modified_at(path),
                "extracted_text": text,
                "txt_path": str(txt_path),
                "json_path": str(json_path),
                "status": "OK",
                "error_message": None,
                "created_at": now_iso(),
            }
        )

    def _process_pdf(self, path: Path) -> str:
        try:
            with fitz.open(path) as document:
                extracted = "\n".join(page.get_text("text") for page in document).strip()
                if extracted:
                    return extracted

                self._require_tesseract()
                page_texts: list[str] = []
                for page in document:
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    image_bytes = pixmap.tobytes("png")
                    with Image.open(io.BytesIO(image_bytes)) as image:
                        page_texts.append(image_to_text(image))
                return "\n\n".join(page_texts).strip()
        except RuntimeError as exc:
            logger.error("PDF corrupto o ilegible: %s", path, exc_info=True)
            raise ValueError(f"PDF corrupto o ilegible: {exc}") from exc

    def _write_outputs(self, path: Path, text: str) -> tuple[Path, Path]:
        stem = safe_output_stem(path)
        txt_path = TEXT_DIR / f"{stem}.txt"
        json_path = METADATA_DIR / f"{stem}.json"
        txt_path.write_text(text, encoding="utf-8")
        return txt_path, json_path

    def _store_error(self, path: Path, error_message: str) -> None:
        try:
            stat = path.stat()
            self.database.insert_document(
                {
                    "filename": path.name,
                    "original_path": str(path),
                    "extension": path.suffix.lower().lstrip("."),
                    "size_bytes": stat.st_size,
                    "modified_at": file_modified_at(path),
                    "extracted_text": "",
                    "txt_path": None,
                    "json_path": None,
                    "status": "ERROR",
                    "error_message": error_message,
                    "created_at": now_iso(),
                }
            )
        except Exception:
            logger.error("Error SQLite registrando fallo del documento: %s", path, exc_info=True)

    def _require_tesseract(self) -> None:
        if not self.tesseract_available:
            raise RuntimeError("Tesseract no esta instalado o no se encontro en la ruta configurada.")
