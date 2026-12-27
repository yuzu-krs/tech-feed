"""Collect a daily issue, then record delivery and resume Discord messages."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo

from src import state as storage
from src import translation
from src.collectors import ai_models, benchmark, news, releases, security
from src.collectors.rss import canonical_url
from src.config import Config, load_config
from src.formatters.embed import embed_text, render_embeds
from src.http import HttpClient, HttpError
from src.models import UTC, Benchmark, Digest, Entry
from src.publishers import discord, page, rss

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED_FILES = ("feed.xml", "index.html")
COLLECTORS = {"news": news.collect, "models": ai_models.collect, "releases": releases.collect}
SOURCE_ERRORS = (HttpError, OSError, ValueError, KeyError, TypeError, ParseError)
SECURITY_EVENT_SUFFIXES = (":kev", ":active", ":critical")
_PUBLISHED_GUID = re.compile(r"<guid[^>]*>urn:tech-feed:daily:(\d{4}-\d{2}-\d{2})</guid>")


def _log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}, ensure_ascii=True), file=sys.stderr, flush=True)


def _http(config: Config) -> HttpClient:
    settings = config.settings["http"]
    intervals = {
        urlsplit(source.url).hostname: source.options["min_interval_seconds"]
        for source in config.sources if source.options.get("min_interval_seconds")
    }
    return HttpClient(
        timeout=settings["timeout_seconds"],
        attempts=settings["attempts"],
        max_wait=settings["max_wait_seconds"],
        github_token=os.environ.get("GH_TOKEN", ""),
        min_intervals=intervals,
    )


def _translator(
    config: Config, client: HttpClient, events: list | None = None
) -> translation.Translator:
    """Reads the Gemini API key from the environment; it exists nowhere else in the run."""
    settings = config.settings["translation"]

    def log(event: str, **fields: object) -> None:
        _log(event, **fields)
        if events is not None:
            events.append((event, fields))

    return translation.Translator(
        client,
        key=os.environ.get(translation.KEY_VARIABLE, ""),
        models=settings["models"],
        timeout=settings["timeout_seconds"],
        log=log,
    )


def _collect(
    config: Config, run_state: dict, client: HttpClient, now: datetime
) -> tuple[dict[str, list[Entry]], Benchmark | None, set[str], list[Entry]]:
    candidates = defaultdict(list)
    ranking = None
    baseline_models = set()
    observed_models = []
    for source in config.sources:
        previous = run_state["sources"].get(source.id, {})
        try:
            if source.category == "benchmark":
                ranking = benchmark.collect(source, client, now)
                _log("source_ok", source=source.id, items=sum(len(board.rows) for board in ranking.leaderboards))
                continue
            if source.category == "security":
                result = security.collect(source, client, previous, now, config.watchlist)
            else:
                result = COLLECTORS[source.category](source, client, previous, now)
        except SOURCE_ERRORS as exc:
            _log("source_failed", source=source.id, error=type(exc).__name__,
                 status=getattr(exc, "status", None), reason=str(exc) if isinstance(exc, HttpError) else None)
            continue

        if result.complete:
            result.state["last_success_at"] = now.isoformat()
        run_state["sources"][source.id] = result.state
        candidates[source.category].extend(result.entries)
        if source.category == "models":
            observed_models.extend(result.observed)
            if previous.get("initialized") is not True and result.complete:
                baseline_models.update(result.state["known_keys"])
        _log("source_ok" if result.complete else "source_incomplete",
             source=source.id, items=len(result.entries),
             pending=len(result.state.get("pending_records", {})))
    return candidates, ranking, baseline_models, observed_models


def _keys(entry: Entry) -> set[str]:
    keys = {entry.key, *entry.aliases}
    if entry.category in {"news", "releases"}:
        url = canonical_url(entry.url)
        if url:
            keys.add(f"url:{url}")
    return keys


def _eligible(entry: Entry, keys: set[str], seen: set[str]) -> bool:
    if entry.category != "security":
        return not seen.intersection(keys)
    events = {key for key in keys if key.endswith(SECURITY_EVENT_SUFFIXES)}
    if not seen.intersection(keys - events):
        return True
    new_events = {key.rsplit(":", 1)[1] for key in events - seen}
    known_events = {key.rsplit(":", 1)[1] for key in events & seen}
    return bool(new_events - known_events)


def _choose(
    config: Config,
    run_state: dict,
    candidates: dict[str, list[Entry]],
    baseline_models: set[str],
    observed_models: list[Entry],
    now: datetime,
) -> tuple[Entry, ...]:
    seen = set(run_state["seen"])
    existing_models = [
        storage.entry_from_record(value)
        for value in run_state["model_announcements"]
        if datetime.fromisoformat(value["published_at"]) >= now - timedelta(days=14)
    ]
    announcements = {
        (entry.key, entry.url): entry
        for entry in [*existing_models, *observed_models, *candidates.get("models", [])]
    }
    run_state["model_announcements"] = [
        storage.entry_record(entry)
        for entry in sorted(announcements.values(), key=lambda value: (value.key, value.url))
        if entry.published_at >= now - timedelta(days=14)
    ]
    deduplication_models = list(announcements.values())
    current_model_keys = set().union(*(_keys(entry) for entry in candidates.get("models", [])))
    seen.update(baseline_models - current_model_keys)
    selected: list[Entry] = []
    limits = config.settings["max_items"]
    for category in ("models", "news", "security", "releases"):
        entries = candidates.get(category, [])
        if category == "security":
            entries = security.merge(entries)
        elif category == "models":
            entries = sorted(entries, key=lambda entry: (entry.priority, entry.published_at), reverse=True)
        else:
            entries = sorted(entries, key=lambda entry: (entry.published_at, entry.key), reverse=True)
        count = 0
        listed: list[Entry] = []
        for entry in entries:
            keys = _keys(entry)
            eligible = _eligible(entry, keys, seen)
            seen.update(keys)
            if not eligible or not canonical_url(entry.url, keep_fragment=True):
                continue
            if category == "news":
                if not news.references_model_release(entry, deduplication_models):
                    listed.append(entry)
                continue
            if count < limits[category]:
                selected.append(entry)
                count += 1
        if category == "news":
            listed = news.select_by_publisher(
                listed, {source.id: source.name for source in config.sources}, limits["news"],
            )
            selected.extend(listed)
            count = len(listed)
        _log("category_selected", category=category, candidates=len(entries), selected=count)
    run_state["seen"] = sorted(seen)
    return tuple(selected)


def prepare_issue(
    config: Config,
    run_state: dict,
    client: HttpClient,
    now: datetime,
    *,
    refresh: bool = False,
    translator: translation.Translator | None = None,
    collected: dict[str, list[Entry]] | None = None,
) -> Digest | None:
    today = now.astimezone(ZoneInfo(config.settings["timezone"])).date()
    day_key = today.isoformat()
    existing = run_state["digests"].get(day_key)
    if existing and not refresh:
        _log("issue_already_prepared", day=day_key)
        return storage.digest_from_record(existing)

    candidates, ranking, baseline, observed = _collect(config, run_state, client, now)
    if collected is not None:
        collected.update(candidates)
    if existing:
        return storage.digest_from_record(existing)
    entries = _choose(config, run_state, candidates, baseline, observed, now)
    if not entries and ranking is None:
        _log("no_daily_issue", day=day_key)
        return None
    cve_source = next((source for source in config.sources if source.id == "cve_list_v5"), None)
    if cve_source:
        entries = security.fill_scores(entries, client, cve_source)
        run_state["seen"] = sorted(set(run_state["seen"]) | {
            f"{entry.key}:critical" for entry in entries if entry.category == "security" and entry.cvss >= 90
        })
    if translator is not None:
        # Only what this issue publishes reaches Gemini, and the Japanese it
        # returns is saved with the issue: a rerun never translates again.
        entries = translator.localize(entries)

    published = _publication_time(run_state, now)
    issue = Digest(today, published, entries, {source.id: source.name for source in config.sources}, ranking)
    run_state["digests"][day_key] = storage.digest_record(issue)
    run_state["rss"]["last_issue_pubdate"] = published.isoformat()
    run_state["discord"][day_key] = [
        {"status": "pending", "content": embed}
        for embed in render_embeds(issue, config.settings["feed_url"])
    ]
    _log("issue_prepared", day=day_key, articles=len(entries),
         ranking=sum(len(board.rows) for board in ranking.leaderboards) if ranking else 0,
         discord_parts=len(run_state["discord"][day_key]))
    return issue


def _publication_time(run_state: dict, now: datetime) -> datetime:
    """Later than every earlier issue, so that readers order the issues and deliver each one once."""
    last_published = run_state["rss"].get("last_issue_pubdate")
    published = now.replace(microsecond=0)
    if last_published:
        published = max(published, datetime.fromisoformat(last_published) + timedelta(seconds=1))
    return published


def republish(run_state: dict, issue: Digest, now: datetime) -> Digest:
    """Publish today's issue again with the same day and items.

    Readers deliver an item by its publication time, so the issue is rendered
    again from what is saved and gets a new time; nothing is collected.
    """
    published = _publication_time(run_state, now)
    record = run_state["digests"][issue.day.isoformat()]
    record["published_at"] = published.isoformat()
    run_state["rss"]["last_issue_pubdate"] = published.isoformat()
    _log("issue_republished", day=issue.day.isoformat(), published_at=published.isoformat())
    return storage.digest_from_record(record)


def _prune(run_state: dict, today: date, days: int) -> None:
    oldest = (today - timedelta(days=days - 1)).isoformat()
    run_state["digests"] = {
        day: value for day, value in run_state["digests"].items() if day >= oldest
    }
    run_state["discord"] = {
        day: value for day, value in run_state["discord"].items() if day >= oldest
        or any(part["status"] in {"inflight", "uncertain"} for part in value)
    }
    receipts = run_state["rss"].get("published_days", [])
    run_state["rss"]["published_days"] = [day for day in receipts if day >= oldest]


def _git(*args: str) -> None:
    subprocess.run(["git", *args], cwd=ROOT, check=True)


def _fingerprint(chunks) -> str:
    """Identify content by a hash of its parts in order."""
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


def _published_hash() -> str:
    """Identify the published feed and page together: a deploy must follow a change to either."""
    return _fingerprint((ROOT / "docs" / name).read_bytes() for name in PUBLISHED_FILES)


def _published_days() -> list[str]:
    """The delivery days that the published feed names, which is the newest issue alone."""
    feed = ROOT / "docs" / "feed.xml"
    return _PUBLISHED_GUID.findall(feed.read_text(encoding="utf-8")) if feed.exists() else []


def _commit_state() -> None:
    _git("add", "--", "data/state.json")
    changes = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT, check=False)
    if changes.returncode == 1:
        _git("commit", "-m", "Record tech-feed delivery status")
        _git("push", "origin", f"HEAD:refs/heads/{os.environ['TECH_FEED_BRANCH']}")
    elif changes.returncode:
        changes.check_returncode()


def _workflow_output(values: dict[str, str]) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as stream:
            for key, value in values.items():
                stream.write(f"{key}={value}\n")


def _translations(events: list) -> str:
    """The Japanese Gemini gave during a dry run, beside the English it translates."""
    pairs = [
        (fields["id"], fields["source"], fields["japanese"])
        for event, fields in events
        if event == "translation_item"
    ]
    if not pairs:
        return ""
    return "=== 翻訳確認（保存されません） ===\n" + "\n".join(
        f"{identifier}\n  EN: {source}\n  JA: {japanese}" for identifier, source, japanese in pairs
    )


def _prepare(args: argparse.Namespace) -> int:
    config = load_config(ROOT / "config")
    run_state = storage.load(ROOT / "data" / "state.json")
    now = datetime.now(UTC)
    client = _http(config)
    events: list = []
    translator = _translator(config, client, events)
    today = now.astimezone(ZoneInfo(config.settings["timezone"])).date()
    saved = run_state["digests"].get(today.isoformat())
    fresh: dict[str, list[Entry]] = {}
    issue = prepare_issue(
        config, run_state, client, now, refresh=args.dry_run, translator=translator, collected=fresh
    )
    if args.republish and issue is not None:
        issue = republish(run_state, issue, now)
    _prune(run_state, today, config.settings["retention_days"])
    publication = _publication(issue, config.settings["feed_url"])
    if args.dry_run:
        if issue is not None:
            if saved and (fresh.get("security") or fresh.get("releases")):
                # A saved issue is final and is never translated, so the dry run shows
                # what a new issue would translate of what was collected now.
                ranked = security.merge(fresh.get("security", []))[: config.settings["max_items"]["security"]]
                titles = sorted(fresh.get("releases", []), key=lambda entry: entry.published_at, reverse=True)
                translator.localize((*ranked, *titles[: config.settings["max_items"]["releases"]]))
            cards = render_embeds(issue, config.settings["feed_url"])
            preview = "\n\n".join(part for part in (_translations(events), *(embed_text(card) for card in cards)) if part)
            print(preview)
        _log("dry_run", published=publication is not None, items=int(issue is not None),
             published_bytes=sum(map(len, publication.values())) if publication else 0)
        return 0
    if publication is None:
        _log("publication_kept", reason="no_daily_issue")
    else:
        storage.replace_all(publication)
    storage.save(ROOT / "data" / "state.json", run_state)
    feed_hash = _published_hash()
    _workflow_output({
        "feed_hash": feed_hash,
        "deploy": str(feed_hash != run_state["rss"].get("deployed_sha256")).lower(),
    })
    return 0


def _publication(issue: Digest | None, feed_url: str) -> dict[Path, bytes] | None:
    """The feed and the page to publish: today's issue alone, or None to keep what is published.

    A day that produced no issue leaves the last good publication as it is. Only
    before anything was published do an empty feed and an empty page go out, so
    that the feed's address answers.
    """
    if issue is None and all((ROOT / "docs" / name).exists() for name in PUBLISHED_FILES):
        return None
    return {
        ROOT / "docs" / "feed.xml": rss.render(issue, feed_url),
        ROOT / "docs" / "index.html": page.render(issue, feed_url),
    }


def _render_latest() -> int:
    """Regenerate the latest saved issue without collecting or changing its publication date."""
    config = load_config(ROOT / "config")
    run_state = storage.load(ROOT / "data" / "state.json")
    latest = max(run_state["digests"], default=None)
    issue = storage.digest_from_record(run_state["digests"][latest]) if latest else None
    publication = _publication(issue, config.settings["feed_url"])
    if publication is not None:
        storage.replace_all(publication)
    feed_hash = _published_hash()
    _workflow_output({
        "feed_hash": feed_hash,
        "deploy": str(feed_hash != run_state["rss"].get("deployed_sha256")).lower(),
    })
    return 0


def _resolve_discord(run_state: dict, part_id: str, outcome: str) -> None:
    day, _, part = part_id.partition(":")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not re.fullmatch(r"[1-9]\d*", part):
        raise ValueError("Discord part must be YYYY-MM-DD:N")
    parts = run_state["discord"].get(day, [])
    index = int(part) - 1
    if index >= len(parts) or parts[index]["status"] not in {"inflight", "uncertain"}:
        raise ValueError("Discord part is not awaiting confirmation")
    parts[index]["status"] = "sent" if outcome == "sent" else "pending"
    _log("discord_manually_resolved", day=day, part=index + 1, outcome=outcome)


def deliver_discord(run_state: dict, webhook: str, persist: Callable[[], None]) -> bool:
    healthy = True
    for day, parts in sorted(run_state["discord"].items()):
        for index, part in enumerate(parts, start=1):
            status = part["status"]
            if status in {"sent", "skipped"}:
                continue
            if status in {"inflight", "uncertain"}:
                _log("discord_requires_confirmation", day=day, part=index)
                healthy = False
                continue
            if not webhook:
                part["status"] = "skipped"
                _log("discord_skipped", day=day, part=index, reason="no_webhook")
                continue

            part["status"] = "inflight"
            persist()
            try:
                part["message_id"] = discord.send(webhook, part["content"])
            except discord.DiscordRejected as exc:
                part["status"] = "pending"
                persist()
                _log("discord_rejected", day=day, part=index, reason=str(exc))
                return False
            except discord.DiscordUncertain as exc:
                part["status"] = "uncertain"
                persist()
                _log("discord_requires_confirmation", day=day, part=index, reason=str(exc))
                healthy = False
                # The next card has its own delivery record and can still be sent.
                continue
            part["status"] = "sent"
            persist()
            _log("discord_sent", day=day, part=index)
    persist()
    return healthy


def _finish(args: argparse.Namespace) -> int:
    path = ROOT / "data" / "state.json"
    run_state = storage.load(path)

    def persist() -> None:
        if storage.save(path, run_state) and args.persist_git:
            _commit_state()

    if args.published_hash:
        if args.published_hash == _published_hash():
            days = _published_days()
            run_state["rss"]["deployed_sha256"] = args.published_hash
            run_state["rss"]["published_days"] = days
            persist()
            _log("rss_published", days=days)
        else:
            _log("rss_receipt_stale")
    if args.discord_resolution != "none":
        _resolve_discord(run_state, args.discord_part, args.discord_resolution)
        persist()
    # Pasted with surrounding whitespace, the address is still the one Discord gave.
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    return 0 if deliver_discord(run_state, webhook, persist) else 1


def _discord_test() -> int:
    """Send a labeled preview of the saved issue without saving delivery state."""
    config = load_config(ROOT / "config")
    run_state = storage.load(ROOT / "data" / "state.json")
    latest = max(run_state["digests"], default=None)
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not latest or not webhook:
        _log("discord_test_unavailable", reason="missing_issue" if not latest else "no_webhook")
        return 1

    issue = storage.digest_from_record(run_state["digests"][latest])
    cards = render_embeds(issue, config.settings["feed_url"], title_prefix="【テスト】")
    for index, card in enumerate(cards, start=1):
        try:
            message_id = discord.send(webhook, card)
        except (discord.DiscordRejected, discord.DiscordUncertain) as exc:
            _log("discord_test_failed", part=index, reason=str(exc))
            return 1
        _log("discord_test_sent", day=latest, part=index, total=len(cards), message_id=message_id)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation", choices=("prepare", "finish", "render-latest", "discord-test"), nargs="?", default="prepare"
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--republish", action="store_true")
    parser.add_argument("--persist-git", action="store_true")
    parser.add_argument("--published-hash", default="")
    parser.add_argument("--discord-resolution", choices=("none", "sent", "retry"), default="none")
    parser.add_argument("--discord-part", default="")
    args = parser.parse_args()
    if args.operation == "finish" and args.dry_run:
        parser.error("--dry-run is for preparation only")
    if args.operation == "render-latest":
        return _render_latest()
    if args.operation == "discord-test":
        return _discord_test()
    return _prepare(args) if args.operation == "prepare" else _finish(args)


if __name__ == "__main__":
    raise SystemExit(main())
