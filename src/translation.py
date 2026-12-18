"""Japanese for the English text of a daily issue.

Gemini translates the English overviews of the vulnerabilities, and the English
titles of the changelog entries, an issue will publish. An entry keeps its
English whenever translation is not possible: no API key, an API error, a
malformed reply, or a reply that does not carry the original's product names,
versions and identifiers.
"""

import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import replace

from src.collectors.releases import RELEASE_KEY
from src.collectors.security import MAX_OVERVIEW, SENTENCE_END, concise
from src.formatters.common import clean_text, mentions
from src.http import HttpClient, HttpError
from src.models import Entry

API = "https://generativelanguage.googleapis.com/v1beta/models"
KEY_VARIABLE = "GEMINI_API_KEY"
KEY_HEADER = "x-goog-api-key"
# One request per category and issue. Gemini 3 and newer models reason before they answer,
# and their reasoning counts as output.
MAX_OUTPUT_TOKENS = 8192
MAX_RESPONSE_BYTES = 256 * 1024
# Free-tier capacity comes and goes (HTTP 503, "high demand"), so the models
# are asked again after a pause, until the rounds or the time run out.
MAX_ROUNDS = 4
WAIT_SECONDS = 20
BUDGET_SECONDS = 300
# A title the model sends back in English is asked for again, this many times at
# most: alone, a title it takes for a row of product names comes back that way
# about as often as not.
TITLE_ASKS = 5
# Asked again at the same temperature the model repeats the English it answered,
# so each later ask is made with more freedom, up to this much.
REASK_TEMPERATURES = (0.0, 0.4, 0.8, 1.0)
_CROWDED = frozenset({408, 429, 500, 502, 503, 504})
_clock = time.monotonic
INSTRUCTIONS = """\
あなたは脆弱性情報の英日翻訳者です。利用者から JSON の配列で英語の脆弱性の概要が渡されます。
配列の各要素を日本語に翻訳し、同じ要素数・同じ順序の JSON の文字列配列だけを返してください。

- 各要素は原文の内容だけを訳します。説明、訳注、前置き、まとめは書かない。原文にない情報を補足・推測せず、原文の情報を省略・要約しない。
- 認証の要否（認証なし、認証が必要 など）、攻撃の成立条件（ネットワーク経由、ローカルでの操作、特定の設定が必要 など）、対象バージョン、影響の内容を正確に訳す。「〜ない」「〜しない」「〜できない」という否定は否定のまま訳す。
- authentication（認証）と authorization（認可）を区別する。unauthenticated は「認証なしの」「未認証の」、unauthorized は「認可されていない」「権限のない」と訳す。
- 製品名・ベンダー名・CVE 番号・バージョン番号・ファイル名・パス・関数名・定数名などの固有名詞と識別子、および RCE、XSS、SQL、API などの略語は原文の表記のまま残す。
- 原文が略語ではなく語を展開して書いている場合は、次の定訳で訳す。原文にない語（remote など）を付け加えない: remote code execution はリモートコード実行、arbitrary code execution は任意のコード実行、remote attacker はリモートの攻撃者、privilege escalation は権限昇格、authentication bypass は認証バイパス、denial of service はサービス拒否、SQL injection は SQL インジェクション、cross-site scripting はクロスサイトスクリプティング、path traversal はパストラバーサル、information disclosure は情報漏洩。
- 文体は「〜される」「〜おそれがある」のようないい切る報告調で、簡潔に書く。条件・理由・逆接の節の後には読点「、」を置く。改行は入れず、1 つの段落にする。
- 「Joomla Extension」のような分類名と一般名詞、接続詞は日本語に訳す。製品名は自然に文に組み込む。対象バージョンの境界は「未満」「以下」「〜から〜まで」を使い分ける。
- 原文が「…」で終わる途中の文なら、訳も途中で「…」で終え、続きを作らない。
"""
# Changelog titles are asked about on their own: among vulnerability overviews
# the model left a title in English.
TITLE_INSTRUCTIONS = """\
あなたは GitHub の変更履歴（Changelog）の英日翻訳者です。利用者から JSON の配列で英語の記事タイトルが渡されます。
配列の各要素を日本語に翻訳し、同じ要素数・同じ順序の JSON の文字列配列だけを返してください。

- 各要素は記事の見出しとして訳します。説明、訳注、前置き、まとめは書かない。原文にない情報を補足・推測せず、原文の情報を省略・要約しない。
- すべての要素を日本語に訳します。返す各要素には、ひらがな・カタカナ・漢字のいずれかを必ず含めます。英語だけの要素、製品名だけでできた要素は返しません。要素が1つだけのときも同じです。
- 製品名・機能名（GitHub Actions、Dependabot、Copilot、Codespaces、secret scanning など）と略語（API、REST など）は原文の表記のまま残す。
- バージョン番号・日付・リポジトリ名は原文のまま残す。
- 「〜が利用可能になりました」「〜が必要になります」「〜が追加されました」のように、簡潔に伝える調で書く。末尾に句点を付けず、改行を入れない。
"""
_JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
# What is translated, in this order: the category of its entries, the field its
# Japanese is kept in, the instructions the request carries, and the exchange it
# opens with when the model needs one to copy. Asked alone, a title the model
# took for a row of product names came back in English.
TITLE_EXAMPLES = (
    ("Copilot usage metrics API adds user pull request activity",
     "Repository code coverage view is now in public preview"),
    ("Copilotの使用状況メトリクスAPIにユーザーのプルリクエスト活動が追加されました",
     "リポジトリのコードカバレッジビューがパブリックプレビューで利用可能になりました"),
)
SECURITY_EXAMPLES = (
    ("Example Gateway and Example Console contain an authorization issue before 2.0.0.",
     "Joomla Extension - Acme Widgets 3.0.0-3.0.5 contains an input validation issue."),
    ("Example GatewayおよびExample Consoleの2.0.0未満に認可の問題がある。",
     "Joomla拡張機能のAcme Widgets 3.0.0から3.0.5までに入力検証の問題がある。"),
)
REQUESTS = (
    ("security", "summary_ja", INSTRUCTIONS, SECURITY_EXAMPLES),
    ("releases", "title_ja", TITLE_INSTRUCTIONS, TITLE_EXAMPLES),
)
_MARKUP = re.compile(r"[*#`~<>[\]{}|_]")
_LINK = re.compile(r"https?://")
_VERSION = re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)+(?:-[A-Za-z][A-Za-z0-9]*)*")
_UNAUTHENTICATED = re.compile(r"\bunauthenticated\b", re.IGNORECASE)
_NO_AUTH_JA = re.compile(
    r"未認証|無認証|認証(?:は|が)?(?:な[しくい]|不要)|"
    r"認証(?:を受けていない|を必要としない|を行わず|を経ず|されていない)"
)
# What a translation must carry unchanged from its source: CVE and GHSA IDs,
# versions, paths and other dotted names, mixed-case names such as WordPress,
# model numbers such as JA-A12, acronyms, ports, years and hashes, URLs.
_PROTECTED = (
    re.compile(r"CVE-[0-9]{4}-[0-9]{4,}|GHSA-(?:[0-9a-z]{4}-){2}[0-9a-z]{4}", re.IGNORECASE),
    re.compile(r"[A-Za-z0-9_-]+(?:[._/][A-Za-z0-9_-]+)+"),
    re.compile(r"(?<![A-Za-z])[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*(?![A-Za-z])"),
    re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9-]*[A-Z])(?=[A-Za-z0-9-]*[0-9])[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*"),
    re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,}[0-9]*(?![A-Za-z])"),
    re.compile(r"(?<![A-Za-z0-9])[0-9]{3,}(?![A-Za-z0-9])"),
    re.compile(r"(?<![0-9A-Za-z])(?=[0-9a-f]*[0-9])[0-9a-f]{8,}(?![0-9A-Za-z])", re.IGNORECASE),
    re.compile(r"https?://[^\s.,;:!?()\[\]<>]+"),
)
_ABBREVIATION = re.compile(r"[A-Za-z](?:\.[A-Za-z])+")
_DUPLICATE_LABEL = re.compile(r"^([^:：]+)\s*[:：]\s*\1\s*[:：]\s*", re.IGNORECASE)
# An acronym Gemini wrote out in Japanese is kept in meaning, though not in writing.
_SPELLED_OUT = {"rce": "リモートコード実行", "xss": "クロスサイトスクリプティング"}
_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _quiet(event: str, **fields: object) -> None:
    pass


