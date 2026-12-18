@echo off
rem ============================================================
rem  kbpy GUI launcher (debug, keeps console)
rem ------------------------------------------------------------
rem  Use this to see errors. For normal use, see kbpy_gui.bat.
rem  Override: set KBPY_PYTHON=<full path to python.exe>
rem ============================================================
chcp 936 >nul
title kbpy GUI (debug)
cd /d "%~dp0"
set PYTHONPATH=%~dp0
set PYTHONIOENCODING=utf-8

call "%~dp0_kbpy_py.bat"
if errorlevel 1 (
  echo [ERROR] No usable Python found ^(tkinter required^).
  echo Install Python 3, or set KBPY_PYTHON to your python.exe path.
  pause
  exit /b 1
)

echo Python: %KBPY_PY%
"%KBPY_PY%" -m kbpy.gui %*
if errorlevel 1 (
  echo.
  echo [Exit code %errorlevel%] See kbpy_gui.log for details.
  pause
)
