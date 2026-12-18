"""The static page for GitHub Pages: the newest daily issue, rendered from the same digest as the feed."""

import base64
import hashlib
from html import escape
from itertools import groupby

from src.collectors.security import credits
from src.formatters.common import (
    FEED_DESCRIPTION,
    FEED_TITLE,
    PUBLISHERS,
    Item,
    Piece,
    Rich,
    Section,
    clean_piece,
    clean_text,
    daily_title,
    ranking_url,
    safe_url,
    sections,
)
from src.models import Digest

NOREF = "noopener noreferrer"
WEEKDAYS = "月火水木金土日"
NOTHING_YET = "まだ配信された日次号はありません。"
NOTHING_LISTED = "この日の掲載項目はありません。"
# The only script on the page: copy the feed URL.
SCRIPT = """\
(function () {
  "use strict";
  function flash(button, message) {
    clearTimeout(button.timer);
    button.textContent = message;
    button.timer = setTimeout(function () { button.textContent = button.dataset.label; }, 2000);
  }
  var feed = document.getElementById("feed-url");
  var buttons = document.querySelectorAll("button[data-copy]");
  for (var i = 0; i < buttons.length; i += 1) {
    buttons[i].dataset.label = buttons[i].textContent;
    buttons[i].addEventListener("click", function (event) {
      var button = event.currentTarget;
      var failed = function () { feed.select(); flash(button, "URLを選択しました"); };
      if (navigator.clipboard) {
        navigator.clipboard.writeText(button.dataset.copy).then(function () {
          flash(button, "コピーしました");
        }, failed);
      } else {
        failed();
      }
    });
  }
  if (feed) {
    feed.addEventListener("focus", function (event) { event.currentTarget.select(); });
  }
})();
"""
STYLE = """\
:root {
  color-scheme: light dark;
  --bg: #f5f4f0;
  --card: #ffffff;
  --ink: #1d1d1b;
  --muted: #5f5e58;
  --line: #e2e0da;
  --accent: #2d5f51;
  --accent-soft: #e4efeb;
  --on-accent: #ffffff;
  --focus: #1d4ed8;
  --benchmark: #0f766e;
  --benchmark-soft: #e3f3f0;
  --security: #b42318;
  --security-soft: #fdecea;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #131412;
    --card: #1c1d1a;
    --ink: #e8e6e1;
    --muted: #a3a29b;
    --line: #34352f;
    --accent: #8fcdb8;
    --accent-soft: #1f2e29;
    --on-accent: #0f110f;
    --focus: #8ab4ff;
    --benchmark: #6fd8c9;
    --benchmark-soft: #15302c;
    --security: #ff9b91;
    --security-soft: #3a1f1c;
  }
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  line-height: 1.7;
  font-family: system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Hiragino Kaku Gothic ProN",
    "Noto Sans JP", "Yu Gothic", Meiryo, sans-serif;
}
a { color: var(--accent); text-underline-offset: 0.15em; }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
.wrap { max-width: 73rem; margin: auto; padding: 0 1.5rem; }
.masthead { display: flex; align-items: center; flex-wrap: wrap; gap: 0.5rem 1rem; padding: 1.3rem 0; border-bottom: 1px solid var(--line); }
.masthead h1 { margin: 0; font-size: 1.8rem; letter-spacing: -0.05em; }
.masthead h1::before { content: ""; display: inline-block; width: 0.75em; height: 0.75em; margin-right: 0.35em; border-radius: 50% 50% 50% 0; background: var(--accent); }
.tagline { margin: 0; }
.tagline, .footer { color: var(--muted); font-size: 0.85rem; }
.subscribe { margin-left: auto; }
.subscribe { min-width: 0; }
.subscribe-row { display: flex; gap: 0.45rem; }
.url { width: 17rem; min-width: 0; background: var(--card); color: var(--muted); }
.url, .button { border: 1px solid var(--line); border-radius: 0.5rem; padding: 0.6rem 0.75rem; font: inherit; font-size: 0.8rem; }
.button { cursor: pointer; text-decoration: none; font-weight: 700; background: var(--accent); color: var(--on-accent); white-space: nowrap; }
.secondary { background: var(--card); color: var(--accent); }
.button:hover { filter: brightness(0.92); }
.issues { display: flex; align-items: flex-start; gap: 2rem; padding: 2rem 0; }
nav { position: sticky; top: 1rem; flex: 0 0 14rem; display: grid; gap: 0.35rem; }
nav a { padding: 0.7rem; color: var(--ink); font-size: 0.94rem; font-weight: 600; text-decoration: none; border-radius: 0.5rem; }
nav a:hover, .links a:hover { background: var(--accent-soft); color: var(--accent); }
.issue { flex: 1; min-width: 0; }
.issue-title, .section h3 { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; margin: 0; line-height: 1.45; }
.issue-title { font-size: clamp(1.1rem, 3vw, 1.55rem); letter-spacing: -0.02em; }
.issue-meta, .origin { margin-left: auto; font-size: 0.86rem; font-weight: 500; color: var(--muted); }
.section { margin-top: 2.5rem; scroll-margin-top: 1.5rem; }
.section:first-child { margin-top: 1.5rem; }
.section h3 { font-size: 1.25rem; margin-bottom: 0.8rem; }
.publisher, .board, .vulns, .section > .links, .empty {
  background: var(--card); border-radius: 0.85rem; border: 1px solid var(--line); overflow: hidden;
}
.publisher + .publisher { margin-top: 1.3rem; }
.publisher { --brand: var(--muted); scroll-margin-top: 1rem; }
.media-links { display: flex; gap: 0.2rem; flex-wrap: wrap; }
.media-links a { font-size: 0.83rem; padding: 0.35rem 0.5rem; }
.media-links a::before { content: ""; display: inline-block; width: 0.55rem; height: 0.55rem; background: var(--brand); border-radius: 50%; margin-right: 0.4rem; }
@media (min-width: 62.01rem) {
  .media-links { display: grid; margin: -0.2rem 0 0.5rem 1.35rem; border-left: 1px solid var(--line); padding-left: 0.6rem; }
}
@media (max-width: 62rem) {
  .media-links { order: 1; width: 100%; gap: 0.4rem; }
}
.zenn { --brand: #3185de; }
.qiita { --brand: #53a52b; }
.gigazine { --brand: #df7421; }
.publisher h4 { margin: 0; padding: 0.8rem 1.25rem; font-size: 1.05rem; background: color-mix(in srgb, var(--brand) 9%, var(--card)); }
.publisher h4::before { content: ""; display: inline-block; width: 0.3rem; height: 1em; margin-right: 0.6rem; background: var(--brand); border-radius: 0.2rem; vertical-align: -0.12em; }
ul, ol { margin: 0; padding: 0; list-style: none; }
li { overflow-wrap: anywhere; }
li + li { border-top: 1px solid var(--line); }
.links a { display: flex; align-items: center; gap: 1rem; justify-content: space-between; padding: 1rem 1.25rem; color: var(--ink); font-weight: 500; text-decoration: none; }
.links a::after { content: "↗"; color: var(--muted); font-size: 0.95rem; }
.boards { display: grid; align-items: start; gap: 0.8rem; grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr)); }
.ranking-title { margin: 0; padding: 0.85rem 1rem; font-size: 0.92rem; font-weight: 700; background: var(--benchmark-soft); }
.ranking-title a { color: var(--benchmark); }
@media (min-width: 48rem) {
  .ranking-title { min-height: 5rem; }
}
.ranking li { display: flex; gap: 0.6rem; padding: 0.75rem 1rem; font-size: 0.91rem; }
.rank { flex: 0 0 1.5rem; white-space: nowrap; color: var(--muted); font-variant-numeric: tabular-nums; }
.rank-content { min-width: 0; }
.rank-model { display: block; font-weight: 600; }
.rank-metrics { display: block; margin-top: 0.25rem; color: var(--muted); font-size: 0.8rem; font-weight: 400; }
.rank-metrics span { white-space: nowrap; }
.ranking li:first-child { font-weight: 700; }
.vulns li, .empty { padding: 1.1rem 1.25rem; }
.vuln-head { margin: 0; line-height: 1.85; }
.vuln-name a { font-weight: 700; }
.vuln-name a[href*="/cvss/"] { display: inline-block; padding: 0 0.5rem; margin: 0 0.15rem; background: var(--security-soft); color: var(--security); border-radius: 0.35rem; text-decoration: none; font-variant-numeric: tabular-nums; }
.badge.kev { font-weight: 700; color: var(--security); }
.credit { margin: 0.6rem 0 0; font-size: 0.8rem; color: var(--muted); overflow-wrap: anywhere; }
.footer { padding: 1rem 0 2rem; border-top: 1px solid var(--line); }
@media (max-width: 62rem) {
  .issues { display: block; padding-top: 1rem; }
  nav { position: static; display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 1.5rem; }
  nav a { border: 1px solid var(--line); background: var(--card); padding: 0.4rem 0.65rem; font-size: 0.82rem; }
}
@media (max-width: 48rem) {
  .wrap { padding: 0 0.9rem; }
  .masthead { padding: 0.75rem 0; }
  .subscribe { width: 100%; }
  .url { flex: 1; }
  .issue-meta, .origin { margin: 0; flex-basis: 100%; }
  .links a, .vulns li, .publisher h4 { padding: 0.85rem 1rem; }
  .section { margin-top: 2rem; }
}
"""


