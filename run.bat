@echo off
cd /d "%~dp0"
python -c "import pynput" 2>nul
if errorlevel 1 python -m pip install -r requirements.txt
python autoclicker.py
if errorlevel 1 pause
