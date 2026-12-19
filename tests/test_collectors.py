import json
from datetime import date, datetime, timedelta
from email.message import Message
from email.utils import format_datetime

import pytest

from src.collectors import ai_models, benchmark, news, releases, security
from src.http import HttpError, Response
from src.models import UTC, Entry, Source

NOW = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)


class Client:
    def __init__(self, data):
        self.data = data
        self.calls = []

    def get(self, url, *, params=None, **kwargs):
        self.calls.append((url, params))
        headers = Message()
        payload = self.data if isinstance(self.data, bytes) else json.dumps(self.data).encode()
        headers["Content-Type"] = "application/xml" if isinstance(self.data, bytes) else "application/json"
        return Response(payload, headers, url, 200)


def test_copilot_changelog_uses_the_official_category_when_feed_redirects():
    published = format_datetime(NOW)
    rows = [
        ("Copilot improvement", "<category>Improvement</category><category>Copilot</category>"),
        ("GitHub Apps release", "<category>Release</category><category>Actions</category>"),
        ("A title mentioning Copilot", "<category>Application Security</category>"),
        ("Copilot retirement", "<category>Retired</category><category>copilot</category>"),
    ]
    nodes = "".join(
        f"<item><title>{title}</title><link>https://blog.github.com/changelog/{i}/</link>"
        f"<pubDate>{published}</pubDate>{categories}</item>"
        for i, (title, categories) in enumerate(rows)
    )
    feed = f'<rss version="2.0"><channel><title>GitHub Changelog</title>{nodes}</channel></rss>'.encode()
    source = Source("github_changelog", "GitHub Copilot", "releases", "rss",
                    "https://github.blog/changelog/label/copilot/feed/", {"required_tag": "Copilot"})
    result = releases.collect(source, Client(feed), {}, NOW)
    assert [entry.title for entry in result.entries] == ["Copilot improvement", "Copilot retirement"]


def _feed(*items: tuple[str, str, str]) -> bytes:
    published = format_datetime(NOW)
    nodes = "".join(
        f"<item><title>{title}</title><link>{url}</link><pubDate>{published}</pubDate>"
        f"<dc:subject>{subject}</dc:subject><description>Excluded text</description></item>"
        for title, url, subject in items
    )
    return (
        '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<channel><title>Test</title>" + nodes + "</channel></rss>"
    ).encode()


def test_zenn_accepts_public_article_paths_only():
    source = Source("zenn_1", "Zenn", "news", "zenn", "https://zenn.dev/topics/ai/feed")
    client = Client(_feed(("記事", "https://zenn.dev/a/articles/1", ""),
                          ("本", "https://zenn.dev/a/books/1", "")))
    assert [entry.title for entry in news.collect(source, client, {}, NOW).entries] == ["記事"]


def test_gigazine_matches_whole_ai_classification_only():
    source = Source("gigazine", "GIGAZINE", "news", "gigazine", "https://gigazine.net/news/rss_2.0/")
    client = Client(_feed(("AI headline", "https://gigazine.net/news/a/", "教育, AI,"),
                          ("Excluded", "https://gigazine.net/news/b/", "RAIL")))
    assert [entry.title for entry in news.collect(source, client, {}, NOW).entries] == ["AI headline"]


def test_qiita_filters_returned_tags_and_tracking():
    rows = [
        dict(id=str(index), title="記事", url=f"https://qiita.com/a/items/{index}?utm_source=x",
             created_at=NOW.isoformat(), tags=[{"name": tag}])
        for index, tag in enumerate(("生成AI", "RAIL"))
    ]
    client = Client(rows)
    source = Source("qiita", "Qiita", "news", "qiita", "https://qiita.com/api/v2/items",
                    {"tags": ["AI", "生成AI"]})
    entries = news.collect(source, client, {}, NOW).entries
    assert len(entries) == 1
    assert entries[0].url == "https://qiita.com/a/items/0"
    assert "tag:AI,生成AI" in client.calls[0][1]["query"]


