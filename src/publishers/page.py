"""The static page for GitHub Pages: the newest daily issue, rendered from the same digest as the feed."""

import base64
import hashlib
from html import escape

from src.collectors.security import credits
from src.formatters.common import (
    FEED_DESCRIPTION,
    FEED_TITLE,
    PUBLISHER_SEPARATOR,
    Item,
    Piece,
    Rich,
    Section,
    clean_piece,
    clean_text,
    daily_title,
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
  --news: #1d4ed8;
  --news-soft: #eaf0fe;
  --models: #6d28d9;
  --models-soft: #f1ebfd;
  --benchmark: #0f766e;
  --benchmark-soft: #e3f3f0;
  --security: #b42318;
  --security-soft: #fdecea;
  --releases: #475467;
  --releases-soft: #eef0f3;
  --sev-critical: #b42318;
  --sev-critical-bg: #fdecea;
  --sev-high: #c2410c;
  --sev-high-bg: #fff0e6;
  --sev-medium: #8a5a00;
  --sev-medium-bg: #fff6d9;
  --sev-low: #175f8f;
  --sev-low-bg: #e6f2fa;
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
    --news: #8ab4ff;
    --news-soft: #1a2436;
    --models: #c4a5ff;
    --models-soft: #251d3a;
    --benchmark: #6fd8c9;
    --benchmark-soft: #15302c;
    --security: #ff9b91;
    --security-soft: #3a1f1c;
    --releases: #b8bfc9;
    --releases-soft: #262a30;
    --sev-critical: #ff9b91;
    --sev-critical-bg: #3a1f1c;
    --sev-high: #ffb98f;
    --sev-high-bg: #3a2718;
    --sev-medium: #ffd66b;
    --sev-medium-bg: #352c12;
    --sev-low: #8ecbff;
    --sev-low-bg: #17293a;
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
.wrap { max-width: 52rem; margin: 0 auto; padding: 0 1rem; }
.masthead { padding: 2.5rem 0 1.75rem; border-bottom: 1px solid var(--line); }
.eyebrow {
  margin: 0;
  color: var(--accent);
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}
.masthead h1 {
  margin: 0.1rem 0;
  font-size: clamp(2rem, 6vw, 2.8rem);
  line-height: 1.2;
  letter-spacing: -0.02em;
}
.tagline { margin: 0; font-size: 1.05rem; color: var(--muted); }
.subscribe {
  margin-top: 1.5rem;
  padding: 1rem;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 0.75rem;
}
.subscribe-title { margin: 0 0 0.6rem; font-size: 0.85rem; font-weight: 700; color: var(--muted); }
.subscribe-row { display: flex; flex-wrap: wrap; gap: 0.5rem; }
.url {
  flex: 1 1 15rem;
  min-width: 0;
  margin: 0;
  padding: 0.5rem 0.75rem;
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--line);
  border-radius: 0.45rem;
  font: 0.875rem/1.4 ui-monospace, Consolas, "SF Mono", Menlo, monospace;
}
.button {
  display: inline-block;
  padding: 0.5rem 1rem;
  border: 1px solid var(--accent);
  border-radius: 0.45rem;
  background: var(--accent);
  color: var(--on-accent);
  font: inherit;
  font-size: 0.9rem;
  font-weight: 700;
  text-decoration: none;
  cursor: pointer;
}
.button.secondary { background: transparent; color: var(--accent); }
.button:hover { filter: brightness(1.1); }
.issues { padding: 1.25rem 0 1.5rem; }
.issue { background: var(--card); border: 1px solid var(--line); border-radius: 0.8rem; }
.issue-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.2rem 1rem;
  margin: 0;
  padding: 1rem 1.25rem;
  font-size: 1.05rem;
  font-weight: 700;
}
.issue-meta { margin-left: auto; font-size: 0.85rem; font-weight: 400; color: var(--muted); }
.issue-body { padding: 0.25rem 1.25rem 1.25rem; border-top: 1px solid var(--line); }
.empty {
  margin: 0;
  padding: 1.5rem 1.25rem;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 0.8rem;
  color: var(--muted);
}
.section { margin-top: 1.4rem; }
.section:first-child { margin-top: 0.75rem; }
.section h3 {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.2rem 0.6rem;
  margin: 0 0 0.6rem;
  padding: 0.35rem 0.75rem;
  background: var(--c-soft);
  border-left: 4px solid var(--c);
  border-radius: 0 0.4rem 0.4rem 0;
  font-size: 1rem;
  line-height: 1.5;
}
.section h3 .icon { margin-right: 0.3rem; }
.section h3 .origin { margin-left: auto; font-size: 0.8rem; font-weight: 400; color: var(--muted); }
.cat-news { --c: var(--news); --c-soft: var(--news-soft); }
.cat-models { --c: var(--models); --c-soft: var(--models-soft); }
.cat-benchmark { --c: var(--benchmark); --c-soft: var(--benchmark-soft); }
.cat-security { --c: var(--security); --c-soft: var(--security-soft); }
.cat-releases { --c: var(--releases); --c-soft: var(--releases-soft); }
.links { list-style: none; margin: 0; padding: 0; }
.links li { padding: 0.45rem 0; border-bottom: 1px dashed var(--line); overflow-wrap: anywhere; }
.links li:last-child { border-bottom: 0; }
.source { color: var(--muted); font-size: 0.85em; font-weight: 600; }
.ranking-title { margin: 0 0 0.25rem; font-weight: 600; }
.ranking { list-style: none; margin: 0; padding: 0; }
.ranking li {
  display: flex;
  gap: 0.75rem;
  padding: 0.35rem 0;
  border-bottom: 1px dashed var(--line);
  overflow-wrap: anywhere;
}
.ranking li:last-child { border-bottom: 0; }
.ranking + .ranking-title { margin-top: 1rem; }
.ranking .rank {
  flex: 0 0 2rem;
  text-align: right;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}
