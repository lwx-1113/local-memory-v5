@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
set "PY_CMD="
where python >nul 2>nul && set "PY_CMD=python"
if not defined PY_CMD (where py >nul 2>nul && set "PY_CMD=py -3")
if not defined PY_CMD (
    echo [ERROR] Python 3.10+ not found in PATH.
    pause
    exit /b 1
)
%PY_CMD% -X utf8 -m app.launcher start %*
if errorlevel 1 pause
