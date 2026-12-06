from datetime import datetime, timezone

from feedgen.feed import FeedGenerator

from src.formatters.common import daily_title
from src.formatters.html import render as render_html
from src.models import Digest

_EMPTY_BUILD_DATE = datetime(1970, 1, 1, tzinfo=timezone.utc)


def render(digests: list[Digest], feed_url: str) -> bytes:
    ordered = sorted(digests, key=lambda digest: digest.day, reverse=True)
    feed = FeedGenerator()
    feed.title("tech-feed")
    feed.description("朝のテックニュース")
    feed.language("ja")
    feed.link(href=feed_url, rel="alternate")
    feed.link(href=feed_url, rel="self", type="application/rss+xml")
    last_build = ordered[0].published_at if ordered else _EMPTY_BUILD_DATE
    feed.lastBuildDate(last_build.astimezone(timezone.utc))

    for digest in ordered:
        item = feed.add_entry(order="append")
        item.guid(f"urn:tech-feed:daily:{digest.day.isoformat()}", permalink=False)
        item.link(href=feed_url)
        item.title(daily_title(digest))
        item.description(render_html(digest))
        item.pubDate(digest.published_at.astimezone(timezone.utc))

    return feed.rss_str(pretty=True, encoding="UTF-8")
