import re
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from src.collectors.security import advisory, concise
from src.models import Advisory, Digest, Entry, Leaderboard

CATEGORIES = (
    ("news", "🤖 AI News"),
    ("models", "🆕 New AI Models"),
    ("benchmark", "📊 AI Benchmark Daily"),
    ("security", "🔐 Security News"),
    ("releases", "🚀 Release News"),
)
ARENA_LEADERBOARD = "https://arena.ai/leaderboard"
# Where Arena publishes each overall ranking, and how the digest names it.
ARENA_RANKINGS = {
    "text": ("Text", "https://arena.ai/leaderboard/chat/text"),
    "webdev": ("WebDev", "https://arena.ai/leaderboard/code/webdev"),
    "text_to_image": ("Text-to-Image", "https://arena.ai/leaderboard/image/text-to-image"),
}
ARENA_DATASET = "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset"
ADVISORY_DATASET = "https://github.com/github/advisory-database"
FEED_TITLE = "tech-feed"
FEED_DESCRIPTION = "朝のテックニュース"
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


def item_text(entry: Entry, digest: Digest) -> str:
    """The text of an entry's link.

    AI News names the publisher first; titles stay as published. A release
    whose English title Gemini translated reads in Japanese.
    """
    if entry.category == "news":
        return f"{digest.source_names.get(entry.source, entry.source)}: {entry.title}"
    if entry.category == "releases" and entry.title_ja:
        return entry.title_ja
    return entry.title


def ranking_name(category: str) -> str:
    return ARENA_RANKINGS.get(category, (category, ARENA_LEADERBOARD))[0]


def ranking_url(category: str) -> str:
    return ARENA_RANKINGS.get(category, ("", ARENA_LEADERBOARD))[1]


def ranking_title(board: Leaderboard) -> str:
    return f"{ranking_name(board.category)}総合ランキング（{board.published_on:%Y/%m/%d}）"


def ranking_note(benchmark) -> str:
    """What the digest excerpts, for the credit line."""
    boards = benchmark.leaderboards
    names = "・".join(ranking_name(board.category) for board in boards)
    counts = {len(board.rows) for board in boards}
    if len(counts) != 1:
        return f"{names}の総合上位を抜粋"
    ranks = f"総合1〜{counts.pop()}位を抜粋"
    return names + ranks if len(boards) == 1 else f"{names}の{ranks}"


ADVISORY_LABEL = "GitHub Advisory"
KEV_LABEL = "CISA KEV 登録済み"
SEVERITY_LABELS = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}


def page_url(feed_url: str) -> str:
    """The human-readable page published beside the feed."""
    return urljoin(feed_url, "./")


def severity(facts) -> str:
    """The qualitative rating for the assessment's own CVSS version; v2 has no Critical."""
    if not facts.cvss:
        return ""
    if facts.cvss >= 70:
        return "critical" if facts.cvss >= 90 and facts.cvss_version != "2.0" else "high"
    return "medium" if facts.cvss >= 40 else "low"


def rating(facts) -> tuple[str, str]:
    """The score with its label, and the version and provider it was published under."""
    label = f"CVSS {facts.cvss / 10:.1f} {SEVERITY_LABELS[severity(facts)]}" if facts.cvss else ""
    detail = "・".join(filter(None, (
        f"v{facts.cvss_version}" if facts.cvss_version else "", clean_text(facts.cvss_source),
    )))
    return label, detail


def references(entry: Entry, facts: Advisory) -> tuple[tuple[str, str, str], ...]:
    """Kind, text and URL of the records behind a vulnerability, other than its CVE record."""
    return tuple(
        (kind, text, url)
        for kind, text, url in (
            ("advisory", ADVISORY_LABEL, facts.advisory_url),
            ("kev", KEV_LABEL, facts.kev_url),
        )
        if url and url != entry.url and safe_url(url)
    )


@dataclass(frozen=True)
class Fact:
    """One statement about a vulnerability: plain text, or a link when url is set."""

    kind: str
    text: str
    url: str = ""
    detail: str = ""
    vector: str = ""
    level: str = ""