def test_qiita_searches_many_tags_in_short_batches():
    tags = [f"タグ{index}" for index in range(60)]
    source = Source("qiita", "Qiita", "news", "qiita", "https://qiita.com/api/v2/items", {"tags": tags})
    rows = [
        dict(id="1", title="記事", url="https://qiita.com/a/items/1", created_at=NOW.isoformat(),
             tags=[{"name": name}])
        for name in ("タグ1", "タグ59")
    ]
    client = Client(rows)
    result = news.collect(source, client, {}, NOW)
    listed = [
        tag
        for _, params in client.calls
        for tag in params["query"].split(" created:")[0].removeprefix("tag:").split(",")
    ]
    assert len(client.calls) > 1 and listed == tags  # every tag once, in the configured order
    assert len(client.calls) == 6 and result.complete  # sixty tags, ten per search
    assert len(result.entries) == 1  # an article found by two searches is kept once


class Paged(Client):
    """Answer each requested page with its own outcome: rows, or an error to raise."""

    def __init__(self, pages):
        super().__init__(None)
        self.pages = pages

    def get(self, url, *, params=None, **kwargs):
        self.calls.append((url, params))
        outcome = self.pages[params["page"]]
        if isinstance(outcome, Exception):
            raise outcome
        headers = Message()
        headers["Link"] = '<https://qiita.com/api/v2/items?page=2>; rel="next"'
        return Response(json.dumps(outcome).encode(), headers, url, 200)


def test_qiita_keeps_earlier_pages_when_a_later_page_fails():
    source = Source("qiita", "Qiita", "news", "qiita", "https://qiita.com/api/v2/items", {"tags": ["AI"]})
    row = dict(id="1", title="記事", url="https://qiita.com/a/items/1", created_at=NOW.isoformat(),
               tags=[{"name": "AI"}])
    failed = news.collect(source, Paged({1: [row], 2: HttpError("HTTP 502", status=502)}), {}, NOW)
    assert [entry.title for entry in failed.entries] == ["記事"] and not failed.complete
    ended = news.collect(source, Paged({1: [row], 2: [], 3: [row]}), {}, NOW)
    assert len(ended.entries) == 1 and ended.complete  # an empty page ends a search


def test_model_feed_baseline_release_and_non_model_feature():
    source = Source("anthropic", "Anthropic", "models", "anthropic_models", "https://example.com/rss",
                    {"provider": "anthropic"})
    rows = _feed(
        ("Introducing Claude Opus 5.5", "https://platform.claude.com/docs#opus", ""),
        ("New tools for Claude Haiku 5.2", "https://platform.claude.com/docs#tools", ""),
    )
    initial = ai_models.collect(source, Client(rows), {}, NOW)
    assert initial.entries == []
    assert {entry.title for entry in initial.observed} == {"Claude Opus 5.5"}
    changed = ai_models.collect(
        source,
        Client(_feed(("Claude Sonnet 5.5 is now available", "https://platform.claude.com/docs#new", ""))),
        initial.state,
        NOW,
    )
    assert [entry.key for entry in changed.entries] == ["model:anthropic:claude-sonnet-5-5"]
    assert changed.entries[0].url.endswith("#new")


def test_hugging_face_exact_org_and_quantized_model_exclusion():
    source = Source("hf_qwen", "Qwen", "models", "hf_models", "https://huggingface.co/api/models",
                    {"provider": "qwen", "author": "Qwen"})
    records = [{"id": identifier, "createdAt": NOW.isoformat(), "tags": tags}
               for identifier, tags in [
                   ("Qwen/Qwen4-Base", []), ("Other/Qwen4", []),
                   ("Qwen/Qwen4-Base-FP8", []), ("Qwen/Qwen4-Base-Other", ["base_model:quantized:Qwen/Qwen4-Base"]),
               ]]
    initial = ai_models.collect(source, Client(records), {}, NOW)
    assert initial.entries == []
    assert initial.state["known_keys"] == ["model:qwen:qwen4-base"]


