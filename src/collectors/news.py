from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from unicodedata import normalize
from urllib.parse import urlsplit

from src.collectors.rss import (
    acquisition_cutoff,
    canonical_url,
    feed_entries,
    item_date,
    item_url,
    parse_datetime,
    text_value,
)
from src.http import HttpClient, HttpError
from src.models import Collection, Entry, Source

_JAPAN_TIME = timezone(timedelta(hours=9))
_PAGE_SIZE = 100
# Qiita fails a search that lists many tags, on its first page and again on later ones
# (HTTP 502); ten per search is the most that paginates reliably.
_TAGS_PER_SEARCH = 10
_NEXT_PAGE = re.compile(r'\brel\s*=\s*["\']?next\b', re.IGNORECASE)
_JAPANESE_RELEASE = re.compile(
    r"""^[\s」』】"')）]*(?:[がをのは、,\s]|など)*(?:新規|正式|一般)?"""
    r"(?:公開|リリース|提供開始|発表|登場|解禁|利用可能)"
)
_ENGLISH_RELEASE_PREFIX = re.compile(
    r"\b(?:introduc\w*|announc\w*|launch\w*|releas\w*)\s+(?:the\s+|new\s+)*$",
    re.IGNORECASE,
)
_ENGLISH_RELEASE_SUFFIX = re.compile(
    r"^[:\s-]+(?:(?:is|are|now|officially|generally|publicly)\s+)*"
    r"(?:released|launched|available)\b",
    re.IGNORECASE,
)
_AI_TOPIC = re.compile(
    r"機械学習|深層学習|画像生成|エージェント型|大規模言語モデル|"
    r"\b(?:ai|llms?|rag|mcp|chatgpt|gpts|gemini|claude|copilot|gpt(?:-[\d.]+)?|"
    r"codex|ollama|llmops|vibe coding|machine learning|deep learning|prompt engineering)\b",
    re.ASCII,
)
_QUALITY = re.compile(
    r"(?:テスト|qa)\s*(?:の\s*)?(?:結果|自動化|実行|設計|戦略|ケース|カバレッジ|計画|基盤)|"
    r"(?:ソフトウェア|単体|ユニット|結合|回帰|ミューテーション)テスト|"
    r"品質保証|コードレビュー|静的解析|失敗スクリーンショット|"
    r"(?:mcp|api)サーバー.{0,35}(?:テスト|検証)|"
    r"\b(?:test automation|quality assurance|code review|static analysis|unit tests?|coverage)\b",
    re.ASCII,
)
_WORK = re.compile(
    r"業務(?:改善|効率化|自動化|活用|システム|フロー)|社内(?:向け|導入|運用)|企業(?:向け|導入)|"
    r"文字起こし|書き起こし|議事録|請求書|問い合わせ対応|開示資料|edinet|"
    r"\b(?:workflow automation|meeting transcription|document processing)\b",
    re.ASCII,
)
_ENGINEERING = re.compile(
    r"ガードレール|プロンプトインジェクション|権限|認証|承認|アクセス制御|情報漏[え洩]い?|"
    r"aiセキュリティ(?:対策|運用|監査)|脆弱性(?:診断|対策)|確認(?:カード|ダイアログ)|"
    r"データ(?:連携|分析|基盤)|障害対応|監視|監査|保守|検証|検算|実測|再現率|ベンチマーク|"
    r"レイテンシ|コンテキスト最適化|クリティカルパス|設定|連携|ローカル.*(?:構築|動作)|"
    r"\b(?:ci/cd|benchmark\w*|evaluation|regression|access control|observability|workflows?)\b",
    re.ASCII,
)
_DEVELOPMENT = re.compile(
    r"\b(?:github copilot|copilot studio|power automate|power platform|playwright|pytest|tdd)\b|"
    r"開発支援|開発環境|開発工程|要件定義|ai(?:駆動開発|コーディング)",
    re.ASCII,
)
_NEWS = re.compile(
    r"新(?:機能|サービス|ツール|モデル|版)|アップデート|提供開始|正式提供|一般提供|プレビュー|"
    r"発表|公開|登場|リリース|研究(?:成果|チーム)|発見|明らかに|"
    r"\b(?:launch\w*|releases?|announc\w*|introduc\w*|now available|study finds|researchers)\b",
    re.ASCII,
)
_LOW_PRIORITY = re.compile(
    r"趣味|詰将棋|ゲーム制作|roblox studio|開発日記|学習記録|学習日記|\d+日目|"
    r"感想|考え込ん|個人開発記録|\b(?:learning log|game jam)\b",
    re.ASCII,
)
_INTRODUCTION = re.compile(
    r"入門|はじめて|ゼロから|カリキュラム|\bbeginners?\b",
    re.ASCII,
)
_CONSUMER_TOPIC = re.compile(
    r"おもちゃ|玩具|(?:^|\W)(?:toys?|celebrity)(?:$|\W)", re.ASCII,
)
_TECHNICAL_TOPIC = re.compile(
    r"自動化|(?:\b(?:github actions|ci/cd|e2e|qa)\b)|テスト基盤|リグレッション",
    re.ASCII,
)


