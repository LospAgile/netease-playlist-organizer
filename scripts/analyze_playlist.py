# -*- coding: utf-8 -*-
"""命令行歌单拉取、歌词补齐、四维打标与画像分析工具（防冲空：拉取成功后再落盘 source_playlist_id）。"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.classifier.engine import PlaylistClassifier
from app.providers.netease import NeteaseProvider
from app.server import enrich_lyrics_for_songs, extract_playlist_id
from app.store import LocalStore


def _decade_label(publish_time: Optional[int]) -> str:
    if not publish_time or publish_time <= 0:
        return "未知"
    try:
        y = datetime.fromtimestamp(publish_time / 1000).year
        if y < 1980:
            return "1970s及以前"
        if y < 1990:
            return "1980s"
        if y < 2000:
            return "1990s"
        if y < 2010:
            return "2000s"
        if y < 2020:
            return "2010s"
        return "2020s"
    except Exception:
        return "未知"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="拉取网易云歌单、补齐关键歌词特征并输出四维智能画像分析报告"
    )
    parser.add_argument("playlist", help="网易云歌单分享链接（含 163cn.tv 短链）或纯数字歌单 ID")
    parser.add_argument("--use-llm", action="store_true", help="使用 config/llm_config.json 中配置的兼容大模型精分")
    parser.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 格式输出结构化摘要")
    args = parser.parse_args()

    pid = extract_playlist_id(args.playlist)
    store = LocalStore(ROOT)
    provider = NeteaseProvider(store.session_file)
    cfg = store.get_buckets_config()

    # 严格先拉取成功且曲目非空，再更新运行时 source_playlist_id（写入 data/buckets_config.json，不修改 config/buckets.json）
    pl = provider.fetch_playlist_tracks(pid)
    songs = pl.get("songs") or []
    if not songs:
        print("未能拉取到歌曲，请确认歌单为公开状态，或先在本地 Web 控制台登录网易云后再试。", file=sys.stderr)
        sys.exit(1)

    cfg["source_playlist_id"] = pid
    store.save_buckets_config(cfg)
    store.save_playlist(pl)

    lyrics_fetched = enrich_lyrics_for_songs(songs)
    clf = PlaylistClassifier(cfg, store.get_llm_config())
    cls_map = clf.classify_all(
        songs,
        store.get_classifications(),
        store.get_lyrics_cache(),
        use_llm=args.use_llm,
        only_unclassified=False,
    )
    store.save_classifications(cls_map)

    lang_c = Counter(cls_map[str(s["id"])]["language"] for s in songs)
    mood_c = Counter(cls_map[str(s["id"])]["mood"] for s in songs)
    genre_c = Counter(cls_map[str(s["id"])]["genre"] for s in songs)
    bucket_c = Counter(cls_map[str(s["id"])]["bucket_id"] for s in songs)
    artist_c = Counter((s.get("artists") or ["未知"])[0] for s in songs)
    decade_c = Counter(_decade_label(s.get("publishTime")) for s in songs)
    ost_cnt = sum(1 for s in songs if "影视OST" in (cls_map[str(s["id"])].get("tags") or []))

    summary = {
        "playlist_id": pid,
        "playlist_name": pl.get("name"),
        "total_songs": len(songs),
        "lyrics_newly_fetched": lyrics_fetched,
        "ost_count": ost_cnt,
        "top_artists": artist_c.most_common(15),
        "decades": dict(decade_c),
        "languages": lang_c.most_common(),
        "moods": mood_c.most_common(),
        "genres": genre_c.most_common(),
        "scheme_b_buckets": [
            {"id": b["id"], "name": b["name"], "count": bucket_c[b["id"]]}
            for b in (cfg.get("buckets") or [])
        ],
    }

    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return

    total = len(songs)
    print(f"歌单名称: {pl.get('name')} (ID: {pid}) | 有效曲目: {total} 首 | 新补歌词: {lyrics_fetched} 首")
    print(f"影视/剧集 OST 曲目: {ost_cnt} 首 ({ost_cnt / total * 100:.1f}%)")
    print("\n【语种分布】")
    for k, v in lang_c.most_common():
        print(f"  - {k}: {v} 首 ({v / total * 100:.1f}%)")
    print("\n【情绪氛围分布】")
    for k, v in mood_c.most_common():
        print(f"  - {k}: {v} 首 ({v / total * 100:.1f}%)")
    print("\n【方案 B 五大固定歌单分布】")
    for b in cfg.get("buckets") or []:
        c = bucket_c[b["id"]]
        print(f"  - {b['name']}: {c} 首 ({c / total * 100:.1f}%)")
    print("\n【Top 12 高频歌手】")
    print("  " + " / ".join(f"{a}({c})" for a, c in artist_c.most_common(12)))


if __name__ == "__main__":
    main()
