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


@dataclass(frozen=True)
class Benchmark:
    rows: tuple[RankedModel, ...]
    published_on: date


@dataclass(frozen=True)
class Digest:
    day: date
    published_at: datetime
    entries: tuple[Entry, ...]
    source_names: dict[str, str]
    benchmark: Benchmark | None = None
