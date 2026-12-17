@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto :check_deps

echo [首次运行] 正在检测本机 Python 环境...
set "PY_CMD="
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=python"
    goto :create_venv
)

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py -3"
    goto :create_venv
)

echo 未检测到可用的 Python 3.9 及以上版本。
echo 请先从 https://www.python.org/downloads/ 安装 Python 3.9+，安装时务必勾选 Add Python to PATH。
pause
exit /b 1

:create_venv
echo 正在使用 %PY_CMD% 创建独立虚拟环境 .venv ...
%PY_CMD% -m venv .venv
if errorlevel 1 (
    echo 创建虚拟环境失败，请检查 Python 安装是否完整。
    pause
    exit /b 1
)

:check_deps
.\.venv\Scripts\python.exe -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if errorlevel 1 (
    echo 当前 .venv 内的 Python 版本低于 3.9，请删除 .venv 目录后重新运行。
    pause
    exit /b 1
)

.\.venv\Scripts\python.exe -c "import fastapi, uvicorn, requests, cryptography, qrcode" >nul 2>&1
if not errorlevel 1 goto :run_app

echo 正在安装或补全依赖包...
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -q
if errorlevel 1 (
    echo 默认源安装失败，正在尝试使用国内清华镜像源安装依赖...
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if errorlevel 1 (
        echo 依赖安装失败，请检查网络或关闭全局代理后重试。
        pause
        exit /b 1
    )
)

.\.venv\Scripts\python.exe -c "import fastapi, uvicorn, requests, cryptography, qrcode" >nul 2>&1
if errorlevel 1 (
    echo 依赖完整性校验仍未通过，请删除 .venv 后重新运行。
    pause
    exit /b 1
)

:run_app
.\.venv\Scripts\python.exe run.py %*
pause
