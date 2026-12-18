@echo off
rem ============================================================
rem  kbpy GUI launcher (no console window)
rem ------------------------------------------------------------
rem  Auto-detects Python and launches with pythonw.exe.
rem  If the GUI does not appear, check kbpy_gui.log, or use
rem  kbpy_gui_debug.bat to see console output.
rem  Override: set KBPY_PYTHON=<full path to python.exe>
rem ============================================================
chcp 936 >nul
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

start "" "%KBPY_PYW%" -m kbpy.gui %*
