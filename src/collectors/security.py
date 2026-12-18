"""Collect defensive advisory metadata from CISA, CVE and GitHub."""

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import PurePosixPath
from typing import NamedTuple
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from cvss import CVSS2, CVSS3, CVSS4, CVSSError
from cvss.constants4 import METRICS_MANDATORY as CVSS4_BASE_METRICS

from src.http import HttpClient, HttpError
from src.models import Advisory, Collection, Entry, Source

UTC = timezone.utc
CVE_ID = re.compile(r"CVE-[0-9]{4}-[0-9]{4,}", re.IGNORECASE)
GHSA_ID = re.compile(r"GHSA-(?:[0-9a-z]{4}-){2}[0-9a-z]{4}", re.IGNORECASE)
IMPACT = re.compile(
    r"\b(?:remote code execution|RCE|authentication bypass|auth bypass|"
    r"bypass(?:es|ing)? authentication|privilege escalation|"
    r"escalat(?:e|es|ing) (?:their )?privileges)\b",
    re.IGNORECASE,
)
ARCHIVE_COMMITS = "https://api.github.com/repos/CVEProject/cvelistV5/commits"
RAW_CVE = "https://raw.githubusercontent.com/CVEProject/cvelistV5/"
RELEASES = "https://api.github.com/repos/CVEProject/cvelistV5/releases"
RELEASE_DOWNLOAD = "https://github.com/CVEProject/cvelistV5/releases/download/"
DELTA_ASSET = re.compile(r"(\d{4}-\d{2}-\d{2})_delta_CVEs_at_\d{4}Z\.zip")
MAX_ARCHIVES = 12
MAX_RECORDS_PER_RUN = 400
MAX_GHSA_PAGES = 20
MAX_OVERVIEW = 160
# What an entry keeps of a source's statement: its opening sentences, within
# this bound. An issue shows the opening of that, and Gemini translates whole
# sentences of it.
MAX_STATEMENT = 400
SENTENCE_END = re.compile(r"[.!?。](?=\s|$)")
MAX_PRODUCTS = 6
NO_VENDOR = {"", "-", "$*", "n/a", "na", "none", "unknown"}
MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
CVSS_VECTOR = re.compile(r"CVSS:(\d+\.\d+)/", re.IGNORECASE)
CVSS_KEY = re.compile(r"cvss[vV](\d)_(\d)$")
ADVISORY_SOURCE = "GitHub Advisory Database"
KEV_CATALOG = "https://www.cisa.gov/known-exploited-vulnerabilities-catalog"
ADVISORY_RECORD = "https://github.com/advisories/"
# The CVE Program asks copies to carry MITRE's copyright designation and its licence;
# GitHub asks for a link and CC BY 4.0; FIRST asks to be named as the owner of CVSS.
CVE_NOTICE = ("CVE Program Terms of Use", "https://www.cve.org/Legal/TermsOfUse")
ADVISORY_NOTICE = ("CC BY 4.0・一部抜粋", "https://creativecommons.org/licenses/by/4.0/")
CVSS_NOTICE = ("FIRST.Org, Inc. が所有・許可を得て使用", "")
VECTOR = re.compile(r"(?:CVSS:\d+\.\d+/)?[A-Z]+:[A-Z0-9]+(?:/[A-Z]+:[A-Z0-9]+)+", re.IGNORECASE)


class Rating(NamedTuple):
    """One CVSS assessment: version, the provider that published it, base score and vector."""

    version: str
    provider: str
    score: int
    vector: str = ""


class Credit(NamedTuple):
    """A database a section draws on, with the notice its licence asks for."""

    name: str
    url: str
    notice: str = ""
    notice_url: str = ""


