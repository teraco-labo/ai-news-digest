#!/usr/bin/env python3
"""
世界一わかりやすいAIニュース — 音声生成
edge-tts (Microsoft Neural voices) を使用。APIキー・費用不要。
"""

import asyncio
import json
import re
from datetime import datetime
from email.utils import formatdate
from pathlib import Path
from typing import Dict, List

REPO_DIR    = Path(__file__).parent
PODCAST_DIR = REPO_DIR / "podcast"

CATEGORIES_JA = {
    "model":    "モデル・リリース",
    "research": "研究・技術",
    "business": "ビジネス・産業",
    "policy":   "政策・倫理",
    "tools":    "ツール・開発",
}

WEEKDAYS_JA = ["月", "火", "水", "木", "金", "土", "日"]

VOICE    = "ja-JP-NanamiNeural"
# 公開URLは monetize_config.json で一元管理する（アカウント移管・独自ドメイン対応）
try:
    from monetize import podcast_url as _podcast_url
    BASE_URL = _podcast_url()
except Exception:
    BASE_URL = "https://teraco-labo.github.io/ai-news-digest"


def _cover_url() -> str:
    """カバー画像のURL。画像の中身から作った印を ?v= で付ける。

    Spotify や Apple は一度取り込んだカバーを、同じURLのまま中身が変わっても
    取り直さない。中身が変われば別のURLになるので、確実に反映される。
    （以前は更新日時を使っていたが、git で取り出すたびに日付が変わり、
    同じ日に差し替えると前のURLのままになっていた。2026-10-04 に変更）
    """
    base = f"{BASE_URL}/podcast/cover.jpg"
    try:
        import hashlib
        return f"{base}?v={hashlib.md5((PODCAST_DIR / 'cover.jpg').read_bytes()).hexdigest()[:8]}"
    except Exception:
        return base


PODCAST_EMAIL = "fujisaki@teraco-labo.com"

# カテゴリごとの最大記事数（合計 14 件程度を Gemini に渡す）
# 重要度順で選ばれ、最終的に Gemini が9〜11件を選んで15分前後に深掘りする
MAX_PER_CATEGORY = {
    "model":    3,
    "research": 3,
    "business": 3,
    "policy":   2,
    "tools":    3,
}

# 記事間のつなぎフレーズ（ローテーション）
_TRANSITIONS = [
    "次のニュースです。",
    "続いてこちら。",
    "次のトピックです。",
    "もう一件ご紹介します。",
    "次のニュースに参ります。",
]