def test_single_openai_announcement_can_identify_two_models():
    source = Source("openai", "OpenAI", "models", "openai_models", "https://openai.com/news/rss.xml",
                    {"provider": "openai"})
    rows = _feed(("Introducing GPT‑6.2 Astra and Sol", "https://openai.com/index/gpt-6-2", ""))
    names = ai_models.collect(source, Client(rows), {"initialized": True}, NOW).entries
    assert {entry.title for entry in names} == {"GPT-6.2 Astra", "GPT-6.2 Sol"}
    assert len({entry.url for entry in names}) == 1


RANKING_CONFIGS = ("text", "webdev", "text_to_image")


def _arena_payload(count: int = 5, published: str = "2026-12-04") -> dict:
    return {"partial": False, "num_rows_total": count, "rows": [
        {"row": {"rank": rank, "model_name": f"Model {rank} (xHigh)", "category": "overall",
                 "leaderboard_publish_date": published}}
        for rank in reversed(range(1, count + 1))
    ]}


class Rankings(Client):
    """Answer each ranking's request with its own page."""

    def __init__(self, pages: dict):
        super().__init__(None)
        self.pages = pages

    def get(self, url, *, params=None, **kwargs):
        self.data = self.pages[params["config"]]
        return super().get(url, params=params, **kwargs)


def test_arena_collects_the_top_five_of_each_overall_ranking():
    source = Source("arena", "LM Arena", "benchmark", "arena", "https://example.com/filter",
                    {"configs": list(RANKING_CONFIGS), "top_n": 5})
    text = _arena_payload(published="2026-11-22")
    for item in text["rows"]:  # the dataset numbers this ranking's ranks as floats
        item["row"]["rank"] = float(item["row"]["rank"])
    client = Rankings({"text": text, "webdev": _arena_payload(),
                       "text_to_image": _arena_payload(published="2026-11-29")})
    result = benchmark.collect(source, client, NOW)
    assert [board.category for board in result.leaderboards] == list(RANKING_CONFIGS)
    assert [board.published_on for board in result.leaderboards] == [
        date(2026, 11, 22), date(2026, 12, 4), date(2026, 11, 29)
    ]
    assert all([model.rank for model in board.rows] == [1, 2, 3, 4, 5] for board in result.leaderboards)
    assert result.leaderboards[0].rows[0].name == "Model 1 (xHigh)"
    queries = [params for _, params in client.calls]
    assert [params["config"] for params in queries] == list(RANKING_CONFIGS)
    assert all(
        (params["split"], params["length"]) == ("latest", 5) and "overall" in params["where"]
        for params in queries
    )


def test_agent_top_fifteen_and_image_top_five():
    source = Source("arena", "LM Arena", "benchmark", "arena", "https://example.com/filter")
    agent = _arena_payload(count=15)
    for item in agent["rows"]:
        item["row"].update(score=0.290812, cost_per_task_p50=4.08874, session_count=9325.0)
    client = Rankings({"agent": agent, "text_to_image": _arena_payload()})
    result = benchmark.collect(source, client, NOW)
    assert [(board.category, len(board.rows)) for board in result.leaderboards] == [
        ("agent", 15), ("text_to_image", 5)
    ]
    queries = [params for _, params in client.calls]
    assert result.leaderboards[0].rows[0].agent_score == 0.290812
    assert result.leaderboards[0].rows[0].cost_per_task == 4.08874
    assert result.leaderboards[0].rows[0].session_count == 9325
    assert "'overall'" in queries[0]["where"] and queries[0]["length"] == 15
    assert "'overall'" in queries[1]["where"] and queries[1]["length"] == 5


def test_one_incomplete_ranking_omits_the_whole_section():
    source = Source("arena", "LM Arena", "benchmark", "arena", "https://example.com/filter")
    broken = _arena_payload()
    broken["partial"] = True
    pages = {"agent": _arena_payload(count=15), "text_to_image": broken}
    with pytest.raises(ValueError):
        benchmark.collect(source, Rankings(pages), NOW)


