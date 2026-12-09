from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from unicodedata import normalize
from urllib.parse import urlsplit

from src.collectors.rss import (
    acquisition_cutoff,
    canonical_url,
    feed_entries,
    item_date,
    item_url,
    parse_datetime,
    text_value,
)
from src.http import HttpClient, HttpError
from src.models import Collection, Entry, Source

_JAPAN_TIME = timezone(timedelta(hours=9))
_PAGE_SIZE = 100
# Qiita fails a search that lists many tags, on its first page and again on later ones
# (HTTP 502); ten per search is the most that paginates reliably.
_TAGS_PER_SEARCH = 10
_NEXT_PAGE = re.compile(r'\brel\s*=\s*["\']?next\b', re.IGNORECASE)
_JAPANESE_RELEASE = re.compile(
    r"""^[\s」』】"')）]*(?:[がをのは、,\s]|など)*(?:新規|正式|一般)?"""
    r"(?:公開|リリース|提供開始|発表|登場|解禁|利用可能)"
)
_ENGLISH_RELEASE_PREFIX = re.compile(
    r"\b(?:introduc\w*|announc\w*|launch\w*|releas\w*)\s+(?:the\s+|new\s+)*$",
    re.IGNORECASE,
)
_ENGLISH_RELEASE_SUFFIX = re.compile(
    r"^[:\s-]+(?:(?:is|are|now|officially|generally|publicly)\s+)*"
    r"(?:released|launched|available)\b",
    re.IGNORECASE,
)


def _qiita_entries(
    source: Source, client: HttpClient, cutoff: datetime, now: datetime
) -> tuple[list[Entry], bool]:
    configured_tags = source.options.get("tags")
    if not isinstance(configured_tags, list) or not all(
        isinstance(tag, str) and tag and not re.search(r'[\s,"]', tag)
        for tag in configured_tags
    ) or not configured_tags:
        raise ValueError("Qiita requires a list of search tags")
    tags = {normalize("NFKC", tag).casefold() for tag in configured_tags}
    found: dict[str, Entry] = {}
    complete = True
    for batch in _batches(configured_tags):
        entries, done = _qiita_search(source, client, batch, tags, cutoff, now)
        found.update((entry.key, entry) for entry in entries)
        complete &= done
    return list(found.values()), complete


def _batches(tags: list[str]):
    """Group tags into searches Qiita can answer, in the configured order."""
    for start in range(0, len(tags), _TAGS_PER_SEARCH):
        yield tags[start:start + _TAGS_PER_SEARCH]


def _qiita_search(
    source: Source, client: HttpClient, batch: list[str], tags: set[str], cutoff: datetime, now: datetime
) -> tuple[list[Entry], bool]:
    """Read every page of one search; keep the items that carry one of the digest's tags.

    Qiita advertises a next page after its last results and fails the later pages
    of a broad search: an empty page ends the search, and a failed page keeps
    what the earlier pages held and leaves the search incomplete.
    """
    search = f"tag:{','.join(batch)} created:>={cutoff.astimezone(_JAPAN_TIME).date()}"
    entries = []
    for page in range(1, 101):
        try:
            response = client.get(
                source.url, params={"page": page, "per_page": _PAGE_SIZE, "query": search}
            )
            records = response.json()
        except HttpError:
            return entries, False
        if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
            raise ValueError("unexpected Qiita items response")
        if not records:
            return entries, True
        for record in records:
            published = parse_datetime(record.get("created_at"))
            if published is None or not cutoff < published <= now:
                continue
            actual_tags = {
                normalize("NFKC", tag["name"]).casefold()
                for tag in record.get("tags", [])
                if isinstance(tag, dict) and isinstance(tag.get("name"), str)
            }
            if actual_tags.isdisjoint(tags):
                continue
            url = canonical_url(str(record.get("url", "")))
            title = text_value(record.get("title"))
            item_id = record.get("id")
            if not title or not url or not isinstance(item_id, str) or not item_id:
                continue
            entries.append(
                Entry(
                    category=source.category,
                    source=source.id,
                    title=title,
                    url=url,
                    key=f"url:{url}",
                    published_at=published,
                    aliases=(f"qiita:{item_id}",),
                )
            )
        if not _NEXT_PAGE.search(response.headers.get("Link", "")):
            return entries, True
    return entries, False


def _feed_news(source: Source, client: HttpClient, cutoff: datetime, now: datetime) -> list[Entry]:
    entries = []
    subject = "AI" if source.kind == "gigazine" else None
    for item in feed_entries(client, source.url, dc_subject=subject):
        published = item_date(item)
        if published is None or not cutoff < published <= now:
            continue
        url = canonical_url(item_url(item, source.url))
        title = text_value(item.get("title"))
        if not url or not title:
            continue
        if source.kind == "zenn":
            link = urlsplit(url)
            if link.hostname != "zenn.dev" or not re.fullmatch(r"/[^/]+/articles/[^/]+/?", link.path):
                continue
        guid = item.get("id")
        entries.append(
            Entry(
                category=source.category,
                source=source.id,
                title=title,
                url=url,
                key=f"url:{url}",
                published_at=published,
                aliases=(f"guid:{source.kind}:{guid}",) if guid else (),
            )
        )
    return entries


def collect(source: Source, client: HttpClient, state: dict, now: datetime) -> Collection:
    cutoff = acquisition_cutoff(state, now)
    if source.kind == "qiita":
        entries, complete = _qiita_entries(source, client, cutoff, now)
        return Collection(entries, dict(state), complete)
    if source.kind not in {"zenn", "gigazine"}:
        raise ValueError(f"unsupported AI News collector: {source.kind}")
    return Collection(_feed_news(source, client, cutoff, now), dict(state))


def allocate(entries: Sequence[Entry], limit: int, publishers: Mapping[str, str]) -> list[Entry]:
    """The articles an issue lists, newest first, at most `limit` of the `entries`, which come newest first.

    No publisher takes every place while another has an article: the newest
    article of each publisher is kept before the places left go to the newest
    of the rest.
    """
    newest: dict[str, Entry] = {}
    for entry in entries:
        newest.setdefault(publishers.get(entry.source, entry.source), entry)
    kept = list(newest.values())[:limit]
    kept += [entry for entry in entries if entry not in kept][: limit - len(kept)]
    return [entry for entry in entries if entry in kept]


def references_model_release(entry: Entry, model_entries: list[Entry]) -> bool:
    title = normalize("NFKC", entry.title).casefold()
    article_url = canonical_url(entry.url, keep_fragment=True).rstrip("/")
    for model in model_entries:
        if article_url and article_url == canonical_url(model.url, keep_fragment=True).rstrip("/"):
            return True
        names = {model.title}
        names.update(
            key.split(":", 2)[2] for key in (model.key, *model.aliases)
            if key.startswith("model:") and key.count(":") == 2
        )
        for name in names:
            tokens = re.findall(r"[a-z0-9]+", normalize("NFKC", name).casefold())
            if not tokens:
                continue
            pattern = r"(?<![a-z0-9])" + r"[.\-\s\u2010-\u2015]*".join(tokens) + r"(?![a-z0-9])"
            for match in re.finditer(pattern, title):
                before, after = title[:match.start()], title[match.end():]
                if (
                    _JAPANESE_RELEASE.search(after)
                    or _ENGLISH_RELEASE_PREFIX.search(before)
                    or _ENGLISH_RELEASE_SUFFIX.search(after)
                ):
                    return True
    return False
