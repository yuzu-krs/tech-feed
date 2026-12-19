import logging
from itertools import groupby
from urllib.parse import quote

from src.formatters.common import (
    MARK_SEPARATOR,
    NOTE_SEPARATOR,
    Item,
    Piece,
    Rich,
    Section,
    clean_piece,
    clean_text,
    daily_title,
    sections,
)
from src.models import Digest

MAX_MESSAGE_LENGTH = 2000
_LOGGER = logging.getLogger(__name__)
_MARKDOWN_PUNCTUATION = frozenset("\\`*_{}[]()<>~|")
_URL_SAFE = ":/?#[]@!$&'*,;=+%~-._"


def message_length(content: str) -> int:
    return len(content.encode("utf-16-le")) // 2


def _escape(value: str, limit: int = MAX_MESSAGE_LENGTH, *, keep: bool = False) -> str:
    """Upstream text for Discord, its Markdown punctuation escaped, within `limit` units.

    A piece that stands beside other text (`keep`) keeps its edges: "出典 " ends in a space.
    """
    if limit < 1:
        return ""
    pieces = []
    length = 0
    for char in clean_piece(value) if keep else clean_text(value):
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


def _piece(piece: Piece, limit: int = MAX_MESSAGE_LENGTH) -> str:
    return _link(piece.text, piece.url, limit) if piece.url else _escape(piece.text, limit, keep=True)


def _rich(pieces: Rich) -> str:
    return "".join(map(_piece, pieces))


def _line(item: Item, limit: int) -> str:
    """Fit an article, reserving room for its link and complete security marks."""
    marks = MARK_SEPARATOR.join(map(_piece, item.marks))
    tail = f"（{marks}）" if marks else ""
    link_index = max(index for index, piece in enumerate(item.line) if piece.url)
    prefix = _rich(item.line[:link_index])
    first, *details = item.line[link_index:]
    room = limit - message_length(f"・{prefix}{tail}")
    link = _piece(first, room)
    if not link:
        _LOGGER.warning("discord_link_too_long")
        link = _escape(first.text, room)
    overview = _escape("".join(piece.text for piece in details), room - message_length(link))
    return f"・{prefix}{link}{overview}{tail}"


def _ranking(item: Item, limit: int) -> str:
    heading = _rich(item.line)
    # Escaping the period prevents Discord from turning source ranks into its own ordered list.
    prefixes = [rank.removesuffix(".") + "\\. " for rank, _ in item.rows]
    available = limit - message_length(heading) - sum(message_length(prefix) + 1 for prefix in prefixes)
    name_limit = available // len(prefixes)
    return "\n".join([heading, *(
        prefix + _escape(name, name_limit) for prefix, (_, name) in zip(prefixes, item.rows)
    )])


def _blocks(section: Section, limit: int) -> list[str]:
    """Keep a ranking and a section's closing notes attached to their respective items."""
    notes = NOTE_SEPARATOR.join(map(_rich, section.notes))
    blocks = []
    previous = ""
    for index, item in enumerate(section.items):
        suffix = f"\n{notes}" if notes and index == len(section.items) - 1 else ""
        prefix = ""
        if item.publisher and item.publisher != previous:
            prefix = ("\n" if index else "") + f"**{_escape(item.publisher, 150)}**\n"
            previous = item.publisher
        room = limit - message_length(prefix + suffix)
        render = _ranking if item.rows else _line
        blocks.append(prefix + render(item, room) + suffix)
    if section.category == "benchmark" and message_length(joined := "\n\n".join(blocks)) <= limit:
        return [joined]
    return blocks


def render_chunks(digest: Digest) -> list[str]:
    """The issue as Discord messages of at most 2,000 units each.

    The daily title and each section heading appear once. Articles and
    rankings move to the next message as whole blocks when they need more room.
    """
    title = f"**{daily_title(digest)}**"

    chunks, message = [], title
    for section in sections(digest):
        header = f"**{_escape(section.heading, 300)}**"
        limit = MAX_MESSAGE_LENGTH - message_length(f"{header}\n") - 2
        if message == title:
            limit -= message_length(f"{title}\n\n")
        for index, block in enumerate(_blocks(section, limit)):
            text = block if index else f"{header}\n{block}"
            separator = "\n" if index and section.category != "benchmark" else "\n\n"
            if message_length(message + separator + text) > MAX_MESSAGE_LENGTH:
                chunks.append(message)
                # Discord trims leading whitespace. Preserve a blank line across messages.
                gap = "\u200b\n" if separator == "\n\n" or text.startswith("\n") else ""
                message = gap + text.lstrip("\n")
            else:
                message += separator + text
    if message != title:
        chunks.append(message)
    return chunks


MAX_EMBED_DESCRIPTION = 4096
EMBED_COLORS = {
    "news": 0x5865F2,
    "models": 0x2BBD8E,
    "benchmark": 0xE6B450,
    "security": 0xE45B63,
    "releases": 0x3498DB,
}


def _embed_ranking(item: Item, limit: int) -> str:
    heading = f"**{_rich(item.line)}**"
    medals = {"1.": "🥇", "2.": "🥈", "3.": "🥉"}
    prefixes = [f"{medals.get(rank, '')} {rank.removesuffix('.')}\\. ".lstrip() for rank, _ in item.rows]
    available = limit - message_length(heading) - sum(message_length(prefix) + 1 for prefix in prefixes)
    lines = []
    for prefix, (_, name) in zip(prefixes, item.rows):
        name = name.replace("｜1タスク費用 ", "｜費用/タスク ").replace("評価セッション数 ", "セッション ")
        model, separator, details = name.partition("｜")
        if separator and message_length(model + details) < available // len(prefixes) - 6:
            lines.append(prefix + f"**{_escape(model)}**\n　{_escape(details)}")
        else:
            lines.append(prefix + _escape(name, available // len(prefixes)))
    return "\n".join([heading, *lines])


def render_embeds(digest: Digest) -> list[dict]:
    """One colored Discord card per publisher or category, split only between entries."""
    cards = []
    for section in sections(digest):
        groups = [(section.heading, section.items)]
        if section.category == "news":
            groups = [
                (f"{section.heading}｜{publisher}", tuple(items))
                for publisher, items in groupby(section.items, key=lambda item: item.publisher)
            ]
        for title, items in groups:
            notes = NOTE_SEPARATOR.join(map(_rich, section.notes))
            blocks = []
            for index, item in enumerate(items):
                suffix = f"\n\n{notes}" if notes and index == len(items) - 1 else ""
                limit = MAX_EMBED_DESCRIPTION - message_length(suffix)
                render = _embed_ranking if item.rows else _line
                blocks.append(render(item, limit) + suffix)
            separator = "\n\n" if section.category == "benchmark" else "\n"
            description = ""
            for block in blocks:
                combined = description + separator + block if description else block
                if message_length(combined) > MAX_EMBED_DESCRIPTION:
                    cards.append({"title": clean_text(title)[:128], "description": description,
                                  "color": EMBED_COLORS[section.category]})
                    description = block
                    title = title.removesuffix("（続き）") + "（続き）"
                else:
                    description = combined
            if description:
                cards.append({"title": clean_text(title)[:128], "description": description,
                              "color": EMBED_COLORS[section.category]})
    if cards:
        cards[0]["author"] = {"name": daily_title(digest)}
    return cards
