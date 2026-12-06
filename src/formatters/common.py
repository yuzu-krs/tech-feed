import re
from collections.abc import Iterator
from urllib.parse import urlsplit

from src.models import Digest, Entry

CATEGORIES = (
    ("news", "🤖 AI News"),
    ("models", "🆕 New AI Models"),
    ("benchmark", "📊 AI Benchmark Daily"),
    ("security", "🔐 Security News"),
    ("releases", "🚀 Release News"),
)
ARENA_LEADERBOARD = "https://arena.ai/leaderboard/code/webdev"
ARENA_DATASET = "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset"
ADVISORY_DATASET = "https://github.com/github/advisory-database"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
_UNSAFE_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
_UNSAFE_URL = re.compile(r"[\x00-\x20\x7f\\\ud800-\udfff\ufffe\uffff]")


def clean_text(value: str) -> str:
    return " ".join(_UNSAFE_TEXT.sub("", value).split())


def daily_title(digest: Digest) -> str:
    return f"☀️ {digest.day:%Y/%m/%d} 朝のテックニュース"


def safe_url(value: str) -> bool:
    if _UNSAFE_URL.search(value) or any(char.isspace() for char in value):
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
        )
    except ValueError:
        return False


def sections(digest: Digest) -> Iterator[tuple[str, str, tuple[Entry, ...]]]:
    for category, title in CATEGORIES:
        if category == "benchmark" and digest.benchmark:
            if digest.benchmark.rows:
                yield category, f"{title}｜LM Arena", ()
            continue

        entries = tuple(
            entry
            for entry in digest.entries
            if entry.category == category and safe_url(entry.url) and clean_text(entry.title)
        )
        if not entries:
            continue

        source_ids = {entry.source for entry in entries}
        names = dict.fromkeys(
            clean_text(digest.source_names.get(source, source)) for source in sorted(source_ids)
        )
        yield category, f"{title}｜{'・'.join(names)}", entries
