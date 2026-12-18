"""Records shared by collectors, the daily workflow and both delivery formats."""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

UTC = timezone.utc
CATEGORIES = ("news", "models", "benchmark", "security", "releases")


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    category: str
    kind: str
    url: str
    options: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Entry:
    category: str
    source: str
    title: str
    url: str
    key: str
    published_at: datetime
    aliases: tuple[str, ...] = ()
    priority: tuple[int, ...] = ()
    # Advisory details for security entries: affected products, an upstream
    # overview, and the CVSS base score multiplied by ten (0 and no vector when unknown).
    summary: str = ""
    # The overview in Japanese: empty for an upstream overview that is already
    # Japanese or when Gemini could not translate the English one.
    summary_ja: str = ""
    # The title in Japanese for a Release News entry written in English: empty
    # when Gemini could not translate it, and the issue shows the English title.
    title_ja: str = ""
    products: tuple[str, ...] = ()
    cvss: int = 0
    # How that score was rated: the CVSS version, the provider that published it and its vector.
    cvss_version: str = ""
    cvss_source: str = ""
    cvss_vector: str = ""


@dataclass(frozen=True)
class Advisory:
    """What the sources state about a vulnerability; an empty field means "not provided"."""

    products: tuple[str, ...] = ()
    summary: str = ""
    summary_ja: str = ""
    cvss: int = 0
    cvss_version: str = ""
    cvss_source: str = ""
    cvss_vector: str = ""
    kev: bool = False
    identifier: str = ""
    record: str = ""
    kev_url: str = ""
    advisory_url: str = ""


@dataclass(frozen=True)
class Collection:
    entries: list[Entry]
    state: dict
    complete: bool = True
    observed: list[Entry] = field(default_factory=list)


@dataclass(frozen=True)
class RankedModel:
    rank: int
    name: str
    rating: float | None = None
    vote_count: int | None = None
    agent_score: float | None = None
    cost_per_task: float | None = None
    session_count: int | None = None


@dataclass(frozen=True)
class Leaderboard:
    """One of Arena's overall rankings: its name in the dataset, its models and when Arena published them."""

    category: str
    rows: tuple[RankedModel, ...]
    published_on: date


@dataclass(frozen=True)
class Benchmark:
    leaderboards: tuple[Leaderboard, ...]


@dataclass(frozen=True)
class Digest:
    day: date
    published_at: datetime
    entries: tuple[Entry, ...]
    source_names: dict[str, str]
    benchmark: Benchmark | None = None
