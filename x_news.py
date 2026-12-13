#!/usr/bin/env python3
"""Xニュース（毎日・イロハさん1人のアナウンス）を作って、AIニュースと同じポッドキャストの番組に載せる（2026-12-11〜）。

藤崎さんの設計（2026-12-09）：Xニュースは毎日・イロハさんだけのアナウンス・ElevenLabs に送る字数で1本1,550字まで。
2026-12-11 藤崎さん「API 有料で買ってるんだからちゃんと使わないとね」→ 作る（AIニュースと同じ番組に2本目の回として載せる）。

材料：X の公式 API で毎朝5:30に読んだ AI の発信者の投稿（~/ai-office/bin/x_api/read.py → ~/ai-office/work/amber-news/out/x_受け箱.json）。
      ニュースまとめ（秀一さん専用）が使ったあとは out/<日付>_x.json に残るので、どちらかを読む（受け箱は動かさない）。
台本：Claude（サブスク枠・claude -p）。公式の情報で裏を取れたことだけを話す。反応の数・「話題になっている」は言わない。
声：イロハさん（ElevenLabs・podcast_teraco_voice の共用部品・台帳の番組名は「Xニュース」）。上限を超えたら縮めてから作る。
公開：R2 に x-news-<日付>.mp3、台帳 podcast/x_episodes.json、feed.xml（generate_podcast.write_feed が AI ニュースと合流させる）。

使い方：
  python3 x_news.py 日付 --sample 出力.mp3   … 作るだけ（公開しない）
  python3 x_news.py --publish 日付            … 作って公開（定時の x-news.sh から）
戻り値 0=公開した／3=作成済み／2=材料がない／4=上限内に縮められない／1=失敗
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
AMBER_OUT = Path.home() / "ai-office" / "work" / "amber-news" / "out"
PODCAST = HERE / "podcast"
X_EPISODES = PODCAST / "x_episodes.json"
WEEK = "月火水木金土日"

PROMPT = """あなたは「世界一わかりやすいAIニュース」のアシスタント、イロハです。
今日は一人で「エックスニュース」を担当します。AIの発信者が X に書いた投稿から、AIに詳しくない人にも役立つ話題を選んで紹介する、約3分の音声番組です。

# 材料（{date_ja}の朝に読んだ X の投稿）
{material}

# 決まり
- 取り上げるのは2〜3つ。AIに詳しくない社会人が「へえ」「使ってみたい」と思えるものを優先する。開発者向けの細かい話は入れない
- **必ず WebSearch / WebFetch で公式の情報（各社の発表・公式ブログ・ヘルプ）を開いて裏を取る**。取れなかった細部は話さない。数字・日付・名前は公式どおり
- 開くページは1つの話題につき公式ページ1〜2枚まで。PDF・論文・x.com のページは開かない
- 投稿した人（アカウント）は話題の最初に一言だけ（例「オープンエーアイの公式アカウントが、〜と発表しました」）
- 「どれくらい反応があったか」「話題になっている」「バズっている」とは言わない（反応の数は使わない）
- 海外の新機能は、公式で分かるときだけ「日本で使えるか」を一言添える
- 英語の名前・略語はカタカナで書く（例 ChatGPT→チャットジーピーティー、Google→グーグル）。数字は漢数字（例 3→三、2026年→二〇二六年）
- 1文は短く。です・ます。落ち着いた明るい口調。「！」は使わない
- 台本の話す文の合計は{lo}〜{hi}字。{hi}字は超えない

# 型
1. 冒頭：「おはようございます。世界一わかりやすいAIニュース、エックスニュースです。アシスタントのイロハがお届けします。今日は{date_ja}。」に続けて、今日の話題を一言で予告
2. 話題ごとに：誰が何を言ったか → 公式で分かった中身 → 暮らしや仕事での意味
3. 締め：「エックスニュースでした。てらこ先生のAIニュースもあわせてどうぞ。また明日の朝に、お会いしましょう。」

