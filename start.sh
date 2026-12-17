#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[首次运行] 正在检测 Python 3.9+ 环境并创建虚拟环境..."
  if ! command -v python3 >/dev/null 2>&1; then
    echo "未检测到 python3，请先安装 Python 3.9 及以上版本。"
    exit 1
  fi
  if ! python3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
    echo "当前 python3 版本低于 3.9，请升级到 Python 3.9 及以上版本。"
    exit 1
  fi
  if ! python3 -m venv .venv; then
    echo "创建虚拟环境失败。Ubuntu/Debian 系统请先执行: sudo apt install python3-venv"
    exit 1
  fi
fi

if ! ./.venv/bin/python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
  echo "当前 .venv 内的 Python 版本低于 3.9，请删除 .venv 目录后重新运行。"
  exit 1
fi

if ! ./.venv/bin/python -c "import fastapi, uvicorn, requests, cryptography, qrcode" >/dev/null 2>&1; then
  echo "正在安装或补全依赖包..."
  if ! ./.venv/bin/python -m pip install -r requirements.txt -q; then
    echo "默认源安装失败，正在尝试使用国内清华镜像源安装依赖..."
    ./.venv/bin/python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  fi
  if ! ./.venv/bin/python -c "import fastapi, uvicorn, requests, cryptography, qrcode" >/dev/null 2>&1; then
    echo "依赖完整性校验失败，请删除 .venv 目录后重试。"
    exit 1
  fi
fi

exec ./.venv/bin/python run.py "$@"
