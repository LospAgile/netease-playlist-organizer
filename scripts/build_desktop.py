# -*- coding: utf-8 -*-
"""免环境单文件打包脚本：使用 PyInstaller 生成开箱即用的桌面单文件可执行程序。"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("未安装 PyInstaller，正在安装...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    sep = ";" if os.name == "nt" else ":"
    app_name = "NeteasePlaylistOrganizer"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        app_name,
        "--add-data",
        f"{ROOT / 'app' / 'static'}{sep}app/static",
        "--add-data",
        f"{ROOT / 'config' / 'buckets.json'}{sep}config",
        "--add-data",
        f"{ROOT / 'config' / 'templates.json'}{sep}config",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols",
        "--hidden-import",
        "uvicorn.protocols.http",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan",
        "--hidden-import",
        "uvicorn.lifespan.on",
        str(ROOT / "run.py"),
    ]

    print("开始打包:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))

    # 同步拷贝一份 extension/ 到 dist/ 下，方便打包发布成完整开箱压缩包
    dist_ext = ROOT / "dist" / "extension"
    if dist_ext.exists():
        shutil.rmtree(dist_ext)
    shutil.copytree(ROOT / "extension", dist_ext)

    ext = ".exe" if os.name == "nt" else ""
    out_bin = ROOT / "dist" / f"{app_name}{ext}"
    print(f"\n打包完成 ({platform.system()}): {out_bin}")
    print(f"配套浏览器插件已同步至: {dist_ext}")


if __name__ == "__main__":
    main()
