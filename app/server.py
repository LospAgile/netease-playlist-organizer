# -*- coding: utf-8 -*-
"""歌单自动整理工具本地 FastAPI 后端服务 v2.0（全账号多歌单合并去重、动态分类模板、浏览器插件桥接、PyInstaller 兼容）。"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel

from app.classifier import knowledge as kb
from app.classifier.engine import PlaylistClassifier
from app.paths import get_bundle_dir, get_runtime_dir
from app.providers.netease import NeteaseProvider
from app.store import LocalStore

RUNTIME_DIR = get_runtime_dir()
BUNDLE_DIR = get_bundle_dir()
STATIC_DIR = BUNDLE_DIR / "app" / "static"

store = LocalStore(RUNTIME_DIR, BUNDLE_DIR)
provider = NeteaseProvider(store.session_file)

app = FastAPI(title="歌单自动整理器 · Netease Playlist Organizer", version="2.0.0")

# 仅允许本机页面与浏览器扩展向本地回环端口发起跨域请求（供 Chrome/Edge 插件一键传递登录态）
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|chrome-extension://.*|moz-extension://.*|extension://.*)$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["*"],
)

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
TAG_ORDER = [
    "深夜氛围", "适合开车", "工作学习", "运动健身", "二次元/游戏",
    "影视OST", "沉底老歌", "怀旧金曲", "翻唱/Live", "近年新歌",
    "变灰不可播", "VIP曲目", "多歌单重复曲"
]

ALLOWED_NETEASE_DOMAINS = ("163.com", "163cn.tv")


def _is_allowed_netease_host(hostname: Optional[str]) -> bool:
    if not hostname:
        return False
    host = hostname.lower().strip(".")
    for dom in ALLOWED_NETEASE_DOMAINS:
        if host == dom or host.endswith("." + dom):
            return True
    return False


def _extract_id_from_netease_url(url: str) -> Optional[int]:
    parsed = urlparse(url)
    if not _is_allowed_netease_host(parsed.hostname):
        return None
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
    text = str(raw or "").strip()
    if not text:
        raise ValueError("请输入网易云歌单分享链接或纯数字歌单 ID")

    if re.fullmatch(r"\d{5,}", text):
        return int(text)

    urls = re.findall(r"https?://[^\s<>\"'，。！？；、）】]+", text, re.I)
    netease_urls = []
    for u in urls:
        cleaned = u.rstrip(").,;!?]}'\"")
        if _is_allowed_netease_host(urlparse(cleaned).hostname):
            netease_urls.append(cleaned)

    if not netease_urls:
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
    arts = song.get("artists") or []
    name = (song.get("name") or "").strip()
    arts_lower = {a.lower() for a in arts}

    if any(a in kb.HK_ARTISTS for a in arts):
        return True
    if name and not re.search(r"[\u4e00-\u9fffA-Za-z\u3040-\u30ff\uac00-\ud7af]", name):
        return True
    has_han_name = bool(re.search(r"[\u4e00-\u9fff]", name))
    if not has_han_name and (
        bool(re.search(r"[\u4e00-\u9fff]", " ".join(arts)))
        or bool(arts_lower & kb.CHINESE_ENGLISH_NAME_LOWER)
    ):
        return True
    bilingual_stars = {"shakira", "céline dion", "celine dion", "camila cabello"}
    if not has_han_name and not re.search(r"[\uac00-\ud7af\u3040-\u30ff]", name):
        if (arts_lower & kb.KPOP_UPBEAT_LOWER) or (arts_lower & kb.KR_BALLAD_LOWER) or (arts_lower & bilingual_stars):
            return True
    return False


def enrich_lyrics_for_songs(songs: List[Dict[str, Any]]) -> int:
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


def _build_enriched_songs() -> List[Dict[str, Any]]:
    ws = store.get_workspace()
    songs = (ws or {}).get("songs") or []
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
        playable = s.get("playable") or ("vip" if s.get("fee") == 1 else "ok")
        if playable == "unavailable" and "变灰不可播" not in tags:
            tags.append("变灰不可播")
        if playable == "vip" and "VIP曲目" not in tags:
            tags.append("VIP曲目")
        from_pls = s.get("from_playlists") or []
        if len(from_pls) > 1 and "多歌单重复曲" not in tags:
            tags.append("多歌单重复曲")

        artists_str = " / ".join(s.get("artists") or [])
        album_str = s.get("album") or ""
        raw_mood = entry.get("mood") or "温暖抒情"
        norm_mood = kb.MOOD_ALIASES.get(raw_mood, raw_mood)
        raw_genre = entry.get("genre") or "流行"
        norm_genre = kb.GENRE_ALIASES.get(raw_genre, raw_genre)
        out.append(
            {
                "id": int(s["id"]),
                "order": idx + 1,
                "is_dusty": is_dusty,
                "playable": playable,
                "from_playlists": from_pls,
                "name": s.get("name") or "",
                "artists": artists_str,
                "album": album_str,
                "year": _song_year(s.get("publishTime")),
                "pop": s.get("pop") or 0,
                "alia": (s.get("alia") or [])[:1],
                "bucket_id": entry.get("bucket_id") or "unclassified",
                "language": entry.get("language") or "国语",
                "mood": norm_mood,
                "genre": norm_genre,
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
        hay = f"{item['name']} {item['artists']} {item['album']} {' '.join(item.get('from_playlists') or [])}".lower()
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


def _import_and_merge_playlists(
    pids: List[int], use_llm: bool = False
) -> Dict[str, Any]:
    """
    拉取 1 个或多个歌单、按歌曲 ID 严格合并去重、生成体检报告并分类。
    安全原则：先完成全部拉取并确认有效曲目非空，再更新运行时工作区与配置，避免失败冲空旧状态。
    """
    unique_pids: List[int] = []
    seen_p = set()
    for p in pids:
        if p not in seen_p:
            seen_p.add(p)
            unique_pids.append(int(p))

    if not unique_pids:
        raise ValueError("请至少提供一个有效的歌单 ID 或链接")

    fetched_list: List[Dict[str, Any]] = []
    for idx, pid in enumerate(unique_pids):
        pl = provider.fetch_playlist_tracks(pid)
        if pl.get("songs"):
            fetched_list.append(pl)
        if idx + 1 < len(unique_pids):
            time.sleep(0.25)

    if not fetched_list:
        raise RuntimeError(
            "未拉取到任何歌曲：目标歌单可能为空、不存在或设为私密（请先登录网易云后再试）。"
        )

    # 合并去重，同时记录每首歌来自哪些原歌单
    merged_songs: List[Dict[str, Any]] = []
    by_song_id: Dict[int, Dict[str, Any]] = {}
    source_meta: List[Dict[str, Any]] = []
    raw_total = 0
    dedup_removed = 0

    for pl in fetched_list:
        pl_name = pl.get("name") or f"歌单_{pl['playlist_id']}"
        pl_songs = pl.get("songs") or []
        raw_total += len(pl_songs)
        source_meta.append(
            {"id": int(pl["playlist_id"]), "name": pl_name, "raw_count": len(pl_songs)}
        )
        store.save_playlist(pl)

        for s in pl_songs:
            sid = int(s["id"])
            if sid in by_song_id:
                dedup_removed += 1
                if pl_name not in by_song_id[sid]["from_playlists"]:
                    by_song_id[sid]["from_playlists"].append(pl_name)
            else:
                copy_song = dict(s)
                copy_song["from_playlists"] = [pl_name]
                by_song_id[sid] = copy_song
                merged_songs.append(copy_song)

    old_ws = store.get_workspace()
    old_ids = {int(s["id"]) for s in (old_ws or {}).get("songs") or []}
    new_count = sum(1 for s in merged_songs if int(s["id"]) not in old_ids)

    dup_examples = [
        {
            "name": s.get("name"),
            "artists": " / ".join(s.get("artists") or []),
            "count": len(s["from_playlists"]),
            "playlists": s["from_playlists"][:4],
        }
        for s in merged_songs
        if len(s["from_playlists"]) > 1
    ][:12]

    ws_name = (
        source_meta[0]["name"]
        if len(source_meta) == 1
        else f"合并歌单（{len(source_meta)} 个歌单去重）"
    )
    workspace = {
        "mode": "single" if len(source_meta) == 1 else "merged",
        "name": ws_name,
        "source_playlists": source_meta,
        "raw_total_count": raw_total,
        "dedup_removed_count": dedup_removed,
        "duplicate_examples": dup_examples,
        "updated_at": int(time.time()),
        "songs": merged_songs,
    }

    # 全部拉取合并成功后再更新配置与工作区缓存
    cfg = store.get_buckets_config()
    cfg["source_playlist_id"] = source_meta[0]["id"]
    cfg["source_playlist_ids"] = [m["id"] for m in source_meta]
    store.save_buckets_config(cfg)
    store.save_workspace(workspace)

    lyrics_fetched = enrich_lyrics_for_songs(merged_songs)
    clf = PlaylistClassifier(cfg, store.get_llm_config())
    cls_map = clf.classify_all(
        merged_songs,
        store.get_classifications(),
        store.get_lyrics_cache(),
        use_llm=use_llm,
        only_unclassified=True,
    )
    store.save_classifications(cls_map)

    return {
        "ok": True,
        "mode": workspace["mode"],
        "playlist_id": source_meta[0]["id"],
        "playlist_name": ws_name,
        "source_playlists": source_meta,
        "raw_total_count": raw_total,
        "total_songs": len(merged_songs),
        "dedup_removed_count": dedup_removed,
        "new_songs": new_count,
        "lyrics_fetched": lyrics_fetched,
    }


def _import_and_classify_playlist(pid: int, use_llm: bool = False) -> Dict[str, Any]:
    return _import_and_merge_playlists([pid], use_llm=use_llm)


# ---------- Pydantic 请求模型（全量使用 Optional/List 兼容 Python 3.9） ----------

class SongPatchBody(BaseModel):
    bucket_id: Optional[str] = None
    language: Optional[str] = None
    mood: Optional[str] = None
    genre: Optional[str] = None


class RefreshBody(BaseModel):
    playlist_input: Optional[str] = None
    use_llm: bool = False


class MergePlaylistsBody(BaseModel):
    playlist_inputs: List[str]
    use_llm: bool = False


class BucketRulesModel(BaseModel):
    languages: Optional[List[str]] = None
    moods: Optional[List[str]] = None
    genres: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    keywords: Optional[List[str]] = None
    fallback: bool = False


class BucketConfigItem(BaseModel):
    id: str
    name: str
    short_name: Optional[str] = None
    color: Optional[str] = None
    description: Optional[str] = None
    rules: Optional[BucketRulesModel] = None


class BucketsUpdateBody(BaseModel):
    default_privacy: bool = True
    scheme_name: Optional[str] = None
    template_id: Optional[str] = None
    buckets: List[BucketConfigItem]
    reclassify: bool = True


class ApplyTemplateBody(BaseModel):
    template_id: str


class LLMConfigBody(BaseModel):
    enabled: bool = False
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"


class SyncExecuteBody(BaseModel):
    privacy: bool = True
    bucket_ids: Optional[List[str]] = None
    name_overrides: Optional[Dict[str, str]] = None


class CustomSyncBody(BaseModel):
    playlist_name: str = "随心听"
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


# ---------- 页面入口与健康检查 ----------

@app.get("/", response_class=HTMLResponse)
def index_page():
    html_file = STATIC_DIR / "index.html"
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


@app.get("/api/ping")
def api_ping():
    """供浏览器插件自动发现正在运行的本地控制台端口。"""
    return {"ok": True, "app": "netease-playlist-organizer", "version": "2.0.0"}


# ---------- 核心概览、歌单体检与模板接口 ----------

def _recommend_template(songs: List[Dict[str, Any]], cls_map: Dict[str, Dict[str, Any]]) -> Dict[str, str]:
    """根据当前歌单的真实语种与流派画像，推荐最贴合的分类模板。"""
    n = len(songs)
    if n < 5:
        return {"template_id": "balanced_zh", "reason": ""}
    lang_cnt: Counter = Counter()
    genre_cnt: Counter = Counter()
    acg_cnt = 0
    for s in songs:
        c = cls_map.get(str(s["id"])) or {}
        lang = c.get("language") or "国语"
        genre = kb.GENRE_ALIASES.get(c.get("genre") or "流行", c.get("genre") or "流行")
        tags = c.get("tags") or []
        lang_cnt[lang] += 1
        genre_cnt[genre] += 1
        if "二次元/游戏" in tags or lang in ("日语", "无歌词"):
            acg_cnt += 1

    en_ratio = lang_cnt["英语"] / n
    foreign_ratio = sum(lang_cnt[x] for x in ("英语", "日语", "韩语", "法语", "西班牙语", "泰语", "其他外语")) / n
    acg_ratio = acg_cnt / n
    rhythm_ratio = sum(genre_cnt[g] for g in ("说唱与Hip-Hop", "电音与EDM", "R&B与灵魂", "摇滚与乐队")) / n

    if acg_ratio >= 0.25:
        return {
            "template_id": "acg_gaming",
            "reason": f"检测到二次元/日音/纯音乐占比约 {round(acg_ratio * 100)}%，推荐切换「二次元与游戏原声版」",
        }
    if en_ratio >= 0.40 or (foreign_ratio >= 0.48 and rhythm_ratio >= 0.22):
        return {
            "template_id": "mood_genre_8",
            "reason": f"检测到欧美与多流派曲目占比约 {round(max(en_ratio, foreign_ratio) * 100)}%，推荐切换「氛围与流派 8 分法」避免全挤在欧美大类里",
        }
    if rhythm_ratio >= 0.35:
        return {
            "template_id": "western_focus",
            "reason": f"检测到说唱/电音/R&B/摇滚占比约 {round(rhythm_ratio * 100)}%，推荐切换「欧美与节奏细分版」或「氛围与流派 8 分法」",
        }
    return {
        "template_id": "balanced_zh",
        "reason": "当前曲库以华语及综合曲风为主，「华语均衡 5 分法」较贴合，也可切到「氛围与流派 8 分法」按场景细拆",
    }


def _ensure_classifications_upgraded() -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """当用户从旧版升级到精细引擎时，自动平滑刷新内置模板规则与未锁定曲目的分类结果（复用本地歌词缓存，不丢登录态与合并歌单）。"""
    cfg = store.get_buckets_config()
    ws = store.get_workspace()
    cls_map = store.get_classifications()
    eng_ver = PlaylistClassifier.ENGINE_VERSION

    # 1. 若当前停留在旧引擎写入的内置模板配置上，自动同步最新模板规则（自定义模板不动）
    cfg_changed = False
    if cfg.get("engine_version", 1) < eng_ver:
        tid = cfg.get("template_id")
        if tid and tid != "custom":
            tpl = next((t for t in store.get_templates() if t["id"] == tid), None)
            if tpl:
                cfg["scheme_name"] = tpl["name"]
                cfg["buckets"] = tpl["buckets"]
        cfg["engine_version"] = eng_ver
        store.save_buckets_config(cfg)
        cfg_changed = True

    # 2. 若工作区已有曲目且存在旧引擎版本的未锁定分类，复用本地歌词缓存瞬时重算
    songs = (ws or {}).get("songs") or []
    if songs:
        needs_upgrade = cfg_changed or any(
            (not cls_map.get(str(s["id"])) or (
                not cls_map[str(s["id"])].get("locked")
                and cls_map[str(s["id"])].get("engine_version", 1) < eng_ver
            ))
            for s in songs
        )
        if needs_upgrade:
            clf = PlaylistClassifier(cfg, store.get_llm_config())
            cls_map = clf.remap_existing_to_current_buckets(
                songs, cls_map, store.get_lyrics_cache()
            )
            store.save_classifications(cls_map)

    return cfg, ws, cls_map


@app.get("/api/overview")
def api_overview():
    cfg, ws, cls_map = _ensure_classifications_upgraded()
    songs = (ws or {}).get("songs") or []
    cnt = Counter()
    manual_count = 0
    unavailable_count = 0
    vip_count = 0

    for s in songs:
        entry = cls_map.get(str(s["id"]))
        if entry:
            cnt[entry.get("bucket_id", "unclassified")] += 1
            if entry.get("locked"):
                manual_count += 1
        else:
            cnt["unclassified"] += 1
        playable = s.get("playable") or ("vip" if s.get("fee") == 1 else "ok")
        if playable == "unavailable":
            unavailable_count += 1
        elif playable == "vip":
            vip_count += 1

    buckets_out = []
    total = len(songs) or 1
    for b in cfg.get("buckets") or []:
        c = cnt[b["id"]]
        buckets_out.append({**b, "count": c, "percent": round(c / total * 100, 1) if songs else 0.0})

    source_pls = (ws or {}).get("source_playlists") or []
    first_pid = source_pls[0]["id"] if source_pls else cfg.get("source_playlist_id")
    rec = _recommend_template(songs, cls_map)

    llm_cfg = store.get_llm_config()
    return {
        "has_playlist": bool(songs),
        "scheme_name": cfg.get("scheme_name", "华语均衡 5 分法"),
        "template_id": cfg.get("template_id", "balanced_zh"),
        "recommended_template": rec,
        "default_privacy": cfg.get("default_privacy", True),
        "source_playlist": {
            "id": first_pid,
            "name": (ws or {}).get("name") or "尚未导入歌单",
            "mode": (ws or {}).get("mode", "single"),
            "source_playlists": source_pls,
            "track_count": len(songs),
            "raw_total_count": (ws or {}).get("raw_total_count", len(songs)),
            "dedup_removed_count": (ws or {}).get("dedup_removed_count", 0),
            "duplicate_examples": (ws or {}).get("duplicate_examples") or [],
            "updated_at": (ws or {}).get("updated_at"),
        },
        "health": {
            "dedup_removed": (ws or {}).get("dedup_removed_count", 0),
            "unavailable_count": unavailable_count,
            "vip_count": vip_count,
        },
        "manual_locked_count": manual_count,
        "buckets": buckets_out,
        "templates": [
            {
                "id": t["id"],
                "name": t["name"],
                "summary": t.get("summary", ""),
                "bucket_count": len(t.get("buckets") or []),
            }
            for t in store.get_templates()
        ],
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


@app.get("/api/templates")
def api_templates():
    return {"templates": store.get_templates()}


@app.post("/api/templates/apply")
def api_apply_template(body: ApplyTemplateBody):
    templates = store.get_templates()
    target = next((t for t in templates if t["id"] == body.template_id), None)
    if not target:
        raise HTTPException(status_code=404, detail=f"未找到分类模板: {body.template_id}")

    cfg = store.get_buckets_config()
    cfg["template_id"] = target["id"]
    cfg["scheme_name"] = target["name"]
    cfg["buckets"] = target["buckets"]
    cfg["engine_version"] = PlaylistClassifier.ENGINE_VERSION
    store.save_buckets_config(cfg)

    ws = store.get_workspace()
    remapped_count = 0
    if ws and ws.get("songs"):
        clf = PlaylistClassifier(cfg, store.get_llm_config())
        new_map = clf.remap_existing_to_current_buckets(
            ws["songs"], store.get_classifications(), store.get_lyrics_cache()
        )
        store.save_classifications(new_map)
        remapped_count = len(ws["songs"])

    return {"ok": True, "template_id": target["id"], "scheme_name": target["name"], "remapped_count": remapped_count}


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


# ---------- 全账号歌单列举、单歌单导入与多歌单合并去重 ----------

@app.get("/api/netease/playlists")
def api_list_user_playlists():
    """获取当前登录账号下的全部自建歌单（支持多选合并整理）。"""
    status = provider.get_login_status()
    if not status.get("logged_in"):
        raise HTTPException(status_code=401, detail="请先登录网易云音乐")
    try:
        playlists = provider.list_user_playlists()
        return {"account": status, "playlists": playlists}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取账号歌单列表失败: {exc}")


@app.post("/api/playlists/merge")
def api_merge_playlists(body: MergePlaylistsBody):
    """支持同时传入多个歌单 ID / 分享链接，合并去重后统一分类。"""
    if not body.playlist_inputs:
        raise HTTPException(status_code=400, detail="请至少选择或输入一个歌单")
    pids: List[int] = []
    for raw in body.playlist_inputs:
        if not str(raw or "").strip():
            continue
        try:
            pids.append(extract_playlist_id(raw))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"歌单输入无效（{raw}）：{exc}")
    if not pids:
        raise HTTPException(status_code=400, detail="未解析出有效的歌单 ID")
    try:
        return _import_and_merge_playlists(pids, use_llm=body.use_llm)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"合并拉取歌单失败: {exc}")


@app.post("/api/playlist/refresh")
def api_refresh_playlist(body: RefreshBody):
    cfg = store.get_buckets_config()
    if body.playlist_input:
        # 支持多行/逗号分隔一次粘贴多个链接
        parts = [p.strip() for p in re.split(r"[\r\n]+", body.playlist_input) if p.strip()]
        pids: List[int] = []
        for p in parts:
            try:
                pids.append(extract_playlist_id(p))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        try:
            return _import_and_merge_playlists(pids, use_llm=body.use_llm)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"拉取网易云歌单失败: {exc}")

    # 未传新输入时，沿用当前工作区的全部源歌单刷新
    ws = store.get_workspace()
    existing_pids = [m["id"] for m in ((ws or {}).get("source_playlists") or [])]
    if not existing_pids and cfg.get("source_playlist_id"):
        existing_pids = [int(cfg["source_playlist_id"])]
    if not existing_pids:
        raise HTTPException(status_code=400, detail="请先粘贴网易云歌单链接或 ID，或登录后勾选你的歌单")
    try:
        return _import_and_merge_playlists(existing_pids, use_llm=body.use_llm)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"刷新网易云歌单失败: {exc}")


@app.post("/api/playlist/load_my_liked")
def api_load_my_liked(use_llm: bool = Query(default=False)):
    status = provider.get_login_status()
    if not status.get("logged_in"):
        raise HTTPException(status_code=401, detail="请先登录网易云音乐")
    playlists = provider.list_user_playlists()
    liked = next((p for p in playlists if p.get("specialType") == 5), None)
    if not liked:
        raise HTTPException(status_code=404, detail="未在当前账号下找到「我喜欢的音乐」歌单，请手动勾选或粘贴歌单链接")
    try:
        return _import_and_merge_playlists([int(liked["id"])], use_llm=use_llm)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取红心歌单失败: {exc}")


@app.post("/api/config/buckets")
def api_update_buckets(body: BucketsUpdateBody):
    if not body.buckets:
        raise HTTPException(status_code=400, detail="至少保留 1 个分类歌单")

    palette = ["#6366f1", "#10b981", "#f59e0b", "#ec4899", "#0ea5e9", "#ef4444", "#8b5cf6", "#14b8a6"]
    cfg = store.get_buckets_config()
    old_by_id = {b["id"]: b for b in (cfg.get("buckets") or [])}
    cfg["default_privacy"] = body.default_privacy
    if body.scheme_name:
        cfg["scheme_name"] = body.scheme_name.strip()
    if body.template_id:
        cfg["template_id"] = body.template_id.strip()

    new_buckets: List[Dict[str, Any]] = []
    seen_ids = set()
    for idx, item in enumerate(body.buckets):
        bid = re.sub(r"[^a-zA-Z0-9_-]", "", item.id.strip()) or f"custom_{idx + 1}"
        if bid in seen_ids:
            bid = f"{bid}_{idx + 1}"
        seen_ids.add(bid)
        old = old_by_id.get(bid) or {}
        name = item.name.strip() or old.get("name") or f"分类{idx + 1}"
        entry: Dict[str, Any] = {
            "id": bid,
            "name": name,
            "short_name": (item.short_name or name.lstrip("· ")).strip(),
            "color": (item.color or old.get("color") or palette[idx % len(palette)]).strip(),
            "description": (item.description if item.description is not None else old.get("description", "")).strip(),
        }
        if item.rules is not None:
            entry["rules"] = {
                k: v for k, v in item.rules.model_dump().items() if v
            }
        elif old.get("rules"):
            entry["rules"] = old["rules"]
        new_buckets.append(entry)

    cfg["buckets"] = new_buckets
    cfg["engine_version"] = PlaylistClassifier.ENGINE_VERSION
    store.save_buckets_config(cfg)

    if body.reclassify:
        ws = store.get_workspace()
        if ws and ws.get("songs"):
            clf = PlaylistClassifier(cfg, store.get_llm_config())
            new_map = clf.remap_existing_to_current_buckets(
                ws["songs"], store.get_classifications(), store.get_lyrics_cache()
            )
            store.save_classifications(new_map)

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


# ---------- 网易云扫码登录与 Cookie / 插件一键直连 ----------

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


# ---------- 固定分类歌单同步（含 specialType == 5 红心保护） ----------

def _collect_bucket_song_ids() -> Tuple[Dict[str, Any], Dict[str, List[int]]]:
    cfg = store.get_buckets_config()
    ws = store.get_workspace()
    songs = (ws or {}).get("songs") or []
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


def _run_sync_worker(
    privacy: bool,
    bucket_ids: Optional[List[str]],
    name_overrides: Optional[Dict[str, str]] = None,
) -> None:
    global _sync_state
    try:
        cfg, grouped = _collect_bucket_song_ids()
        buckets = cfg.get("buckets") or []
        if bucket_ids:
            selected = set(bucket_ids)
            buckets = [b for b in buckets if b["id"] in selected]
        overrides = name_overrides or {}

        existing_playlists = provider.list_user_playlists()
        by_name = {pl["name"]: pl for pl in existing_playlists}

        _sync_state["total_buckets"] = len(buckets)
        _sync_state["done_buckets"] = 0
        _sync_state["results"] = []

        for b in buckets:
            target_name = str(overrides.get(b["id"]) or "").strip() or b["name"]
            _sync_state["current_bucket"] = target_name
            target_ids = grouped.get(b["id"]) or []
            if not target_ids:
                _sync_state["results"].append(
                    {"name": target_name, "action": "跳过空分类", "added": 0, "skipped": 0, "errors": []}
                )
                _sync_state["done_buckets"] += 1
                continue

            matched = by_name.get(target_name)
            if matched and matched.get("specialType") == 5:
                _sync_state["results"].append(
                    {
                        "bucket_id": b["id"],
                        "name": target_name,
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
                created = provider.create_playlist(target_name, privacy=privacy)
                pid = created["id"]
                by_name[target_name] = {"id": pid, "name": target_name, "specialType": 0}
                action = "新建隐私歌单" if privacy else "新建公开歌单"
                time.sleep(0.6)

            res = provider.sync_tracks_incremental(pid, target_ids)
            _sync_state["results"].append(
                {
                    "bucket_id": b["id"],
                    "name": target_name,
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

    threading.Thread(
        target=_run_sync_worker,
        args=(body.privacy, body.bucket_ids, body.name_overrides),
        daemon=True,
    ).start()
    return {"ok": True}


def _run_custom_sync_worker(body: CustomSyncBody, track_ids: List[int]) -> None:
    global _sync_state
    try:
        name = body.playlist_name.strip() or "随心听"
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
