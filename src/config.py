"""Load and validate the daily feed configuration."""

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from src.models import CATEGORIES, Source

SOURCE_CATEGORIES = {
    "zenn": "news",
    "qiita": "news",
    "gigazine": "news",
    "openai_models": "models",
    "anthropic_models": "models",
    "deepmind_models": "models",
    "zai_models": "models",
    "mistral_models": "models",
    "hf_models": "models",
    "arena": "benchmark",
    "cisa_kev": "security",
    "cve": "security",
    "ghsa": "security",
    "rss": "releases",
    "github_release": "releases",
}


@dataclass(frozen=True)
class Config:
    settings: dict
    watchlist: dict
    sources: tuple[Source, ...]


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a YAML mapping")
    return data


def _https(url: str) -> bool:
    if not isinstance(url, str):
        return False
    target = urlsplit(url)
    return target.scheme == "https" and bool(target.hostname) and target.username is None


def load_config(directory: Path) -> Config:
    settings = _load(directory / "settings.yml")
    watchlist = _load(directory / "watchlist.yml")
    sources_data = _load(directory / "sources.yml")
    if not _https(settings.get("feed_url", "")):
        raise ValueError("settings.yml requires an HTTPS feed_url")
    limits = settings.get("max_items", {})
    for category in CATEGORIES:
        limit = limits.get(category)
        if category == "news":
            if not isinstance(limit, dict) or set(limit) != {"Zenn", "Qiita", "GIGAZINE"} or any(
                type(count) is not int or count < 1 for count in limit.values()
            ):
                raise ValueError("max_items.news requires a positive limit for each publisher")
            continue
        if type(limit) is not int or limit < 1:
            raise ValueError(f"invalid max_items for {category}")
    if limits["benchmark"] != 5:
        raise ValueError("each Arena ranking requires exactly five ranks")
    http = settings.get("http", {})
    for key in ("timeout_seconds", "attempts", "max_wait_seconds"):
        if type(http.get(key)) is not int or http[key] < 1:
            raise ValueError(f"invalid HTTP setting {key}")
    translation = settings.get("translation")
    models = translation.get("models") if isinstance(translation, dict) else None
    # Each model name becomes part of the API URL.
    if not isinstance(models, list) or not models or len(set(map(str, models))) != len(models) or any(
        not isinstance(model, str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,63}", model) for model in models
    ):
        raise ValueError("settings.yml requires translation models")
    if type(translation.get("timeout_seconds")) is not int or translation["timeout_seconds"] < 1:
        raise ValueError("invalid translation setting timeout_seconds")

    sources: list[Source] = []
    ids: set[str] = set()
    for entry in sources_data["sources"]:
        source = Source(**{key: val for key, val in entry.items() if key != "enabled"})
        if source.id in ids:
            raise ValueError(f"duplicate source id {source.id}")
        ids.add(source.id)
        if SOURCE_CATEGORIES.get(source.kind) != source.category or not _https(source.url):
            raise ValueError(f"invalid source {source.id}")
        if entry.get("enabled", True):
            sources.append(source)

    release_options = sources_data.get("github_releases", {})
    if release_options.get("enabled", True):
        for repo in watchlist.get("github_repositories", []):
            owner, slash, name = repo.partition("/")
            if not slash or not all(
                part and all(char.isalnum() or char in ".-_" for char in part)
                for part in (owner, name)
            ):
                raise ValueError(f"invalid GitHub repository {repo}")
            source_id = f"github_release:{repo.lower()}"
            if source_id in ids:
                raise ValueError(f"duplicate GitHub repository {repo}")
            ids.add(source_id)
            sources.append(
                Source(
                    source_id,
                    release_options.get("name", "GitHub Releases"),
                    "releases",
                    "github_release",
                    f"https://github.com/{repo}/releases.atom",
                    {"repo": repo},
                )
            )
    return Config(settings, watchlist, tuple(sources))
