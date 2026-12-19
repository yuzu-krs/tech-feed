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
    page_url,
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


MAX_EMBED_LENGTH = 6000
MAX_EMBED_FIELD_LENGTH = 1024
MAX_EMBED_FIELDS = 25


def embed_text(embed: dict) -> str:
    """Preview the exact text delivered in the single embed."""
    return "\n\n".join([
        embed["title"], embed.get("description", ""),
        *(f'{field["name"]}\n{field["value"]}' for field in embed.get("fields", [])),
    ])


def embed_fits(embed: dict) -> bool:
    """Discord limits apply to the whole embed and to individual fields."""
    title, description = embed["title"], embed.get("description", "")
    fields = embed.get("fields", [])
    return (
        0 < message_length(title) <= 256
        and message_length(description) <= 4096
        and len(fields) <= MAX_EMBED_FIELDS
        and all(
            0 < message_length(field["name"]) <= 256
            and 0 < message_length(field["value"]) <= MAX_EMBED_FIELD_LENGTH
            for field in fields
        )
        and message_length(title + description) + sum(
            message_length(field["name"] + field["value"]) for field in fields
        ) <= MAX_EMBED_LENGTH
    )


def _card_link(piece: Piece, cap: int, *, linked: bool = True, limit: int = MAX_EMBED_FIELD_LENGTH) -> str:
    if linked and piece.url:
        overhead = message_length(f"[]({quote(piece.url, safe=_URL_SAFE)})")
        if link := _link(piece.text, piece.url, min(limit, cap + overhead)):
            return link
    return _escape(piece.text, min(cap, limit))


def _card_article(item: Item, title_cap: int, overview_cap: int, *, compact: bool, linked: bool) -> str:
    first, *rest = item.line
    if not rest and not item.marks:
        return "・" + _card_link(first, title_cap, linked=linked, limit=MAX_EMBED_FIELD_LENGTH - 1)

    # Keep the CVE identifier, reported score and source marks even when the
    # overview is shortened. Calculator/mark links remain available on the Web edition.
    overview = rest.pop().text if rest and not rest[-1].url and rest[-1].text.startswith("：") else ""
    rating = "".join(_piece(p) if not compact and linked else _escape(p.text, keep=True) for p in rest)
    marks = MARK_SEPARATOR.join(
        _piece(p) if not compact and linked else _escape(p.text) for p in item.marks
    )
    tail = f"（{marks}）" if marks else ""
    identifier = _card_link(first, 128, linked=linked, limit=700)
    room = MAX_EMBED_FIELD_LENGTH - message_length(f"・{identifier}{rating}{tail}")
    if room < 0:
        # An exceptionally long secondary link must not prevent the daily card.
        rating = "".join(_escape(p.text, keep=True) for p in rest)
        tail = f"（{MARK_SEPARATOR.join(_escape(p.text, 80) for p in item.marks)}）" if marks else ""
        room = MAX_EMBED_FIELD_LENGTH - message_length(f"・{identifier}{rating}{tail}")
    snippet = _escape(overview, min(overview_cap, room)) if overview_cap else ""
    return f"・{identifier}{rating}{snippet}{tail}"


def _card_rankings(item: Item) -> list[str]:
    lines = []
    for rank, name in item.rows:
        model, separator, metrics = name.partition("｜")
        short_metrics = []
        for metric in metrics.split("｜"):
            if metric.startswith("1タスク費用 "):
                metric = metric.removeprefix("1タスク費用 ") + "/タスク"
            elif metric.startswith("評価セッション数 "):
                metric = metric.removeprefix("評価セッション数 ") + "セッション"
            short_metrics.append(metric)
        metrics = "｜".join(short_metrics)
        text = _escape(model, 180)
        if separator:
            text += "｜" + _escape(metrics, 300)
        lines.append(rank.removesuffix(".") + "\\. " + text)
    return [f"**{_rich(item.line)}**", *lines]


def _card_fields(name: str, lines: list[str]) -> list[dict]:
    """Keep complete article links and ranking rows together inside one card."""
    fields = []
    value = ""
    for line in lines:
        if not line:
            continue
        combined = f"{value}\n{line}" if value else line
        if message_length(combined) > MAX_EMBED_FIELD_LENGTH and value:
            fields.append({"name": name, "value": value, "inline": False})
            name = name.removesuffix("（続き）") + "（続き）"
            value = line
        else:
            value = combined
    if value:
        fields.append({"name": name, "value": value, "inline": False})
    return fields


def _daily_fields(
    digest: Digest, title_cap: int, overview_cap: int, *, compact: bool, linked_categories: set[str],
) -> list[dict]:
    fields = []
    for section in sections(digest):
        linked = section.category in linked_categories
        if section.category == "news":
            for publisher, items in groupby(section.items, key=lambda item: item.publisher):
                lines = [_card_article(item, title_cap, overview_cap, compact=compact, linked=linked)
                         for item in items]
                fields.extend(_card_fields(f"{section.heading}｜{publisher}", lines))
            continue

        if section.category == "benchmark":
            for index, item in enumerate(section.items):
                lines = _card_rankings(item)
                if index == len(section.items) - 1:
                    lines.extend(_rich(note) for note in section.notes)
                fields.extend(_card_fields(_escape(section.heading, 240), lines))
            continue

        lines = [_card_article(item, title_cap, overview_cap, compact=compact, linked=linked)
                 for item in section.items]
        # Credit links and license notices are retained exactly as in the RSS.
        lines.extend(_rich(note) for note in section.notes)
        fields.extend(_card_fields(_escape(section.heading, 240), lines))
    return fields


def render_embed(digest: Digest, feed_url: str) -> dict:
    """Fit the entire daily issue in one Discord embed, without posting follow-ups."""
    full_url = f"{page_url(feed_url)}#{digest.day.isoformat()}"
    base = {
        "title": daily_title(digest),
        "description": f"[Web版で全文・詳細を読む]({full_url})",
        "color": 0x5865F2,
    }
    # Prefer readable headlines and direct links. On long days, move the
    # news/release article links to the Web edition before shortening the text.
    all_links = {"news", "models", "security", "releases"}
    for index, (title_cap, overview_cap) in enumerate(((1000, 400), (120, 160), (85, 100))):
        fields = _daily_fields(digest, title_cap, overview_cap, compact=index > 0, linked_categories=all_links)
        embed = {**base, "fields": fields}
        if embed_fits(embed):
            return embed

    base["description"] = f"[記事リンク・全文・CVSS詳細はWeb版]({full_url})"
    for linked_categories in ({"models", "security"}, {"security"}, set()):
        for title_cap, overview_cap in ((1000, 400), (120, 160), (100, 100), (85, 85), (65, 65)):
            fields = _daily_fields(digest, title_cap, overview_cap, compact=True,
                                   linked_categories=linked_categories)
            embed = {**base, "fields": fields}
            if embed_fits(embed):
                return embed

    # A pathological oversized issue still gets exactly one valid message.
    fields = [
        {"name": _escape(section.heading, 240), "value": f"{sum(len(i.rows) or 1 for i in section.items)}件",
         "inline": False}
        for section in sections(digest)
    ]
    return {**base, "fields": fields}