def _text(value: str) -> str:
    """Escape upstream text for any HTML context; strip characters XML cannot carry."""
    return escape(clean_text(value), quote=True)


def _link(text: str, url: str, *, rel: str = "") -> str:
    """A link, or plain text when the URL is not a safe absolute HTTP(S) URL. A piece keeps its edges."""
    label = escape(clean_piece(text), quote=True)
    if not safe_url(url):
        return label
    extra = f' rel="{rel}"' if rel else ""
    return f'<a href="{escape(url, quote=True)}"{extra}>{label}</a>'


def _piece(piece: Piece, rel: str = "") -> str:
    """A piece of a line: text, a link, or a pill where the page colours what it says."""
    shown = _link(piece.text, piece.url, rel=rel)
    if not piece.mark:
        return shown
    if shown.startswith("<a "):
        return shown.replace("<a ", f'<a class="badge {piece.mark}" ', 1)
    return f'<span class="badge {piece.mark}">{shown}</span>'


def _rich(pieces: Rich, rel: str = "") -> str:
    return "".join(_piece(piece, rel) for piece in pieces)


def _marks(item: Item) -> str:
    return f"（{'、'.join(_piece(piece, NOREF) for piece in item.marks)}）" if item.marks else ""


def _listed(item: Item) -> str:
    return f"<li>{_rich(item.line, NOREF)}</li>"


