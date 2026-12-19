"""Gemini translation of Security News: what is sent, what is kept, and when English stays."""

import argparse
import itertools
import json
import shutil
from dataclasses import replace
from datetime import datetime, timedelta
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request
from zoneinfo import ZoneInfo

import pytest
import yaml

from src import state, translation
from src.config import Config, Source, load_config
from src.formatters.common import facts
from src.formatters.markdown import embed_text
from src.http import HttpClient, HttpError, Response, _Redirect
from src.main import COLLECTORS, ROOT, _prepare, _translator, prepare_issue
from src.models import UTC, Collection, Digest, Entry

NOW = datetime(2026, 12, 7, tzinfo=UTC)
KEY = "test-key-that-must-stay-out-of-logs"
MODEL = "gemini-3.8-flash"
LITE = "gemini-3.5-flash-lite"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
XERTE = ("Xerte Online Toolkits",)
MEMPHIS = ("Memphis",)
GATEWAY = ("Example Gateway",)
# Published CVE descriptions, as an issue shows them.
UPLOAD = (
    "Xerte Online Toolkits before 3.13.8 and 3.14.1 allows unauthenticated attackers to upload "
    "PHP code via website_code/php/import/import.php."
)
UPLOAD_JA = (
    "Xerte Online Toolkits 3.13.8未満および3.14.1は、website_code/php/import/import.php経由で"
    "認証なしの攻撃者がPHPコードをアップロードできる。"
)
PASSWORD = (
    "Memphis through 1.4.4 allows unauthenticated attackers to gain administrative access "
    "when ROOT_PASSWORD is unset."
)
PASSWORD_JA = (
    "Memphis 1.4.4以前には、ROOT_PASSWORDが未設定の場合に認証なしの攻撃者が管理者権限を"
    "取得できる脆弱性が存在する。"
)
BYPASS = (
    "MeterSphere 3.6.4-lts through 3.6.10-lts allows unauthenticated attackers to log in "
    "using only a valid accessKey in ApiKeyHandler.getUser."
)
BYPASS_JA = (
    "MeterSphere 3.6.4-ltsから3.6.10-ltsには、ApiKeyHandler.getUserの脆弱性があり、"
    "有効なaccessKeyだけで認証なしの攻撃者がログインできる。"
)


def _reply(*texts: str) -> bytes:
    return json.dumps({"candidates": [{
        "content": {"parts": [{"text": json.dumps(list(texts), ensure_ascii=False)}]}, "finishReason": "STOP",
    }]}).encode("utf-8")


class Gemini:
    """What reached the API, and the reply it gives."""

    def __init__(self, *texts: str, payload: bytes | None = None, error: Exception | None = None):
        self.calls = []
        self.payload = _reply(*texts) if payload is None else payload
        self.error = error

    def post(self, url, *, body, headers=None, max_bytes=None, timeout=None) -> Response:
        self.calls.append({"url": url, "body": body, "headers": dict(headers or {}),
                           "max_bytes": max_bytes, "timeout": timeout})
        if self.error:
            raise self.error
        return Response(self.payload, Message(), url, 200)

    def sent(self) -> list[str]:
        """The overviews of the last request, as Gemini received them."""
        return _asked(self)[-1]


class Rounds(Gemini):
    """Answers each request with the next of its replies, in the order they come."""

    def __init__(self, *rounds: tuple[str, ...]):
        super().__init__()
        self.rounds = rounds

    def post(self, url, **kwargs) -> Response:
        self.payload = _reply(*self.rounds[len(self.calls)])
        return super().post(url, **kwargs)


def _asked(gemini: Gemini) -> list[list[str]]:
    """What each request asked for, in order: its last turn, without the exchange it opens with."""
    return [
        json.loads(json.loads(call["body"])["contents"][-1]["parts"][0]["text"]) for call in gemini.calls
    ]


def _recorded(
    gemini: Gemini, key: str = KEY, models: tuple[str, ...] = (MODEL,), pauses: list | None = None
):
    """A translator that records its log lines and, when asked for, the pauses it asks for."""
    events = []
    return translation.Translator(
        gemini, key=key, models=models, timeout=60,
        log=lambda event, **fields: events.append((event, fields)),
        sleep=pauses.append if pauses is not None else lambda seconds: None,
    ), events


def _report(events: list) -> list:
    """The outcome of a request; each translation it accepted is reported on its own."""
    return [event for event in events if event[0] != "translation_item"]


def _outcome(events: list) -> list:
    """What came of asking, without the turns each model had."""
    return [event for event in events if event[0] not in {"translation_item", "translation_unanswered"}]


def _cve(number: int, summary: str, products: tuple[str, ...] = ()) -> Entry:
    identifier = f"CVE-2026-{number:04d}"
    return Entry(
        "security", "cve_list_v5", identifier, f"https://www.cve.org/CVERecord?id={identifier}",
        f"security:{identifier}", NOW, priority=(0, 0, 1, 0, 0, 96, 1), summary=summary, products=products,
        cvss=96, cvss_version="3.1", cvss_source="Example CNA",
        cvss_vector="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
    )


def _news(index: int) -> Entry:
    return Entry("news", "zenn_1", f"記事 {index}", f"https://zenn.dev/a/articles/{index}", f"n:{index}", NOW)


def _release(title: str, number: int = 1, key: str | None = None) -> Entry:
    url = f"https://blog.github.com/changelog/{number}"
    return Entry("releases", "github_changelog", title, url, key or f"url:{url}", NOW)


# Two titles of GitHub's changelog.
DOCKER = "Dependabot self-hosted runners will require Docker 23+"
DOCKER_JA = "DependabotのセルフホストランナーにはDocker 23以降が必要になります"
BILLING = "Billing contact email verification is now available"
BILLING_JA = "請求連絡先メールアドレスの確認が利用可能になりました"


def test_the_key_travels_in_a_request_header_only():
    gemini = Gemini(UPLOAD_JA)
    translator, events = _recorded(gemini)
    translator.localize((_cve(1, UPLOAD, XERTE),))
    call = gemini.calls[-1]
    assert call["url"] == URL and call["timeout"] == 60
    assert call["headers"] == {"x-goog-api-key": KEY, "Content-Type": "application/json"}
    assert call["max_bytes"] == translation.MAX_RESPONSE_BYTES
    # Neither the URL, the body nor a log line carries the key.
    assert KEY not in call["url"] and KEY not in call["body"].decode("utf-8")
    assert all(KEY not in json.dumps(fields) for _, fields in events)

    request = json.loads(call["body"])
    assert request["generationConfig"] == {
        "temperature": 0, "maxOutputTokens": translation.MAX_OUTPUT_TOKENS,
        "responseMimeType": "application/json", "responseSchema": {"type": "ARRAY", "items": {"type": "STRING"}},
    }
    assert request["contents"][-1:] == [{
        "role": "user", "parts": [{"text": json.dumps([UPLOAD], ensure_ascii=False)}],
    }]
    assert "補足・推測せず" in request["systemInstruction"]["parts"][0]["text"]


