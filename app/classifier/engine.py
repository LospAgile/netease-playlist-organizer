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
    """方案 B 五大类 + 多维正交标签混合分类器。"""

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

    def _detect_genre(self, song: Dict[str, Any], language: str) -> str:
        name = song.get("name") or ""
        arts = song.get("artists") or []
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        arts_lower = {a.lower() for a in arts}

        if language == "无歌词":
            return "纯音乐与器乐"
        if language == "韩语":
            if (arts_lower & kb.KPOP_UPBEAT_LOWER) and not re.search(r"(OST|原声)", blob, re.I):
                return "舞曲与K-Pop"
            return "流行"
        if language in ("法语", "西班牙语"):
            return "爵士与拉丁香颂"
        if arts_lower & kb.ROCK_BAND_LOWER or re.search(r"(乐队|摇滚|Rock)", blob, re.I):
            return "摇滚与乐队"
        if any(a in kb.FOLK_INDIE_ARTISTS for a in arts):
            if re.search(r"(古风|国风|烟雨|青花|长安|仙剑)", blob):
                return "古风与国风"
            return "民谣与独立"
        if language == "英语" and (arts_lower & kb.WESTERN_ACOUSTIC_LOWER):
            return "乡村与原声"
        if (arts_lower & kb.RNB_GROOVE_LOWER) and (
            not any(a in kb.MANDARIN_BALLAD_PRIORITY_ARTISTS for a in arts)
            or kb.UPBEAT_TITLE_RE.search(name)
        ):
            if re.search(r"(Remix|DJ|Dance|Party|舞娘|日不落|SEXY|ROLY|YES|뿜뿜|APT\.|Dynamite|Waka)", name, re.I):
                return "舞曲与K-Pop"
            return "R&B与律动"
        if re.search(r"(古风|国风|仙剑|戏腔|青花|烟雨)", blob):
            return "古风与国风"
        return "流行"

    def _detect_mood(self, song: Dict[str, Any], language: str, genre: str) -> str:
        name = song.get("name") or ""
        arts = song.get("artists") or []
        arts_lower = {a.lower() for a in arts}

        is_sad_title = bool(kb.SAD_TITLE_RE.search(name))
        is_upbeat_title = bool(kb.UPBEAT_TITLE_RE.search(name))

        if genre == "纯音乐与器乐":
            return "松弛慵懒"
        if genre == "舞曲与K-Pop" or language == "西班牙语":
            return "活泼轻快"
        if genre == "摇滚与乐队" and (arts_lower & kb.ENERGETIC_LOWER) and not is_sad_title:
            return "活泼轻快" if is_upbeat_title else "燃向提神"
        if is_upbeat_title and not is_sad_title:
            return "活泼轻快"
        if (arts_lower & kb.LIVELY_ARTISTS_LOWER) and not is_sad_title:
            if (arts_lower & kb.CHILL_LOWER) and language in ("国语", "日语", "法语"):
                return "松弛慵懒"
            return "活泼轻快"
        if is_sad_title:
            return "深情伤感"
        if (arts_lower & kb.CHILL_LOWER) or genre in ("民谣与独立", "乡村与原声", "爵士与拉丁香颂"):
            return "松弛慵懒"
        return "抒情治愈"

    @staticmethod
    def _detect_tags(song: Dict[str, Any]) -> List[str]:
        name = song.get("name") or ""
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        tags: List[str] = []

        if re.search(
            r"(电影|电视剧|网剧|动画|动漫|游戏|主题曲|插曲|片尾曲|片头曲|推广曲|原声|OST|Soundtrack)",
            blob,
            re.I,
        ):
            tags.append("影视OST")
        if re.search(r"(Live|现场|演唱会|翻自|Cover|Acoustic|Piano Version|Demo)", blob, re.I):
            tags.append("现场与翻唱")

        pt = song.get("publishTime") or 0
        if pt > 0:
            try:
                year = datetime.fromtimestamp(pt / 1000).year
                if year < 2010:
                    tags.append("怀旧金曲")
                elif year >= 2020:
                    tags.append("近年新歌")
            except Exception:
                pass
        return tags

    def _map_to_bucket(
        self, song: Dict[str, Any], language: str, genre: str, mood: str
    ) -> Tuple[str, str]:
        if language == "粤语":
            return "cantonese", "港乐粤语经典"
        if language == "韩语":
            if genre == "舞曲与K-Pop" or mood == "活泼轻快":
                return "groove_band", "K-Pop 活泼节奏/舞曲"
            return "western_foreign", "韩语抒情 / 韩剧 OST"
        if language in ("英语", "日语", "法语", "西班牙语", "泰语", "其他外语"):
            if genre in ("摇滚与乐队", "R&B与律动", "舞曲与K-Pop"):
                return "groove_band", f"{language}{genre}"
            return "western_foreign", f"{language}{genre}"

        if genre in ("摇滚与乐队", "R&B与律动", "舞曲与K-Pop"):
            return "groove_band", f"华语{genre}"
        if genre in ("民谣与独立", "古风与国风", "纯音乐与器乐"):
            return "folk_indie", f"华语{genre}"
        return "mandarin_ballad", f"华语抒情 · {mood}"

    def classify_rule_single(
        self, song: Dict[str, Any], raw_lyric: str = ""
    ) -> Dict[str, Any]:
        lyric_lang = self.detect_lyric_language(raw_lyric)
        language, lang_note = self._detect_fine_language(song, raw_lyric, lyric_lang)
        genre = self._detect_genre(song, language)
        mood = self._detect_mood(song, language, genre)
        tags = self._detect_tags(song)
        bucket_id, _ = self._map_to_bucket(song, language, genre, mood)
        reason = f"{lang_note} · {mood}" if language == "粤语" else f"{language} · {mood} · {genre}"

        return {
            "bucket_id": bucket_id,
            "language": language,
            "mood": mood,
            "genre": genre,
            "tags": tags,
            "source": "rule+lyric" if raw_lyric else "rule",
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
            f"- {b['id']} ({b['name']}): {b['description']}" for b in self.buckets
        )
        system_prompt = (
            "你是资深音乐编辑。请为每首歌输出 4 个正交标签和 1 个固定歌单归属：\n"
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
                        rule_fb = self.classify_rule_single(by_id[sid], lyrics_cache.get(sid, ""))
                        language = self._sanitize_enum(
                            item.get("language"),
                            kb.VALID_LANGUAGES,
                            rule_fb["language"],
                            kb.LANGUAGE_ALIASES,
                        )
                        mood = self._sanitize_enum(
                            item.get("mood"), kb.VALID_MOODS, rule_fb["mood"]
                        )
                        genre = self._sanitize_enum(
                            item.get("genre"), kb.VALID_GENRES, rule_fb["genre"]
                        )
                        results[sid] = {
                            "bucket_id": bid,
                            "language": language,
                            "mood": mood,
                            "genre": genre,
                            "tags": self._detect_tags(by_id[sid]),
                            "source": f"llm:{model}",
                            "locked": False,
                            "reason": item.get("reason") or "AI 四维语义分类",
                            "updated_at": int(time.time()),
                        }
            except Exception as exc:
                # 单批失败不影响已成功批次，当前批将自动由规则引擎降级补齐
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
    ) -> Dict[str, Dict[str, Any]]:
        merged = dict(existing)
        targets = []
        for s in songs:
            sid = str(s["id"])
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