def _qiita_entries(
    source: Source, client: HttpClient, cutoff: datetime, now: datetime
) -> tuple[list[Entry], bool]:
    configured_tags = source.options.get("tags")
    if not isinstance(configured_tags, list) or not all(
        isinstance(tag, str) and tag and not re.search(r'[\s,"]', tag)
        for tag in configured_tags
    ) or not configured_tags:
        raise ValueError("Qiita requires a list of search tags")
    tags = {normalize("NFKC", tag).casefold() for tag in configured_tags}
    found: dict[str, Entry] = {}
    complete = True
    for batch in _batches(configured_tags):
        entries, done = _qiita_search(source, client, batch, tags, cutoff, now)
        found.update((entry.key, entry) for entry in entries)
        complete &= done
    return list(found.values()), complete


def _batches(tags: list[str]):
    """Group tags into searches Qiita can answer, in the configured order."""
    for start in range(0, len(tags), _TAGS_PER_SEARCH):
        yield tags[start:start + _TAGS_PER_SEARCH]


def _qiita_search(
    source: Source, client: HttpClient, batch: list[str], tags: set[str], cutoff: datetime, now: datetime
) -> tuple[list[Entry], bool]:
    """Read every page of one search; keep the items that carry one of the digest's tags.

    Qiita advertises a next page after its last results and fails the later pages
    of a broad search: an empty page ends the search, and a failed page keeps
    what the earlier pages held and leaves the search incomplete.
    """
    search = f"tag:{','.join(batch)} created:>={cutoff.astimezone(_JAPAN_TIME).date()}"
    entries = []
    for page in range(1, 101):
        try:
            response = client.get(
                source.url, params={"page": page, "per_page": _PAGE_SIZE, "query": search}
            )
            records = response.json()
        except HttpError:
            return entries, False
        if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
            raise ValueError("unexpected Qiita items response")
        if not records:
            return entries, True
        for record in records:
            published = parse_datetime(record.get("created_at"))
            if published is None or not cutoff < published <= now:
                continue
            actual_tags = {
                normalize("NFKC", tag["name"]).casefold()
                for tag in record.get("tags", [])
                if isinstance(tag, dict) and isinstance(tag.get("name"), str)
            }
            if actual_tags.isdisjoint(tags):
                continue
            url = canonical_url(str(record.get("url", "")))
            title = text_value(record.get("title"))
            item_id = record.get("id")
            if not title or not url or not isinstance(item_id, str) or not item_id:
                continue
            entries.append(
                Entry(
                    category=source.category,
                    source=source.id,
                    title=title,
                    url=url,
                    key=f"url:{url}",
                    published_at=published,
                    aliases=(f"qiita:{item_id}",),
                )
            )
        if not _NEXT_PAGE.search(response.headers.get("Link", "")):
            return entries, True
    return entries, False


def _feed_news(source: Source, client: HttpClient, cutoff: datetime, now: datetime) -> list[Entry]:
    entries = []
    subject = "AI" if source.kind == "gigazine" else None
    for item in feed_entries(client, source.url, dc_subject=subject):
        published = item_date(item)
        if published is None or not cutoff < published <= now:
            continue
        url = canonical_url(item_url(item, source.url))
        title = text_value(item.get("title"))
        if not url or not title:
            continue
        if source.kind == "zenn":
            link = urlsplit(url)
            if link.hostname != "zenn.dev" or not re.fullmatch(r"/[^/]+/articles/[^/]+/?", link.path):
                continue
        guid = item.get("id")
        entries.append(
            Entry(
                category=source.category,
                source=source.id,
                title=title,
                url=url,
                key=f"url:{url}",
                published_at=published,
                aliases=(f"guid:{source.kind}:{guid}",) if guid else (),
            )
        )
    return entries


def collect(source: Source, client: HttpClient, state: dict, now: datetime) -> Collection:
    cutoff = acquisition_cutoff(state, now)
    if source.kind == "qiita":
        entries, complete = _qiita_entries(source, client, cutoff, now)
        return Collection(entries, dict(state), complete)
    if source.kind not in {"zenn", "gigazine"}:
        raise ValueError(f"unsupported AI News collector: {source.kind}")
    return Collection(_feed_news(source, client, cutoff, now), dict(state))


