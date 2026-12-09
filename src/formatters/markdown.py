import logging
from collections.abc import Iterator
from urllib.parse import quote

from src.collectors.security import credits
from src.formatters.common import (
    ARENA_DATASET,
    CC_BY,
    clean_text,
    daily_title,
    facts,
    item_text,
    ranking_note,
    ranking_title,
    ranking_url,
    sections,
    translation_note,
)
from src.models import Benchmark, Digest, Entry

MAX_MESSAGE_LENGTH = 2000
_LOGGER = logging.getLogger(__name__)
_MARKDOWN_PUNCTUATION = frozenset("\\`*_{}[]()<>~|")
_URL_SAFE = ":/?#[]@!$&'*,;=+%~-._"


def message_length(content: str) -> int:
    return len(content.encode("utf-16-le")) // 2


def _escape(value: str, limit: int = MAX_MESSAGE_LENGTH) -> str:
    pieces = []
    length = 0
    for char in clean_text(value):
        piece = f"\\{char}" if char in _MARKDOWN_PUNCTUATION else char
        piece_length = message_length(piece)
        if length + piece_length > limit:
            # The suffix must never split a Markdown escape or a UTF-16 surrogate pair.
            if length == limit:
                pieces.pop()
            return "".join(pieces).rstrip() + "…"
        pieces.append(piece)
        length += piece_length
    return "".join(pieces)


def _link(title: str, url: str, limit: int = MAX_MESSAGE_LENGTH) -> str:
    suffix = f"]({quote(url, safe=_URL_SAFE)})"
    title_limit = limit - message_length(suffix) - 1
    if title_limit < 1:
        return ""
    return f"[{_escape(title, title_limit)}{suffix}"


def _ranking(benchmark: Benchmark) -> list[str]:
    lines = []
    for board in benchmark.leaderboards:
        lines.append(_link(ranking_title(board), ranking_url(board.category)))
        lines.extend(
            f"{model.rank}. {_escape(model.name, 400)}"
            for model in sorted(board.rows, key=lambda model: model.rank)
        )
    return [
        *lines,
        f"出典 {_link('Arena Team, Arena Leaderboard Dataset', ARENA_DATASET)}"
        f"（{_link('CC BY 4.0', CC_BY)}、{_escape(ranking_note(benchmark))}）",
    ]


def _vulnerability(entry: Entry, limit: int) -> list[str]:
    """A vulnerability as the feed shows it: "CVE ID：overview", then what the line left out."""
    item = facts(entry)
    if not item.overview and not item.stated:
        link = _link(entry.title, entry.url, limit)
        return [f"・{link}"] if link else []
    head = _link(item.identifier, item.url, limit)
    if not head:
        return []
    marks, details = [], []
    for fact in item.stated:
        if fact.kind == "rating":
            marks.append(_escape(fact.text, 60))
            if fact.detail:
                details.append(_escape(f"CVSS {fact.detail}", 200))
            if fact.vector:
                details.append(_escape(fact.vector, 400))
        elif fact.kind == "kev":
            marks.append(_link(fact.text, fact.url, 300) if fact.url else _escape(fact.text, 60))
        else:
            details.append(_link(fact.text, fact.url, 300) if fact.url else _escape(fact.text, 300))
    tail = f"（{'、'.join(marks)}）" if marks else ""
    # An overview that would not fit in its message is cut, as a long title is.
    room = limit - message_length(f"・{head}：{tail}") - 1
    overview = f"：{_escape(item.overview, max(1, room))}" if item.overview else ""
    line = f"・{head}{overview}{tail}"
    # The facts stay with their vulnerability when the section splits over messages.
    return [line + (f"\n　{'｜'.join(details)}" if details else "")]


def _credit(entries: tuple[Entry, ...]) -> str:
    """Name every security database a section draws on, and say when Gemini translated its overviews."""
    if not (used := credits(entries)):
        return ""
    parts = []
    for name, url, notice, notice_url in used:
        part = _link(name, url, 400)
        if notice and notice_url:
            part += f"（{_link(notice, notice_url, 400)}）"
        elif notice:
            part += f"（{_escape(notice, 400)}）"
        parts.append(part)
    line = f"出典 {'・'.join(parts)}"
    return f"{line}。{note}" if (note := translation_note("security", entries)) else line


def _sections(digest: Digest, title: str) -> Iterator[tuple[str, list[str]]]:
    skipped_links = 0
    for category, heading, entries in sections(digest):
        header = f"**{_escape(heading, 300)}**"
        if category == "benchmark" and digest.benchmark:
            yield header, _ranking(digest.benchmark)
            continue

        limit = MAX_MESSAGE_LENGTH - message_length(f"{title}\n\n{header}\n・")
        lines = []
        for entry in entries:
            if category == "security":
                if lines_of := _vulnerability(entry, limit):
                    lines.extend(lines_of)
                else:
                    skipped_links += 1
            elif link := _link(item_text(entry, digest), entry.url, limit):
                lines.append(f"・{link}")
            else:
                skipped_links += 1
        # The section ends with the credit it owes, and with the note that its text is machine translated.
        if credit := (_credit(entries) if category == "security" else translation_note(category, entries)):
            lines.append(credit)
        if lines:
            yield header, lines

    if skipped_links:
        _LOGGER.warning("discord_links_too_long count=%d", skipped_links)


def render_chunks(digest: Digest) -> list[str]:
    title = f"**{daily_title(digest)}**"
    chunks = []
    message = title
    for heading, lines in _sections(digest, title):
        complete = "\n\n" + "\n".join((heading, *lines))
        if message_length(message + complete) <= MAX_MESSAGE_LENGTH:
            message += complete
            continue

        if message != title:
            chunks.append(message)
        prefix = f"{title}\n\n{heading}"
        message = prefix
        for line in lines:
            tail = f"\n{line}"
            if message_length(message + tail) > MAX_MESSAGE_LENGTH:
                chunks.append(message)
                message = prefix
            message += tail

    if message != title:
        chunks.append(message)
    return chunks