@dataclass(frozen=True)
class Vulnerability:
    """How a vulnerability reads: "CVE ID：overview", and the facts that do not fit in that line."""

    identifier: str
    url: str
    overview: str = ""
    stated: tuple[Fact, ...] = ()


def mentions(text: str, product: str) -> bool:
    """Whether an overview names an affected product.

    It does when the name appears as it is listed, or without a leading vendor
    name; a single shared word such as "kernel" does not count.
    """
    words, text = product.casefold().split(), text.casefold()
    return any(" ".join(words[start:]) in text for start in range(len(words) - 1)) or (
        product.casefold() in text
    )


TRANSLATION_NOTE = "概要の日本語訳はGemini APIによる機械翻訳です。"
TITLE_TRANSLATION_NOTE = "タイトルの日本語訳はGemini APIによる機械翻訳です。"


def translation_note(category: str, entries) -> str:
    """What a section states at its end when Gemini translated any of its English text.

    Nothing is stated for a section where every entry stayed in English, and
    for a category Gemini does not translate.
    """
    if category == "security" and any(entry.summary_ja for entry in entries):
        return TRANSLATION_NOTE
    if category == "releases" and any(entry.title_ja for entry in entries):
        return TITLE_TRANSLATION_NOTE
    return ""


def facts(entry: Entry) -> Vulnerability:
    """What the sources state about a vulnerability.

    The overview is the source's own concise statement, in Japanese when the
    source wrote it in Japanese or Gemini translated it. It names a product
    only when the source did; a statement is present only when a source
    provided it.
    """
    state = advisory(entry)
    identifier = clean_text(state.identifier or entry.title)
    text, products = concise(clean_text(state.summary_ja or state.summary)), [
        clean_text(product) for product in state.products
    ]
    products = [product for product in products if product]
    if text and products and not any(mentions(text, product) for product in products):
        text = f"{products[0]} — {text}"
    overview = text or clean_text(entry.title)
    if overview == identifier:
        overview = ""
    label, detail = rating(state)
    stated = (
        Fact("products", "、".join(
            product for product in products if not mentions(overview, product)
        )) if products else None,
        Fact("rating", label, detail=detail, vector=clean_text(state.cvss_vector),
             level=severity(state)) if label else None,
        *(Fact(kind, clean_text(name), url) for kind, name, url in references(entry, state)),
    )
    url = state.record if state.identifier and safe_url(state.record) else entry.url
    return Vulnerability(identifier, url, overview, tuple(fact for fact in stated if fact and fact.text))


def sections(digest: Digest) -> Iterator[tuple[str, str, tuple[Entry, ...]]]:
    for category, title in CATEGORIES:
        if category == "benchmark" and digest.benchmark:
            if digest.benchmark.leaderboards:
                yield category, f"{title}｜LM Arena", ()
            continue

        entries = tuple(
            entry
            for entry in digest.entries
            if entry.category == category and safe_url(entry.url) and clean_text(entry.title)
        )
        if not entries:
            continue

        if category == "news":
            # Zenn, Qiita, GIGAZINE; newest first within each publisher.
            newest_first = sorted(entries, key=lambda entry: (entry.published_at, entry.key), reverse=True)
            entries = tuple(sorted(newest_first, key=lambda entry: _publisher(digest, entry.source)[0]))
            sources = sorted({entry.source for entry in entries}, key=lambda source: _publisher(digest, source))
        else:
            sources = sorted({entry.source for entry in entries})
        names = dict.fromkeys(clean_text(digest.source_names.get(source, source)) for source in sources)
        yield category, f"{title}｜{'・'.join(names)}", entries


PUBLISHERS = ("Zenn", "Qiita", "GIGAZINE")


def _publisher(digest: Digest, source: str) -> tuple[int, str]:
    """Where an AI News source is listed: Zenn, Qiita, GIGAZINE, then any other by name."""
    name = digest.source_names.get(source, source)
    return (PUBLISHERS.index(name) if name in PUBLISHERS else len(PUBLISHERS)), name
