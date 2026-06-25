from __future__ import annotations

import logging
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "salida"
TEXT_DIR = OUTPUT_DIR / "textos"
METADATA_DIR = OUTPUT_DIR / "metadata"
EXTRACTION_DIR = OUTPUT_DIR / "extracciones"
LOG_DIR = OUTPUT_DIR / "logs"
DB_PATH = DATA_DIR / "documentos.db"
ERROR_LOG_PATH = LOG_DIR / "errores.log"

SUPPORTED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}
TESSERACT_EXE = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
OCR_LANGUAGE = "spa+eng"


def ensure_directories() -> None:
    for directory in (DATA_DIR, TEXT_DIR, METADATA_DIR, EXTRACTION_DIR, LOG_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    if not ERROR_LOG_PATH.exists():
        ERROR_LOG_PATH.write_text("", encoding="utf-8")


def configure_logging() -> None:
    ensure_directories()
    logging.basicConfig(
        filename=ERROR_LOG_PATH,
        level=logging.ERROR,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        encoding="utf-8",
    )
