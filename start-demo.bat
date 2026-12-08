@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 goto failed
)
.venv\Scripts\python.exe -c "import flask, openpyxl, PIL" >nul 2>&1
if errorlevel 1 (
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 goto failed
)
set "YIDAN_DEMO_PASSWORD=DemoOnly2026"
if not exist "instance\app.sqlite3" (
    .venv\Scripts\python.exe -m flask --app app demo
    if errorlevel 1 goto failed
)
echo Open http://127.0.0.1:5000 in your browser.
.venv\Scripts\python.exe app.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo Startup failed. See README.md and the error above.
pause
exit /b 1
