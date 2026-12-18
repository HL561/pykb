@echo off
rem ============================================================
rem  kbpy 知识库界面启动器（无控制台窗口）
rem ------------------------------------------------------------
rem  自动探测 Python，用 pythonw.exe 启动，不会弹出黑框。
rem  如果界面没出现，看同目录的 kbpy_gui.log，
rem  或改用 kbpy_gui_debug.bat 启动看控制台输出。
rem  手动指定解释器：设环境变量 KBPY_PYTHON=<python.exe 完整路径>。
rem ============================================================
chcp 936 >nul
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

start "" "%KBPY_PYW%" -m kbpy.gui %*
