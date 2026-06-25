@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_CMD="%LocalAppData%\Programs\Python\Python313\python.exe""
if not exist %PYTHON_CMD% (
    py -3.13 --version >nul 2>nul
    if errorlevel 1 (
        echo Python 3.13 no esta instalado o no esta disponible con el lanzador py.
        pause
        exit /b 1
    )
    set "PYTHON_CMD=py -3.13"
)

%PYTHON_CMD% -m venv .venv
if errorlevel 1 (
    echo No se pudo crear el entorno virtual.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo No se pudieron instalar las dependencias.
    pause
    exit /b 1
)

echo Instalacion completada.
pause
