"""The published feed and page: what readers receive and what upstream text cannot do."""

import base64
import hashlib
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from xml.etree import ElementTree

import feedparser

from src import state
from src.formatters.common import facts
from src.formatters.markdown import render_chunks
from src.models import UTC, Benchmark, Digest, Entry, Leaderboard, RankedModel
from src.publishers import page, rss

NOW = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
FEED_URL = "https://example.com/feed.xml"
PAGE_URL = "https://example.com/"
RECORD = "https://www.cve.org/CVERecord?id=CVE-2026-0001"
TAGS = {"a", "article", "body", "button", "code", "div", "footer", "h1", "h2", "h3", "head", "header", "html",
        "input", "li", "link", "main", "meta", "ol", "p", "script", "section", "span", "style", "title", "ul"}
ATTRIBUTES = {"aria-hidden", "aria-label", "aria-labelledby", "aria-live", "charset", "class", "content",
              "data-copy", "href", "http-equiv", "id", "lang", "name", "readonly", "rel", "role", "title", "type",
              "value"}
VOID = {"input", "link", "meta"}
HOSTILE = '<script>alert(1)</script><img src=x onerror="alert(2)">&"\''
RAW_MARKUP = ("<script>alert", 'onerror="', 'onmouseover="', "<b>", "javascript:")


