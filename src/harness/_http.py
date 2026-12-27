"""Shared HTTP GET with exponential backoff on 429/5xx + a descriptive, non-PII User-Agent.

Proportionate hardening for a low-volume *personal* tool: serial, interactive, a handful of calls
per turn — NOT a rate limiter (a token bucket would be over-engineering for this load). One place
for the backoff policy + the UA, so every domain's call path behaves identically.

The default UA identifies the *tool* only: `harness/<version>`, **zero PII**. It identifies the
software, never the person running it.

Providers disagree about a contact, so it is opt-in per host (verified 2026-10-27):
- Wikimedia's robot policy refuses a UA without contact information (403); `CONTACT_USER_AGENT`
  adds the public project page: `harness/<version> (+<project URL>)`.
- SEC's data.sec.gov refuses that same contact form (403) and accepts the bare default.
So the contact form is sent only where a provider's policy requires it. Never an email.
"""

from __future__ import annotations

import threading
import time
from http.cookiejar import DefaultCookiePolicy

import httpx

from harness import __version__

PROJECT_URL = "https://github.com/thwomp-io/watchman"
USER_AGENT = f"harness/{__version__}"
CONTACT_USER_AGENT = f"{USER_AGENT} (+{PROJECT_URL})"  # only for hosts that require a contact

_RETRY_STATUS = {429, 500, 502, 503, 504}

_shared: httpx.Client | None = None
_shared_lock = threading.Lock()


def shared_client() -> httpx.Client:
    """The process's one client for calls that bring none of their own. It keeps connections open, so
    a verb that asks one host several times pays for the TLS handshake once. It stores no cookies:
    calls stay independent of each other, as they were when each opened its own client."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = httpx.Client()
            _shared.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        return _shared


def get_with_retry(
    url: str,
    *,
    params: dict[str, str | int] | None = None,
    headers: dict[str, str] | None = None,
    client: httpx.Client | None = None,
    timeout: float = 30.0,
    retries: int = 3,
    base_delay: float = 1.0,
    follow_redirects: bool = False,
    allow_status: set[int] | None = None,
) -> httpx.Response:
    """GET `url`, retrying on 429/5xx with exponential backoff (base_delay * 2**attempt).

    A non-PII `User-Agent` is always set (caller headers win on collision otherwise). A passed
    `client` carries its own redirect/timeout config; the clientless path honors `follow_redirects`
    (the image-download path needs it).

    `allow_status` is a set of status codes the caller wants returned (not raised, not retried) so it
    can inspect them — e.g. EDGAR returns 404 when a filer simply doesn't report a concept tag, an
    expected outcome in a fallback loop rather than an error.
    """
    merged = {"User-Agent": USER_AGENT, **(headers or {})}
    last: Exception | None = None
    for attempt in range(retries):
        try:
            if client is not None:
                resp = client.get(url, params=params, headers=merged)
            else:
                resp = shared_client().get(
                    url, params=params, headers=merged,
                    timeout=timeout, follow_redirects=follow_redirects,
                )
        except httpx.HTTPError as e:  # transport-level: DNS, connect, read timeout
            last = e
            time.sleep(base_delay * 2**attempt)
            continue
        if allow_status and resp.status_code in allow_status:
            return resp
        if resp.status_code in _RETRY_STATUS:
            last = httpx.HTTPStatusError(
                f"HTTP {resp.status_code}", request=resp.request, response=resp
            )
            time.sleep(base_delay * 2**attempt)
            continue
        if 400 <= resp.status_code < 500:
            # A non-429 4xx is the server's FINAL answer (a moved board token, a bad id, a key
            # the caller doesn't hold) — retrying it costs 3x the wall-clock for the same reply.
            # Raised immediately as the HTTPStatusError callers already catch (it subclasses
            # HTTPError), carrying the response so a provider can name the code + a hint.
            raise httpx.HTTPStatusError(
                f"HTTP {resp.status_code} from {url}", request=resp.request, response=resp
            )
        resp.raise_for_status()
        return resp
    raise httpx.HTTPError(f"request to {url} failed after {retries} attempts: {last}")


def describe_http_error(e: httpx.HTTPError, *, hint_404: str | None = None) -> str:
    """A one-line, provider-facing description of a failed request: the status when there is one
    (plus an optional 404 hint — the recurring case is a board token that moved ATS), else the
    transport error. Providers wrap this into `ProviderError` so one dead source is a loud row,
    never an aborted run, and never a silent empty result."""
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        if code == 404 and hint_404:
            return f"HTTP 404 ({hint_404})"
        return f"HTTP {code}"
    return f"transport error: {e}"


def post_with_retry(
    url: str,
    *,
    json_body: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
    client: httpx.Client | None = None,
    timeout: float = 30.0,
    retries: int = 3,
    base_delay: float = 1.0,
) -> httpx.Response:
    """POST `url` with a JSON body, same retry/UA semantics as `get_with_retry` (Workday CXS et al.).
    A passed `client` keeps the connection open between calls and carries its own timeout."""
    merged = {"User-Agent": USER_AGENT, **(headers or {})}
    last: Exception | None = None
    for attempt in range(retries):
        try:
            if client is not None:
                resp = client.post(url, json=json_body, headers=merged)
            else:
                resp = shared_client().post(url, json=json_body, headers=merged, timeout=timeout)
            if resp.status_code in _RETRY_STATUS:
                last = httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp
                )
                time.sleep(base_delay * 2**attempt)
                continue
            return resp
        except httpx.HTTPError as e:
            last = e
            time.sleep(base_delay * 2**attempt)
    raise httpx.HTTPError(f"POST to {url} failed after {retries} attempts: {last}")
