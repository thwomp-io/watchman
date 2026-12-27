"""levels.fyi's free MCP server: a company's pay by level, read-only.

`https://www.levels.fyi/llms.txt` points agents here ("free MCP server: salaries, company levels,
jobs"). It replaced the `.md` salary pages as this lane's ladder source when the site began refusing
them. Verified live 2026-12-24:

- **No account and no session.** One JSON-RPC POST per call; the answer is a one-event SSE stream
  whose text content is itself JSON. 20 calls a minute per network, so calls are paced under that.
- **About 40 large companies are open.** Any other answers HTTP 401 until the caller signs in (free,
  in a browser, by the person: `levels_auth`). A sign-in also raises the limit to 60 calls a
  minute. One such company fails a whole multi-company call, so this asks for
  one at a time. `SignInRequired` is about that company, not about the caller: a run continues.
- **Per level**: median, p10 and p90 total pay, and the AVERAGE base, stock and bonus. There is no
  company-wide median and no years of experience.
- `secondaryLevelName` is the level's other name, in either order: Google's L6 is also "Staff SWE",
  Uber's "Staff Software Engineer" is also "5b". `level` matches the leaderboard's label.
- The server can also add salaries and upload a resume. This module calls one read tool, by name.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from harness._http import USER_AGENT, describe_http_error
from harness.career.providers.levels_auth import access_token
from harness.errors import ProviderError

MCP_URL = "https://mcp.levels.fyi/"
TOOL = "get-salaries-by-company-level"
MIN_INTERVAL_S = 3.2  # 20 calls a minute is the anonymous limit, shared by the network
SIGNED_IN_INTERVAL_S = 1.2  # 60 a minute, the account's own
_last_call = 0.0


class SignInRequired(ProviderError):
    """The company is outside the set the server answers without an account."""


def _pace(interval: float) -> None:
    global _last_call
    wait = interval - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def parse_reply(body: str) -> dict[str, Any]:
    """The tool's JSON payload out of the server's reply (an SSE event, or plain JSON)."""
    data = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")]
    try:
        reply = json.loads(data[-1] if data else body)
        if "error" in reply:
            raise ProviderError(f"levels.fyi refused the request: {reply['error'].get('message', '?')}")
        result = reply["result"]
        text = result["content"][0]["text"]
        if result.get("isError"):
            raise ProviderError(f"levels.fyi refused the request: {text[:300]}")
        payload = json.loads(text)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise ProviderError(f"levels.fyi sent a reply this version cannot read ({type(e).__name__})") from e
    if not isinstance(payload, dict):
        raise ProviderError("levels.fyi sent a reply this version cannot read (not an object)")
    return payload


def fetch_company_ladder(slug: str, family: str, location: str) -> dict[str, Any]:
    """One company's pay by level, paced. Never retried: a refusal is the caller's to act on."""
    token = access_token()
    _pace(SIGNED_IN_INTERVAL_S if token else MIN_INTERVAL_S)
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    call = {"name": TOOL,
            "arguments": {"jobFamilySlug": family, "locationSlug": location, "companySlugs": [slug]}}
    try:
        resp = httpx.post(
            MCP_URL,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call},
            headers=headers,
            timeout=30.0,
        )
    except httpx.HTTPError as e:
        raise ProviderError(f"levels.fyi {slug}: {describe_http_error(e)}", transient=True) from e
    if resp.status_code == 401:
        raise SignInRequired(
            f"levels.fyi shows {slug}'s pay by level only with a free sign-in",
            hint="`hn career levels-login` signs in through the browser",
        )
    if resp.status_code >= 400:
        raise ProviderError(
            f"levels.fyi {slug}: HTTP {resp.status_code}", transient=resp.status_code in (429, 502, 503, 504)
        )
    return parse_reply(resp.text)