def test_english_overviews_are_translated_and_japanese_ones_are_left_alone():
    japanese = _cve(1, "Example Gateway に脆弱性が存在します。", GATEWAY)
    english = _cve(2, UPLOAD, XERTE)
    bare = _cve(4, "")  # nothing to translate: the issue shows the CVE ID alone
    gemini = Gemini(UPLOAD_JA)
    translator, events = _recorded(gemini)

    result = translator.localize((japanese, _news(3), english, bare))

    # One request carries every English overview of the issue, and nothing else.
    assert gemini.sent() == [UPLOAD]
    assert result == (japanese, _news(3), replace(english, summary_ja=UPLOAD_JA), bare)
    assert result[2].summary == UPLOAD  # the original stays saved beside its translation
    assert events == [
        ("translation_item", {"id": "CVE-2026-0002", "source": UPLOAD, "japanese": UPLOAD_JA}),
        ("translation_ok", {"category": "security", "model": MODEL, "translated": 1, "rejected": 0}),
    ]


def test_nothing_is_requested_without_an_english_overview():
    gemini = Gemini()
    translator, events = _recorded(gemini)
    entries = (_cve(1, "Example Gateway に脆弱性が存在します。"), _cve(2, ""), _news(3))
    assert translator.localize(entries) == entries and gemini.calls == []
    assert events == [("translation_skipped", {"reason": "nothing_to_translate"})]


def test_english_release_titles_are_asked_about_on_their_own_after_the_overviews():
    vulnerability = _cve(1, UPLOAD, XERTE)
    docker, billing = _release(DOCKER, 1), _release(BILLING, 2)
    # A GitHub Release names its repository and version, and a Japanese title needs no translation.
    tag = _release("python/cpython v3.15.3", 3, key="release:python/cpython:v3.15.3")
    japanese = _release("GitHub Actions：ワークフローの保存期間が変わります", 4)
    gemini = Rounds((UPLOAD_JA,), (DOCKER_JA, BILLING_JA))
    translator, events = _recorded(gemini)

    result = translator.localize((docker, vulnerability, tag, billing, japanese, _news(5)))

    # Two requests: the overviews first, then the titles alone. Neither carries what has nothing to translate.
    assert _asked(gemini) == [[UPLOAD], [DOCKER, BILLING]]
    instructions = [json.loads(call["body"])["systemInstruction"]["parts"][0]["text"] for call in gemini.calls]
    assert "脆弱性情報の英日翻訳者" in instructions[0] and "Changelog" in instructions[1]
    assert all(call["headers"]["x-goog-api-key"] == KEY for call in gemini.calls)
    # Each request opens with examples tailored to the text being translated.
    turns = json.loads(gemini.calls[1]["body"])["contents"]
    assert [turn["role"] for turn in turns] == ["user", "model", "user"]
    assert json.loads(turns[0]["parts"][0]["text"]) == list(translation.TITLE_EXAMPLES[0])
    assert json.loads(turns[1]["parts"][0]["text"]) == list(translation.TITLE_EXAMPLES[1])
    assert [turn["role"] for turn in json.loads(gemini.calls[0]["body"])["contents"]] == ["user", "model", "user"]
    assert result == (
        replace(docker, title_ja=DOCKER_JA), replace(vulnerability, summary_ja=UPLOAD_JA), tag,
        replace(billing, title_ja=BILLING_JA), japanese, _news(5),
    )
    assert result[0].title == DOCKER  # the original stays saved beside its translation
    # The Japanese the dry run prints, beside its English, in the order of the requests.
    assert [(fields["id"], fields["japanese"]) for event, fields in events if event == "translation_item"] == [
        ("CVE-2026-0001", UPLOAD_JA), (DOCKER, DOCKER_JA), (BILLING, BILLING_JA),
    ]
    assert _report(events) == [
        ("translation_ok", {"category": "security", "model": MODEL, "translated": 1, "rejected": 0}),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 2, "rejected": 0}),
    ]


def test_titles_are_translated_when_the_issue_has_no_overview_to_translate():
    gemini = Gemini(DOCKER_JA)
    translator, events = _recorded(gemini)
    assert translator.localize((_release(DOCKER),))[0].title_ja == DOCKER_JA
    assert _asked(gemini) == [[DOCKER]]
    assert _report(events) == [
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 1, "rejected": 0}),
    ]


def test_titles_are_still_translated_when_no_model_answers_about_the_overviews():
    class Refused(Rounds):
        def post(self, url, **kwargs) -> Response:
            if not self.calls and not getattr(self, "refused", False):
                self.refused = True
                raise HttpError("HTTP 400", status=400)
            return super().post(url, **kwargs)

    gemini = Refused((DOCKER_JA,))
    translator, events = _recorded(gemini)
    result = translator.localize((_cve(1, UPLOAD, XERTE), _release(DOCKER)))
    assert result == (_cve(1, UPLOAD, XERTE), replace(_release(DOCKER), title_ja=DOCKER_JA))
    assert _report(events) == [
        ("translation_unanswered", {"model": MODEL, "reason": "HTTP 400"}),
        ("translation_failed", {"category": "security", "reason": "HTTP 400"}),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 1, "rejected": 0}),
    ]


# What a title states, what Gemini answered, and why that answer cannot stand in for it.
CHANGED_TITLES = [
    (DOCKER, DOCKER, "not_japanese"),
    (DOCKER, "Dockerが必要。", "length"),  # a fragment, not a translation
    (BILLING, "請求連絡先メールアドレスの確認が利用可能になりました。" + "設定ページから請求情報を確認できます。" * 8,
     "length"),  # a paragraph where the title had one statement
    (DOCKER, "**DependabotのセルフホストランナーにはDocker 23以降が必要になります**", "markup"),
    (BILLING, "請求連絡先メールアドレスの確認が利用可能になりました（https://example.com/ を参照）", "markup"),
    # A product name the title states is gone from the Japanese.
    ("Secret scanning for GitHub Actions workflow logs is generally available",
     "ワークフローログのシークレットスキャンが一般提供開始", "identifier"),
    # A version the title states did not survive.
    ("Dependabot will require Docker Engine 23.0.0 or later", "DependabotにはDocker 23以降が必要になります", "identifier"),
]
TRANSLATED_TITLES = [
    (DOCKER, DOCKER_JA),
    (BILLING, BILLING_JA),
    (BILLING, "請求連絡先メールアドレスの確認が利用可能になりました。"),  # a closing period is not kept
    ("Secret scanning for GitHub Actions workflow logs is generally available",
     "GitHub Actionsワークフローログのsecret scanningが一般提供されました"),
    ("Dependabot will require Docker Engine 23.0.0 or later", "DependabotにはDocker Engine 23.0.0以降が必要になります"),
    ("Copilot usage metrics API adds user pull request activity",
     "Copilotの使用状況メトリクスAPIにユーザーのプルリクエスト活動が追加されました"),
]


