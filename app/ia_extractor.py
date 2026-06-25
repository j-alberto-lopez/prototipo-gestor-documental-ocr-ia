from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from ollama import chat


MODELO = "qwen2.5:7b"
CARPETA_EXTRACCIONES_IA = Path("salida/extracciones_ia")


def cargar_conocimiento_empresa() -> dict[str, Any]:
    ruta = Path("config_ia/conocimiento_empresa.json")

    if not ruta.exists():
        return {}

    with ruta.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def limpiar_respuesta(respuesta: str) -> str:
    respuesta = respuesta.strip()

    if respuesta.startswith("```json"):
        respuesta = respuesta.replace("```json", "", 1).strip()

    if respuesta.startswith("```"):
        respuesta = respuesta.replace("```", "", 1).strip()

    if respuesta.endswith("```"):
        respuesta = respuesta[:-3].strip()

    return respuesta


def extraer_con_ia(texto: str) -> dict[str, Any]:
    conocimiento = cargar_conocimiento_empresa()

    prompt = f"""
Eres un extractor de datos documental industrial.

Devuelve SOLO JSON valido, sin markdown y sin explicacion.

Usa este conocimiento de empresa como apoyo, pero no inventes datos:

{json.dumps(conocimiento, ensure_ascii=False, indent=2)}

Campos:
- proyecto
- cliente
- proveedor
- fecha
- numero_documento
- tipo_documento
- descripcion

Reglas:
- Si un dato no aparece, usa "".
- Si el valor aparece en la linea siguiente a una etiqueta, asocialo correctamente.
- No inventes informacion.
- Corrige errores OCR evidentes solo si el significado es claro.
- Si una palabra aparece incompleta, deformada o con caracteres raros por OCR, intenta reconstruirla usando el contexto.
- Si un valor se parece claramente a un cliente, proveedor, proyecto o tipo documental del conocimiento de empresa, normalizalo a ese valor.
- Si dudas entre varias opciones, conserva el texto original del OCR.
- No elimines informacion util de la descripcion aunque este parcialmente borrosa.
- Usa los tipos_documento del conocimiento de empresa si encajan claramente.
- Cuando un campo quede cortado o incompleto, no devuelvas solo el fragmento. Reconstruye el nombre completo mas probable si aparece parcialmente en el texto.
- En la descripcion, corrige palabras deformadas por OCR cuando sean evidentes en espanol tecnico.
- Corrige errores evidentes de idioma producidos por OCR. Por ejemplo:
  "Parc ente" debe interpretarse como "parcialmente" si encaja con el contexto.
  "borrosu" debe interpretarse como "borroso".
Texto:
{texto}
"""

    respuesta = chat(
        model=MODELO,
        messages=[
            {
                "role": "user",
                "content": prompt,
            }
        ],
    )

    contenido = limpiar_respuesta(respuesta["message"]["content"])

    try:
        data = json.loads(contenido)
        return data if isinstance(data, dict) else {"error": "La IA no devolvio un objeto JSON"}
    except json.JSONDecodeError:
        return {
            "error": "La IA no devolvio JSON valido",
            "respuesta_original": respuesta["message"]["content"],
        }


def ruta_json_ia(ruta_txt: str | Path) -> Path:
    archivo_txt = Path(ruta_txt)
    return CARPETA_EXTRACCIONES_IA / f"{archivo_txt.stem}_ia.json"


def procesar_txt(ruta_txt: str | Path) -> Path:
    archivo_txt = Path(ruta_txt)

    if not archivo_txt.exists():
        raise FileNotFoundError(f"No existe el archivo: {archivo_txt}")

    texto = archivo_txt.read_text(encoding="utf-8", errors="ignore")
    resultado = extraer_con_ia(texto)

    CARPETA_EXTRACCIONES_IA.mkdir(parents=True, exist_ok=True)
    archivo_salida = ruta_json_ia(archivo_txt)
    archivo_salida.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=4),
        encoding="utf-8",
    )

    return archivo_salida


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Uso: python app/ia_extractor.py "salida/textos/archivo.txt"')
    else:
        try:
            salida = procesar_txt(sys.argv[1])
            print(f"Extraccion IA guardada en: {salida}")
            print(salida.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"Error en extraccion IA: {exc}")
            raise
