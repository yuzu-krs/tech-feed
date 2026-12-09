import json
from datetime import date, datetime
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from xml.etree import ElementTree

import pytest

from src.formatters.markdown import message_length, render_chunks
from src.models import UTC, Benchmark, Digest, Entry, Leaderboard, RankedModel
from src.publishers import discord, rss

ROOT = Path(__file__).resolve().parents[1]

NOW = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)


def test_rss_and_discord_render_same_rankings_and_safe_links():
    ranking = Benchmark((Leaderboard(
        "webdev", tuple(RankedModel(n, f"Official {n} (xHigh)") for n in range(1, 6)), date(2026, 12, 4)
    ),))
    entry = Entry("news", "zenn", "試験 & <tag> [リンク]", "https://zenn.dev/a/articles/a?x=1&y=2",
                  "test:news", NOW)
    unsafe = Entry("news", "zenn", "bad url", "javascript:alert(1)", "test:unsafe", NOW)
    digest = Digest(NOW.date(), NOW, (entry, unsafe), {"zenn": "Zenn"}, ranking)
    raw = rss.render(digest, "https://example.com/feed.xml")
    assert raw == rss.render(digest, "https://example.com/feed.xml")
    item = ElementTree.fromstring(raw).find("./channel/item")
    html = item.findtext("description")
    markdown = "\n".join(render_chunks(digest))
    assert item.findtext("guid") == "urn:tech-feed:daily:2026-12-06"
    assert item.find("guid").get("isPermaLink") == "false"
    assert "試験 &amp; &lt;tag&gt;" in html
    assert all(f"Official {n} (xHigh)" in html for n in range(1, 6))
    assert all(f"Official {n} \\(xHigh\\)" in markdown for n in range(1, 6))
    assert "https://arena.ai/leaderboard/code/webdev" in html and "CC BY 4.0" in markdown
    assert "javascript:" not in html and "javascript:" not in markdown


def test_discord_splits_whole_lines_and_counts_utf16():
    entries = tuple(
        Entry("news", "zenn", f"記事 {index} " + "😀" * 450,
              f"https://zenn.dev/a/articles/{index}", f"item:{index}", NOW)
        for index in range(4)
    )
    chunks = render_chunks(Digest(NOW.date(), NOW, entries, {"zenn": "Zenn"}))
    assert len(chunks) > 1
    assert all(message_length(chunk) <= 2000 and "AI News｜Zenn" in chunk for chunk in chunks)
    assert sum(chunk.count("https://zenn.dev/") for chunk in chunks) == 4


def test_discord_retries_429_and_confirms_message(monkeypatch):
    valid_webhook = "https://discord.com/api/webhooks/123456/test_token"
    requests = []
    waits = []

    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            if len(requests) == 1:
                message = Message()
                message["Retry-After"] = "0.5"
                raise HTTPError(request.full_url, 429, "rate", message, BytesIO(b"{}"))
            return BytesIO(b'{"id":"123456789"}')

    monkeypatch.setattr(discord, "_OPENER", Opener())
    monkeypatch.setattr(discord, "sleep", waits.append)
    # Pasted with surrounding whitespace, the address is still the one Discord gave.
    assert discord.send(f" {valid_webhook}\n", "@everyone") == "123456789"
    assert waits == [0.5]
    assert requests[-1].full_url.endswith("?wait=true")
    assert json.loads(requests[-1].data)["allowed_mentions"] == {"parse": []}
    assert json.loads(requests[-1].data)["flags"] == 4


def test_discord_unconfirmed_response_is_not_retried(monkeypatch):
    class Opener:
        def open(self, request, timeout):
            return BytesIO(b"{}")

    monkeypatch.setattr(discord, "_OPENER", Opener())
    with pytest.raises(discord.DiscordUncertain):
        discord.send("https://discord.com/api/webhooks/123456/test_token", "content")