@pytest.mark.parametrize("bad_input", ["empty", "partial", "dup", "date", "fraction"])
def test_arena_rejects_incomplete_or_inconsistent_data(bad_input):
    source = Source("arena", "LM Arena", "benchmark", "arena", "https://example.com/filter")
    payload = _arena_payload()
    if bad_input == "empty":
        payload["rows"].pop()
    elif bad_input == "partial":
        payload["partial"] = True
    elif bad_input == "dup":
        payload["rows"][0]["row"]["rank"] = 1
    elif bad_input == "date":
        payload["rows"][0]["row"]["leaderboard_publish_date"] = "2026-12-05"
    else:
        payload["rows"][0]["row"]["rank"] = 2.5
    with pytest.raises(ValueError):
        benchmark.collect(source, Client(payload), NOW)


def test_kev_baseline_and_new_customer_notification():
    source = Source("cisa_kev", "CISA", "security", "cisa_kev", "https://example.com/feed")
    catalog = {"vulnerabilities": [
        {"cveID": "CVE-2026-0001", "vulnerabilityName": "First item", "dateAdded": "2026-12-05"},
    ]}
    initial = security.collect(source, Client(catalog), {}, NOW, {})
    assert initial.entries == []
    catalog["vulnerabilities"].append(
        {"cveID": "CVE-2026-0002", "vulnerabilityName": "Second item", "dateAdded": "2026-12-06"}
    )
    subsequent = security.collect(source, Client(catalog), initial.state, NOW, {})
    assert len(subsequent.entries) == 1
    assert "security:CVE-2026-0002:kev" in subsequent.entries[0].aliases


class Pages(Client):
    """Return a payload per URL suffix and record each request."""

    def __init__(self, pages):
        super().__init__(None)
        self.pages = pages

    def get(self, url, *, params=None, **kwargs):
        for suffix, data in self.pages.items():
            if url.startswith(suffix):
                self.data = data
                return super().get(url, params=params, **kwargs)
        raise AssertionError(f"unexpected request {url}")


def _cve_record(identifier, **cna):
    return {"cveMetadata": {"cveId": identifier, "state": "PUBLISHED", "dateUpdated": NOW.isoformat()},
            "containers": {"cna": cna}}


def test_selected_kev_gets_verified_cvss_even_below_the_cve_selection_threshold():
    source = Source("cve_list_v5", "CVE", "security", "cve", "https://example.com/delta.json")
    identifier = "CVE-2026-0001"
    entry = Entry("security", "cisa_kev", "Example", "https://example.com", f"security:{identifier}", NOW)
    vector = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N"
    client = Client(_cve_record(identifier, metrics=[{"cvssV3_1": {"baseScore": 5.3, "vectorString": vector}}]))
    rated, = security.fill_scores((entry,), client, source)
    assert (rated.cvss, rated.cvss_vector, rated.source) == (53, vector, entry.source)
    assert security.fill_scores((rated,), client, source) == (rated,) and len(client.calls) == 1
    assert security.fill_scores((entry,), Client({}), source) == (entry,)


def test_cve_record_carries_products_overview_and_score():
    source = Source("cve_list_v5", "CVE", "security", "cve", "https://example.com/delta.json")
    record = _cve_record(
        "CVE-2026-0001", title="Backup",
        descriptions=[{"lang": "en", "value": "English overview."}, {"lang": "ja", "value": "日本語の概要。"}],
        affected=[{"vendor": "Example", "product": "Gateway"}, {"vendor": "Example", "product": "Example Gateway"},
                  {"vendor": "n/a", "product": "Library"}],
        metrics=[{"cvssV3_1": {"baseScore": 9.8}}, {"cvssV2_0": {"baseScore": 7.5}}],
    )
    old, new = (NOW - timedelta(days=2)).isoformat(), NOW.isoformat()
    client = Pages({
        "https://example.com/delta.json": [
            {"fetchTime": new, "new": [{"cveId": "CVE-2026-0001", "dateUpdated": new}], "updated": []},
            {"fetchTime": old, "new": [], "updated": []},
        ],
        "https://raw.githubusercontent.com/": record,
    })
    entry, = security.collect(source, client, {}, NOW, {}).entries
    assert (entry.title, entry.cvss, entry.summary) == ("CVE-2026-0001", 98, "日本語の概要。")
    assert entry.products == ("Example Gateway", "Library")


