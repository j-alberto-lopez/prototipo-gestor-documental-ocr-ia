from __future__ import annotations

import logging
import json
import sqlite3
from pathlib import Path
from typing import Any

from app.config import DB_PATH, ensure_directories

logger = logging.getLogger(__name__)


class Database:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path

    def initialize(self) -> None:
        ensure_directories()
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS documentos (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        filename TEXT NOT NULL,
                        original_path TEXT NOT NULL,
                        extension TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL,
                        modified_at TEXT NOT NULL,
                        extracted_text TEXT,
                        txt_path TEXT,
                        json_path TEXT,
                        status TEXT NOT NULL,
                        error_message TEXT,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_documentos_filename ON documentos(filename)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_documentos_status ON documentos(status)")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS plantillas (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        nombre TEXT NOT NULL UNIQUE,
                        tipo_documento TEXT NOT NULL,
                        proveedor TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS plantilla_campos (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        plantilla_id INTEGER NOT NULL,
                        nombre_campo TEXT NOT NULL,
                        pagina INTEGER NOT NULL,
                        x1 REAL NOT NULL,
                        y1 REAL NOT NULL,
                        x2 REAL NOT NULL,
                        y2 REAL NOT NULL,
                        texto_ejemplo TEXT,
                        FOREIGN KEY (plantilla_id) REFERENCES plantillas(id) ON DELETE CASCADE
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS resultados_extraccion (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        plantilla_id INTEGER NOT NULL,
                        plantilla_nombre TEXT NOT NULL,
                        documento_path TEXT NOT NULL,
                        documento_nombre TEXT NOT NULL,
                        tipo_documento TEXT NOT NULL,
                        proveedor TEXT,
                        valores_json TEXT NOT NULL,
                        json_path TEXT,
                        status TEXT NOT NULL,
                        error_message TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (plantilla_id) REFERENCES plantillas(id)
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_plantillas_nombre ON plantillas(nombre)")
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_resultados_plantilla ON resultados_extraccion(plantilla_id)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_resultados_documento ON resultados_extraccion(documento_nombre)"
                )
                conn.commit()
        except sqlite3.Error:
            logger.error("Error SQLite inicializando la base de datos", exc_info=True)
            raise

    def insert_document(self, document: dict[str, Any]) -> int:
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO documentos (
                        filename, original_path, extension, size_bytes, modified_at,
                        extracted_text, txt_path, json_path, status, error_message, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document["filename"],
                        document["original_path"],
                        document["extension"],
                        document["size_bytes"],
                        document["modified_at"],
                        document.get("extracted_text"),
                        document.get("txt_path"),
                        document.get("json_path"),
                        document["status"],
                        document.get("error_message"),
                        document["created_at"],
                    ),
                )
                conn.commit()
                return int(cursor.lastrowid)
        except sqlite3.Error:
            logger.error("Error SQLite insertando documento: %s", document.get("original_path"), exc_info=True)
            raise

    def search(self, query: str = "") -> list[sqlite3.Row]:
        like = f"%{query}%"
        try:
            with self._connect() as conn:
                if query.strip():
                    cursor = conn.execute(
                        """
                        SELECT id, filename, original_path, extension, modified_at,
                               status, txt_path, json_path
                        FROM documentos
                        WHERE filename LIKE ? OR extracted_text LIKE ?
                        ORDER BY created_at DESC
                        LIMIT 500
                        """,
                        (like, like),
                    )
                else:
                    cursor = conn.execute(
                        """
                        SELECT id, filename, original_path, extension, modified_at,
                               status, txt_path, json_path
                        FROM documentos
                        ORDER BY created_at DESC
                        LIMIT 500
                        """
                    )
                return cursor.fetchall()
        except sqlite3.Error:
            logger.error("Error SQLite buscando documentos", exc_info=True)
            raise

    def get_by_id(self, document_id: int) -> sqlite3.Row | None:
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    SELECT id, filename, original_path, extension, modified_at,
                           status, txt_path, json_path
                    FROM documentos
                    WHERE id = ?
                    """,
                    (document_id,),
                )
                return cursor.fetchone()
        except sqlite3.Error:
            logger.error("Error SQLite obteniendo documento id=%s", document_id, exc_info=True)
            raise

    def get_by_ids(self, document_ids: list[int]) -> list[sqlite3.Row]:
        if not document_ids:
            return []
        placeholders = ",".join("?" for _ in document_ids)
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    f"""
                    SELECT id, filename, original_path, extension, modified_at,
                           status, txt_path, json_path
                    FROM documentos
                    WHERE id IN ({placeholders})
                    """,
                    document_ids,
                )
                return cursor.fetchall()
        except sqlite3.Error:
            logger.error("Error SQLite obteniendo documentos ids=%s", document_ids, exc_info=True)
            raise

    def delete_documents(self, document_ids: list[int]) -> int:
        if not document_ids:
            return 0
        placeholders = ",".join("?" for _ in document_ids)
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    f"DELETE FROM documentos WHERE id IN ({placeholders})",
                    document_ids,
                )
                conn.commit()
                return int(cursor.rowcount)
        except sqlite3.Error:
            logger.error("Error SQLite eliminando documentos ids=%s", document_ids, exc_info=True)
            raise

    def upsert_template(self, template: dict[str, Any]) -> int:
        try:
            with self._connect() as conn:
                conn.execute("PRAGMA foreign_keys = ON")
                cursor = conn.execute("SELECT id FROM plantillas WHERE nombre = ?", (template["nombre"],))
                row = cursor.fetchone()
                if row:
                    template_id = int(row["id"])
                    conn.execute(
                        """
                        UPDATE plantillas
                        SET tipo_documento = ?, proveedor = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            template["tipo_documento"],
                            template.get("proveedor"),
                            template["updated_at"],
                            template_id,
                        ),
                    )
                    conn.execute("DELETE FROM plantilla_campos WHERE plantilla_id = ?", (template_id,))
                else:
                    cursor = conn.execute(
                        """
                        INSERT INTO plantillas (nombre, tipo_documento, proveedor, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            template["nombre"],
                            template["tipo_documento"],
                            template.get("proveedor"),
                            template["created_at"],
                            template["updated_at"],
                        ),
                    )
                    template_id = int(cursor.lastrowid)

                for field in template["campos"]:
                    conn.execute(
                        """
                        INSERT INTO plantilla_campos (
                            plantilla_id, nombre_campo, pagina, x1, y1, x2, y2, texto_ejemplo
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            template_id,
                            field["nombre_campo"],
                            field["pagina"],
                            field["x1"],
                            field["y1"],
                            field["x2"],
                            field["y2"],
                            field.get("texto_ejemplo"),
                        ),
                    )
                conn.commit()
                return template_id
        except sqlite3.Error:
            logger.error("Error SQLite guardando plantilla: %s", template.get("nombre"), exc_info=True)
            raise

    def list_templates(self) -> list[sqlite3.Row]:
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    SELECT p.id, p.nombre, p.tipo_documento, p.proveedor, p.updated_at,
                           COUNT(c.id) AS total_campos
                    FROM plantillas p
                    LEFT JOIN plantilla_campos c ON c.plantilla_id = p.id
                    GROUP BY p.id
                    ORDER BY p.nombre
                    """
                )
                return cursor.fetchall()
        except sqlite3.Error:
            logger.error("Error SQLite listando plantillas", exc_info=True)
            raise

    def get_template(self, template_id: int) -> dict[str, Any] | None:
        try:
            with self._connect() as conn:
                cursor = conn.execute("SELECT * FROM plantillas WHERE id = ?", (template_id,))
                template_row = cursor.fetchone()
                if template_row is None:
                    return None
                cursor = conn.execute(
                    """
                    SELECT nombre_campo, pagina, x1, y1, x2, y2, texto_ejemplo
                    FROM plantilla_campos
                    WHERE plantilla_id = ?
                    ORDER BY id
                    """,
                    (template_id,),
                )
                return {
                    "id": template_row["id"],
                    "nombre": template_row["nombre"],
                    "tipo_documento": template_row["tipo_documento"],
                    "proveedor": template_row["proveedor"],
                    "created_at": template_row["created_at"],
                    "updated_at": template_row["updated_at"],
                    "campos": [dict(row) for row in cursor.fetchall()],
                }
        except sqlite3.Error:
            logger.error("Error SQLite obteniendo plantilla id=%s", template_id, exc_info=True)
            raise

    def insert_extraction_result(self, result: dict[str, Any]) -> int:
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO resultados_extraccion (
                        plantilla_id, plantilla_nombre, documento_path, documento_nombre,
                        tipo_documento, proveedor, valores_json, json_path, status,
                        error_message, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        result["plantilla_id"],
                        result["plantilla_nombre"],
                        result["documento_path"],
                        result["documento_nombre"],
                        result["tipo_documento"],
                        result.get("proveedor"),
                        json.dumps(result["valores"], ensure_ascii=False),
                        result.get("json_path"),
                        result["status"],
                        result.get("error_message"),
                        result["created_at"],
                    ),
                )
                conn.commit()
                return int(cursor.lastrowid)
        except sqlite3.Error:
            logger.error("Error SQLite insertando resultado de extraccion", exc_info=True)
            raise

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn
