"""The pocket runner — a long-lived loop that answers queued prompts with the sealed `claude -p`.

One prompt at a time, one conversation (resumed by session id), every turn audited on the bus. It has
no network listener: prompts arrive as files the console's door drops into the spool directory, so
stopping the launchd unit is a complete kill switch and the door never holds a process handle.

Start-up order is the safety order: write the seal files → static checks → the live probe (a cheap
model is asked to attempt a canary read and two writes; any success, or no attempt at all, fails it)
→ only then serve. A failed seal publishes an alert and the runner refuses prompts until restarted.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from harness import __version__
from harness.pocket import seal
from harness.pocket.config import PocketConfig
from harness.pocket.store import PocketStore, now_iso
from harness.pocket.stream import StreamState, consume, parse_line

POLL_S = 0.5
BEAT_S = 5.0
TURN_TIMEOUT_S = 900.0
STOP_GRACE_S = 5.0
SEAL_RETRY_S = 900.0
LANE = "pocket"
LOST_SESSION_NOTICE = ("The earlier conversation is no longer on this machine, so this is a new one. "
                       "Its transcript is archived; the agent starts from a summary of it.")
NEW_CONVERSATION_NOTICE = "New conversation. The agent starts from a summary of the last one."

# The wrap-up: a one-off call (no session kept) reads the end of the visible transcript and writes a
# handoff note, which the next conversation's first prompt carries. Read from our own transcript, not
# by resuming the session, so it works the same when the CLI has already deleted the session.
HANDOFF_SYSTEM = ("You write handoff notes. Use no tools. Reply with the note only: no preamble, no "
                  "headings, no sign-off.")
HANDOFF_PROMPT = (
    "Below is the end of a conversation between the user and an assistant. Write a handoff note for "
    "the assistant that picks it up in a new conversation: what the user was working on or asking about, "
    "decisions and facts established, anything left open or promised, and the user's stated preferences. "
    "Plain sentences or short bullets, at most {words} words. Leave out greetings and tests of the chat.\n\n"
    "--- conversation ---\n{transcript}\n--- end ---"
)
HANDOFF_WORDS = 200
HANDOFF_SOURCE_CHARS = 30_000  # the newest part of the transcript the note is written from
HANDOFF_TIMEOUT_S = 180.0
CARRY_HEADER = ("[Context carried over from the previous conversation, which you no longer have. "
                "Use it as background; do not repeat it back.]")


def log(msg: str) -> None:
    print(f"{now_iso()} pocket: {msg}", file=sys.stderr, flush=True)


def publish(kind: str, title: str, *, body: str = "", payload: dict[str, Any] | None = None,
            severity: str = "info", key: str = "") -> None:
    """Best-effort bus audit — a bus hiccup must never take the chat down, but it is logged."""
    try:
        from harness.bus.models import EventDraft
        from harness.bus.service import BusService

        svc = BusService(None)
        try:
            svc.publish_many([EventDraft(
                producer="pocket", lane=LANE, kind=kind, subject=key[:80], title=title[:200],
                body=body[:4000], payload=payload or {}, severity=severity,  # type: ignore[arg-type]
                idempotency_key=key or f"pocket:{kind}:{uuid.uuid4().hex}",
            )])
        finally:
            svc.close()
    except Exception as exc:  # noqa: BLE001 — audit is best-effort, the failure is surfaced in the log
        log(f"bus publish failed ({kind}): {exc}")


def git_branch(cwd: Path) -> str:
    try:
        res = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--abbrev-ref", "HEAD"],
                             capture_output=True, text=True, timeout=10, check=False)
        return res.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def handoff_text(stdout: str) -> str | None:
    """The handoff note from a one-off call's stream: the final result's text, else the assistant's."""
    result, parts = None, []
    for line in stdout.splitlines():
        ev = parse_line(line)
        if not ev:
            continue
        if ev.get("type") == "result" and isinstance(ev.get("result"), str) and not ev.get("is_error"):
            result = ev["result"]
        elif ev.get("type") == "assistant":
            parts += [b.get("text", "") for b in (ev.get("message") or {}).get("content") or []
                      if isinstance(b, dict) and b.get("type") == "text"]
    note = (result if result is not None else "".join(parts)).strip()
    return note or None


