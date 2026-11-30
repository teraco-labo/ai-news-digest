#!/usr/bin/env python3
"""
日次ダイジェストのページ生成。

旧実装は 2026-04-13 の HTML を読み込んで文字列置換していたため、
構造が固定され、記事が何件あっても同じグリッドに敷き詰められていた。
50件のカードが平列で並び、どこから読めばいいのか分からない状態だった。

作り直した方針:
  - 冒頭に「今日の3行まとめ」を置き、ここだけ読めば済むようにする
  - カテゴリ順ではなく **重要度順** に並べる
  - 重要度3の記事は大きく扱い、視覚的に優先度を示す
  - サイト全体（トップ・読み物）と同じデザインに統一する

social_kit.py が過去号を解析して SNS 投稿文を作るため、
card / card-title-ja / card-source / card-body / dot filled といった
クラス名と出現順は旧実装から変えていない。
"""

import html as _html
import re
from datetime import datetime
from typing import Dict, List, Optional

import glossary
import podcast_store
import monetize
import site_theme

CATEGORIES = ["model", "research", "business", "policy", "tools"]
CATEGORIES_JA = {
    "model": "モデル", "research": "研究", "business": "ビジネス",
    "policy": "ポリシー", "tools": "ツール",
}
WEEKDAYS_JA = ["月", "火", "水", "木", "金", "土", "日"]

