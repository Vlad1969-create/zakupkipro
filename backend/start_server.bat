@echo off
chcp 65001 >nul
cd /d C:\zakupkipro\backend
if exist venv\Scripts\activate.bat call venv\Scripts\activate.bat
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
echo.
echo === СЕРВЕР ОСТАНОВИЛСЯ С ОШИБКОЙ ===
pause