def _relevance(title: str) -> int:
    """Rank evidence of practical work, substantial AI news and introductory material."""
    title = normalize("NFKC", title).casefold()
    ai = _AI_TOPIC.search(title)
    quality = _QUALITY.search(title)
    engineering = _ENGINEERING.search(title)
    practical = (
        quality
        or _WORK.search(title)
        or (engineering and (ai or _DEVELOPMENT.search(title) or _TECHNICAL_TOPIC.search(title)))
    )
    timely = ai and _NEWS.search(title)
    if _CONSUMER_TOPIC.search(title):
        return 0
    if _LOW_PRIORITY.search(title) or (_INTRODUCTION.search(title) and not quality):
        return 1 if practical or timely or (ai and _DEVELOPMENT.search(title)) else 0
    if quality:
        return 4
    if practical:
        return 3
    if timely:
        return 2
    return 0


_LOCAL_LLM = re.compile(
    r"(?:ローカル|オンデバイス|オフライン|自宅|自前|手元)(?:\s*(?:で|の|向け|環境|稼働|実行|運用|構築|動かす))*\s*(?:llm|slm|aiモデル|大規模言語モデル|生成モデル|推論)|"
    r"(?:llm|大規模言語モデル)\s*(?:を|の)?\s*(?:ローカル|オンデバイス|オフライン|自宅|手元)|"
    r"\b(?:local\s+(?:llms?|slms?|inference)|on[- ]device\s+(?:llms?|inference)|"
    r"self[- ]hosted\s+llms?|ollama|lm\s*studio|llama\.cpp|mlx[- ]lm)\b",
    re.ASCII,
)
_EXCLUDED_AI_PRODUCTS = re.compile(r"claude|codex|クロード|コー?デックス")


def is_relevant(entry: Entry) -> bool:
    title = normalize("NFKC", entry.title).casefold()
    if _LOCAL_LLM.search(title) or _EXCLUDED_AI_PRODUCTS.search(title):
        return False
    if _relevance(entry.title):
        return True
    if not entry.source.startswith("zenn_"):
        return False
    # Zenn is the primary editorial source: include technical AI topics even
    # when the headline does not explicitly mention a practical use or result.
    return not _CONSUMER_TOPIC.search(title) and bool(
        _AI_TOPIC.search(title)
        or _TECHNICAL_TOPIC.search(title)
        or re.search(
            r"エージェント|ハーネス|プロンプト|量子化|ニューラルネット|機械学習|"
            r"推論|生成モデル|拡散モデル|自動テスト|テスト|"
            r"\b(?:muse|kiro|vllm|qwen|deepseek|transformer|agentic|agent|vlm|nano banana|seedance)\b",
            title, re.ASCII,
        )
    )


def relevant_entries(entries: Sequence[Entry], limit: int | None = None) -> list[Entry]:
    """Include every relevant article unless an explicit total limit is configured."""
    relevant = [entry for entry in entries if is_relevant(entry)]
    if limit is None:
        return relevant
    ranked = sorted(relevant, key=lambda entry: _relevance(entry.title), reverse=True)
    kept = {entry.key for entry in ranked[:limit]}
    return [entry for entry in relevant if entry.key in kept]


def select_by_publisher(
    entries: Sequence[Entry], publishers: Mapping[str, str], limits: Mapping[str, int],
) -> list[Entry]:
    selected = {
        entry.key
        for publisher, limit in limits.items()
        for entry in relevant_entries(
            [entry for entry in entries if publishers.get(entry.source) == publisher], limit
        )
    }
    return [entry for entry in entries if entry.key in selected]


def references_model_release(entry: Entry, model_entries: list[Entry]) -> bool:
    title = normalize("NFKC", entry.title).casefold()
    article_url = canonical_url(entry.url, keep_fragment=True).rstrip("/")
    for model in model_entries:
        if article_url and article_url == canonical_url(model.url, keep_fragment=True).rstrip("/"):
            return True
        names = {model.title}
        names.update(
            key.split(":", 2)[2] for key in (model.key, *model.aliases)
            if key.startswith("model:") and key.count(":") == 2
        )
        for name in names:
            tokens = re.findall(r"[a-z0-9]+", normalize("NFKC", name).casefold())
            if not tokens:
                continue
            pattern = r"(?<![a-z0-9])" + r"[.\-\s\u2010-\u2015]*".join(tokens) + r"(?![a-z0-9])"
            for match in re.finditer(pattern, title):
                before, after = title[:match.start()], title[match.end():]
                if (
                    _JAPANESE_RELEASE.search(after)
                    or _ENGLISH_RELEASE_PREFIX.search(before)
                    or _ENGLISH_RELEASE_SUFFIX.search(after)
                ):
                    return True
    return False