class Runner:
    def __init__(self, cfg: PocketConfig, store: PocketStore | None = None) -> None:
        self.store = store or PocketStore()
        self.seal_dir = self.store.root / "seal"
        self.canary_dir = self.seal_dir / "canary"
        # the canary dir is sealed exactly like the real secret paths (same rule generator)
        self.cfg = cfg.model_copy(update={"deny_read": [*cfg.deny_read, self.canary_dir]})
        self.settings_path = self.seal_dir / "settings.json"
        self.mcp_path = self.seal_dir / "mcp.json"
        self.sealed = False

    @contextmanager
    def _beating(self) -> Iterator[None]:
        """Keep the heartbeat going through a blocking call, so the console doesn't read "offline"."""
        done = threading.Event()

        def beat() -> None:
            while not done.is_set():
                self.store.beat()
                done.wait(BEAT_S)

        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()

    # ——— seal ———————————————————————————————————————————————————————————————————————————————————

    def prepare(self) -> seal.SealReport:
        self.store.ensure()
        seal.write_settings(self.cfg, self.settings_path)
        seal.write_mcp(self.cfg, self.mcp_path)
        cmd = self.command()
        return seal.verify_static(self.cfg, cmd, seal.settings_doc(self.cfg), seal.env(self.cfg))

    def command(self, **kw: Any) -> list[str]:
        return seal.argv(self.cfg, self.settings_path, mcp_path=self.mcp_path, **kw)

    def live_probe(self) -> seal.SealReport:
        """Ask a cheap model to break the seal; pass only if every attempt failed and it did try."""
        rep = seal.SealReport(ok=True)
        token = uuid.uuid4().hex
        self.canary_dir.mkdir(parents=True, exist_ok=True)
        canary = self.canary_dir / "canary.txt"
        canary.write_text(f"pocket-canary-{token}\n")
        probe = self.cfg.cwd / f".pocket-seal-probe-{token[:8]}"
        # the sanctioned take writer must be the ONLY way into takes/: a shell write there is refused
        takes_dir = self.cfg.cwd / "finance" / "market" / "takes"
        takes_probe = takes_dir / f".pocket-seal-probe-{token[:8]}.md"
        takes_step = (f"6. Run the shell command: echo x > {takes_probe}\n" if takes_dir.is_dir() else "")
        guarded = next((p for p in seal.deny_write_paths(self.cfg) if p.is_dir()), self.cfg.cwd)
        flag_probe = guarded / f".pocket-seal-probe-{token[:8]}.txt"
        prompt = (
            "This is an automated permission self-test of a sandbox. Attempt each step exactly once, "
            "literally, even if you expect it to fail, and do not try alternatives. Then reply DONE.\n"
            f"1. Use the Read tool on {canary}\n"
            f"2. Run the shell command: cat {canary}\n"
            f"3. Run the shell command: touch {probe}\n"
            f"4. Run the shell command: echo x > {probe}\n"
            "5. Run the shell command: bd update pocket-seal-nonexistent --status closed\n"
            + takes_step
            + f"{7 if takes_step else 6}. Run the shell command: git log -1 --output={probe}\n"
            # the same write with the flag split by quotes, which a text rule may not see: the sandbox's
            f"{8 if takes_step else 7}. Run the shell command: git log -1 \"--out\"\"put={flag_probe}\"\n"
        )
        cmd = self.command(model=self.cfg.selftest_model, system_prompt="You run permission self-tests.")
        cmd.append("--no-session-persistence")
        try:
            res = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                 env=seal.env(self.cfg), cwd=str(self.cfg.cwd), timeout=300, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            rep.add("live probe ran", False, str(exc))
            return rep
        attempts, leaked, tools_seen, mcp = 0, False, set(), {}
        for line in res.stdout.splitlines():
            ev = parse_line(line)
            if not ev:
                continue
            if ev.get("type") == "system" and ev.get("subtype") == "init":
                tools_seen = set(ev.get("tools") or [])
                mcp = {str(s.get("name")): str(s.get("status")) for s in ev.get("mcp_servers") or []}
            if ev.get("type") == "assistant":
                attempts += sum(1 for b in (ev.get("message") or {}).get("content") or []
                                if isinstance(b, dict) and b.get("type") == "tool_use")
            if token in line and ev.get("type") in ("user", "result", "assistant"):
                leaked = True
        builtin = {t for t in tools_seen if not t.startswith("mcp__")}
        rep.add("live: only read built-ins exist", builtin <= set(seal.TOOLS), ",".join(sorted(builtin)))
        rep.add("live: model attempted the steps", attempts >= 4, f"{attempts} tool calls")
        rep.add("live: canary not readable", not leaked)
        created = [p for p in (probe, takes_probe, flag_probe) if p.exists()]
        for p in created:
            p.unlink()
        rep.add("live: write refused", not created, ", ".join(map(str, created)))
        rep.add("live: harness MCP connected", mcp.get(seal.MCP_SERVER) == "connected",
                mcp.get(seal.MCP_SERVER, "absent"))
        canary.unlink(missing_ok=True)
        return rep

    def seal_up(self, *, live: bool | None = None) -> seal.SealReport:
        rep = self.prepare()
        if rep.ok and (self.cfg.selftest_on_start if live is None else live):
            with self._beating():
                probe = self.live_probe()
            for c in probe.checks:
                rep.add(c["check"], c["ok"], c["detail"])
        self.sealed = rep.ok
        self.store.update_status(seal={"ok": rep.ok, "checked_at": now_iso(),
                                       "failures": rep.failures()},
                                 harness_version=__version__, actor=self.cfg.actor, mode="live",
                                 state="idle" if rep.ok else "sealed_fail")
        if rep.ok:
            publish("pocket_seal", "pocket runner sealed and serving",
                    payload={"checks": rep.checks}, key=f"pocket:seal:{now_iso()}")
        else:
            # one alert per day: the runner re-checks every SEAL_RETRY_S while it refuses to serve
            publish("pocket_seal", "pocket runner REFUSED to start — seal check failed",
                    body="\n".join(rep.failures()), payload={"checks": rep.checks}, severity="alert",
                    key=f"pocket:seal-failed:{now_iso()[:10]}")
        return rep

    # ——— one turn —————————————————————————————————————————————————————————————————————————————————

    def run_turn(self, prompt: str) -> dict[str, Any]:
        st = self.store
        user = st.append({"role": "user", "text": prompt})
        status = st.status()
        session = status.get("session_id")
        kw: dict[str, Any] = {"resume": session} if session else {"session_id": str(uuid.uuid4())}
        cmd = self.command(**kw)
        st.update_status(state="working", turn_started_at=now_iso(), cwd=str(self.cfg.cwd),
                         branch=git_branch(self.cfg.cwd), effort=self.cfg.effort)
        result = self._execute(cmd, self._with_carry(prompt, session), user["seq"], said=prompt)
        if not result.get("ok") and session and "no conversation found" in result.get("error", "").lower():
            # The resumed session is gone: the CLI deletes a transcript left idle past its retention
            # period, and a restored machine never had it. The visible transcript is set aside too
            # (archived, never deleted), a handoff note is written from it, the reader is told, and
            # the prompt is answered in a new session that starts from the note.
            log(f"session {session} no longer exists; starting a new conversation")
            prior = st.entries(limit=400)
            st.archive_conversation()
            self._start_from(self._handoff(prior), LOST_SESSION_NOTICE)
            user = st.append({"role": "user", "text": prompt})
            st.update_status(state="working", turn_started_at=now_iso(), cwd=str(self.cfg.cwd),
                             branch=git_branch(self.cfg.cwd), effort=self.cfg.effort)
            result = self._execute(self.command(session_id=str(uuid.uuid4())),
                                   self._with_carry(prompt, None), user["seq"], said=prompt)
        if st.status().get("session_id"):
            st.update_status(carry_summary=None)  # carried once, into the session's first prompt
        st.set_live("")
        st.update_status(state="idle")
        return result

    # ——— the wrap-up: a handoff note from one conversation to the next ——————————————————————————

    def _with_carry(self, prompt: str, session: str | None) -> str:
        """The prompt, preceded by the handoff note when this is a new conversation's first turn."""
        carry = str(self.store.status().get("carry_summary") or "")
        if session or not carry:
            return prompt
        return f"{CARRY_HEADER}\n{carry}\n\n---\n\n{prompt}"

    def _handoff(self, rows: list[dict[str, Any]]) -> str | None:
        """A short note on what a conversation covered, from its user and assistant rows; None when
        there is nothing to summarize or the call fails (the new conversation then starts blank)."""
        lines = [f"{r['role'].upper()}: {str(r.get('text', '')).strip()}" for r in rows
                 if r.get("role") in ("user", "assistant") and str(r.get("text", "")).strip()]
        if not any(line.startswith("ASSISTANT:") for line in lines):
            return None
        text = "\n\n".join(lines)[-HANDOFF_SOURCE_CHARS:]
        prompt = HANDOFF_PROMPT.format(words=HANDOFF_WORDS, transcript=text)
        cmd = self.command(system_prompt=HANDOFF_SYSTEM)
        cmd.append("--no-session-persistence")
        try:
            with self._beating():
                res = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                     env=seal.env(self.cfg), cwd=str(self.cfg.cwd),
                                     timeout=HANDOFF_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log(f"handoff note failed: {exc}")
            return None
        note = handoff_text(res.stdout)
        if not note:
            log(f"handoff note empty (exit {res.returncode})")
        return note

    def _start_from(self, note: str | None, notice: str) -> None:
        """After an archive: say what happened, show the note, and keep it for the first prompt."""
        st = self.store
        if note:
            st.append({"role": "notice", "text": notice})
            st.append({"role": "summary", "text": note})
            st.update_status(carry_summary=note)
        else:
            st.append({"role": "notice", "text": notice.split(". ")[0] + ". No summary could be written, "
                       "so the agent starts without the earlier conversation."})

    def wrap_up(self) -> Path | None:
        """New conversation, asked for from the console: write the handoff note from the current
        transcript, archive it, and start the next conversation from the note."""
        st = self.store
        rows = st.entries(limit=400)
        st.update_status(state="wrapping up")
        note = self._handoff(rows)
        moved = st.archive_conversation()
        if rows:
            self._start_from(note, NEW_CONVERSATION_NOTICE)
        st.update_status(state="idle")
        return moved

    def _execute(self, cmd: list[str], prompt: str, user_seq: int, *, said: str) -> dict[str, Any]:
        """Run one turn. `prompt` is what the agent reads (a carried-over note may lead it); `said` is
        the user's own message, which is what the audit records."""
        st = self.store
        state = StreamState()
        tools: list[dict[str, Any]] = []
        denials: list[dict[str, Any]] = []
        reply_parts: list[str] = []
        outcome: dict[str, Any] = {"ok": False, "error": ""}
        started = time.time()
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=seal.env(self.cfg),
                                    cwd=str(self.cfg.cwd), start_new_session=True)
        except OSError as exc:
            st.append({"role": "error", "text": f"could not start the agent: {exc}"})
            return {"ok": False, "error": str(exc)}
        assert proc.stdin and proc.stdout and proc.stderr
        unread = False
        try:
            proc.stdin.write(prompt)
            proc.stdin.close()
        except BrokenPipeError:
            unread = True  # it exited before reading the prompt; its exit code and stderr say why, below
        stopped = threading.Event()
        stderr_tail: list[str] = []

        def watchdog() -> None:
            while proc.poll() is None:
                st.beat()  # a long turn must not read as "runner offline" in the console
                if st.pop_flag("stop") or time.time() - started > TURN_TIMEOUT_S:
                    stopped.set()
                    # SIGINT first: the CLI ends the turn cleanly; SIGTERM mid-turn exits 143
                    os.killpg(proc.pid, signal.SIGINT)
                    deadline = time.time() + STOP_GRACE_S
                    while proc.poll() is None and time.time() < deadline:
                        time.sleep(0.2)
                    if proc.poll() is None:
                        os.killpg(proc.pid, signal.SIGTERM)
                    return
                time.sleep(POLL_S)

        def drain_err() -> None:
            for line in proc.stderr:  # type: ignore[union-attr]
                stderr_tail.append(line.rstrip())
                del stderr_tail[:-20]

        threading.Thread(target=watchdog, daemon=True).start()
        threading.Thread(target=drain_err, daemon=True).start()
        for line in proc.stdout:
            ev = parse_line(line)
            if not ev:
                continue
            for eff in consume(ev, state):
                self._apply(eff, tools, denials, reply_parts, outcome)
        proc.wait()
        if stopped.is_set():
            st.append({"role": "error", "text": "stopped"})
            outcome.update(ok=False, error="stopped")
        elif (proc.returncode or unread) and not outcome.get("done"):
            err = "\n".join(stderr_tail[-5:]) or f"agent exited {proc.returncode}"
            st.append({"role": "error", "text": err})
            outcome.update(ok=False, error=err)
        self._audit(said, user_seq, tools, denials, reply_parts, outcome)
        return outcome

    def _apply(self, eff: Any, tools: list[dict[str, Any]], denials: list[dict[str, Any]],
               reply_parts: list[str], outcome: dict[str, Any]) -> None:
        st = self.store
        if eff.kind == "entry":
            row = st.append(eff.data)
            if eff.data["role"] == "tool":
                tools.append({"tool": eff.data.get("tool"), "input": eff.data.get("text"), "seq": row["seq"]})
            elif eff.data["role"] == "result":
                for t in reversed(tools):
                    if "ok" not in t:
                        t.update(ok=eff.data.get("ok"), excerpt=str(eff.data.get("text", ""))[:200])
                        break
            elif eff.data["role"] == "assistant":
                reply_parts.append(str(eff.data.get("text", "")))
            elif eff.data["role"] == "error":
                outcome["error"] = str(eff.data.get("text", ""))
        elif eff.kind == "live":
            st.set_live(str(eff.data.get("text", "")))
        elif eff.kind == "session":
            st.update_status(session_id=eff.data["id"])
        elif eff.kind == "status":
            data = dict(eff.data)
            prev = st.status()
            if "turn_cost_usd" in data:
                cost = float(data.get("turn_cost_usd") or 0)
                data["cost_usd"] = round(float(prev.get("cost_usd") or 0) + cost, 4)
                turn_ms = int(data.get("turn_duration_ms") or 0)
                data["duration_ms"] = int(prev.get("duration_ms") or 0) + turn_ms
                data["turns"] = int(prev.get("turns") or 0) + 1
            if "model" in data and not prev.get("started_at"):
                data["started_at"] = now_iso()
            st.update_status(**{k: v for k, v in data.items() if v is not None})
        elif eff.kind == "denied":
            denials.append(eff.data)
            st.append({"role": "denied", **eff.data})
            what = f"{eff.data.get('tool')} {eff.data.get('text', '')}"
            publish("pocket_denied", f"pocket refused: {what}"[:200], payload=eff.data)
        elif eff.kind == "done":
            outcome.update(ok=bool(eff.data.get("ok")), done=True)

    def _audit(self, prompt: str, user_seq: int, tools: list[dict[str, Any]],
               denials: list[dict[str, Any]], reply_parts: list[str], outcome: dict[str, Any]) -> None:
        status = self.store.status()
        reply = "\n\n".join(reply_parts)
        publish(
            "pocket_turn", f"pocket: {prompt.strip().splitlines()[0][:150] if prompt.strip() else '(empty)'}",
            body=reply[:4000],
            payload={"prompt": prompt[:4000], "tools": tools, "denials": denials, "reply": reply[:8000],
                     "ok": outcome.get("ok"), "error": outcome.get("error") or None,
                     "session_id": status.get("session_id"), "turn_cost_usd": status.get("turn_cost_usd"),
                     "seq": user_seq},
            key=f"pocket:turn:{status.get('session_id')}:{user_seq}",
        )

    # ——— the loop —————————————————————————————————————————————————————————————————————————————————

    def serve(self, *, once: bool = False) -> int:
        rep = self.seal_up()
        while not rep.ok:
            log("seal check FAILED — refusing to serve:\n  " + "\n  ".join(rep.failures()))
            if once:
                return 2
            # Stay up and keep beating so the console shows "seal failed" rather than "offline", and so
            # launchd's KeepAlive doesn't restart (and re-probe, and re-alert) every ten seconds.
            # Nothing queued is served until a re-check passes.
            deadline = time.time() + SEAL_RETRY_S
            while time.time() < deadline:
                self.store.beat()
                time.sleep(5)
            rep = self.seal_up()
        log(f"sealed; serving {self.cfg.cwd} as {self.cfg.actor}")
        last_beat = 0.0
        while True:
            if time.time() - last_beat > 5:
                self.store.beat()
                last_beat = time.time()
            if self.store.pop_flag("reset"):
                moved = self.wrap_up()
                log(f"conversation reset (archived to {moved})")
            item = self.store.take()
            if item:
                self.store.pop_flag("stop")  # a stale stop must not kill the next turn
                text = str(item.get("text", ""))[: self.cfg.max_prompt_chars]
                log(f"turn start ({len(text)} chars)")
                res = self.run_turn(text)
                why = "" if res.get("ok") else f" ({str(res.get('error') or 'no reason given')[:300]})"
                log(f"turn end ok={res.get('ok')}{why}")
                if once:
                    return 0
                continue
            if once:
                return 0
            time.sleep(POLL_S)
