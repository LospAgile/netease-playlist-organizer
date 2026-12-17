#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[首次运行] 正在创建独立 Python 虚拟环境并安装依赖..."
  if ! command -v python3 >/dev/null 2>&1; then
    echo "未检测到 python3，请先安装 Python 3.9 及以上版本。"
    exit 1
  fi
  if ! python3 -m venv .venv; then
    echo "创建虚拟环境失败。Ubuntu/Debian 系统请先执行: sudo apt install python3-venv"
    exit 1
  fi
  if ! ./.venv/bin/python -m pip install -r requirements.txt -q; then
    echo "默认源安装失败，正在尝试使用国内清华镜像源安装依赖..."
    ./.venv/bin/python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  fi
fi

./.venv/bin/python run.py --port 8765
