"""HTML for the RSS description: a conservative tag set that feed readers keep."""

from html import escape
from itertools import groupby

from src.formatters.common import Item, Piece, clean_piece, clean_text, sections
from src.models import Digest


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
    return f"<li>{_rich(item.line)}{marks}</li>"


def _ranking(item: Item) -> str:
    rows = "".join(f"<li>{_text(rank)} {_text(name)}</li>" for rank, name in item.rows)
    return f"<p>{_rich(item.line)}</p><ul>{rows}</ul>"


def render(digest: Digest) -> str:
    blocks = []
    for section in sections(digest):
        blocks.append(f"<h3>{_text(section.heading)}</h3>")
        if section.category == "news":
            for publisher, articles in groupby(section.items, key=lambda item: item.publisher):
                blocks.append(f"<h4>{_text(publisher)}</h4><ul>" + "".join(map(_item, articles)) + "</ul>")
        elif section.items and section.items[0].rows:
            blocks.extend(_ranking(item) for item in section.items)
        else:
            blocks.append("<ul>" + "".join(_item(item) for item in section.items) + "</ul>")
        blocks.extend(f"<p>{_rich(note)}</p>" for note in section.notes)
    return "".join(blocks)
