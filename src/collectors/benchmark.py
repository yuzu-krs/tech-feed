"""Collect Arena's published rankings from its public dataset."""

from datetime import date, datetime
from math import isfinite

from src.http import HttpClient
from src.models import Benchmark, Leaderboard, RankedModel, Source

RANKINGS = ("agent", "text_to_image")


def collect(source: Source, client: HttpClient, now: datetime) -> Benchmark:
    """Require every ranking's official positions, each from one current data response."""
    rankings = source.options.get("configs") or list(RANKINGS)
    return Benchmark(tuple(_ranking(source, client, config) for config in rankings))


def _ranking(source: Source, client: HttpClient, config: str) -> Leaderboard:
    default_top_n = {"agent": 15, "coding": 10}.get(config, 5)
    top_n = int(source.options.get("top_n", default_top_n))
    dataset_config, category = ("text", "coding") if config == "coding" else (config, "overall")
    query = {
        "dataset": "lmarena-ai/leaderboard-dataset",
        "config": dataset_config,
        "split": source.options.get("split", "latest"),
        "where": f'''"category"='{category}' AND "rank">=1 AND "rank"<={top_n}''',
        "orderby": '"rank"',
        "length": top_n,
        "offset": 0,
    }
    page = client.get(source.url, params=query).json()
    if (
        not isinstance(page, dict)
        or page.get("partial") is not False
        or page.get("num_rows_total") != top_n
        or not isinstance(page.get("rows"), list)
        or len(page["rows"]) != top_n
    ):
        raise ValueError("incomplete Arena ranking response")

    rows = {}
    dates = set()
    for item in page["rows"]:
        record = item.get("row") if isinstance(item, dict) else None
        if not isinstance(record, dict) or record.get("category") != category:
            raise ValueError("invalid Arena overall ranking row")
        rank = record.get("rank")
        name = record.get("model_name")
        published = record.get("leaderboard_publish_date")
        # The dataset numbers some rankings' ranks as floats.
        if (
            type(rank) not in (int, float)
            or not 1 <= rank <= top_n
            or rank != int(rank)
            or int(rank) in rows
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(published, str)
        ):
            raise ValueError("invalid Arena model, date or rank")
        dates.add(date.fromisoformat(published))
        cost = _number(record.get("cost_per_task_p50"))
        rows[int(rank)] = RankedModel(
            rank=int(rank), name=name,
            rating=_number(record.get("rating")),
            vote_count=_count(record.get("vote_count")),
            agent_score=_number(record.get("score")) if config == "agent" else None,
            cost_per_task=cost if cost is not None and cost >= 0 else None,
            session_count=_count(record.get("session_count")),
        )
    if len(dates) != 1 or len(rows) != top_n:
        raise ValueError("Arena ranks do not form a single complete snapshot")
    return Leaderboard(
        category=config, rows=tuple(rows[rank] for rank in range(1, top_n + 1)), published_on=dates.pop()
    )


def _number(value: object) -> float | None:
    return float(value) if type(value) in (int, float) and isfinite(value) else None


def _count(value: object) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number >= 0 and number.is_integer() else None