def _stated(body: bytes) -> str:
    """How an API described its own error."""
    try:
        error = json.loads(body).get("error")
        if isinstance(error, dict):
            return " ".join(str(error.get(field) or "") for field in ("status", "message")).strip()
    except (ValueError, AttributeError):
        pass
    return " ".join(body[:120].decode("utf-8", "replace").split())


def _reason(exc: Exception, key: str) -> str:
    """What to log about a failed request: how Gemini described it, never the key."""
    reason = str(exc) if isinstance(exc, (HttpError, ValueError)) else type(exc).__name__
    if isinstance(exc, HttpError) and (stated := _stated(exc.body)):
        reason += " " + stated
    return (reason.replace(key, "***") if key else reason)[:200]


def _squash(text: str) -> str:
    """Compare names without regard to case or to the separators numbers are often written with."""
    return re.sub(r"[,_\s]", "", text.casefold())


def _protected(source: str) -> set[str]:
    return {
        _squash(token)
        for pattern in _PROTECTED
        for match in pattern.finditer(source)
        for token in match.group(0).split()
        if not _ABBREVIATION.fullmatch(token) and not re.fullmatch(r"\d[\d.]+-\d[\d.]+", token)
    }


def _fault(
    source: str, text: str, products: tuple[str, ...] = (), fits: int | None = MAX_OVERVIEW
) -> str:
    """Why a translation cannot stand in for its source; an empty string when it can.

    This reads the reply, not its meaning: it catches a reply that is not
    Japanese, is far shorter or longer than its source, grew markup or a link,
    or lost a version, an identifier or a product name the source states.
    An issue cuts an overview to `fits` characters; a title is shown whole.
    """
    if text.casefold() == source.casefold() or not _JAPANESE.search(text):
        return "not_japanese"
    longest = 2 * len(source) + 40
    if not max(8, len(source) // 5) <= len(text) <= (longest if fits is None else min(fits, longest)):
        return "length"
    if set(_MARKUP.findall(text)) - set(_MARKUP.findall(source)):
        return "markup"
    if _LINK.search(text) and not _LINK.search(source):
        return "markup"
    if fits is not None and source.endswith("…") and not text.endswith("…"):
        return "incomplete_sentence"
    if not set(_VERSION.findall(source)).issubset(_VERSION.findall(text)):
        return "identifier"
    kept = _squash(text)
    if any(token not in kept and (token not in _SPELLED_OUT or _SPELLED_OUT[token] not in text)
           for token in _protected(source)):
        return "identifier"
    if any(not mentions(text, product) for product in products if mentions(source, product)):
        return "product"
    if fits is not None and _UNAUTHENTICATED.search(source) and not _NO_AUTH_JA.search(text):
        return "authentication"
    return ""


# An opening sentence longer than this is left to the fragment the issue shows:
# its Japanese would not fit an issue's line either.
MAX_SENTENCE = 320


def _statement(entry: Entry) -> str:
    """The English text to translate.

    What the issue shows, when those are whole sentences. The issue cuts an
    opening sentence that is too long for its line; Gemini then gets the whole
    sentence, because Japanese usually fits it and a fragment invites guesses.
    """
    text = clean_text(entry.summary)
    shown = concise(text)
    end = SENTENCE_END.search(text)
    if shown != text and shown.endswith("…") and end and end.end() <= MAX_SENTENCE:
        return text[: end.end()]
    return shown


def _source(entry: Entry, category: str) -> str:
    """The English text an entry of a category has to translate; empty when it has none.

    A changelog entry's title or a vulnerability's original overview. Product
    labels are added at display time, outside the text Gemini translates.
    """
    if entry.category != category:
        return ""
    if category == "releases":
        # A GitHub Release names its repository and version: there is no English to translate.
        title = clean_text(entry.title)
        return title if title and not entry.key.startswith(RELEASE_KEY) and not _JAPANESE.search(title) else ""
    text = _statement(entry) if entry.summary else ""
    if not text:
        text = clean_text(entry.title) if entry.key != f"security:{entry.title}" else ""
    return text if text and not _JAPANESE.search(text) else ""


def _texts(payload: object) -> list[str]:
    """The translations of a complete reply, in the order they were requested."""
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    first = candidates[0] if isinstance(candidates, list) and candidates else None
    if not isinstance(first, dict) or first.get("finishReason") != "STOP":
        raise ValueError("incomplete reply")
    content = first.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    text = "".join(
        part["text"] for part in parts if isinstance(part, dict) and isinstance(part.get("text"), str)
    ) if isinstance(parts, list) else ""
    fenced = _FENCE.fullmatch(text.strip())
    value = json.loads(fenced[1] if fenced else text)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("malformed reply")
    return value


def _transient(exc: Exception) -> bool:
    """Whether asking again may end differently: the service was busy or could not be reached."""
    return isinstance(exc, HttpError) and (exc.status is None or exc.status in _CROWDED)


class Translator:
    """Translates through the shared HTTP client. The API key travels in a request header only."""

    def __init__(
        self,
        client: HttpClient,
        *,
        key: str,
        models: Sequence[str],
        timeout: float,
        log: Callable[..., None] = _quiet,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._key = key.strip()
        self._models = tuple(models)
        self._timeout = timeout
        self._log = log
        self._sleep = sleep

    def localize(self, entries: Sequence[Entry]) -> tuple[Entry, ...]:
        """Japanese for the English of security overviews and release titles; every other entry passes through.

        An overview or title already in Japanese is used as it is. Overviews
        and titles are asked about separately, each in one request to the first
        model that answers; a title that came back in English is asked for
        again. An entry whose text was not translated keeps its English one.
        """
        sources = {category: [_source(entry, category) for entry in entries] for category, *_ in REQUESTS}
        if not any(any(texts) for texts in sources.values()):
            self._log("translation_skipped", reason="nothing_to_translate")
            return tuple(entries)
        if not self._key:
            self._log("translation_skipped", reason="no_key")
            return tuple(entries)
        localized = tuple(entries)
        deadline = _clock() + BUDGET_SECONDS
        for category, field, instructions, examples in REQUESTS:
            pending = [index for index, text in enumerate(sources[category]) if text]
            for ask in range(TITLE_ASKS if field == "title_ja" else 1):
                if not pending:
                    break
                # Only what this issue publishes reaches Gemini.
                answered = self._answered(
                    category, [sources[category][index] for index in pending], instructions, deadline, examples,
                    REASK_TEMPERATURES[min(ask, len(REASK_TEMPERATURES) - 1)],
                )
                if answered is None:
                    break
                model, replies = answered
                localized = self._accepted(localized, category, field, sources[category], pending, replies, model)
                # A title the model sent back in English translates on another ask.
                pending = [index for index in pending if not getattr(localized[index], field)]
        return localized

    def _answered(
        self, category: str, asked: list[str], instructions: str, deadline: float, examples: tuple,
        temperature: float = 0.0,
    ) -> tuple[str, list[str]] | None:
        """The first model that answers, with its translations in the order they were requested.

        None when no model answered in the time left.
        """
        reason, round_number = "out of time", 0
        while True:
            round_number += 1
            crowded = False
            for model in self._models:
                if _clock() > deadline:
                    reason = "out of time"
                    break
                try:
                    replies = self._ask(model, asked, instructions, examples, temperature)
                    if len(replies) != len(asked):
                        raise ValueError("reply does not match the request")
                except Exception as exc:  # Translating is optional: no failure may stop the issue.
                    # Free-tier capacity varies by model and by hour: the next model gets a turn,
                    # and when the service was merely busy, so does this one in a later round.
                    crowded = crowded or _transient(exc)
                    reason = _reason(exc, self._key)
                    self._log("translation_unanswered", model=model, reason=reason)
                    continue
                return model, replies
            wait = WAIT_SECONDS * round_number
            if not crowded or round_number == MAX_ROUNDS or _clock() + wait > deadline:
                self._log("translation_failed", category=category, reason=reason)
                return None
            self._sleep(wait)

    def _accepted(
        self, entries: Sequence[Entry], category: str, field: str, sources: list[str],
        wanted: list[int], replies: list[str], model: str,
    ) -> tuple[Entry, ...]:
        """The entries with every reply that can stand in for its source, in Japanese."""
        localized = list(entries)
        rejected = 0
        for index, reply in zip(wanted, replies):
            entry, text = entries[index], clean_text(reply)
            if field == "title_ja":
                text = text.rstrip("。")  # a title carries no closing period, whatever Gemini added
                fault = _fault(sources[index], text, fits=None)
            else:
                text = _DUPLICATE_LABEL.sub(r"\1：", text)
                fault = _fault(sources[index], text, entry.products, max(MAX_OVERVIEW, len(sources[index])))
            if fault:
                rejected += 1
                self._log("translation_rejected", id=entry.title, reason=fault, source=sources[index],
                          japanese=text)
                continue
            localized[index] = replace(entry, **{field: text})
            self._log("translation_item", id=entry.title, source=sources[index], japanese=text)
        self._log("translation_ok", category=category, model=model, translated=len(wanted) - rejected,
                  rejected=rejected)
        return tuple(localized)

    def _ask(
        self, model: str, sources: list[str], instructions: str, examples: tuple, temperature: float = 0.0
    ) -> list[str]:
        def turn(role: str, texts) -> dict:
            return {"role": role, "parts": [{"text": json.dumps(list(texts), ensure_ascii=False)}]}

        contents = [turn(role, texts) for role, texts in zip(("user", "model"), examples)]
        contents.append(turn("user", sources))
        request = {
            "systemInstruction": {"parts": [{"text": instructions}]},
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": MAX_OUTPUT_TOKENS,
                "responseMimeType": "application/json",
                "responseSchema": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
        }
        reply = self._client.post(
            f"{API}/{model}:generateContent",
            body=json.dumps(request, ensure_ascii=False).encode("utf-8"),
            headers={KEY_HEADER: self._key, "Content-Type": "application/json"},
            max_bytes=MAX_RESPONSE_BYTES,
            timeout=self._timeout,
        )
        return _texts(reply.json())
