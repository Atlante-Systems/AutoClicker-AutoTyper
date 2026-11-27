@echo off
cd /d "%~dp0"
python -m pip show pyinstaller >nul 2>&1
if errorlevel 1 python -m pip install pyinstaller
python -m PyInstaller --onefile --noconsole --clean --name "AutoClicker-AutoTyper" --hidden-import=pynput.keyboard._win32 --hidden-import=pynput.mouse._win32 autoclicker.py
echo.
echo Built: dist\AutoClicker-AutoTyper.exe
pause