def _news(section: Section) -> str:
    groups = []
    for publisher, articles in groupby(section.items, key=lambda item: item.publisher):
        key = publisher.lower() if publisher in PUBLISHERS else "other"
        groups.append(
            f'<div class="publisher {key}" id="media-{len(groups)}"><h4>{_text(publisher)}</h4>'
            + '<ul class="links">' + "".join(map(_listed, articles)) + "</ul></div>"
        )
    return "".join(groups)


def _ranking(section: Section) -> str:
    parts = []
    for item in section.items:
        rows = []
        for rank, name in item.rows:
            label = _text(name)
            if item.line[0].url == ranking_url("agent"):
                model, separator, metrics = name.partition("｜")
                if separator:
                    details = "｜".join(f'<span>{_text(metric)}</span>' for metric in metrics.split("｜"))
                    label = (
                        f'<span class="rank-content"><span class="rank-model">{_text(model)}</span>'
                        f'<span class="rank-metrics">{details}</span></span>'
                    )
            rows.append(f'<li><span class="rank">{_text(rank)}</span> {label}</li>')
        parts.append(f'<div class="board"><p class="ranking-title">{_rich(item.line)}</p>'
                     f'<ol class="ranking">{"".join(rows)}</ol></div>')
    return '<div class="boards">' + "".join(parts) + "</div>"


def _vulnerability(item: Item) -> str:
    """A vulnerability as the page shows it: its line, then in brackets the records behind it.

    One with neither an overview nor a record behind it is a bare link.
    """
    if len(item.line) == 1 and not item.marks:
        return _listed(item)
    head = f'<span class="vuln-name">{_rich(item.line, NOREF)}</span>'
    return f'<li class="vuln"><p class="vuln-head">{head}{_marks(item)}</p></li>'


def _section(section: Section, day: str) -> str:
    title, _, origin = section.heading.partition("｜")
    icon, _, name = title.partition(" ")
    identifier = f"{day}-{section.category}"
    if section.items and section.items[0].rows:
        body = _ranking(section)
    elif section.category == "news":
        body = _news(section)
    elif section.category == "security":
        # One entry per vulnerability: "CVE ID (CVSS score)：overview（records）", a KEV registration shown as a pill.
        body = '<ul class="vulns">' + "".join(_vulnerability(item) for item in section.items) + "</ul>"
    else:
        body = '<ul class="links">' + "".join(
            _listed(item) for item in section.items
        ) + "</ul>"
    parts = [
        f'<section class="section cat-{section.category}" aria-labelledby="{identifier}">',
        f'<h3 id="{identifier}"><span class="icon" aria-hidden="true">{_text(icon)}</span>'
        f'<span class="name">{_text(name)}</span>'
        + (f'<span class="origin">{_text(origin)}</span>' if origin else "")
        + "</h3>",
        body,
        *(
            f'<p class="credit">{_rich(note, NOREF)}</p>' for note in section.notes
        ),
        "</section>",
    ]
    return "".join(parts)


