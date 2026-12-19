"""Discord embeds: one daily news card and one separate security card."""

from dataclasses import replace
from itertools import groupby
from urllib.parse import quote

from src.formatters.common import Item, Section, daily_title, page_url, sections
from src.formatters.markdown import (
    _URL_SAFE,
    _escape,
    _line,
    _rich,
    message_length,
)
from src.models import Digest

MAX_EMBED_LENGTH = 6000
MAX_DESCRIPTION_LENGTH = 4096
MAX_FIELD_LENGTH = 1024
MAX_FIELDS = 25

Group = tuple[str, list[str]]


def embed_text(embed: dict) -> str:
    """Preview the exact visible Markdown of an embed."""
    parts = [embed["title"], embed.get("description", "")]
    parts.extend(f'{field["name"]}\n{field["value"]}' for field in embed.get("fields", []))
    return "\n\n".join(part for part in parts if part)


def embed_length(embed: dict) -> int:
    return message_length(embed["title"] + embed.get("description", "")) + sum(
        message_length(field["name"] + field["value"]) for field in embed.get("fields", [])
    )


def embed_fits(embed: dict) -> bool:
    fields = embed.get("fields", [])
    return (
        0 < message_length(embed["title"]) <= 256
        and message_length(embed.get("description", "")) <= MAX_DESCRIPTION_LENGTH
        and len(fields) <= MAX_FIELDS
        and all(
            0 < message_length(field["name"]) <= 256
            and 0 < message_length(field["value"]) <= MAX_FIELD_LENGTH
            for field in fields
        )
        and embed_length(embed) <= MAX_EMBED_LENGTH
    )


def _article(item: Item, title_cap: int, overview_cap: int) -> str:
    if len(item.line) == 1 and not item.marks:
        # Only the printed title is shortened; reserve the full original URL.
        url = quote(item.line[0].url, safe=_URL_SAFE)
        limit = min(MAX_DESCRIPTION_LENGTH - 300, title_cap + message_length(f"・[]({url})"))
        return _line(item, limit)

    # For CVEs reserve the ID, score, both URLs and source marks before
    # shortening the overview. Never change the published numerical score.
    details = item.line[-1]
    if not details.url and details.text.startswith("："):
        head = replace(item, line=item.line[:-1])
        limit = message_length(_line(head, MAX_DESCRIPTION_LENGTH - 300)) + overview_cap
    else:
        limit = MAX_DESCRIPTION_LENGTH - 300
    return _line(item, min(limit, MAX_DESCRIPTION_LENGTH - 300))


def _rank_lines(item: Item, compact: bool, model_cap: int = 300) -> list[str]:
    result = [f"**{_rich(item.line)}**"]
    compact_agent = compact and item.line[0].text.startswith("Agent")
    if compact_agent:
        result.append("モデル名｜評価スコア｜1タスク費用（USD）｜評価セッション数")
    for rank, name in item.rows:
        model, separator, metrics = name.partition("｜")
        if compact_agent:
            # The column labels appear immediately above every compact Agent
            # table. A missing metric keeps its column instead of shifting values.
            values = dict(metric.split(" ", 1) for metric in metrics.split("｜") if " " in metric)
            metrics = "｜".join(values.get(label, "—") for label in (
                "評価スコア", "1タスク費用", "評価セッション数",
            ))
            separator = "｜"
        row = rank.removesuffix(".") + "\\. " + _escape(model, model_cap)
        if separator:
            row += "｜" + _escape(metrics, 300)
        result.append(row)
    return result


def _rank_group(item: Item, compact: bool) -> list[str]:
    """Keep the complete leaderboard inside a single field whenever possible."""
    lines = _rank_lines(item, compact)
    if message_length("\n".join(lines)) <= MAX_FIELD_LENGTH:
        return lines
    for cap in (300, 120, 80, 50, 32, 20):
        lines = _rank_lines(item, True, cap)
        if message_length("\n".join(lines)) <= MAX_FIELD_LENGTH:
            break
    return lines


