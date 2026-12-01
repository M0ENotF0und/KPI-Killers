@echo off
cd /d "%~dp0"
if not exist venv\Scripts\activate.bat python -m venv venv
call venv\Scripts\activate.bat
python -m pip install -q -r requirements.txt
if "%PORT%"=="" set PORT=5050
start "" http://127.0.0.1:%PORT%
python app.py
pause
