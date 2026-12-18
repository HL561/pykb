@echo off
rem ============================================================
rem  kbpy Python detector (called by the three launcher scripts)
rem ------------------------------------------------------------
rem  Sets KBPY_PY  = python.exe (CLI / debug GUI)
rem        KBPY_PYW = pythonw.exe (no-console GUI; falls back to python.exe)
rem  Override: set KBPY_PYTHON=<full path to python.exe>
rem  Candidates must be able to import tkinter.
rem ============================================================

set "KBPY_PY="
set "KBPY_PYW="

if not defined KBPY_PYTHON goto :autodetect
if not exist "%KBPY_PYTHON%" goto :autodetect
"%KBPY_PYTHON%" -c "import tkinter" >nul 2>&1
if errorlevel 1 goto :autodetect
set "KBPY_PY=%KBPY_PYTHON%"
goto :mkpyw

:autodetect
py -3 -c "import tkinter" >nul 2>&1
if not errorlevel 1 (
  for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do (
    if not defined KBPY_PY set "KBPY_PY=%%i"
  )
)
if defined KBPY_PY goto :mkpyw
for /f "delims=" %%i in ('where python 2^>nul') do call :try "%%i"
if defined KBPY_PY goto :mkpyw

call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
call :try "%USERPROFILE%\anaconda3\python.exe"
call :try "%USERPROFILE%\miniconda3\python.exe"
call :try "C://ProgramData//Anaconda3//python.exe"
call :try "C://ProgramData//Miniconda3//python.exe"
call :try "E://anaconda3//python.exe"
for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :try "%%d\python.exe"
for /d %%d in ("C://Python3*") do call :try "%%d\python.exe"

:mkpyw
if not defined KBPY_PY exit /b 1
for %%i in ("%KBPY_PY%") do set "KBPY_PYW=%%~dpiPythonw.exe"
if not exist "%KBPY_PYW%" set "KBPY_PYW=%KBPY_PY%"
exit /b 0

:try
if defined KBPY_PY exit /b 0
set "cand=%~1"
if not exist "%cand%" exit /b 0
"%cand%" -c "import tkinter" >nul 2>&1
if errorlevel 1 exit /b 0
set "KBPY_PY=%cand%"
exit /b 0