def _groups(
    selected: list[Section], title_cap: int, overview_cap: int, compact: bool,
) -> list[Group]:
    groups = []
    for section in selected:
        if section.category == "news":
            for publisher, items in groupby(section.items, key=lambda item: item.publisher):
                groups.append((f"{section.heading}｜{publisher}", [
                    _article(item, title_cap, overview_cap) for item in items
                ]))
        elif section.category == "benchmark":
            for index, item in enumerate(section.items):
                name = section.heading if index == 0 else item.line[0].text.split("ランキング", 1)[0]
                name = name.removesuffix("総合")
                lines = _rank_group(item, compact)
                if index == len(section.items) - 1:
                    notes = [_rich(note) for note in section.notes]
                    if message_length("\n".join([*lines, *notes])) <= MAX_FIELD_LENGTH:
                        lines.extend(notes)
                        notes = []
                    groups.append((name, lines))
                    if notes:
                        groups.append(("出典・評価指標", notes))
                else:
                    groups.append((name, lines))
        else:
            lines = [_article(item, title_cap, overview_cap) for item in section.items]
            lines.extend(_rich(note) for note in section.notes)
            groups.append(("" if section.category == "security" else section.heading, lines))
    return groups


def _pack(title: str, color: int, url: str, groups: list[Group]) -> dict | None:
    """Use the description first, then fields. Split only between whole rows."""
    description = ""
    fields = []
    for name, lines in groups:
        heading = f"**{_escape(name, 220)}**\n" if name else ""
        body = heading + "\n".join(lines)
        candidate = description + "\n\n" + body if description else body
        if not fields and message_length(candidate) <= MAX_DESCRIPTION_LENGTH:
            description = candidate
            continue
        field_name = _escape(name, 220) or "脆弱性情報"
        value = ""
        for line in lines:
            if message_length(line) > MAX_FIELD_LENGTH:
                return None
            combined = value + "\n" + line if value else line
            if value and message_length(combined) > MAX_FIELD_LENGTH:
                fields.append({"name": field_name, "value": value.rstrip(), "inline": False})
                field_name = "↳ 続き"
                value = line
            else:
                value = combined
        if value.strip():
            fields.append({"name": field_name, "value": value.rstrip(), "inline": False})
    embed = {"title": title, "url": url, "color": color}
    if description:
        embed["description"] = description
    if fields:
        embed["fields"] = fields
    return embed if embed_fits(embed) else None


def _pack_overflow(title: str, color: int, url: str, groups: list[Group]) -> list[dict]:
    """Exception for unusually long days: preserve links using a continuation card."""
    cards = []
    pending: list[Group] = []
    current_title = title
    for name, lines in groups:
        for index, line in enumerate(lines):
            if not line:
                continue
            if index and pending and pending[-1][0] in {name, name + "（続き）"}:
                candidate = [*pending[:-1], (pending[-1][0], [*pending[-1][1], line])]
            else:
                candidate = [*pending, (name, [line])]
            if _pack(current_title, color, url, candidate) is not None:
                pending = candidate
                continue
            if pending:
                previous = _pack(current_title, color, url, pending)
                assert previous is not None
                cards.append(previous)
            current_title = title + "（続き）"
            pending = [(name + "（続き）" if index else name, [line])]
            if _pack(current_title, color, url, pending) is None:
                # An individual upstream URL can exceed Discord's own limit.
                pending = [(name, ["詳細はカードタイトルのWeb版リンクからご確認ください。"])]
    if pending:
        final = _pack(current_title, color, url, pending)
        assert final is not None
        cards.append(final)
    return cards


def render_embeds(digest: Digest, feed_url: str, *, title_prefix: str = "") -> list[dict]:
    shown = sections(digest)
    security = [section for section in shown if section.category == "security"]
    normal = [section for section in shown if section.category != "security"]
    url = f"{page_url(feed_url)}#{digest.day.isoformat()}"
    cards = []
    for selected, title, color in (
        (normal, daily_title(digest), 0x5865F2),
        (security, f"{security[0].heading if security else '🔐 Security News'}（{digest.day:%Y/%m/%d}）", 0xE45B63),
    ):
        if not selected:
            continue
        title = title_prefix + title
        # Prefer the full headline and exact score link. Only shorten article
        # titles or overviews when a card would otherwise exceed the API limit.
        for title_cap, overview_cap, compact in (
            (1000, 400, False), (1000, 400, True), (120, 250, True),
            (90, 180, True), (65, 120, True), (45, 80, True),
            (35, 60, True), (28, 45, True),
        ):
            groups = _groups(selected, title_cap, overview_cap, compact)
            if card := _pack(title, color, url, groups):
                cards.append(card)
                break
        else:
            # Direct article links take priority over the normal two-card layout
            # if a future issue is exceptionally long.
            cards.extend(_pack_overflow(title, color, url, groups))
    return cards
