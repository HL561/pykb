@echo off
chcp 936 >nul
title kbpy CLI
cd /d "%~dp0"
set PYTHONPATH=%~dp0
set PYTHONIOENCODING=utf-8

rem Auto-detect Python (override with KBPY_PYTHON)
call "%~dp0_kbpy_py.bat"
if errorlevel 1 (
  echo [ERROR] No usable Python found ^(tkinter required^).
  echo Install Python 3, or set KBPY_PYTHON to your python.exe path.
  pause
  exit /b 1
)

if "%~1"=="" (
  echo ============================================================
  echo  kbpy CLI
  echo  Python: %KBPY_PY%
  echo ------------------------------------------------------------
  echo  Usage:
  echo    kbpy_cli.bat build  "dir"                build / incremental
  echo    kbpy_cli.bat build  "dir" --rebuild      full rebuild
  echo    kbpy_cli.bat search "query" 10           search ^(hybrid^)
  echo    kbpy_cli.bat search "query" 5 --mode=fts FTS5 only
  echo    kbpy_cli.bat stats / list / check / backends
  echo.
  echo  Index location: --root= , default .\kb_data
  echo ============================================================
  echo.
  "%KBPY_PY%" -m kbpy --help
  pause
  exit /b 0
)
"%KBPY_PY%" -m kbpy %*
if errorlevel 1 pause
