@echo off
REM Windows launcher for image_sorter.py
REM Activates the venv if present, then forwards all arguments to the script.

setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
)

python image_sorter.py %*

endlocal