# 返す形
台本だけを、1行に1つずつ「[イロハ] 話す文」の形で。前置き・見出し・説明・コードフェンスは書かない。"""


def _date_ja(date: str) -> str:
    d = datetime.strptime(date, "%Y-%m-%d")
    return f"{d.month}月{d.day}日、{WEEK[d.weekday()]}曜日"


def load_posts(date: str) -> list:
    """その朝に読んだ投稿。受け箱（未使用）→ ニュースまとめが使ったあとの写しの順に探す。受け箱は動かさない。"""
    for f in (AMBER_OUT / "x_受け箱.json", AMBER_OUT / f"{date}_x.json", AMBER_OUT / f"x_受け箱_{date}使用済み.json"):
        if f.exists():
            try:
                xs = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            xs = [x for x in xs if str(x.get("time", ""))[:10] >= _days_before(date, 2)] or xs
            if xs:
                return xs
    return []


def _days_before(date: str, n: int) -> str:
    from datetime import timedelta
    return (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=n)).strftime("%Y-%m-%d")


def material(xs: list, n: int = 25) -> str:
    # 2026-12-11 材料と開くページが多すぎると claude -p の中身があふれた（Autocompact is thrashing）ので、25件・1件500字までに絞る
    return "\n".join(f"■ {x.get('who', '')}（{str(x.get('time', ''))[:16]}）{x.get('url', '')}\n{str(x.get('text', ''))[:500]}" for x in xs[:n])


def write_script(date: str, out: Path, log) -> bool:
    import podcast_teraco_voice as pv
    xs = load_posts(date)
    if not xs:
        log.write(f"{date} の X の投稿が見つかりません（読み取り前か、読めなかった日）\n")
        return False
    prompt = PROMPT.format(date_ja=_date_ja(date), material=material(xs), lo=1250, hi=1400)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    exe = shutil.which("claude") or str(Path.home() / ".npm-global/bin/claude")
    for attempt in range(2):   # 2026-12-11 1回目に中身があふれて失敗することがあった。2026-12-13 MCP を読まない形にしたので2回まで
        r = subprocess.run([exe, "-p", "--output-format", "text",
                            "--tools", "WebSearch", "WebFetch", "--allowedTools", "WebSearch", "WebFetch", "--strict-mcp-config"],
                           input=prompt, capture_output=True, text=True, timeout=1800, env=env, cwd=str(AMBER_OUT.parent))
        lines = [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("[イロハ]")]
        if sum(len(l) for l in lines) > 600:
            out.write_text("\n".join(lines) + "\n", encoding="utf-8")
            log.write(f"台本ができました（{len(lines)}行・材料 {len(xs)}件）\n")
            return True
        log.write(f"台本が作れませんでした（{attempt + 1}回目）: {(r.stdout + r.stderr)[-300:]}\n")
    return False


def build(date: str, script: Path, out_mp3: Path, log, kind: str = "本番") -> int:
    import podcast_teraco_voice as pv
    pv.PROGRAM = "Xニュース"
    pv.KIND = kind
    if not pv.shrink_script(script, log):
        return 4
    pv.build(script, out_mp3, log)
    return 0


def _duration(p: Path) -> int:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return int(float(r.stdout.strip() or 0))


def publish(date: str, log) -> int:
    import podcast_store
    import generate_podcast as gp
    eps = json.loads(X_EPISODES.read_text(encoding="utf-8")) if X_EPISODES.exists() else []
    if any(e.get("date") == date for e in eps):
        log.write(f"{date} のXニュースは公開済み\n")
        return 3
    script = PODCAST / f"x-script-{date}.txt"
    mp3 = PODCAST / f"x-news-{date}.mp3"
    if not script.exists() and not write_script(date, script, log):
        return 2
    rc = build(date, script, mp3, log)
    if rc:
        return rc
    podcast_store.upload_file(mp3)
    url = f"{podcast_store.r2_base()}/{mp3.name}"
    d = datetime.strptime(date, "%Y-%m-%d")
    title = f"{d.year}年{d.month}月{d.day}日（{WEEK[d.weekday()]}）のXニュース"
    desc = (f"{title}。AIの発信者が X に書いたことから、AIに詳しくない方にも役立つ話題を、"
            f"公式の情報で確かめてアシスタントのイロハがお伝えします（約3分）。"
            f"てらこ先生のAIニュース（記事版は専門用語ぜんぶ解説つき）→ {gp.BASE_URL}/ai-news-{date}.html")
    eps.insert(0, {"date": date, "title": title, "url": url, "guid": url, "size": mp3.stat().st_size,
                   "duration": _duration(mp3), "description": desc})
    X_EPISODES.write_text(json.dumps(eps[:60], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    episodes = json.loads((PODCAST / "episodes.json").read_text(encoding="utf-8"))
    gp.write_feed(episodes, date)
    log.write(f"{date} のXニュースを公開しました: {url}\n")
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["--publish"] and len(a) >= 2:
        sys.exit(publish(a[1], sys.stdout))
    if len(a) >= 3 and a[1] == "--sample":
        date, out = a[0], Path(a[2])
        script = out.with_suffix(".txt")
        if not script.exists() and not write_script(date, script, sys.stdout):
            sys.exit(2)
        sys.exit(build(date, script, out, sys.stdout, kind="サンプル"))
    sys.exit(__doc__)


if __name__ == "__main__":
    main()
