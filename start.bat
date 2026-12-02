@echo off
REM Start Forecast Studio (backend + built frontend).
cd /d "%~dp0"

if not exist "frontend\dist\index.html" (
    echo Frontend build not found. Installing dependencies and building...
    pushd frontend
    call npm install
    call npm run build
    popd
)

echo.
echo Starting Forecast Studio at http://127.0.0.1:8000
echo Keep this window open. Press Ctrl+C to stop the server.
echo.

cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.loop:selector_loop_factory
