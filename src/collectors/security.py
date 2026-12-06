"""Collect defensive advisory metadata from CISA, CVE and GitHub."""

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from src.http import HttpClient, HttpError
from src.models import Collection, Entry, Source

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
        merged.append(
            replace(
                preferred,
                key=key,
                aliases=tuple(sorted(all_keys - {key})),
                published_at=max(entry.published_at for entry in group),
                priority=tuple(map(max, zip(*(entry.priority for entry in group)))),
            )
        )
    return sorted(
        merged, key=lambda entry: (entry.priority, entry.published_at, entry.key), reverse=True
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


def _number(value: object) -> int:
    if type(value) in (int, float) and 0 <= value <= 10:
        return round(value * 10)
    return 0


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
) -> Entry | None:
    if not (score >= 70 or watched or impact or active or kev):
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
            url = f"https://www.cisa.gov/known-exploited-vulnerabilities-catalog?field_cve={identifier}"
            entry = _entry(
                source, identifier, title, url, _parse_time(row["dateAdded"]),
                source_preference=3, active=True, kev=True,
                impact=bool(IMPACT.search(title)),
                watched=_is_watched([row.get("product", "")], watched),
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
    source: Source, record: dict, identifier: str, fetched_at: str, watched: set[str]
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
    for container in (cna, *containers.get("adp", [])):
        affected.extend(
            value
            for product in container.get("affected", [])
            for value in (product.get("product", ""), product.get("packageName", ""))
        )
        adp_name = container.get("providerMetadata", {}).get("shortName", "")
        for metric in container.get("metrics", []):
            for metric_name, value in metric.items():
                if metric_name.startswith("cvss") and isinstance(value, dict):
                    score = max(score, _number(value.get("baseScore")))
            if adp_name.upper() == "CISA-ADP":
                other = metric.get("other", {})
                if other.get("type") == "ssvc":
                    active |= any(
                        isinstance(value, str) and value.casefold() == "active"
                        for option in other.get("content", {}).get("options", [])
                        for value in (option.get("Exploitation"),)
                    )
    return _entry(
        source, identifier, identifier, _cve_url(identifier),
        _parse_time(meta.get("dateUpdated") or meta.get("datePublished") or fetched_at),
        source_preference=1, score=score, active=active, watched=_is_watched(affected, watched),
        impact=bool(IMPACT.search(cna.get("title") or "")),
    )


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
    cvss = (row.get("cvss_severities") or {}).values()
    score = max(
        _number((row.get("cvss") or {}).get("score")),
        max((_number((severity or {}).get("score")) for severity in cvss), default=0),
    )
    affected = [(item.get("package") or {}).get("name", "") for item in row.get("vulnerabilities", [])]
    title = row.get("summary") or identifier
    return _entry(
        source, identifier, title, f"https://github.com/advisories/{ghsa}", modified,
        source_preference=2, score=score, watched=_is_watched(affected, watched),
        impact=bool(IMPACT.search(title)), ghsa=ghsa,
    )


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
