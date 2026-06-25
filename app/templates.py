from __future__ import annotations

import io
import json
import logging
from pathlib import Path
from typing import Any

import fitz
from PIL import Image

from app.config import EXTRACTION_DIR
from app.database import Database
from app.ocr import image_to_text
from app.utils import find_supported_files, now_iso, safe_output_stem

logger = logging.getLogger(__name__)


def normalize_rect(x1: float, y1: float, x2: float, y2: float) -> tuple[float, float, float, float]:
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


class TemplateExtractionProcessor:
    def __init__(self, database: Database, tesseract_available: bool) -> None:
        self.database = database
        self.tesseract_available = tesseract_available

    def process_folder(
        self,
        template: dict[str, Any],
        folder: Path,
        progress_callback,
        log_callback,
    ) -> None:
        files = find_supported_files(folder)
        total = len(files)
        if total == 0:
            log_callback("No se encontraron documentos soportados.")
            progress_callback(0, 0, "Sin documentos")
            return

        for index, path in enumerate(files, start=1):
            progress_callback(index - 1, total, f"Aplicando plantilla a {path.name}")
            log_callback(f"Aplicando plantilla {template['nombre']} a {path}")
            try:
                self.process_file(template, path)
                log_callback(f"Extraccion completada: {path.name}")
            except Exception as exc:
                logger.error("Error aplicando plantilla a %s", path, exc_info=True)
                self._store_error(template, path, str(exc))
                log_callback(f"Error aplicando plantilla: {path.name} - {exc}")
            progress_callback(index, total, f"Procesado {index}/{total}")

        log_callback("Aplicacion de plantilla completada")

    def process_file(self, template: dict[str, Any], path: Path) -> dict[str, Any]:
        if not self.tesseract_available:
            raise RuntimeError("Tesseract no esta instalado o no se encontro en la ruta configurada.")

        if path.suffix.lower() == ".pdf":
            fields = self._extract_from_pdf(template, path)
        else:
            fields = self._extract_from_image(template, path)

        payload = {
            "plantilla": {
                "id": template["id"],
                "nombre": template["nombre"],
                "tipo_documento": template["tipo_documento"],
                "proveedor": template.get("proveedor"),
            },
            "documento": str(path),
            "campos": fields,
            "created_at": now_iso(),
        }
        json_path = self._write_result_json(template, path, payload)
        self.database.insert_extraction_result(
            {
                "plantilla_id": template["id"],
                "plantilla_nombre": template["nombre"],
                "documento_path": str(path),
                "documento_nombre": path.name,
                "tipo_documento": template["tipo_documento"],
                "proveedor": template.get("proveedor"),
                "valores": fields,
                "json_path": str(json_path),
                "status": "OK",
                "error_message": None,
                "created_at": payload["created_at"],
            }
        )
        return payload

    def _extract_from_pdf(self, template: dict[str, Any], path: Path) -> dict[str, str]:
        values: dict[str, str] = {}
        with fitz.open(path) as document:
            for field in template["campos"]:
                page_index = int(field["pagina"]) - 1
                if page_index < 0 or page_index >= document.page_count:
                    values[field["nombre_campo"]] = ""
                    continue
                page = document.load_page(page_index)
                x1, y1, x2, y2 = normalize_rect(field["x1"], field["y1"], field["x2"], field["y2"])
                rect = fitz.Rect(x1, y1, x2, y2) & page.rect
                if rect.is_empty:
                    values[field["nombre_campo"]] = ""
                    continue
                pixmap = page.get_pixmap(matrix=fitz.Matrix(3, 3), clip=rect, alpha=False)
                image_bytes = pixmap.tobytes("png")
                with Image.open(io.BytesIO(image_bytes)) as image:
                    values[field["nombre_campo"]] = image_to_text(image)
        return values

    def _extract_from_image(self, template: dict[str, Any], path: Path) -> dict[str, str]:
        values: dict[str, str] = {}
        with Image.open(path) as image:
            for field in template["campos"]:
                if int(field["pagina"]) != 1:
                    values[field["nombre_campo"]] = ""
                    continue
                x1, y1, x2, y2 = normalize_rect(field["x1"], field["y1"], field["x2"], field["y2"])
                crop_box = (
                    max(0, int(round(x1))),
                    max(0, int(round(y1))),
                    min(image.width, int(round(x2))),
                    min(image.height, int(round(y2))),
                )
                if crop_box[0] >= crop_box[2] or crop_box[1] >= crop_box[3]:
                    values[field["nombre_campo"]] = ""
                    continue
                values[field["nombre_campo"]] = image_to_text(image.crop(crop_box))
        return values

    def _write_result_json(self, template: dict[str, Any], path: Path, payload: dict[str, Any]) -> Path:
        stem = safe_output_stem(path)
        template_name = str(template["nombre"]).replace(" ", "_")
        json_path = EXTRACTION_DIR / f"{stem}_{template_name}.json"
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return json_path

    def _store_error(self, template: dict[str, Any], path: Path, error_message: str) -> None:
        try:
            self.database.insert_extraction_result(
                {
                    "plantilla_id": template["id"],
                    "plantilla_nombre": template["nombre"],
                    "documento_path": str(path),
                    "documento_nombre": path.name,
                    "tipo_documento": template["tipo_documento"],
                    "proveedor": template.get("proveedor"),
                    "valores": {},
                    "json_path": None,
                    "status": "ERROR",
                    "error_message": error_message,
                    "created_at": now_iso(),
                }
            )
        except Exception:
            logger.error("Error registrando fallo de extraccion: %s", path, exc_info=True)