@pytest.mark.parametrize(("title", "reply", "reason"), CHANGED_TITLES)
def test_a_title_translation_that_disagrees_with_its_source_keeps_english(title, reply, reason):
    gemini = Gemini(reply)
    translator, events = _recorded(gemini)
    assert translator.localize((_release(title),)) == (_release(title),)
    # An answer that cannot stand in for its title is asked for again; this one keeps costing the same,
    # and the title stays English.
    assert len(gemini.calls) == translation.TITLE_ASKS
    assert _report(events) == [
        ("translation_rejected", {"id": title, "reason": reason, "source": title, "japanese": reply.rstrip("。")}),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 0, "rejected": 1}),
    ] * translation.TITLE_ASKS


@pytest.mark.parametrize(("title", "reply"), TRANSLATED_TITLES)
def test_a_title_translation_that_keeps_the_names_and_versions_of_its_source_is_accepted(title, reply):
    translator, events = _recorded(Gemini(reply))
    assert translator.localize((_release(title),))[0].title_ja == reply.rstrip("。")
    assert _report(events) == [
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 1, "rejected": 0}),
    ]


def test_a_title_sent_back_in_english_is_asked_for_again_until_it_translates():
    gemini = Rounds((DOCKER, BILLING), (DOCKER_JA, BILLING), (BILLING_JA,))
    translator, events = _recorded(gemini)
    result = translator.localize((_release(DOCKER, 1), _release(BILLING, 2)))
    assert [entry.title_ja for entry in result] == [DOCKER_JA, BILLING_JA]
    # Each later ask carries the titles that are still English, and nothing else.
    assert _asked(gemini) == [[DOCKER, BILLING], [DOCKER, BILLING], [BILLING]]
    def untranslated(title: str) -> tuple:
        return "translation_rejected", {"id": title, "reason": "not_japanese", "source": title, "japanese": title}

    assert _report(events) == [
        untranslated(DOCKER), untranslated(BILLING),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 0, "rejected": 2}),
        untranslated(BILLING),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 1, "rejected": 1}),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 1, "rejected": 0}),
    ]
    # Each later ask is made with more freedom: asked again as before, the model repeats its English.
    temperatures = [json.loads(call["body"])["generationConfig"]["temperature"] for call in gemini.calls]
    assert temperatures == [0.0, 0.4, 0.8]


def test_an_overview_sent_back_in_english_is_not_asked_for_again():
    gemini = Gemini(UPLOAD)
    translator, events = _recorded(gemini)
    assert translator.localize((_cve(1, UPLOAD, XERTE),)) == (_cve(1, UPLOAD, XERTE),)
    assert len(gemini.calls) == 1


EXPIRED = "New GitHub Apps and OAuth apps require expiring user tokens"
EXPIRED_JA = "新しいGitHub AppsとOAuth appsには期限のあるユーザートークンが必要になります"


def test_a_rejected_title_costs_the_others_nothing_and_is_asked_for_again():
    gemini = Rounds((DOCKER_JA, "請求が必要です。", EXPIRED_JA), (BILLING_JA,))
    translator, events = _recorded(gemini)
    result = translator.localize((_release(DOCKER, 1), _release(BILLING, 2), _release(EXPIRED, 3)))
    assert [entry.title_ja for entry in result] == [DOCKER_JA, BILLING_JA, EXPIRED_JA]
    assert _asked(gemini) == [[DOCKER, BILLING, EXPIRED], [BILLING]]
    # "請求が必要です。" says far less than BILLING does.
    assert _report(events) == [
        ("translation_rejected", {"id": BILLING, "reason": "length", "source": BILLING, "japanese": "請求が必要です"}),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 2, "rejected": 1}),
        ("translation_ok", {"category": "releases", "model": MODEL, "translated": 1, "rejected": 0}),
    ]


def test_an_api_error_leaves_every_english_title_as_it_is():
    gemini = Gemini(error=HttpError("HTTP 503", status=503))
    translator, events = _recorded(gemini)
    entries = (_release(DOCKER, 1), _release(BILLING, 2))
    assert translator.localize(entries) == entries
    assert _report(events)[-1] == ("translation_failed", {"category": "releases", "reason": "HTTP 503"})


def test_the_key_comes_from_the_environment_and_no_log_shows_it(monkeypatch, capsys):
    gemini = Gemini(UPLOAD_JA)
    config = load_config(ROOT / "config")
    monkeypatch.delenv(translation.KEY_VARIABLE, raising=False)
    entries = (_cve(1, UPLOAD),)

    assert _translator(config, gemini).localize(entries) == entries and gemini.calls == []
    monkeypatch.setenv(translation.KEY_VARIABLE, KEY)
    assert _translator(config, gemini).localize(entries)[0].summary_ja == UPLOAD_JA
    assert gemini.calls[-1]["headers"]["x-goog-api-key"] == KEY
    logged = capsys.readouterr().err
    assert '"translation_skipped"' in logged and '"no_key"' in logged and '"translation_ok"' in logged
    assert KEY not in logged


@pytest.mark.parametrize(("error", "requests"), [
    (HttpError("HTTP 400", status=400), 1), (HttpError("HTTP 403", status=403), 1),
    (HttpError("HTTP 429", status=429), translation.MAX_ROUNDS),
    (HttpError("HTTP 503", status=503), translation.MAX_ROUNDS),
    (HttpError("HTTP read failed (URLError)"), translation.MAX_ROUNDS),
    (OSError("connection reset"), 1),
])
def test_an_api_error_keeps_every_english_overview(error, requests):
    gemini = Gemini(error=error)
    pauses = []
    translator, events = _recorded(gemini, pauses=pauses)
    entries = (_cve(1, UPLOAD), _cve(2, PASSWORD))
    assert translator.localize(entries) == entries
    # A refused key or request is not worth asking twice. A busy or unreachable
    # service is asked again after a pause, until the rounds run out.
    assert len(gemini.calls) == requests and len(pauses) == requests - 1
    assert _report(events)[-1][0] == "translation_failed"
    assert KEY not in json.dumps(events)


