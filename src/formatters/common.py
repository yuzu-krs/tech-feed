import re
from dataclasses import dataclass
from urllib.parse import quote, urljoin, urlsplit

from src.collectors.security import advisory, carries_advisory, concise, credits, cvss_matches
from src.models import Benchmark, Digest, Entry, Leaderboard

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
    "agent": ("Agent", "https://arena.ai/leaderboard/agent"),
    "coding": ("Coding", "https://arena.ai/leaderboard/chat/text/coding"),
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


def clean_piece(value: str) -> str:
    """Upstream text that stands beside other text in a line: as clean_text, with its edges kept."""
    return re.sub(r"\s+", " ", _UNSAFE_TEXT.sub("", value))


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


def ranking_name(category: str) -> str:
    return ARENA_RANKINGS.get(category, (category, ARENA_LEADERBOARD))[0]


def ranking_url(category: str) -> str:
    return ARENA_RANKINGS.get(category, ("", ARENA_LEADERBOARD))[1]


def ranking_title(board: Leaderboard) -> str:
    label = "ランキング" if board.category == "coding" else "総合ランキング"
    return f"{ranking_name(board.category)}{label}（{board.published_on:%Y/%m/%d}）"


def ranking_note(benchmark) -> str:
    """What the digest excerpts, for the credit line."""
    boards = benchmark.leaderboards
    names = "・".join(ranking_name(board.category) for board in boards)
    counts = {len(board.rows) for board in boards}
    if len(counts) != 1:
        return "・".join(f"{ranking_name(board.category)}上位{len(board.rows)}位" for board in boards) + "を抜粋"
    ranks = f"総合1〜{counts.pop()}位を抜粋"
    return names + ranks if len(boards) == 1 else f"{names}の{ranks}"


ADVISORY_LABEL = "GitHub Advisory"
KEV_LABEL = "CISA KEV 登録済み"
# How a line joins what stands after it, how a publisher opens an AI News link,
# and how a section's closing notes follow one another.
MARK_SEPARATOR = "、"
NOTE_SEPARATOR = "。"


def page_url(feed_url: str) -> str:
    """The human-readable page published beside the feed."""
    return urljoin(feed_url, "./")


