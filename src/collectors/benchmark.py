"""Collect the published overall ranking from Arena's public dataset."""

from datetime import date, datetime

from src.http import HttpClient
from src.models import Benchmark, RankedModel, Source


def collect(source: Source, client: HttpClient, now: datetime) -> Benchmark:
    """Require all ten official positions from one current data response."""
    top_n = int(source.options.get("top_n", 10))
    query = {
        "dataset": "lmarena-ai/leaderboard-dataset",
        "config": source.options.get("config", "webdev"),
        "split": source.options.get("split", "latest"),
        "where": f'''"category"='overall' AND "rank">=1 AND "rank"<={top_n}''',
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
        if not isinstance(record, dict) or record.get("category") != "overall":
            raise ValueError("invalid Arena overall ranking row")
        rank = record.get("rank")
        name = record.get("model_name")
        published = record.get("leaderboard_publish_date")
        if (
            type(rank) is not int
            or not 1 <= rank <= top_n
            or rank in rows
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(published, str)
        ):
            raise ValueError("invalid Arena model, date or rank")
        dates.add(date.fromisoformat(published))
        rows[rank] = RankedModel(rank=rank, name=name)
    if len(dates) != 1 or len(rows) != top_n:
        raise ValueError("Arena ranks do not form a single complete snapshot")
    return Benchmark(rows=tuple(rows[rank] for rank in range(1, top_n + 1)),
                     published_on=dates.pop())
