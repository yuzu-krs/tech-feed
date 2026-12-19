import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from email.message import Message
from io import BytesIO
from itertools import product
from pathlib import Path
from urllib.error import HTTPError
from xml.etree import ElementTree

import pytest

from src.formatters.common import daily_title, sections
from src.formatters.markdown import message_length, render_chunks, render_embeds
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
    assert all(message_length(chunk) <= 2000 for chunk in chunks)
    assert sum("AI News**\n**Zenn" in chunk for chunk in chunks) == 1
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


def test_discord_embeds_split_by_publisher_and_keep_links(monkeypatch):
    entries = tuple(
        Entry("news", source, f"記事 {index} " + "😀" * 600,
              f"https://example.com/{source}/{index}", f"item:{source}:{index}", NOW)
        for source in ("zenn", "qiita") for index in range(5)
    )
    digest = Digest(NOW.date(), NOW, entries, {"zenn": "Zenn", "qiita": "Qiita"}, _ranking())
    embeds = render_embeds(digest)
    assert embeds[0]["author"]["name"] == daily_title(digest)
    assert any("Qiita" in card["title"] for card in embeds)
    assert all(0 < message_length(card["description"]) <= 4096 for card in embeds)
    assert sum(card["description"].count("https://example.com/") for card in embeds) == 10
    assert any("🥇" in card["description"] and "🥉" in card["description"] for card in embeds)

    class Opener:
        def open(self, request, timeout):
            payload = json.loads(request.data)
            assert payload == {"embeds": [embeds[0]], "allowed_mentions": {"parse": []}}
            return BytesIO(b'{"id":"123456789"}')

    monkeypatch.setattr(discord, "_OPENER", Opener())
    assert discord.send("https://discord.com/api/webhooks/123456/test_token", embeds[0]) == "123456789"


def test_discord_unconfirmed_response_is_not_retried(monkeypatch):
    class Opener:
        def open(self, request, timeout):
            return BytesIO(b"{}")

    monkeypatch.setattr(discord, "_OPENER", Opener())
    with pytest.raises(discord.DiscordUncertain):
        discord.send("https://discord.com/api/webhooks/123456/test_token", "content")


def _vulnerability(number: int, overview: int = 40) -> Entry:
    return Entry(
        "security", "cve_list_v5", f"CVE-2026-{number:06d}", f"https://www.cve.org/CVERecord?id=CVE-2026-{number:06d}",
        f"security:CVE-2026-{number:06d}", NOW + timedelta(seconds=number), summary="あ" * overview,
        products=("Example Gateway",), cvss=98, cvss_version="3.1", cvss_source="Example CNA",
        cvss_vector="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
    )


def _ranking() -> Benchmark:
    return Benchmark(tuple(
        Leaderboard(category, tuple(RankedModel(n, f"Model {category} {n}") for n in range(1, 6)), NOW.date())
        for category in ("text", "webdev", "text_to_image")
    ))


def test_discord_names_the_day_once_and_fills_each_message_before_the_next_one_starts():
    news = tuple(
        Entry("news", "qiita", f"Qiitaの記事 {n} " + "題" * 150, f"https://qiita.com/a/items/{n}", f"n:{n}", NOW)
        for n in range(10)
    )
    digest = Digest(NOW.date(), NOW, (*news, *(_vulnerability(n) for n in range(20))),
                    {"qiita": "Qiita", "cve_list_v5": "CVE"}, _ranking())
    title = f"**☀️ {NOW:%Y/%m/%d} 朝のテックニュース**"
    headings = {f"**{section.heading}**" for section in sections(digest)}

    chunks = render_chunks(digest)

    assert chunks[0].startswith(f"{title}\n\n") and all(title not in chunk for chunk in chunks[1:])
    assert all(message_length(chunk) <= 2000 for chunk in chunks)
    joined = "\n".join(chunks)
    assert all(joined.count(heading) == 1 for heading in headings)
    benchmark, = (chunk for chunk in chunks if "AI Benchmark Daily" in chunk)
    for category in ("text", "webdev", "text_to_image"):
        name = category.replace("_", "\\_")
        for rank in range(1, 6):
            assert f"{rank}\\. Model {name} {rank}" in benchmark
    assert "CC BY 4.0" in benchmark
    assert joined.count("https://qiita.com/") == 10 and joined.count("CVERecord?id=") == 20
    assert joined.count("（CVSS [9.8](https://www.first.org/cvss/calculator/3.1#") == 20
    assert "Example CNA" not in joined


DOCKER_JA = "DependabotのセルフホステッドランナーにはDocker 23以降が必要になります"