def test_the_log_names_what_the_api_reported_and_never_the_key():
    explanation = json.dumps({"error": {
        "code": 503, "status": "UNAVAILABLE", "message": f"The model is overloaded. Key {KEY}.",
    }}).encode("utf-8")
    translator, events = _recorded(Gemini(error=HttpError("HTTP 503", status=503, body=explanation)))
    assert translator.localize((_cve(1, UPLOAD),)) == (_cve(1, UPLOAD),)
    refused = "HTTP 503 UNAVAILABLE The model is overloaded. Key ***."
    assert _report(events) == [
        ("translation_unanswered", {"model": MODEL, "reason": refused}),
    ] * translation.MAX_ROUNDS + [("translation_failed", {"category": "security", "reason": refused})]
    # Any other error document is named by its opening words.
    for body, reason in ((b"", "HTTP 400"), (b"<html>Bad Request</html>",
                          "HTTP 400 <html>Bad Request</html>"),
                         (b'{"error": "busy"}', 'HTTP 400 {"error": "busy"}'),
                         (b'[]', "HTTP 400 []")):
        translator, events = _recorded(Gemini(error=HttpError("HTTP 400", status=400, body=body)))
        translator.localize((_cve(1, UPLOAD),))
        assert _report(events) == [("translation_unanswered", {"model": MODEL, "reason": reason}),
                                   ("translation_failed", {"category": "security", "reason": reason})]


@pytest.mark.parametrize("payload", [
    b"<html>quota exceeded</html>", b"", b"{}", b'{"candidates": []}',
    b'{"promptFeedback": {"blockReason": "SAFETY"}, "candidates": []}',
    b'{"candidates": [{"content": {"parts": [{"text": "[1]"}]}, "finishReason": "STOP"}]}',
    b'{"candidates": [{"content": {"parts": [{"text": "{\\"a\\": 1}"}]}, "finishReason": "STOP"}]}',
    b'{"candidates": [{"content": {"parts": [{"text": "\\"answer\\""}]}, "finishReason": "STOP"}]}',
    b'{"candidates": [{"content": {"parts": [{"text": "\\"ok\\""}]}, "finishReason": "MAX_TOKENS"}]}',
    b'{"candidates": [{"content": {"parts": [{"text": "\\"ok\\""}]}}]}',
    b'{"candidates": [{"content": {}}]}',
    '{"candidates": [{"content": {"parts": [{"text": "訳文"}]}}]}'.encode("utf-8"),
])
def test_a_malformed_or_incomplete_reply_keeps_english(payload):
    translator, events = _recorded(Gemini(payload=payload))
    entries = (_cve(1, UPLOAD),)
    assert translator.localize(entries) == entries
    # A reply that came back whole but cannot be read is not worth asking for twice.
    assert [event for event, _ in events] == ["translation_unanswered", "translation_failed"]
    assert events[0][1]["model"] == MODEL and events[0][1]["reason"] == events[1][1]["reason"]


@pytest.mark.parametrize("texts", [(), (UPLOAD_JA, PASSWORD_JA)])
def test_a_reply_with_another_number_of_items_than_requested_keeps_english(texts):
    translator, events = _recorded(Gemini(*texts))
    assert translator.localize((_cve(1, UPLOAD),)) == (_cve(1, UPLOAD),)
    assert _report(events) == [
        ("translation_unanswered", {"model": MODEL, "reason": "reply does not match the request"}),
        ("translation_failed", {"category": "security", "reason": "reply does not match the request"}),
    ]


def test_a_reply_may_come_in_a_code_fence():
    fenced = "```json\n" + json.dumps([UPLOAD_JA], ensure_ascii=False) + "\n```"
    payload = json.dumps({"candidates": [{"content": {"parts": [{"text": fenced}]}, "finishReason": "STOP"}]})
    translator, _ = _recorded(Gemini(payload=payload.encode("utf-8")))
    assert translator.localize((_cve(1, UPLOAD),))[0].summary_ja == UPLOAD_JA


LONG = (
    "Xerte Online Toolkits 3.13.8未満および3.14.1は、website_code/php/import/import.php経由で認証なしの攻撃者が"
    "PHPコードをアップロードできる。この脆弱性は遠隔から悪用可能で、攻撃者がサーバー上で任意のスクリプトを"
    "実行できるほか、機密情報の漏えいやサイト全体の改ざんにもつながるおそれがある。"
)
# What the source states, what Gemini answered, and why that answer cannot stand in for it.
CHANGED = [
    (XERTE, UPLOAD, "Xerte Online Toolkits 3.13.8未満には、認証なしの攻撃者がPHPコードをアップロードできる。",
     "identifier"),  # dropped "3.14.1" and the path
    (XERTE, UPLOAD, "Xerte Online Toolkitsに脆弱性がある。", "identifier"),  # dropped every version and the path
    (XERTE, UPLOAD, "脆弱性が存在する。", "length"),  # a summary, not a translation
    (XERTE, UPLOAD, LONG, "length"),  # longer than an issue shows of one overview
    (XERTE, UPLOAD, UPLOAD, "not_japanese"),
    (XERTE, UPLOAD, UPLOAD_JA.replace("認証なし", "認証済み"), "authentication"),
    (XERTE, UPLOAD, "Xerte Online Toolkits 3.13.8未満および3.14.1は、website_code/php/import/import.php経由で"
                    "**認証なしの攻撃者**がPHPコードをアップロードできる。", "markup"),
    (XERTE, UPLOAD, "Xerte Online Toolkits 3.13.8未満および3.14.1には脆弱性がある（https://evil.example/ を参照）。",
     "markup"),
    (GATEWAY, "Example Gateway before 2.0.1 allows attackers to read files. CVE-2026-0001 is related.",
     "Example Gateway 2.0.1以前は攻撃者がファイルを読める。CVE-2026-0002が関連する。", "identifier"),
    (GATEWAY, "Example Gateway before 2.0.1 allows attackers to read files.",
     "サンプルゲートウェイ 2.0.1以前は攻撃者がファイルを読める。", "product"),  # renamed the product
    # A catalogue title such as CVE-2026-145858's: the model number has to survive the translation.
    ((), "Edimax BR-6288ACL mp os command injection", "Edimax BR-6208ACL mp OSコマンドインジェクション",
     "identifier"),
    # CVE-2026-125690's title: the kind of weakness is gone when its acronym is neither kept nor written out.
    ((), "Critical RCE Vulnerability in Teamviewer Clients", "Teamviewerクライアントにおける重大な脆弱性",
     "identifier"),
]
# Translations that keep every name, version and identifier the source states.
FAITHFUL = [
    (XERTE, UPLOAD, UPLOAD_JA),
    (MEMPHIS, PASSWORD, PASSWORD_JA),
    ((), BYPASS, BYPASS_JA),
    (("A2Reviews",), "The A2Reviews WordPress plugin before 1.3.0 relies on an authorization code "
                     "that is empty or absent in the default state.",
     "A2Reviews WordPressプラグイン1.3.0以前は、既定の状態では空または存在しない認可コードに依存している。"),
    (("WP-BusinessDirectory",), "The WP-BusinessDirectory plugin through 4.0.2 does not perform "
                                "authorization or nonce checks, allowing unauthenticated attackers "
                                "to reassign ownership.",
     "WP-BusinessDirectoryプラグイン4.0.2以前は認可とノンスの確認を行わず、認証なしの攻撃者が"
     "所有者を再割り当てできる。"),
    (("Jooan JA-A12", "Jooan JA-A5B"), "Jooan JA-A12 IP cameras (firmware 009_20171107) and JA-A5B IP cameras "
                                       "(firmware 05.02.31.40) contain an unauthenticated remote code "
                                       "execution vulnerability.",
     "Jooan JA-A12 IPカメラ（ファームウェア009_20171107）とJA-A5B IPカメラ（ファームウェア05.02.31.40）には、"
     "認証なしのリモートコード実行の脆弱性が存在する。"),
    ((), "An issue in Node.js 18.20.5 and 20.16 allows XSS via the a.m. endpoint at "
         "https://example.com/x.",
     "Node.js 18.20.5および20.16の問題により、https://example.com/x のエンドポイント経由のXSSが可能になる。"),
    ((), "An issue was discovered in U.S. models, e.g. one with a SHA-256 hash of "
         "5f4dcc3b5aa765d61d8327deb882cf99.",
     "米国の機種に問題が発見された。例として、SHA-256のハッシュが5f4dcc3b5aa765d61d8327deb882cf99の"
     "機種がある。"),
    ((), "Attackers can POST a crafted template…", "攻撃者は細工したテンプレートをPOSTできる…"),
    # A catalogue title reads as Japanese with katakana and kanji alone.
    ((), "Edimax BR-6288ACL mp os command injection", "Edimax BR-6288ACL mp OSコマンドインジェクション"),
    # CVE-2026-125690's title, with its acronym kept and with it written out in Japanese.
    ((), "Critical RCE Vulnerability in Teamviewer Clients",
     "Teamviewerクライアントにおける重大なRCE脆弱性"),
    ((), "TeamViewer Full Client — Critical RCE Vulnerability in Teamviewer Clients",
     "TeamViewer Full Client — Teamviewerクライアントにおける重大なリモートコード実行の脆弱性"),
    # An overview that does not name its product is shown with the product in front of it.
    (GATEWAY, "An issue in Node.js 18.20.5 and 20.16 allows XSS via the a.m. endpoint.",
     "Example Gateway — Node.js 18.20.5および20.16の問題により、XSSが可能になる。"),
]


