# -*- coding: utf-8 -*-
"""本地 JSON 数据仓储 v2.0：兼容冻结打包路径、多歌单合并工作区、并发安全原子写入与 0600 权限。"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


class LocalStore:
    """本地文件持久化管理器（区分只读打包资源目录 bundle_dir 与可写运行目录 runtime_dir）。"""

    def __init__(self, runtime_dir: Path, bundle_dir: Optional[Path] = None):
        self.runtime_dir = runtime_dir
        self.bundle_dir = bundle_dir or runtime_dir
        self.root_dir = runtime_dir

        self.bundle_config_dir = self.bundle_dir / "config"
        self.runtime_config_dir = self.runtime_dir / "config"
        self.data_dir = self.runtime_dir / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # 只读默认模板（位于仓库/打包资源内，运行时永不修改）
        self.default_buckets_file = self.bundle_config_dir / "buckets.json"
        self.templates_file = self.bundle_config_dir / "templates.json"

        # 运行时可写数据（全部落在 data/ 下，被 .gitignore 忽略）
        self.runtime_buckets_file = self.data_dir / "buckets_config.json"
        self.workspace_file = self.data_dir / "workspace.json"
        self.lyrics_file = self.data_dir / "lyrics_cache.json"
        self.classifications_file = self.data_dir / "classifications.json"
        self.session_file = self.data_dir / "session.json"

        # 兼容 v1.x 的 config/llm_config.json 路径，优先读 data/llm_config.json
        self.llm_config_file = self.data_dir / "llm_config.json"
        self.legacy_llm_config_file = self.runtime_config_dir / "llm_config.json"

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
        if os.name == "posix":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass

    @classmethod
    def _write_json(cls, path: Path, data: Any, private: bool = False) -> None:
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

    # ---------- 预设分类模板（只读） ----------

    def get_templates(self) -> List[Dict[str, Any]]:
        data = self._read_json(self.templates_file, {"templates": []})
        return data.get("templates") or []

    # ---------- 歌单方案配置（运行时写入 data/buckets_config.json） ----------

    def get_buckets_config(self) -> Dict[str, Any]:
        if self.runtime_buckets_file.exists():
            cfg = self._read_json(self.runtime_buckets_file, None)
            if isinstance(cfg, dict) and cfg.get("buckets"):
                return cfg
        return self._read_json(self.default_buckets_file, {})

    def save_buckets_config(self, cfg: Dict[str, Any]) -> None:
        self._write_json(self.runtime_buckets_file, cfg, private=False)

    # ---------- LLM 配置（POSIX 下 0600 保护） ----------

    def get_llm_config(self) -> Dict[str, Any]:
        default = {
            "enabled": False,
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "",
            "model": "deepseek-chat",
        }
        if self.llm_config_file.exists():
            return self._read_json(self.llm_config_file, default)
        if self.legacy_llm_config_file.exists():
            return self._read_json(self.legacy_llm_config_file, default)
        return default

    def save_llm_config(self, cfg: Dict[str, Any]) -> None:
        self._write_json(self.llm_config_file, cfg, private=True)

    # ---------- 工作区曲库（支持单歌单 & 多歌单合并去重） ----------

    def get_workspace(self) -> Optional[Dict[str, Any]]:
        """读取当前工作区（优先读 v2.0 合并工作区，兼容 v1.x 单歌单缓存）。"""
        ws = self._read_json(self.workspace_file, None)
        if isinstance(ws, dict) and ws.get("songs"):
            return ws
        # 向下兼容旧版单歌单缓存
        cfg = self.get_buckets_config()
        pid = cfg.get("source_playlist_id")
        if pid:
            pl = self.get_playlist(pid)
            if isinstance(pl, dict) and pl.get("songs"):
                return {
                    "mode": "single",
                    "name": pl.get("name") or f"歌单_{pid}",
                    "source_playlists": [
                        {
                            "id": int(pid),
                            "name": pl.get("name") or f"歌单_{pid}",
                            "raw_count": len(pl.get("songs") or []),
                        }
                    ],
                    "raw_total_count": len(pl.get("songs") or []),
                    "dedup_removed_count": 0,
                    "duplicate_examples": [],
                    "updated_at": pl.get("updated_at") or int(time.time()),
                    "songs": pl.get("songs") or [],
                }
        return None

    def save_workspace(self, workspace_data: Dict[str, Any]) -> None:
        self._write_json(self.workspace_file, workspace_data, private=False)

    # ---------- 单歌单缓存（保留兼容） ----------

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
