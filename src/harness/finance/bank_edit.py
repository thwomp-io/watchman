"""Changing a projections-bank entry: read a proposed entry out of a research file, check it,
show what it would change, and write it.

A refresh arrives as a research artifact that ends in a fenced YAML block under a "Proposed bank
entry" heading. Applying one by hand is where mechanical errors got in: a currency rate carried
over from the old entry, a values-screen note copied from another name, a block written at the
wrong indent. So the checks and the write live here:

- `read_proposal` finds the block and parses it at whatever indent it was written.
- `check` returns every problem, each naming the field. A proposal with problems is not applied.
- `diff` lists the fields that change against the live entry.
- `apply` replaces the entry's block in the registry file, keeps the block's comment lines (a
  cleared name's screen ruling is a comment), parses the result, and puts the original bytes back
  if that fails.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.finance.projections import ProjectionError, ProjectionParams, load_params, parse_entry
from harness.yamlio import load_yaml

_HEADING = re.compile(r"^#{1,6}\s.*proposed bank entry", re.I)
_FENCE_OPEN = re.compile(r"^\s*```+\s*ya?ml\s*$", re.I)
_FENCE_CLOSE = re.compile(r"^\s*```+\s*$")
_ENTRY_START = re.compile(r"^  - symbol:\s*[\"']?([A-Za-z0-9.\-]+)[\"']?\s*(#.*)?$")
_BAND_ROUNDING = 0.05
FX_MAX_AGE_DAYS = 7  # a conversion rate older than this against as_of was not looked up for this refresh

# The order a written block lists its fields in; anything else follows in the proposal's order.
_FIELD_ORDER = (
    "symbol", "fwd_eps", "eps_basis", "currency", "fx_rate", "fx_source", "fx_as_of",
    "growth_pct_low", "growth_pct_high", "band_rule", "mult_low", "mult_mid", "mult_high", "ref_price",
    "as_of", "provenance", "sector", "ruling", "screen_note", "notes",
)
# Facts about the name, not about one refresh: a proposal that leaves them out keeps the live ones.
_CARRIED = ("sector", "ruling")


_YAML_WORDS = {"true", "false", "yes", "no", "on", "off", "null", "y", "n"}


class ProposalError(ValueError):
    """The proposal could not be read at all (no block, not YAML, the wrong symbol)."""


@dataclass(frozen=True)
class Problem:
    field: str
    message: str


@dataclass
class Proposal:
    symbol: str
    raw: dict[str, Any]  # the block as parsed
    source: str  # the artifact it came from, as given
    params: ProjectionParams | None = None  # None when the block fails the registry's own validation
    problems: list[Problem] = field(default_factory=list)


def read_proposal(text: str, symbol: str, source: str = "") -> Proposal:
    """The first fenced YAML block under a "Proposed bank entry" heading, as one entry for `symbol`."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if _HEADING.match(ln)), None)
    if start is None:
        raise ProposalError('no "Proposed bank entry" heading in the file')
    opened = next((i for i in range(start + 1, len(lines)) if _FENCE_OPEN.match(lines[i])), None)
    following = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    if opened is None or opened > following:
        raise ProposalError('no ```yaml block under the "Proposed bank entry" heading')
    closed = next((i for i in range(opened + 1, len(lines)) if _FENCE_CLOSE.match(lines[i])), None)
    if closed is None:
        raise ProposalError("the proposal's ```yaml block is never closed")
    block = textwrap.dedent("\n".join(lines[opened + 1:closed]))
    try:
        data = load_yaml(block)
    except Exception as e:  # noqa: BLE001 — any YAML error is the same answer
        raise ProposalError(f"the proposal block is not valid YAML: {e}") from e
    if isinstance(data, dict) and isinstance(data.get("projections"), list):
        data = data["projections"]
    if isinstance(data, list):
        if len(data) != 1:
            raise ProposalError(f"the proposal block holds {len(data)} entries; expected one")
        data = data[0]
    if not isinstance(data, dict):
        raise ProposalError("the proposal block is not an entry (a mapping of fields)")
    found = str(data.get("symbol", "")).upper()
    if found != symbol.upper():
        raise ProposalError(f"the proposal is for {found or 'no symbol'}, not {symbol.upper()}")
    return Proposal(symbol=found, raw=data, source=source)


def basis_kind(eps_basis: str) -> str:
    """Which accounting basis an `eps_basis` sentence states, read from its first clause: "adjusted"
    (non-GAAP, adjusted, core, normalized), "gaap" (GAAP, IFRS, reported), or "unstated"."""
    head = re.split(r"[—:;(]", eps_basis, maxsplit=1)[0].lower()
    if re.search(r"non-?gaap|adjusted|\badj\b|core|normalized|operating|ffo|affo", head):
        return "adjusted"
    if re.search(r"gaap|ifrs|reported", head):
        return "gaap"
    return "unstated"


def check(
    prop: Proposal, live: ProjectionParams | None, *, tracker: Path, today: _dt.date,
    foreign: bool = False, price: float | None = None, ruling: str = "", basis_change: str = "",
) -> list[Problem]:
    """Every reason not to apply `prop`. `live` is the entry it replaces (None for a new name);
    `foreign` says the company reports to the SEC as a foreign filer; `price` is the price to
    reconcile the band against when the proposal states none; `ruling` and `basis_change` are the
    stated reasons that permit a changed screen note and a changed EPS basis. Pure but for one
    file-exists test on the provenance."""
    out: list[Problem] = []

    def bad(field_name: str, message: str) -> None:
        out.append(Problem(field_name, message))

    # `ruling: none` is how a proposal takes a ruling off; leaving the field out keeps it.
    drops_ruling = "ruling" in prop.raw and prop.raw["ruling"] in (None, "", "none")
    if drops_ruling:
        prop.raw = {**prop.raw, "ruling": None}
    if live is not None:
        kept = live.to_dict()
        prop.raw = {**prop.raw, **{k: kept[k] for k in _CARRIED if k not in prop.raw and kept[k]}}
    try:
        p = parse_entry(prop.raw)
    except ProjectionError as e:
        msg = str(e).split(": ", 1)[-1]
        named = re.search(r"'([a-z_0-9]+)'", msg)
        bad(named.group(1) if named else ("growth_pct_low" if "growth" in msg else "mult_low"), msg)
        prop.problems = out
        return out
    prop.params = p

    if p.as_of > today:
        bad("as_of", f"{p.as_of} is in the future")
    if live is not None and p.as_of < live.as_of:
        bad("as_of", f"{p.as_of} is older than the live entry's {live.as_of}")
    if not (tracker / p.provenance).is_file():
        bad("provenance", f"no such file in the corpus: {p.provenance}")

    # The values screen is ruled by a person. A refresh carries it unchanged, in the same form.
    live_screen = live.screen_note if live is not None else None
    if (p.screen_note or None) != (live_screen or None) and not ruling:
        if live is None:
            bad("screen_note", "a new entry states a screen note; name the ruling it records (--ruling)")
        elif live_screen is None:
            bad("screen_note", "the live entry has no screen_note field (a field marks a gated name; a "
                               "cleared name's ruling is a comment, which is kept); the proposal adds one")
        elif p.screen_note is None:
            bad("screen_note", "the proposal drops the live entry's screen_note")
        else:
            bad("screen_note", "the text differs from the live entry's; a refresh does not change a ruling")

    if p.ruling != (live.ruling if live is not None else None) and not ruling:
        bad("ruling", "the proposal changes the owner's ruling on the name; name what permits it (--ruling)")

    if live is not None and not basis_change:
        was, now = basis_kind(live.eps_basis), basis_kind(p.eps_basis)
        if "unstated" not in (was, now) and was != now:
            bad("eps_basis", f"the basis changes from {was} to {now}; say why (--basis-change)")

    # A foreign filer's forward EPS was converted: say from what, at what rate, from where, when.
    non_usd = p.currency not in (None, "USD")
    if foreign and p.currency is None:
        bad("currency", "a foreign filer's entry states its reporting currency (USD if it reports in "
                        "dollars), and for any other: fx_rate, fx_source, fx_as_of")
    if non_usd:
        if p.fx_rate is None:
            bad("fx_rate", f"fwd_eps was converted from {p.currency}; state the rate")
        if not (p.fx_source or "").strip():
            bad("fx_source", "state where the rate came from")
        if p.fx_as_of is None:
            bad("fx_as_of", "state the rate's date")
        elif abs((p.as_of - p.fx_as_of).days) > FX_MAX_AGE_DAYS:
            bad("fx_as_of", f"the rate is dated {p.fx_as_of}, more than {FX_MAX_AGE_DAYS} days from "
                            f"as_of {p.as_of}")
    elif p.fx_rate is not None or p.fx_source or p.fx_as_of:
        bad("currency", "a rate is given with no non-USD currency")

    # The entry must describe the price it was written at: price / fwd_eps inside its own band.
    at = p.ref_price if p.ref_price is not None else price
    if p.mult_low is not None and p.mult_high is not None and at is not None and p.fwd_eps > 0:
        now_mult = at / p.fwd_eps
        # bands are written to one decimal: a price at the band's edge is inside it
        if not (p.mult_low - _BAND_ROUNDING <= now_mult <= p.mult_high + _BAND_ROUNDING):
            which = "ref_price" if p.ref_price is not None else "fwd_eps"
            bad(which, f"price {at:g} / fwd_eps {p.fwd_eps:g} = {now_mult:.1f}x, outside the band "
                       f"{p.mult_low:g} to {p.mult_high:g}")
    prop.problems = out
    return out