@pytest.mark.parametrize(("products", "source", "reply", "reason"), CHANGED)
def test_a_reply_that_disagrees_with_its_source_keeps_english(products, source, reply, reason):
    translator, events = _recorded(Gemini(reply))
    assert translator.localize((_cve(1, source, products),)) == (_cve(1, source, products),)
    assert _report(events) == [
        ("translation_rejected", {"id": "CVE-2026-0001", "reason": reason, "source": source, "japanese": reply}),
        ("translation_ok", {"category": "security", "model": MODEL, "translated": 0, "rejected": 1}),
    ]


@pytest.mark.parametrize(("products", "source", "reply"), FAITHFUL)
def test_a_translation_that_keeps_names_versions_and_identifiers_is_accepted(products, source, reply):
    entry = _cve(1, source, products)
    gemini = Gemini(reply)
    translator, events = _recorded(gemini)
    assert translator.localize((entry,))[0].summary_ja == reply
    assert _report(events) == [("translation_ok", {"category": "security", "model": MODEL, "translated": 1, "rejected": 0})]
    assert gemini.sent() == [source]


@pytest.mark.parametrize(("products", "source", "reply", "expected"), (
    (
        ("Example Gateway and Example Console", "Example Gateway", "Example Console"),
        "Example Gateway and Example Console contain an authorization issue.",
        "Example GatewayおよびExample Consoleには認可の問題がある。",
        "Example GatewayおよびExample Consoleには認可の問題がある。",
    ),
    (
        ("example.com Acme Widgets extension for Joomla",),
        "Joomla Extension - example.com - An input validation issue in Acme Widgets 3.0.0-3.0.5.",
        "Joomla拡張機能のAcme Widgets（example.com）3.0.0から3.0.5までに入力検証の問題がある。",
        "Joomla拡張機能のAcme Widgets（example.com）3.0.0から3.0.5までに入力検証の問題がある。",
    ),
    (
        ("Example Suite 2.25", "feast (pip)"),
        "Feast: feast: unsafe deserialization.",
        "Feast: feast: 安全でないデシリアライズが行われる。",
        "Feast：安全でないデシリアライズが行われる。",
    ),
))
def test_security_translates_connectors_and_version_ranges_without_repeating_the_product(
    products, source, reply, expected,
):
    gemini = Gemini(reply)
    translator, _ = _recorded(gemini)
    translated, = translator.localize((_cve(1, source, products),))
    assert gemini.sent() == [source]
    assert translated.summary_ja == expected
    assert facts(translated).overview == expected


# One opening sentence of 174 characters: too long for an issue's line, short enough for its Japanese.
WHOLE = (
    "Memphis through 1.4.4 contains a hardcoded default root password vulnerability that allows "
    "unauthenticated attackers to gain administrative access when ROOT_PASSWORD is unset."
)
WHOLE_JA = (
    "Memphis 1.4.4以前には、ROOT_PASSWORDが未設定の場合に認証なしの攻撃者が管理者権限を取得できる、"
    "ハードコードされたデフォルトのrootパスワードの脆弱性が存在する。"
)


def test_long_japanese_translation_survives_the_short_preview_limit():
    source = (
        "Example Suite contains an OS command injection vulnerability in the Audio, Web and Video Conferencing "
        "(AWV) component that could allow an authenticated remote attacker with administrative privileges to "
        "execute arbitrary commands within the context of the system due to improper handling of user-controlled input."
    )
    japanese = (
        "Example SuiteのAudio, Web and Video Conferencing（AWV）コンポーネントにOSコマンドインジェクションの"
        "脆弱性が含まれており、ユーザーにより制御された入力の不適切な取り扱いにより、管理者の権限を持つ認証された"
        "リモートの攻撃者がシステムのコンテキスト内で任意のコマンドを実行するおそれがある。"
    )
    assert 160 < len(japanese) <= len(source)
    translator, _ = _recorded(Gemini(japanese))
    result, = translator.localize((_cve(1, source, ("Example Suite",)),))
    assert facts(result).overview == japanese