DIGEST_CSS = """
  :root {
    --model:#EF6C00; --research:#6d28d9; --business:#065f46;
    --policy:#92400e; --tools:#0e7490;
  }
  .lead { max-width:760px; margin:0 auto 2.5rem; padding:1.5rem 1.7rem;
    background:var(--card-bg); border:1px solid var(--border); border-radius:8px; }
  .lead-label { font-size:0.7rem; font-weight:700; letter-spacing:0.14em;
    color:var(--text-muted); margin-bottom:0.9rem; }
  .lead ol { list-style:none; counter-reset:lead; display:flex; flex-direction:column; gap:0.7rem; }
  .lead li { counter-increment:lead; position:relative; padding-left:1.9rem;
    font-size:0.95rem; line-height:1.85; }
  .lead li::before { content:counter(lead); position:absolute; left:0; top:0.3em;
    width:1.25rem; height:1.25rem; border-radius:50%; background:var(--accent); color:#fff;
    font-size:0.68rem; font-weight:700; display:flex; align-items:center; justify-content:center; }
  .digest { max-width:760px; margin:0 auto; display:flex; flex-direction:column; gap:1rem; }
  .card { padding:1.4rem 1.5rem; background:var(--card-bg); border:1px solid var(--border);
    border-left:3px solid var(--text-muted); border-radius:8px; }
  .card.model{border-left-color:var(--model)} .card.research{border-left-color:var(--research)}
  .card.business{border-left-color:var(--business)} .card.policy{border-left-color:var(--policy)}
  .card.tools{border-left-color:var(--tools)}
  .card-top { display:flex; align-items:center; gap:0.6rem; margin-bottom:0.6rem; }
  .card-label { font-size:0.66rem; font-weight:700; letter-spacing:0.06em; padding:2px 7px;
    border-radius:3px; color:#fff; background:var(--text-muted); }
  .card-label.model{background:var(--model)} .card-label.research{background:var(--research)}
  .card-label.business{background:var(--business)} .card-label.policy{background:var(--policy)}
  .card-label.tools{background:var(--tools)}
  .stars { display:flex; gap:3px; }
  .dot { width:6px; height:6px; border-radius:50%; background:var(--border); }
  .dot.filled { background:var(--text-muted); }
  .card-title-ja { font-size:1.08rem; font-weight:700; line-height:1.6; }
  .card-title-en { margin-top:0.25rem; font-size:0.78rem; color:var(--text-muted); line-height:1.5; }
  .card-source { margin-top:0.5rem; font-size:0.72rem; color:var(--text-muted); }
  .card-body { margin-top:0.7rem; font-size:0.9rem; line-height:1.95; }
  .card-link { display:inline-block; margin-top:0.9rem; font-size:0.82rem; font-weight:600;
    color:var(--accent); text-decoration:none; }
  .card-link:hover { text-decoration:underline; }
  .card.top { border-left-width:4px; background:linear-gradient(180deg,rgba(239,108,0,0.04),transparent); }
  .card.top .card-title-ja { font-size:1.25rem; }
  .tier { max-width:760px; margin:2rem auto 0.5rem; font-size:0.7rem; font-weight:700;
    letter-spacing:0.14em; color:var(--text-muted); }
  .tier:first-of-type { margin-top:0; }
  .top-nav { display:flex; flex-wrap:wrap; gap:0.4rem; margin-top:1.3rem; }
  .top-nav a { padding:0.4rem 0.95rem; border:1px solid #FED7AA; border-radius:999px;
    font-size:0.78rem; font-weight:600; color:#EF6C00; background:#fff; text-decoration:none; }
  .top-nav a:hover { background:#FFF7ED; }
  .listen { max-width:760px; margin:0 auto 2.5rem; padding:1.2rem 1.4rem;
    background:#fff; border:1px solid #FBE3CC; border-radius:14px; color:#1e293b;
    box-shadow:0 8px 28px rgba(239,108,0,0.08); }
  .listen-head { display:flex; align-items:baseline; gap:0.6rem; flex-wrap:wrap; margin-bottom:0.75rem; }
  .listen-head strong { font-size:0.95rem; color:#3A2210; }
  .listen-head span { font-size:0.76rem; color:#64748b; }
  .listen audio { width:100%; height:40px; display:block; }
  .speed-row { display:grid; grid-template-columns:repeat(7, minmax(0, 1fr)); gap:0.3rem; margin-top:0.7rem; }
  .speed-row .speed-label { grid-column:1 / -1; }
  .speed-label { font-size:0.7rem; color:#64748b; margin-right:0.2rem; }
  .speed-btn { padding:0.35rem 0; text-align:center; background:#f1f5f9;
    border:1px solid #e2e8f0; border-radius:999px; color:#334155;
    font-size:0.75rem; font-weight:600; cursor:pointer; }
  .speed-btn.on { background:#EF6C00; border-color:#EF6C00; color:#fff; }
  .copy-feed { padding:0.25rem 0.7rem; background:#FFF7ED;
    border:1px solid #FED7AA; border-radius:6px; color:#EF6C00;
    font-size:0.72rem; font-weight:600; cursor:pointer; }
  .listen-sub { margin-top:0.8rem; font-size:0.74rem; color:#64748b; line-height:1.8; }
  .listen-sub a { color:#EF6C00; text-decoration:none; }
  .listen-sub a:hover { text-decoration:underline; }
  details.genre { max-width:760px; margin:0 auto 0.75rem; background:var(--card-bg);
    border:1px solid var(--border); border-radius:8px; overflow:hidden; }
  details.genre > summary { list-style:none; cursor:pointer; padding:1rem 1.3rem;
    display:flex; align-items:center; gap:0.7rem; font-weight:700; font-size:0.92rem;
    -webkit-tap-highlight-color:transparent; }
  details.genre > summary::-webkit-details-marker { display:none; }
  details.genre > summary::before { content:"▸"; font-size:0.8rem; color:var(--text-muted);
    transition:transform .15s; }
  details.genre[open] > summary::before { transform:rotate(90deg); }
  details.genre > summary .cnt { margin-left:auto; font-size:0.72rem; font-weight:600;
    color:var(--text-muted); }
  details.genre .genre-dot { width:9px; height:9px; border-radius:50%; background:var(--text-muted); }
  details.genre.model .genre-dot{background:var(--model)} details.genre.research .genre-dot{background:var(--research)}
  details.genre.business .genre-dot{background:var(--business)} details.genre.policy .genre-dot{background:var(--policy)}
  details.genre.tools .genre-dot{background:var(--tools)}
  details.genre .genre-body { padding:0 0.9rem 0.9rem; display:flex; flex-direction:column; gap:0.75rem; }
  details.genre .card { border:none; border-left:3px solid var(--border); background:var(--bg);
    border-radius:6px; }
  .subscribe { max-width:760px; margin:2.5rem auto 0; padding:1rem 1.3rem; text-align:center;
    border:1px dashed var(--border); border-radius:8px; font-size:0.8rem; color:var(--text-muted); }
  .subscribe a { color:var(--accent); font-weight:600; text-decoration:none; }
  @media (max-width:640px){ .card{padding:1.15rem 1.2rem} .card.top .card-title-ja{font-size:1.1rem} }
"""


def _flatten(categorized: Dict[str, List[Dict]]) -> List[Dict]:
    """重要度の高い順に並べ替える。同順位はカテゴリの定義順で安定させる。"""
    items = []
    for category in CATEGORIES:
        for a in categorized.get(category, []):
            items.append({**a, "category": a.get("category", category)})
    items.sort(key=lambda a: (-int(a.get("importance", 2)), CATEGORIES.index(a["category"])))
    return items