.vulns { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.6rem; }
.vulns > li:not(.vuln) { padding: 0.2rem 0.25rem; overflow-wrap: anywhere; }
.vuln { padding: 0.75rem 0.9rem; background: var(--bg); border: 1px solid var(--line); border-radius: 0.6rem; }
.vuln p { margin: 0; }
.vuln-head { overflow-wrap: anywhere; }
.vuln-name a { color: var(--ink); font-weight: 700; }
.vuln-name a:hover { color: var(--accent); }
.vuln-head .badge { vertical-align: 0.05em; }
.badge {
  display: inline-block;
  padding: 0.05rem 0.6rem;
  border-radius: 999px;
  font-size: 0.78rem;
  font-weight: 700;
  line-height: 1.6;
  white-space: nowrap;
  text-decoration: none;
}
.sev-critical { background: var(--sev-critical-bg); color: var(--sev-critical); }
.sev-high { background: var(--sev-high-bg); color: var(--sev-high); }
.sev-medium { background: var(--sev-medium-bg); color: var(--sev-medium); }
.sev-low { background: var(--sev-low-bg); color: var(--sev-low); }
.badge.kev { background: var(--ink); color: var(--card); }
.credit { margin: 0.7rem 0 0; font-size: 0.8rem; color: var(--muted); }
.footer {
  padding: 1.25rem 0 3rem;
  border-top: 1px solid var(--line);
  font-size: 0.85rem;
  color: var(--muted);
}
.footer p { margin: 0.2rem 0; }
@media (max-width: 40rem) {
  .wrap { padding: 0 0.75rem; }
  .masthead { padding-top: 1.75rem; }
  .issue-title { padding: 0.9rem; }
  .issue-meta { margin-left: 0; flex-basis: 100%; }
  .issue-body { padding: 0.25rem 0.9rem 1rem; }
  .vuln { padding: 0.65rem 0.75rem; }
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


def _listed(item: Item, *, news: bool) -> str:
    """A listed entry: one link, which in AI News opens with its publisher."""
    text, url = item.line[0].text, item.line[0].url
    publisher, separator, title = text.partition(PUBLISHER_SEPARATOR)
    if news and separator:
        text = f'<span class="source">{_text(publisher)}</span>{PUBLISHER_SEPARATOR}{_text(title)}'
    else:
        text = _text(text)
    return f'<li><a href="{escape(url, quote=True)}" rel="noopener noreferrer">{text}</a></li>'


def _ranking(section: Section) -> str:
    parts = []
    for item in section.items:
        rows = "".join(
            f'<li><span class="rank">{_text(rank)}</span> {_text(name)}</li>' for rank, name in item.rows
        )
        parts.append(f'<p class="ranking-title">{_rich(item.line)}</p><ol class="ranking">{rows}</ol>')
    return "".join(parts)


def _section(section: Section, day: str) -> str:
    title, _, origin = section.heading.partition("｜")
    icon, _, name = title.partition(" ")
    identifier = f"{day}-{section.category}"
    if section.items and section.items[0].rows:
        body = _ranking(section)
    elif section.category == "security":
        # One entry per vulnerability: "CVE ID：overview（rating, records）", as a pill where it is coloured.
        body = '<ul class="vulns">' + "".join(
            _listed(item, news=False) if not item.marks else (
                f'<li class="vuln"><p class="vuln-head">'
                f'<span class="vuln-name">{_rich(item.line, NOREF)}</span>{_marks(item)}</p></li>'
            )
            for item in section.items
        ) + "</ul>"
    else:
        body = '<ul class="links">' + "".join(
            _listed(item, news=section.category == "news") for item in section.items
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
    return (
        f'<article class="issue" id="{digest.day.isoformat()}" aria-labelledby="issue-title">'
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
        '<p class="eyebrow">日次リンク集</p>\n'
        f"<h1>{_text(FEED_TITLE)}</h1>\n"
        f'<p class="tagline">{_text(FEED_DESCRIPTION)}</p>\n'
        '<div class="subscribe" role="group" aria-labelledby="subscribe-title">\n'
        '<p class="subscribe-title" id="subscribe-title">RSS購読用URL</p>\n'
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
