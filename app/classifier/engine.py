# -*- coding: utf-8 -*-
"""混合歌单分类引擎：方案 B 五大固定歌单 + 四维正交标签 + 单批容错与枚举强校验的 LLM 分类器。"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests

from . import knowledge as kb

logger = logging.getLogger(__name__)


class PlaylistClassifier:
    """精细四维正交标签 + 声明式多模板混合分类器。"""

    ENGINE_VERSION = 4

    def __init__(
        self,
        buckets_config: Dict[str, Any],
        llm_config: Optional[Dict[str, Any]] = None,
    ):
        self.buckets_config = buckets_config
        self.buckets = buckets_config.get("buckets") or []
        self.valid_bucket_ids = {b["id"] for b in self.buckets}
        self.llm_config = llm_config or {}

    @staticmethod
    def _clean_lyric(raw_lyric: str) -> str:
        if not raw_lyric or raw_lyric == "__NOLYRIC__":
            return ""
        lines = []
        for line in raw_lyric.splitlines():
            clean = re.sub(r"\[[^\]]*\]", "", line).strip()
            if not clean:
                continue
            if re.match(
                r"^(作词|作曲|编曲|制作人|吉他|贝斯|鼓|混音|母带|录音|监制|出品|统筹|和声|键盘|弦乐|词|曲)\s*[:：]",
                clean,
            ):
                continue
            lines.append(clean)
        return "\n".join(lines)

    @classmethod
    def detect_lyric_language(cls, raw_lyric: str) -> Optional[str]:
        """基于歌词内容做高精度语种与纯音乐判定（优先尊重真实演唱语言）。"""
        if not raw_lyric:
            return None
        if raw_lyric == "__NOLYRIC__" or "纯音乐，请欣赏" in raw_lyric:
            return "instrumental"
        text = cls._clean_lyric(raw_lyric)
        if len(text) < 12:
            return None

        han_cnt = len(re.findall(r"[\u4e00-\u9fff]", text))
        kr_cnt = len(re.findall(r"[\uac00-\ud7af]", text))
        jp_kana_cnt = len(re.findall(r"[\u3040-\u30ff]", text))
        en_cnt = len(re.findall(r"[A-Za-z]", text))

        # 含足够韩文字符（排除极少量拟声词如 APT. 里的少量韩文）
        if kr_cnt >= 15 and kr_cnt * 4 >= en_cnt:
            return "ko"
        if kr_cnt >= 10 and en_cnt < 40:
            return "ko"
        if jp_kana_cnt >= 8:
            return "ja"
        if han_cnt >= 15:
            canto_hits = len(kb.CANTONESE_LYRIC_CHARS.findall(text))
            if canto_hits >= 2:
                return "yue"
            if canto_hits == 1 and kb.CANTONESE_LYRIC_PHRASES.search(text):
                return "yue"
            return "zh"
        if en_cnt >= 30:
            # 检测法语/西班牙语高频特征词，避免英文歌词被误归法西语
            fr_hits = len(re.findall(r"\b(je|tu|nous|vous|avec|pour|dans|mais|comme|tout|rien|c'est|j'ai|être)\b", text, re.I))
            es_hits = len(re.findall(r"\b(que|para|como|pero|todo|nada|quiero|eres|tengo|contigo|corazón|amor|noche|siempre)\b", text, re.I))
            en_hits = len(re.findall(r"\b(the|you|and|that|with|have|this|from|your|what|when|just|like|know|love|don't)\b", text, re.I))
            if fr_hits >= 6 and fr_hits > en_hits:
                return "fr"
            if es_hits >= 6 and es_hits > en_hits:
                return "es"
            return "en"
        return None

    def _detect_fine_language(
        self, song: Dict[str, Any], raw_lyric: str, lyric_lang: Optional[str]
    ) -> Tuple[str, str]:
        """精细语种识别：歌词实锤优先于艺人国籍，精准区分双语与纯音乐。"""
        name = song.get("name") or ""
        arts = song.get("artists") or []
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        arts_lower = {a.lower() for a in arts}

        # 0. 无歌词 / 纯音乐（优先识别经典纯音乐作品与器乐演奏家）
        if (
            lyric_lang == "instrumental"
            or bool(kb.INSTRUMENTAL_TITLE_RE.search(blob))
            or (bool(arts_lower & kb.INSTRUMENTAL_ARTISTS_LOWER) and lyric_lang not in ("zh", "yue", "en", "ko", "ja"))
        ):
            return "无歌词", "纯音乐/无词"

        # 1. 泰语
        if kb.THAI_RE.search(f"{name} {' '.join(arts)} {album}"):
            return "泰语", "泰语字符"

        # 2. 粤语（香港口语歌词 / 粤语填词人指纹 / 经典粤语曲库）
        lyricist_match = re.search(r"(?:作词|词)\s*[:：]\s*([^\n\r]+)", raw_lyric or "")
        lyricist = lyricist_match.group(1).strip() if lyricist_match else ""
        is_explicit_mandarin = bool(re.search(r"[\(（]国[\)）]|国语版", name))
        is_hk_artist = any(a in kb.HK_ARTISTS for a in arts)

        if not is_explicit_mandarin and lyric_lang not in ("en", "ko", "ja", "fr", "es"):
            if lyric_lang == "yue":
                return "粤语", "歌词含粤语特征词"
            if (
                is_hk_artist
                and lyricist
                and kb.CANTONESE_LYRICIST_RE.search(lyricist)
                and not kb.MANDARIN_LYRICIST_RE.search(lyricist)
            ):
                return "粤语", f"香港粤语填词人({lyricist[:10]})"
            if kb.CANTONESE_TITLE_RE.search(f"{name} {alia}") and (
                is_hk_artist or re.search(r"(粤语|\(粤\)|廣東|港)", blob)
            ):
                if not (lyricist and kb.MANDARIN_LYRICIST_RE.search(lyricist)):
                    return "粤语", "港乐经典粤语曲目"
            if (
                any(a in kb.PURE_CANTONESE_ARTISTS for a in arts)
                and re.search(r"[\u4e00-\u9fff]", name)
                and not (lyricist and kb.MANDARIN_LYRICIST_RE.search(lyricist))
                and lyric_lang in (None, "zh")
            ):
                return "粤语", "核心港乐粤语歌手"

        # 3. 歌词明确实锤外语（尊重歌词，解决 ROSÉ《APT.》、BTS《Dynamite》、Shakira《Waka Waka》、Céline Dion《Ashes》等双语艺人英文歌）
        if lyric_lang == "en":
            return "英语", "歌词为英语"
        if lyric_lang == "fr":
            return "法语", "歌词为法语"
        if lyric_lang == "es":
            return "西班牙语", "歌词为西班牙语"
        if lyric_lang == "ko":
            return "韩语", "歌词为韩语"
        if lyric_lang == "ja":
            return "日语", "歌词为日语"

        # 4. 歌词实锤中文（国语 / 闽南语）
        if lyric_lang == "zh":
            if kb.MINNAN_TITLE_RE.search(f"{name} {alia}"):
                return "闽南语", "闽南语/台语特征"
            return "国语", "歌词为华语国语"

        # 5. 无歌词文本时的字符与艺人兜底
        # 5.1 韩语（字符或 K-Pop 艺人，排除已知全英文单曲如 APT./Dynamite）
        is_known_en_by_kpop = bool(re.search(r"^(APT\.|Dynamite|Butter|Permission to Dance|Seven|Standing Next to You|Cupid \(Twin Ver)", name, re.I))
        if (
            not is_known_en_by_kpop
            and (
                bool(re.search(r"[\uac00-\ud7af]", f"{name} {' '.join(arts)} {album}"))
                or bool(arts_lower & kb.KPOP_UPBEAT_LOWER)
                or bool(arts_lower & kb.KR_BALLAD_LOWER)
            )
        ):
            return "韩语", "韩语曲目/艺人"

        # 5.2 日语
        if bool(re.search(r"[\u3040-\u30ff]", f"{name} {' '.join(arts)}")) or bool(
            arts_lower & kb.JP_ARTISTS_LOWER
        ):
            return "日语", "日语曲目/艺人"

        # 5.3 闽南语 / 台语
        if kb.MINNAN_TITLE_RE.search(f"{name} {alia}"):
            return "闽南语", "闽南语/台语特征"

        # 5.4 华语国语（含汉字歌名 / 汉字主歌手 / 使用英文艺名的华语歌手如 TizzyT）
        has_han_name = bool(re.search(r"[\u4e00-\u9fff]", name))
        primary_art = arts[0] if arts else ""
        has_han_primary = bool(re.search(r"[\u4e00-\u9fff]", primary_art))
        is_zh_en_artist = bool(arts_lower & kb.CHINESE_ENGLISH_NAME_LOWER)
        if has_han_name or has_han_primary or is_zh_en_artist:
            return "国语", "华语国语"

        # 5.5 法语 / 西班牙语 / 英语
        if (arts_lower & kb.FRENCH_ARTISTS_LOWER) or kb.FRENCH_TITLE_RE.search(name):
            if not re.search(r"\b(The|You|Love|Winner|All|My|In|Of|To|Ashes|Heart)\b", name, re.I):
                return "法语", "法语香颂/法语特征"
        if (arts_lower & kb.SPANISH_ARTISTS_LOWER) or kb.SPANISH_TITLE_RE.search(name):
            if not re.search(r"\b(Waka|Something|Gotta|Give|Havana|Never|Be|The|Same|Whenever|Underneath)\b", name, re.I):
                return "西班牙语", "西班牙语/拉丁流行"

        if re.search(r"[A-Za-z]", name):
            return "英语", "欧美英语"
        return "其他外语", "小语种"

    @staticmethod
    def _lookup_artist_profile(artists: List[str]) -> Optional[Tuple[str, str, Tuple[str, ...]]]:
        """按歌手顺序匹配多维画像库，返回 (genre, default_mood, scene_tags)。"""
        for art in artists:
            key = (art or "").strip().lower()
            if key in kb.ARTIST_PROFILES:
                return kb.ARTIST_PROFILES[key]
        return None

    def _detect_genre(
        self,
        song: Dict[str, Any],
        language: str,
        profile: Optional[Tuple[str, str, Tuple[str, ...]]] = None,
    ) -> str:
        name = song.get("name") or ""
        arts = song.get("artists") or []
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        arts_lower = {a.lower() for a in arts}

        # 1. 强特征单曲级曲风覆盖（版本/标题明确指明流派时优先于歌手默认画像）
        if language == "无歌词" or kb.INSTRUMENTAL_TITLE_RE.search(blob):
            return "纯音乐与器乐"
        if kb.EDM_TITLE_RE.search(blob):
            return "电音与EDM"
        if kb.RAP_TITLE_RE.search(blob):
            return "说唱与Hip-Hop"
        if kb.JAZZ_CHILL_TITLE_RE.search(blob):
            return "爵士与轻电子"
        if kb.GUFENG_TITLE_RE.search(blob):
            return "古风与国风"

        # 2. 歌手多维画像库（覆盖 350+ 欧美/华语/日韩/电音/说唱/R&B/摇滚/民谣歌手）
        if profile:
            prof_genre = profile[0]
            if language == "韩语" and prof_genre == "舞曲与K-Pop" and re.search(r"(OST|原声)", blob, re.I):
                return "流行"
            return prof_genre

        # 3. 未知歌手的通用曲名/专辑/语种推断
        if language == "韩语":
            if (arts_lower & kb.KPOP_UPBEAT_LOWER) and not re.search(r"(OST|原声)", blob, re.I):
                return "舞曲与K-Pop"
            return "流行"
        if re.search(r"(乐队|摇滚|\bRock\b|\bMetal\b|\bPunk\b|\bBand\b)", blob, re.I):
            return "摇滚与乐队"
        if kb.ACOUSTIC_TITLE_RE.search(blob):
            return "民谣与独立"
        if re.search(r"(\bR&B\b|\bSoul\b|节奏布鲁斯)", blob, re.I):
            return "R&B与灵魂"
        if re.search(r"(\bCountry\b|\bBlues\b|乡村|蓝调)", blob, re.I):
            return "乡村与蓝调"
        if language in ("法语", "西班牙语"):
            return "爵士与轻电子"
        if re.search(r"(\bDance\b|\bParty\b|\bDisco\b|\bFunk\b|蹦迪)", blob, re.I):
            return "舞曲与K-Pop"
        return "流行"

    def _detect_mood(
        self,
        song: Dict[str, Any],
        language: str,
        genre: str,
        profile: Optional[Tuple[str, str, Tuple[str, ...]]] = None,
    ) -> str:
        name = song.get("name") or ""
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"

        is_sad_title = bool(kb.SAD_TITLE_RE.search(name))
        is_upbeat_title = bool(kb.UPBEAT_TITLE_RE.search(name))
        is_dark_title = bool(kb.DARK_TITLE_RE.search(blob))
        is_drive_title = bool(kb.DRIVE_ENERGETIC_TITLE_RE.search(name)) or bool(kb.EDM_TITLE_RE.search(blob))
        is_chill_title = bool(kb.JAZZ_CHILL_TITLE_RE.search(blob)) or bool(kb.ACOUSTIC_TITLE_RE.search(blob))

        # 1. 单曲级强情绪信号优先覆盖
        if is_drive_title and not is_sad_title:
            return "燃向动感"
        if is_dark_title and not is_upbeat_title:
            return "暗黑氛围"
        if is_chill_title and not is_sad_title:
            return "慵懒放松"
        if is_upbeat_title and not is_sad_title:
            return "轻快日常"
        if is_sad_title:
            return "深情伤感"

        # 2. 歌手画像默认情绪（彻底解决大量欧美歌全落入默认“温暖抒情”的粗糙问题）
        if profile:
            return profile[1]

        # 3. 未知歌手按精细流派推断情绪
        if genre in ("电音与EDM", "说唱与Hip-Hop", "摇滚与乐队"):
            return "燃向动感"
        if genre == "舞曲与K-Pop" or language == "西班牙语":
            return "轻快日常"
        if genre == "R&B与灵魂":
            return "暗黑氛围" if language == "英语" else "慵懒放松"
        if genre in ("纯音乐与器乐", "民谣与独立", "爵士与轻电子", "乡村与蓝调"):
            return "慵懒放松"
        return "温暖抒情"

    @staticmethod
    def _detect_tags(
        song: Dict[str, Any],
        genre: str = "",
        mood: str = "",
        profile: Optional[Tuple[str, str, Tuple[str, ...]]] = None,
    ) -> List[str]:
        name = song.get("name") or ""
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        tags: List[str] = []

        def _add(t: str) -> None:
            if t and t not in tags:
                tags.append(t)

        # 1. 场景标签：歌手画像 + 精细曲风/情绪交叉推导
        if profile:
            for st in profile[2]:
                _add(st)
        if mood == "暗黑氛围" or kb.DARK_TITLE_RE.search(blob):
            _add("深夜氛围")
        if mood == "燃向动感" or genre in ("电音与EDM", "摇滚与乐队"):
            _add("适合开车")
        if genre in ("电音与EDM", "舞曲与K-Pop") or (genre == "说唱与Hip-Hop" and mood == "燃向动感"):
            _add("运动健身")
        if mood == "慵懒放松" or genre in ("纯音乐与器乐", "爵士与轻电子") or kb.ACOUSTIC_TITLE_RE.search(blob):
            _add("工作学习")

        # 2. 来源/版本/年代特征标签
        if re.search(
            r"(电影|电视剧|网剧|动画|动漫|游戏|主题曲|插曲|片尾曲|片头曲|推广曲|原声|OST|Soundtrack)",
            blob,
            re.I,
        ):
            _add("影视OST")
        arts_lower = {a.lower() for a in (song.get("artists") or [])}
        if (arts_lower & kb.ACG_GAME_ARTISTS_LOWER) or kb.ACG_GAME_TITLE_RE.search(blob):
            if not (arts_lower == {"周深"} and not kb.ACG_GAME_TITLE_RE.search(blob)):
                _add("二次元/游戏")
        if re.search(r"(Live|现场|演唱会|翻自|Cover|Acoustic|Piano Version|Demo)", blob, re.I):
            _add("翻唱/Live")

        pt = song.get("publishTime") or 0
        if pt > 0:
            try:
                year = datetime.fromtimestamp(pt / 1000).year
                if year < 2010:
                    _add("怀旧金曲")
                elif year >= 2020:
                    _add("近年新歌")
            except Exception:
                pass
        return tags

    def _match_bucket_rules(
        self,
        bucket: Dict[str, Any],
        song: Dict[str, Any],
        language: str,
        genre: str,
        mood: str,
        tags: List[str],
    ) -> bool:
        """按声明式规则判断单曲是否命中某自定义桶（支持 languages / moods / genres / tags / keywords）。"""
        rules = bucket.get("rules") or {}
        if not rules or rules.get("fallback"):
            return False

        langs = rules.get("languages") or []
        moods = rules.get("moods") or []
        genres = rules.get("genres") or []
        rtags = rules.get("tags") or []
        keywords = rules.get("keywords") or []

        # 当同时配置了 languages 和 genres（如“英语 + 摇滚与乐队”）时做交集匹配；
        # 其余多维度配置（如“日语 或 二次元/游戏标签”）在语义上做灵活匹配：
        if langs and genres and not moods and not rtags and not keywords:
            return (language in langs) and (genre in genres)
        if langs and moods and not genres and not rtags and not keywords:
            return (language in langs) and (mood in moods)

        hit = False
        if langs and language in langs:
            hit = True
        if moods and mood in moods:
            hit = True
        if genres and genre in genres:
            hit = True
        if rtags and any(t in tags for t in rtags):
            hit = True
        if keywords:
            hay = f"{song.get('name', '')} {' '.join(song.get('artists') or [])} {song.get('album', '')} {' '.join(song.get('alia') or [])}".lower()
            if any(str(kw).strip().lower() in hay for kw in keywords if str(kw).strip()):
                hit = True
        return hit

    def _map_to_bucket(
        self,
        song: Dict[str, Any],
        language: str,
        genre: str,
        mood: str,
        tags: Optional[List[str]] = None,
    ) -> Tuple[str, str]:
        """将四维标签动态路由到当前分类方案的任意自定义桶（兼容默认五分法与任意新模板）。"""
        tag_list = tags or []
        has_declarative_rules = any(bool(b.get("rules")) for b in self.buckets)

        if has_declarative_rules:
            fallback_bucket = None
            for b in self.buckets:
                rules = b.get("rules") or {}
                if rules.get("fallback"):
                    fallback_bucket = b
                    continue
                if self._match_bucket_rules(b, song, language, genre, mood, tag_list):
                    return b["id"], b.get("short_name") or b["name"]
            if fallback_bucket:
                return fallback_bucket["id"], fallback_bucket.get("short_name") or fallback_bucket["name"]
            # 若用户是在默认五分法（无 rules）基础上新增了自定义规则大类，未命中自定义规则的曲目继续走默认五分法路由
            legacy_ids = {"mandarin_ballad", "folk_indie", "cantonese", "groove_band", "western_foreign"}
            if not (legacy_ids & self.valid_bucket_ids) and self.buckets:
                last_b = self.buckets[-1]
                return last_b["id"], last_b.get("short_name") or last_b["name"]

        # 向下兼容旧版未带 rules 的默认 5 桶 ID
        def _pick(preferred: str) -> str:
            if preferred in self.valid_bucket_ids:
                return preferred
            return self.buckets[-1]["id"] if self.buckets else preferred

        if language == "粤语":
            return _pick("cantonese"), "港乐粤语经典"
        if language == "韩语":
            if genre in ("舞曲与K-Pop", "电音与EDM") or mood in ("轻快日常", "燃向动感"):
                return _pick("groove_band"), "K-Pop 节奏/舞曲"
            return _pick("western_foreign"), "韩语抒情 / 韩剧 OST"
        if language in ("英语", "日语", "法语", "西班牙语", "泰语", "其他外语"):
            if genre in ("摇滚与乐队", "说唱与Hip-Hop", "R&B与灵魂", "电音与EDM", "舞曲与K-Pop"):
                return _pick("groove_band"), f"{language}{genre}"
            return _pick("western_foreign"), f"{language}{genre}"

        if genre in ("摇滚与乐队", "说唱与Hip-Hop", "R&B与灵魂", "电音与EDM", "舞曲与K-Pop"):
            return _pick("groove_band"), f"华语{genre}"
        if genre in ("民谣与独立", "古风与国风", "纯音乐与器乐", "爵士与轻电子", "乡村与蓝调"):
            return _pick("folk_indie"), f"华语{genre}"
        return _pick("mandarin_ballad"), f"华语抒情 · {mood}"

    def remap_existing_to_current_buckets(
        self,
        songs: List[Dict[str, Any]],
        existing: Dict[str, Dict[str, Any]],
        lyrics_cache: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """切换分类模板或增删桶后，复用已有四维标签极速重新分桶（若为旧引擎缓存则自动升级精分，保留仍有效的手动锁定归属）。"""
        remapped: Dict[str, Dict[str, Any]] = dict(existing)
        lrc_map = lyrics_cache or {}
        total = len(songs)
        dust_start = int(total * 0.65) if total >= 20 else total
        for idx, s in enumerate(songs):
            sid = str(s["id"])
            prev = remapped.get(sid)
            if not prev or (not prev.get("locked") and prev.get("engine_version", 1) < self.ENGINE_VERSION):
                fresh = self.classify_rule_single(s, lrc_map.get(sid, ""))
                if idx >= dust_start and "沉底老歌" not in fresh["tags"]:
                    fresh["tags"].append("沉底老歌")
                    fresh["bucket_id"], _ = self._map_to_bucket(
                        s, fresh["language"], fresh["genre"], fresh["mood"], fresh["tags"]
                    )
                remapped[sid] = fresh
                continue
            # 规范化历史版本旧情绪/旧曲风名称，避免老数据与新模板失配
            lang = self._sanitize_enum(
                prev.get("language"), kb.VALID_LANGUAGES, "国语", kb.LANGUAGE_ALIASES
            )
            mood = self._sanitize_enum(
                prev.get("mood"), kb.VALID_MOODS, "温暖抒情", kb.MOOD_ALIASES
            )
            genre = self._sanitize_enum(
                prev.get("genre"), kb.VALID_GENRES, "流行", kb.GENRE_ALIASES
            )
            profile = self._lookup_artist_profile(s.get("artists") or [])
            tags = list(self._detect_tags(s, genre, mood, profile))
            if idx >= dust_start and "沉底老歌" not in tags:
                tags.append("沉底老歌")

            # 若用户手动锁定且目标桶仍存在于当前方案中，保持桶归属不动（仅同步规范化后的标签）
            if prev.get("locked") and prev.get("bucket_id") in self.valid_bucket_ids:
                updated_lock = dict(prev)
                updated_lock["language"] = lang
                updated_lock["mood"] = mood
                updated_lock["genre"] = genre
                updated_lock["tags"] = tags
                remapped[sid] = updated_lock
                continue

            new_bid, _ = self._map_to_bucket(s, lang, genre, mood, tags)
            updated = dict(prev)
            updated["language"] = lang
            updated["mood"] = mood
            updated["genre"] = genre
            updated["tags"] = tags
            updated["bucket_id"] = new_bid
            updated["reason"] = f"{lang} · {mood} · {genre}"
            updated["updated_at"] = int(time.time())
            if prev.get("locked") and prev.get("bucket_id") not in self.valid_bucket_ids:
                updated["locked"] = False
            remapped[sid] = updated
        return remapped

    def classify_rule_single(
        self, song: Dict[str, Any], raw_lyric: str = ""
    ) -> Dict[str, Any]:
        lyric_lang = self.detect_lyric_language(raw_lyric)
        language, lang_note = self._detect_fine_language(song, raw_lyric, lyric_lang)
        profile = self._lookup_artist_profile(song.get("artists") or [])
        genre = self._detect_genre(song, language, profile)
        mood = self._detect_mood(song, language, genre, profile)
        tags = self._detect_tags(song, genre, mood, profile)
        bucket_id, _ = self._map_to_bucket(song, language, genre, mood, tags)
        reason = f"{lang_note} · {mood}" if language == "粤语" else f"{language} · {mood} · {genre}"

        if profile is not None:
            confidence = "high"
        elif raw_lyric and (genre != "流行" or mood != "温暖抒情"):
            confidence = "high"
        elif genre == "流行" and mood == "温暖抒情" and not raw_lyric:
            confidence = "low"
        else:
            confidence = "medium"

        return {
            "bucket_id": bucket_id,
            "language": language,
            "mood": mood,
            "genre": genre,
            "tags": tags,
            "confidence": confidence,
            "source": "rule+lyric" if raw_lyric else "rule",
            "engine_version": self.ENGINE_VERSION,
            "locked": False,
            "reason": reason,
            "updated_at": int(time.time()),
        }

    @staticmethod
    def _strip_markdown_fences(raw_text: str) -> str:
        """剥离模型输出中可能包裹的 Markdown 代码块（```json ... ```）。"""
        text = (raw_text or "").strip()
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.I)
        if m:
            return m.group(1).strip()
        return text

    @staticmethod
    def _sanitize_enum(value: Any, valid_set: Tuple[str, ...], fallback: str, aliases: Optional[Dict[str, str]] = None) -> str:
        text = str(value or "").strip()
        if aliases and text in aliases:
            text = aliases[text]
        if text in valid_set:
            return text
        return fallback

    def classify_with_llm_batch(
        self, songs: List[Dict[str, Any]], lyrics_cache: Dict[str, str]
    ) -> Dict[str, Dict[str, Any]]:
        """调用 OpenAI 兼容 API 做四维语义精分：单批容错降级 + 剥离代码块 + 严格校验合法枚举。"""
        cfg = self.llm_config
        if not cfg.get("enabled") or not cfg.get("api_key"):
            return {}

        base_url = (cfg.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
        model = cfg.get("model") or "deepseek-chat"
        headers = {
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        }

        bucket_desc = "\n".join(
            f"- {b['id']} ({b['name']}): {b.get('description', '')}" for b in self.buckets
        )
        system_prompt = (
            "你是资深音乐编辑，熟悉华语、港台、欧美、日韩、说唱、R&B、EDM 电音、摇滚与二次元音乐。\n"
            "请为每首歌精准输出 4 个正交标签和 1 个固定歌单归属：\n"
            f"固定歌单 bucket_id 选项：\n{bucket_desc}\n"
            f"语种 language 必须严格从以下枚举选择：{' / '.join(kb.VALID_LANGUAGES)}\n"
            f"情绪氛围 mood 必须严格从以下枚举选择：{' / '.join(kb.VALID_MOODS)}\n"
            f"曲风 genre 必须严格从以下枚举选择：{' / '.join(kb.VALID_GENRES)}\n"
            '仅返回合法 JSON 对象：{"items": [{"id": 123, "bucket_id": "...", "language": "...", "mood": "...", "genre": "...", "reason": "简短理由"}]}'
        )

        results: Dict[str, Dict[str, Any]] = {}
        batch_size = 30
        for i in range(0, len(songs), batch_size):
            batch = songs[i : i + batch_size]
            compact = []
            for s in batch:
                lyric_hint = self.detect_lyric_language(lyrics_cache.get(str(s["id"]), ""))
                compact.append(
                    {
                        "id": s["id"],
                        "name": s["name"],
                        "artists": s.get("artists") or [],
                        "album": s.get("album") or "",
                        "alia": (s.get("alia") or [])[:1],
                        "lyric_lang": lyric_hint,
                    }
                )
            payload = {
                "model": model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(compact, ensure_ascii=False)},
                ],
            }
            try:
                resp = requests.post(
                    f"{base_url}/chat/completions", headers=headers, json=payload, timeout=60
                )
                resp.raise_for_status()
                raw_content = resp.json()["choices"][0]["message"]["content"]
                cleaned = self._strip_markdown_fences(raw_content)
                parsed = json.loads(cleaned)
                by_id = {str(s["id"]): s for s in batch}
                for item in parsed.get("items") or []:
                    sid = str(item.get("id"))
                    bid = item.get("bucket_id")
                    if bid in self.valid_bucket_ids and sid in by_id:
                        song_obj = by_id[sid]
                        rule_fb = self.classify_rule_single(song_obj, lyrics_cache.get(sid, ""))
                        language = self._sanitize_enum(
                            item.get("language"),
                            kb.VALID_LANGUAGES,
                            rule_fb["language"],
                            kb.LANGUAGE_ALIASES,
                        )
                        mood = self._sanitize_enum(
                            item.get("mood"),
                            kb.VALID_MOODS,
                            rule_fb["mood"],
                            kb.MOOD_ALIASES,
                        )
                        genre = self._sanitize_enum(
                            item.get("genre"),
                            kb.VALID_GENRES,
                            rule_fb["genre"],
                            kb.GENRE_ALIASES,
                        )
                        prof = self._lookup_artist_profile(song_obj.get("artists") or [])
                        results[sid] = {
                            "bucket_id": bid,
                            "language": language,
                            "mood": mood,
                            "genre": genre,
                            "tags": self._detect_tags(song_obj, genre, mood, prof),
                            "confidence": "high",
                            "source": f"llm:{model}",
                            "engine_version": self.ENGINE_VERSION,
                            "locked": False,
                            "reason": item.get("reason") or "AI 四维语义分类",
                            "updated_at": int(time.time()),
                        }
            except Exception as exc:
                logger.warning("LLM 分类第 %d 批失败，自动降级规则引擎: %s", i // batch_size + 1, exc)
                continue
        return results

    def classify_all(
        self,
        songs: List[Dict[str, Any]],
        existing: Dict[str, Dict[str, Any]],
        lyrics_cache: Dict[str, str],
        use_llm: bool = False,
        only_unclassified: bool = True,
        target_ids: Optional[set[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        merged = dict(existing)
        targets = []
        for s in songs:
            sid = str(s["id"])
            if target_ids is not None and sid not in target_ids:
                continue
            prev = merged.get(sid)
            if prev and prev.get("locked"):
                if not prev.get("language") or not prev.get("mood"):
                    auto = self.classify_rule_single(s, lyrics_cache.get(sid, ""))
                    prev.setdefault("language", auto["language"])
                    prev.setdefault("mood", auto["mood"])
                    prev.setdefault("genre", auto["genre"])
                    prev.setdefault("tags", auto["tags"])
                continue
            if (
                only_unclassified
                and prev
                and prev.get("engine_version", 1) >= self.ENGINE_VERSION
                and prev.get("bucket_id") in self.valid_bucket_ids
                and prev.get("language") in kb.VALID_LANGUAGES
                and prev.get("mood") in kb.VALID_MOODS
                and prev.get("genre") in kb.VALID_GENRES
            ):
                continue
            targets.append(s)

        if not targets:
            return merged

        llm_hits: Dict[str, Dict[str, Any]] = {}
        if use_llm and self.llm_config.get("enabled") and self.llm_config.get("api_key"):
            llm_hits = self.classify_with_llm_batch(targets, lyrics_cache)

        for s in targets:
            sid = str(s["id"])
            if sid in llm_hits:
                merged[sid] = llm_hits[sid]
            else:
                merged[sid] = self.classify_rule_single(s, lyrics_cache.get(sid, ""))

        return merged
