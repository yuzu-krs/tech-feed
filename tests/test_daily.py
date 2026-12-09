import argparse
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from shutil import copy
from xml.etree import ElementTree

from src import main as main_module
from src import state
from src.config import Config, load_config
from src.http import HttpError
from src.main import (
    PUBLISHED_FILES,
    ROOT,
    _choose,
    _fingerprint,
    _prune,
    deliver_discord,
    prepare_issue,
    republish,
)
from src.models import UTC, Benchmark, Digest, Entry, Leaderboard, RankedModel, Source
from src.publishers import discord, rss

NOW = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)


def _entry(index: int, category: str = "news", title: str = "記事", aliases=()) -> Entry:
    return Entry(
        category, "qiita", title, f"https://example.com/item/{index}",
        f"item:{index}", NOW + timedelta(seconds=index), aliases,
    )


def test_news_scope_is_limited_to_three_publishers():
    config = load_config(ROOT / "config")
    news_sources = [value for value in config.sources if value.category == "news"]
    assert {value.name for value in news_sources} == {"Zenn", "Qiita", "GIGAZINE"}
    assert len([value for value in news_sources if value.kind == "zenn"]) == 8
    assert config.settings["max_items"]["news"] == 12


def test_release_news_comes_from_the_github_changelog_alone(tmp_path: Path):
    config = load_config(ROOT / "config")
    assert [(value.name, value.kind) for value in config.sources if value.category == "releases"] == [
        ("GitHub Changelog", "rss"),
    ]
    # The watched repositories stay listed, so switching GitHub Releases back on restores them.
    for name in ("sources.yml", "settings.yml", "watchlist.yml"):
        copy(ROOT / "config" / name, tmp_path / name)
    sources = tmp_path / "sources.yml"
    sources.write_text(
        sources.read_text(encoding="utf-8").replace("github_releases:\n  enabled: false", "github_releases:\n  enabled: true"),
        encoding="utf-8",
    )
    enabled = load_config(tmp_path)
    assert {value.options["repo"] for value in enabled.sources if value.kind == "github_release"} == set(
        enabled.watchlist["github_repositories"]
    )


def test_model_precedence_and_limit_do_not_carry_over():
    config = load_config(ROOT / "config")
    run = state.new_state()
    entries = [_entry(index) for index in range(1, 20)]
    model = Entry(
        "models", "openai_news_models", "GPT-5.2", "https://openai.com/index/gpt-5-2",
        "model:openai:gpt-5-2", NOW,
    )
    release_coverage = _entry(21, title="GPT-5.2 が正式公開")
    tutorial = _entry(20, title="GPT-5.2 の使い方")
    candidates = {
        "news": [*entries, entries[2], release_coverage, tutorial],
        "models": [model],
    }
    chosen = _choose(config, run, candidates, set(), [], NOW)
    assert model in chosen and tutorial in chosen and release_coverage not in chosen
    assert len([value for value in chosen if value.category == "news"]) == 12
    assert _choose(config, run, candidates, set(), [], NOW + timedelta(days=1)) == ()


def test_security_event_can_renotify_but_is_not_repeated():
    config = load_config(ROOT / "config")
    run = state.new_state()
    base = "security:CVE-2025-0001"
    plain = Entry("security", "cve_list_v5", "CVE-2025-0001", "https://example.com/cve",
                  base, NOW, priority=(0, 0, 0, 1, 0, 60, 1))
    kev = Entry("security", "cisa_kev", "Official entry", "https://example.com/kev",
                base, NOW, (f"{base}:kev", f"{base}:active"), (1, 1, 0, 1, 0, 60, 3))
    assert _choose(config, run, {"security": [plain]}, set(), [], NOW) == (plain,)
    result = _choose(config, run, {"security": [plain, kev]}, set(), [], NOW)
    assert len(result) == 1 and result[0].source == "cisa_kev"
    assert _choose(config, run, {"security": [kev]}, set(), [], NOW) == ()


def test_benchmark_every_day_same_day_fixed_and_failure_omitted(monkeypatch):
    config = load_config(ROOT / "config")
    config = Config(
        config.settings, {},
        (Source("arena", "LM Arena", "benchmark", "arena", "https://example.com"),),
    )
    ranks = Benchmark((Leaderboard(
        "webdev", tuple(RankedModel(rank, f"Model {rank} (Max)") for rank in range(1, 6)), date(2026, 12, 4)
    ),))
    calls = []

    def collect(*args):
        calls.append(args)
        if len(calls) == 3:
            raise HttpError("HTTP 503", status=503)
        return ranks

    monkeypatch.setattr("src.main.benchmark.collect", collect)
    run = state.new_state()
    first = prepare_issue(config, run, object(), NOW)
    assert prepare_issue(config, run, object(), NOW + timedelta(hours=1)) == first
    second = prepare_issue(config, run, object(), NOW + timedelta(days=1))
    assert first.benchmark == second.benchmark
    assert prepare_issue(config, run, object(), NOW + timedelta(days=2)) is None
    feeds = [ElementTree.fromstring(rss.render(issue, config.settings["feed_url"])) for issue in (first, second)]
    # Each day's feed carries that day's issue alone, under its own identifier.
    assert [feed.findtext("./channel/item/guid") for feed in feeds] == [
        "urn:tech-feed:daily:2026-12-06", "urn:tech-feed:daily:2026-12-07"
    ]
    assert all("Model 5 (Max)" in feed.findtext("./channel/item/description") for feed in feeds)
    _prune(run, date(2027, 1, 5), 30)
    assert list(run["digests"]) == ["2026-12-07"]