# ---------------------------------------------------------------------------
# TTS 発音改善：略語・固有名詞をカタカナに変換
# ---------------------------------------------------------------------------
_TTS_REPLACEMENTS = [
    # --- 読み間違いの直し（2026-10-25 藤崎さん「骨太（ほねぶと）を『ほねふと』と言っている」）---
    ("骨太", "ほねぶと"),
    # --- Teraco Shelf（2026-10-09 登録・同日 Teraco Library から改名）---
    ("Teraco Shelf", "テラコシェルフ"),
    ("TERACO SHELF", "テラコシェルフ"),
    ("TeracoShelf", "テラコシェルフ"),
    # --- Teraco Manga（2026-10-13 登録）---
    ("Teraco Manga", "テラコマンガ"),
    ("TERACO MANGA", "テラコマンガ"),
    ("TeracoManga", "テラコマンガ"),
    # --- Teraco Studio（2026-10-05 登録）---
    ("Teraco Studio", "テラコスタジオ"),
    ("TERACO STUDIO", "テラコスタジオ"),
    ("TeracoStudio", "テラコスタジオ"),
    # --- Teraco Health（2026-09-28 登録）---
    ("Teraco Health", "テラコヘルス"),
    ("TERACO HEALTH", "テラコヘルス"),
    ("TeracoHealth", "テラコヘルス"),
    # --- Teraco Slide（2026-09-28 登録）---
    ("Teraco Slide", "テラコスライド"),
    ("TERACO SLIDE", "テラコスライド"),
    ("TeracoSlide", "テラコスライド"),
    # --- Teraco Customer（2026-09-20 登録）---
    ("Teraco Customer", "テラコカスタマー"),
    ("TERACO CUSTOMER", "テラコカスタマー"),
    ("TeracoCustomer", "テラコカスタマー"),
    # --- Teraco Hub（2026-09-11 登録）---
    ("Teraco Hub", "テラコハブ"),
    ("TERACO HUB", "テラコハブ"),
    ("TeracoHub", "テラコハブ"),
    # --- 運営元まわりの読み（辞書登録）---
    # 番組名は「世界一わかりやすいAIニュース」で日本語なので変換は不要。
    # Teraco News はフッターの署名にだけ使う通称。万一読み上げに混ざっても
    # 変な読みにならないよう登録しておく。
    # 長い表記から先に置換すること（"Teraco" 単体を先に処理すると
    # "Teraco News" が壊れるため、必ずこの順序を守る）。
    ("Teraco Voice", "テラコボイス"),   # 本人の声クローンの製品名（2026-09-05 登録）
    ("TERACO VOICE", "テラコボイス"),
    ("TeracoVoice",  "テラコボイス"),
    ("Teraco News", "テラコニュース"),
    ("TERACO NEWS", "テラコニュース"),
    ("TeracoNews",  "テラコニュース"),
    ("TERACO.LABO", "テラコラボ"),
    ("Teraco",      "テラコ"),
    ("TERACO",      "テラコ"),
    ("ChatGPT",   "チャットジーピーティー"),
    ("GPT-4o",    "ジーピーティーフォーオー"),
    ("GPT-4",     "ジーピーティーフォー"),
    ("GPT-5.5",   "ジーピーティーファイブポイントファイブ"),
    ("GPT-5",     "ジーピーティーファイブ"),
    ("GPT-o3",    "ジーピーティーオースリー"),
    ("GPT-o4",    "ジーピーティーオーフォー"),
    ("GPT",       "ジーピーティー"),
    ("LLMs",      "エルエルエム"),
    ("LLM",       "エルエルエム"),
    ("xAI",       "エックスエーアイ"),
    ("OpenAI",    "オープンエーアイ"),
    ("AGI",       "エージーアイ"),
    ("APIs",      "エーピーアイ"),
    ("API",       "エーピーアイ"),
    ("DeepSeek",  "ディープシーク"),
    ("GitHub",    "ギットハブ"),
    ("AWS",       "エーダブリューエス"),
    ("TSMC",      "ティーエスエムシー"),
    ("SpaceX",    "スペースエックス"),
    ("CEO",       "シーイーオー"),
    ("CTO",       "シーティーオー"),
    ("CFO",       "シーエフオー"),
    ("IPO",       "アイピーオー"),
    ("EU",        "ヨーロッパ連合"),
    ("FCC",       "米国連邦通信委員会"),
    ("SDK",       "エスディーケー"),
    ("RLHF",      "アールエルエイチエフ"),
    ("SOTA",      "最先端"),
    # 2026-11-06 藤崎さん「ニュースの時にてらこ先生が『3本目は』を『なんぼんめは』という癖がある」。
    # ElevenLabs は漢数字の「三本目」を「なんぼんめ」と読み違えるので、何本目はかなで渡す（読み上げ台本はかなで書く決まり）
    ("一本目", "いっぽんめ"),
    ("1本目", "いっぽんめ"),
    ("１本目", "いっぽんめ"),
    ("二本目", "にほんめ"),
    ("2本目", "にほんめ"),
    ("２本目", "にほんめ"),
    ("三本目", "さんぼんめ"),
    ("3本目", "さんぼんめ"),
    ("３本目", "さんぼんめ"),
    ("四本目", "よんほんめ"),
    ("4本目", "よんほんめ"),
    ("４本目", "よんほんめ"),
    ("五本目", "ごほんめ"),
    ("5本目", "ごほんめ"),
    ("５本目", "ごほんめ"),
    ("六本目", "ろっぽんめ"),
    ("6本目", "ろっぽんめ"),
    ("６本目", "ろっぽんめ"),
    ("七本目", "ななほんめ"),
    ("7本目", "ななほんめ"),
    ("７本目", "ななほんめ"),
    ("八本目", "はっぽんめ"),
    ("8本目", "はっぽんめ"),
    ("８本目", "はっぽんめ"),
    ("九本目", "きゅうほんめ"),
    ("9本目", "きゅうほんめ"),
    ("９本目", "きゅうほんめ"),
    ("十本目", "じゅっぽんめ"),
]


