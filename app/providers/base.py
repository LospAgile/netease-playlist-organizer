# -*- coding: utf-8 -*-
"""音乐平台 Provider 抽象层，预留网易云、QQ音乐、酷狗等多平台适配能力。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class MusicProvider(ABC):
    """音乐平台适配器抽象基类。"""

    platform_name: str = "base"

    @abstractmethod
    def get_login_status(self) -> dict[str, Any]:
        """检查当前本地登录状态并返回账号信息。"""

    @abstractmethod
    def fetch_playlist_tracks(self, playlist_id: str | int) -> dict[str, Any]:
        """拉取指定歌单的完整曲目元数据。"""

    @abstractmethod
    def list_user_playlists(self) -> list[dict[str, Any]]:
        """获取当前登录用户已创建的歌单列表。"""

    @abstractmethod
    def create_playlist(self, name: str, privacy: bool = True) -> dict[str, Any]:
        """创建新歌单（默认隐私歌单，避免弄乱主页）。"""

    @abstractmethod
    def sync_tracks_incremental(
        self, playlist_id: str | int, target_track_ids: list[int]
    ) -> dict[str, Any]:
        """幂等增量添加歌曲到目标歌单（自动跳过已存在曲目）。"""
