"""The free levels.fyi sign-in for its MCP server: OAuth 2.1 with PKCE, as `https://www.levels.fyi/auth.md`
describes it (verified live 2026-12-24).

`login()` registers this tool as a public client, opens the site's own approval page in the browser, and
waits on a loopback address for the answer. The person signs in and approves there; this module never sees
a password and never approves for them. The tokens are kept in one owner-only file under the config
directory, are sent only to `mcp.levels.fyi`, and are never printed.

Everything works signed out: `access_token()` returns None and the open companies still answer.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from harness import clock
from harness._http import USER_AGENT, describe_http_error
from harness.errors import ProviderError
from harness.paths import harness_config_dir

ISSUER = "https://mcp.levels.fyi/"
SCOPE = "mcp"
WAIT_S = 300
_EARLY_S = 60  # renew this long before the token runs out


def token_path() -> Path:
    return harness_config_dir() / "levels-token.json"


def _load() -> dict[str, Any] | None:
    try:
        raw = json.loads(token_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) and raw.get("access_token") and raw.get("client_id") else None


def _save(tok: dict[str, Any]) -> None:
    p = token_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(tok, f)
    tmp.replace(p)


def _post(path: str, **body: Any) -> httpx.Response:
    try:
        return httpx.post(f"{ISSUER}{path}", headers={"User-Agent": USER_AGENT}, timeout=30.0, **body)
    except httpx.HTTPError as e:
        raise ProviderError(f"levels.fyi sign-in: {describe_http_error(e)}", transient=True) from e


def _keep(resp: httpx.Response, **known: Any) -> dict[str, Any]:
    """Store a token answer. A renewal may leave out the refresh token, which then stays the same."""
    try:
        got = resp.json()
        tok = {**known, "access_token": str(got["access_token"]),
               "expires_at": clock.real_now().timestamp() + float(got.get("expires_in") or 3600)}
    except (ValueError, KeyError, TypeError) as e:
        raise ProviderError("levels.fyi sign-in: the answer carried no token") from e
    if got.get("refresh_token"):
        tok["refresh_token"] = str(got["refresh_token"])
    _save(tok)
    return tok


def signed_in_at() -> float | None:
    """When the current sign-in was made (epoch seconds), or None when signed out."""
    tok = _load()
    return float(tok.get("signed_in_at") or 0) if tok else None


def access_token() -> str | None:
    """A token good for the next call, renewed when it is about to run out; None when signed out or when
    the site no longer honors the sign-in (the caller then asks as a visitor)."""
    tok = _load()
    if tok is None:
        return None
    if clock.real_now().timestamp() < float(tok.get("expires_at") or 0) - _EARLY_S:
        return str(tok["access_token"])
    if not tok.get("refresh_token"):
        return None
    resp = _post("token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                "client_id": tok["client_id"], "resource": ISSUER})
    if resp.status_code in (400, 401):
        return None
    if resp.status_code >= 400:
        raise ProviderError(f"levels.fyi sign-in: HTTP {resp.status_code}", transient=True)
    return str(_keep(resp, **tok)["access_token"])


def _wait_for_code(server: HTTPServer, answers: list[dict[str, str]]) -> dict[str, str]:
    deadline = clock.real_now().timestamp() + WAIT_S
    while not answers and clock.real_now().timestamp() < deadline:
        server.timeout = 1
        server.handle_request()
    if not answers:
        raise ProviderError(f"levels.fyi sign-in: no answer from the browser in {WAIT_S // 60} minutes")
    return answers[0]


def login(open_url: Callable[[str], Any] = webbrowser.open, say: Callable[[str], Any] = print) -> None:
    """Sign in through the browser and keep the tokens. Raises with the reason when it does not finish."""
    answers: list[dict[str, str]] = []

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path != "/callback":  # a browser also asks for a favicon
                self.send_error(404)
                return
            answers.append({k: v[0] for k, v in parse_qs(url.query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"You can close this tab and go back to the terminal.")

        def log_message(self, format: str, *args: Any) -> None:
            """The request line carries the code: never log it."""

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        redirect = f"http://127.0.0.1:{server.server_port}/callback"
        reg = _post("register", json={
            "client_name": "harness", "redirect_uris": [redirect], "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "scope": SCOPE,
        })
        if reg.status_code >= 400 or not (client_id := reg.json().get("client_id")):
            raise ProviderError(f"levels.fyi sign-in: could not register this tool (HTTP {reg.status_code})")
        verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
        digest = hashlib.sha256(verifier.encode()).digest()
        url = f"{ISSUER}authorize?" + urlencode({
            "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "scope": SCOPE,
            "state": state, "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256", "resource": ISSUER,
        })
        say(f"Approve it in the browser. If no page opened, open this one:\n{url}")
        open_url(url)
        got = _wait_for_code(server, answers)
    if not secrets.compare_digest(got.get("state", ""), state):
        raise ProviderError("levels.fyi sign-in: the answer was not for this request")
    if got.get("iss", ISSUER).rstrip("/") != ISSUER.rstrip("/"):
        raise ProviderError("levels.fyi sign-in: the answer came from another site")
    if "code" not in got:
        raise ProviderError(f"levels.fyi sign-in was not approved ({got.get('error', 'no code')})")
    resp = _post("token", data={
        "grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect,
        "client_id": client_id, "code_verifier": verifier, "resource": ISSUER,
    })
    if resp.status_code >= 400:
        raise ProviderError(f"levels.fyi sign-in: HTTP {resp.status_code} on the last step")
    _keep(resp, client_id=client_id, signed_in_at=clock.real_now().timestamp())


def logout() -> bool:
    """Forget the sign-in on this machine. True when there was one."""
    had = token_path().exists()
    token_path().unlink(missing_ok=True)
    return had
