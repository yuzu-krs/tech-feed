"""JSON persistence for source cursors, prepared issues and delivery receipts."""

import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from src.models import Benchmark, Digest, Entry, Leaderboard, RankedModel


def new_state() -> dict:
    return {
        "version": 1,
        "sources": {},
        "seen": [],
        "digests": {},
        "discord": {},
        "rss": {},
        "model_announcements": [],
    }


def load(path: Path) -> dict:
    if not path.exists():
        return new_state()
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("version") != 1:
        raise ValueError("unsupported state version")
    return new_state() | value


def write_if_changed(path: Path, data: bytes) -> bool:
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return True


def save(path: Path, value: dict) -> bool:
    return write_if_changed(
        path, (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )


def entry_record(entry: Entry) -> dict:
    return asdict(entry) | {"published_at": entry.published_at.isoformat()}


def entry_from_record(value: dict) -> Entry:
    return Entry(**(value | {
        "published_at": datetime.fromisoformat(value["published_at"]),
        "aliases": tuple(value["aliases"]),
        "priority": tuple(value["priority"]),
        "products": tuple(value.get("products", ())),
    }))


def digest_record(digest: Digest) -> dict:
    benchmark = digest.benchmark
    return {
        "day": digest.day.isoformat(),
        "published_at": digest.published_at.isoformat(),
        "entries": [entry_record(entry) for entry in digest.entries],
        "source_names": digest.source_names,
        "benchmark": None if benchmark is None else {
            "leaderboards": [
                {
                    "category": board.category,
                    "rows": [asdict(row) for row in board.rows],
                    "published_on": board.published_on.isoformat(),
                }
                for board in benchmark.leaderboards
            ],
        },
    }


def digest_from_record(value: dict) -> Digest:
    benchmark = value.get("benchmark")
    return Digest(
        day=date.fromisoformat(value["day"]),
        published_at=datetime.fromisoformat(value["published_at"]),
        entries=tuple(entry_from_record(entry) for entry in value["entries"]),
        source_names=value["source_names"],
        benchmark=None if benchmark is None else _benchmark(benchmark),
    )


def _benchmark(saved: dict) -> Benchmark:
    boards = saved.get("leaderboards")
    if not boards:  # Issues prepared before the digest carried three rankings hold one WebDev ranking.
        boards = [{"category": "webdev", "rows": saved["rows"], "published_on": saved["published_on"]}]
    return Benchmark(tuple(
        Leaderboard(
            board["category"],
            tuple(RankedModel(**row) for row in board["rows"]),
            date.fromisoformat(board["published_on"]),
        )
        for board in boards
    ))
