@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [首次运行] 正在创建独立 Python 虚拟环境并安装依赖...
    python -m venv .venv
    if errorlevel 1 (
        echo 创建虚拟环境失败，请先确认已安装 Python 3.10+ 并加入 PATH。
        pause
        exit /b 1
    )
    .\.venv\Scripts\python.exe -m pip install --upgrade pip -q
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
)

.\.venv\Scripts\python.exe run.py --port 8765
pause
