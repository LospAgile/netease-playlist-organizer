# -*- coding: utf-8 -*-
"""本地 JSON 数据仓储：管理配置、歌单缓存、歌词缓存、分类结果与人工微调。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


class LocalStore:
    """本地文件持久化管理器。"""

    def __init__(self, root_dir: Path):
        self.root_dir = root_dir
        self.config_dir = root_dir / "config"
        self.data_dir = root_dir / "data"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self.buckets_file = self.config_dir / "buckets.json"
        self.llm_config_file = self.config_dir / "llm_config.json"
        self.lyrics_file = self.data_dir / "lyrics_cache.json"
        self.classifications_file = self.data_dir / "classifications.json"
        self.session_file = self.data_dir / "session.json"

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    # ---------- 歌单方案配置 ----------

    def get_buckets_config(self) -> dict[str, Any]:
        return self._read_json(self.buckets_file, {})

    def save_buckets_config(self, cfg: dict[str, Any]) -> None:
        self._write_json(self.buckets_file, cfg)

    # ---------- LLM 配置（可选，用于新歌自动 AI 分类） ----------

    def get_llm_config(self) -> dict[str, Any]:
        return self._read_json(
            self.llm_config_file,
            {
                "enabled": False,
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "",
                "model": "deepseek-chat",
            },
        )

    def save_llm_config(self, cfg: dict[str, Any]) -> None:
        self._write_json(self.llm_config_file, cfg)

    # ---------- 源歌单缓存 ----------

    def playlist_file(self, playlist_id: int | str) -> Path:
        return self.data_dir / f"playlist_{playlist_id}.json"

    def get_playlist(self, playlist_id: int | str) -> dict[str, Any] | None:
        return self._read_json(self.playlist_file(playlist_id), None)

    def save_playlist(self, playlist_data: dict[str, Any]) -> None:
        pid = playlist_data["playlist_id"]
        self._write_json(self.playlist_file(pid), playlist_data)

    # ---------- 歌词特征缓存 ----------

    def get_lyrics_cache(self) -> dict[str, str]:
        return self._read_json(self.lyrics_file, {})

    def save_lyrics_cache(self, cache: dict[str, str]) -> None:
        self._write_json(self.lyrics_file, cache)

    # ---------- 分类结果持久化 ----------

    def get_classifications(self) -> dict[str, dict[str, Any]]:
        """返回以 str(song_id) 为键的分类映射字典。"""
        return self._read_json(self.classifications_file, {})

    def save_classifications(self, items: dict[str, dict[str, Any]]) -> None:
        self._write_json(self.classifications_file, items)

    def update_song_bucket(
        self,
        song_id: int | str,
        bucket_id: str | None = None,
        language: str | None = None,
        mood: str | None = None,
        genre: str | None = None,
        reason: str = "手动微调",
    ) -> dict[str, Any]:
        """保存用户手动微调的分类或多维标签，并标记 locked 防止后续覆盖。"""
        all_items = self.get_classifications()
        sid = str(song_id)
        entry = all_items.get(sid, {})
        if bucket_id:
            entry["bucket_id"] = bucket_id
        if language:
            entry["language"] = language
        if mood:
            entry["mood"] = mood
        if genre:
            entry["genre"] = genre
        entry.update(
            {
                "source": "manual",
                "locked": True,
                "reason": reason,
                "updated_at": int(time.time()),
            }
        )
        all_items[sid] = entry
        self.save_classifications(all_items)
        return entry