def test_a_sentence_the_issue_cuts_is_translated_whole():
    entry = _cve(1, WHOLE, MEMPHIS)
    assert len(WHOLE) > 160 and facts(entry).overview.endswith("administrative access when…")
    gemini = Gemini(WHOLE_JA)
    translator, events = _recorded(gemini)

    localized, = translator.localize((entry,))

    # The condition the English line drops is still in what Gemini was given, so it is in the Japanese.
    assert gemini.sent() == [WHOLE] and len(WHOLE_JA) <= 160
    assert facts(localized).overview == WHOLE_JA
    assert events == [
        ("translation_item", {"id": "CVE-2026-0001", "source": WHOLE, "japanese": WHOLE_JA}),
        ("translation_ok", {"category": "security", "model": MODEL, "translated": 1, "rejected": 0}),
    ]


def test_a_whole_sentence_too_long_for_its_japanese_to_fit_is_left_as_the_cut_the_issue_shows():
    vast = " ".join(["word"] * 70) + "."
    entry = _cve(1, vast)
    gemini = Gemini("単語が並んでいる。")
    translator, _ = _recorded(gemini)
    translator.localize((entry,))
    assert gemini.sent() == [facts(entry).overview] and gemini.sent()[0].endswith("…")


def test_a_cut_saved_by_older_code_is_translated_as_it_is():
    # Issues prepared before entries kept whole sentences hold the cut alone.
    legacy = "Attackers can send a signature header lacking the '|' separator to skip secretKey…"
    gemini = Gemini("攻撃者は、'|'区切りを欠く署名ヘッダーを送ってsecretKeyを省略できる…")
    translator, _ = _recorded(gemini)
    assert translator.localize((_cve(1, legacy),))[0].summary_ja.startswith("攻撃者は")
    assert gemini.sent() == [legacy]


def test_one_rejected_overview_does_not_cost_the_others_their_translation():
    translator, events = _recorded(Gemini(UPLOAD_JA, "Memphisに脆弱性がある。", BYPASS_JA))
    result = translator.localize((_cve(1, UPLOAD), _cve(2, PASSWORD), _cve(3, BYPASS)))
    assert [entry.summary_ja for entry in result] == [UPLOAD_JA, "", BYPASS_JA]
    # "Memphisに脆弱性がある。" is a summary of PASSWORD, far shorter than a translation of it.
    assert _report(events) == [
        ("translation_rejected", {"id": "CVE-2026-0002", "reason": "length", "source": PASSWORD,
                                  "japanese": "Memphisに脆弱性がある。"}),
        ("translation_ok", {"category": "security", "model": MODEL, "translated": 2, "rejected": 1}),
    ]


def test_an_issue_translates_once_what_it_publishes_and_saves_the_translation(monkeypatch):
    config = load_config(ROOT / "config")
    config = Config(
        config.settings | {"max_items": config.settings["max_items"] | {"security": 1}},
        config.watchlist,
        (Source("cve", "CVE", "security", "cve", "https://example.com"),),
    )
    # The publication limit keeps the first two out of the issue, so Gemini never sees them.
    candidates = [_cve(1, "Example Gateway に脆弱性が存在します。"), _cve(2, PASSWORD), _cve(3, UPLOAD, XERTE)]
    monkeypatch.setattr("src.main.security.collect", lambda *args: Collection(candidates, {}))
    gemini = Gemini(UPLOAD_JA)
    translator, _ = _recorded(gemini)
    run = state.new_state()

    issue = prepare_issue(config, run, object(), NOW, translator=translator)

    assert gemini.sent() == [UPLOAD]
    assert [entry.key for entry in issue.entries] == ["security:CVE-2026-0003"]
    assert issue.entries[0].summary_ja == UPLOAD_JA
    assert run["digests"]["2026-12-07"]["entries"][0]["summary_ja"] == UPLOAD_JA
    # Discord escapes Markdown punctuation, so look for a sentence without any.
    assert any("認証なしの攻撃者がPHPコードをアップロードできる。" in embed_text(part["content"])
               for part in run["discord"]["2026-12-07"])
    # The same day again: the saved issue is final, so nothing is translated a second time.
    assert prepare_issue(config, run, object(), NOW + timedelta(hours=1), translator=translator) == issue
    assert prepare_issue(config, run, object(), NOW + timedelta(hours=2)) == issue
    assert len(gemini.calls) == 1


def test_an_issue_translates_the_titles_it_publishes_and_saves_them_with_itself(monkeypatch):
    config = load_config(ROOT / "config")
    config = Config(
        config.settings | {"max_items": config.settings["max_items"] | {"releases": 2}},
        config.watchlist,
        (Source("github_changelog", "GitHub Changelog", "releases", "rss", "https://example.com"),),
    )
    # Every title was published at the same moment, so the publication limit keeps the last one out
    # of the issue, and Gemini never sees it.
    candidates = [_release(title, number) for number, title in enumerate((DOCKER, BILLING, EXPIRED), start=1)]
    monkeypatch.setitem(COLLECTORS, "releases", lambda *args: Collection(candidates, {}))
    gemini = Gemini(EXPIRED_JA, BILLING_JA)
    translator, _ = _recorded(gemini)
    run = state.new_state()

    issue = prepare_issue(config, run, object(), NOW, translator=translator)

    assert gemini.sent() == [EXPIRED, BILLING]
    # The issue lists what it chose, newest first.
    assert [(entry.title, entry.title_ja) for entry in issue.entries] == [(EXPIRED, EXPIRED_JA), (BILLING, BILLING_JA)]
    assert [value["title_ja"] for value in run["digests"]["2026-12-07"]["entries"]] == [EXPIRED_JA, BILLING_JA]
    note = "タイトルの日本語訳はGemini APIによる機械翻訳です。"
    # Discord escapes Markdown punctuation, so look for a title without any.
    assert any(BILLING_JA in embed_text(part["content"]) and note not in embed_text(part["content"]) for part in run["discord"]["2026-12-07"])
    # The same day again: the saved issue is final, so nothing is translated a second time.
    assert prepare_issue(config, run, object(), NOW + timedelta(hours=1), translator=translator) == issue
    assert len(gemini.calls) == 1