# id, name, link and the notice each security database's licence asks for.
DATABASES = (
    ("cisa_kev", "CISA KEV", KEV_CATALOG, ("", "")),
    ("cve_list_v5", "CVE List V5", "https://www.cve.org/", CVE_NOTICE),
    ("github_advisory", "GitHub Advisory Database", ADVISORY_RECORD, ADVISORY_NOTICE),
    ("cvss", "CVSS", "https://www.first.org/cvss/", CVSS_NOTICE),
)


def collect(
    source: Source, client: HttpClient, state: dict, now: datetime, watchlist: dict
) -> Collection:
    """Return candidates with durable per-source cursor and retry updates."""
    configured = watchlist.get("security_products", {})
    watched = {
        _product_name(value) + ("*" if value.endswith("*") else "")
        for name, aliases in configured.items()
        for value in (name, *aliases)
        if value
    }
    if source.kind == "cisa_kev":
        return _collect_kev(source, client, state, watched)
    if source.kind == "cve":
        return _collect_cve(source, client, state, now, watched)
    if source.kind == "ghsa":
        return _collect_ghsa(source, client, state, now, watched)
    raise ValueError("unknown security source kind")


def merge(entries: list[Entry]) -> list[Entry]:
    """Combine records about a CVE before applying the daily publication limit."""
    cve_by_ghsa = {
        alias: entry.key
        for entry in entries
        if entry.key.startswith("security:CVE-")
        for alias in entry.aliases
        if alias.startswith("security:GHSA-") and alias.count(":") == 1
    }
    groups: dict[str, list[Entry]] = {}
    for entry in entries:
        key = cve_by_ghsa.get(entry.key, entry.key)
        groups.setdefault(key, []).append(entry)

    merged = []
    for key, group in groups.items():
        preferred = max(group, key=lambda entry: (entry.priority[-1], entry.published_at,
                                                   entry.title, entry.url))
        all_keys = {other_key for entry in group for other_key in (entry.key, *entry.aliases)}
        for alias in tuple(all_keys):
            base, separator, event = alias.rpartition(":")
            if separator and cve_by_ghsa.get(base) == key:
                all_keys.add(f"{key}:{event}")
        # CISA and the CNA write plain overviews; an advisory repeats them in Markdown.
        overviews = sorted(
            group, key=lambda entry: (entry.source == "github_advisory", -entry.priority[-1])
        )
        version, publisher, score, vector = _strongest_rating(
            [Rating(e.cvss_version, e.cvss_source, e.cvss, e.cvss_vector) for e in group if e.cvss or e.cvss_vector]
        )
        merged.append(
            replace(
                preferred,
                key=key,
                aliases=tuple(sorted(all_keys - {key})),
                published_at=max(entry.published_at for entry in group),
                priority=_rated_priority(group, score),
                summary=next((entry.summary for entry in overviews if entry.summary), ""),
                products=_products([product for entry in overviews for product in entry.products]),
                cvss=score, cvss_version=version, cvss_source=publisher, cvss_vector=vector,
            )
        )
    return sorted(
        merged, key=lambda entry: (entry.priority, entry.published_at, entry.key), reverse=True
    )


def carries_advisory(entry: Entry) -> bool:
    """Whether the CC BY 4.0 GitHub Advisory Database contributed to an entry."""
    return entry.source == "github_advisory" or any(
        alias.startswith("security:GHSA-") for alias in entry.aliases
    )


def in_kev(entry: Entry) -> bool:
    """Whether CISA lists the entry's CVE in its Known Exploited Vulnerabilities catalog."""
    return f"{entry.key}:kev" in entry.aliases


