# -*- coding: utf-8 -*-
"""网易云音乐 Provider：封装 weapi 加密、手机扫码登录、歌单/歌词拉取与幂等增量写入。"""
from __future__ import annotations

import base64
import io
import json
import os
import time
from pathlib import Path
from typing import Any

import qrcode
import qrcode.image.svg
import requests
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .base import MusicProvider

PRESET_KEY = b"0CoJUm6Qyw8W8jud"
IV = b"0102030405060708"
PUBKEY_HEX = (
    "00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7b725152b3ab17a"
    "876aea8a5aa76d2e417629ec4ee341f56135fccf695280104e0312ecbda92557c93870114a"
    "f6c9d05c4f7f0c3685b7a46bee255932575cce10b424d813cfe4875d3e82047b97ddef5274"
    "1d546b8e289dc6935b3ece0462db0a22b8e7"
)
RSA_E = 0x10001
BASE62 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def _aes_cbc_encrypt(text: bytes, key: bytes) -> bytes:
    """AES-128-CBC + PKCS7 加密并返回 Base64 字节串。"""
    padder = padding.PKCS7(128).padder()
    padded = padder.update(text) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.CBC(IV))
    encryptor = cipher.encryptor()
    return base64.b64encode(encryptor.update(padded) + encryptor.finalize())


def weapi_encrypt(payload: dict[str, Any]) -> dict[str, str]:
    """按网易云 weapi 规范加密请求体。"""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sec_key = "".join(BASE62[b % 62] for b in os.urandom(16)).encode("ascii")
    params = _aes_cbc_encrypt(_aes_cbc_encrypt(raw, PRESET_KEY), sec_key).decode("ascii")
    rev_num = int.from_bytes(sec_key[::-1], "big")
    enc_sec_key = format(pow(rev_num, RSA_E, int(PUBKEY_HEX, 16)), "0256x")
    return {"params": params, "encSecKey": enc_sec_key}


