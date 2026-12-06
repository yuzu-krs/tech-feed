import logging
from collections.abc import Iterator
from urllib.parse import quote

from src.formatters.common import (
    ADVISORY_DATASET,
    ARENA_DATASET,
    ARENA_LEADERBOARD,
    CC_BY,
    clean_text,
    daily_title,
    sections,
)
from src.models import Benchmark, Digest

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
    title = f"WebDev総合ランキング（{benchmark.published_on:%Y/%m/%d}）"
    rows = [
        f"{model.rank}. {_escape(model.name, 400)}"
        for model in sorted(benchmark.rows, key=lambda model: model.rank)
    ]
    return [
        _link(title, ARENA_LEADERBOARD),
        *rows,
        f"出典 {_link('Arena Team, Arena Leaderboard Dataset', ARENA_DATASET)}"
        f"（{_link('CC BY 4.0', CC_BY)}、WebDev総合1〜10位を抜粋）",
    ]


def _sections(digest: Digest, title: str) -> Iterator[tuple[str, list[str]]]:
    skipped_links = 0
    for category, heading, entries in sections(digest):
        header = f"**{_escape(heading, 300)}**"
        if category == "benchmark" and digest.benchmark:
            yield header, _ranking(digest.benchmark)
            continue

        limit = MAX_MESSAGE_LENGTH - message_length(f"{title}\n\n{header}\n・")
        lines = []
        has_advisory = False
        for entry in entries:
            if link := _link(entry.title, entry.url, limit):
                lines.append(f"・{link}")
                has_advisory |= entry.source == "github_advisory"
            else:
                skipped_links += 1

        if has_advisory:
            lines.append(
                f"出典 {_link('GitHub Advisory Database', ADVISORY_DATASET)}"
                f"（{_link('CC BY 4.0', CC_BY)}）"
            )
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