def advisory(entry: Entry) -> Advisory:
    """What is known about a vulnerability beyond its title and link.

    Each field stays empty when the sources did not provide it; nothing is inferred.
    """
    match = CVE_ID.fullmatch(entry.key.removeprefix("security:"))
    return Advisory(
        products=entry.products,
        summary=entry.summary,
        summary_ja=entry.summary_ja,
        cvss=entry.cvss,
        cvss_version=entry.cvss_version,
        cvss_source=entry.cvss_source,
        cvss_vector=entry.cvss_vector,
        kev=in_kev(entry),
        identifier=match[0] if match else "",
        record=_cve_url(match[0]) if match else "",
        kev_url=f"{KEV_CATALOG}?field_cve={match[0]}" if match and in_kev(entry) else "",
        advisory_url=next((f"{ADVISORY_RECORD}{alias.removeprefix('security:')}" for alias in entry.aliases
                           if alias.startswith("security:GHSA-")), ""),
    )


def credits(entries) -> tuple[Credit, ...]:
    """The security databases whose records a section draws on.

    GitHub Advisory Database content is CC BY 4.0, so a merged entry that carries
    any of it keeps that credit even when another database wrote its title.
    """
    used = {entry.source for entry in entries}
    used |= {"github_advisory" for entry in entries if carries_advisory(entry)}
    if any(in_kev(entry) and entry.cvss_vector for entry in entries):
        used.add("cve_list_v5")
    used |= {"cvss" for entry in entries if entry.cvss or entry.cvss_vector}
    return tuple(
        Credit(name, url, *notice) for key, name, url, notice in DATABASES if key in used
    )


