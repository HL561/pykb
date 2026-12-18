@echo off
chcp 936 >nul
title kbpy CLI
cd /d "%~dp0"
set PYTHONPATH=%~dp0
set PYTHONIOENCODING=utf-8

rem 自动探测 Python（可用环境变量 KBPY_PYTHON 手动指定）
call "%~dp0_kbpy_py.bat"
if errorlevel 1 (
  echo [错误] 没找到可用的 Python（需含 tkinter）。
  echo 请安装 Python 3，或设环境变量 KBPY_PYTHON=你的python.exe完整路径。
  pause
  exit /b 1
)

if "%~1"=="" (
  echo ============================================================
  echo  kbpy 命令行（Python 版知识库）
  echo  Python: %KBPY_PY%
  echo ------------------------------------------------------------
  echo  用法:
  echo    kbpy_cli.bat build  "目录"                建库/增量更新
  echo    kbpy_cli.bat build  "目录" --rebuild      全量重建
  echo    kbpy_cli.bat search "折叠比例怎么算" 10    检索
  echo    kbpy_cli.bat search "折叠" 5 --mode=fts   只用 FTS5
  echo    kbpy_cli.bat stats                         统计
  echo    kbpy_cli.bat list                          列出文档
  echo    kbpy_cli.bat check                         一致性自检
  echo    kbpy_cli.bat backends                      抽取后端可用性
  echo.
  echo  索引位置用 --root= 指定，默认 .\kb_data
  echo ============================================================
  echo.
  "%KBPY_PY%" -m kbpy --help
  pause
  exit /b 0
)
"%KBPY_PY%" -m kbpy %*
if errorlevel 1 pause