def preprocess_for_tts(text: str) -> str:
    """TTS 読み上げ用にテキストを前処理する。"""
    if not text:
        return text
    for pattern, replacement in _TTS_REPLACEMENTS:
        text = text.replace(pattern, replacement)
    # 英数字と日本語の境界にスペース挿入（NanamiNeural が自然に読むため）
    text = re.sub(r"([A-Za-z0-9])([ぁ-んァ-ン一-龯])", r"\1 \2", text)
    text = re.sub(r"([ぁ-んァ-ン一-龯])([A-Z])", r"\1 \2", text)
    return text


def clean_text(text: str) -> str:
    """Remove HTML tags and decode common entities."""
    text = re.sub(r"<[^>]+>", "", text)
    for k, v in {"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"',
                 "&#8217;": "'", "&#8220;": "「", "&#8221;": "」",
                 "&#8230;": "…", "\xa0": " "}.items():
        text = text.replace(k, v)
    return text.strip()


# ---------------------------------------------------------------------------
# 重要記事の選定（カテゴリごとに上位 N 件）
# ---------------------------------------------------------------------------

def select_top_articles(articles_by_category: Dict[str, List[Dict]]) -> Dict[str, List[Dict]]:
    selected: Dict[str, List[Dict]] = {}
    for cat, articles in articles_by_category.items():
        max_n = MAX_PER_CATEGORY.get(cat, 2)
        sorted_arts = sorted(articles, key=lambda a: a.get("importance", 2), reverse=True)
        selected[cat] = sorted_arts[:max_n]
    return selected


# ---------------------------------------------------------------------------
# Script builder
# ---------------------------------------------------------------------------

def build_script(articles_by_category: Dict[str, List[Dict]], date: datetime) -> str:
    date_str = date.strftime("%Y年%m月%d日")
    weekday  = WEEKDAYS_JA[date.weekday()]

    selected    = select_top_articles(articles_by_category)
    total       = sum(len(v) for v in selected.values())
    trans_index = 0

    lines: List[str] = []

    # ---- オープニング ----
    lines.append(
        f"世界一わかりやすいAIニュース。"
        f"{date_str}、{weekday}曜日版をお届けします。"
        f"本日は特に注目の{total}件をピックアップし、内容まで詳しく解説します。"
        f"ではさっそく参りましょう。"
    )
    lines.append("")

    article_num = 0
    first_in_category = True

    for category, cat_name in CATEGORIES_JA.items():
        articles = selected.get(category, [])
        if not articles:
            continue

        # カテゴリ見出し
        lines.append(f"■ {cat_name}のコーナーです。")
        lines.append("")
        first_in_category = True

        for article in articles:
            article_num += 1

            # ---- 記事間のつなぎ（最初の記事はスキップ）----
            if not first_in_category:
                transition = _TRANSITIONS[trans_index % len(_TRANSITIONS)]
                trans_index += 1
                lines.append(transition)
                lines.append("")
            first_in_category = False

            # フィールド取得・クリーニング
            title   = preprocess_for_tts(clean_text(
                article.get("title_ja") or article.get("title_en") or ""
            ))
            summary = preprocess_for_tts(clean_text(article.get("summary") or ""))
            source  = preprocess_for_tts(clean_text(article.get("source") or ""))

            if summary in ("Read the full article for details.", "詳細は記事をご覧ください。"):
                summary = ""

            # 番号＋タイトル
            title_clean = title.rstrip("。．.")
            lines.append(f"{article_num}つ目。{title_clean}。")

            if source:
                lines.append(f"（{source} より）")

            if summary:
                if len(summary) > 500:
                    summary = summary[:497] + "…"
                lines.append(summary)

            lines.append("")

        # カテゴリ間のブリッジ
        lines.append("")

    # ---- クロージング ----
    lines.append(
        f"以上、本日の注目 {total}件をお届けしました。"
        "世界一わかりやすいAIニュース、また明日もお楽しみに。"
    )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Audio generation (edge-tts, async)
