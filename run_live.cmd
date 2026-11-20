@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PY=.venv\Scripts\python.exe"
set "STATUS=0"

echo [1/3] Fetching live readings...
"%PY%" collect_hourly.py
if errorlevel 1 set "STATUS=1"

if "%STATUS%"=="0" (
    echo [2/3] Saving forecasts...
    "%PY%" forecast_pair.py
    if errorlevel 1 set "STATUS=1"
) else (
    echo [2/3] Forecast skipped because collection failed.
)

echo [3/3] Scoring earlier forecasts...
"%PY%" score_forecasts.py
if errorlevel 1 set "STATUS=1"

exit /b %STATUS%