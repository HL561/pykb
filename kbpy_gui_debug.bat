@echo off
rem ============================================================
rem  kbpy 知识库界面启动器（调试版，保留控制台）
rem ------------------------------------------------------------
rem  想看到报错信息、或者排查启动问题时用这个。
rem  正常使用请用 kbpy_gui.bat（无黑框）。
rem  手动指定解释器：设环境变量 KBPY_PYTHON=<python.exe 完整路径>。
rem ============================================================
chcp 936 >nul
title kbpy GUI (debug)
cd /d "%~dp0"
set PYTHONPATH=%~dp0
set PYTHONIOENCODING=utf-8

call "%~dp0_kbpy_py.bat"
if errorlevel 1 (
  echo [错误] 没找到可用的 Python（需含 tkinter）。
  echo 请安装 Python 3，或设环境变量 KBPY_PYTHON=你的python.exe完整路径。
  pause
  exit /b 1
)

echo Python: %KBPY_PY%
"%KBPY_PY%" -m kbpy.gui %*
if errorlevel 1 (
  echo.
  echo [退出码 %errorlevel%] 详细日志见 kbpy_gui.log
  pause
)
