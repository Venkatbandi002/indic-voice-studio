@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "STUDIO_PYTHON=.venv\Scripts\python.exe"
if not "%~1"=="" set "STUDIO_PYTHON=%~1"
if not exist "%STUDIO_PYTHON%" (
    echo Set up the Python environment using README.md, or pass the path to your existing Indic python.exe.
    pause
    exit /b 1
)
"%STUDIO_PYTHON%" -m indic_voice_studio
if errorlevel 1 (
    pause
    exit /b 1
)
