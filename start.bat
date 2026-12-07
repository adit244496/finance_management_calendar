@echo off
REM Facility DSR - start backend (Flask, port 5000) and frontend (Vite, port 5173)
REM in two separate windows. Close a window to stop that server.
cd /d "%~dp0"

start "Facility DSR - Backend (5000)" cmd /k "cd /d "%~dp0backend" && python run.py"
REM node_modules is not kept with the project: install it from package-lock.json on first run
if not exist "%~dp0frontend\node_modules" (
  echo Installing frontend packages ^(first run^)...
  pushd "%~dp0frontend" && call npm.cmd ci && popd
)
start "Facility DSR - Frontend (5173)" cmd /k "cd /d "%~dp0frontend" && npm.cmd run dev"

REM give the servers a few seconds, then open the app
timeout /t 5 /nobreak >nul
start "" http://localhost:5173/