def test_advisory_overview_is_plain_bounded_text():
    row = {
        "ghsa_id": "GHSA-23hp-3jrh-7fpw", "cve_id": "CVE-2026-0002", "summary": "tar: Denial of service",
        "severity": "high", "updated_at": NOW.isoformat(),
        "cvss": {"score": 8.2, "vector_string": "CVSS:3.1/AV:N/AC:H/PR:L/UI:N/S:C/C:H/I:H/A:N"},
        "description": "### Summary\n\nThe `guard` **fails** on [long input](https://example.com) "
                       + "word " * 200 + "\n\n### Details\n\nNot part of the overview.",
        "vulnerabilities": [{"package": {"ecosystem": "npm", "name": "tar"}}],
    }
    source = Source("github_advisory", "GitHub Advisory", "security", "ghsa", "https://api.github.com/advisories")
    entry, = security.collect(source, Client([row]), {}, NOW, {}).entries
    assert (entry.cvss, entry.products, entry.title) == (82, ("tar (npm)",), "tar: Denial of service")
    assert (entry.cvss_version, entry.cvss_source) == ("3.1", "GitHub Advisory Database")
    assert entry.cvss_vector == "CVSS:3.1/AV:N/AC:H/PR:L/UI:N/S:C/C:H/I:H/A:N"
    # The entry keeps the opening of the statement; the rest of the section is not the overview.
    assert entry.summary.startswith("The guard fails on long input")
    assert len(entry.summary) <= security.MAX_STATEMENT and entry.summary.endswith("…")
    assert "Not part" not in entry.summary


def test_merged_records_share_details_but_prefer_the_plain_overview():
    plain = Entry("security", "cve_list_v5", "CVE-2026-0003", "https://example.com/cve", "security:CVE-2026-0003",
                  NOW, summary="CNA overview.", products=("Example Gateway",), cvss=71, priority=(0, 0, 0, 0, 0, 71, 1))
    advisory = Entry("security", "github_advisory", "Advisory title", "https://example.com/ghsa",
                     "security:CVE-2026-0003", NOW, ("security:GHSA-23hp-3jrh-7fpw",),
                     summary="Advisory overview.", products=("Gateway (pip)",), cvss=98, priority=(0, 0, 1, 0, 0, 98, 2))
    merged, = security.merge([plain, advisory])
    assert (merged.summary, merged.cvss) == ("CNA overview.", 98)
    assert merged.products == ("Example Gateway", "Gateway (pip)")
    assert security.carries_advisory(merged) and not security.carries_advisory(security.merge([plain])[0])


def test_overview_is_the_most_concise_statement_a_source_wrote():
    long_text = "A vulnerability was found in Example Gateway 1.2.3. This affects the login form. " * 8
    # A title that is already concise wins over a long description.
    assert security._overview(long_text, "Example Gateway login bypass") == "Example Gateway login bypass"
    # The digest's own language comes first.
    assert security._overview("日本語の概要。", "Example Gateway login bypass") == "日本語の概要。"
    # Otherwise the entry keeps whole opening sentences up to its bound, and an issue shows the opening of those.
    pair = "A vulnerability was found in Example Gateway 1.2.3. This affects the login form. "
    first = "A vulnerability was found in Example Gateway 1.2.3."
    kept = security._overview(long_text)
    assert kept == pair * 4 + first and 160 < len(kept) <= security.MAX_STATEMENT
    assert security.concise(kept) == pair + first  # what the digest shows is what it showed before
    assert security._overview("word " * 60) == "word " * 59 + "word"  # short enough to keep whole
    cut = security._overview("word " * 100)
    assert len(cut) <= security.MAX_STATEMENT and cut.endswith("…") and cut.startswith("word word")
    assert len(security.concise(cut)) <= 160 and security.concise(cut).endswith("…")
    assert security._overview(None, "") == ""


def test_cve_record_prefers_a_concise_title_to_a_long_english_description():
    record = _cve_record(
        "CVE-2026-0008", title="Example Gateway Form_Login improper authentication",
        descriptions=[{"lang": "en", "value": "A vulnerability has been found in Example Gateway 1.2.3. "
                                               + "This affects the login form. " * 8}],
        metrics=[{"cvssV3_1": {"baseScore": 9.1}}],
    )
    assert _cve_entry(record).summary == "Example Gateway Form_Login improper authentication"


