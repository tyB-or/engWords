@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 词根拼词
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set "PY=python"
if not defined PY goto missing
%PY% server.py --open
if errorlevel 1 pause
exit /b

:missing
echo 没有找到 Python 3.9 或更新的版本。
echo 请到 https://www.python.org/downloads/ 下载安装，安装时勾选 Add python.exe to PATH，再双击一次。
pause
