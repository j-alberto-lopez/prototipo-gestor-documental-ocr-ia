from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime
from pathlib import Path

from app.config import SUPPORTED_EXTENSIONS


def find_supported_files(folder: Path) -> list[Path]:
    files: list[Path] = []
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            files.append(path)
    return files


def safe_output_stem(path: Path) -> str:
    digest = hashlib.sha1(str(path.resolve()).encode("utf-8", errors="ignore")).hexdigest()[:12]
    clean_name = re.sub(r"[^A-Za-z0-9._-]+", "_", path.stem).strip("._")
    return f"{clean_name or 'documento'}_{digest}"


def file_modified_at(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def open_with_default_app(path: str | Path) -> None:
    os.startfile(str(path))  # type: ignore[attr-defined]