def _issue(digest: Digest) -> str:
    """The issue as one article that is always open; the feed's item links to it by its day."""
    listed = sections(digest)
    count = sum(
        len(item.rows) if item.rows else 1 for section in listed for item in section.items
    )
    body = "".join(_section(section, digest.day.isoformat()) for section in listed) or (
        f'<p class="empty">{NOTHING_LISTED}</p>'
    )
    jumps = []
    for section in listed:
        title = _text(section.heading.split("｜")[0])
        jumps.append(f'<a href="#{digest.day.isoformat()}-{section.category}">{title}</a>')
        if section.category == "news":
            publishers = dict.fromkeys(item.publisher for item in section.items)
            links = "".join(
                f'<a class="{name.lower() if name in PUBLISHERS else "other"}" href="#media-{index}">{_text(name)}</a>'
                for index, name in enumerate(publishers)
            )
            jumps.append(f'<div class="media-links">{links}</div>')
    navigation = f'<nav aria-label="カテゴリ">{"".join(jumps)}</nav>' if len(jumps) > 1 else ""
    return (
        f'{navigation}<article class="issue" id="{digest.day.isoformat()}" aria-labelledby="issue-title">'
        f'<h2 class="issue-title" id="issue-title">{_text(daily_title(digest))}'
        f'<span class="issue-meta">{WEEKDAYS[digest.day.weekday()]}曜日・{count}件</span></h2>'
        f'<div class="issue-body">{body}</div></article>'
    )


def _policy() -> str:
    """Allow only the page's own inline script and styles: nothing can load from elsewhere."""
    digest = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    return (
        "default-src 'none'; script-src 'sha256-" + digest
        + "'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    )


def render(issue: Digest | None, feed_url: str) -> bytes:
    """The page of the newest issue. Before the first one, it says that none has been delivered."""
    url = _text(feed_url)
    used = () if issue is None else tuple(dict.fromkeys(credits(issue.entries)))
    sources = (
        f"<p>出典 {'・'.join(_link(credit.name, credit.url) for credit in used)}</p>" if used else ""
    )
    document = (
        "<!doctype html>\n"
        '<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{_policy()}">\n'
        f"<title>{_text(FEED_TITLE)}｜{_text(FEED_DESCRIPTION)}</title>\n"
        f'<meta name="description" content="{_text(FEED_DESCRIPTION)}">\n'
        f'<link rel="alternate" type="application/rss+xml" title="{_text(FEED_TITLE)}" href="{url}">\n'
        f"<style>{STYLE}</style>\n</head>\n"
        '<body>\n<div class="wrap">\n'
        '<header class="masthead">\n'
        f"<h1>{_text(FEED_TITLE)}</h1>\n"
        f'<p class="tagline">{_text(FEED_DESCRIPTION)}</p>\n'
        '<div class="subscribe" role="group" aria-label="RSS購読">\n'
        '<div class="subscribe-row">\n'
        f'<input class="url" id="feed-url" type="text" readonly aria-label="RSS購読用URL" value="{url}">\n'
        f'<button class="button" type="button" data-copy="{url}" aria-live="polite">URLをコピー</button>\n'
        f'<a class="button secondary" href="{url}" rel="alternate" type="application/rss+xml">RSSを開く</a>\n'
        "</div>\n</div>\n"
        "</header>\n"
        '<main class="issues">'
        + (_issue(issue) if issue is not None else f'<p class="empty">{NOTHING_YET}</p>')
        + "</main>\n"
        '<footer class="footer">\n'
        f"<p>{_text(FEED_TITLE)}は毎朝配信する、広告なしの日次リンク集です。</p>\n"
        f"{sources}"
        "</footer>\n"
        "</div>\n"
        f"<script>{SCRIPT}</script>\n"
        "</body>\n</html>\n"
    )
    return document.encode("utf-8")
