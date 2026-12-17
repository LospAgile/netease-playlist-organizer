# -*- coding: utf-8 -*-
"""本地 JSON 数据仓储：只读默认模板 + 运行时 data/ 隔离 + 并发安全原子写入 + 敏感文件 0600 权限。"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional


class LocalStore:
    """本地文件持久化管理器。"""

    def __init__(self, root_dir: Path):
        self.root_dir = root_dir
        self.config_dir = root_dir / "config"
        self.data_dir = root_dir / "data"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # config/buckets.json 作为只读默认模板保留（不污染 Git 状态），运行时修改统一写入 data/buckets_config.json
        self.default_buckets_file = self.config_dir / "buckets.json"
        self.runtime_buckets_file = self.data_dir / "buckets_config.json"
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
    def _chmod_private(path: Path) -> None:
        """在 POSIX 系统上将敏感配置文件权限收紧为 0600。"""
        if os.name == "posix":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass

    @classmethod
    def _write_json(cls, path: Path, data: Any, private: bool = False) -> None:
        """使用 PID + 线程 ID 隔离的临时文件进行原子写入，避免并发覆盖。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_name = f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp = path.with_name(tmp_name)
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        try:
            tmp.write_text(payload, encoding="utf-8")
            if private:
                cls._chmod_private(tmp)
            tmp.replace(path)
            if private:
                cls._chmod_private(path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    # ---------- 歌单方案配置（运行时写入 data/buckets_config.json） ----------

    def get_buckets_config(self) -> Dict[str, Any]:
        if self.runtime_buckets_file.exists():
            cfg = self._read_json(self.runtime_buckets_file, None)
            if isinstance(cfg, dict) and cfg.get("buckets"):
                return cfg
        return self._read_json(self.default_buckets_file, {})

    def save_buckets_config(self, cfg: Dict[str, Any]) -> None:
        self._write_json(self.runtime_buckets_file, cfg, private=False)

    # ---------- LLM 配置（可选，POSIX 下 0600 保护） ----------

    def get_llm_config(self) -> Dict[str, Any]:
        return self._read_json(
            self.llm_config_file,
            {
                "enabled": False,
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "",
                "model": "deepseek-chat",
            },
        )

    def save_llm_config(self, cfg: Dict[str, Any]) -> None:
        self._write_json(self.llm_config_file, cfg, private=True)

    # ---------- 源歌单缓存 ----------

    def playlist_file(self, playlist_id: int | str) -> Path:
        return self.data_dir / f"playlist_{playlist_id}.json"

    def get_playlist(self, playlist_id: int | str) -> Optional[Dict[str, Any]]:
        return self._read_json(self.playlist_file(playlist_id), None)

    def save_playlist(self, playlist_data: Dict[str, Any]) -> None:
        pid = playlist_data["playlist_id"]
        self._write_json(self.playlist_file(pid), playlist_data, private=False)

    # ---------- 歌词特征缓存 ----------

    def get_lyrics_cache(self) -> Dict[str, str]:
        return self._read_json(self.lyrics_file, {})

    def save_lyrics_cache(self, cache: Dict[str, str]) -> None:
        self._write_json(self.lyrics_file, cache, private=False)

    # ---------- 分类结果持久化 ----------

    def get_classifications(self) -> Dict[str, Dict[str, Any]]:
        return self._read_json(self.classifications_file, {})

    def save_classifications(self, items: Dict[str, Dict[str, Any]]) -> None:
        self._write_json(self.classifications_file, items, private=False)

    def update_song_bucket(
        self,
        song_id: int | str,
        bucket_id: Optional[str] = None,
        language: Optional[str] = None,
        mood: Optional[str] = None,
        genre: Optional[str] = None,
        reason: str = "手动微调",
    ) -> Dict[str, Any]:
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
