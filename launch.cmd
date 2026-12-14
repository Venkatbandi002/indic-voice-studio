@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "STUDIO_PYTHON=.venv\Scripts\python.exe"
set "STUDIO_MODE="
for %%M in (--desktop --browser --tkinter --no-browser) do (
    if /i "%~1"=="%%M" (
        set "STUDIO_MODE=%%M"
        goto launch
    )
)
if not "%~1"=="" set "STUDIO_PYTHON=%~1"
for %%M in (--desktop --browser --tkinter --no-browser) do if /i "%~2"=="%%M" set "STUDIO_MODE=%%M"

:launch
if not exist "%STUDIO_PYTHON%" (
    echo Set up the Python environment using README.md, or pass the path to your existing Indic python.exe.
    pause
    exit /b 1
)
"%STUDIO_PYTHON%" -m indic_voice_studio %STUDIO_MODE%
if errorlevel 1 (
    pause
    exit /b 1
)
