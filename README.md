# Gestor documental OCR con IA local

Prototipo de escritorio para Windows que analiza documentos PDF e imagenes, extrae texto con OCR, genera metadatos, permite buscar resultados en SQLite y aplica extraccion asistida por IA local mediante Ollama.

El objetivo del proyecto es automatizar parte del tratamiento documental en entornos tecnicos: planos, informes, pedidos, certificados y documentos escaneados.

## Funcionalidades

- Procesamiento de PDF e imagenes (`pdf`, `jpg`, `jpeg`, `png`, `tif`, `tiff`).
- Extraccion de texto directa desde PDF y OCR con Tesseract cuando el documento esta escaneado.
- Base de datos SQLite para busqueda por nombre o texto extraido.
- Generacion de TXT y JSON de metadatos.
- Vista previa de PDF dentro de la aplicacion.
- Plantillas por zonas para extraer campos concretos de documentos repetitivos.
- Extraccion con IA local usando Ollama y el modelo `qwen2.5:7b`.

## Requisitos

- Windows
- Python 3.13
- Tesseract instalado en `C:\Program Files\Tesseract-OCR\tesseract.exe`
- Ollama instalado, solo para la funcionalidad de IA local
- Modelo local descargado:

```bat
ollama pull qwen2.5:7b
```

La aplicacion configura automaticamente `pytesseract` si encuentra Tesseract en esa ruta. Si no existe, mostrara un aviso claro al iniciar y solo quedara limitada la parte OCR.

## Instalacion

Ejecute:

```bat
setup.bat
```

El script crea `.venv` e instala las dependencias de `requirements.txt`.

## Ejecucion

Ejecute:

```bat
run.bat
```

## Uso

1. Pulse `Seleccionar carpeta`.
2. Elija la carpeta que contiene los documentos.
3. La aplicacion recorrera archivos `pdf`, `jpg`, `jpeg`, `png`, `tif` y `tiff`.
4. Use la caja de busqueda para buscar por nombre o texto extraido.
5. Seleccione un resultado y pulse `Abrir archivo original`, `Abrir TXT generado` o `Abrir metadatos JSON`.
6. Opcionalmente, cree plantillas de extraccion por zonas o ejecute `Extraer con IA local`.

## Salidas

- Textos extraidos: `salida/textos`.
- Metadatos JSON: `salida/metadata`.
- Extracciones por plantilla: `salida/extracciones`.
- Extracciones IA: `salida/extracciones_ia`.
- Log de errores: `salida/logs/errores.log`.
- Base de datos: `data/documentos.db`.

Estas carpetas se generan en ejecucion y no forman parte del repositorio.

## Estructura

```text
GestorDocumental/
|-- main.py
|-- requirements.txt
|-- setup.bat
|-- run.bat
|-- README.md
|-- app/
|   |-- gui.py
|   |-- processor.py
|   |-- database.py
|   |-- ocr.py
|   |-- metadata.py
|   |-- templates.py
|   |-- ia_extractor.py
|   |-- config.py
|   `-- utils.py
|-- config_ia/
|   `-- conocimiento_empresa.json
|-- salida/        # generada en ejecucion
`-- data/          # generada en ejecucion
```

## Estado del prototipo

Proyecto en fase de prototipo funcional. Pensado como demostracion tecnica de OCR, persistencia local, interfaz Tkinter y uso de IA local sin enviar documentos a servicios externos.