# ---------------------------------------------------------------------------

async def _generate_async(script: str, output_path: Path) -> None:
    import edge_tts
    communicate = edge_tts.Communicate(script, VOICE)
    await communicate.save(str(output_path))


def _run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                return pool.submit(asyncio.run, coro).result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


# ---------------------------------------------------------------------------
# RSS feed（Spotify / Apple Podcasts 対応フォーマット）
# ---------------------------------------------------------------------------

def _rfc2822(date_str: str, offset_sec: int = 0) -> str:
    """'YYYY-MM-DD' → RFC 2822 形式（Spotify の pubDate に必要）。offset_sec でずらせる（Xニュースは5分あと）。"""
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        # 毎朝 JST 06:00 (= UTC 21:00 前日) に設定
        import calendar, time
        ts = calendar.timegm(dt.timetuple()) + 21 * 3600 + offset_sec  # UTC 21:00 前日 → 簡易
        return formatdate(ts, usegmt=True)
    except Exception:
        return formatdate(usegmt=True)


def _hms(seconds) -> str:
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        seconds = 0
    h, rem = divmod(seconds, 3600)
    m, s   = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"



SHOW_TITLE = "世界一わかりやすいAIニュース｜てらこ先生"
"""配信先（Spotify/Apple）に出す番組名。**ここだけ発信者名を添える。**

サイト名・記事タイトル・音声の中の名乗りは「世界一わかりやすいAIニュース」のまま
（音声で毎回「てらこ先生の〜、てらこ先生です」と言うのは冗長なため）。
名前は後ろに置く。配信アプリの一覧は15〜18字ほどで切られるので、前に置くと
いちばんのウリである「世界一わかりやすい」が消える（2026-09-07 藤崎さんと決定）。
"""
PODCAST_AUTHOR = "てらこ先生"


DEFAULT_SHOW_DESCRIPTION = (
    "毎朝6時配信。AIの最新ニュースを、専門用語ぜんぶに解説をつけてお届けします。"
    "聴いていて分からなかった言葉は、各回の説明欄にある記事版ですべて確認できます。"
    "予備知識がなくても置いていかれません。"
    "毎週土曜の朝に「てらこ先生メール」をお届けしています（無料）→ https://teracosensei.substack.com/embed")


def _show_description() -> str:
    """番組全体の説明。Spotify の番組ページに出る、この番組を選ぶ理由になる一文。

    「用語ぜんぶに解説がつく」がこの番組の核なので、必ずそこから書く
    （2026-09-07 まで「厳選してわかりやすくお届け」だけで、核が抜けていた）。
    """
    try:
        import monetize
        d = monetize.load_config().get("podcast", {}).get("description")
        if d:
            return d
    except Exception:
        pass
    return DEFAULT_SHOW_DESCRIPTION


def _episode_description(ep: Dict) -> str:
    """エピソードの説明欄（概要欄）。音声だけ聴いた人を、用語解説つきの記事へ案内する。
    この番組の強みは「記事中の専門用語にぜんぶ注釈がつく」ことなので、必ずリンクを置く。"""
    date = ep.get("date", "")
    article = f"{BASE_URL}/ai-news-{date}.html"
    # 台本つきプレイヤーへのリンクはここには置かない。Spotify で聴いている人は
    # すでに音声を聴けているので行く理由がなく、リンクが増えるほど記事が押されなくなる
    # （2026-09-07 藤崎さんの判断）。プレイヤーはサイト内からの導線として残す
    text = f"{ep.get('title','')}。"
    # 冒頭に「今日の3行まとめ」を置く。Substack はこの欄をそのまま本文に取り込むので、
    # 音声だけでなく中身も読めるようにする。用語の解説は記事版にだけ残す（2026-11-05 藤崎さんの判断）
    try:
        import digest_page
        page = REPO_DIR / f"ai-news-{date}.html"
        lines = digest_page.extract_overview(page.read_text(encoding="utf-8")) if page.exists() else []
    except Exception:
        lines = []
    if lines:
        marks = "①②③④⑤"
        text += "\n\n今日の3行まとめ\n" + "\n".join(f"{marks[i]} {l}" for i, l in enumerate(lines[:5])) + "\n\n"
    else:
        text += " "
    text += f"この回に出てきた専門用語・企業名は、記事版ですべて解説つきで読めます → {article}"
    try:
        import monetize, site_theme
        mail = site_theme.newsletter_links(monetize.load_config())["signup_url"]
        if mail:
            text += f" ／ 毎週土曜のまとめをメールで受け取る（無料）→ {mail}"
    except Exception:
        pass
    # 2026-12-11 ElevenLabs の紹介（PR）。リンクのすぐ前に開示文（軍配チェック済み）
    try:
        import monetize
        el = next((o for o in monetize.active_offers(monetize.load_config()) if o.get("id") == "elevenlabs"), None)
        if el:
            text += ("\n\n【PR】この番組の音声版は、ElevenLabs（イレブンラボ）という音声AIで作った、てらこ先生の声のクローンが読んでいます。"
                     "てらこ先生は ElevenLabs の独立したアフィリエイト（個人で紹介に参加）で、この紹介リンクから有料プランに申し込まれると、紹介料を受け取ることがあります。"
                     f"自分の声で読み上げを作ってみたい方はこちら → {el['url']}")
    except Exception:
        pass
    return text.replace("&", "&amp;").replace("<", "&lt;")