def test_a_dry_run_previews_the_release_titles_a_new_issue_would_translate(monkeypatch, capsys, tmp_path: Path):
    root = tmp_path / "tech-feed"
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    run = state.new_state()
    run["digests"][TODAY.isoformat()] = state.digest_record(Digest(
        TODAY, datetime.now(UTC), (), {"cve_list_v5": "CVE"},
    ))
    path = root / "data" / "state.json"
    state.save(path, run)
    before = path.read_bytes()
    # Ten changelog entries were collected just now; an issue publishes eight of them.
    fresh = [_release(f"Title {number}", number) for number in range(10)]
    gemini = Gemini(*(f"これはタイトル{number}の日本語訳です" for number in range(8)))

    def prepared(config, run_state, client, now, *, refresh, translator, collected):
        assert refresh is True
        collected["releases"] = fresh
        return state.digest_from_record(run_state["digests"][TODAY.isoformat()])

    monkeypatch.setattr("src.main.ROOT", root)
    monkeypatch.setattr("src.main.prepare_issue", prepared)
    monkeypatch.setattr("src.main._http", lambda config: gemini)
    monkeypatch.setenv(translation.KEY_VARIABLE, KEY)

    assert _prepare(argparse.Namespace(dry_run=True, republish=False)) == 0

    assert gemini.sent() == [f"Title {number}" for number in range(8)]
    printed = capsys.readouterr().out
    assert printed.startswith(
        "=== 翻訳確認（保存されません） ===\nTitle 0\n  EN: Title 0\n  JA: これはタイトル0の日本語訳です\n"
        "Title 1\n  EN: Title 1\n  JA: これはタイトル1の日本語訳です\n"
    )
    assert "Title 8" not in printed  # the publication limit kept two out
    assert path.read_bytes() == before and not (root / "docs").exists()


TODAY = datetime.now(UTC).astimezone(ZoneInfo("Asia/Tokyo")).date()


def test_a_dry_run_shows_what_a_new_issue_would_translate_and_saves_nothing(
    monkeypatch, capsys, tmp_path: Path
):
    root = tmp_path / "tech-feed"
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    run = state.new_state()
    run["digests"][TODAY.isoformat()] = state.digest_record(Digest(
        TODAY, datetime.now(UTC), (_cve(1, "Example Gateway に脆弱性が存在します。"),), {"cve_list_v5": "CVE"},
    ))
    path = root / "data" / "state.json"
    state.save(path, run)
    before = path.read_bytes()
    # Twelve vulnerabilities were collected just now; an issue publishes ten of them.
    fresh = [_cve(number, UPLOAD, XERTE) for number in range(1, 13)]
    gemini = Gemini(*([UPLOAD_JA] * 10))

    def prepared(config, run_state, client, now, *, refresh, translator, collected):
        assert refresh is True
        collected["security"] = fresh
        return state.digest_from_record(run_state["digests"][TODAY.isoformat()])

    monkeypatch.setattr("src.main.ROOT", root)
    monkeypatch.setattr("src.main.prepare_issue", prepared)
    monkeypatch.setattr("src.main._http", lambda config: gemini)
    monkeypatch.setenv(translation.KEY_VARIABLE, KEY)
    args = argparse.Namespace(dry_run=True, republish=False)

    assert _prepare(args) == 0

    # Only what a new issue would publish reaches Gemini, and nothing is saved.
    assert gemini.sent() == [UPLOAD] * 10
    captured = capsys.readouterr()
    printed = captured.out
    assert printed.startswith("=== 翻訳確認（保存されません） ===\nCVE-2026-0012\n  EN: ")
    assert printed.count(f"  EN: {UPLOAD}\n  JA: {UPLOAD_JA}\n") == 10
    assert "Example Gateway に脆弱性が存在します。" in printed  # the saved issue is still what is previewed
    assert path.read_bytes() == before and not (root / "docs").exists()
    assert '"event": "dry_run"' in captured.err and KEY not in captured.err


def test_a_dry_run_that_prepares_an_issue_shows_the_translations_of_that_issue(monkeypatch, capsys, tmp_path):
    root = tmp_path / "tech-feed"
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    state.save(root / "data" / "state.json", state.new_state())
    localized = replace(_cve(1, UPLOAD, XERTE), summary_ja=UPLOAD_JA)
    gemini = Gemini(UPLOAD_JA)

    def prepared(config, run_state, client, now, *, refresh, translator, collected):
        collected["security"] = [_cve(2, PASSWORD)]
        # Translated on the way in, as prepare_issue does for an issue it prepares.
        return Digest(TODAY, datetime.now(UTC), translator.localize((localized,)), {"cve_list_v5": "CVE"})

    monkeypatch.setattr("src.main.ROOT", root)
    monkeypatch.setattr("src.main.prepare_issue", prepared)
    monkeypatch.setattr("src.main._http", lambda config: gemini)
    monkeypatch.setenv(translation.KEY_VARIABLE, KEY)

    assert _prepare(argparse.Namespace(dry_run=True, republish=False)) == 0

    assert gemini.sent() == [UPLOAD]
    printed = capsys.readouterr().out
    assert f"CVE-2026-0001\n  EN: {UPLOAD}\n  JA: {UPLOAD_JA}\n" in printed
    assert UPLOAD_JA in printed.split("=== 翻訳確認（保存されません） ===")[-1]  # the digest reads in Japanese
    assert not (root / "docs").exists() and not json.loads((root / "data/state.json").read_text())["digests"]


class Reply(BytesIO):
    def __init__(self, body: bytes):
        super().__init__(body)
        self.headers, self.url, self.status = Message(), URL, 200


class Opener:
    def __init__(self, body: bytes = b'{"a": 1}'):
        self.requests, self.body = [], body

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        return Reply(self.body)


def test_the_http_client_sends_a_body_under_its_own_timeout_and_size_limit():
    opener = Opener()
    client = HttpClient(timeout=5, attempts=1)
    client._opener = opener
    reply = client.post(
        URL, body=b'{"a": 1}', headers={"x-goog-api-key": KEY, "Content-Type": "application/json"}, timeout=60,
    )
    request, timeout = opener.requests[-1]
    assert reply.json() == {"a": 1} and timeout == 60
    assert request.get_method() == "POST" and request.data == b'{"a": 1}' and request.full_url == URL
    assert request.get_header("X-goog-api-key") == KEY
    assert request.get_header("Content-type") == "application/json"

    # A read sends no body; nothing is posted to a plain HTTP endpoint or read past its limit.
    client.get("https://example.com/feed")
    assert opener.requests[-1][0].get_method() == "GET" and opener.requests[-1][1] == 5
    with pytest.raises(HttpError, match="HTTPS endpoint"):
        client.post("http://example.com/", body=b"")
    with pytest.raises(HttpError, match="size limit"):
        client.post(URL, body=b"", max_bytes=4)
    assert [request.full_url for request, _ in opener.requests] == [URL, "https://example.com/feed", URL]


def test_an_error_document_is_kept_short_for_the_caller_and_out_of_the_error_message(monkeypatch):
    document = b"<html>" + b"e" * 5000

    class Overloaded(Opener):
        def open(self, request, timeout):
            self.requests.append((request, timeout))
            raise HTTPError(request.full_url, 503, "Unavailable", Message(), BytesIO(document))

    opener = Overloaded()
    client = HttpClient(timeout=5, attempts=2)
    client._opener = opener
    monkeypatch.setattr("src.http.time.sleep", lambda seconds: None)
    with pytest.raises(HttpError) as failed:
        client.post(URL, body=b"{}")
    assert str(failed.value) == "HTTP 503" and failed.value.status == 503
    assert failed.value.body == document[:2048]
    assert len(opener.requests) == 2


