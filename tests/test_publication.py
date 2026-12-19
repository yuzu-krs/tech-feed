"""What a day's run publishes: today's issue alone, or, when there is none, the last good publication."""

import argparse
import hashlib
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import pytest

from src import state
from src.formatters.markdown import embed_text
from src.main import ROOT, _finish, _prepare, _published_days, _published_hash, _render_latest
from src.models import UTC, Digest, Entry
from src.publishers import page, rss

TODAY = datetime.now(UTC).astimezone(ZoneInfo("Asia/Tokyo")).date()
FEED_URL = "https://example.com/feed.xml"
PUBLISHED = ("feed.xml", "index.html")
NEWS = {"zenn_1": "Zenn"}


def _entry(index: int) -> Entry:
    return Entry("news", "zenn_1", f"AI活用の検証 {index}", f"https://zenn.dev/a/articles/{index}", f"n:{index}",
                 datetime.now(UTC))


def _issue(day: date, *entries: Entry) -> Digest:
    return Digest(day, datetime.now(UTC) - timedelta(days=1), entries, NEWS)


def _fingerprint(files: dict[Path, bytes]) -> str:
    digest = hashlib.sha256()
    for data in files.values():
        digest.update(data)
    return digest.hexdigest()


def _repository(tmp_path: Path, *saved: Digest, published: bool = True) -> Path:
    """A copy of the configuration with the given issues saved, and with the newest one published."""
    root = tmp_path / "tech-feed"
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    run = state.new_state()
    for digest in saved:
        run["digests"][digest.day.isoformat()] = state.digest_record(digest)
    if published:
        newest = max(saved, key=lambda digest: digest.day, default=None)
        files = {root / "docs" / "feed.xml": rss.render(newest, FEED_URL),
                 root / "docs" / "index.html": page.render(newest, FEED_URL)}
        state.replace_all(files)
        run["rss"]["deployed_sha256"] = _fingerprint(files)
    state.save(root / "data" / "state.json", run)
    return root


def _run(monkeypatch, tmp_path: Path, root: Path, collected) -> dict[str, str]:
    """Prepare today's issue from the given collection, and return what the run told the workflow."""
    monkeypatch.setattr("src.main.ROOT", root)
    monkeypatch.setattr("src.main._collect", collected)
    output = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert _prepare(argparse.Namespace(dry_run=False, republish=False)) == 0
    return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())


def _published(root: Path) -> dict[str, bytes]:
    return {name: (root / "docs" / name).read_bytes() for name in PUBLISHED}


def test_an_issue_replaces_the_publication_with_that_issue_alone(monkeypatch, tmp_path: Path):
    yesterday = _issue(TODAY - timedelta(days=1), _entry(1))
    root = _repository(tmp_path, yesterday)

    def collected(*args):
        return {"news": [_entry(2)]}, None, set(), []

    told = _run(monkeypatch, tmp_path, root, collected)

    # The feed holds today's issue under an identifier of its own, and nothing of yesterday's.
    channel = ElementTree.fromstring(_published(root)["feed.xml"]).find("./channel")
    item, = channel.findall("item")
    assert item.findtext("guid") == f"urn:tech-feed:daily:{TODAY.isoformat()}"
    assert "AI活用の検証 2" in item.findtext("description") and "AI活用の検証 1" not in item.findtext("description")
    html = _published(root)["index.html"].decode("utf-8")
    assert f'<article class="issue" id="{TODAY.isoformat()}"' in html
    assert yesterday.day.isoformat() not in html and "AI活用の検証 1" not in html and "AI活用の検証 2" in html
    assert told == {"feed_hash": _published_hash(), "deploy": "true"}
    # What keeps a second delivery from repeating an issue is kept: the issues, and the messages to send.
    run = state.load(root / "data" / "state.json")
    assert sorted(run["digests"]) == sorted([yesterday.day.isoformat(), TODAY.isoformat()])
    assert [part["status"] for part in run["discord"][TODAY.isoformat()]] == ["pending"]
    assert "AI活用の検証 2" in embed_text(run["discord"][TODAY.isoformat()][0]["content"])


def test_a_day_without_an_issue_leaves_the_last_publication_as_it_is(monkeypatch, tmp_path: Path):
    yesterday = _issue(TODAY - timedelta(days=1), _entry(1))
    root = _repository(tmp_path, yesterday)
    before = _published(root)

    def collected(config, run_state, client, now):
        run_state["sources"]["zenn_1"] = {"last_success_at": now.isoformat()}  # the run still learned this
        return {}, None, set(), []

    told = _run(monkeypatch, tmp_path, root, collected)

    assert _published(root) == before
    assert told == {"feed_hash": _published_hash(), "deploy": "false"}  # nothing to deploy
    # Only the publication is left alone: what the run learned is saved for the next run.
    run = state.load(root / "data" / "state.json")
    assert run["sources"]["zenn_1"]["last_success_at"] and TODAY.isoformat() not in run["digests"]


