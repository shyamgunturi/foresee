@echo off
setlocal
cd /d "%~dp0"
title Foresee setup
echo.
echo Foresee: checking your computer...
echo.

set "PGBIN=C:\Program Files\PostgreSQL\16\bin"
if not exist "%PGBIN%\pg_dump.exe" (
  echo PostgreSQL 16 command line tools were not found.
  echo Install them from postgresql.org, choosing only "Command Line Tools", then run this file again.
  goto fail
)
set "PATH=%PGBIN%;%PATH%"

where docker >nul 2>nul
if errorlevel 1 (
  echo Docker Desktop was not found. Install it from docker.com, open it, then run this file again.
  goto fail
)
docker info >nul 2>nul
if errorlevel 1 (
  echo Docker Desktop is installed but not running. Open it, wait until it says it is running, then run this file again.
  goto fail
)

set "PY="
for %%v in (3.13 3.12 3.11 3.14 3.15) do (
  if not defined PY (
    py -%%v -c "" >nul 2>nul && set "PY=py -%%v"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo Python 3.11 or newer was not found. Install it from python.org, then run this file again.
  goto fail
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating a private Python environment with %PY%...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)
echo Installing Foresee. This can take a minute the first time...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -e .
if errorlevel 1 goto fail

echo Starting two practice databases...
docker compose up -d
if errorlevel 1 goto fail

set "PGPASSWORD=demo"
set /a tries=0
:wait
set /a tries+=1
if %tries% gtr 60 (
  echo The practice databases did not start within two minutes.
  goto fail
)
psql -h 127.0.0.1 -p 5541 -U postgres -d harbour -tAc "SELECT 1 FROM payments LIMIT 1" >nul 2>nul || (timeout /t 2 /nobreak >nul & goto wait)
psql -h 127.0.0.1 -p 5542 -U postgres -d postgres -tAc "SELECT 1" >nul 2>nul || (timeout /t 2 /nobreak >nul & goto wait)
set "PGPASSWORD="

set "FORESEE_LIVE_URL=postgresql://postgres:demo@127.0.0.1:5541/harbour"
set "FORESEE_SANDBOX_URL=postgresql://postgres:demo@127.0.0.1:5542/postgres"
echo.
".venv\Scripts\foresee.exe" rehearse --config examples\harbour\foresee.toml --plans examples\harbour\plans.toml
if errorlevel 1 goto fail

for /f "delims=" %%d in ('dir /b /ad /o-d ".foresee\runs"') do (
  start "" ".foresee\runs\%%d\report.html"
  goto done
)

:done
echo.
echo It worked. The report has opened in your browser.
echo.
pause
exit /b 0

:fail
echo.
echo Setup stopped. Copy everything in this window and paste it to Claude.
echo.
pause
exit /b 1