class Document(HTMLParser):
    """Collect every tag of an HTML document and check that the elements nest properly."""

    def __init__(self, raw: bytes):
        super().__init__(convert_charrefs=False)
        self.tags, self.stack, self.errors = [], [], []
        self.feed(raw.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            self.errors.append(f"unexpected </{tag}>")


def _vulnerability(**changes) -> Entry:
    fields = dict(
        category="security", source="cve_list_v5", title="CVE-2026-0001", url=RECORD,
        key="security:CVE-2026-0001", published_at=NOW, summary="RCE <in> the & gateway",
        products=("Example Gateway",), cvss=98, cvss_version="3.1", cvss_source="Example CNA",
        cvss_vector="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
    )
    return Entry(**(fields | changes))


def _digest(entries: tuple[Entry, ...], day=date(2026, 12, 6)) -> Digest:
    return Digest(day, NOW, entries, {"cve_list_v5": "CVE", "cisa_kev": "CISA"})


def test_security_items_read_as_identifier_then_overview():
    # A CISA record without a description: the catalog's own name of the vulnerability follows the CVE ID.
    bare = Entry("security", "cisa_kev", "Older record", "https://example.com/kev", "security:CVE-2026-0002", NOW)
    html = ElementTree.fromstring(rss.render(_digest((_vulnerability(), bare)), FEED_URL)).findtext(
        "./channel/item/description"
    )
    # One item per vulnerability: "CVE ID：overview（score, KEV）", then what the line left out.
    assert (
        f'<li><a href="{RECORD}">CVE-2026-0001</a>：Example Gateway — RCE &lt;in&gt; the &amp; gateway'
        "（CVSS 9.8 Critical）<br>CVSS v3.1・Example CNA｜CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H</li>"
        '<li><a href="https://www.cve.org/CVERecord?id=CVE-2026-0002">CVE-2026-0002</a>：Older record</li>'
        in html
    )
    assert html.count("<li>") == 2
    assert '<a href="https://www.cve.org/">CVE List V5</a>' in html
    assert '（<a href="https://www.cve.org/Legal/TermsOfUse">CVE Program Terms of Use</a>）' in html
    assert '<a href="https://www.first.org/cvss/">CVSS</a>（FIRST.Org, Inc. が所有・許可を得て使用）' in html
    assert "GitHub Advisory" not in html


def test_the_feed_holds_one_issue_and_keeps_its_url():
    raw = rss.render(_digest((_vulnerability(),)), FEED_URL)
    assert b"<?xml-stylesheet" not in raw
    channel = ElementTree.fromstring(raw).find("./channel")
    self_link = channel.find("{http://www.w3.org/2005/Atom}link")
    assert channel.findtext("link") == PAGE_URL
    assert (self_link.get("href"), self_link.get("rel"), self_link.get("type")) == (
        FEED_URL, "self", "application/rss+xml"
    )
    item, = channel.findall("item")
    assert item.findtext("guid") == "urn:tech-feed:daily:2026-12-06"
    assert item.find("guid").get("isPermaLink") == "false"
    assert item.findtext("link") == f"{PAGE_URL}#2026-12-06"
    assert channel.findtext("lastBuildDate") == item.findtext("pubDate")

    # A feed reader's parser sees a valid RSS 2.0 feed.
    parsed = feedparser.parse(raw)
    assert not parsed.bozo and parsed.version == "rss20"
    assert parsed.feed.link == PAGE_URL
    assert [entry.id for entry in parsed.entries] == ["urn:tech-feed:daily:2026-12-06"]
    assert parsed.entries[0].link == f"{PAGE_URL}#2026-12-06"
    assert "CVSS 9.8 Critical" in parsed.entries[0].summary


def test_each_delivery_day_has_its_own_identifier_that_outlives_a_replacement():
    issue = _digest((_vulnerability(),))

    def identifier(digest: Digest) -> str:
        return ElementTree.fromstring(rss.render(digest, FEED_URL)).findtext("./channel/item/guid")

    # Each day's feed replaces the one before it, and each carries a different identifier:
    # a reader that has seen one day's issue does not show it again, and does show the next.
    assert identifier(issue) == "urn:tech-feed:daily:2026-12-06"
    assert identifier(replace(issue, day=date(2026, 12, 7))) == "urn:tech-feed:daily:2026-12-07"
    # Publishing the same day's issue again moves its time, not its identifier.
    again = replace(issue, published_at=NOW + timedelta(hours=9))
    assert identifier(again) == identifier(issue)
    assert feedparser.parse(rss.render(again, FEED_URL)).entries[0].published == "Sun, 06 Dec 2026 09:00:00 +0000"


def test_the_page_shows_the_newest_issue_alone_with_nothing_to_navigate_or_fold():
    raw = page.render(_digest((_vulnerability(),)), FEED_URL)
    assert raw == page.render(_digest((_vulnerability(),)), FEED_URL)
    html = raw.decode("utf-8")
    assert html.startswith("<!doctype html>\n") and html.rstrip().endswith("</html>")
    assert "<title>tech-feed｜朝のテックニュース</title>" in html
    assert (
        '<article class="issue" id="2026-12-06" aria-labelledby="issue-title">'
        '<h2 class="issue-title" id="issue-title">☀️ 2026/12/06 朝のテックニュース'
        '<span class="issue-meta">日曜日・1件</span></h2>' in html
    )
    assert html.count("<article") == 1
    assert "<nav" not in html and "<details" not in html and "<summary" not in html
    assert "location.hash" not in html  # the script only copies the feed's address
    assert (
        '<input class="url" id="feed-url" type="text" readonly aria-label="RSS購読用URL" '
        f'value="{FEED_URL}">' in html
    )
    assert (
        f'<button class="button" type="button" data-copy="{FEED_URL}" aria-live="polite">URLをコピー</button>'
        in html
    )
    assert f'<link rel="alternate" type="application/rss+xml" title="tech-feed" href="{FEED_URL}">' in html
    assert '<meta charset="utf-8">' in html and '<html lang="ja">' in html
    document = Document(raw)
    assert document.errors == [] and document.stack == []


def test_before_the_first_issue_the_feed_is_empty_and_the_page_says_so():
    raw = page.render(None, FEED_URL)
    html = raw.decode("utf-8")
    assert '<main class="issues"><p class="empty">まだ配信された日次号はありません。</p></main>' in html
    assert "<article" not in html and "出典" not in html
    assert '<input class="url" id="feed-url"' in html  # the address to subscribe to is already there
    document = Document(raw)
    assert document.errors == [] and document.stack == []
    channel = ElementTree.fromstring(rss.render(None, FEED_URL)).find("./channel")
    assert channel.findall("item") == [] and channel.findtext("link") == PAGE_URL
    assert not feedparser.parse(rss.render(None, FEED_URL)).bozo


def test_an_issue_with_nothing_to_list_says_so():
    html = page.render(_digest(()), FEED_URL).decode("utf-8")
    assert '<div class="issue-body"><p class="empty">この日の掲載項目はありません。</p></div>' in html


def test_page_marks_severity_kev_and_primary_records():
    advisory = _vulnerability(source="github_advisory", aliases=("security:GHSA-23hp-3jrh-7fpw",),
                              cvss_source="GitHub Advisory Database")
    known = _vulnerability(
        key="security:CVE-2026-0002", title="CISA title", url="https://example.com/kev", cvss=100,
        cvss_version="4.0", cvss_source="CISA-ADP", cvss_vector="CVSS:4.0/AV:N/AC:L",
        aliases=("security:CVE-2026-0002:kev",),
    )
    legacy = _vulnerability(key="security:CVE-2026-0003", cvss=75, cvss_version="2.0",
                            cvss_vector="AV:N/AC:L/Au:N/C:C/I:C/A:C")
    html = page.render(_digest((advisory, known, legacy)), FEED_URL).decode("utf-8")
    assert (
        '<a href="https://www.cve.org/CVERecord?id=CVE-2026-0001" rel="noopener noreferrer">CVE-2026-0001</a>'
        "：Example Gateway — RCE &lt;in&gt; the &amp; gateway</span>"
        '<span class="badge sev-critical">CVSS 9.8 Critical</span></p>' in html
    )
    assert '<span class="badge sev-critical">CVSS 10.0 Critical</span>' in html
    assert '<span class="badge sev-high">CVSS 7.5 High</span>' in html  # CVSS v2 has no Critical
    assert (
        '<a class="badge kev" href="https://www.cisa.gov/known-exploited-vulnerabilities-catalog'
        '?field_cve=CVE-2026-0002" rel="noopener noreferrer">CISA KEV 登録済み</a>' in html
    )
    assert (
        '<a href="https://github.com/advisories/GHSA-23hp-3jrh-7fpw" rel="noopener noreferrer">'
        "GitHub Advisory</a>" in html
    )
    assert (
        '<a href="https://www.cve.org/CVERecord?id=CVE-2026-0002" rel="noopener noreferrer">'
        "CVE-2026-0002</a>：Example Gateway — RCE &lt;in&gt; the &amp; gateway</span>" in html
    )
    assert "<code class=\"vector\">CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H</code>" in html
    assert '<span class="rating">CVSS v3.1・GitHub Advisory Database</span>' in html
    assert "Example Gateway" in html and html.count("Example Gateway") == 3  # once per vulnerability
    assert '（<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0・一部抜粋</a>）' in html


def test_page_omits_what_the_sources_did_not_provide():
    plain = _vulnerability(summary="", products=(), cvss=0, cvss_version="", cvss_source="", cvss_vector="")
    unrated = _vulnerability(
        key="security:CVE-2026-0002", title="CVE-2026-0002",
        url="https://www.cve.org/CVERecord?id=CVE-2026-0002", summary="",
        cvss=82, cvss_version="", cvss_source="", cvss_vector="",
    )
    raw = page.render(_digest((plain, unrated)), FEED_URL)
    html = raw.decode("utf-8")
    content = html[html.index("<body>"): html.index("<script>")]
    assert f'<ul class="vulns"><li><a href="{RECORD}" rel="noopener noreferrer">CVE-2026-0001</a></li>' in html
    assert (
        '<a href="https://www.cve.org/CVERecord?id=CVE-2026-0002" rel="noopener noreferrer">CVE-2026-0002</a>'
        '</span><span class="badge sev-high">CVSS 8.2 High</span></p>'
        '<p class="vuln-meta"><span class="products">Example Gateway</span></p></li>' in html
    )
    assert "CVSS v" not in content and "vector" not in content and "CISA KEV" not in content
    assert "CVE Program Terms of Use" in content and "FIRST" in content
    # The vulnerability without any detail, and the one with only a score.
    assert [attrs for tag, attrs in Document(raw).tags if tag == "li"] == [{}, {"class": "vuln"}]


def test_upstream_text_cannot_inject_markup_or_scripts():
    digest = Digest(NOW.date(), NOW, (
        Entry("news", "zenn", HOSTILE, "https://zenn.dev/a/articles/1", "x:1", NOW),
        Entry("news", "zenn", "bad url", 'javascript:alert("x")', "x:2", NOW),
        _vulnerability(
            title=HOSTILE, url='https://example.com/"onmouseover="alert(3)', products=(HOSTILE,),
            summary=HOSTILE, cvss_source=HOSTILE, cvss_vector='"><script>alert(4)</script>',
            cvss_version='3.1"><b>', aliases=('security:GHSA-"><script>alert(5)</script>',),
        ),
    ), {"cve_list_v5": "CVE"})
    raw = page.render(digest, FEED_URL)
    html = raw.decode("utf-8")
    assert all(markup not in html for markup in RAW_MARKUP + ("alert(5)</script>",))
    # The news title, the overview and the CVSS provider each carry it once, escaped.
    assert html.count("&lt;script&gt;alert(1)&lt;/script&gt;") == 3
    assert "onmouseover" not in html  # the CVE identifier links to the record, not to a hostile URL
    assert (
        'href="https://github.com/advisories/GHSA-&quot;&gt;&lt;script&gt;alert(5)&lt;/script&gt;"'
        ' rel="noopener noreferrer"' in html
    )
    document = Document(raw)
    assert document.errors == [] and document.stack == []
    assert {tag for tag, _ in document.tags} <= TAGS
    assert all(name in ATTRIBUTES for _, attrs in document.tags for name in attrs)
    assert [attrs for tag, attrs in document.tags if tag == "script"] == [{}]
    assert html.count(page.SCRIPT) == 1 and html.count("<style>") == 1

    # The policy admits only that script, identified by its hash, and nothing from another origin.
    script_hash = base64.b64encode(hashlib.sha256(page.SCRIPT.encode()).digest()).decode()
    policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]*)"', html)[1]
    assert policy == (
        "default-src 'none'; script-src 'sha256-" + script_hash
        + "'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    )
    assert "http" not in page.SCRIPT and "http" not in page.STYLE and "<" not in page.STYLE

    description = ElementTree.fromstring(rss.render(digest, FEED_URL)).findtext("./channel/item/description")
    assert all(markup not in description for markup in RAW_MARKUP)
    assert description.count("&lt;script&gt;alert(1)&lt;/script&gt;") == 3


def _three_rankings() -> Benchmark:
    return Benchmark(tuple(
        Leaderboard(category, tuple(RankedModel(n, f"{category} {n}") for n in range(1, 6)), date(2026, 12, 4))
        for category in ("text", "webdev", "text_to_image")
    ))


def test_each_ranking_lists_five_places_and_news_names_its_publisher():
    news = tuple(
        Entry("news", source, title, f"https://example.com/{n}", f"n:{n}", NOW)
        for n, (source, title) in enumerate((
            ("zenn_1", "Zenn の記事 & <更多>"), ("qiita", "Qiita の記事"), ("gigazine", "GIGAZINE の記事"),
        ))
    )
    digest = Digest(NOW.date(), NOW, news, {"zenn_1": "Zenn", "qiita": "Qiita", "gigazine": "GIGAZINE"},
                    _three_rankings())
    description = ElementTree.fromstring(rss.render(digest, FEED_URL)).findtext("./channel/item/description")
    page_html = page.render(digest, FEED_URL).decode("utf-8")
    markdown = "\n".join(render_chunks(digest))

    # The ranking links go to the page where Arena publishes each of them.
    assert (
        '<a href="https://arena.ai/leaderboard/chat/text">Text総合ランキング（2026/12/04）</a></p>'
        '<ol><li value="1">text 1</li>' in description
    )
    assert '<a href="https://arena.ai/leaderboard/code/webdev">WebDev総合ランキング（2026/12/04）</a>' in description
    assert (
        '<a href="https://arena.ai/leaderboard/image/text-to-image">Text-to-Image総合ランキング（2026/12/04）</a>'
        '</p><ol><li value="1">text_to_image 1</li><li value="2">' in description
    )
    assert description.count('<li value="5">') == 3 and description.count('<li value="6">') == 0
    assert "Text・WebDev・Text-to-Imageの総合1〜5位を抜粋" in description and "CC BY 4.0" in description
    assert "Text・WebDev・Text-to-Imageの総合1〜5位を抜粋" in page_html and "Text・WebDev・Text-to-Imageの総合1〜5位を抜粋" in markdown
    assert '<a href="https://arena.ai/leaderboard/image/text-to-image">Text-to-Image総合ランキング' in page_html
    # Discord escapes the underscore of a model name.
    assert "Text-to-Image総合ランキング（2026/12/04）" in markdown and "5. text\\_to\\_image 5" in markdown

    # AI News reads "publisher: title" in every format, with the title as published.
    assert "Zenn: Zenn の記事 &amp; &lt;更多&gt;" in description and "GIGAZINE: GIGAZINE の記事" in description
    assert '<span class="source">Qiita</span>: Qiita の記事</a>' in page_html
    assert (
        "[Zenn: Zenn の記事 & \\<更多\\>](https://example.com/0)" in markdown
        and "[GIGAZINE: GIGAZINE の記事](https://example.com/2)" in markdown
    )
    document = Document(page.render(digest, FEED_URL))
    assert document.errors == [] and document.stack == []


def test_an_overview_collected_at_full_length_still_reads_concisely():
    # Issues collected before the overview was shortened hold the whole opening description.
    opening = "A vulnerability was found in Example Gateway 1.2.3. This affects the login form."
    middle = " The manipulation of the argument authCode leads to improper authentication."
    tail = " Remote exploitation of the attack is possible. The exploit has been disclosed to the public."
    saved = _vulnerability(summary=opening + middle + tail)
    assert len(opening + middle + tail) > 160 and facts(saved).overview == opening + middle


def test_a_translated_overview_reads_the_same_in_the_feed_the_page_and_discord():
    japanese = _vulnerability(summary_ja="認証なしの攻撃者がファイルを読める脆弱性が存在する。",
                              aliases=("security:GHSA-23hp-3jrh-7fpw", "security:CVE-2026-0001:kev"))
    # An overview Gemini could not translate stays English; one it answered is escaped like any upstream text.
    english = _vulnerability(key="security:CVE-2026-0002", title="CVE-2026-0002",
                             url="https://www.cve.org/CVERecord?id=CVE-2026-0002")
    hostile = _vulnerability(key="security:CVE-2026-0003", title="CVE-2026-0003",
                             url="https://www.cve.org/CVERecord?id=CVE-2026-0003", summary_ja=HOSTILE)
    digest = _digest((japanese, english, hostile))
    description = ElementTree.fromstring(rss.render(digest, FEED_URL)).findtext("./channel/item/description")
    raw = page.render(digest, FEED_URL)
    page_html = raw.decode("utf-8")
    markdown = "\n".join(render_chunks(digest))
    note = "概要の日本語訳はGemini APIによる機械翻訳です。"

    # The Japanese overview follows the CVE ID, which still links to the record, in every format.
    translated = "：Example Gateway — 認証なしの攻撃者がファイルを読める脆弱性が存在する。"
    kev = "https://www.cisa.gov/known-exploited-vulnerabilities-catalog?field_cve=CVE-2026-0001"
    assert (
        f'<li><a href="{RECORD}">CVE-2026-0001</a>{translated}（CVSS 9.8 Critical、<a href="{kev}">CISA KEV 登録済み</a>）'
        "<br>CVSS v3.1・Example CNA｜CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
        '｜<a href="https://github.com/advisories/GHSA-23hp-3jrh-7fpw">GitHub Advisory</a></li>' in description
    )
    assert (
        f'<a href="{RECORD}" rel="noopener noreferrer">CVE-2026-0001</a>{translated}</span>'
        '<span class="badge sev-critical">CVSS 9.8 Critical</span>'
        f'<a class="badge kev" href="{kev}" rel="noopener noreferrer">CISA KEV 登録済み</a></p>' in page_html
    )
    assert f"・[CVE-2026-0001]({RECORD}){translated}（CVSS 9.8 Critical、" in markdown
    assert "RCE &lt;in&gt; the &amp; gateway" in description and "RCE &lt;in&gt; the &amp; gateway" in page_html
    assert "RCE \\<in\\> the & gateway" in markdown
    assert description.count(note) == 1 and page_html.count(note) == 1 and markdown.count(note) == 1
    assert f"<p>{note}</p>" in description and f'<p class="credit">{note}</p>' in page_html
    assert markdown.count("CISA KEV 登録済み") == 1 and "CC BY 4.0" in markdown and "FIRST" in markdown
    assert (
        f"[CISA KEV 登録済み]({kev})"
        "）\n　CVSS v3.1・Example CNA｜CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
        "｜[GitHub Advisory](https://github.com/advisories/GHSA-23hp-3jrh-7fpw)"
        f"\n・[CVE-2026-0002](https://www.cve.org/CVERecord?id=CVE-2026-0002)：Example Gateway — "
        "RCE \\<in\\> the & gateway（CVSS 9.8 Critical）" in markdown
    )
    assert markdown.endswith("）。概要の日本語訳はGemini APIによる機械翻訳です。")
    assert all(markup not in output for output in (description, page_html) for markup in RAW_MARKUP)
    document = Document(raw)
    assert document.errors == [] and document.stack == []

    # Without a translation, nothing claims one.
    plain = _digest((_vulnerability(), english))
    assert note not in rss.render(plain, FEED_URL).decode("utf-8")
    assert note not in page.render(plain, FEED_URL).decode("utf-8")
    assert note not in "\n".join(render_chunks(plain))


DOCKER = "Dependabot self-hosted runners will require Docker 23+"
DOCKER_JA = "DependabotのセルフホストランナーにはDocker 23以降が必要になります"
BILLING = "Billing contact email verification is now available"


def _release(number: int, title: str, title_ja: str = "") -> Entry:
    url = f"https://blog.github.com/changelog/{number}"
    return Entry("releases", "github_changelog", title, url, f"url:{url}", NOW, title_ja=title_ja)


def test_a_translated_release_title_reads_the_same_in_the_feed_the_page_and_discord():
    translated = _release(1, DOCKER, DOCKER_JA)
    english = _release(2, BILLING)  # a title Gemini could not translate stays English
    hostile = _release(3, "Billing <b>")  # upstream text, escaped like any title
    # Release News lists what the issue chose, newest first.
    digest = Digest(NOW.date(), NOW, (translated, english, hostile), {"github_changelog": "GitHub Changelog"})
    description = ElementTree.fromstring(rss.render(digest, FEED_URL)).findtext("./channel/item/description")
    raw = page.render(digest, FEED_URL)
    page_html = raw.decode("utf-8")
    markdown = "\n".join(render_chunks(digest))
    note = "タイトルの日本語訳はGemini APIによる機械翻訳です。"
    links = tuple(f"https://blog.github.com/changelog/{number}" for number in (1, 2, 3))

    # Release News is the last section, and it ends with the note once anything in it was translated.
    assert description.endswith(
        f'<h3>🚀 Release News｜GitHub Changelog</h3><ul>'
        f'<li><a href="{links[0]}">{DOCKER_JA}</a></li>'
        f'<li><a href="{links[1]}">{BILLING}</a></li>'
        f'<li><a href="{links[2]}">Billing &lt;b&gt;</a></li></ul><p>{note}</p>'
    )
    assert (
        '<section class="section cat-releases" aria-labelledby="2026-12-06-releases">'
        '<h3 id="2026-12-06-releases"><span class="icon" aria-hidden="true">🚀</span>'
        '<span class="name">Release News</span><span class="origin">GitHub Changelog</span></h3>'
        f'<ul class="links"><li><a href="{links[0]}" rel="noopener noreferrer">{DOCKER_JA}</a></li>'
        f'<li><a href="{links[1]}" rel="noopener noreferrer">{BILLING}</a></li>'
        f'<li><a href="{links[2]}" rel="noopener noreferrer">Billing &lt;b&gt;</a></li></ul>'
        f'<p class="credit">{note}</p></section>' in page_html
    )
    assert markdown.endswith(
        "**🚀 Release News｜GitHub Changelog**\n"
        f"・[{DOCKER_JA}]({links[0]})\n・[{BILLING}]({links[1]})\n・[Billing \\<b\\>]({links[2]})\n{note}"
    )
    assert description.count(note) == 1 and page_html.count(note) == 1 and markdown.count(note) == 1
    # Security News states what it translates of its own text; Release News never shows its English beside the Japanese.
    assert "概要の日本語訳" not in description and DOCKER not in description and DOCKER not in page_html

    # A translation Gemini gave is upstream text too: the page and the feed carry it escaped.
    unsafe = Digest(NOW.date(), NOW, (_release(4, BILLING, HOSTILE),), {"github_changelog": "GitHub Changelog"})
    for output in (
        ElementTree.fromstring(rss.render(unsafe, FEED_URL)).findtext("./channel/item/description"),
        page.render(unsafe, FEED_URL).decode("utf-8"),
    ):
        assert all(markup not in output for markup in RAW_MARKUP) and "&lt;script&gt;alert(1)" in output

    # Without a translation, nothing claims one.
    plain = Digest(NOW.date(), NOW, (english,), {"github_changelog": "GitHub Changelog"})
    for output in (rss.render(plain, FEED_URL).decode("utf-8"), page.render(plain, FEED_URL).decode("utf-8"),
                   "\n".join(render_chunks(plain))):
        assert note not in output and BILLING in output
    document = Document(raw)
    assert document.errors == [] and document.stack == []


def test_an_issue_saved_with_a_single_ranking_still_opens():
    legacy = {
        "day": "2026-12-05", "published_at": NOW.isoformat(), "entries": [], "source_names": {},
        "benchmark": {"rows": [{"rank": n, "name": f"Old {n}"} for n in range(1, 11)],
                      "published_on": "2026-12-04"},
    }
    digest = state.digest_from_record(legacy)
    assert [(board.category, len(board.rows)) for board in digest.benchmark.leaderboards] == [("webdev", 10)]
    saved = state.digest_record(_digest((), date(2026, 12, 6)))
    saved["benchmark"] = {"leaderboards": [
        {"category": "text", "rows": [{"rank": 1, "name": "Model"}], "published_on": "2026-11-22"}
    ]}
    assert state.digest_from_record(saved).benchmark == Benchmark((
        Leaderboard("text", (RankedModel(1, "Model"),), date(2026, 11, 22)),
    ))


def test_ai_news_lists_zenn_then_qiita_then_gigazine_newest_first():
    news = tuple(
        Entry("news", source, title, f"https://example.com/{index}", f"n:{index}", NOW + timedelta(seconds=age))
        for index, (age, source, title) in enumerate((
            (30, "gigazine", "GIGAZINEの新しい記事"), (20, "zenn_2", "Zennの新しい記事"),
            (10, "qiita", "Qiitaの記事"), (0, "zenn_1", "Zennの古い記事"),
        ))
    )
    digest = Digest(NOW.date(), NOW, news,
                    {"zenn_1": "Zenn", "zenn_2": "Zenn", "qiita": "Qiita", "gigazine": "GIGAZINE"})
    rendered = (
        ElementTree.fromstring(rss.render(digest, FEED_URL)).findtext("./channel/item/description"),
        page.render(digest, FEED_URL).decode("utf-8"),
        "\n".join(render_chunks(digest)),
    )
    order = ("Zennの新しい記事", "Zennの古い記事", "Qiitaの記事", "GIGAZINEの新しい記事")
    for output in rendered:
        positions = [output.index(name) for name in order]
        assert positions == sorted(positions), output[:300]
        assert "Zenn・Qiita・GIGAZINE" in output  # the heading lists them in the same order