def _card(article: Dict, emphasize: bool, ann=None) -> str:
    category = article.get("category", "research")
    importance = max(1, min(3, int(article.get("importance", 2))))
    stars = "".join(
        f'<div class="dot{" filled" if i < importance else ""}"></div>' for i in range(3)
    )
    title_en = article.get("title_en", "")
    title_en_html = (f'      <div class="card-title-en">{_html.escape(title_en)}</div>\n'
                     if title_en else "")
    url = article.get("url", "")
    link_html = (f'      <a class="card-link" href="{_html.escape(url)}" target="_blank" '
                 f'rel="noopener">元記事を読む →</a>\n' if url else "")
    mark = ann if ann is not None else (lambda x: x)
    source = article.get("source", "")
    if isinstance(source, dict):  # RSS 由来の {"name": ...} 形式に耐える
        source = source.get("name", "")
    date = str(article.get("date") or article.get("publishedAt") or "")[:10]
    source_line = " · ".join(str(x) for x in (source, date) if x)

    return (
        f'    <article class="card {category}{" top" if emphasize else ""}">\n'
        '      <div class="card-top">\n'
        f'        <span class="card-label {category}">{CATEGORIES_JA.get(category, category)}</span>\n'
        f'        <div class="stars">{stars}</div>\n'
        '      </div>\n'
        f'      <div class="card-title-ja">{mark(_html.escape(article.get("title_ja", "")))}</div>\n'
        f'{title_en_html}'
        f'      <div class="card-source">{_html.escape(source_line)}</div>\n'
        f'      <div class="card-body">{mark(_html.escape(article.get("summary", "")))}</div>\n'
        f'{link_html}'
        '    </article>\n'
    )


def _lead(overview: List[str], ann=None) -> str:
    if not overview:
        return ""
    mark = ann if ann is not None else (lambda x: x)
    items = "".join(f"      <li>{mark(_html.escape(line))}</li>\n" for line in overview)
    return (
        '  <div class="lead">\n'
        '    <div class="lead-label">今日の3行まとめ</div>\n'
        f'    <ol>\n{items}    </ol>\n'
        "  </div>\n"
    )


def _listen(date: datetime, available: bool) -> str:
    """音声プレイヤー（シリーズ共用エンジン series/engine.py）。

    2026-10-05 から、聴く・読むを1枚にまとめた（藤崎さん「両番組の機能を消さずにいいとこ取りで統合、
    聴くページと読むページも1枚に」）。丸い再生ボタンと巻き戻し・早送りのマーク、速さ7段（記憶あり・wk-speed）、
    「毎日聴く」、「文字で読む」、画面の外に出たら下に小さな再生バー。台本は _transcript() が記事の下に出す。
    見た目と行き先は series/shows/ai-news.json。src は R2 の絶対URL（2026-10-05 から音声は R2）。
    R2 に無い日だけ相対パス（未デプロイの環境でも鳴るように）。
    """
    if not available:
        return ""
    from series import engine as SE
    show = SE.load_show("ai-news")
    iso = date.strftime("%Y-%m-%d")
    return SE.embed_player(show, audio=podcast_store.audio_url(iso, relative=True), cover="podcast/cover.jpg",
                           sub=site_theme.issue_label(date), read_target="#yomu") + "\n"


def _transcript(date: datetime, available: bool) -> str:
    """台本（音声に合わせて今の台詞に色がつき、押すとそこから再生）。開始秒は声の差し替えで変わるので、その場で読む。"""
    if not available:
        return ""
    from series import engine as SE
    show = SE.load_show("ai-news")
    iso = date.strftime("%Y-%m-%d")
    return (SE.embed_transcript(show, script_url=f"podcast/script-{iso}.txt", times_url=f"podcast/times-{iso}.json")
            + SE.embed_js(show))


def player_css() -> str:
    from series import engine as SE
    return SE.embed_css(SE.load_show("ai-news"))


def _subscribe(config: Dict) -> str:
    return site_theme.subscribe_block(config)


_LEAD_RE = re.compile(r"<ol>(.*?)</ol>", re.DOTALL)


def extract_overview(raw: str) -> List[str]:
    """公開済みページから「今日の3行まとめ」を読み戻す（用語マークは除く）。"""
    i = raw.find("lead-label")
    if i < 0:
        return []
    m = _LEAD_RE.search(raw[i:])
    if not m:
        return []
    return [_html.unescape(re.sub(r"<.*?>", "", li)).strip()
            for li in re.findall(r"<li>(.*?)</li>", m.group(1), re.DOTALL)]