def test_discord_checkpoints_resume_without_duplicate(monkeypatch):
    run = state.new_state()
    run["discord"]["2026-12-06"] = [
        {"status": "pending", "content": "a"}, {"status": "pending", "content": "b"},
    ]
    receipts = []
    sent = []

    def send(_, content):
        sent.append(content)
        assert receipts[-1]["discord"]["2026-12-06"][len(sent) - 1]["status"] == "inflight"
        if content == "b":
            raise discord.DiscordUncertain("lost reply")
        return "42"

    monkeypatch.setattr(discord, "send", send)
    def persist():
        receipts.append(deepcopy(run))

    assert not deliver_discord(run, "configured", persist)
    assert not deliver_discord(run, "configured", persist)
    assert sent == ["a", "b"]
    assert [part["status"] for part in run["discord"]["2026-12-06"]] == ["sent", "uncertain"]


def test_without_discord_secret_records_skip(capsys):
    run = state.new_state()
    run["discord"]["2026-12-06"] = [{"status": "pending", "content": "a"}]
    assert deliver_discord(run, "", lambda: None)
    assert run["discord"]["2026-12-06"][0]["status"] == "skipped"
    # The run says what it left unsent, and why; the log of a delivery names the webhook nowhere.
    assert '"event": "discord_skipped", "day": "2026-12-06", "part": 1, "reason": "no_webhook"' in (
        capsys.readouterr().err
    )


def test_the_webhook_the_run_finds_is_used_as_discord_gave_it(monkeypatch, capsys):
    run = state.new_state()
    run["discord"]["2026-12-06"] = [{"status": "pending", "content": "a"}]
    seen = []
    monkeypatch.setattr(discord, "send", lambda webhook, content: seen.append(webhook) or "42")
    monkeypatch.setattr("src.main.storage.load", lambda path: run)
    monkeypatch.setattr("src.main.storage.save", lambda path, value: False)
    webhook = "https://discord.com/api/webhooks/123456/test_token"
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", f"  {webhook}\n")

    assert main_module._finish(argparse.Namespace(
        persist_git=False, published_hash="", discord_resolution="none", discord_part=""
    )) == 0

    # A secret pasted with surrounding whitespace still reaches Discord; the log never carries the address.
    assert seen == [webhook] and run["discord"]["2026-12-06"][0]["status"] == "sent"
    assert "test_token" not in capsys.readouterr().err


def test_advisory_details_and_older_records_survive_storage():
    detail = Entry("security", "cve_list_v5", "CVE-2026-0001", "https://example.com/cve", "security:CVE-2026-0001",
                   NOW, summary="Overview", summary_ja="概要", products=("Example Gateway", "Library"), cvss=98)
    assert state.entry_from_record(state.entry_record(detail)) == detail
    stored = state.entry_record(detail)
    del stored["summary"], stored["summary_ja"], stored["products"], stored["cvss"]
    assert state.entry_from_record(stored) == replace(detail, summary="", summary_ja="", products=(), cvss=0)
    release = Entry("releases", "github_changelog", "Title", "https://example.com/changelog", "url:x", NOW,
                    title_ja="タイトル")
    assert state.entry_from_record(state.entry_record(release)) == release
    # An issue saved before titles were translated holds no Japanese title.
    saved = state.entry_record(release)
    del saved["title_ja"]
    assert state.entry_from_record(saved) == replace(release, title_ja="")


def test_publication_fingerprint_covers_the_feed_and_the_page():
    assert PUBLISHED_FILES == ("feed.xml", "index.html")
    assert _fingerprint([b"feed", b"page"]) == _fingerprint([b"feedpage"]) != _fingerprint([b"feed"])


def test_republish_keeps_the_day_and_items_and_moves_the_publication_time():
    run = state.new_state()
    issue = Digest(NOW.date(), NOW, (_entry(1), _entry(2)), {"qiita": "Qiita"})
    run["digests"][NOW.date().isoformat()] = state.digest_record(issue)
    run["rss"]["last_issue_pubdate"] = NOW.isoformat()
    again = republish(run, issue, NOW + timedelta(hours=1))
    assert (again.day, again.entries, again.source_names) == (issue.day, issue.entries, issue.source_names)
    assert again.published_at == NOW + timedelta(hours=1)
    assert run["rss"]["last_issue_pubdate"] == again.published_at.isoformat()
    assert state.digest_from_record(run["digests"][issue.day.isoformat()]) == again
