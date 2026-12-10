import logging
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


def _within(pieces: Rich, limit: int) -> str:
    """The pieces within `limit` units, cut from the end of their text where they do not fit.

    A piece gets what is left after the pieces after it are set aside whole,
    so the end of a line, such as a score, survives a long overview being cut.
    """
    shown, used = [], 0
    lengths = [message_length(_piece(piece)) for piece in pieces]
    for piece, length in zip(pieces, lengths):
        room = limit - used - sum(lengths[len(shown) + 1:])
        shown.append(_piece(piece, room) if room > 0 else "")
        used += message_length(shown[-1])
    return "".join(shown)


def _line(item: Item, limit: int) -> str:
    """An item as one line of its section, or "" when its link would not fit."""
    if item.rows:
        return _within(item.line, limit)
    marks = [_piece(piece) for piece in item.marks]
    tail = f"（{MARK_SEPARATOR.join(marks)}）" if marks else ""
    line = _within(item.line, limit - message_length(tail))
    return line + tail if line else ""


def _lines(section: Section, title: str) -> list[tuple[str, bool]]:
    """The lines of a section, each with whether it closes the section and belongs with the line above."""
    header = f"**{_escape(section.heading, 300)}**"
    limit = MAX_MESSAGE_LENGTH - message_length(f"{title}\n\n{header}\n・")
    lines, skipped = [], 0
    for item in section.items:
        if item.rows:  # a ranking: its title, then each rank on its own line
            if line := _line(item, limit):
                lines.append((line, False))
            lines.extend((f"{rank} {_escape(name, 400)}", False) for rank, name in item.rows)
        elif line := _line(item, limit):
            lines.append((f"・{line}", False))
        else:
            skipped += 1
    if notes := [_within(note, limit) for note in section.notes]:
        lines.append((NOTE_SEPARATOR.join(notes), True))
    if skipped:
        _LOGGER.warning("discord_links_too_long count=%d", skipped)
    return lines


def render_chunks(digest: Digest) -> list[str]:
    """The issue as Discord messages of at most 2,000 units each.

    The first message opens with the day's title. A later message opens with
    the heading of the section it continues: lines fill a message before
    another starts, and a section's closing note takes the entry above it
    along when it has to move. Every line reaches Discord exactly once.
    """
    title = f"**{daily_title(digest)}**"

    def fits(text: str) -> bool:
        return message_length(text) <= MAX_MESSAGE_LENGTH

    chunks, message = [], title
    for section in sections(digest):
        header = f"**{_escape(section.heading, 300)}**"
        kept: list[str] = []  # the lines of this section that are in the message being written
        last = len(title)  # where, in that message, the section's last line begins
        for text, closes in _lines(section, title):
            lead = f"\n\n{header}\n" if not kept else "\n"
            if fits(message + lead + text):
                last = len(message)  # the entry begins here, with the heading that opens its section
                message += lead + text
                kept.append(text)
                continue

            # The line does not fit. A closing note moves together with the entry above it; what
            # came before that entry stays. The first message keeps its title: when it would be
            # left with the title alone, the note follows the entry into a message of its own.
            if closes and kept and fits(moved := f"{header}\n{kept[-1]}\n{text}"):
                if message[:last] == title:
                    if fits(first := f"{title}\n\n{moved}"):
                        message, last, kept = first, len(title) + 2, [kept[-1], text]
                        continue
                else:
                    chunks.append(message[:last])
                    message, last, kept = moved, 0, [kept[-1], text]
                    continue
            if message != title:
                chunks.append(message)
            message, last, kept = f"{header}\n{text}", 0, [text]
    if message != title:
        chunks.append(message)
    return chunks