def diff(live: ProjectionParams | None, new: ProjectionParams) -> list[dict[str, Any]]:
    """The fields that differ, in the written order: [{field, before, after}]."""
    before = live.to_dict() if live is not None else {}
    after = new.to_dict()
    keys = [k for k in _FIELD_ORDER if k in after] + [k for k in after if k not in _FIELD_ORDER]
    return [{"field": k, "before": before.get(k), "after": after[k]}
            for k in keys if before.get(k) != after[k]]


# --- writing ----------------------------------------------------------------------------------


def _scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:g}" if isinstance(v, float) else str(v)
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, dict):  # a ruling: one line, in YAML's inline form
        return "{" + ", ".join(f"{k}: {_scalar(x)}" for k, x in v.items()) + "}"
    text = str(v)
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_./\-]*", text) and text.lower() not in _YAML_WORDS:
        return text  # a path or a plain word needs no quotes
    return json.dumps(text, ensure_ascii=False)  # a JSON string is a valid double-quoted YAML scalar


def render_block(raw: dict[str, Any], comments: list[str] | None = None) -> str:
    """The entry as the registry writes one: `  - symbol:` then fields at four spaces, `notes` as a
    folded block, the kept comment lines last. Ends with a newline."""
    keys = [k for k in _FIELD_ORDER if k in raw] + [k for k in raw if k not in _FIELD_ORDER]
    lines: list[str] = []
    for k in keys:
        v = raw[k]
        if v is None or v == "":
            continue
        lead = "  - " if k == "symbol" else "    "
        text = " ".join(str(v).split())
        if k == "notes" and not re.search(r"\s#|:\s*$", text):
            lines.append(f"{lead}notes: >-")
            lines.extend(textwrap.wrap(text, width=100, initial_indent="      ", subsequent_indent="      ",
                                       break_long_words=False, break_on_hyphens=False))
        else:
            lines.append(f"{lead}{k}: {_scalar(text if k == 'notes' else v)}")
    lines.extend(comments or [])
    return "\n".join(lines) + "\n"


def _find_block(lines: list[str], symbol: str) -> tuple[int, int] | None:
    """[start, end) of `symbol`'s entry: from its `  - symbol:` line up to the next entry's, minus
    any blank lines and unindented comments that sit between the two."""
    starts = [(i, m.group(1).upper()) for i, ln in enumerate(lines) if (m := _ENTRY_START.match(ln))]
    for n, (i, sym) in enumerate(starts):
        if sym != symbol.upper():
            continue
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        while end > i + 1 and (not lines[end - 1].strip() or not lines[end - 1].startswith("    ")):
            end -= 1
        return i, end
    return None


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return " ".join(a.split()) == " ".join(b.split())
    return bool(a == b)


@dataclass
class Applied:
    path: Path
    symbol: str
    before: dict[str, Any] | None
    after: dict[str, Any]
    changes: list[dict[str, Any]]
    kept_comments: list[str]
    new_name: bool


