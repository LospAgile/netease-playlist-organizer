# -*- coding: utf-8 -*-
"""Agent 免 Key 协同精分 CLI：导出低置信度/指定范围曲目，并强校验回写 Agent 的语义分类结果。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.server import apply_agent_classifications, export_songs_for_agent


def cmd_export(args: argparse.Namespace) -> None:
    payload = export_songs_for_agent(
        scope=args.scope,
        limit=args.limit,
        with_lyrics=not args.no_lyrics,
    )
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(
            f"已导出 {payload['exported_count']} / {payload['total_candidates']} 首待精分曲目至 {out_path}"
        )
    else:
        print(text)


def cmd_apply(args: argparse.Namespace) -> None:
    if args.input == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(args.input).read_text(encoding="utf-8")

    data = json.loads(raw)
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        print("输入 JSON 必须为数组或包含 items 数组的对象。", file=sys.stderr)
        sys.exit(1)

    res = apply_agent_classifications(
        items,
        force_locked=args.force_locked,
        source_label=args.source,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Agent 零 API Key 协同精分工具（导出待精分曲目 / 强校验回写分类结果）"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export", help="导出待精分曲目与当前分类方案定义")
    p_exp.add_argument(
        "--scope",
        default="low_confidence",
        help="筛选范围：low_confidence（默认）| all_unlocked | unclassified | bucket:<bucket_id>",
    )
    p_exp.add_argument("--limit", type=int, default=80, help="单次导出曲目上限（默认 80，最多 300）")
    p_exp.add_argument("--no-lyrics", action="store_true", help="不附带歌词摘要以节省上下文")
    p_exp.add_argument("-o", "--output", help="输出 JSON 文件路径（省略则打印到标准输出）")
    p_exp.set_defaults(func=cmd_export)

    p_app = sub.add_parser("apply", help="将 Agent 精分结果回写到本地分类库")
    p_app.add_argument(
        "-i",
        "--input",
        required=True,
        help='输入 JSON 文件路径（或 "-" 从标准输入读取），格式：{"items":[{"id":123,"bucket_id":"...","language":"...","mood":"...","genre":"...","reason":"..."}]}',
    )
    p_app.add_argument("--force-locked", action="store_true", help="强制覆盖手动锁定曲目（默认跳过）")
    p_app.add_argument("--source", default="agent", help="写入的来源标识（默认 agent）")
    p_app.set_defaults(func=cmd_apply)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