def _parse_time(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("invalid security timestamp")
    moment = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _cutoff(state: dict, now: datetime, key: str = "last_success_at") -> datetime:
    value = state.get(key) or state.get("last_success_at")
    return _parse_time(value) if value else now - timedelta(days=1)


def _identifier(value: object, pattern: re.Pattern[str]) -> str | None:
    return value.upper() if isinstance(value, str) and pattern.fullmatch(value) else None


def _cve_url(identifier: str) -> str:
    return f"https://www.cve.org/CVERecord?id={identifier}"


def _product_name(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold().strip()
    return re.sub(r"[^\w]+", " ", text).strip()


def _is_watched(names: list[str], watched: set[str]) -> bool:
    prefixes = tuple(value[:-1] + " " for value in watched if value.endswith("*"))
    for name in names:
        if not isinstance(name, str):
            continue
        package = name.rsplit(":", 1)[-1]
        normalized = (_product_name(name), _product_name(package))
        if watched.intersection(normalized) or (prefixes and normalized[0].startswith(prefixes)):
            return True
    return False


def _number(value: object) -> int | None:
    if type(value) in (int, float) and 0 <= value <= 10:
        return round(value * 10)
    return None


def _plain(text: object) -> str:
    """Upstream text as one line of plain text, without the Markdown that frames it."""
    if not isinstance(text, str):
        return ""
    return " ".join(MARKDOWN_LINK.sub(r"\1", text).replace("`", "").replace("**", "").split())


def _bounded(text: str, limit: int) -> str:
    """Keep a statement to its opening sentences, or to a cut at a word boundary."""
    if len(text) <= limit:
        return text
    ends = [match.end() for match in SENTENCE_END.finditer(text) if match.end() <= limit]
    if ends:
        return text[: ends[-1]]
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip(",;:") + "…"


def opening(text: str) -> str:
    """What an entry keeps of a source's statement: as many of its opening sentences as fit."""
    return _bounded(text, MAX_STATEMENT)


def concise(text: str) -> str:
    """What an issue shows of a statement."""
    return _bounded(text, MAX_OVERVIEW)


def _overview(*candidates: object) -> str:
    """The first statement of a vulnerability that a source wrote for itself.

    Sources are offered best first: a Japanese description, a title, an English
    description. A statement short enough for an issue is kept whole; a longer
    one keeps its opening sentences.
    """
    stated = [plain for plain in map(_plain, candidates) if plain]
    return next(
        (plain for plain in stated if len(plain) <= MAX_OVERVIEW), opening(stated[0]) if stated else ""
    )


def _descriptions(cna: dict) -> tuple[list[str], list[str]]:
    """The CNA's descriptions in Japanese, and the rest."""
    rows = [
        (str(row.get("lang", "")).lower(), row["value"])
        for row in cna.get("descriptions") or []
        if isinstance(row, dict) and isinstance(row.get("value"), str)
    ]
    japanese = [value for language, value in rows if language.startswith("ja")]
    return japanese, [value for language, value in rows if not language.startswith("ja")]


def _product(vendor: object, product: object) -> str:
    """Name an affected product without repeating its vendor."""
    vendor = " ".join(unicodedata.normalize("NFKC", vendor).split()) if isinstance(vendor, str) else ""
    product = " ".join(unicodedata.normalize("NFKC", product).split()) if isinstance(product, str) else ""
    if not product or vendor.casefold() in NO_VENDOR or vendor.casefold() in product.casefold():
        return product
    return f"{vendor} {product}"


def _products(names: list[str]) -> tuple[str, ...]:
    """Keep distinct product names in the order the sources listed them."""
    seen: dict[str, str] = {}
    for name in names:
        if name:
            seen.setdefault(_product_name(name), name)
    return tuple(seen.values())[:MAX_PRODUCTS]


def _entry(
    source: Source,
    identifier: str,
    title: str,
    url: str,
    published: datetime,
    *,
    source_preference: int,
    score: int = 0,
    watched: bool = False,
    impact: bool = False,
    active: bool = False,
    kev: bool = False,
    ghsa: str | None = None,
    summary: str = "",
    products: tuple[str, ...] = (),
    cvss_version: str = "",
    cvss_source: str = "",
    cvss_vector: str = "",
    already_selected: bool = False,
) -> Entry | None:
    if not (already_selected or score >= 70 or watched or impact or active or kev):
        return None
    key = f"security:{identifier}"
    events = [
        f"{key}:{event}"
        for event, present in (("kev", kev), ("active", active), ("critical", score >= 90))
        if present
    ]
    if ghsa and ghsa != identifier:
        events.append(f"security:{ghsa}")
        if score >= 90:
            events.append(f"security:{ghsa}:critical")
    return Entry(
        category="security",
        source=source.id,
        title=title,
        url=url,
        key=key,
        published_at=published,
        aliases=tuple(events),
        priority=(int(kev), int(active), int(score >= 90), int(watched), int(impact),
                  score, source_preference),
        summary=summary,
        products=products,
        cvss=score,
        cvss_version=cvss_version,
        cvss_source=cvss_source,
        cvss_vector=cvss_vector,
    )


def _collect_kev(source: Source, client: HttpClient, state: dict, watched: set[str]) -> Collection:
    try:
        catalog = client.get(source.url).json()
    except HttpError:
        fallback = source.options.get("fallback_url")
        if not fallback:
            raise
        catalog = client.get(fallback).json()

    rows = catalog.get("vulnerabilities") if isinstance(catalog, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty or invalid CISA KEV catalog")
    known = set(state.get("known", []))
    initial = "known" not in state
    entries = []
    for row in rows:
        identifier = _identifier(row.get("cveID"), CVE_ID)
        if identifier is None:
            raise ValueError("invalid CVE identifier in CISA KEV catalog")
        if identifier not in known and not initial:
            title = row.get("vulnerabilityName") or identifier
            url = f"{KEV_CATALOG}?field_cve={identifier}"
            entry = _entry(
                source, identifier, title, url, _parse_time(row["dateAdded"]),
                source_preference=3, active=True, kev=True,
                impact=bool(IMPACT.search(title)),
                watched=_is_watched([row.get("product", "")], watched),
                summary=_overview(row.get("shortDescription")),
                products=_products([_product(row.get("vendorProject"), row.get("product"))]),
            )
            entries.append(entry)
        known.add(identifier)
    return Collection(entries, {**state, "known": sorted(known)})


def _delta_batches(client: HttpClient, url: str) -> list:
    data = client.get(url, max_bytes=64 * 1024 * 1024).json()
    if not isinstance(data, list) or not data:
        raise ValueError("empty or invalid CVE delta log")
    return data


def _archive_log(source: Source, client: HttpClient, oldest: datetime) -> str:
    url = source.options.get("archive_commits_url", ARCHIVE_COMMITS)
    params = {
        "path": "cves/deltaLog.json",
        "until": (oldest + timedelta(days=1)).isoformat(),
        "per_page": 1,
    }
    commits = client.get(url, params=params).json()
    sha = commits[0].get("sha") if isinstance(commits, list) and commits else None
    if not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{40}", sha):
        raise ValueError("CVE archive did not provide a commit")
    return f"{RAW_CVE}{sha}/cves/deltaLog.json"


def _list_cve_changes(source: Source, client: HttpClient, since: datetime) -> tuple[dict, datetime]:
    changed = {}
    latest = since
    oldest_seen = None
    url = source.url
    for _ in range(MAX_ARCHIVES + 1):
        batches = _delta_batches(client, url)
        oldest = None
        for batch in batches:
            moment = _parse_time(batch["fetchTime"])
            oldest = moment if oldest is None else min(oldest, moment)
            latest = max(latest, moment)
            if moment < since:
                continue
            if batch.get("error"):
                raise ValueError("upstream CVE delta log reports an incomplete batch")
            for record in batch["new"] + batch["updated"]:
                identifier = _identifier(record.get("cveId"), CVE_ID)
                if identifier is None:
                    raise ValueError("invalid CVE identifier in delta log")
                existing = changed.get(identifier)
                prior = _parse_time(existing["fetched_at"]) if existing else since
                if moment > prior:
                    changed[identifier] = {
                        "fetched_at": moment.isoformat(),
                        "updated_at": record.get("dateUpdated"),
                    }
        if oldest <= since:
            return changed, latest
        if oldest_seen is not None and oldest >= oldest_seen:
            raise ValueError("CVE archive did not extend the available history")
        oldest_seen = oldest
        url = _archive_log(source, client, oldest)
    raise ValueError("CVE archive lookup limit reached before the saved cursor")


def _record_url(identifier: str) -> str:
    _, year, sequence = identifier.split("-")
    return f"{RAW_CVE}main/cves/{year}/{sequence[:-3]}xxx/{identifier}.json"


def _cve_entry(
    source: Source, record: dict, identifier: str, fetched_at: str, watched: set[str],
    *, already_selected: bool = False,
) -> Entry | None:
    meta = record["cveMetadata"]
    if _identifier(meta.get("cveId"), CVE_ID) != identifier:
        raise ValueError("CVE record disagrees with its identifier")
    status = meta.get("state")
    if status in {"REJECTED", "RESERVED"}:
        return None
    if status != "PUBLISHED":
        raise ValueError("unknown CVE record state")
    containers = record["containers"]
    cna = containers["cna"]
    score = 0
    active = False
    affected = []
    ratings: list[Rating] = []
    japanese, others = _descriptions(cna)
    products = [
        _product(item.get("vendor"), item.get("product") or item.get("packageName"))
        for item in cna.get("affected", [])
        if isinstance(item, dict)
    ]
    for container in (cna, *containers.get("adp", [])):
        affected.extend(
            value
            for product in container.get("affected", [])
            for value in (product.get("product", ""), product.get("packageName", ""))
        )
        provider = container.get("providerMetadata", {}).get("shortName", "")
        if not isinstance(provider, str):
            provider = ""
        for metric in container.get("metrics", []):
            for metric_name, value in metric.items():
                if metric_name.startswith("cvss") and isinstance(value, dict):
                    base = _number(value.get("baseScore"))
                    if base is not None:
                        ratings.append(Rating(_cvss_version(metric_name, value), provider, base,
                                             _vector(value.get("vectorString"))))
            if provider.upper() == "CISA-ADP":
                other = metric.get("other", {})
                if other.get("type") == "ssvc":
                    active |= any(
                        isinstance(value, str) and value.casefold() == "active"
                        for option in other.get("content", {}).get("options", [])
                        for value in (option.get("Exploitation"),)
                    )
    version, publisher, score, vector = _strongest_rating(ratings)
    return _entry(
        source, identifier, identifier, _cve_url(identifier),
        _parse_time(meta.get("dateUpdated") or meta.get("datePublished") or fetched_at),
        source_preference=1, already_selected=already_selected, score=score, active=active, watched=_is_watched(affected, watched),
        impact=bool(IMPACT.search(cna.get("title") or "")),
        summary=_overview(*japanese, cna.get("title"), *others),
        products=_products(products), cvss_version=version, cvss_source=publisher, cvss_vector=vector,
    )


def fill_scores(entries: tuple[Entry, ...], client: HttpClient, source: Source) -> tuple[Entry, ...]:
    """Resolve only selected CVEs, independently of the incremental CVE backlog."""
    def fill(entry: Entry) -> Entry:
        if entry.category != "security" or cvss_matches(entry.cvss, entry.cvss_vector):
            return entry
        identifier = advisory(entry).identifier
        if not identifier:
            return entry
        try:
            record = client.get(_record_url(identifier)).json()
            detail = _cve_entry(source, record, identifier, entry.published_at.isoformat(), set(),
                                already_selected=True)
        except (HttpError, OSError, KeyError, TypeError, ValueError):
            return entry
        if not detail or not cvss_matches(detail.cvss, detail.cvss_vector):
            return entry
        return replace(entry, cvss=detail.cvss, cvss_vector=detail.cvss_vector,
                       cvss_version=detail.cvss_version, cvss_source=detail.cvss_source)

    with ThreadPoolExecutor(max_workers=4) as workers:
        return tuple(workers.map(fill, entries))


def _vector(value: object) -> str:
    """The CVSS vector of an assessment, when it is a plausible vector string."""
    return value if isinstance(value, str) and len(value) <= 512 and VECTOR.fullmatch(value) else ""


def cvss_matches(score: int, vector: str) -> bool:
    """Check the published base score without changing the source's vector."""
    if not _vector(vector) or not 0 <= score <= 100:
        return False
    try:
        if vector.startswith("CVSS:4.0/"):
            metrics = CVSS4(vector).metrics
            base_vector = "/".join(["CVSS:4.0", *(f"{key}:{metrics[key]}" for key in CVSS4_BASE_METRICS)])
            base, = CVSS4(base_vector).scores()
        else:
            assessment = CVSS3(vector) if vector.startswith("CVSS:3.") else CVSS2(vector)
            base = assessment.scores()[0]
    except CVSSError:
        return False
    return round(base * 10) == score


def _cvss_version(metric_name: str, value: dict) -> str:
    """Read the CVSS version of a metric from its vector, its version field or its key."""
    for text in (value.get("vectorString"), value.get("version")):
        if isinstance(text, str):
            vector = CVSS_VECTOR.search(text)
            if vector or re.fullmatch(r"\d+\.\d+", text):
                return vector[1] if vector else text
    key = CVSS_KEY.fullmatch(metric_name)
    return f"{key[1]}.{key[2]}" if key else ""


def _rated_priority(entries: list[Entry], score: int) -> tuple[int, ...]:
    """Combine the entries' ranking, with the severity slots taken from the published rating."""
    priority = list(map(max, zip(*(entry.priority for entry in entries))))
    if score and len(priority) == 7:
        priority[2], priority[5] = int(score >= 90), score
    return tuple(priority)


def _version_order(version: str) -> tuple[int, int]:
    """Sort CVSS versions numerically; an unrecognised one ranks below the known versions."""
    match = re.fullmatch(r"(\d+)\.(\d+)", version)
    return (int(match[1]), int(match[2])) if match else (0, 0)


def _strongest_rating(ratings: list[Rating]) -> Rating:
    """The newest CVSS version among the ratings, then the highest base score within it.

    Base scores of different CVSS versions are not on the same scale, so a record
    rated under several versions yields one assessment rather than their maximum.
    """
    return max(
        ratings, key=lambda rating: (_version_order(rating.version), rating.score, bool(rating.vector))
    ) if ratings else Rating("", "", 0)


def _bulk_records(client: HttpClient, pending: dict) -> dict[str, dict]:
    """Read the official cumulative delta zip for each recent UTC day, in memory."""
    wanted = {values["fetched_at"][:10] for values in pending.values()}
    wanted = set(sorted(wanted, reverse=True)[:3])
    try:
        releases = client.get(RELEASES, params={"per_page": 80}).json()
    except (HttpError, ValueError):
        return {}
    if not isinstance(releases, list):
        return {}
    selected: dict[str, str] = {}
    for release in releases:
        for asset in release.get("assets", []):
            name = asset.get("name", "")
            url = asset.get("browser_download_url", "")
            match = DELTA_ASSET.fullmatch(name)
            if match and match[1] in wanted and url.startswith(RELEASE_DOWNLOAD):
                selected.setdefault(match[1], url)
        if wanted == selected.keys():
            break

    records = {}
    for _, url in sorted(selected.items(), reverse=True):
        try:
            reply = client.get(url, max_bytes=16 * 1024 * 1024)
            with ZipFile(BytesIO(reply.body)) as archive:
                for item in archive.infolist():
                    member = PurePosixPath(item.filename)
                    identifier = member.stem
                    details = pending.get(identifier)
                    if (
                        not details or identifier in records or member.suffix != ".json"
                        or item.file_size > 1024 * 1024 or not details.get("updated_at")
                    ):
                        continue
                    try:
                        record = json.loads(archive.read(item))
                        date_updated = _parse_time(record["cveMetadata"]["dateUpdated"])
                        if date_updated >= _parse_time(details["updated_at"]):
                            records[identifier] = record
                    except (ValueError, KeyError, TypeError):
                        continue
        except (HttpError, BadZipFile, NotImplementedError, RuntimeError, OSError):
            continue
    return records


def _collect_cve(
    source: Source, client: HttpClient, state: dict, now: datetime, watched: set[str]
) -> Collection:
    since = _cutoff(state, now, "delta_seen_through")
    changed, latest = _list_cve_changes(source, client, since)
    pending = {**state.get("pending_records", {}), **changed}
    next_pending = dict(pending)
    bulk = _bulk_records(client, pending) if len(pending) > 25 else {}

    def fetch(item: tuple[str, dict]) -> tuple[str, Entry | None, bool]:
        identifier, dates = item
        try:
            record = bulk[identifier] if identifier in bulk else client.get(_record_url(identifier)).json()
            return identifier, _cve_entry(source, record, identifier, dates["fetched_at"], watched), True
        except (HttpError, KeyError, TypeError, ValueError):
            return identifier, None, False

    entries = []
    individual = sorted(
        ((identifier, dates) for identifier, dates in pending.items() if identifier not in bulk),
        key=lambda item: (item[1]["fetched_at"], item[0]),
    )[:MAX_RECORDS_PER_RUN]
    batch = [(identifier, pending[identifier]) for identifier in bulk] + individual
    with ThreadPoolExecutor(max_workers=4) as workers:
        for identifier, entry, succeeded in workers.map(fetch, batch):
            if succeeded:
                next_pending.pop(identifier)
            if entry is not None:
                entries.append(entry)
    return Collection(
        entries,
        {**state, "delta_seen_through": latest.isoformat(), "pending_records": next_pending},
        complete=not next_pending,
    )


def _next_ghsa_page(response, source: Source) -> str | None:
    link = response.headers.get("Link", "")
    match = re.search(r'<([^>]+)>;\s*rel="next"', link)
    if match is None:
        return None
    page = urlsplit(match.group(1))
    path = urlsplit(source.url).path
    if page.scheme != "https" or page.netloc != "api.github.com" or page.path != path:
        raise ValueError("unexpected GitHub advisory next-page URL")
    return match.group(1)


def _ghsa_overview(row: dict) -> object:
    """Read the summary section of a reviewed advisory's Markdown description."""
    overview = re.search(
        r"(?is)#{1,6}\s*summary\s*:?\s*(.+?)(?=\n\s*#{1,6}\s|\Z)", row.get("description") or ""
    )
    return overview[1] if overview else None


def _ghsa_entry(source: Source, row: dict, since: datetime, watched: set[str]) -> Entry | None:
    if row.get("withdrawn_at"):
        return None
    ghsa = _identifier(row.get("ghsa_id"), GHSA_ID)
    if ghsa is None:
        raise ValueError("invalid GitHub advisory identifier")
    identifier = _identifier(row.get("cve_id"), CVE_ID) or ghsa
    modified = _parse_time(row.get("updated_at") or row["published_at"])
    if modified < since:
        return None
    cvss_version, _, score, vector = _strongest_rating(_ghsa_ratings(row))
    packages = [
        item.get("package") or {} for item in row.get("vulnerabilities", []) if isinstance(item, dict)
    ]
    affected = [package.get("name", "") for package in packages]
    title = row.get("summary") or identifier
    return _entry(
        source, identifier, title, f"https://github.com/advisories/{ghsa}", modified,
        source_preference=2, score=score, watched=_is_watched(affected, watched),
        impact=bool(IMPACT.search(title)), ghsa=ghsa, summary=_overview(_ghsa_overview(row)),
        products=_products([
            f"{package['name']} ({package['ecosystem']})" if package.get("ecosystem") else package["name"]
            for package in packages if isinstance(package.get("name"), str)
        ]),
        cvss_version=cvss_version, cvss_source=ADVISORY_SOURCE, cvss_vector=vector,
    )


def _ghsa_ratings(row: dict) -> list[Rating]:
    """Rate an advisory once per CVSS version that GitHub published a base score for."""
    severities = row.get("cvss_severities")
    published = [(None, row.get("cvss"))]
    if isinstance(severities, dict):
        published.extend(severities.items())
    ratings = []
    for key, value in published:
        if not isinstance(value, dict) or (score := _number(value.get("score"))) is None:
            continue
        vector = CVSS_VECTOR.search(value.get("vector_string") or "")
        major = {"cvss_v4": "4", "cvss_v3": "3"}.get(key or "", "")
        ratings.append(Rating(vector[1] if vector else major, ADVISORY_SOURCE, score,
                               _vector(value.get("vector_string"))))
    return ratings


def _collect_ghsa(
    source: Source, client: HttpClient, state: dict, now: datetime, watched: set[str]
) -> Collection:
    since = _cutoff(state, now)
    params = {
        "type": "reviewed",
        "modified": f"{since.date().isoformat()}..{now.date().isoformat()}",
        "sort": "updated",
        "direction": "desc",
        "per_page": 100,
    }
    url = source.url
    entries = []
    seen = set()
    for _ in range(MAX_GHSA_PAGES):
        if url in seen:
            break
        seen.add(url)
        try:
            response = client.get(url, params=params)
            rows = response.json()
            if not isinstance(rows, list):
                raise ValueError("invalid GitHub advisory response")
            entries.extend(entry for row in rows
                           if (entry := _ghsa_entry(source, row, since, watched)) is not None)
            url = _next_ghsa_page(response, source)
        except (HttpError, KeyError, TypeError, ValueError):
            return Collection(entries, state, complete=False)
        if url is None:
            return Collection(entries, state)
        params = None
    return Collection(entries, state, complete=False)