def apply(path: Path, prop: Proposal, *, dry_run: bool = False) -> Applied:
    """Write a checked proposal into the registry at `path`. Replaces the symbol's block (a new
    name is appended), keeps the old block's comment lines, re-reads the file through the
    registry's loader and confirms the entry reads back as proposed; on any failure the original
    bytes are restored and ProposalError says why."""
    if prop.params is None or prop.problems:
        raise ProposalError("the proposal has unresolved problems; nothing was written")
    original = path.read_text()
    lines = original.split("\n")
    live = next((p for p in load_params(path) if p.symbol == prop.symbol), None)
    span = _find_block(lines, prop.symbol)
    if (live is None) != (span is None):
        raise ProposalError(
            f"cannot locate {prop.symbol}'s block in {path.name} as text; nothing was written")
    # comment lines at the field indent only: a `#` line deeper in is text inside a folded note
    kept = [ln for ln in lines[span[0]:span[1]] if ln.startswith("    #")] if span else []
    block = render_block(prop.raw, kept).rstrip("\n").split("\n")
    if span:
        new_lines = lines[:span[0]] + block + lines[span[1]:]
    else:
        body = original.rstrip("\n").split("\n")
        new_lines = [*body, *block, ""]
    text = "\n".join(new_lines)
    result = Applied(
        path=path, symbol=prop.symbol, before=live.to_dict() if live else None,
        after=prop.params.to_dict(), changes=diff(live, prop.params), kept_comments=kept,
        new_name=live is None,
    )
    if dry_run:
        return result
    _write_checked(path, original, text, {prop.symbol: prop.params.to_dict()},
                   added=1 if live is None else 0)
    return result


def _write_checked(
    path: Path, original: str, text: str, want: Mapping[str, dict[str, Any]], *, added: int = 0,
) -> None:
    """Replace the registry with `text`, re-read it, and confirm every entry in `want` reads back
    as given, every other entry is unchanged and `added` entries are new. Any failure puts `original`
    back and says why."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".projection-params-", suffix=".yaml")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)
    try:
        was = {p.symbol: p.to_dict() for p in load_params_text(original)}
        reread = load_params(path)
        now = {p.symbol: p.to_dict() for p in reread}
        for sym, entry in {**was, **want}.items():
            if sym not in now:
                raise ProposalError(f"{sym}'s entry is missing after the write")
            wrong = [k for k, v in now[sym].items() if not _same(v, entry[k])]
            if wrong:
                raise ProposalError(f"{sym}: these fields read back differently: {', '.join(wrong)}")
        if len(reread) != len(load_params_text(original)) + added:
            raise ProposalError(f"the registry had {len(was)} entries and now has {len(reread)}")
    except Exception as exc:  # noqa: BLE001 — any failure restores the original
        path.write_text(original)
        raise ProposalError(f"the edited registry failed its check, original restored: {exc}") from exc


@dataclass
class FieldEdit:
    symbol: str
    before: dict[str, Any]
    after: dict[str, Any]


def set_field(path: Path, symbols: Sequence[str], name: str, value: Any, *,
              dry_run: bool = False) -> list[FieldEdit]:
    """Set `name` (one of the carried fields) to `value` on each symbol's entry, or take it off when
    `value` is None; nothing else in the file moves. Returns the entries that changed. A symbol the
    registry does not have refuses the whole edit."""
    if name not in _CARRIED:
        raise ProposalError(f"{name} is written by a proposal, not on its own")
    original = path.read_text()
    live = {p.symbol: p for p in load_params(path)}
    wanted = list(dict.fromkeys(s.upper() for s in symbols))
    unknown = [s for s in wanted if s not in live]
    if unknown:
        raise ProposalError(f"not in the bank: {', '.join(unknown)}")
    lines = original.split("\n")
    edits: list[FieldEdit] = []
    for sym in wanted:
        before = live[sym].to_dict()
        after = {**before, name: value}
        if before == after:
            continue
        span = _find_block(lines, sym)
        if span is None:
            raise ProposalError(f"cannot locate {sym}'s block in {path.name} as text; nothing was written")
        start, end = span
        # the field's own line, and any deeper-indented lines a hand-written block form gave it
        old = next((i for i in range(start, end) if lines[i].startswith(f"    {name}:")), None)
        if old is not None:
            stop = old + 1
            while stop < end and lines[stop].startswith("     "):
                stop += 1
            del lines[old:stop]
            at = old
        else:
            later = _FIELD_ORDER[_FIELD_ORDER.index(name) + 1:]
            at = next((i for i in range(start + 1, end)
                       if any(lines[i].startswith(f"    {k}:") for k in later)
                       or lines[i].startswith("    #")), end)
        if value is not None:
            lines.insert(at, f"    {name}: {_scalar(value)}")
        edits.append(FieldEdit(sym, before, after))
    if edits and not dry_run:
        _write_checked(path, original, "\n".join(lines), {e.symbol: e.after for e in edits})
    return edits


def load_params_text(text: str) -> list[ProjectionParams]:
    """The registry's entries from its text (the pre-write count `apply` compares against)."""
    data = load_yaml(text) or {}
    return [parse_entry(e, i) for i, e in enumerate(data.get("projections") or [])]
