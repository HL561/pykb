@echo off
rem ============================================================
rem  kbpy Python 探测（供三个启动脚本 call）
rem ------------------------------------------------------------
rem  输出两个变量：
rem    KBPY_PY   有控制台的 python.exe（命令行 / 调试界面用）
rem    KBPY_PYW  无窗口的 pythonw.exe（正常界面用；找不到则回退 python.exe）
rem
rem  手动指定：设环境变量 KBPY_PYTHON=<python.exe 完整路径>，会跳过自动探测。
rem  探测规则：候选必须能 import tkinter（界面必需），否则跳过。
rem ============================================================

set "KBPY_PY="
set "KBPY_PYW="

rem --- 0) 用户显式指定 ---
if not defined KBPY_PYTHON goto :autodetect
if not exist "%KBPY_PYTHON%" goto :autodetect
"%KBPY_PYTHON%" -c "import tkinter" >nul 2>&1
if errorlevel 1 goto :autodetect
set "KBPY_PY=%KBPY_PYTHON%"
goto :mkpyw

:autodetect
rem --- 1) py launcher（系统默认 Python） ---
py -3 -c "import tkinter" >nul 2>&1
if not errorlevel 1 (
  for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do (
    if not defined KBPY_PY set "KBPY_PY=%%i"
  )
)

rem --- 2) PATH 中的 python（逐个验证依赖） ---
if defined KBPY_PY goto :mkpyw
for /f "delims=" %%i in ('where python 2^>nul') do call :try "%%i"
if defined KBPY_PY goto :mkpyw

rem --- 3) 常见安装位置 ---
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
call :try "%USERPROFILE%\anaconda3\python.exe"
call :try "%USERPROFILE%\miniconda3\python.exe"
call :try "C:\ProgramData\Anaconda3\python.exe"
call :try "C:\ProgramData\Miniconda3\python.exe"
call :try "E:\anaconda3\python.exe"
for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :try "%%d\python.exe"
for /d %%d in ("C:\Python3*") do call :try "%%d\python.exe"

:mkpyw
if not defined KBPY_PY exit /b 1
for %%i in ("%KBPY_PY%") do set "KBPY_PYW=%%~dpiPythonw.exe"
if not exist "%KBPY_PYW%" set "KBPY_PYW=%KBPY_PY%"
exit /b 0

rem --- 子过程：验证一个候选，可用则设置 KBPY_PY ---
:try
if defined KBPY_PY exit /b 0
set "cand=%~1"
if not exist "%cand%" exit /b 0
"%cand%" -c "import tkinter" >nul 2>&1
if errorlevel 1 exit /b 0
set "KBPY_PY=%cand%"
exit /b 0
