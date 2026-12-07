@echo off
REM Windows launcher for image_sorter_app.py (the GUI app)
REM Activates the venv if present, then launches the GUI.

setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
)

python image_sorter_app.py

endlocal
