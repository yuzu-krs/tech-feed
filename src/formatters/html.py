"""HTML for the RSS description: a conservative tag set that feed readers keep."""

from html import escape

from src.collectors.security import credits
from src.formatters.common import (
    ARENA_DATASET,
    ARENA_LEADERBOARD,
    CC_BY,
    clean_text,
    facts,
    sections,
)
from src.models import Benchmark, Digest, Entry


def _link(title: str, url: str) -> str:
    return f'<a href="{escape(url, quote=True)}">{escape(clean_text(title))}</a>'


def _ranking(benchmark: Benchmark) -> str:
    title = f"WebDev総合ランキング（{benchmark.published_on:%Y/%m/%d}）"
    models = "".join(
        f'<li value="{model.rank}">{escape(clean_text(model.name))}</li>'
        for model in sorted(benchmark.rows, key=lambda model: model.rank)
    )
    return (
        f"<p>{_link(title, ARENA_LEADERBOARD)}</p><ol>{models}</ol>"
        f"<p>出典 {_link('Arena Team, Arena Leaderboard Dataset', ARENA_DATASET)}"
        f"（{_link('CC BY 4.0', CC_BY)}、WebDev総合1〜10位を抜粋）</p>"
    )


def _credit(entries: tuple[Entry, ...]) -> str:
    """Name every security database a section draws on, with the licence each requires."""
    if not (used := credits(entries)):
        return ""
    parts = []
    for name, url, notice, notice_url in used:
        part = _link(name, url)
        parts.append(f"{part}（{_link(notice, notice_url)}）" if notice and notice_url else (
            f"{part}（{notice}）" if notice else part))
    return f"<p>出典 {'・'.join(parts)}</p>"


def _security_item(entry: Entry) -> str:
    """A vulnerability: what the sources state, then the overview; each line only if provided."""
    stated, summary = facts(entry)
    parts = []
    for fact in stated:
        text = fact.text + (f"（{fact.detail}）" if fact.detail else "")
        parts.append(_link(text, fact.url) if fact.url else escape(f"{text} {fact.vector}".rstrip()))
    lines = ["｜".join(parts), escape(summary)]
    return "".join(f"<br>{line}" for line in lines if line)


def render(digest: Digest) -> str:
    blocks = []
    for category, heading, entries in sections(digest):
        blocks.append(f"<h3>{escape(heading)}</h3>")
        if category == "benchmark" and digest.benchmark:
            blocks.append(_ranking(digest.benchmark))
            continue

        items = "".join(
            f"<li>{_link(entry.title, entry.url)}{_security_item(entry) if category == 'security' else ''}</li>"
            for entry in entries
        )
        blocks.append(f"<ul>{items}</ul>")
        if credit := _credit(entries):
            blocks.append(credit)
    return "".join(blocks)