def test_a_redirect_to_another_host_does_not_carry_the_api_key():
    redirect = _Redirect()
    headers = {"x-goog-api-key": KEY, "Content-Type": "application/json", "Accept": "application/json"}
    for status in (301, 302, 303):
        request = Request(URL, data=b"{}", headers=headers)
        elsewhere = redirect.redirect_request(request, None, status, "", {}, "https://evil.example/x")
        assert elsewhere.get_header("X-goog-api-key") is None
        assert KEY not in json.dumps(dict(elsewhere.header_items()))
        same_host = redirect.redirect_request(
            request, None, status, "", {}, "https://generativelanguage.googleapis.com/v1beta/x"
        )
        assert same_host.get_header("X-goog-api-key") == KEY
    # The body is not replayed on a redirection, and the key never follows a downgrade.
    with pytest.raises(HTTPError):
        redirect.redirect_request(Request(URL, data=b"{}", headers=headers), None, 307, "", {}, URL + "/x")
    with pytest.raises(HttpError, match="unsafe redirect"):
        redirect.redirect_request(Request(URL, data=b"{}", headers=headers), None, 302, "", {}, URL[8:])


def test_a_key_pasted_with_surrounding_whitespace_still_works():
    translator, _ = _recorded(Gemini(UPLOAD_JA), key=f"  {KEY}\n")
    assert translator.localize((_cve(1, UPLOAD),))[0].summary_ja == UPLOAD_JA


CROWDED = HttpError("HTTP 503", status=503, body=b'{"error": {"status": "UNAVAILABLE"}}')


def test_the_next_model_is_asked_when_one_does_not_answer():
    replies = {URL: Gemini(error=CROWDED), URL.replace(MODEL, LITE): Gemini(UPLOAD_JA)}

    class Switchboard:
        def post(self, url, **kwargs) -> Response:
            return replies[url].post(url, **kwargs)

    translator, events = _recorded(Switchboard(), models=(MODEL, LITE))

    assert translator.localize((_cve(1, UPLOAD),))[0].summary_ja == UPLOAD_JA
    assert [call["url"] for call in replies[URL].calls] == [URL]
    assert replies[URL.replace(MODEL, LITE)].sent() == [UPLOAD]
    assert _report(events) == [
        ("translation_unanswered", {"model": MODEL, "reason": "HTTP 503 UNAVAILABLE"}),
        ("translation_ok", {"category": "security", "model": LITE, "translated": 1, "rejected": 0}),
    ]


def test_a_busy_service_is_asked_again_in_later_rounds_until_the_time_runs_out():
    turns = (MODEL, LITE, "gemini-4-hydrogen")
    pauses = []
    translator, events = _recorded(Gemini(error=CROWDED), models=turns, pauses=pauses)

    assert translator.localize((_cve(1, UPLOAD),)) == (_cve(1, UPLOAD),)

    # Every model gets a turn in each round, and a round follows a round after a longer pause each time.
    asked = [fields["model"] for event, fields in events if event == "translation_unanswered"]
    assert asked == list(turns) * translation.MAX_ROUNDS
    assert pauses == [translation.WAIT_SECONDS * number for number in range(1, translation.MAX_ROUNDS)]
    assert _report(events)[-1] == ("translation_failed", {"category": "security", "reason": "HTTP 503 UNAVAILABLE"})


def test_a_service_that_answers_in_a_later_round_ends_the_asking():
    class Later(Gemini):
        def post(self, url, **kwargs) -> Response:
            self.calls.append(url)
            if len(self.calls) <= 2:  # busy for both models in the first round
                raise CROWDED
            return super().post(url, **kwargs)

    gemini = Later(UPLOAD_JA)
    pauses = []
    translator, events = _recorded(gemini, models=(MODEL, LITE), pauses=pauses)
    assert translator.localize((_cve(1, UPLOAD),))[0].summary_ja == UPLOAD_JA
    assert pauses == [translation.WAIT_SECONDS]
    assert _report(events) == [
        ("translation_unanswered", {"model": MODEL, "reason": "HTTP 503 UNAVAILABLE"}),
        ("translation_unanswered", {"model": LITE, "reason": "HTTP 503 UNAVAILABLE"}),
        ("translation_ok", {"category": "security", "model": MODEL, "translated": 1, "rejected": 0}),
    ]


def test_asking_stops_when_the_time_budget_is_spent(monkeypatch):
    clock = itertools.count(0, 200)  # every look at the clock is 200 seconds later than the last
    monkeypatch.setattr(translation, "_clock", lambda: next(clock))
    gemini = Gemini(error=CROWDED)
    pauses = []
    translator, events = _recorded(gemini, pauses=pauses)
    assert translator.localize((_cve(1, UPLOAD),)) == (_cve(1, UPLOAD),)
    # The first turn used most of the budget, so the pause a second round needs would overrun it.
    assert len(gemini.calls) == 1 and pauses == []
    assert _report(events) == [("translation_unanswered", {"model": MODEL, "reason": "HTTP 503 UNAVAILABLE"}),
                               ("translation_failed", {"category": "security", "reason": "HTTP 503 UNAVAILABLE"})]


def test_the_models_and_timeout_in_settings_are_validated(tmp_path: Path):
    def settings(**changes) -> dict:
        for name in ("sources.yml", "watchlist.yml"):
            shutil.copy(ROOT / "config" / name, tmp_path / name)
        value = yaml.safe_load((ROOT / "config" / "settings.yml").read_text(encoding="utf-8"))
        value["translation"].update(changes)
        (tmp_path / "settings.yml").write_text(yaml.safe_dump(value), encoding="utf-8")
        return load_config(tmp_path).settings["translation"]

    default = settings()
    assert default["timeout_seconds"] == 60 and len(set(default["models"])) == len(default["models"])
    assert settings(models=["gemini-4-hydrogen"])["models"] == ["gemini-4-hydrogen"]
    for models in ([], "gemini-3.8-flash", [MODEL, MODEL], None, ["Gemini 3.8 Flash"], [""],
                   ["gemini-3.8-flash?key=x"], ["../x"], ["x/y"], [3], [None]):
        with pytest.raises(ValueError, match="translation models"):
            settings(models=models)
    for timeout in ("60", 0, -1, 2.5, None):
        with pytest.raises(ValueError, match="timeout_seconds"):
            settings(timeout_seconds=timeout)

    saved = yaml.safe_load((tmp_path / "settings.yml").read_text(encoding="utf-8"))
    del saved["translation"]
    (tmp_path / "settings.yml").write_text(yaml.safe_dump(saved), encoding="utf-8")
    with pytest.raises(ValueError, match="translation models"):
        load_config(tmp_path)
