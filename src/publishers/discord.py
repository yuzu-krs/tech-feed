import json
import math
import re
from http.client import HTTPException
from time import sleep
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from src.formatters.embed import embed_fits
from src.formatters.markdown import MAX_MESSAGE_LENGTH, message_length

_WEBHOOK_PATH = re.compile(r"/api(?:/v[0-9]+)?/webhooks/[0-9]+/[A-Za-z0-9._~-]+/?")
_HOSTS = frozenset({"discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"})
_RESPONSE_LIMIT = 65_536
_WEBHOOK_TIMEOUT = 30
_MAX_ATTEMPTS = 4
_RETRY_BUDGET = 30.0


class DiscordRejected(RuntimeError):
    """Discord did not accept the message."""


class DiscordUncertain(RuntimeError):
    """The request may already have created a Discord message."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _wait_url(webhook_url: str) -> str:
    try:
        url = urlsplit(webhook_url)
        valid = (
            url.scheme == "https"
            and url.hostname in _HOSTS
            and url.port in {None, 443}
            and url.username is None
            and not url.fragment
            and _WEBHOOK_PATH.fullmatch(url.path)
            and not any(char.isspace() for char in webhook_url)
        )
    except ValueError:
        valid = False
    if not valid:
        raise DiscordRejected("Invalid Discord webhook URL")

    query = [(key, value) for key, value in parse_qsl(url.query) if key != "wait"]
    return urlunsplit(url._replace(query=urlencode([*query, ("wait", "true")])))


def _retry_after(error: HTTPError, attempt: int) -> float:
    values = [error.headers.get("Retry-After"), error.headers.get("X-RateLimit-Reset-After")]
    # Headers normally provide the delay; use the JSON delay when headers are absent.
    if not any(values):
        try:
            payload = json.loads(error.read(_RESPONSE_LIMIT))
            if isinstance(payload, dict):
                values.append(payload.get("retry_after"))
        except (ValueError, OSError, HTTPException):
            pass

    for value in values:
        try:
            delay = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(delay) and delay >= 0:
            return delay
    return float(2**attempt)


def _confirmed_id(data: bytes) -> str:
    try:
        payload = json.loads(data)
        if isinstance(payload, dict):
            message_id = payload.get("id")
            if isinstance(message_id, str) and message_id.isascii() and message_id.isdecimal():
                return message_id
    except ValueError:
        pass
    raise DiscordUncertain("Discord did not confirm a message ID")


def send(webhook_url: str, content: str | dict) -> str:
    payload = {"allowed_mentions": {"parse": []}}
    if isinstance(content, dict):
        if not embed_fits(content):
            raise DiscordRejected("Invalid Discord embed length")
        # Discord applies the 6,000-character budget across the complete
        # message, so each card must be sent in its own webhook request.
        payload["embeds"] = [content]
    else:
        # Older prepared messages keep their original retry format.
        if not content or message_length(content) > MAX_MESSAGE_LENGTH:
            raise DiscordRejected("Invalid Discord message length")
        payload.update(content=content, flags=1 << 2)

    url = _wait_url(webhook_url.strip())
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "tech-feed/1.0"},
        method="POST",
    )
    budget = _RETRY_BUDGET
    for attempt in range(_MAX_ATTEMPTS):
        try:
            with _OPENER.open(request, timeout=_WEBHOOK_TIMEOUT) as response:
                return _confirmed_id(response.read(_RESPONSE_LIMIT))
        except HTTPError as error:
            with error:
                if 300 <= error.code < 500 and error.code != 429:
                    raise DiscordRejected(f"Discord rejected the message (HTTP {error.code})") from None
                if error.code != 429:
                    raise DiscordUncertain(f"Discord returned HTTP {error.code}") from None
                delay = _retry_after(error, attempt)
            if delay > budget or attempt == _MAX_ATTEMPTS - 1:
                break
            sleep(delay)
            budget -= delay
        except TimeoutError:
            raise DiscordUncertain(f"Discord request timed out after {_WEBHOOK_TIMEOUT}s") from None
        except (OSError, HTTPException):
            raise DiscordUncertain("Discord connection ended before confirmation") from None
    raise DiscordRejected("Discord rate limit prevented delivery")
