@echo off
setlocal

cd /d "%~dp0"
if errorlevel 1 exit /b 1

set "NO_OPEN="
:parse_args
if "%~1"=="" goto :run
if /i "%~1"=="--no-open" set "NO_OPEN=1"
shift
goto :parse_args

:run
if not exist ".venv\Scripts\python.exe" (
    echo Error: .venv\Scripts\python.exe not found. 1>&2
    exit /b 1
)

".venv\Scripts\python.exe" -B -m codegraph benchmark
if errorlevel 1 exit /b 1

".venv\Scripts\python.exe" -B -m codegraph.report
if errorlevel 1 exit /b 1

if defined NO_OPEN goto :done
start "" "results\report.html"
if errorlevel 1 exit /b 1

:done
exit /b 0
