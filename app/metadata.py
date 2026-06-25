from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.utils import file_modified_at


def detect_metadata(text: str) -> dict[str, str | None]:
    return {
        "proyecto": _find_labeled_value(text, ("proyecto", "project")),
        "cliente": _find_labeled_value(text, ("cliente", "client")),
        "proveedor": _find_labeled_value(text, ("proveedor", "supplier", "vendor")),
        "numero_documento": _find_document_number(text),
        "fecha": _find_date(text),
    }


def build_metadata(path: Path, text: str) -> dict[str, Any]:
    stat = path.stat()
    detected = detect_metadata(text)
    return {
        "nombre_archivo": path.name,
        "ruta": str(path),
        "tipo": path.suffix.lower().lstrip("."),
        "tamano_bytes": stat.st_size,
        "fecha_modificacion": file_modified_at(path),
        **detected,
    }


def _find_labeled_value(text: str, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        pattern = rf"(?im)^\s*{re.escape(label)}\s*[:\-]\s*(.+?)\s*$"
        match = re.search(pattern, text)
        if match:
            value = match.group(1).strip()
            return value[:200] if value else None
    return None


def _find_document_number(text: str) -> str | None:
    patterns = (
        r"(?im)^\s*(?:n(?:o|um|ro)?\.?|numero|doc(?:umento)?(?:\s+no\.?)?)\s*[:\-]\s*([A-Z0-9][A-Z0-9._/\-]+)",
        r"(?i)\b(?:DOC|PLN|DWG|REP|INF)[-_]?[A-Z0-9]{3,}[-_/A-Z0-9]*\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return (match.group(1) if match.lastindex else match.group(0)).strip()[:100]
    return None


def _find_date(text: str) -> str | None:
    patterns = (
        r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
        r"\b\d{4}[/-]\d{1,2}[/-]\d{1,2}\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(0)
    return None