class NeteaseProvider(MusicProvider):
    """网易云音乐适配器实现。"""

    platform_name = "netease"

    def __init__(self, session_file: Path):
        self.session_file = session_file
        self.http = requests.Session()
        self.http.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                ),
                "Referer": "https://music.163.com/",
                "Origin": "https://music.163.com",
            }
        )
        self._load_session()

    def _load_session(self) -> None:
        """从本地加载已保存的登录 Cookie。"""
        if not self.session_file.exists():
            return
        try:
            saved = json.loads(self.session_file.read_text(encoding="utf-8"))
            cookies = saved.get("cookies") or {}
            for k, v in cookies.items():
                self.http.cookies.set(k, v, domain=".music.163.com")
        except Exception:
            pass

    def _save_session(self) -> None:
        """将当前会话 Cookie 持久化到本地文件（不上传任何第三方）。"""
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        cookies_dict = {c.name: c.value for c in self.http.cookies}
        payload = {
            "platform": self.platform_name,
            "updated_at": int(time.time()),
            "cookies": cookies_dict,
        }
        self.session_file.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def clear_session(self) -> None:
        """退出登录并清除本地会话文件。"""
        self.http.cookies.clear()
        if self.session_file.exists():
            self.session_file.unlink()

    def _csrf(self) -> str:
        """提取当前会话中的 __csrf 令牌。"""
        return self.http.cookies.get("__csrf") or ""

    def _post_weapi(self, path: str, payload: dict[str, Any], timeout: int = 15) -> dict[str, Any]:
        """发送 weapi POST 请求并自动带上 csrf_token。"""
        csrf = self._csrf()
        body = dict(payload)
        body.setdefault("csrf_token", csrf)
        url = f"https://music.163.com{path}"
        if csrf and "csrf_token=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}csrf_token={csrf}"
        resp = self.http.post(url, data=weapi_encrypt(body), timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    # ---------- 扫码登录（type=3 新通道）与 Cookie 直连 ----------

    def create_qr_login(self) -> dict[str, Any]:
        """申请新版 type=3 扫码登录 unikey 并生成纯矢量 SVG 二维码。"""
        # 补齐标准网页端环境 Cookie，降低触发 8821 风险
        if not self.http.cookies.get("os"):
            self.http.cookies.set("os", "pc", domain=".music.163.com")
            self.http.cookies.set("appver", "3.0.18", domain=".music.163.com")
        res = self._post_weapi("/weapi/login/qrcode/unikey", {"type": 3})
        unikey = res.get("unikey")
        if not unikey:
            raise RuntimeError(f"获取扫码 unikey 失败: {res}")
        qr_url = f"https://music.163.com/login?codekey={unikey}"
        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(qr_url)
        qr.make(fit=True)
        img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
        buf = io.BytesIO()
        img.save(buf)
        svg_str = buf.getvalue().decode("utf-8")
        return {
            "unikey": unikey,
            "qr_url": qr_url,
            "qr_svg": svg_str,
        }

    def check_qr_login(self, unikey: str) -> dict[str, Any]:
        """轮询扫码登录状态：800过期 / 801待扫码 / 802待确认 / 803成功 / 8821风控。"""
        res = self._post_weapi(
            "/weapi/login/qrcode/client/login",
            {"type": 3, "key": unikey, "noCheckToken": True},
        )
        code = res.get("code")
        if code == 803:
            self._save_session()
            status = self.get_login_status()
            return {"code": 803, "message": "登录成功", "account": status}
        return {
            "code": code,
            "message": res.get("message") or "",
            "nickname": res.get("nickname") or "",
            "avatar": res.get("avatarUrl") or "",
        }

    def login_with_cookie(self, raw_cookie: str) -> dict[str, Any]:
        """支持用户粘贴纯 MUSIC_U 值或完整 Cookie 字符串直连登录（零扫码风控）。"""
        text = (raw_cookie or "").strip()
        if not text:
            raise ValueError("请粘贴 MUSIC_U 或完整 Cookie 内容")

        parsed: dict[str, str] = {}
        if "=" in text:
            for part in text.replace("\n", ";").split(";"):
                part = part.strip()
                if "=" in part:
                    k, v = part.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip('"')
                    if k:
                        parsed[k] = v
        else:
            # 用户直接粘贴了纯 MUSIC_U 的值
            parsed["MUSIC_U"] = text.strip('"')

        if not parsed.get("MUSIC_U"):
            raise ValueError("未检测到 MUSIC_U 字段，请确认复制的是 music.163.com 下的 MUSIC_U")

        # 写入会话并验证账号有效性
        self.http.cookies.clear()
        parsed.setdefault("os", "pc")
        parsed.setdefault("appver", "3.0.18")
        for k, v in parsed.items():
            self.http.cookies.set(k, v, domain=".music.163.com")

        # 若未提供 __csrf，访问一次官网主页自动补齐
        if not self.http.cookies.get("__csrf"):
            try:
                self.http.get("https://music.163.com/", timeout=10)
            except Exception:
                pass

        status = self.get_login_status()
        if not status.get("logged_in"):
            self.http.cookies.clear()
            raise PermissionError("Cookie 验证失败或已过期，请确认已在浏览器登录 music.163.com 后重新复制 MUSIC_U")

        self._save_session()
        return status

    def get_login_status(self) -> dict[str, Any]:
        """检查本地 Cookie 是否有效并返回当前账号信息。"""
        if not self.http.cookies.get("MUSIC_U"):
            return {"logged_in": False}
        try:
            res = self._post_weapi("/weapi/w/nuser/account/get", {})
            profile = res.get("profile")
            account = res.get("account")
            if profile and account:
                return {
                    "logged_in": True,
                    "user_id": profile.get("userId") or account.get("id"),
                    "nickname": profile.get("nickname"),
                    "avatar_url": profile.get("avatarUrl"),
                }
        except Exception:
            pass
        return {"logged_in": False}

    # ---------- 歌单与歌词读取 ----------

    def fetch_playlist_tracks(self, playlist_id: str | int) -> dict[str, Any]:
        """拉取指定歌单的全部曲目元数据（支持公开与已登录私密歌单）。"""
        pid = int(str(playlist_id).strip())
        # 优先尝试 v6 公开/会话接口，兼容全量 trackIds
        resp = self.http.get(
            f"https://music.163.com/api/v6/playlist/detail?id={pid}", timeout=20
        )
        resp.raise_for_status()
        detail = resp.json()
        pl = detail.get("playlist") or {}
        track_ids = [item["id"] for item in (pl.get("trackIds") or [])]

        # 若登录态下需要通过 weapi 拉取私密歌单
        if not track_ids and self.http.cookies.get("MUSIC_U"):
            detail = self._post_weapi(
                "/weapi/v6/playlist/detail", {"id": pid, "n": 1000, "s": 8}
            )
            pl = detail.get("playlist") or {}
            track_ids = [item["id"] for item in (pl.get("trackIds") or [])]

        songs: list[dict[str, Any]] = []
        batch_size = 300
        for i in range(0, len(track_ids), batch_size):
            batch = track_ids[i : i + batch_size]
            r = self.http.post(
                "https://music.163.com/api/v3/song/detail",
                data={"c": json.dumps([{"id": tid} for tid in batch])},
                timeout=20,
            )
            r.raise_for_status()
            for s in r.json().get("songs") or []:
                songs.append(
                    {
                        "id": s.get("id"),
                        "name": s.get("name"),
                        "artists": [
                            a.get("name") for a in (s.get("ar") or []) if a.get("name")
                        ],
                        "artist_ids": [
                            a.get("id") for a in (s.get("ar") or []) if a.get("id")
                        ],
                        "album": (s.get("al") or {}).get("name"),
                        "publishTime": s.get("publishTime"),
                        "dt": s.get("dt"),
                        "pop": s.get("pop"),
                        "alia": s.get("alia") or [],
                        "tns": s.get("tns") or [],
                        "fee": s.get("fee"),
                    }
                )
            if i + batch_size < len(track_ids):
                time.sleep(0.25)

        return {
            "playlist_id": pid,
            "name": pl.get("name") or f"歌单_{pid}",
            "trackCount": pl.get("trackCount") or len(songs),
            "fetched_trackIds_count": len(track_ids),
            "fetched_songs_count": len(songs),
            "updated_at": int(time.time()),
            "songs": songs,
        }

    def fetch_song_lyric(self, song_id: int) -> str:
        """获取单首歌曲歌词纯文本（用于高精度语种与纯音乐识别）。"""
        resp = self.http.get(
            f"https://music.163.com/api/song/lyric?id={song_id}&lv=1", timeout=10
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("nolyric"):
            return "__NOLYRIC__"
        return (data.get("lrc") or {}).get("lyric") or ""

    # ---------- 歌单管理与增量写入 ----------

    def list_user_playlists(self) -> list[dict[str, Any]]:
        """获取当前登录用户创建的全部歌单列表。"""
        status = self.get_login_status()
        if not status.get("logged_in"):
            raise PermissionError("尚未登录网易云音乐，请先扫码登录。")
        uid = status["user_id"]
        res = self._post_weapi(
            "/weapi/user/playlist",
            {"uid": uid, "limit": 200, "offset": 0, "includeVideo": False},
        )
        result = []
        for pl in res.get("playlist") or []:
            creator = pl.get("creator") or {}
            if creator.get("userId") == uid:
                result.append(
                    {
                        "id": pl.get("id"),
                        "name": pl.get("name"),
                        "trackCount": pl.get("trackCount", 0),
                        "privacy": pl.get("privacy", 0),
                        "specialType": pl.get("specialType", 0),
                    }
                )
        return result

    def get_playlist_track_ids(self, playlist_id: str | int) -> list[int]:
        """拉取指定歌单当前已有的全部歌曲 ID，用于幂等去重。"""
        pid = int(playlist_id)
        res = self._post_weapi(
            "/weapi/v6/playlist/detail", {"id": pid, "n": 1000, "s": 0}
        )
        pl = res.get("playlist") or {}
        return [item["id"] for item in (pl.get("trackIds") or [])]

    def create_playlist(self, name: str, privacy: bool = True) -> dict[str, Any]:
        """在当前账号下创建新歌单（privacy=True 表示隐私歌单 privacy='10'）。"""
        res = self._post_weapi(
            "/weapi/playlist/create",
            {
                "name": name,
                "privacy": "10" if privacy else "0",
                "type": "NORMAL",
            },
        )
        if res.get("code") != 200:
            raise RuntimeError(f"创建歌单「{name}」失败: {res}")
        pl = res.get("playlist") or {}
        return {
            "id": res.get("id") or pl.get("id"),
            "name": pl.get("name") or name,
            "privacy": 10 if privacy else 0,
        }

    def sync_tracks_incremental(
        self, playlist_id: str | int, target_track_ids: list[int]
    ) -> dict[str, Any]:
        """幂等增量写入歌曲到目标歌单（分批 50 首 + 限速 + 自动去重）。"""
        pid = int(playlist_id)
        existing = set(self.get_playlist_track_ids(pid))
        # 过滤已存在歌曲并保持去重顺序；倒序分批写入使最新收藏排在顶部
        seen = set()
        to_add: list[int] = []
        for tid in target_track_ids:
            if tid not in existing and tid not in seen:
                seen.add(tid)
                to_add.append(tid)

        if not to_add:
            return {"playlist_id": pid, "added": 0, "skipped": len(target_track_ids), "errors": []}

        # 网易云 add 接口会把传入歌曲插到歌单顶部，因此反向分批写入可维持原收藏顺序
        to_add_ordered = list(reversed(to_add))
        added = 0
        errors: list[str] = []
        batch_size = 50

        for i in range(0, len(to_add_ordered), batch_size):
            batch = to_add_ordered[i : i + batch_size]
            try:
                res = self._post_weapi(
                    "/weapi/playlist/manipulate/tracks",
                    {
                        "op": "add",
                        "pid": pid,
                        "trackIds": json.dumps(batch),
                        "imme": "true",
                    },
                    timeout=20,
                )
                if res.get("code") in (200, 502):
                    # 502 表示部分曲目已存在，视为幂等成功
                    added += len(batch)
                else:
                    errors.append(f"批次 {i // batch_size + 1} 返回异常: {res}")
            except Exception as exc:
                errors.append(f"批次 {i // batch_size + 1} 请求失败: {exc}")

            if i + batch_size < len(to_add_ordered):
                time.sleep(0.8)

        return {
            "playlist_id": pid,
            "added": added,
            "skipped": len(target_track_ids) - len(to_add),
            "errors": errors,
        }

    def replace_playlist_tracks(
        self, playlist_id: str | int, target_track_ids: list[int]
    ) -> dict[str, Any]:
        """覆写刷新指定歌单（仅用于「· 随心听」临时场景歌单：先清旧曲，再写入新筛选组合）。"""
        pid = int(playlist_id)
        existing = self.get_playlist_track_ids(pid)
        errors: list[str] = []
        removed = 0
        batch_size = 50

        # 1. 分批移除旧曲
        for i in range(0, len(existing), batch_size):
            batch = existing[i : i + batch_size]
            try:
                res = self._post_weapi(
                    "/weapi/playlist/manipulate/tracks",
                    {
                        "op": "del",
                        "pid": pid,
                        "trackIds": json.dumps(batch),
                        "imme": "true",
                    },
                    timeout=20,
                )
                if res.get("code") == 200:
                    removed += len(batch)
                else:
                    errors.append(f"清理旧曲批次 {i // batch_size + 1} 异常: {res}")
            except Exception as exc:
                errors.append(f"清理旧曲批次 {i // batch_size + 1} 失败: {exc}")
            if i + batch_size < len(existing):
                time.sleep(0.6)

        if existing:
            time.sleep(0.6)

        # 2. 写入新组合曲目
        dedup_ids: list[int] = []
        seen = set()
        for tid in target_track_ids:
            if tid not in seen:
                seen.add(tid)
                dedup_ids.append(tid)

        added = 0
        for i in range(0, len(dedup_ids), batch_size):
            batch = list(reversed(dedup_ids))[i : i + batch_size]
            try:
                res = self._post_weapi(
                    "/weapi/playlist/manipulate/tracks",
                    {
                        "op": "add",
                        "pid": pid,
                        "trackIds": json.dumps(batch),
                        "imme": "true",
                    },
                    timeout=20,
                )
                if res.get("code") in (200, 502):
                    added += len(batch)
                else:
                    errors.append(f"写入新曲批次 {i // batch_size + 1} 异常: {res}")
            except Exception as exc:
                errors.append(f"写入新曲批次 {i // batch_size + 1} 失败: {exc}")
            if i + batch_size < len(dedup_ids):
                time.sleep(0.7)

        return {
            "playlist_id": pid,
            "removed": removed,
            "added": added,
            "errors": errors,
        }