def mentions(text: str, product: str) -> bool:
    """Whether an overview names an affected product.

    It does when the name appears as it is listed, or without a leading vendor
    name; a single shared word such as "kernel" does not count.
    """
    text = text.casefold()
    name = re.sub(r"\s*\((?:pip|npm|maven|rubygems)\)$", "", product.casefold())
    name = re.sub(r"^\S+\.(?:com|org|net)\s+|\s+extension for \S+$", "", name)
    words = name.split()
    for start in range(max(1, len(words) - 1)):
        # A product list can name related products together. The conjunction can be translated.
        parts = " ".join(words[start:]).split(" and ")
        pattern = r"(?:\s+and\s+|\s*(?:および|及び|と|、|・|＆|&)\s*)".join(map(re.escape, parts))
        if pattern and re.search(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", text):
            return True
    return False


@dataclass(frozen=True)
class Piece:
    """A stretch of text as every delivery shows it.

    It leads to url where it is a link. The page shows a piece with a mark
    (kev) as a pill; the other deliveries show its text as it is.
    """

    text: str
    url: str = ""
    mark: str = ""


Rich = tuple[Piece, ...]


@dataclass(frozen=True)
class Vulnerability:
    """A vulnerability with a linked score, identifier, overview, and record links."""

    identifier: str
    url: str
    overview: str = ""
    marks: tuple[Piece, ...] = ()
    score: Piece | None = None


def facts(entry: Entry) -> Vulnerability:
    """What the sources state about a vulnerability, as far as an issue shows it.

    The overview is the source's own concise statement, in Japanese when the
    source wrote it in Japanese or Gemini translated it. It names a product
    only when the source did. The marks are the records behind the
    vulnerability, and the score links to its full published vector when both are available.
    """
    state = advisory(entry)
    identifier = clean_text(state.identifier or entry.title)
    text, products = clean_text(state.summary_ja) or concise(clean_text(state.summary)), [
        clean_text(product) for product in state.products
    ]
    products = [product for product in products if product]
    if text and products and not any(mentions(text, product) for product in products):
        text = f"{products[0]} — {text}"
    overview = text or clean_text(entry.title)
    if overview == identifier:
        overview = ""
    marks = tuple(
        Piece(label, url, mark)
        for label, url, mark in ((KEV_LABEL, state.kev_url, "kev"), (ADVISORY_LABEL, state.advisory_url, ""))
        if state.identifier and url and url != entry.url and safe_url(url)
    )
    score = None
    if cvss_matches(state.cvss, state.cvss_vector):
        vector = state.cvss_vector
        if vector.startswith("CVSS:"):
            version = vector.split("/", 1)[0].removeprefix("CVSS:")
            calculator = f"https://www.first.org/cvss/calculator/{version}#{vector}"
        else:
            calculator = f"https://nvd.nist.gov/vuln-metrics/cvss/v2-calculator?vector={quote(vector, safe='')}"
        score = Piece(f"{state.cvss / 10:.1f}", calculator)
    url = state.record if state.identifier and safe_url(state.record) else entry.url
    return Vulnerability(identifier, url, overview, tuple(marks), score)


@dataclass(frozen=True)
class Item:
    """One thing a section lists.

    `line` is the entry itself and `marks` what stands after it in brackets.
    A ranking's line is its title, and `rows` follow it: the rank as it is
    written and the model's name.
    """

    line: Rich
    marks: tuple[Piece, ...] = ()
    rows: tuple[tuple[str, str], ...] = ()
    publisher: str = ""


@dataclass(frozen=True)
class Section:
    """One category of an issue, as every delivery shows it.

    The heading names the category and where its entries come from. The notes
    close the section: the credit its sources ask for, and what Gemini translated.
    """

    category: str
    heading: str
    items: tuple[Item, ...]
    notes: tuple[Rich, ...] = ()


def _listed(entry: Entry, digest: Digest) -> Item:
    publisher = digest.source_names.get(entry.source, entry.source) if entry.category == "news" else ""
    title = entry.title_ja if entry.category == "releases" and entry.title_ja else entry.title
    return Item((Piece(title, entry.url),), publisher=clean_text(publisher))


def _vulnerability(entry: Entry) -> Item:
    """A vulnerability as "CVE ID (CVSS score)：overview", with records in brackets after it."""
    item = facts(entry)
    overview = item.overview
    if overview and not re.search(r"[ぁ-ヿ㐀-鿿]", overview):
        product = clean_text(entry.products[0]) if entry.products else ""
        overview = (f"{product}の脆弱性。" if product else "") + "詳細はリンク先をご確認ください。"
    if not overview and not item.marks and not item.score and not entry.key.startswith("security:CVE-"):
        return Item((Piece(clean_text(entry.title), entry.url),))
    rating = (Piece("（CVSS "), item.score, Piece("）")) if item.score else (Piece("（CVSS 未取得）"),)
    line = (Piece(item.identifier, item.url), *rating, *((Piece(f"：{overview}"),) if overview else ()))
    return Item(line, item.marks)


def _ranking(board: Leaderboard) -> Item:
    rows = []
    for model in sorted(board.rows, key=lambda model: model.rank):
        parts = [clean_text(model.name)]
        if board.category == "agent":
            if model.agent_score is not None:
                parts.append(f"評価スコア {model.agent_score:+.3f}")
            if model.cost_per_task is not None:
                parts.append(f"1タスク費用 ${model.cost_per_task:.2f}")
            if model.session_count is not None:
                parts.append(f"評価セッション数 {model.session_count:,}")
        elif board.category == "coding":
            if model.rating is not None:
                parts.append(f"{model.rating:.0f}点")
            if model.vote_count is not None:
                parts.append(f"{model.vote_count:,}票")
        rows.append((f"{model.rank}.", "｜".join(parts)))
    return Item((Piece(ranking_title(board), ranking_url(board.category)),), rows=tuple(rows))


def _credit(entries: tuple[Entry, ...]) -> Rich:
    """The databases a Security News section draws on, each with the notice its licence asks for."""
    pieces: list[Piece] = [Piece("出典 ")]
    for position, (name, url, notice, notice_url) in enumerate(credits(entries)):
        if position:
            pieces.append(Piece("・"))
        pieces.append(Piece(name, url))
        if name == "GitHub Advisory Database" and any(e.summary_ja and carries_advisory(e) for e in entries):
            notice += "・日本語訳"
        if notice and notice_url:
            pieces += [Piece("（"), Piece(notice, notice_url), Piece("）")]
        elif notice:
            pieces.append(Piece(f"（{notice}）"))
    return tuple(pieces) if len(pieces) > 1 else ()


def _notes(category: str, entries: tuple[Entry, ...], benchmark: Benchmark | None = None) -> tuple[Rich, ...]:
    """What closes a section: the credit its sources ask for, including modification notices."""
    if category == "benchmark":
        credit = (Piece("出典 "), Piece("Arena Team, Arena Leaderboard Dataset", ARENA_DATASET), Piece("（"),
                  Piece("CC BY 4.0", CC_BY), Piece(f"、{clean_text(ranking_note(benchmark))}）"))
        if any(board.category == "agent" for board in benchmark.leaderboards):
            return (credit, (Piece(
                "評価スコア（IPS）は平均的なモデルと比較した評価値で、高いほど良い評価です。"
                "1タスク費用は中央値（米ドル）、評価セッション数は評価対象となった利用セッションの数です。"
            ),))
        return (credit,)
    if category == "security" and (credit := _credit(entries)):
        return (credit,)
    return ()


def sections(digest: Digest) -> tuple[Section, ...]:
    """What an issue shows, section by section, for every delivery.

    RSS, the page and Discord render these sections and nothing else, so a
    change here reaches every reader the same way.
    """
    shown = []
    for category, title in CATEGORIES:
        if category == "benchmark" and digest.benchmark:
            if digest.benchmark.leaderboards:
                shown.append(Section(
                    category, f"{title}｜LM Arena",
                    tuple(_ranking(board) for board in digest.benchmark.leaderboards),
                    _notes(category, (), digest.benchmark),
                ))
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
            heading = title
        else:
            sources = sorted({entry.source for entry in entries})
            names = dict.fromkeys(clean_text(digest.source_names.get(source, source)) for source in sources)
            heading = f"{title}｜{'・'.join(names)}"
        items = tuple(_vulnerability(entry) if category == "security" else _listed(entry, digest) for entry in entries)
        shown.append(Section(category, heading, items, _notes(category, entries)))
    return tuple(shown)


PUBLISHERS = ("Zenn", "Qiita", "GIGAZINE")


def _publisher(digest: Digest, source: str) -> tuple[int, str]:
    """Where an AI News source is listed: Zenn, Qiita, GIGAZINE, then any other by name."""
    name = digest.source_names.get(source, source)
    return (PUBLISHERS.index(name) if name in PUBLISHERS else len(PUBLISHERS)), name