def test_render_latest_keeps_saved_issue_and_publication_time(monkeypatch, tmp_path: Path):
    yesterday = _issue(TODAY - timedelta(days=1), _entry(1))
    root = _repository(tmp_path, yesterday)
    monkeypatch.setattr("src.main.ROOT", root)
    output = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    before = (root / "data" / "state.json").read_bytes()
    old = ElementTree.fromstring(_published(root)["feed.xml"]).find("./channel/item")
    assert _render_latest() == 0
    item = ElementTree.fromstring(_published(root)["feed.xml"]).find("./channel/item")
    assert item.findtext("guid") == old.findtext("guid")
    assert item.findtext("pubDate") == old.findtext("pubDate")
    assert (root / "data" / "state.json").read_bytes() == before
    assert "deploy=true" in output.read_text(encoding="utf-8")


def test_before_the_first_issue_an_empty_feed_and_page_are_published(monkeypatch, tmp_path: Path):
    root = _repository(tmp_path, published=False)

    def collected(*args):
        return {}, None, set(), []

    told = _run(monkeypatch, tmp_path, root, collected)

    # The feed's address answers with a valid feed that has no item yet, and the page says why.
    channel = ElementTree.fromstring(_published(root)["feed.xml"]).find("./channel")
    assert channel.findall("item") == []
    assert "まだ配信された日次号はありません。" in _published(root)["index.html"].decode("utf-8")
    assert told["deploy"] == "true"


def test_a_failure_while_generating_leaves_the_publication_as_it_was(monkeypatch, tmp_path: Path):
    yesterday = _issue(TODAY - timedelta(days=1), _entry(1))
    root = _repository(tmp_path, yesterday)
    before = _published(root)

    def collected(*args):
        return {"news": [_entry(2)]}, None, set(), []

    def broken(*args, **kwargs):
        raise RuntimeError("could not render the page")

    monkeypatch.setattr("src.main.ROOT", root)
    monkeypatch.setattr("src.main._collect", collected)
    monkeypatch.setattr(page, "render", broken)
    with pytest.raises(RuntimeError, match="could not render"):
        _prepare(argparse.Namespace(dry_run=False, republish=False))

    # The feed was rendered first, but neither file gave way.
    assert _published(root) == before
    assert TODAY.isoformat() not in state.load(root / "data" / "state.json")["digests"]


def test_published_files_take_their_places_together_or_not_at_all(tmp_path: Path, monkeypatch):
    feed, html = tmp_path / "feed.xml", tmp_path / "index.html"
    fresh = {feed: b"new feed", html: b"new page"}
    assert state.replace_all({feed: b"old feed", html: b"old page"}) is True
    assert state.replace_all({feed: b"old feed", html: b"old page"}) is False  # nothing to replace

    stage = state._stage

    def failing(path, data):
        if path == html:
            raise OSError("disk full")
        return stage(path, data)

    monkeypatch.setattr(state, "_stage", failing)
    with pytest.raises(OSError, match="disk full"):
        state.replace_all(fresh)
    assert (feed.read_bytes(), html.read_bytes()) == (b"old feed", b"old page")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["feed.xml", "index.html"]  # no half of a file

    monkeypatch.setattr(state, "_stage", stage)
    assert state.replace_all(fresh) is True
    assert (feed.read_bytes(), html.read_bytes()) == (b"new feed", b"new page")


def test_the_receipt_names_the_days_the_published_feed_holds(monkeypatch, tmp_path: Path):
    older = _issue(TODAY - timedelta(days=2), _entry(0))
    yesterday = _issue(TODAY - timedelta(days=1), _entry(1))
    root = _repository(tmp_path, older, yesterday)
    monkeypatch.setattr("src.main.ROOT", root)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    args = argparse.Namespace(persist_git=False, published_hash=_published_hash(),
                              discord_resolution="none", discord_part="")

    assert _finish(args) == 0

    # Both issues are saved, as duplicate prevention needs; the feed publishes the newer one alone.
    run = state.load(root / "data" / "state.json")
    assert sorted(run["digests"]) == sorted([older.day.isoformat(), yesterday.day.isoformat()])
    assert run["rss"]["published_days"] == _published_days() == [yesterday.day.isoformat()]
    assert run["rss"]["deployed_sha256"] == _published_hash()
