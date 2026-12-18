"""Collect Arena's published rankings from its public dataset."""

from datetime import date, datetime
from math import isfinite

from src.http import HttpClient
from src.models import Benchmark, Leaderboard, RankedModel, Source

RANKINGS = ("coding", "text_to_image")


def collect(source: Source, client: HttpClient, now: datetime) -> Benchmark:
    """Require every ranking's official positions, each from one current data response."""
    rankings = source.options.get("configs") or list(RANKINGS)
    return Benchmark(tuple(_ranking(source, client, config) for config in rankings))


def _ranking(source: Source, client: HttpClient, config: str) -> Leaderboard:
    top_n = int(source.options.get("top_n", 10 if config == "coding" else 5))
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
        rating, votes = record.get("rating"), record.get("vote_count")
        if type(rating) not in (int, float) or not isfinite(rating):
            rating = None
        if type(votes) not in (int, float) or not isfinite(votes) or votes < 0 or votes != int(votes):
            votes = None
        rows[int(rank)] = RankedModel(
            rank=int(rank), name=name, rating=rating,
            vote_count=int(votes) if votes is not None else None,
        )
    if len(dates) != 1 or len(rows) != top_n:
        raise ValueError("Arena ranks do not form a single complete snapshot")
    return Leaderboard(
        category=config, rows=tuple(rows[rank] for rank in range(1, top_n + 1)), published_on=dates.pop()
    )
