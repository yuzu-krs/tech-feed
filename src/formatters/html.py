"""HTML for the RSS description: a conservative tag set that feed readers keep."""

from html import escape

from src.collectors.security import credits
from src.formatters.common import (
    ARENA_DATASET,
    CC_BY,
    clean_text,
    facts,
    item_text,
    ranking_note,
    ranking_title,
    ranking_url,
    sections,
    translation_note,
)
from src.models import Benchmark, Digest, Entry


def _link(title: str, url: str) -> str:
    return f'<a href="{escape(url, quote=True)}">{escape(clean_text(title))}</a>'


def _ranking(benchmark: Benchmark) -> str:
    blocks = []
    for board in benchmark.leaderboards:
        models = "".join(
            f'<li value="{model.rank}">{escape(clean_text(model.name))}</li>'
            for model in sorted(board.rows, key=lambda model: model.rank)
        )
        title = _link(ranking_title(board), ranking_url(board.category))
        blocks.append(f"<p>{title}</p><ol>{models}</ol>")
    return "".join(blocks) + (
        f"<p>出典 {_link('Arena Team, Arena Leaderboard Dataset', ARENA_DATASET)}"
        f"（{_link('CC BY 4.0', CC_BY)}、{escape(ranking_note(benchmark))}）</p>"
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
    """A vulnerability as "CVE ID：overview", then the facts that do not fit in that line."""
    item = facts(entry)
    if not item.overview and not item.stated:
        return _link(entry.title, entry.url)
    headline = _link(item.identifier, item.url) + (f"：{escape(item.overview)}" if item.overview else "")
    marks, details = [], []
    for fact in item.stated:
        if fact.kind == "rating":
            marks.append(escape(fact.text))
            if fact.detail:
                details.append(escape(f"CVSS {fact.detail}"))
            if fact.vector:
                details.append(escape(fact.vector))
        elif fact.kind == "kev":
            marks.append(_link(fact.text, fact.url) if fact.url else escape(fact.text))
        else:
            details.append(_link(fact.text, fact.url) if fact.url else escape(fact.text))
    lines = [headline + (f"（{'、'.join(marks)}）" if marks else ""), "｜".join(details)]
    return lines[0] + (f"<br>{lines[1]}" if lines[1] else "")


def render(digest: Digest) -> str:
    blocks = []
    for category, heading, entries in sections(digest):
        blocks.append(f"<h3>{escape(heading)}</h3>")
        if category == "benchmark" and digest.benchmark:
            blocks.append(_ranking(digest.benchmark))
            continue

        items = "".join(
            f"<li>{_security_item(entry) if category == 'security' else _link(item_text(entry, digest), entry.url)}</li>"
            for entry in entries
        )
        blocks.append(f"<ul>{items}</ul>")
        if credit := _credit(entries):
            blocks.append(credit)
        # The same section states when its text is machine translated.
        if note := translation_note(category, entries):
            blocks.append(f"<p>{escape(note)}</p>")
    return "".join(blocks)
