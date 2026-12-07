"""The static news page for GitHub Pages, rendered from the same digests as the feed."""

import base64
import hashlib
from html import escape

from src.collectors.security import credits
from src.formatters.common import (
    ARENA_DATASET,
    CC_BY,
    FEED_DESCRIPTION,
    FEED_TITLE,
    TRANSLATION_NOTE,
    clean_text,
    daily_title,
    facts,
    ranking_note,
    ranking_title,
    ranking_url,
    safe_url,
    sections,
    translated,
)
from src.models import Benchmark, Digest, Entry

WEEKDAYS = "月火水木金土日"
# The only script on the page: copy the feed URL and open the issue a link points into.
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
  var target = location.hash && document.getElementById(location.hash.slice(1));
  for (var node = target; node; node = node.parentNode) {
    if (node.tagName === "DETAILS") { node.open = true; }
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
  --code-bg: #efeee9;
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
    --code-bg: #24251f;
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
.days { margin-top: 1rem; }
.days h2 { margin: 0 0 0.5rem; font-size: 0.85rem; font-weight: 700; color: var(--muted); }
.days ol { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 0.4rem; }
.days a {
  display: block;
  padding: 0.25rem 0.65rem;
  background: var(--card);
  color: var(--ink);
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 0.85rem;
  text-decoration: none;
  font-variant-numeric: tabular-nums;
}
.days a:hover { color: var(--accent); border-color: var(--accent); }
.issues { padding: 1.25rem 0 1.5rem; display: grid; gap: 0.9rem; }
.issue { background: var(--card); border: 1px solid var(--line); border-radius: 0.8rem; }
.issue summary {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.2rem 1rem;
  padding: 1rem 1.25rem;
  cursor: pointer;
  list-style: none;
}
.issue summary::-webkit-details-marker { display: none; }
.issue-title { font-size: 1.05rem; font-weight: 700; }
.issue-title::before { content: "▸"; display: inline-block; color: var(--muted); }
.issue[open] .issue-title::before { transform: rotate(90deg); }
.issue-title::before, .issue[open] .issue-title::before { transition: transform 0.15s; }
.issue-meta { margin-left: auto; font-size: 0.85rem; color: var(--muted); }
.issue-body { padding: 0.25rem 1.25rem 1.25rem; border-top: 1px solid var(--line); }
.section { margin-top: 1.4rem; }
.section:first-child { margin-top: 0.75rem; }
.section h2 {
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
.section h2 .icon { margin-right: 0.3rem; }
.section h2 .origin { margin-left: auto; font-size: 0.8rem; font-weight: 400; color: var(--muted); }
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
.ranking { list-style: none; margin: 0; padding: 0; counter-reset: rank; }
.ranking li {
  counter-increment: rank;
  display: flex;
  gap: 0.75rem;
  padding: 0.35rem 0;
  border-bottom: 1px dashed var(--line);
  overflow-wrap: anywhere;
}
.ranking li:last-child { border-bottom: 0; }
.ranking + .ranking-title { margin-top: 1rem; }
.ranking li::before {
  content: counter(rank);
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
.vuln-head .badge { margin-left: 0.35rem; }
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
.vuln-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.2rem 0.6rem;
  margin-top: 0.35rem;
  font-size: 0.85rem;
  color: var(--muted);
}
.vuln-meta > * { display: inline-block; max-width: 100%; }
.vuln-meta > * + *::before { content: "・"; margin-right: 0.6rem; }
.vector {
  padding: 0 0.3rem;
  background: var(--code-bg);
  border-radius: 0.25rem;
  font: 0.75rem/1.5 ui-monospace, Consolas, "SF Mono", Menlo, monospace;
  overflow-wrap: anywhere;
}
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
  .issue summary { padding: 0.9rem; }
  .issue-body { padding: 0.25rem 0.9rem 1rem; }
  .issue-meta { margin-left: 0; flex-basis: 100%; }
  .vuln { padding: 0.65rem 0.75rem; }
}
@media (prefers-reduced-motion: reduce) {
  .issue-title::before, .issue[open] .issue-title::before { transition: none; }
}
"""


def _text(value: str) -> str:
    """Escape upstream text for any HTML context; strip characters XML cannot carry."""
    return escape(clean_text(value), quote=True)


def _link(text: str, url: str, *, rel: str = "") -> str:
    """A link, or plain text when the URL is not a safe absolute HTTP(S) URL."""
    label = _text(text)
    if not safe_url(url):
        return label
    extra = f' rel="{rel}"' if rel else ""
    return f'<a href="{escape(url, quote=True)}"{extra}>{label}</a>'


def _credit(entries: tuple[Entry, ...]) -> str:
    """Name every security database a section draws on, with the notice its licence asks for."""
    if not (used := credits(entries)):
        return ""
    parts = []
    for name, url, notice, notice_url in used:
        part = _link(name, url)
        if notice and notice_url:
            part += f"（{_link(notice, notice_url)}）"
        elif notice:
            part += f"（{_text(notice)}）"
        parts.append(part)
    credit = f'<p class="credit">出典 {"・".join(parts)}</p>'
    # The same section says when Gemini translated its overviews.
    return credit + (f'<p class="credit">{_text(TRANSLATION_NOTE)}</p>' if translated(entries) else "")


def _ranking(benchmark: Benchmark) -> str:
    parts = []
    for board in benchmark.leaderboards:
        rows = "".join(f"<li>{_text(model.name)}</li>" for model in board.rows)
        parts.append(
            f'<p class="ranking-title">{_link(ranking_title(board), ranking_url(board.category))}</p>'
            f'<ol class="ranking">{rows}</ol>'
        )
    parts.append(
        f'<p class="credit">出典 {_link("Arena Team, Arena Leaderboard Dataset", ARENA_DATASET)}'
        f"（{_link('CC BY 4.0', CC_BY)}、{_text(ranking_note(benchmark))}）</p>"
    )
    return "".join(parts)


def _item(entry: Entry, digest: Digest) -> str:
    title = _text(entry.title)
    if entry.category == "news":
        # AI News reads "Zenn: 記事タイトル"; the title itself stays as the publisher wrote it.
        title = f'<span class="source">{_text(digest.source_names.get(entry.source, entry.source))}</span>: {title}'
    return f'<li><a href="{escape(entry.url, quote=True)}" rel="noopener noreferrer">{title}</a></li>'


def _badge(text: str, url: str, kind: str) -> str:
    """A pill: a link when it points at a record, otherwise plain text."""
    label = _text(text)
    if not safe_url(url):
        return f'<span class="badge {kind}">{label}</span>'
    return f'<a class="badge {kind}" href="{escape(url, quote=True)}" rel="noopener noreferrer">{label}</a>'


def _vulnerability(entry: Entry, digest: Digest) -> str:
    """One entry per vulnerability: "CVE ID：overview", with the remaining facts below it."""
    item = facts(entry)
    if not item.overview and not item.stated:
        return _item(entry, digest)
    name = _link(item.identifier, item.url, rel="noopener noreferrer")
    head = f'<span class="vuln-name">{name}{f"：{_text(item.overview)}" if item.overview else ""}</span>'
    marks, meta = [], []
    for fact in item.stated:
        if fact.kind == "rating":
            marks.append(_badge(fact.text, "", f"sev-{fact.level}"))
            if fact.detail:
                meta.append(f'<span class="rating">{_text("CVSS " + fact.detail)}</span>')
            if fact.vector:
                meta.append(f'<code class="vector">{_text(fact.vector)}</code>')
        elif fact.kind == "kev":
            marks.append(_badge(fact.text, fact.url, "kev"))
        elif fact.url:
            meta.append(_link(fact.text, fact.url, rel="noopener noreferrer"))
        else:
            meta.append(f'<span class="products">{_text(fact.text)}</span>')
    parts = [f'<p class="vuln-head">{head}{"".join(marks)}</p>']
    if meta:
        parts.append(f'<p class="vuln-meta">{"".join(meta)}</p>')
    return f'<li class="vuln">{"".join(parts)}</li>'


def _section(digest: Digest, category: str, heading: str, entries: tuple[Entry, ...]) -> str:
    title, _, origin = heading.partition("｜")
    icon, _, name = title.partition(" ")
    identifier = f"{digest.day.isoformat()}-{category}"
    parts = [
        f'<section class="section cat-{category}" aria-labelledby="{identifier}">',
        f'<h2 id="{identifier}"><span class="icon" aria-hidden="true">{_text(icon)}</span>'
        f'<span class="name">{_text(name)}</span>'
        + (f'<span class="origin">{_text(origin)}</span>' if origin else "")
        + "</h2>",
    ]
    if category == "benchmark" and digest.benchmark:
        parts.append(_ranking(digest.benchmark))
    elif category == "security":
        parts.append('<ul class="vulns">' + "".join(
            _vulnerability(entry, digest) for entry in entries
        ) + "</ul>")
        parts.append(_credit(entries))
    else:
        parts.append('<ul class="links">' + "".join(_item(entry, digest) for entry in entries) + "</ul>")
    parts.append("</section>")
    return "".join(parts)


def _issue(digest: Digest, latest: bool) -> str:
    day = digest.day.isoformat()
    parts = [_section(digest, *section) for section in sections(digest)]
    count = sum(len(section[2]) for section in sections(digest)) + (
        sum(len(board.rows) for board in digest.benchmark.leaderboards) if digest.benchmark else 0
    )
    return (
        f'<details class="issue" id="{day}"{" open" if latest else ""}><summary>'
        f'<span class="issue-title">{_text(daily_title(digest))}</span>'
        f'<span class="issue-meta">{WEEKDAYS[digest.day.weekday()]}曜日・{count}件</span></summary>'
        f'<div class="issue-body">{"".join(parts)}</div></details>'
    )


def _policy() -> str:
    """Allow only the page's own inline script and styles: nothing can load from elsewhere."""
    digest = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    return (
        "default-src 'none'; script-src 'sha256-" + digest
        + "'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    )


def render(digests: list[Digest], feed_url: str) -> bytes:
    ordered = sorted(digests, key=lambda digest: digest.day, reverse=True)
    url = _text(feed_url)
    days = "".join(f'<li><a href="#{d.day.isoformat()}">{d.day:%m/%d}</a></li>' for d in ordered)
    issues = "".join(_issue(digest, position == 0) for position, digest in enumerate(ordered))
    used = tuple(dict.fromkeys(credit for digest in ordered for credit in credits(digest.entries)))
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
        f'<nav class="days" aria-labelledby="days-title"><h2 id="days-title">配信日</h2><ol>{days}</ol></nav>\n'
        "</header>\n"
        f'<main class="issues">{issues}</main>\n'
        '<footer class="footer">\n'
        f"<p>{_text(FEED_TITLE)}は毎朝配信する、広告なしの日次リンク集です。</p>\n"
        f"<p>出典 {'・'.join(_link(credit.name, credit.url) for credit in used)}</p>\n"
        "</footer>\n"
        "</div>\n"
        f"<script>{SCRIPT}</script>\n"
        "</body>\n</html>\n"
    )
    return document.encode("utf-8")
