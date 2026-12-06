from datetime import datetime, timezone

from feedgen.feed import FeedGenerator

from src.formatters.common import FEED_DESCRIPTION, FEED_TITLE, daily_title, page_url
from src.formatters.html import render as render_html
from src.models import Digest

_EMPTY_BUILD_DATE = datetime(1970, 1, 1, tzinfo=timezone.utc)


def render(digests: list[Digest], feed_url: str) -> bytes:
    ordered = sorted(digests, key=lambda digest: digest.day, reverse=True)
    feed = FeedGenerator()
    feed.title(FEED_TITLE)
    feed.description(FEED_DESCRIPTION)
    feed.language("ja")
    # Readers send subscribers to the page beside the feed; each item opens its own day.
    # The feed generator publishes the last link as the channel's <link>, so the page goes last.
    page = page_url(feed_url)
    feed.link(href=feed_url, rel="self", type="application/rss+xml")
    feed.link(href=page, rel="alternate")
    last_build = ordered[0].published_at if ordered else _EMPTY_BUILD_DATE
    feed.lastBuildDate(last_build.astimezone(timezone.utc))

    for digest in ordered:
        item = feed.add_entry(order="append")
        item.guid(f"urn:tech-feed:daily:{digest.day.isoformat()}", permalink=False)
        item.link(href=f"{page}#{digest.day.isoformat()}")
        item.title(daily_title(digest))
        item.description(render_html(digest))
        item.pubDate(digest.published_at.astimezone(timezone.utc))

    return feed.rss_str(pretty=True, encoding="UTF-8")
