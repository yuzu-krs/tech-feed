from __future__ import annotations

from datetime import datetime
from urllib.parse import unquote, urlsplit

from src.collectors.rss import acquisition_cutoff, feed_entries, item_date, item_url, text_value
from src.http import HttpClient
from src.models import Collection, Entry, Source

# How a GitHub Release's key begins: its title names a repository and a version, not a sentence.
RELEASE_KEY = "release:"


def collect(source: Source, client: HttpClient, state: dict, now: datetime) -> Collection:
    cutoff = acquisition_cutoff(state, now)
    entries = []
    if source.kind not in {"github_release", "rss"}:
        raise ValueError(f"unsupported release collector: {source.kind}")
    required_tag = source.options.get("required_tag")
    for item in feed_entries(client, source.url):
        # The former topic-specific GitHub Changelog RSS currently redirects
        # to the full feed. The official categories still identify Copilot.
        if required_tag and required_tag.casefold() not in {
            text_value(tag.get("term")).casefold()
            for tag in item.get("tags", [])
            if isinstance(tag, dict)
        }:
            continue
        published_at = item_date(item)
        if published_at is None or not cutoff < published_at <= now:
            continue
        url = item_url(item, source.url)
        title = text_value(item.get("title"))
        if not url or not title:
            continue
        key = f"url:{url}"
        guid = item.get("id")
        aliases = (f"guid:{guid}",) if guid else ()
        if source.kind == "github_release":
            url_parts = urlsplit(url)
            prefix, separator, tag = url_parts.path.strip("/").partition("/releases/tag/")
            if (
                not separator
                or not tag
                or url_parts.hostname != "github.com"
                or prefix.casefold() != urlsplit(source.url).path.strip("/")
                .removesuffix("/releases.atom").casefold()
            ):
                continue
            key = f"{RELEASE_KEY}{prefix.casefold()}:{unquote(tag)}"
            title = f"{prefix} {title}"
            aliases = (*aliases, f"url:{url}")
        entries.append(
            Entry(
                category=source.category,
                source=source.id,
                title=title,
                url=url,
                key=key,
                published_at=published_at,
                aliases=aliases,
            )
        )
    return Collection(entries, dict(state))
