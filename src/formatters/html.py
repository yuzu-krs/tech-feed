"""HTML for the RSS description: a conservative tag set that feed readers keep."""

from html import escape
from itertools import groupby

from src.formatters.common import Item, Piece, clean_piece, clean_text, sections
from src.models import Digest

SECTION_DIVIDER = "━━━━━━━━━━━━━━━━━━━━"
SUBSECTION_DIVIDER = "────────────────"


def _text(value: str) -> str:
    return escape(clean_text(value))


def _piece(piece: Piece) -> str:
    text = escape(clean_piece(piece.text))  # a piece keeps its edges: "出典 " ends in a space
    return f'<a href="{escape(piece.url, quote=True)}">{text}</a>' if piece.url else text


def _rich(pieces: tuple[Piece, ...]) -> str:
    return "".join(_piece(piece) for piece in pieces)


def _item(item: Item) -> str:
    """A listed entry, and what stands after it in brackets."""
    marks = f"（{'、'.join(_piece(piece) for piece in item.marks)}）" if item.marks else ""
    # A paragraph per article keeps wrapped titles distinct in Teams and
    # RSS readers, even when their own list spacing is minimal.
    return f"<li><p>{_rich(item.line)}{marks}</p></li>"


def _ranking(item: Item) -> str:
    rows = "".join(f"<li>{_text(rank)} {_text(name)}</li>" for rank, name in item.rows)
    return f"<p><strong>{_rich(item.line)}</strong></p><ul>{rows}</ul>"


def render(digest: Digest) -> str:
    blocks = []
    for index, section in enumerate(sections(digest)):
        # Use plain text dividers so readers that strip styling and horizontal
        # rules still show the boundary immediately before the next heading.
        if index:
            blocks.append(f"<p>{SECTION_DIVIDER}</p>")
        blocks.append(f"<h3>{_text(section.heading)}</h3>")
        if section.category == "news":
            for position, (publisher, articles) in enumerate(groupby(section.items, key=lambda item: item.publisher)):
                if position:
                    blocks.append(f"<p>{SUBSECTION_DIVIDER}</p>")
                blocks.append(f"<h4>{_text(publisher)}</h4><ul>" + "".join(map(_item, articles)) + "</ul>")
        elif section.items and section.items[0].rows:
            for position, item in enumerate(section.items):
                if position:
                    blocks.append(f"<p>{SUBSECTION_DIVIDER}</p>")
                blocks.append(_ranking(item))
        else:
            blocks.append("<ul>" + "".join(_item(item) for item in section.items) + "</ul>")
        blocks.extend(f"<p>{_rich(note)}</p>" for note in section.notes)
    return "".join(blocks)
