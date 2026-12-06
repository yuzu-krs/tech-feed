import json
from datetime import datetime
from email.message import Message
from email.utils import format_datetime

import pytest

from src.collectors import ai_models, benchmark, news, security
from src.http import Response
from src.models import UTC, Source

NOW = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)


class Client:
    def __init__(self, data):
        self.data = data
        self.calls = []

    def get(self, url, *, params=None, **kwargs):
        self.calls.append((url, params))
        headers = Message()
        payload = self.data if isinstance(self.data, bytes) else json.dumps(self.data).encode()
        headers["Content-Type"] = "application/xml" if isinstance(self.data, bytes) else "application/json"
        return Response(payload, headers, url, 200)


def _feed(*items: tuple[str, str, str]) -> bytes:
    published = format_datetime(NOW)
    nodes = "".join(
        f"<item><title>{title}</title><link>{url}</link><pubDate>{published}</pubDate>"
        f"<dc:subject>{subject}</dc:subject><description>Excluded text</description></item>"
        for title, url, subject in items
    )
    return (
        '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<channel><title>Test</title>" + nodes + "</channel></rss>"
    ).encode()


def test_zenn_accepts_public_article_paths_only():
    source = Source("zenn_1", "Zenn", "news", "zenn", "https://zenn.dev/topics/ai/feed")
    client = Client(_feed(("記事", "https://zenn.dev/a/articles/1", ""),
                          ("本", "https://zenn.dev/a/books/1", "")))
    assert [entry.title for entry in news.collect(source, client, {}, NOW).entries] == ["記事"]


def test_gigazine_matches_whole_ai_classification_only():
    source = Source("gigazine", "GIGAZINE", "news", "gigazine", "https://gigazine.net/news/rss_2.0/")
    client = Client(_feed(("AI headline", "https://gigazine.net/news/a/", "教育, AI,"),
                          ("Excluded", "https://gigazine.net/news/b/", "RAIL")))
    assert [entry.title for entry in news.collect(source, client, {}, NOW).entries] == ["AI headline"]


def test_qiita_filters_returned_tags_and_tracking():
    rows = [
        dict(id=str(index), title="記事", url=f"https://qiita.com/a/items/{index}?utm_source=x",
             created_at=NOW.isoformat(), tags=[{"name": tag}])
        for index, tag in enumerate(("生成AI", "RAIL"))
    ]
    client = Client(rows)
    source = Source("qiita", "Qiita", "news", "qiita", "https://qiita.com/api/v2/items",
                    {"tags": ["AI", "生成AI"]})
    entries = news.collect(source, client, {}, NOW).entries
    assert len(entries) == 1
    assert entries[0].url == "https://qiita.com/a/items/0"
    assert "tag:AI,生成AI" in client.calls[0][1]["query"]


def test_model_feed_baseline_release_and_non_model_feature():
    source = Source("anthropic", "Anthropic", "models", "anthropic_models", "https://example.com/rss",
                    {"provider": "anthropic"})
    rows = _feed(
        ("Introducing Claude Opus 5.5", "https://platform.claude.com/docs#opus", ""),
        ("New tools for Claude Haiku 5.2", "https://platform.claude.com/docs#tools", ""),
    )
    initial = ai_models.collect(source, Client(rows), {}, NOW)
    assert initial.entries == []
    assert {entry.title for entry in initial.observed} == {"Claude Opus 5.5"}
    changed = ai_models.collect(
        source,
        Client(_feed(("Claude Sonnet 5.5 is now available", "https://platform.claude.com/docs#new", ""))),
        initial.state,
        NOW,
    )
    assert [entry.key for entry in changed.entries] == ["model:anthropic:claude-sonnet-5-5"]
    assert changed.entries[0].url.endswith("#new")


def test_hugging_face_exact_org_and_quantized_model_exclusion():
    source = Source("hf_qwen", "Qwen", "models", "hf_models", "https://huggingface.co/api/models",
                    {"provider": "qwen", "author": "Qwen"})
    records = [{"id": identifier, "createdAt": NOW.isoformat(), "tags": tags}
               for identifier, tags in [
                   ("Qwen/Qwen4-Base", []), ("Other/Qwen4", []),
                   ("Qwen/Qwen4-Base-FP8", []), ("Qwen/Qwen4-Base-Other", ["base_model:quantized:Qwen/Qwen4-Base"]),
               ]]
    initial = ai_models.collect(source, Client(records), {}, NOW)
    assert initial.entries == []
    assert initial.state["known_keys"] == ["model:qwen:qwen4-base"]


def test_single_openai_announcement_can_identify_two_models():
    source = Source("openai", "OpenAI", "models", "openai_models", "https://openai.com/news/rss.xml",
                    {"provider": "openai"})
    rows = _feed(("Introducing GPT‑6.2 Astra and Sol", "https://openai.com/index/gpt-6-2", ""))
    names = ai_models.collect(source, Client(rows), {"initialized": True}, NOW).entries
    assert {entry.title for entry in names} == {"GPT-6.2 Astra", "GPT-6.2 Sol"}
    assert len({entry.url for entry in names}) == 1


def _arena_payload():
    return {"partial": False, "num_rows_total": 10, "rows": [
        {"row": {"rank": rank, "model_name": f"Model {rank} (xHigh)", "category": "overall",
                 "leaderboard_publish_date": "2026-12-04"}}
        for rank in reversed(range(1, 11))
    ]}


def test_arena_uses_official_webdev_overall_rank_and_name():
    source = Source("arena", "LM Arena", "benchmark", "arena_webdev", "https://example.com/filter")
    client = Client(_arena_payload())
    result = benchmark.collect(source, client, NOW)
    assert [row.rank for row in result.rows] == list(range(1, 11))
    assert result.rows[0].name == "Model 1 (xHigh)"
    params = client.calls[0][1]
    assert (params["config"], params["split"], params["length"]) == ("webdev", "latest", 10)
    assert "overall" in params["where"]


@pytest.mark.parametrize("bad_input", ["empty", "partial", "dup", "date"])
def test_arena_rejects_incomplete_or_inconsistent_data(bad_input):
    source = Source("arena", "LM Arena", "benchmark", "arena_webdev", "https://example.com/filter")
    payload = _arena_payload()
    if bad_input == "empty":
        payload["rows"].pop()
    elif bad_input == "partial":
        payload["partial"] = True
    elif bad_input == "dup":
        payload["rows"][0]["row"]["rank"] = 1
    else:
        payload["rows"][0]["row"]["leaderboard_publish_date"] = "2026-12-05"
    with pytest.raises(ValueError):
        benchmark.collect(source, Client(payload), NOW)


def test_kev_baseline_and_new_customer_notification():
    source = Source("cisa_kev", "CISA", "security", "cisa_kev", "https://example.com/feed")
    catalog = {"vulnerabilities": [
        {"cveID": "CVE-2026-0001", "vulnerabilityName": "First item", "dateAdded": "2026-12-05"},
    ]}
    initial = security.collect(source, Client(catalog), {}, NOW, {})
    assert initial.entries == []
    catalog["vulnerabilities"].append(
        {"cveID": "CVE-2026-0002", "vulnerabilityName": "Second item", "dateAdded": "2026-12-06"}
    )
    subsequent = security.collect(source, Client(catalog), initial.state, NOW, {})
    assert len(subsequent.entries) == 1
    assert "security:CVE-2026-0002:kev" in subsequent.entries[0].aliases
