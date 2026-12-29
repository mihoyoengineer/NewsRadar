@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 源码模式启动脚本（普通用户请使用安装包或便携版）。
rem 优先使用环境变量 NEWS_RADAR_PYTHON 指定的 python.exe / pythonw.exe，其次使用 PATH 中的 Python。
if defined NEWS_RADAR_PYTHON (
    set "PYDIR=%~dp0"
    for %%I in ("%NEWS_RADAR_PYTHON%") do set "PYDIR=%%~dpI"
    if exist "%PYDIR%pythonw.exe" (
        start "" "%PYDIR%pythonw.exe" "%~dp0run.py"
    ) else (
        start "" "%NEWS_RADAR_PYTHON%" "%~dp0run.py"
    )
    exit /b 0
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0run.py"
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 (
    start "" python "%~dp0run.py"
    exit /b 0
)

echo 未找到 Python。请先安装 Python 3.10+（勾选 Add python.exe to PATH），
echo 或设置环境变量 NEWS_RADAR_PYTHON 指向 python.exe；普通用户可直接下载安装版。
pause
exit /b 1