from datetime import datetime, timezone

from feedgen.feed import FeedGenerator

from src.formatters.common import FEED_DESCRIPTION, FEED_TITLE, daily_title, page_url
from src.formatters.html import render as render_html
from src.models import Digest

_EMPTY_BUILD_DATE = datetime(1970, 1, 1, tzinfo=timezone.utc)


def render(issue: Digest | None, feed_url: str) -> bytes:
    """RSS 2.0 with one item: the newest daily issue.

    Each delivery replaces the published feed, so a reader meets an issue once:
    its identifier names its delivery day and never changes, not even when the
    issue is published again. Before the first issue the feed is empty.
    """
    feed = FeedGenerator()
    feed.title(FEED_TITLE)
    feed.description(FEED_DESCRIPTION)
    feed.language("ja")
    # Readers send subscribers to the page beside the feed, which shows this issue.
    # The feed generator publishes the last link as the channel's <link>, so the page goes last.
    page = page_url(feed_url)
    feed.link(href=feed_url, rel="self", type="application/rss+xml")
    feed.link(href=page, rel="alternate")
    feed.lastBuildDate((issue.published_at if issue else _EMPTY_BUILD_DATE).astimezone(timezone.utc))
    if issue is not None:
        day = issue.day.isoformat()
        item = feed.add_entry()
        item.guid(f"urn:tech-feed:daily:{day}", permalink=False)
        item.link(href=f"{page}#{day}")
        item.title(daily_title(issue))
        item.description(render_html(issue))
        item.pubDate(issue.published_at.astimezone(timezone.utc))
    return feed.rss_str(pretty=True, encoding="UTF-8")