def test_section_gap_survives_discord_message_boundary():
    heading = "**🚀 Release News｜GitHub Changelog**"
    item = f"・[{DOCKER_JA}](https://blog.github.com/changelog/1)"
    note = "タイトルの日本語訳はGemini APIによる機械翻訳です。"
    carried = False
    for width in range(1500, 1900, 7):  # an AI News article that leaves more or less of the first message free
        digest = Digest(NOW.date(), NOW, (
            Entry("news", "qiita", "題" * width, "https://qiita.com/a/items/0", "n:0", NOW),
            Entry("releases", "github_changelog", "Dependabot will require Docker",
                  "https://blog.github.com/changelog/1", "r:1", NOW, title_ja=DOCKER_JA),
        ), {"qiita": "Qiita", "github_changelog": "GitHub Changelog"})

        chunks = render_chunks(digest)

        assert 1 <= len(chunks) <= 2 and all(message_length(chunk) <= 2000 for chunk in chunks)
        last = chunks[-1].split("\n")
        if len(chunks) == 2:
            assert last == ["\u200b", heading, item]
            assert chunks[0].split("\n")[-1].startswith("・[")
            carried = True
        else:
            assert last[-3:] == ["", heading, item]
        assert note not in chunks[-1]
    assert carried


def test_discord_loses_no_line_however_full_a_message_gets():
    """Whatever the sizes, every line of every section reaches Discord once, in order, within the limit."""
    names = {"qiita": "Qiita", "cve_list_v5": "CVE", "cisa_kev": "CISA", "github_changelog": "GitHub Changelog"}
    for articles, width, count, overview in product((0, 5, 20), (20, 140, 300), (1, 7, 25), (10, 150)):
        entries = [Entry("news", "qiita", "題" * width, f"https://qiita.com/a/items/{n}", f"n:{n}", NOW)
                   for n in range(articles)]
        entries += [
            replace(_vulnerability(n, overview), summary_ja="脆弱性があります。",
                    aliases=(f"security:CVE-2026-{n:06d}:kev",))
            for n in range(count)
        ]
        entries += [Entry("releases", "github_changelog", "Dependabot will require Docker",
                          f"https://blog.github.com/changelog/{n}", f"r:{n}", NOW,
                          title_ja="Docker 23以降が必要になります") for n in range(articles % 4)]
        digest = Digest(NOW.date(), NOW, entries, names, _ranking())
        title = f"**{daily_title(digest)}**"
        headings = {f"**{section.heading}**" for section in sections(digest)}

        chunks = render_chunks(digest)

        assert chunks[0].startswith(title) and sum(title in chunk for chunk in chunks) == 1
        assert all(message_length(chunk) <= 2000 for chunk in chunks)
        assert all(len([line for line in chunk.split("\n") if line]) >= 2 for chunk in chunks)  # no heading alone
        # ...nor a heading left at the end of a message without the lines that follow it.
        assert all(chunk.split("\n")[-1] not in headings | {""} for chunk in chunks)
        joined = "\n".join(chunks)
        assert all(joined.count(heading) == 1 for heading in headings)
        article_links = [piece.url for section in sections(digest) for item in section.items
                         if not item.rows for piece in item.line if piece.url and "/cvss/calculator/" not in piece.url]
        positions = [joined.index(url + ")") for url in article_links]
        assert positions == sorted(positions)
        assert all(joined.count(url + ")") == 1 for url in article_links)
        assert sum(chunk.count("総合ランキング（") == 3 for chunk in chunks) == 1
        assert joined.count("FIRST.Org") == 1


def test_discord_keeps_each_large_ranking_together():
    boards = Benchmark(tuple(
        Leaderboard(category, tuple(RankedModel(n, "😀" * 110) for n in range(1, 6)), NOW.date())
        for category in ("text", "webdev", "text_to_image")
    ))
    chunks = render_chunks(Digest(NOW.date(), NOW, (), {}, boards))
    assert len(chunks) == 3
    assert all(message_length(chunk) <= 2000 and chunk.count("😀") == 550 for chunk in chunks)
    assert all(chunk.count("総合ランキング（") == 1 for chunk in chunks)
    assert all(all(f"\n{rank}\\. " in chunk for rank in range(1, 6)) for chunk in chunks)


def test_discord_keeps_the_title_when_an_article_url_exceeds_its_limit():
    entry = Entry("news", "zenn", "AI活用の手順", "https://zenn.dev/" + "a" * 2100, "n:long", NOW)
    chunk, = render_chunks(Digest(NOW.date(), NOW, (entry,), {"zenn": "Zenn"}))
    assert message_length(chunk) <= 2000
    assert "・AI活用の手順" in chunk