def _cve_entry(record: dict) -> Entry:
    source = Source("cve_list_v5", "CVE", "security", "cve", "https://example.com/delta.json")
    moment = NOW.isoformat()
    client = Pages({
        "https://example.com/delta.json": [
            {"fetchTime": moment, "new": [{"cveId": record["cveMetadata"]["cveId"], "dateUpdated": moment}],
             "updated": []},
            {"fetchTime": (NOW - timedelta(days=2)).isoformat(), "new": [], "updated": []},
        ],
        "https://raw.githubusercontent.com/": record,
    })
    entry, = security.collect(source, client, {}, NOW, {}).entries
    return entry


def test_one_cvss_version_is_published_and_its_provider_is_named():
    record = _cve_record(
        "CVE-2026-0004",
        metrics=[{"cvssV3_1": {"baseScore": 9.8, "vectorString": "CVSS:3.1/AV:N/AC:L"}},
                 {"cvssV2_0": {"baseScore": 10, "vectorString": "AV:N/AC:L/Au:N/C:C/I:C/A:C"}}],
    )
    record["containers"]["cna"]["providerMetadata"] = {"shortName": "Example CNA"}
    record["containers"]["adp"] = [
        {"providerMetadata": {"shortName": "Other-ADP"},
         "metrics": [{"cvssV4_0": {"baseScore": 7.6, "vectorString": "CVSS:4.0/AV:N/AC:H"}}]},
        {"providerMetadata": {"shortName": "CISA-ADP"},
         "metrics": [{"cvssV4_0": {"baseScore": 8.1, "vectorString": "CVSS:4.0/AV:N/AC:L"}}]},
    ]
    entry = _cve_entry(record)
    # The newest version wins over higher scores of older versions; the highest score of that
    # version names the provider that published it.
    assert (entry.cvss_version, entry.cvss, entry.cvss_source) == ("4.0", 81, "CISA-ADP")
    assert entry.cvss_vector == "CVSS:4.0/AV:N/AC:L" and entry.priority[2] == 0

    only_old = _cve_entry(_cve_record(
        "CVE-2026-0005", metrics=[{"cvssV2_0": {"version": "2.0", "baseScore": 7.5}}],
    ))
    assert (only_old.cvss, only_old.cvss_version, only_old.cvss_source) == (75, "2.0", "")
    assert security._vector("CVSS:3.1/AV:N<script>") == ""
    long_vector = (
        "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N"
        "/E:A/CR:H/IR:H/AR:H/MAV:N/MAC:L/MAT:N/MPR:N/MUI:N"
    )
    assert len(long_vector) > 100 and security._vector(long_vector) == long_vector


def test_merged_records_keep_one_cvss_version_for_display_and_ranking():
    plain = Entry("security", "cve_list_v5", "CVE-2026-0006", "https://example.com/cve", "security:CVE-2026-0006",
                  NOW, cvss=100, cvss_version="2.0", cvss_source="Example CNA", priority=(0, 0, 1, 0, 0, 100, 1))
    advisory = Entry("security", "github_advisory", "Advisory title", "https://example.com/ghsa",
                     "security:CVE-2026-0006", NOW, ("security:GHSA-23hp-3jrh-7fpw",), cvss=82, cvss_version="3.1",
                     cvss_source="GitHub Advisory Database", priority=(0, 0, 0, 0, 0, 82, 2))
    merged, = security.merge([plain, advisory])
    assert (merged.cvss, merged.cvss_version, merged.cvss_source) == (82, "3.1", "GitHub Advisory Database")
    # Ranking follows the published rating instead of the maximum across versions.
    assert merged.priority == (0, 0, 0, 0, 0, 82, 2)
    state = security.advisory(merged)
    assert state.identifier == "CVE-2026-0006" and not state.kev
    assert state.advisory_url == "https://github.com/advisories/GHSA-23hp-3jrh-7fpw"
    assert state.record == "https://www.cve.org/CVERecord?id=CVE-2026-0006"
