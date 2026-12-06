"""Track model launches from provider announcements and official public model catalogs."""

import re
from datetime import datetime, timedelta
from urllib.parse import quote, unquote, urlsplit

from src.collectors.rss import feed_entries, item_date, item_url, parse_datetime, text_value
from src.http import HttpClient
from src.models import Collection, Entry, Source

PATTERNS = {
    "openai": r"GPT[ -](?:OSS[ -]\d+B|\d+(?:\.\d+)*(?:[ -](?:Astra|Neon|Sol|Terra|Luna|Rosalind Research|Turbo|Mini|Nano|Pro|Preview|Codex|Instant|Thinking|Realtime|Image|Audio|Transcribe|Search))*)|"
    r"GPT[ -]Image[ -]\d+(?:\.\d+)*(?:[ -](?:Sunburst|Flare|Mini))?|"
    r"(?:OpenAI[ -])?o[1-9](?:[ -](?:mini|high|pro|preview))?|"
    r"(?:Sora|Whisper|DALL[· -]?E)[ -]\d+(?:\.\d+)*(?:[ -](?:Pro|Turbo))?|"
    r"gpt-(?:realtime|image|audio|transcribe|oss)(?:-[a-z0-9.]+)*",
    "anthropic": r"Claude[ -](?:Opus|Sonnet|Haiku|Fable|Mythos|Instant)(?:[ .-]\d+)+",
    "google": r"Gemini[ -]\d+(?:\.\d+)*(?:[ -](?:Pro|Flash|Lite|Nano|Ultra|Neon|Hydrogen|Carbon|Deep|Thinking|Image|Live|Preview))*|"
    r"(?:Code|Cell|Med|Tx|Pali|Data|Shield|Recurrent|Function|Embedding)?Gemma(?:[ -]\d+(?:\.\d+)*)?|"
    r"(?:Veo|Imagen|Lyria)[ -]\d+(?:\.\d+)*",
    "zai": r"GLM(?:[ -]\d+(?:\.\d+)*(?:[ -](?:Flash|Air|V|Plus|Base))*|[ -](?:Image|OCR|TTS|ASR))",
    "mistral": r"(?:Mistral(?:[ -](?:Large|Medium|Small|NeMo|Saba|Crash Dynamics))|"
    r"Mixtral|Ministral|Codestral|Devstral|Voxtral(?:[ -]Transcribe)?|Pixtral|Magistral)"
    r"(?:[ .-]\d+[a-z]?(?:\.\d+)*)*(?:[ -](?:Large|Medium|Small|Mini|Preview|Realtime))?",
}
INTRO = r"(?:introduc(?:e|ed|ing)|announc(?:e|ed|ing)|launch(?:ed|ing)?|releas(?:e|ed|ing)|add(?:ed|ing)?|unveil(?:ed|ing)?|open[- ]sourc(?:e|ed|ing))"
AVAILABILITY = r"(?:is|are|now|becomes?)\s+(?:(?:now|generally|publicly|officially)\s+)*(?:available|released|launched|open.source)"
NOT_LAUNCH = re.compile(
    r"\b(?:retir\w*|deprecat\w*|end.of.life|no longer|coming soon|system card|"
    r"technical deep dive|under the hood|pricing update|migration guide)\b", re.I
)
DERIVATIVE = re.compile(
    r"(?:^|[-_. ])(?:gguf|ggml|fp8|fp16|bf16|int[248]|4bit|8bit|awq|gptq|bnb|nf4|"
    r"lora|adapter|onnx|mlx|quantized|tflite|torchscript|q[2-8](?:_[a-z0-9]+)?)(?:$|[-_. ])",
    re.I,
)
NEXT_LINK = re.compile(r'<([^>]+)>\s*;\s*rel="?next"?')
ZAI_LINK = re.compile(r"https://docs\.z\.ai/guides/(?:llm|vlm|image|audio)/([a-zA-Z0-9.-]+)")
DASHES = str.maketrans({character: "-" for character in "‐‑‒–−"})
GPT_FAMILY = re.compile(r"^(GPT[ -]\d+(?:\.\d+)*)[ -](?:Astra|Sol|Terra|Luna|Neon)$", re.I)
GPT_SIBLING = re.compile(r"^(?:,?\s*and|,)\s+(Astra|Sol|Terra|Luna|Neon)\b", re.I)
API_AVAILABILITY = re.compile(r"^in\b.{1,100}\b(?:the )?API\b", re.I)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def _model_keys(source: Source, name: str, extra: tuple[str, ...] = ()) -> tuple[str, ...]:
    identifier = _slug(name)
    aliases = {_slug(key): _slug(val) for key, val in source.options.get("aliases", {}).items()}
    canonical = aliases.get(identifier, identifier)
    related = {identifier, canonical, *(_slug(value) for value in extra)}
    related.update(key for key, value in aliases.items() if value == canonical)
    if source.options["provider"] == "anthropic":
        related.add(re.sub(r"-20\d{6}$", "", canonical))
        canonical = re.sub(r"-20\d{6}$", "", canonical)
    provider = source.options["provider"]
    return (f"model:{provider}:{canonical}",) + tuple(
        f"model:{provider}:{value}" for value in sorted(related - {canonical, ""})
    )