def build_sections(categorized: Dict[str, List[Dict]], date: datetime,
                   overview: Optional[List[str]] = None,
                   podcast_available: bool = False, ann=None) -> Dict[str, str]:
    """ダイジェスト本文の各ブロックを組み立てて返す。

    日次ページとトップページで同じ中身を使うため、描画をここに集約する。
    トップを「最新号への入口」ではなく「最新号そのもの」にするための土台。
    """
    items = _flatten(categorized)

    # 「3行まとめ」は最も読まれる場所なので、用語マークの枠を最優先で確保する
    lead = _lead(overview or [], ann)

    top = [a for a in items if int(a.get("importance", 2)) >= 3]
    rest = [a for a in items if int(a.get("importance", 2)) < 3]
    if not top and rest:
        top, rest = rest[:1], rest[1:]

    top_html = ""
    if top:
        top_html = ('  <div class="tier">注目のニュース</div>\n  <div class="digest">\n'
                    + "".join(_card(a, emphasize=True, ann=ann) for a in top)
                    + "  </div>\n")

    genres_html = ""
    if rest:
        genres_html = '  <div class="tier">ジャンル別のニュース（タップで開く）</div>\n'
        for category in CATEGORIES:
            cat_items = [a for a in rest if a["category"] == category]
            if not cat_items:
                continue
            open_attr = " open" if len(rest) <= 4 else ""
            cards = "".join(_card(a, emphasize=False, ann=ann) for a in cat_items)
            genres_html += (
                f'  <details class="genre {category}"{open_attr}>\n'
                f'    <summary><span class="genre-dot"></span>'
                f'{CATEGORIES_JA.get(category, category)}'
                f'<span class="cnt">{len(cat_items)}件</span></summary>\n'
                f'    <div class="genre-body">\n{cards}    </div>\n'
                "  </details>\n"
            )

    return {
        "lead": lead,
        "listen": _listen(date, podcast_available),
        "transcript": _transcript(date, podcast_available),
        "top": top_html,
        "genres": genres_html,
        "total": len(items),
    }


def render(categorized: Dict[str, List[Dict]], date: datetime,
           overview: Optional[List[str]] = None,
           podcast_available: bool = False,
           config: Optional[Dict] = None) -> str:
    config = config if config is not None else monetize.load_config()
    site = config.get("site", {})
    base = site.get("base_url", "").rstrip("/")
    name = site.get("name", "AI News Digest")

    items = _flatten(categorized)
    total = len(items)
    date_str = f"{date.year}年{date.month}月{date.day}日"
    date_iso = date.strftime("%Y-%m-%d")
    weekday = WEEKDAYS_JA[date.weekday()]

    listen_nav = '\n      <a href="#listen">音声で聴く</a>' if podcast_available else ""

    # 用語マークは3行まとめ→注目→ジャンル別の順に付く。上限に達したら以降は素通し。
    gcfg = config.get("glossary", {})
    ann = (glossary.Annotator(limit=int(gcfg.get("max_marks_per_page", 60)))
           if gcfg.get("enabled", True) else None)

    head = monetize.build_head_tags(
        config,
        page_url=f"{base}/ai-news-{date_iso}.html" if base else "",
        title=f"{site_theme.issue_label(date)} | {name}",
        description=(overview[0] if overview else
                     f"{date_str}のAI関連ニュース{total}件を日本語で要約してお届けします。"),
        published=f"{date_iso}T06:00:00+09:00",
    )

    sec = build_sections(categorized, date, overview, podcast_available, ann)
    lead_html = sec["lead"]
    body_parts = [sec["top"], sec["genres"]]

    body = f"""<div class="hero">
  <div class="hero-inner">
    <div class="crumbs"><a href="./">{_html.escape(name)}</a></div>
    <h1>{site_theme.issue_label(date)}</h1>
    <p>厳選 {total} 件。{site_theme.PROMISE}。</p>
{site_theme.subscribe_cta(config)}    <div class="top-nav">
      <a href="./">トップ</a>{listen_nav}
      <a href="terms/">AI用語集</a>
      <a href="articles/">AI奮闘日記</a>
      <a href="archive.html">バックナンバー</a>
    </div>
    {site_theme.lang_switch(config)}
  </div>
</div>

<main>
{sec["listen"]}
<span id="yomu"></span>
{lead_html}
{"".join(body_parts)}
{sec["transcript"]}
{_subscribe(config)}
</main>

<footer>
  <strong>{_html.escape(name)}</strong> — {_html.escape(site.get("author", ""))}<br>
  {site_theme.FOOTER_NOTE}
  {site_theme.footer_links(config)}
  {site_theme.footer_brand(config)}
</footer>
{glossary.assets(ann) if ann else ""}"""

    return site_theme.page_shell(
        f"{site_theme.issue_label(date)} | {name}", head, body,
        extra_css=DIGEST_CSS + (glossary.TOOLTIP_CSS if ann else "") + (player_css() if podcast_available else ""),
    )


if __name__ == "__main__":
    import social_kit
    c = social_kit.load_from_html("2026-07-16")
    html = render(c, datetime(2026, 7, 16),
                  overview=["サンプルの3行まとめです。", "2行目です。", "3行目です。"],
                  podcast_available=True)
    from pathlib import Path
    out = Path(".preview"); out.mkdir(exist_ok=True)
    (out / "digest-sample.html").write_text(html, encoding="utf-8")
    print(f"👀 .preview/digest-sample.html ({len(html):,} bytes)")