def _feed_ready(episodes: List[Dict], today: str) -> List[Dict]:
    """Spotify などに配る feed.xml に載せてよい回だけを返す。

    当日の回は、本人の声（Teraco Voice）への差し替えが済むまで載せない。
    Spotify は同じURLの音声を取り直さないため、先に載せると edge-tts 版が
    そのまま残ってしまう（2026-09-05 に実際に起きた）。
    日付が変わった回は、差し替えが済んでいなくても載せる（Mac が寝ていた日の保険）。
    """
    voices_file = PODCAST_DIR / "voices.json"
    try:
        voices = json.loads(voices_file.read_text(encoding="utf-8"))
    except Exception:
        voices = {}
    out = []
    for e in episodes:
        d = e.get("date", "")
        if d != today or voices.get(d, {}).get("teraco"):
            out.append(e)
    return out


def update_feed(date: datetime, audio_file: Path) -> None:
    """episodes.json と Spotify/Apple 対応 feed.xml を更新する。"""
    PODCAST_DIR.mkdir(exist_ok=True)
    episodes_file = PODCAST_DIR / "episodes.json"

    episodes: List[Dict] = []
    if episodes_file.exists():
        try:
            episodes = json.loads(episodes_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    date_str   = date.strftime("%Y-%m-%d")
    # 音声は Cloudflare R2 に置く（上げられなければサイトの podcast/ に置く保険つき）。
    # 置き場所と URL の決め方は podcast_store.py に一本化してある
    import podcast_store
    podcast_store.publish(date_str)
    audio_url  = podcast_store.audio_url(date_str)
    size_bytes = audio_file.stat().st_size

    # ffprobe で正確な duration を取得（ビットレートが可変でも正しい値）
    duration_sec = 0
    try:
        import subprocess, shutil
        if shutil.which("ffprobe"):
            r = subprocess.run([
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(audio_file),
            ], capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip():
                duration_sec = int(float(r.stdout.strip()))
    except Exception:
        pass
    # フォールバック: 80kbps として概算
    if not duration_sec:
        duration_sec = size_bytes // 10000

    # 同じ日を作り直したとき（Teraco Voice への差し替えなど）は番号を据え置く。
    # 以前は「既存数+1」を先に計算していたため、作り直すたびに番号が1つ進んでいた
    existing = next((e for e in episodes if e.get("date") == date_str), None)
    episodes = [e for e in episodes if e.get("date") != date_str]
    # 新しい日は「これまでの最大番号+1」。以前の「件数+1」は一覧を60件で切っているため
    # 61で止まったままだった（2026-09-05 に発見。当面は番号がそこから続く）
    _nums = [int(e.get("episode_num") or 0) for e in episodes]
    ep_num = existing.get("episode_num") if existing and existing.get("episode_num") else (max(_nums) + 1 if _nums else 1)
    # guid（Spotify などが各回を見分ける目印）は、その回を最初に作ったときの値を引き継ぐ。
    # 以前は音声URLをそのまま guid にしていたので、置き場所を R2 に移しても
    # guid が変わらないよう、ここで固定する（変わると全話が新しい回として重複する）
    guid = (existing or {}).get("guid") or (existing or {}).get("url") or audio_url
    episodes.insert(0, {
        "date":        date_str,
        "title":       __import__("site_theme").issue_label(date_str),
        "url":         audio_url,
        "guid":        guid,
        "size":        size_bytes,
        "duration":    duration_sec,
        "episode_num": ep_num,
    })
    # Spotify は size=0 / duration=0 のアイテムでパースに失敗する。
    # 必ず実体のある音声を持つエピソードのみフィードに含める。
    def _has_valid_audio(e: Dict) -> bool:
        try:
            return int(e.get("size", 0)) > 0 and int(e.get("duration", 0)) > 0
        except (TypeError, ValueError):
            return False
    episodes = [e for e in episodes if _has_valid_audio(e)]
    episodes = episodes[:60]

    episodes_file.write_text(
        json.dumps(episodes, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    write_feed(episodes, date_str)



X_EPISODES_FILE = PODCAST_DIR / "x_episodes.json"


def _x_feed_episodes() -> List[Dict]:
    """Xニュースの回（podcast/x_episodes.json）。中身のある回だけ。"""
    try:
        xs = json.loads(X_EPISODES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    return [dict(e, kind="x") for e in xs if int(e.get("size") or 0) > 0 and int(e.get("duration") or 0) > 0]


def _x_description(ep: Dict) -> str:
    text = ep.get("description") or f"{ep.get('title', '')}。"
    return text.replace("&", "&amp;").replace("<", "&lt;")


def write_feed(episodes: List[Dict], date_str: str) -> None:
    """feed.xml を書く（AIニュースの回＋Xニュースの回）。2026-12-11 に update_feed から切り出した。"""
    # ---- feed.xml に載せる回を選ぶ ----
    # Spotify は一度取り込んだ音声を、同じURLで中身を差し替えても取り直さない。
    # 朝はクラウドが edge-tts 版を作り、そのあと Mac が本人の声（Teraco Voice）に
    # 差し替えるので、当日分をすぐフィードに載せると Spotify には edge-tts 版が残る。
    # そこで「本人の声になった回」だけを載せる。ただし Mac が寝ていた日に配信が
    # 途切れないよう、日付が変わった回は声にかかわらず載せる（保険）。
    feed_episodes = _feed_ready(episodes, date_str)
    # 2026-12-11〜 Xニュース（イロハさん1人・毎日）の回も同じ番組に載せる。台帳は podcast/x_episodes.json（episodes.json には混ぜない）
    feed_episodes = sorted(feed_episodes + _x_feed_episodes(),
                           key=lambda e: (e.get("date", ""), 1 if e.get("kind") == "x" else 0), reverse=True)

    # ---- feed.xml ----
    items_xml = ""
    for i, ep in enumerate(feed_episodes):
        is_x      = ep.get("kind") == "x"
        ep_ep_num = ep.get("episode_num", len(feed_episodes) - i)
        dur_hms   = _hms(ep.get("duration", 0))
        pub       = _rfc2822(ep.get("date", ""), 300 if is_x else 0)   # Xニュースは AIニュースの5分あと
        desc      = _x_description(ep) if is_x else _episode_description(ep)
        # Xニュースの回には話数を付けない。GitHub の Python 3.11 は f-string の {} の中に \n を書けないので、先に作っておく（2026-12-13）
        ep_num_xml = "" if is_x else f"    <itunes:episode>{ep_ep_num}</itunes:episode>\n"
        items_xml += f"""
  <item>
    <title>{ep['title']}</title>
    <itunes:title>{ep['title']}</itunes:title>
    <description>{desc}</description>
    <itunes:summary>{desc}</itunes:summary>
    <author>{PODCAST_EMAIL}</author>
    <itunes:author>{PODCAST_AUTHOR}</itunes:author>
{ep_num_xml}    <itunes:episodeType>full</itunes:episodeType>
    <itunes:duration>{dur_hms}</itunes:duration>
    <itunes:explicit>false</itunes:explicit>
    <enclosure url="{ep['url']}" length="{ep.get('size', 0)}" type="audio/mpeg"/>
    <pubDate>{pub}</pubDate>
    <guid isPermaLink="false">{ep.get('guid') or ep['url']}</guid>
  </item>"""

    feed_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
  xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
  xmlns:podcast="https://podcastindex.org/namespace/1.0">
<channel>
  <title>{SHOW_TITLE}</title>
  <itunes:title>{SHOW_TITLE}</itunes:title>
  <description>{_show_description()}</description>
  <itunes:summary>{_show_description()}</itunes:summary>
  <link>{BASE_URL}</link>
  <language>ja</language>
  <author>{PODCAST_EMAIL} (てらこ先生)</author>
  <managingEditor>{PODCAST_EMAIL} (てらこ先生)</managingEditor>
  <copyright>てらこ先生</copyright>
  <itunes:author>てらこ先生</itunes:author>
  <itunes:owner>
    <itunes:name>てらこ先生</itunes:name>
    <itunes:email>{PODCAST_EMAIL}</itunes:email>
  </itunes:owner>
  <image>
    <url>{_cover_url()}</url>
    <title>{SHOW_TITLE}</title>
    <link>{BASE_URL}</link>
  </image>
  <itunes:image href="{_cover_url()}"/>
  <itunes:explicit>false</itunes:explicit>
  <itunes:type>episodic</itunes:type>
  <itunes:category text="Technology">
    <itunes:category text="Tech News"/>
  </itunes:category>
  {items_xml}
</channel>
</rss>"""

    (PODCAST_DIR / "feed.xml").write_text(feed_xml, encoding="utf-8")
    print(f"  ✓ RSS feed: {len(episodes)} episodes")

# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_podcast(articles_by_category: Dict[str, List[Dict]], date: datetime) -> bool:
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        print("⚠️  edge-tts not found. Run: pip install edge-tts")
        return False

    PODCAST_DIR.mkdir(exist_ok=True)
    date_str = date.strftime("%Y-%m-%d")

    # 1. 原稿生成
    print("  原稿を作成中...")
    script     = build_script(articles_by_category, date)
    char_count = len(script)
    est_min    = char_count // 250
    print(f"  原稿: {char_count} 文字 (推定約{est_min}分)")

    script_file = PODCAST_DIR / f"script-{date_str}.txt"
    script_file.write_text(script, encoding="utf-8")

    # 2. 音声生成
    output_file = PODCAST_DIR / f"ai-news-{date_str}.mp3"
    print(f"  音声生成中 ({VOICE})…")
    _run(_generate_async(script, output_file))

    size_mb = output_file.stat().st_size / 1_048_576
    print(f"  ✓ {output_file.name} ({size_mb:.1f} MB)")
    print(f"  📁 ローカルパス: {output_file.resolve()}")

    # 3. RSS 更新（音声を R2 へ上げるのもここ）
    update_feed(date, output_file)
    import podcast_store
    print(f"  🌐 公開URL: {podcast_store.audio_url(date_str)}")

    return True


# ---------------------------------------------------------------------------
# ローカルテスト用
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    date = datetime.strptime(sys.argv[1], "%Y-%m-%d") if len(sys.argv) > 1 else datetime.now()
    test_data: Dict[str, List[Dict]] = {
        "model": [
            {"title_ja": "オープンエーアイ、推論能力が向上した新モデルを発表",
             "title_en": "OpenAI releases GPT-5 with improved reasoning",
             "summary": "オープンエーアイは、複数ステップの推論とコーディングタスクで大幅な改善を遂げた最新モデルを発表しました。従来比で推論精度が40%向上しており、医療診断や法律文書の解析にも活用できるとしています。",
             "source": "TechCrunch", "importance": 3},
        ],
        "business": [
            {"title_ja": "アンソロピック、評価額9000億ドルで新たな資金調達へ",
             "title_en": "Anthropic raises $50B at $900B valuation",
             "summary": "エーアイ安全企業のアンソロピックが、評価額9000億ドルで新たな資金調達ラウンドを検討していることが明らかになりました。",
             "source": "VentureBeat", "importance": 2},
        ],
    }
    success = generate_podcast(test_data, date)
    print("✅ Done" if success else "❌ Failed")
