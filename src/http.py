"""Bounded HTTP reads shared by the public collectors."""

import gzip
import json
import time
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import Message
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

USER_AGENT = "tech-feed/1.0 (+https://github.com/yuzu-krs/tech-feed)"
DEFAULT_MAX_BYTES = 8 * 1024 * 1024
# The only headers that follow a redirect to another host. Anything else may
# hold a credential: an Authorization bearer, an API key.
_PUBLIC_HEADERS = frozenset({"accept", "accept-encoding", "user-agent"})


class HttpError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
        body: bytes = b"",
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        # The start of the error document, for a caller that reads the API's own
        # explanation. It is upstream text: it belongs in a log only through one.
        self.body = body


def _explain(error: HTTPError) -> bytes:
    """The start of an error document, decompressed when the server sent it compressed."""
    try:
        body = error.read(8192)
    except (OSError, EOFError, ValueError, HTTPException):
        return b""
    if body[:2] == b"\x1f\x8b":
        try:
            body = zlib.decompressobj(31).decompress(body, 2048)
        except zlib.error:
            return b""
    return body[:2048]


@dataclass(frozen=True)
class Response:
    body: bytes
    headers: Message
    url: str
    status: int

    def json(self):
        return json.loads(self.body)


class _Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.username is not None:
            raise HttpError("unsafe redirect", status=code)
        request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if request and urlsplit(req.full_url).hostname != target.hostname:
            for name in list(request.headers):
                if name.lower() not in _PUBLIC_HEADERS:
                    request.remove_header(name)
        return request


def _retry_after(headers: Message) -> float | None:
    value = headers.get("Retry-After")
    if value is not None:
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                when = parsedate_to_datetime(value).replace(tzinfo=timezone.utc)
                return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                return None
    if headers.get("X-RateLimit-Remaining") == "0":
        try:
            return max(0.0, float(headers["X-RateLimit-Reset"]) - time.time())
        except (ValueError, TypeError):
            return None
    return None


class HttpClient:
    def __init__(
        self,
        *,
        timeout: float = 20,
        attempts: int = 3,
        max_wait: float = 120,
        github_token: str = "",
        min_intervals: dict[str, float] | None = None,
    ) -> None:
        self.timeout = timeout
        self.attempts = attempts
        self.max_wait = max_wait
        self.github_token = github_token
        self.min_intervals = min_intervals or {}
        self._requests_at: dict[str, float] = {}
        self._interval_lock = Lock()
        self._opener = build_opener(_Redirect())

    def get(
        self,
        url: str,
        *,
        params: dict | None = None,
        headers: dict | None = None,
        max_bytes: int | None = None,
    ) -> Response:
        return self._send(url, params=params, headers=headers, max_bytes=max_bytes)

    def post(
        self,
        url: str,
        *,
        body: bytes,
        headers: dict | None = None,
        max_bytes: int | None = None,
        timeout: float | None = None,
    ) -> Response:
        """Send a body to an HTTPS endpoint, under the same retries and size limits as a read."""
        return self._send(url, headers=headers, max_bytes=max_bytes, data=body, timeout=timeout)

    def _send(
        self,
        url: str,
        *,
        params: dict | None = None,
        headers: dict | None = None,
        max_bytes: int | None = None,
        data: bytes | None = None,
        timeout: float | None = None,
    ) -> Response:
        target = urlsplit(url)
        if target.scheme != "https" or not target.hostname or target.username is not None:
            raise HttpError("invalid HTTPS endpoint")
        if target.fragment:
            url = url.split("#", 1)[0]
        if params:
            url += ("&" if target.query else "?") + urlencode(params, doseq=True)
        request_headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
        request_headers.update(headers or {})
        if target.netloc == "api.github.com" and self.github_token:
            request_headers.setdefault("Authorization", f"Bearer {self.github_token}")
        size_limit = max_bytes or DEFAULT_MAX_BYTES
        host = target.hostname
        for attempt in range(self.attempts):
            with self._interval_lock:
                now = time.monotonic()
                due = max(now, self._requests_at.get(host, now))
                self._requests_at[host] = due + self.min_intervals.get(host, 0)
            if due > now:
                time.sleep(due - now)
            transient = True
            try:
                request = Request(url, headers=request_headers, data=data)
                with self._opener.open(request, timeout=timeout or self.timeout) as reply:
                    if reply.headers.get("Content-Encoding", "").lower() == "gzip":
                        with gzip.GzipFile(fileobj=reply) as compressed:
                            body = compressed.read(size_limit + 1)
                    else:
                        body = reply.read(size_limit + 1)
                    if len(body) > size_limit:
                        raise HttpError("response exceeds size limit")
                    return Response(body, reply.headers, reply.url, reply.status)
            except HTTPError as exc:
                status = exc.code
                retry_after = _retry_after(exc.headers)
                transient = status in {408, 429, 500, 502, 503, 504} or (
                    status == 403 and retry_after is not None
                )
                body = _explain(exc)
                exc.close()
                error = HttpError(f"HTTP {status}", status=status, retry_after=retry_after, body=body)
            except (URLError, TimeoutError, OSError, EOFError) as exc:
                error = HttpError(f"HTTP read failed ({type(exc).__name__})")
            delay = max(2**attempt, error.retry_after or 0)
            if not transient or attempt + 1 == self.attempts or delay > self.max_wait:
                raise error from None
            time.sleep(delay)
        raise HttpError("no HTTP attempts configured")
