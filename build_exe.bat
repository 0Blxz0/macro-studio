@echo off
rem Builds dist\MacroStudio.exe (single file, no console window).
cd /d "%~dp0"
python -m pip install --user pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name MacroStudio ^
    --icon icon.ico --add-data "ui\theme.qss;ui" main.py
