# -*- coding: utf-8 -*-
"""歌单自动整理工具本地 FastAPI 后端服务（Python 3.9+ 兼容，防冲空、安全短链、红心保护、线程隔离）。"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel

from app.classifier import knowledge as kb
from app.classifier.engine import PlaylistClassifier
from app.providers.netease import NeteaseProvider
from app.store import LocalStore

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"

store = LocalStore(ROOT_DIR)
provider = NeteaseProvider(store.session_file)

app = FastAPI(title="歌单自动整理器 · Netease Playlist Organizer", version="1.1.0")

_sync_lock = threading.Lock()
_sync_state: Dict[str, Any] = {
    "running": False,
    "started_at": None,
    "finished_at": None,
    "current_bucket": None,
    "done_buckets": 0,
    "total_buckets": 0,
    "results": [],
    "error": None,
}

LANG_ORDER = list(kb.VALID_LANGUAGES)
MOOD_ORDER = list(kb.VALID_MOODS)
GENRE_ORDER = list(kb.VALID_GENRES)
TAG_ORDER = ["影视OST", "怀旧金曲", "沉底老歌", "现场与翻唱", "近年新歌"]

ALLOWED_NETEASE_DOMAINS = ("163.com", "163cn.tv")


def _is_allowed_netease_host(hostname: Optional[str]) -> bool:
    """校验主机名是否在网易云白名单域名（163.com / 163cn.tv 及其子域）内。"""
    if not hostname:
        return False
    host = hostname.lower().strip(".")
    for dom in ALLOWED_NETEASE_DOMAINS:
        if host == dom or host.endswith("." + dom):
            return True
    return False


def _extract_id_from_netease_url(url: str) -> Optional[int]:
    """从标准网易云歌单 URL 中提取歌单 ID。"""
    parsed = urlparse(url)
    if not _is_allowed_netease_host(parsed.hostname):
        return None
    # 兼容 hash 路由（如 https://music.163.com/#/playlist?id=3778678）与标准查询参数
    for candidate in (url, parsed.query, parsed.fragment, parsed.path):
        if not candidate:
            continue
        m = re.search(r"(?:[?&]|^)id=(\d{4,})", candidate)
        if m:
            return int(m.group(1))
        m2 = re.search(r"/playlist/(\d{4,})", candidate)
        if m2:
            return int(m2.group(1))
    return None


def _resolve_short_netease_url(short_url: str, max_hops: int = 6) -> str:
    """在 163cn.tv / 163.com 白名单域名内安全追踪重定向，防止 SSRF 或跨站跳转。"""
    sess = provider.create_worker_session(copy_cookies=False)
    current = short_url
    try:
        for _ in range(max_hops):
            parsed = urlparse(current)
            if parsed.scheme not in ("http", "https") or not _is_allowed_netease_host(parsed.hostname):
                raise ValueError(f"短链跳转目标不在网易云白名单域名内: {parsed.hostname or current}")
            if _extract_id_from_netease_url(current) is not None:
                return current
            resp = sess.get(current, allow_redirects=False, timeout=10)
            loc = resp.headers.get("Location") or resp.headers.get("location")
            if resp.status_code in (301, 302, 303, 307, 308) and loc:
                next_url = urljoin(current, loc.strip())
                next_host = urlparse(next_url).hostname
                if not _is_allowed_netease_host(next_host):
                    raise ValueError(f"短链重定向被安全拦截（非网易云域名）: {next_host}")
                current = next_url
                continue
            # 某些分享落地页会在 HTML meta/script 中给出完整 music.163.com/playlist?id= 链接
            if resp.status_code == 200 and resp.text:
                m = re.search(
                    r"https?://(?:[a-z0-9-]+\.)?163\.com/[^\s\"'<>]*(?:playlist\?[^\s\"'<>]*id=\d+|/playlist/\d+)",
                    resp.text,
                    re.I,
                )
                if m:
                    return m.group(0)
            break
    finally:
        sess.close()
    return current


def extract_playlist_id(raw: Any) -> int:
    """
    安全提取网易云歌单 ID：
    1. 纯数字输入（^\d{5,}$）直接识别；
    2. 含 163.com / 163cn.tv 链接时直接解析或白名单内追踪短链重定向；
    3. 严禁从任意中文标题文案或非网易云链接中误抓数字。
    """
    text = str(raw or "").strip()
    if not text:
        raise ValueError("请输入网易云歌单分享链接或纯数字歌单 ID")

    # 1. 纯数字歌单 ID
    if re.fullmatch(r"\d{5,}", text):
        return int(text)

    # 2. 提取文本中的 URL 并严格校验白名单域名
    urls = re.findall(r"https?://[^\s<>\"'，。！？；、）】]+", text, re.I)
    netease_urls = []
    for u in urls:
        cleaned = u.rstrip(").,;!?]}'\"")
        if _is_allowed_netease_host(urlparse(cleaned).hostname):
            netease_urls.append(cleaned)

    if not netease_urls:
        # 兼容不带协议头的纯网易云域名路径（如 music.163.com/playlist?id=... 或 163cn.tv/xxxx）
        bare = re.findall(
            r"\b(?:(?:y\.)?music\.163\.com|163cn\.tv)/[^\s<>\"'，。！？；、）】]+",
            text,
            re.I,
        )
        netease_urls = [f"https://{b.rstrip(').,;!?]}')}" for b in bare]

    if not netease_urls:
        raise ValueError(
            "未识别到有效的网易云歌单链接（支持 music.163.com / y.music.163.com / 163cn.tv）或纯数字歌单 ID"
        )

    last_err: Optional[Exception] = None
    for u in netease_urls:
        pid = _extract_id_from_netease_url(u)
        if pid is not None:
            return pid
        try:
            final_url = _resolve_short_netease_url(u)
            pid = _extract_id_from_netease_url(final_url)
            if pid is not None:
                return pid
        except Exception as exc:
            last_err = exc

    if last_err:
        raise ValueError(f"解析网易云分享短链失败：{last_err}")
    raise ValueError("链接中未找到歌单 ID（请确认粘贴的是歌单链接而非单曲链接）")


def _song_year(publish_time: Optional[int]) -> str:
    if not publish_time or publish_time <= 0:
        return "-"
    try:
        return str(datetime.fromtimestamp(publish_time / 1000).year)
    except Exception:
        return "-"


def _needs_lyric_enrichment(song: Dict[str, Any]) -> bool:
    """判断单曲是否需要补拉歌词以精确区分语种（双语港乐 / 纯数字歌名 / 双语明星英文歌）。"""
    arts = song.get("artists") or []
    name = (song.get("name") or "").strip()
    arts_lower = {a.lower() for a in arts}

    # 1. 香港/粤语双语歌手
    if any(a in kb.HK_ARTISTS for a in arts):
        return True
    # 2. 纯数字或无汉字无字母歌名（例如 99 - TizzyT）
    if name and not re.search(r"[\u4e00-\u9fffA-Za-z\u3040-\u30ff\uac00-\ud7af]", name):
        return True
    # 3. 歌名无汉字但歌手含中文，或华语英文艺名歌手（TizzyT 等）唱非汉字歌名
    has_han_name = bool(re.search(r"[\u4e00-\u9fff]", name))
    if not has_han_name and (
        bool(re.search(r"[\u4e00-\u9fff]", " ".join(arts)))
        or bool(arts_lower & kb.CHINESE_ENGLISH_NAME_LOWER)
    ):
        return True
    # 4. K-Pop / 双语外语艺人唱无韩文/无假名的拉丁歌名（例如 ROSÉ APT. / BTS Dynamite / G-DRAGON TAKE ME / Shakira / Céline Dion）
    bilingual_stars = {"shakira", "céline dion", "celine dion", "camila cabello"}
    if not has_han_name and not re.search(r"[\uac00-\ud7af\u3040-\u30ff]", name):
        if (arts_lower & kb.KPOP_UPBEAT_LOWER) or (arts_lower & kb.KR_BALLAD_LOWER) or (arts_lower & bilingual_stars):
            return True
    return False


def enrich_lyrics_for_songs(songs: List[Dict[str, Any]]) -> int:
    """使用 threading.local() 线程隔离 Session 并发补齐关键歌曲歌词，5 线程 + 退避重试。"""
    lyrics_cache = store.get_lyrics_cache()
    need = []
    for s in songs:
        sid = str(s["id"])
        if sid in lyrics_cache:
            continue
        if _needs_lyric_enrichment(s):
            need.append(int(s["id"]))

    if not need:
        return 0

    thread_local = threading.local()
    created_sessions: List[Any] = []
    sess_lock = threading.Lock()

    def _get_thread_session():
        sess = getattr(thread_local, "session", None)
        if sess is None:
            sess = provider.create_worker_session(copy_cookies=False)
            thread_local.session = sess
            with sess_lock:
                created_sessions.append(sess)
        return sess

    def _fetch(tid: int) -> Tuple[str, str]:
        sess = _get_thread_session()
        for attempt in range(2):
            try:
                return str(tid), provider.fetch_song_lyric(tid, session=sess)
            except Exception:
                if attempt == 0:
                    time.sleep(0.35)
        return str(tid), ""

    fetched = 0
    try:
        with ThreadPoolExecutor(max_workers=5) as ex:
            for fut in as_completed(ex.submit(_fetch, tid) for tid in need):
                sid, lrc = fut.result()
                if lrc:
                    lyrics_cache[sid] = lrc
                    fetched += 1
    finally:
        for sess in created_sessions:
            try:
                sess.close()
            except Exception:
                pass

    store.save_lyrics_cache(lyrics_cache)
    return fetched


def _current_playlist() -> Tuple[Dict[str, Any], Optional[int], Optional[Dict[str, Any]]]:
    cfg = store.get_buckets_config()
    pid = cfg.get("source_playlist_id")
    if not pid:
        return cfg, None, None
    return cfg, int(pid), store.get_playlist(pid)


def _build_enriched_songs() -> List[Dict[str, Any]]:
    _, _, pl = _current_playlist()
    songs = (pl or {}).get("songs") or []
    cls_map = store.get_classifications()
    total_len = len(songs)
    dust_threshold = int(total_len * 0.7)

    out = []
    for idx, s in enumerate(songs):
        entry = cls_map.get(str(s["id"])) or {}
        is_dusty = total_len >= 20 and idx >= dust_threshold
        tags = list(entry.get("tags") or [])
        if is_dusty and "沉底老歌" not in tags:
            tags.append("沉底老歌")
        artists_str = " / ".join(s.get("artists") or [])
        album_str = s.get("album") or ""
        out.append(
            {
                "id": int(s["id"]),
                "order": idx + 1,
                "is_dusty": is_dusty,
                "name": s.get("name") or "",
                "artists": artists_str,
                "album": album_str,
                "year": _song_year(s.get("publishTime")),
                "pop": s.get("pop") or 0,
                "alia": (s.get("alia") or [])[:1],
                "bucket_id": entry.get("bucket_id") or "unclassified",
                "language": entry.get("language") or "国语",
                "mood": entry.get("mood") or "抒情治愈",
                "genre": entry.get("genre") or "流行",
                "tags": tags,
                "source": entry.get("source") or "",
                "locked": bool(entry.get("locked")),
                "reason": entry.get("reason") or "",
            }
        )
    return out


def _matches(
    item: Dict[str, Any],
    *,
    bucket: str = "all",
    language: str = "all",
    mood: str = "all",
    genre: str = "all",
    tag: str = "all",
    q_low: str = "",
    ignore_dim: Optional[str] = None,
) -> bool:
    if ignore_dim != "bucket" and bucket != "all" and item["bucket_id"] != bucket:
        return False
    if ignore_dim != "language" and language != "all" and item["language"] != language:
        return False
    if ignore_dim != "mood" and mood != "all" and item["mood"] != mood:
        return False
    if ignore_dim != "genre" and genre != "all" and item["genre"] != genre:
        return False
    if ignore_dim != "tag" and tag != "all" and tag not in item["tags"]:
        return False
    if q_low:
        hay = f"{item['name']} {item['artists']} {item['album']}".lower()
        if q_low not in hay:
            return False
    return True


def _sort_facet_items(counter: Counter, order_list: List[str]) -> List[Dict[str, Any]]:
    order_map = {k: i for i, k in enumerate(order_list)}
    keys = sorted(counter.keys(), key=lambda k: (order_map.get(k, 999), -counter[k]))
    return [{"value": k, "count": counter[k]} for k in keys if counter[k] > 0]


def _compute_facets(
    all_items: List[Dict[str, Any]],
    *,
    bucket: str,
    language: str,
    mood: str,
    genre: str,
    tag: str,
    q_low: str,
) -> Dict[str, Any]:
    lang_c, mood_c, genre_c, tag_c = Counter(), Counter(), Counter(), Counter()
    lang_total = mood_total = genre_total = tag_total = 0

    for it in all_items:
        if _matches(it, bucket=bucket, language=language, mood=mood, genre=genre, tag=tag, q_low=q_low, ignore_dim="language"):
            lang_c[it["language"]] += 1
            lang_total += 1
        if _matches(it, bucket=bucket, language=language, mood=mood, genre=genre, tag=tag, q_low=q_low, ignore_dim="mood"):
            mood_c[it["mood"]] += 1
            mood_total += 1
        if _matches(it, bucket=bucket, language=language, mood=mood, genre=genre, tag=tag, q_low=q_low, ignore_dim="genre"):
            genre_c[it["genre"]] += 1
            genre_total += 1
        if _matches(it, bucket=bucket, language=language, mood=mood, genre=genre, tag=tag, q_low=q_low, ignore_dim="tag"):
            tag_total += 1
            for t in it["tags"]:
                tag_c[t] += 1

    return {
        "language": {"total": lang_total, "options": _sort_facet_items(lang_c, LANG_ORDER)},
        "mood": {"total": mood_total, "options": _sort_facet_items(mood_c, MOOD_ORDER)},
        "genre": {"total": genre_total, "options": _sort_facet_items(genre_c, GENRE_ORDER)},
        "tag": {"total": tag_total, "options": _sort_facet_items(tag_c, TAG_ORDER)},
    }


def _import_and_classify_playlist(pid: int, use_llm: bool = False) -> Dict[str, Any]:
    """严格先拉取并确认非空，再更新 source_playlist_id 与本地缓存，避免失败冲空已有工作区。"""
    cfg = store.get_buckets_config()
    old_pl = store.get_playlist(pid)
    old_ids = {s["id"] for s in (old_pl or {}).get("songs") or []}

    # 第一步：拉取并校验业务码与非空（失败直接抛异常，绝不改动当前 source_playlist_id）
    new_pl = provider.fetch_playlist_tracks(pid)
    songs = new_pl.get("songs") or []
    if not songs:
        raise RuntimeError(
            "未拉取到任何歌曲：该歌单可能设为私密，或当前网络被网易云拦截。请先在右上角登录后再点「一键导入我的红心歌单」。"
        )

    # 第二步：确认成功后再持久化配置与歌单缓存
    cfg["source_playlist_id"] = pid
    store.save_buckets_config(cfg)
    store.save_playlist(new_pl)
    new_count = sum(1 for s in songs if s["id"] not in old_ids)

    lyrics_fetched = enrich_lyrics_for_songs(songs)
    clf = PlaylistClassifier(cfg, store.get_llm_config())
    cls_map = clf.classify_all(
        songs,
        store.get_classifications(),
        store.get_lyrics_cache(),
        use_llm=use_llm,
        only_unclassified=True,
    )
    store.save_classifications(cls_map)

    return {
        "ok": True,
        "playlist_id": pid,
        "playlist_name": new_pl.get("name"),
        "total_songs": len(songs),
        "new_songs": new_count,
        "lyrics_fetched": lyrics_fetched,
    }


# ---------- Pydantic 请求模型（全量使用 Optional/List 兼容 Python 3.9） ----------

class SongPatchBody(BaseModel):
    bucket_id: Optional[str] = None
    language: Optional[str] = None
    mood: Optional[str] = None
    genre: Optional[str] = None


class RefreshBody(BaseModel):
    playlist_input: Optional[str] = None
    use_llm: bool = False


class BucketRenameItem(BaseModel):
    id: str
    name: str
    description: Optional[str] = None


class BucketsUpdateBody(BaseModel):
    default_privacy: bool = True
    buckets: List[BucketRenameItem]


class LLMConfigBody(BaseModel):
    enabled: bool = False
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"


class SyncExecuteBody(BaseModel):
    privacy: bool = True
    bucket_ids: Optional[List[str]] = None


class CustomSyncBody(BaseModel):
    playlist_name: str = "· 随心听"
    mode: str = "replace"
    privacy: bool = True
    bucket: str = "all"
    language: str = "all"
    mood: str = "all"
    genre: str = "all"
    tag: str = "all"
    q: str = ""


class CookieLoginBody(BaseModel):
    cookie: str


# ---------- 页面入口 ----------

@app.get("/", response_class=HTMLResponse)
def index_page():
    html_file = STATIC_DIR / "index.html"
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


# ---------- 核心数据与组合筛选接口 ----------

@app.get("/api/overview")
def api_overview():
    cfg, pid, pl = _current_playlist()
    songs = (pl or {}).get("songs") or []
    cls_map = store.get_classifications()
    cnt = Counter()
    manual_count = 0
    for s in songs:
        entry = cls_map.get(str(s["id"]))
        if entry:
            cnt[entry.get("bucket_id", "unclassified")] += 1
            if entry.get("locked"):
                manual_count += 1
        else:
            cnt["unclassified"] += 1

    buckets_out = []
    total = len(songs) or 1
    for b in cfg.get("buckets") or []:
        c = cnt[b["id"]]
        buckets_out.append({**b, "count": c, "percent": round(c / total * 100, 1) if songs else 0.0})

    llm_cfg = store.get_llm_config()
    return {
        "has_playlist": bool(songs),
        "scheme_name": cfg.get("scheme_name", "方案B · 克制五分法"),
        "default_privacy": cfg.get("default_privacy", True),
        "source_playlist": {
            "id": pid,
            "name": (pl or {}).get("name") or "尚未导入歌单",
            "track_count": len(songs),
            "updated_at": (pl or {}).get("updated_at"),
        },
        "manual_locked_count": manual_count,
        "buckets": buckets_out,
        "account": provider.get_login_status(),
        "llm": {
            "enabled": bool(llm_cfg.get("enabled")),
            "base_url": llm_cfg.get("base_url") or "https://api.deepseek.com/v1",
            "model": llm_cfg.get("model") or "deepseek-chat",
            "has_key": bool(llm_cfg.get("api_key")),
        },
        "options": {
            "languages": LANG_ORDER,
            "moods": MOOD_ORDER,
            "genres": GENRE_ORDER,
            "tags": TAG_ORDER,
        },
    }


@app.get("/api/songs")
def api_songs(
    bucket: str = Query(default="all"),
    language: str = Query(default="all"),
    mood: str = Query(default="all"),
    genre: str = Query(default="all"),
    tag: str = Query(default="all"),
    q: str = Query(default=""),
    sort: str = Query(default="recent"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=60, ge=10, le=200),
):
    all_items = _build_enriched_songs()
    q_low = q.strip().lower()

    matched = [
        it
        for it in all_items
        if _matches(it, bucket=bucket, language=language, mood=mood, genre=genre, tag=tag, q_low=q_low)
    ]
    facets = _compute_facets(
        all_items, bucket=bucket, language=language, mood=mood, genre=genre, tag=tag, q_low=q_low
    )

    if sort == "dust":
        matched.sort(key=lambda x: x["order"], reverse=True)
    elif sort == "pop":
        matched.sort(key=lambda x: x["pop"], reverse=True)
    elif sort == "year_asc":
        matched.sort(key=lambda x: x["year"] if x["year"] != "-" else "9999")
    else:
        matched.sort(key=lambda x: x["order"])

    total_matched = len(matched)
    start = (page - 1) * page_size
    page_items = matched[start : start + page_size]

    return {
        "total": total_matched,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total_matched + page_size - 1) // page_size),
        "facets": facets,
        "items": page_items,
    }


@app.patch("/api/songs/{song_id}/bucket")
def api_update_song_meta(song_id: int, body: SongPatchBody):
    cfg = store.get_buckets_config()
    if body.bucket_id:
        valid = {b["id"] for b in (cfg.get("buckets") or [])}
        if body.bucket_id not in valid:
            raise HTTPException(status_code=400, detail="无效的歌单分类 ID")
    if body.language and body.language not in kb.VALID_LANGUAGES:
        raise HTTPException(status_code=400, detail="无效的语种选项")
    if body.mood and body.mood not in kb.VALID_MOODS:
        raise HTTPException(status_code=400, detail="无效的情绪选项")
    if body.genre and body.genre not in kb.VALID_GENRES:
        raise HTTPException(status_code=400, detail="无效的曲风选项")

    entry = store.update_song_bucket(
        song_id,
        bucket_id=body.bucket_id,
        language=body.language,
        mood=body.mood,
        genre=body.genre,
        reason="手动微调",
    )
    return {"ok": True, "song_id": song_id, "classification": entry}


# ---------- 导入、刷新与一键拉取我的红心歌单 ----------

@app.post("/api/playlist/refresh")
def api_refresh_playlist(body: RefreshBody):
    cfg = store.get_buckets_config()
    pid = cfg.get("source_playlist_id")
    if body.playlist_input:
        try:
            pid = extract_playlist_id(body.playlist_input)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if not pid:
        raise HTTPException(status_code=400, detail="请先粘贴你的网易云歌单链接或 ID，或登录后一键加载红心歌单")

    try:
        return _import_and_classify_playlist(int(pid), use_llm=body.use_llm)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取网易云歌单失败: {exc}")


@app.post("/api/playlist/load_my_liked")
def api_load_my_liked(use_llm: bool = Query(default=False)):
    status = provider.get_login_status()
    if not status.get("logged_in"):
        raise HTTPException(status_code=401, detail="请先登录网易云音乐")
    playlists = provider.list_user_playlists()
    liked = next((p for p in playlists if p.get("specialType") == 5), None)
    if not liked:
        raise HTTPException(status_code=404, detail="未在当前账号下找到「我喜欢的音乐」歌单，请手动粘贴歌单链接")
    try:
        return _import_and_classify_playlist(int(liked["id"]), use_llm=use_llm)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取红心歌单失败: {exc}")


@app.post("/api/config/buckets")
def api_update_buckets(body: BucketsUpdateBody):
    cfg = store.get_buckets_config()
    cfg["default_privacy"] = body.default_privacy
    by_id = {item.id: item for item in body.buckets}
    for b in cfg.get("buckets") or []:
        if b["id"] in by_id:
            new_name = by_id[b["id"]].name.strip()
            if new_name:
                b["name"] = new_name
            if by_id[b["id"]].description is not None:
                b["description"] = by_id[b["id"]].description.strip()
    store.save_buckets_config(cfg)
    return {"ok": True, "config": cfg}


@app.post("/api/config/llm")
def api_update_llm(body: LLMConfigBody):
    cur = store.get_llm_config()
    api_key = body.api_key.strip() if body.api_key.strip() else cur.get("api_key", "")
    new_cfg = {
        "enabled": body.enabled,
        "base_url": body.base_url.strip() or "https://api.deepseek.com/v1",
        "api_key": api_key,
        "model": body.model.strip() or "deepseek-chat",
    }
    store.save_llm_config(new_cfg)
    return {"ok": True, "enabled": new_cfg["enabled"], "has_key": bool(api_key)}


# ---------- 网易云扫码登录与 Cookie 直连 ----------

@app.post("/api/netease/qr/create")
def api_qr_create():
    try:
        return provider.create_qr_login()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"申请扫码二维码失败: {exc}")


@app.get("/api/netease/qr/check")
def api_qr_check(unikey: str = Query(...)):
    try:
        return provider.check_qr_login(unikey)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"检查扫码状态失败: {exc}")


@app.post("/api/netease/cookie_login")
def api_cookie_login(body: CookieLoginBody):
    try:
        account = provider.login_with_cookie(body.cookie)
        return {"ok": True, "account": account}
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Cookie 登录异常: {exc}")


@app.post("/api/netease/logout")
def api_logout():
    provider.clear_session()
    return {"ok": True}


# ---------- 固定五分歌单同步（含 specialType == 5 红心源歌单保护） ----------

def _collect_bucket_song_ids() -> Tuple[Dict[str, Any], Dict[str, List[int]]]:
    cfg, _, pl = _current_playlist()
    songs = (pl or {}).get("songs") or []
    cls_map = store.get_classifications()
    grouped: Dict[str, List[int]] = {b["id"]: [] for b in (cfg.get("buckets") or [])}
    for s in songs:
        bid = (cls_map.get(str(s["id"])) or {}).get("bucket_id")
        if bid in grouped:
            grouped[bid].append(int(s["id"]))
    return cfg, grouped


@app.get("/api/sync/preview")
def api_sync_preview(privacy: bool = Query(default=True)):
    status = provider.get_login_status()
    if not status.get("logged_in"):
        raise HTTPException(status_code=401, detail="请先登录网易云音乐")

    cfg, grouped = _collect_bucket_song_ids()
    existing_playlists = provider.list_user_playlists()
    by_name = {pl["name"]: pl for pl in existing_playlists}

    plan = []
    for b in cfg.get("buckets") or []:
        target_ids = grouped.get(b["id"]) or []
        matched = by_name.get(b["name"])
        if matched and matched.get("specialType") == 5:
            plan.append(
                {
                    "bucket_id": b["id"],
                    "name": b["name"],
                    "action": "blocked_liked",
                    "blocked": True,
                    "block_reason": "安全拦截：该名称与「我喜欢的音乐」红心源歌单重名，禁止写入，请先改名",
                    "existing_playlist_id": matched["id"],
                    "existing_count": matched.get("trackCount", 0),
                    "target_total": len(target_ids),
                    "will_add": 0,
                    "will_skip": len(target_ids),
                    "privacy": bool(matched.get("privacy", 0) == 10),
                }
            )
        elif matched:
            existing_ids = set(provider.get_playlist_track_ids(matched["id"]))
            to_add = [tid for tid in target_ids if tid not in existing_ids]
            plan.append(
                {
                    "bucket_id": b["id"],
                    "name": b["name"],
                    "action": "update",
                    "blocked": False,
                    "existing_playlist_id": matched["id"],
                    "existing_count": len(existing_ids),
                    "target_total": len(target_ids),
                    "will_add": len(to_add),
                    "will_skip": len(target_ids) - len(to_add),
                    "privacy": bool(matched.get("privacy", 0) == 10),
                }
            )
        else:
            plan.append(
                {
                    "bucket_id": b["id"],
                    "name": b["name"],
                    "action": "create",
                    "blocked": False,
                    "existing_playlist_id": None,
                    "existing_count": 0,
                    "target_total": len(target_ids),
                    "will_add": len(target_ids),
                    "will_skip": 0,
                    "privacy": privacy,
                }
            )

    return {"account": status, "plan": plan}


def _run_sync_worker(privacy: bool, bucket_ids: Optional[List[str]]) -> None:
    global _sync_state
    try:
        cfg, grouped = _collect_bucket_song_ids()
        buckets = cfg.get("buckets") or []
        if bucket_ids:
            selected = set(bucket_ids)
            buckets = [b for b in buckets if b["id"] in selected]

        existing_playlists = provider.list_user_playlists()
        by_name = {pl["name"]: pl for pl in existing_playlists}

        _sync_state["total_buckets"] = len(buckets)
        _sync_state["done_buckets"] = 0
        _sync_state["results"] = []

        for b in buckets:
            _sync_state["current_bucket"] = b["name"]
            target_ids = grouped.get(b["id"]) or []
            if not target_ids:
                _sync_state["results"].append(
                    {"name": b["name"], "action": "跳过空分类", "added": 0, "skipped": 0, "errors": []}
                )
                _sync_state["done_buckets"] += 1
                continue

            matched = by_name.get(b["name"])
            if matched and matched.get("specialType") == 5:
                _sync_state["results"].append(
                    {
                        "bucket_id": b["id"],
                        "name": b["name"],
                        "playlist_id": matched["id"],
                        "action": "安全拦截",
                        "added": 0,
                        "skipped": len(target_ids),
                        "errors": ["禁止向「我喜欢的音乐」源歌单（specialType=5）写入，请修改目标歌单名"],
                    }
                )
                _sync_state["done_buckets"] += 1
                continue

            if matched:
                pid = matched["id"]
                action = "复用已有歌单"
            else:
                created = provider.create_playlist(b["name"], privacy=privacy)
                pid = created["id"]
                action = "新建隐私歌单" if privacy else "新建公开歌单"
                time.sleep(0.6)

            res = provider.sync_tracks_incremental(pid, target_ids)
            _sync_state["results"].append(
                {
                    "bucket_id": b["id"],
                    "name": b["name"],
                    "playlist_id": pid,
                    "action": action,
                    "added": res["added"],
                    "skipped": res["skipped"],
                    "errors": res["errors"],
                }
            )
            _sync_state["done_buckets"] += 1
            time.sleep(0.6)
    except Exception as exc:
        _sync_state["error"] = str(exc)
    finally:
        _sync_state["running"] = False
        _sync_state["current_bucket"] = None
        _sync_state["finished_at"] = int(time.time())


@app.post("/api/sync/execute")
def api_sync_execute(body: SyncExecuteBody):
    status = provider.get_login_status()
    if not status.get("logged_in"):
        raise HTTPException(status_code=401, detail="请先登录网易云音乐")

    with _sync_lock:
        if _sync_state["running"]:
            raise HTTPException(status_code=409, detail="已有同步任务正在执行中，请稍候")
        _sync_state.update(
            {
                "running": True,
                "started_at": int(time.time()),
                "finished_at": None,
                "current_bucket": "准备中...",
                "done_buckets": 0,
                "total_buckets": 0,
                "results": [],
                "error": None,
            }
        )

    threading.Thread(target=_run_sync_worker, args=(body.privacy, body.bucket_ids), daemon=True).start()
    return {"ok": True}


# ---------- 自定义组合筛选同步（差量先加后删 + specialType==5 保护） ----------

def _run_custom_sync_worker(body: CustomSyncBody, track_ids: List[int]) -> None:
    global _sync_state
    try:
        name = body.playlist_name.strip() or "· 随心听"
        _sync_state["total_buckets"] = 1
        _sync_state["done_buckets"] = 0
        _sync_state["current_bucket"] = name

        existing_playlists = provider.list_user_playlists()
        by_name = {pl["name"]: pl for pl in existing_playlists}
        matched = by_name.get(name)

        if matched and matched.get("specialType") == 5:
            raise RuntimeError("安全拦截：禁止直接修改「我喜欢的音乐」源歌单！")

        if matched:
            pid = matched["id"]
            if body.mode == "replace":
                res = provider.replace_playlist_tracks(pid, track_ids)
                _sync_state["results"] = [
                    {
                        "name": name,
                        "playlist_id": pid,
                        "action": f"差量刷新（新增 {res['added']} 首，清理多余旧曲 {res['removed']} 首）",
                        "added": res["added"],
                        "skipped": res.get("skipped", 0),
                        "errors": res["errors"],
                    }
                ]
            else:
                res = provider.sync_tracks_incremental(pid, track_ids)
                _sync_state["results"] = [
                    {
                        "name": name,
                        "playlist_id": pid,
                        "action": "增量追加至已有歌单",
                        "added": res["added"],
                        "skipped": res["skipped"],
                        "errors": res["errors"],
                    }
                ]
        else:
            created = provider.create_playlist(name, privacy=body.privacy)
            pid = created["id"]
            time.sleep(0.6)
            res = provider.sync_tracks_incremental(pid, track_ids)
            _sync_state["results"] = [
                {
                    "name": name,
                    "playlist_id": pid,
                    "action": "新建隐私歌单" if body.privacy else "新建公开歌单",
                    "added": res["added"],
                    "skipped": res["skipped"],
                    "errors": res["errors"],
                }
            ]
        _sync_state["done_buckets"] = 1
    except Exception as exc:
        _sync_state["error"] = str(exc)
    finally:
        _sync_state["running"] = False
        _sync_state["current_bucket"] = None
        _sync_state["finished_at"] = int(time.time())


@app.post("/api/sync/custom")
def api_sync_custom(body: CustomSyncBody):
    status = provider.get_login_status()
    if not status.get("logged_in"):
        raise HTTPException(status_code=401, detail="请先登录网易云音乐")

    all_items = _build_enriched_songs()
    matched = [
        it
        for it in all_items
        if _matches(
            it,
            bucket=body.bucket,
            language=body.language,
            mood=body.mood,
            genre=body.genre,
            tag=body.tag,
            q_low=body.q.strip().lower(),
        )
    ]
    if not matched:
        raise HTTPException(status_code=400, detail="当前筛选条件没有匹配到任何歌曲")

    track_ids = [it["id"] for it in matched]

    with _sync_lock:
        if _sync_state["running"]:
            raise HTTPException(status_code=409, detail="已有同步任务正在执行中，请稍候")
        _sync_state.update(
            {
                "running": True,
                "started_at": int(time.time()),
                "finished_at": None,
                "current_bucket": body.playlist_name,
                "done_buckets": 0,
                "total_buckets": 1,
                "results": [],
                "error": None,
            }
        )

    threading.Thread(target=_run_custom_sync_worker, args=(body, track_ids), daemon=True).start()
    return {"ok": True, "count": len(track_ids), "playlist_name": body.playlist_name}


@app.get("/api/sync/status")
def api_sync_status():
    return _sync_state


@app.get("/api/export/{bucket_id}", response_class=PlainTextResponse)
def api_export_text(bucket_id: str):
    all_items = _build_enriched_songs()
    lines = [
        f"{it['name']} - {it['artists']}"
        for it in all_items
        if bucket_id == "all" or it["bucket_id"] == bucket_id
    ]
    return PlainTextResponse("\n".join(lines))


@app.get("/api/export_filtered", response_class=PlainTextResponse)
def api_export_filtered(
    bucket: str = Query(default="all"),
    language: str = Query(default="all"),
    mood: str = Query(default="all"),
    genre: str = Query(default="all"),
    tag: str = Query(default="all"),
    q: str = Query(default=""),
):
    all_items = _build_enriched_songs()
    q_low = q.strip().lower()
    lines = [
        f"{it['name']} - {it['artists']}"
        for it in all_items
        if _matches(it, bucket=bucket, language=language, mood=mood, genre=genre, tag=tag, q_low=q_low)
    ]
    return PlainTextResponse("\n".join(lines))
