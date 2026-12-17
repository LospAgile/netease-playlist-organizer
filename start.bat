@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [首次运行] 正在创建独立 Python 虚拟环境并安装依赖...
    set "PY_CMD="
    python --version >nul 2>&1 && set "PY_CMD=python"
    if "%PY_CMD%"=="" (
        py -3 --version >nul 2>&1 && set "PY_CMD=py -3"
    )
    if "%PY_CMD%"=="" (
        echo 未检测到可用的 Python 3，请先从 https://www.python.org/downloads/ 安装 Python 3.9+，安装时勾选 Add Python to PATH。
        pause
        exit /b 1
    )
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo 创建虚拟环境失败，请检查 Python 安装是否完整。
        pause
        exit /b 1
    )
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
)

.\.venv\Scripts\python.exe run.py --port 8765
pause
