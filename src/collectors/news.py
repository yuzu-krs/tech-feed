from __future__ import annotations

import re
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
from src.http import HttpClient
from src.models import Collection, Entry, Source

_JAPAN_TIME = timezone(timedelta(hours=9))
_PAGE_SIZE = 100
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
    search = f"tag:{','.join(configured_tags)} created:>={cutoff.astimezone(_JAPAN_TIME).date()}"
    entries = []
    for page in range(1, 101):
        response = client.get(
            source.url, params={"page": page, "per_page": _PAGE_SIZE, "query": search}
        )
        records = response.json()
        if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
            raise ValueError("unexpected Qiita items response")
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
