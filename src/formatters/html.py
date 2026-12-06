from html import escape

from src.formatters.common import (
    ADVISORY_DATASET,
    ARENA_DATASET,
    ARENA_LEADERBOARD,
    CC_BY,
    clean_text,
    sections,
)
from src.models import Benchmark, Digest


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


def render(digest: Digest) -> str:
    blocks = []
    for category, heading, entries in sections(digest):
        blocks.append(f"<h3>{escape(heading)}</h3>")
        if category == "benchmark" and digest.benchmark:
            blocks.append(_ranking(digest.benchmark))
            continue

        items = "".join(f"<li>{_link(entry.title, entry.url)}</li>" for entry in entries)
        blocks.append(f"<ul>{items}</ul>")
        if any(entry.source == "github_advisory" for entry in entries):
            blocks.append(
                f"<p>出典 {_link('GitHub Advisory Database', ADVISORY_DATASET)}"
                f"（{_link('CC BY 4.0', CC_BY)}）</p>"
            )
    return "".join(blocks)