def _entry(
    source: Source, name: str, url: str, published: datetime, extra: tuple[str, ...] = ()
) -> Entry:
    key, *aliases = _model_keys(source, name, extra)
    return Entry(
        source.category, source.id, name, url, key, published, tuple(aliases),
        (int(source.kind != "hf_models"),),
    )


def _first_sentence(value: str) -> str:
    return re.split(r"[.!?]\s+(?=[A-Z])", value, maxsplit=1)[0][:350]


def _names(source: Source, item) -> list[str]:
    provider = source.options["provider"]
    title = text_value(item.get("title"), strip_markup=True).translate(DASHES)
    summary = _first_sentence(text_value(item.get("summary"), strip_markup=True).translate(DASHES))
    pattern = re.compile(rf"(?<![\w-])(?:{PATTERNS[provider]})(?![\w-])", re.I)
    if NOT_LAUNCH.search(title):
        return []
    if source.options.get("api_platform_only") and "api_platform" not in {
        tag.get("term") for tag in item.get("tags", [])
    }:
        return []
    if provider == "zai":
        for content in item.get("content", []):
            names = [match.group(1).upper() for match in ZAI_LINK.finditer(content.get("value", ""))]
            names = [name for name in names if pattern.fullmatch(name)]
            if names:
                return list(dict.fromkeys(names))
        return []

    for candidate in (title, summary):
        if NOT_LAUNCH.search(candidate):
            continue
        matches = list(pattern.finditer(candidate))
        if not matches:
            continue
        first = matches[0]
        prefix = candidate[:first.start()]
        suffix = candidate[first.end():].strip()
        starts_launch = re.search(
            rf"\b{INTRO}\s+(?:(?:the|new|our|model)\s+)*$", prefix, re.I
        )
        starts_model = not prefix and (
            not suffix or (candidate == title and suffix.startswith(":"))
            or re.match(AVAILABILITY, suffix, re.I)
            or (source.options.get("api_platform_only") and API_AVAILABILITY.search(suffix))
        )
        if starts_launch or starts_model:
            names = [match.group() for match in matches]
            family = GPT_FAMILY.fullmatch(first.group()) if provider == "openai" else None
            sibling = GPT_SIBLING.match(suffix) if family else None
            if sibling:
                names.append(f"{family[1]} {sibling[1]}")
            return list(dict.fromkeys(names))
    return []


def _from_feed(source: Source, client: HttpClient, now: datetime) -> list[Entry]:
    records: list[Entry] = []
    for item in feed_entries(client, source.url):
        url = item_url(item, source.url)
        published = item_date(item)
        if not url or not published or published > now:
            continue
        for name in _names(source, item):
            if DERIVATIVE.search(name):
                continue
            records.append(_entry(source, name, url, published))
    return records


def _hub_next(link: str, source: Source) -> str | None:
    match = NEXT_LINK.search(link)
    if not match:
        return None
    url = urlsplit(match.group(1))
    expected = urlsplit(source.url)
    if url.scheme != "https" or url.netloc != expected.netloc or url.path != expected.path:
        raise ValueError("unexpected Hugging Face pagination link")
    return match.group(1)


def _from_hub(source: Source, client: HttpClient, now: datetime) -> list[Entry]:
    author = source.options["author"]
    records: list[Entry] = []
    url = source.url
    params = {"author": author, "sort": "createdAt", "direction": -1, "limit": 100}
    pages: set[str] = set()
    while url:
        if url in pages or len(pages) == 100:
            raise ValueError("Hugging Face pagination did not complete")
        pages.add(url)
        reply = client.get(url, params=params)
        rows = reply.json()
        if not isinstance(rows, list) or any(not isinstance(value, dict) for value in rows):
            raise ValueError("unexpected Hugging Face model response")
        for row in rows:
            identifier = row.get("id") or row.get("modelId")
            if not isinstance(identifier, str) or identifier.count("/") != 1:
                continue
            owner, name = unquote(identifier).split("/", 1)
            if owner.casefold() != author.casefold() or row.get("private") is True:
                continue
            tags = [str(tag).casefold() for tag in row.get("tags", [])]
            if DERIVATIVE.search(name) or any(
                tag.startswith(("base_model:quantized:", "base_model:adapter:"))
                for tag in tags
            ):
                continue
            date = parse_datetime(row.get("createdAt"))
            if not name or date is None or date > now:
                continue
            records.append(_entry(
                source, name, f"https://huggingface.co/{quote(identifier, safe='/')}", date
            ))
        url = _hub_next(reply.headers.get("Link", ""), source)
        params = None
    return records


def collect(source: Source, client: HttpClient, state: dict, now: datetime) -> Collection:
    hub = source.kind == "hf_models"
    candidates = _from_hub(source, client, now) if hub else _from_feed(source, client, now)
    previous = set(state.get("known_keys", []))
    known = set(previous)
    entries = []
    observed = []
    cutoff = parse_datetime(state.get("last_success_at")) or now - timedelta(days=1)
    for item in sorted(candidates, key=lambda value: value.published_at, reverse=True):
        keys = {item.key, *item.aliases}
        if state.get("initialized") and not known.intersection(keys):
            if hub or item.published_at > cutoff - timedelta(days=1):
                entries.append(item)
        if item.published_at >= now - timedelta(days=14):
            observed.append(item)
        known.update(keys)
    return Collection(entries, dict(state, initialized=True, known_keys=sorted(known)), observed=observed)
