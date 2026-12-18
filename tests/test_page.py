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
from src.formatters.common import (
    MARK_SEPARATOR,
    NOTE_SEPARATOR,
    daily_title,
    facts,
    sections,
)
from src.formatters.markdown import render_chunks
from src.models import UTC, Benchmark, Digest, Entry, Leaderboard, RankedModel
from src.publishers import page, rss

NOW = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
FEED_URL = "https://example.com/feed.xml"
PAGE_URL = "https://example.com/"
SCORE_URL = "https://www.first.org/cvss/calculator/3.1#CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
RECORD = "https://www.cve.org/CVERecord?id=CVE-2026-0001"
TAGS = {"a", "article", "body", "button", "code", "div", "footer", "h1", "h2", "h3", "h4", "nav", "head", "header", "html",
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


def test_security_items_read_as_identifier_then_score_then_overview():
    # A CISA record without a description: the catalog's own name of the vulnerability follows the CVE ID.
    bare = Entry("security", "cisa_kev", "Older record", "https://example.com/kev", "security:CVE-2026-0002", NOW)
    html = ElementTree.fromstring(rss.render(_digest((_vulnerability(), bare)), FEED_URL)).findtext(
        "./channel/item/description"
    )
    # The score links to the complete vector after the CVE ID.
    assert (
        f'<li><a href="{RECORD}">CVE-2026-0001</a>（CVSS <a href="{SCORE_URL}">9.8</a>）：Example Gateway — RCE &lt;in&gt; the &amp; gateway</li>'
        '<li><a href="https://www.cve.org/CVERecord?id=CVE-2026-0002">CVE-2026-0002</a>：Older record</li>'
    ) in html
    assert f'<a href="{SCORE_URL}">9.8</a>' in html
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
    assert "CVE-2026-0001" in parsed.entries[0].summary and SCORE_URL in parsed.entries[0].summary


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


def test_page_shows_linked_cvss_score_and_records_behind_a_vulnerability():
    advisory = _vulnerability(source="github_advisory", aliases=("security:GHSA-23hp-3jrh-7fpw",),
                              cvss_source="GitHub Advisory Database")
    v4_vector = "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:H/SI:H/SA:H"
    known = _vulnerability(
        key="security:CVE-2026-0002", title="CISA title", url="https://example.com/kev", cvss=100,
        cvss_version="4.0", cvss_source="CISA-ADP", cvss_vector=v4_vector,
        aliases=("security:CVE-2026-0002:kev",),
    )
    legacy = _vulnerability(key="security:CVE-2026-0003", cvss=75, cvss_version="2.0",
                            cvss_vector="AV:N/AC:L/Au:N/C:P/I:P/A:P")
    html = page.render(_digest((advisory, known, legacy)), FEED_URL).decode("utf-8")
    record = '<a href="{}" rel="noopener noreferrer">{}</a>'
    kev = "https://www.cisa.gov/known-exploited-vulnerabilities-catalog?field_cve=CVE-2026-0002"
    overview = "：Example Gateway — RCE &lt;in&gt; the &amp; gateway</span>"

    # Each vulnerability is one line: the overview, then the records behind it.
    assert (
        '<li class="vuln"><p class="vuln-head"><span class="vuln-name">'
        + record.format("https://www.cve.org/CVERecord?id=CVE-2026-0001", "CVE-2026-0001")
        + "（CVSS " + record.format(SCORE_URL, "9.8") + "）" + overview
        + '（'
        + '<a href="https://github.com/advisories/GHSA-23hp-3jrh-7fpw" rel="noopener noreferrer">GitHub Advisory</a>'
        "）</p></li>" in html
    )
    assert (
        '<li class="vuln"><p class="vuln-head"><span class="vuln-name">'
        + record.format("https://www.cve.org/CVERecord?id=CVE-2026-0002", "CVE-2026-0002")
        + "（CVSS " + record.format(f"https://www.first.org/cvss/calculator/4.0#{v4_vector}", "10.0") + "）" + overview
        + f'（<a class="badge kev" href="{kev}" rel="noopener noreferrer">CISA KEV 登録済み</a>）</p></li>' in html
    )
    assert "vector=AV%3AN%2FAC%3AL%2FAu%3AN%2FC%3AP%2FI%3AP%2FA%3AP\" rel=\"noopener noreferrer\">7.5</a>" in html
    assert all(value not in html for value in ("Critical", "CISA-ADP", "vuln-meta", "sev-"))
    assert "Example Gateway" in html and html.count("Example Gateway") == 3  # once per vulnerability
    # CVSS still orders the section, so the notice its owner asks for stays.
    assert (
        '<a href="https://www.first.org/cvss/" rel="noopener noreferrer">CVSS</a>（FIRST.Org, Inc. が所有・許可を得て使用）'
        in html
    )
    assert (
        '（<a href="https://creativecommons.org/licenses/by/4.0/" rel="noopener noreferrer">CC BY 4.0・一部抜粋</a>）'
        in html
    )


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
    # Neither has an overview or a record behind it, so each is a bare link: a score alone is never shown.
    assert (
        f'<ul class="vulns"><li><a href="{RECORD}" rel="noopener noreferrer">CVE-2026-0001</a></li>'
        '<li><a href="https://www.cve.org/CVERecord?id=CVE-2026-0002" rel="noopener noreferrer">CVE-2026-0002</a>'
        "</li></ul>" in html
    )
    assert "CVSS 8.2" not in html and "CVSS v" not in content and "vector" not in content
    assert "CISA KEV" not in content
    assert "CVE Program Terms of Use" in content and "FIRST" in content
    assert [attrs for tag, attrs in Document(raw).tags if tag == "li"] == [{}, {}]


def test_deliveries_hide_a_score_that_disagrees_with_the_published_vector():
    vector = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H/E:F/RL:O/RC:C"
    digest = _digest((
        _vulnerability(cvss_vector=vector),
        _vulnerability(key="security:CVE-2026-0002", cvss=96, cvss_vector=vector),
    ))
    for output in (rss.render(digest, FEED_URL).decode(), page.render(digest, FEED_URL).decode(),
                   "\n".join(render_chunks(digest))):
        assert f"https://www.first.org/cvss/calculator/3.1#{vector}" in output
        assert "9.6" not in output
        assert "CVE-2026-0002" in output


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
    # The news title and the overview each carry it once, escaped; the rest of the hostile entry is not shown.
    assert html.count("&lt;script&gt;alert(1)&lt;/script&gt;") == 2
    assert "onmouseover" not in html  # the CVE identifier links to the record, not to a hostile URL
    assert "alert(4)" not in html  # the vector is not shown any more
    assert (
        'href="https://github.com/advisories/GHSA-&quot;&gt;&lt;script&gt;alert(5)&lt;/script&gt;"'
        ' rel="noopener noreferrer"' in html  # a record link is escaped like any upstream text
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
    assert description.count("&lt;script&gt;alert(1)&lt;/script&gt;") == 2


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

    # The ranking links go to the page where Arena publishes each of them, and every rank is written out.
    assert (
        '<a href="https://arena.ai/leaderboard/chat/text">Text総合ランキング（2026/12/04）</a></p>'
        '<ul><li>1. text 1</li>' in description
    )
    assert '<a href="https://arena.ai/leaderboard/code/webdev">WebDev総合ランキング（2026/12/04）</a>' in description
    assert (
        '<a href="https://arena.ai/leaderboard/image/text-to-image">Text-to-Image総合ランキング（2026/12/04）</a>'
        '</p><ul><li>1. text_to_image 1</li><li>2. ' in description
    )
    assert description.count("<li>5. ") == 3 and description.count("<li>6. ") == 0
    assert '<li><span class="rank">1.</span> text 1</li><li><span class="rank">2.</span> ' in page_html
    assert page_html.count('<div class="boards">') == 1
    assert markdown.count("\n1\\. ") == 3
    assert "Text・WebDev・Text-to-Imageの総合1〜5位を抜粋" in description and "CC BY 4.0" in description
    assert "Text・WebDev・Text-to-Imageの総合1〜5位を抜粋" in page_html and "Text・WebDev・Text-to-Imageの総合1〜5位を抜粋" in markdown
    assert '<a href="https://arena.ai/leaderboard/image/text-to-image">Text-to-Image総合ランキング' in page_html
    # Discord escapes the underscore of a model name.
    assert "Text-to-Image総合ランキング（2026/12/04）" in markdown and "5\\. text\\_to\\_image 5" in markdown

    # Each publisher heads its own list of linked titles.
    assert "Zenn の記事 &amp; &lt;更多&gt;" in description and "GIGAZINE の記事" in description
    assert '<h4>Qiita</h4><ul class="links">' in page_html
    assert (
        "[Zenn の記事 & \\<更多\\>](https://example.com/0)" in markdown
        and "[GIGAZINE の記事](https://example.com/2)" in markdown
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
    advisory = "https://github.com/advisories/GHSA-23hp-3jrh-7fpw"
    assert (
        f'<li><a href="{RECORD}">CVE-2026-0001</a>（CVSS <a href="{SCORE_URL}">9.8</a>）{translated}（<a href="{kev}">CISA KEV 登録済み</a>、'
        f'<a href="{advisory}">GitHub Advisory</a>）</li>' in description
    )
    assert (
        f'<a href="{RECORD}" rel="noopener noreferrer">CVE-2026-0001</a>（CVSS <a href="{SCORE_URL}" rel="noopener noreferrer">9.8</a>）{translated}</span>'
        '（'
        f'<a class="badge kev" href="{kev}" rel="noopener noreferrer">CISA KEV 登録済み</a>、'
        f'<a href="{advisory}" rel="noopener noreferrer">GitHub Advisory</a>）</p>' in page_html
    )
    assert (
        f"・[CVE-2026-0001]({RECORD})（CVSS [9.8]({SCORE_URL})）{translated}（[CISA KEV 登録済み]({kev})、"
        f"[GitHub Advisory]({advisory})）\n\n"
        f"・[CVE-2026-0002](https://www.cve.org/CVERecord?id=CVE-2026-0002)（CVSS [9.8]({SCORE_URL})）：Example Gateway — "
        "RCE \\<in\\> the & gateway" in markdown
    )
    assert "RCE &lt;in&gt; the &amp; gateway" in description and "RCE &lt;in&gt; the &amp; gateway" in page_html
    assert "RCE \\<in\\> the & gateway" in markdown
    assert description.count(note) == 1 and page_html.count(note) == 1 and markdown.count(note) == 1
    assert f"<p>{note}</p>" in description and f'<p class="credit">{note}</p>' in page_html
    assert markdown.count("CISA KEV 登録済み") == 1 and "CC BY 4.0" in markdown and "FIRST" in markdown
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
    assert rendered[0].count("<h4>Zenn</h4>") == 1
    assert rendered[2].count("**Zenn**") == 1
    for index, name in enumerate(("Zenn", "Qiita", "GIGAZINE")):
        assert f'href="#media-{index}">{name}</a>' in rendered[1]
        assert f'id="media-{index}"><h4>{name}</h4>' in rendered[1]
    order = ("Zennの新しい記事", "Zennの古い記事", "Qiitaの記事", "GIGAZINEの新しい記事")
    for output in rendered:
        positions = [output.index(name) for name in order]
        assert positions == sorted(positions), output[:300]
        assert "Zenn: " not in output and "Qiita: " not in output


class Shown(HTMLParser):
    """The lines and the links of an HTML document, in the order a reader meets them."""

    def __init__(self, raw: str):
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.open: list[str] = []
        self.words: list[str] = []
        self.link: list[str] | None = None
        self.href = ""
        self.heading_spans = 0
        self.feed(raw)
        self.close()
        self._end_line()

    def _end_line(self) -> None:
        if line := " ".join("".join(self.words).split()):
            self.lines.append(line)
        self.words = []

    def handle_starttag(self, tag, attrs):
        if tag in {"h3", "h4", "p", "li"}:
            self._end_line()
        if tag == "h3":
            self.heading_spans = 0
        if tag == "a":
            self.link, self.href = [], dict(attrs).get("href", "")
        if tag == "span" and "h3" in self.open:
            # The page splits a heading into its icon, its name and its origin; they read as one line.
            self.words.append(("", " ", "｜")[self.heading_spans])
            self.heading_spans += 1
        self.open.append(tag)

    def handle_data(self, data):
        self.words.append(data)
        if self.link is not None:
            self.link.append(data)

    def handle_endtag(self, tag):
        self.open.pop()
        if tag == "a" and self.link is not None:
            self.links.append((" ".join("".join(self.link).split()), self.href))
            self.link = None


def _squash(text: str) -> str:
    return " ".join(text.split())


def _is_note(line: str) -> bool:
    return line.startswith(("出典 ", "概要の日本語訳は", "タイトルの日本語訳は"))


def _spec(digest: Digest) -> tuple[list[str], str, list[tuple[str, str]]]:
    """What the sections of an issue say: an item's every line, then its closing text, and where each leads."""
    lines, closing, links = [], "", []
    for section in sections(digest):
        lines.append(section.heading)
        previous = ""
        for item in section.items:
            if item.publisher and item.publisher != previous:
                lines.append(item.publisher)
                previous = item.publisher
            lines.append(_squash("".join(piece.text for piece in item.line)))
            links += [(_squash(piece.text), piece.url) for piece in item.line if piece.url]
            if item.rows:
                lines += [f"{rank} {name}" for rank, name in item.rows]
            elif marks := [_squash(piece.text) for piece in item.marks]:
                lines[-1] += f"（{MARK_SEPARATOR.join(marks)}）"
                links += [(_squash(piece.text), piece.url) for piece in item.marks if piece.url]
        for note in section.notes:
            closing += _squash("".join(piece.text for piece in note)).replace(NOTE_SEPARATOR, "")
            links += [(_squash(piece.text), piece.url) for piece in note if piece.url]
    return lines, closing, links


def _discord(digest: Digest) -> tuple[list[str], str, list[tuple[str, str]]]:
    """The lines and the links of the Discord messages, without the day's title."""
    title = f"**{daily_title(digest)}**"
    link = re.compile(r"\[((?:\\.|[^\\\]])*)\]\(([^)]*)\)")

    def plain(text: str) -> str:
        return _squash(re.sub(r"\\(.)", r"\1", link.sub(r"\1", text)))

    lines, closing, links = [], "", []
    for chunk in render_chunks(digest):
        for line in filter(None, chunk.split("\n")):
            shown = plain(line)
            bare = shown.removeprefix("・").strip("*")
            if shown == title:
                continue
            links += [(plain(text), url) for text, url in link.findall(line)]
            if _is_note(shown):
                # Discord joins what a section closes with into one line; its sentences are taken apart again.
                closing += shown.rstrip("。").replace(NOTE_SEPARATOR, "")
            else:
                lines.append(bare)
    return lines, closing, links


def test_the_feed_the_page_and_discord_show_the_same_lines_and_links_in_the_same_order():
    """Every delivery shows what the sections say: change a section, and all three change together."""
    kev, advisory = "security:CVE-2026-0001:kev", "security:GHSA-23hp-3jrh-7fpw"
    digest = Digest(NOW.date(), NOW, (
        Entry("news", "zenn_1", f"Zennの記事 {HOSTILE}", "https://zenn.dev/a/articles/1", "n:1", NOW),
        Entry("news", "qiita", "Qiitaの記事 (その2)", "https://qiita.com/a/items/2", "n:2", NOW),
        Entry("news", "gigazine", "GIGAZINEの記事", "https://gigazine.net/news/3", "n:3", NOW),
        Entry("models", "hf_qwen", "Qwen3-32B", "https://huggingface.co/Qwen/Qwen3-32B", "m:1", NOW),
        replace(_vulnerability(summary_ja="認証なしの攻撃者がファイルを読める脆弱性が存在する。",
                               aliases=(kev, advisory))),
        _vulnerability(key="security:CVE-2026-0002", title="CVE-2026-0002",
                       url="https://www.cve.org/CVERecord?id=CVE-2026-0002"),
        _vulnerability(key="security:CVE-2026-0003", title="CVE-2026-0003", summary="", products=(), cvss=0, cvss_vector="",
                       url="https://www.cve.org/CVERecord?id=CVE-2026-0003"),
        _release(4, BILLING, DOCKER_JA), _release(5, DOCKER),
    ), {
        "zenn_1": "Zenn", "qiita": "Qiita", "gigazine": "GIGAZINE", "hf_qwen": "Qwen", "cve_list_v5": "CVE",
        "cisa_kev": "CISA", "github_advisory": "GitHub Advisory", "github_changelog": "GitHub Changelog",
    }, _three_rankings())

    lines, closing, links = _spec(digest)
    # Five sections, ranks written out, marks after a vulnerability, a bare one, and what closes them.
    assert [line for line in lines if line.startswith(("🤖", "🆕", "📊", "🔐", "🚀"))] == [
        "🤖 AI News", "🆕 New AI Models｜Qwen", "📊 AI Benchmark Daily｜LM Arena",
        "🔐 Security News｜CVE", "🚀 Release News｜GitHub Changelog",
    ]
    assert "1. text 1" in lines and "5. text_to_image 5" in lines and "CVE-2026-0003" in lines
    # New AI Models is a section like the others: its heading, then each model linked to where it was published.
    models = lines.index("🆕 New AI Models｜Qwen")
    assert lines[models + 1] == "Qwen3-32B"
    assert ("Qwen3-32B", "https://huggingface.co/Qwen/Qwen3-32B") in links
    assert any(line.endswith("（CISA KEV 登録済み、GitHub Advisory）") for line in lines)
    assert sum("（CVSS 9.8）" in line for line in lines) == 2
    assert "CC BY 4.0" in closing and "CVE Program Terms of Use" in closing and closing.count("機械翻訳") == 2

    description = ElementTree.fromstring(rss.render(digest, FEED_URL)).findtext("./channel/item/description")
    html = page.render(digest, FEED_URL).decode("utf-8")
    article = html[html.index("</h2>") + len("</h2>"): html.index("</article>")]  # past the issue's own title
    for name, shown in (("the feed's description", Shown(description)), ("the page", Shown(article))):
        items = [line for line in shown.lines if not _is_note(line)]
        notes = "".join(line.rstrip("。").replace(NOTE_SEPARATOR, "") for line in shown.lines if _is_note(line))
        assert (items, notes, shown.links) == (lines, closing, links), name
    discord = _discord(digest)
    assert discord[0] == lines and discord[2] == links, "Discord"
    assert discord[1] == closing, "Discord's closing text"
