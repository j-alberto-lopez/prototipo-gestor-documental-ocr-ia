from __future__ import annotations

import logging
from pathlib import Path

import pytesseract
from PIL import Image

from app.config import OCR_LANGUAGE, TESSERACT_EXE

logger = logging.getLogger(__name__)


def configure_tesseract() -> tuple[bool, str]:
    if TESSERACT_EXE.exists():
        pytesseract.pytesseract.tesseract_cmd = str(TESSERACT_EXE)
        return True, f"Tesseract configurado en {TESSERACT_EXE}"
    return (
        False,
        "Tesseract no esta instalado en C:\\Program Files\\Tesseract-OCR\\tesseract.exe. "
        "Instale Tesseract o revise la ruta antes de procesar documentos con OCR.",
    )


def image_to_text(image: Image.Image) -> str:
    try:
        return pytesseract.image_to_string(image, lang=OCR_LANGUAGE).strip()
    except pytesseract.TesseractError as exc:
        # Si faltan paquetes de idioma, se reintenta con el idioma por defecto.
        logger.error("OCR fallido con idioma %s: %s", OCR_LANGUAGE, exc, exc_info=True)
        return pytesseract.image_to_string(image).strip()


def image_file_to_text(path: Path) -> str:
    try:
        with Image.open(path) as image:
            return image_to_text(image)
    except Exception:
        logger.error("OCR fallido para imagen: %s", path, exc_info=True)
        raise
