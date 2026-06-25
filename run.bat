@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo No existe el entorno virtual. Ejecute setup.bat primero.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" main.py
if errorlevel 1 (
    echo La aplicacion finalizo con errores.
    pause
)
