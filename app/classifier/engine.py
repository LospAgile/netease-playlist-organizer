# -*- coding: utf-8 -*-
"""混合歌单分类引擎：输出方案 B 五大固定歌单 + 四维正交标签（语种/情绪氛围/曲风/场景标签）。"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any

import requests

from . import knowledge as kb


class PlaylistClassifier:
    """方案 B 五大类 + 多维正交标签混合分类器。"""

    def __init__(self, buckets_config: dict[str, Any], llm_config: dict[str, Any] | None = None):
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
            if re.match(r"^(作词|作曲|编曲|制作人|吉他|贝斯|鼓|混音|母带|录音|监制|出品|统筹|和声|键盘|弦乐)\s*[:：]", clean):
                continue
            lines.append(clean)
        return "\n".join(lines)

    @classmethod
    def detect_lyric_language(cls, raw_lyric: str) -> str | None:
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

        if kr_cnt >= 10:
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
            return "en"
        return None

    def _detect_fine_language(
        self, song: dict[str, Any], raw_lyric: str, lyric_lang: str | None
    ) -> tuple[str, str]:
        """精细语种识别：国语 / 英语 / 粤语 / 韩语 / 日语 / 闽南语 / 法语 / 西班牙语 / 泰语 / 无歌词 / 其他外语。"""
        name = song.get("name") or ""
        arts = song.get("artists") or []
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        arts_lower = {a.lower() for a in arts}

        # 0. 无歌词 / 纯音乐
        if lyric_lang == "instrumental" or re.search(r"(纯音乐|Instrumental Collection)", blob, re.I):
            return "无歌词", "纯音乐/无词"

        # 1. 泰语
        if kb.THAI_RE.search(f"{name} {' '.join(arts)} {album}"):
            return "泰语", "泰语字符"

        # 2. 粤语（香港口语歌词 / 粤语填词人指纹 / 经典粤语曲库）
        lyricist_match = re.search(r"(?:作词|词)\s*[:：]\s*([^\n\r]+)", raw_lyric or "")
        lyricist = lyricist_match.group(1).strip() if lyricist_match else ""
        is_explicit_mandarin = bool(re.search(r"[\(（]国[\)）]|国语版", name))
        is_hk_artist = any(a in kb.HK_ARTISTS for a in arts)

        if not is_explicit_mandarin:
            if lyric_lang == "yue":
                return "粤语", "歌词含粤语特征词"
            if is_hk_artist and lyricist and kb.CANTONESE_LYRICIST_RE.search(lyricist) and not kb.MANDARIN_LYRICIST_RE.search(lyricist):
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

        # 3. 韩语
        if (
            lyric_lang == "ko"
            or bool(re.search(r"[\uac00-\ud7af]", f"{name} {' '.join(arts)} {album}"))
            or bool(arts_lower & kb.KPOP_UPBEAT_LOWER)
            or bool(arts_lower & kb.KR_BALLAD_LOWER)
        ):
            return "韩语", "韩语曲目/艺人"

        # 4. 日语
        if (
            lyric_lang == "ja"
            or bool(re.search(r"[\u3040-\u30ff]", f"{name} {' '.join(arts)}"))
            or bool(arts_lower & kb.JP_ARTISTS_LOWER)
        ):
            return "日语", "日语曲目/艺人"

        # 5. 闽南语 / 台语
        if kb.MINNAN_TITLE_RE.search(f"{name} {alia}"):
            return "闽南语", "闽南语/台语特征"

        # 6. 华语国语（若歌名与主歌手全为英文，即使有中文合唱/中文专辑也不归国语）
        has_han_name = bool(re.search(r"[\u4e00-\u9fff]", name))
        primary_art = arts[0] if arts else ""
        has_han_primary = bool(re.search(r"[\u4e00-\u9fff]", primary_art))
        if lyric_lang == "zh" or has_han_name or (has_han_primary and lyric_lang != "en"):
            return "国语", "华语国语"

        # 7. 法语 / 西班牙语 / 英语
        if (arts_lower & kb.FRENCH_ARTISTS_LOWER) or kb.FRENCH_TITLE_RE.search(name):
            # Carla Bruni 翻唱英文名曲如 The Winner Takes It All 归英语
            if not re.search(r"\b(The|You|Love|Winner|All|My|In|Of|To)\b", name):
                return "法语", "法语香颂/法语特征"
        if (arts_lower & kb.SPANISH_ARTISTS_LOWER) or kb.SPANISH_TITLE_RE.search(name):
            if not re.search(r"\b(Something|Gotta|Give|Havana|Never|Be|The|Same)\b", name, re.I):
                return "西班牙语", "西班牙语/拉丁流行"

        if re.search(r"[A-Za-z]", name):
            return "英语", "欧美英语"
        return "其他外语", "小语种"

    def _detect_genre(self, song: dict[str, Any], language: str) -> str:
        """判定曲风（音乐风格）。"""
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
            if re.search(r"(Remix|DJ|Dance|Party|舞娘|日不落|SEXY|ROLY|YES|뿜뿜)", name, re.I):
                return "舞曲与K-Pop"
            return "R&B与律动"
        if re.search(r"(古风|国风|仙剑|戏腔|青花|烟雨)", blob):
            return "古风与国风"
        return "流行"

    def _detect_mood(
        self, song: dict[str, Any], language: str, genre: str
    ) -> str:
        """判定情绪与活力氛围：活泼轻快 / 燃向提神 / 松弛慵懒 / 深情伤感 / 抒情治愈。"""
        name = song.get("name") or ""
        arts = song.get("artists") or []
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        arts_lower = {a.lower() for a in arts}

        # 明确伤感词优先于艺人默认（例如活泼歌手唱的抒情伤感曲）
        is_sad_title = bool(kb.SAD_TITLE_RE.search(name))
        is_upbeat_title = bool(kb.UPBEAT_TITLE_RE.search(name))

        # 1. 舞曲与 K-Pop / 西语拉丁 → 天然活泼轻快
        if genre == "舞曲与K-Pop":
            return "活泼轻快"
        if language == "西班牙语":
            return "活泼轻快"

        # 2. 摇滚与乐队中的燃向能量型
        if genre == "摇滚与乐队" and (arts_lower & kb.ENERGETIC_LOWER) and not is_sad_title:
            if is_upbeat_title:
                return "活泼轻快"
            return "燃向提神"

        # 3. 明确轻快活泼曲名或活泼型歌手（非伤感标题）
        if is_upbeat_title and not is_sad_title:
            return "活泼轻快"
        if (arts_lower & kb.LIVELY_ARTISTS_LOWER) and not is_sad_title:
            # 区分活泼 vs 松弛（例如陈绮贞、房东的猫更偏松弛慵懒，女团/王心凌/Jason Mraz/Lenka 更活泼）
            if (arts_lower & kb.CHILL_LOWER) and language in ("国语", "日语", "法语"):
                return "松弛慵懒"
            return "活泼轻快"

        # 4. 明确伤感/深夜emo
        if is_sad_title:
            return "深情伤感"

        # 5. 松弛慵懒（民谣/原声/香颂/R&B 慢摇）
        if (arts_lower & kb.CHILL_LOWER) or genre in ("民谣与独立", "乡村与原声", "爵士与拉丁香颂", "纯音乐与器乐"):
            return "松弛慵懒"

        # 6. 其余华语/港乐/欧美情歌默认温暖抒情治愈
        return "抒情治愈"

    @staticmethod
    def _detect_tags(song: dict[str, Any]) -> list[str]:
        """抽取实用场景/类型标签（影视OST、经典怀旧、现场/翻唱）。"""
        name = song.get("name") or ""
        album = song.get("album") or ""
        alia = " ".join(song.get("alia") or [])
        blob = f"{name} {album} {alia}"
        tags: list[str] = []

        if re.search(r"(电影|电视剧|网剧|动画|动漫|游戏|主题曲|插曲|片尾曲|片头曲|推广曲|原声|OST|Soundtrack)", blob, re.I):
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
        self, song: dict[str, Any], language: str, genre: str, mood: str
    ) -> tuple[str, str]:
        """将四维标签映射到方案 B 五大固定克制歌单。"""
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

        # 华语（国语 / 闽南语 / 无歌词）
        if genre in ("摇滚与乐队", "R&B与律动", "舞曲与K-Pop"):
            return "groove_band", f"华语{genre}"
        if genre in ("民谣与独立", "古风与国风", "纯音乐与器乐"):
            return "folk_indie", f"华语{genre}"
        return "mandarin_ballad", f"华语抒情 · {mood}"

    def classify_rule_single(
        self, song: dict[str, Any], raw_lyric: str = ""
    ) -> dict[str, Any]:
        """计算单曲的四维正交标签 + 方案 B 固定归属。"""
        lyric_lang = self.detect_lyric_language(raw_lyric)
        language, lang_note = self._detect_fine_language(song, raw_lyric, lyric_lang)
        genre = self._detect_genre(song, language)
        mood = self._detect_mood(song, language, genre)
        tags = self._detect_tags(song)
        bucket_id, bucket_note = self._map_to_bucket(song, language, genre, mood)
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

    def classify_with_llm_batch(
        self, songs: list[dict[str, Any]], lyrics_cache: dict[str, str]
    ) -> dict[str, dict[str, Any]]:
        """调用 OpenAI 兼容 API 对一批歌曲做四维语义精分。"""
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
            "语种 language 选项：国语 / 英语 / 粤语 / 韩语 / 日语 / 闽南语 / 法语 / 西班牙语 / 泰语 / 无歌词 / 其他外语\n"
            "情绪氛围 mood 选项：活泼轻快 / 抒情治愈 / 深情伤感 / 松弛慵懒 / 燃向提神\n"
            "曲风 genre 选项：流行 / 民谣与独立 / 摇滚与乐队 / R&B与律动 / 舞曲与K-Pop / 乡村与原声 / 古风与国风 / 爵士与拉丁香颂 / 纯音乐与器乐\n"
            "仅返回合法 JSON 对象：{\"items\": [{\"id\": 123, \"bucket_id\": \"...\", \"language\": \"...\", \"mood\": \"...\", \"genre\": \"...\", \"reason\": \"简短理由\"}]}"
        )

        results: dict[str, dict[str, Any]] = {}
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
            resp = requests.post(
                f"{base_url}/chat/completions", headers=headers, json=payload, timeout=60
            )
            resp.raise_for_status()
            parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
            by_id = {str(s["id"]): s for s in batch}
            for item in parsed.get("items") or []:
                sid = str(item.get("id"))
                bid = item.get("bucket_id")
                if bid in self.valid_bucket_ids and sid in by_id:
                    results[sid] = {
                        "bucket_id": bid,
                        "language": item.get("language") or "国语",
                        "mood": item.get("mood") or "抒情治愈",
                        "genre": item.get("genre") or "流行",
                        "tags": self._detect_tags(by_id[sid]),
                        "source": f"llm:{model}",
                        "locked": False,
                        "reason": item.get("reason") or "AI 四维语义分类",
                        "updated_at": int(time.time()),
                    }
        return results

    def classify_all(
        self,
        songs: list[dict[str, Any]],
        existing: dict[str, dict[str, Any]],
        lyrics_cache: dict[str, str],
        use_llm: bool = False,
        only_unclassified: bool = True,
    ) -> dict[str, dict[str, Any]]:
        """批量分类全部或未分类曲目，始终保留用户已锁定的手动微调。"""
        merged = dict(existing)
        targets = []
        for s in songs:
            sid = str(s["id"])
            prev = merged.get(sid)
            if prev and prev.get("locked"):
                # 若旧锁定条目缺少多维字段，补齐多维标签但不改用户锁定的 bucket_id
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
                and prev.get("language")
                and prev.get("mood")
            ):
                continue
            targets.append(s)

        if not targets:
            return merged

        llm_hits: dict[str, dict[str, Any]] = {}
        if use_llm and self.llm_config.get("enabled") and self.llm_config.get("api_key"):
            llm_hits = self.classify_with_llm_batch(targets, lyrics_cache)

        for s in targets:
            sid = str(s["id"])
            if sid in llm_hits:
                merged[sid] = llm_hits[sid]
            else:
                merged[sid] = self.classify_rule_single(s, lyrics_cache.get(sid, ""))

        return merged
