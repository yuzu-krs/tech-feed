from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

import feedparser

from src.http import HttpClient

_TRACKING_PARAMETERS = {"fbclid", "gclid", "mc_cid", "mc_eid"}
_MARKUP = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)


def text_value(value: object, *, strip_markup: bool = False) -> str:
    if not isinstance(value, str):
        return ""
    if strip_markup:
        value = _MARKUP.sub(" ", value)
    return " ".join(unescape(value).split())


def canonical_url(url: str, *, keep_fragment: bool = False) -> str:
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        return ""
    if (
        parts.scheme not in {"http", "https"}
        or not hostname
        or parts.username is not None
        or parts.password is not None
        or any(char.isspace() for char in url)
    ):
        return ""
    hostname = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None and (parts.scheme, port) not in {("http", 80), ("https", 443)}:
        hostname = f"{hostname}:{port}"
    query_fields = parse_qsl(parts.query, keep_blank_values=True)
    query = urlencode(
        [(k, v) for k, v in query_fields if not _is_tracking(k)]
    )
    return urlunsplit(
        (parts.scheme, hostname, parts.path or "/", query, parts.fragment if keep_fragment else "")
    )


def _is_tracking(key: str) -> bool:
    key = key.casefold()
    return key.startswith("utm_") or key in _TRACKING_PARAMETERS


def feed_entries(
    client: HttpClient, url: str, *, dc_subject: str | None = None
) -> list[feedparser.FeedParserDict]:
    response = client.get(url)
    headers = {
        "content-location": response.url,
        "content-type": response.headers.get("Content-Type", "application/xml"),
    }
    feed = feedparser.parse(response.body, response_headers=headers)
    recoverable = (feedparser.CharacterEncodingOverride, feedparser.NonXMLContentType)
    if not feed.version or (feed.bozo and not isinstance(feed.bozo_exception, recoverable)):
        raise ValueError("response was not a complete RSS or Atom feed")
    if dc_subject is not None:
        raw_items = ElementTree.fromstring(response.body).findall("./channel/item")
        if len(raw_items) != len(feed.entries):
            raise ValueError("feed items and Dublin Core topics do not align")
        return [
            entry
            for entry, raw_item in zip(feed.entries, raw_items, strict=True)
            if dc_subject in {
                token.strip()
                for subject in raw_item.findall("{http://purl.org/dc/elements/1.1/}subject")
                for token in (subject.text or "").split(",")
            }
        ]
    return feed.entries


def item_date(item: feedparser.FeedParserDict) -> datetime | None:
    value = item.get("published_parsed") or item.get("updated_parsed")
    return datetime(*value[:6], tzinfo=timezone.utc) if value else None


def item_url(item: feedparser.FeedParserDict, base_url: str) -> str:
    value = item.get("link")
    if not isinstance(value, str) or not value:
        return ""
    return canonical_url(urljoin(base_url, value), keep_fragment=True)


def parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return date.astimezone(timezone.utc) if date.tzinfo else None


def acquisition_cutoff(state: dict, now: datetime) -> datetime:
    return parse_datetime(state.get("last_success_at")) or now - timedelta(days=1)
