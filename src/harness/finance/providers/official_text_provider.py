"""Official texts from the US Government Publishing Office: a Federal Register rule or notice, a
bill, a public law, read as numbered passages that can be searched.

Two keyless sources (verified 2026-12-06):

- **govinfo.gov** serves the text itself. Its link service resolves a citation without a search:
  `/link/fr/91/74970` is the Federal Register document containing that page, `/link/bills/119/hr/1`
  a bill (the most recent version, or a named one), `/link/plaw/119/public/21` a public law. Each
  answers with a page whose `<pre>` holds the plain text, with `[[Page N]]` markers in the Register
  and the statutes.
- **federalregister.gov**'s API lists documents by agency and date and looks one up by its document
  number. Its own full-text pages refuse tool clients, so only the listing is read there.

What is not here: finding a bill by its popular name. That needs a search API with a key; this
module takes a number and says so when given a name.

Parsing is pure. A fetched text is kept on disk (these documents do not change once published;
"most recent version" of a bill does, so that one is kept for a day).
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

import httpx

from harness import __version__, clock
from harness._http import describe_http_error, get_with_retry
from harness.cache import ResponseCache
from harness.errors import ProviderError
from harness.paths import cache_file

_GOVINFO = "https://www.govinfo.gov"
_FR_API = "https://www.federalregister.gov/api/v1"
_HDRS = {"User-Agent": f"harness/{__version__}"}
_KEEP_S, _KEEP_RECENT_S = 30 * 86400, 86400

# Short names for the agencies whose rules are asked for most; any Federal Register agency slug works.
AGENCIES: dict[str, str] = {
    "bis": "industry-and-security-bureau",
    "ferc": "federal-energy-regulatory-commission",
    "ustr": "trade-representative-office-of-united-states",
    "treasury": "treasury-department",
    "ofac": "foreign-assets-control-office",
    "doe": "energy-department",
    "sec": "securities-and-exchange-commission",
    "fcc": "federal-communications-commission",
    "epa": "environmental-protection-agency",
    "nrc": "nuclear-regulatory-commission",
    "commerce": "commerce-department",
}
_BILL_TYPES = ("hconres", "sconres", "hjres", "sjres", "hres", "sres", "hr", "s")


@dataclass
class Reference:
    """What a reader asked for, resolved to one address."""

    kind: str  # rule | bill | law | url
    label: str  # "91 FR 74970", "H.R. 1 (119th, most recent version)", "Public Law 119-21"
    url: str
    settled: bool = True  # False when the address can serve a newer text later (a bill's latest version)


@dataclass
class Passage:
    number: int
    text: str
    page: str = ""  # the nearest page marker above it ("74972", "139 STAT. 72")
    section: str = ""  # the nearest section heading above it ("SEC. 101", "Sec. 744.23")


@dataclass
class OfficialText:
    label: str
    source_url: str
    heading: list[str] = field(default_factory=list)  # the bracketed lines that open the document
    passages: list[Passage] = field(default_factory=list)

    @property
    def words(self) -> int:
        return sum(len(p.text.split()) for p in self.passages)

    def payload(self, *, max_chars: int = 0) -> dict[str, Any]:
        out: dict[str, Any] = {"label": self.label, "source_url": self.source_url, "heading": self.heading,
                               "words": self.words, "passages": [], "truncated": False}
        used = 0
        for p in self.passages:
            if max_chars and used + len(p.text) > max_chars and out["passages"]:
                out["truncated"] = True
                break
            out["passages"].append(asdict(p))
            used += len(p.text)
        return out


def current_congress(today: date | None = None) -> int:
    """The Congress sitting on a date: the 1st met in 1789 and each lasts two years from January 3."""
    today = today or clock.today()
    year = today.year - (1 if (today.month, today.day) < (1, 3) else 0)
    return (year - 1789) // 2 + 1


def parse_reference(ref: str, *, congress: int | None = None, version: str = "") -> Reference:
    """One address from what a reader typed (pure). Understood:

    - a Federal Register citation, `91 FR 74970` (any page inside the document)
    - a bill, `hr 1`, `H.R. 1`, `S. 100`, `hjres 12` (this Congress unless `congress` is given; the
      most recent version unless `version` names one, such as `enr` for the enrolled text)
    - a public law, `PL 119-21`, `Public Law 119-21`
    - an address on govinfo.gov
    A Federal Register document number (`2026-23529`) is recognized and needs one lookup: see
    `resolve`. Anything else raises with what would work."""
    text = " ".join(ref.split())
    low = text.lower()
    if low.startswith(("https://www.govinfo.gov/", "https://govinfo.gov/")):
        return Reference("url", text, text)
    m = re.fullmatch(r"(\d{1,3})\s*f\.?\s*r\.?\s*(\d{1,6})", low)
    if m:
        return Reference("rule", f"{m.group(1)} FR {m.group(2)}",
                         f"{_GOVINFO}/link/fr/{m.group(1)}/{m.group(2)}?link-type=html")
    m = re.fullmatch(r"(?:p\.?\s*l\.?|pub\.?\s*l\.?|public law)\s*(\d{2,3})\s*-\s*(\d{1,3})", low)
    if m:
        return Reference("law", f"Public Law {m.group(1)}-{m.group(2)}",
                         f"{_GOVINFO}/link/plaw/{m.group(1)}/public/{m.group(2)}?link-type=html")
    squeezed = re.sub(r"[.\s]", "", low)
    m = re.fullmatch(rf"({'|'.join(_BILL_TYPES)})(\d{{1,5}})", squeezed)
    if m:
        kind, number = m.group(1), m.group(2)
        cong = congress or current_congress()
        which = version.lower() or "mostrecent"
        shown = {"hr": "H.R.", "s": "S.", "hjres": "H.J.Res.", "sjres": "S.J.Res.", "hconres": "H.Con.Res.",
                 "sconres": "S.Con.Res.", "hres": "H.Res.", "sres": "S.Res."}[kind]
        what = "most recent version" if which == "mostrecent" else f"version {which}"
        return Reference(
            "bill", f"{shown} {number} ({cong}th Congress, {what})",
            f"{_GOVINFO}/link/bills/{cong}/{kind}/{number}?billversion={which}&link-type=html",
            settled=which != "mostrecent")
    if re.fullmatch(r"\d{4}-\d{4,6}", low):
        return Reference("rule", f"FR document {text}", "")  # the address needs its publication date
    raise ProviderError(
        f"cannot read {ref!r} as an official text",
        hint="Give a Federal Register citation (91 FR 74970) or document number (2026-23529), a bill "
             "number (hr 1, S. 100; --congress for an earlier one), a public law (PL 119-21) or a "
             "govinfo.gov address. A bill by its popular name is not supported: that needs a search "
             "API with a key. `--agency bis --since DATE` lists an agency's documents.")


def _get(url: str, *, params: dict[str, Any] | None = None) -> httpx.Response:
    try:
        return get_with_retry(url, params=params, headers=_HDRS, follow_redirects=True, timeout=60.0)
    except httpx.HTTPError as exc:
        host = httpx.URL(url).host
        raise ProviderError(f"{host}: {describe_http_error(exc)}") from None


def resolve(ref: Reference) -> Reference:
    """Fill in the address of a Federal Register document number (one API lookup); others pass."""
    if ref.url:
        return ref
    number = ref.label.rsplit(" ", 1)[-1]
    doc = _get(f"{_FR_API}/documents/{number}.json",
               params={"fields[]": ["citation", "publication_date", "title"]}).json()
    day = doc.get("publication_date") if isinstance(doc, dict) else None
    if not day:
        raise ProviderError(f"the Federal Register has no document {number}")
    label = f"{doc.get('citation') or ref.label} · {doc.get('title') or ''}".strip(" ·")
    return Reference("rule", label, f"{_GOVINFO}/content/pkg/FR-{day}/html/{number}.htm")


_PAGE = re.compile(r"\[\[Page ([^\]]+)\]\]")
# A heading opens its passage; a line that merely wraps onto "Sec. 744.24" mid-sentence is not one.
_SECTION = re.compile(r"\s*(?:(SEC(?:TION)?\.?\s+\d+[A-Za-z]?)\.|(?:Sec\.|§)\s*(\d+[\d.\-a-z]*))")


def parse_text(html: str, label: str, source_url: str) -> OfficialText:
    """A publishing-office page as numbered passages (pure). The text is what sits in `<pre>`; a
    passage is a run of lines between blank lines, with the page marker and section heading that
    most recently preceded it. A page with no `<pre>` is not one of these documents and raises."""
    m = re.search(r"<pre[^>]*>(.*)</pre>", html, re.S | re.I)
    if not m:
        raise ProviderError("the publishing office's page carried no text (not a rule, bill or law page)")
    raw = html_lib.unescape(re.sub(r"<[^>]+>", "", m.group(1)))
    out = OfficialText(label=label, source_url=source_url)
    page = section = ""
    for block in re.split(r"\n\s*\n", raw):
        for found in _PAGE.findall(block):
            page = found.strip()
        text = " ".join(_PAGE.sub(" ", block).split())
        if not text:
            continue
        if not out.passages and text.startswith("[") and text.endswith("]"):
            out.heading += [h.strip() for h in re.findall(r"\[([^\]]+)\]", text)]
            continue
        sec = _SECTION.match(block)
        if sec:
            section = " ".join((sec.group(1) or f"Sec. {sec.group(2)}").split()).rstrip(".")
        out.passages.append(Passage(number=len(out.passages) + 1, text=text, page=page, section=section))
    return out


def grep_text(doc: OfficialText, needle: str, *, width: int = 420) -> list[Passage]:
    """The passages containing `needle` (case-insensitive), each cut to a window around the first
    occurrence so a page-long paragraph does not flood the read."""
    want = needle.lower()
    hits = []
    for p in doc.passages:
        at = p.text.lower().find(want)
        if at < 0:
            continue
        lo = max(0, at - width // 3)
        cut = p.text[lo:lo + width]
        cut = ("… " if lo else "") + cut + (" …" if lo + width < len(p.text) else "")
        hits.append(Passage(number=p.number, text=cut, page=p.page, section=p.section))
    return hits


def read_text(ref: Reference, *, refresh: bool = False) -> OfficialText:
    """Fetch and parse one text. Kept on disk: a settled document for thirty days, a bill's most
    recent version for one."""
    ref = resolve(ref)
    cache = ResponseCache(cache_file("official-text"), _KEEP_S if ref.settled else _KEEP_RECENT_S)

    def source(params: dict[str, Any]) -> dict[str, Any]:
        resp = _get(params["url"])
        return {"html": resp.text, "url": str(resp.url)}

    raw, _ = cache.fetch({"url": ref.url}, source, refresh=refresh,
                         keep=lambda r: "<pre" in str(r.get("html", "")).lower())
    return parse_text(str(raw.get("html", "")), ref.label, str(raw.get("url") or ref.url))


def list_documents(agency: str, since: date, until: date | None = None) -> list[dict[str, Any]]:
    """An agency's Federal Register documents in a date range, newest first: number, citation,
    date, type and title. `agency` is a short name from AGENCIES or the Register's own slug."""
    slug = AGENCIES.get(agency.lower(), agency.lower())
    params: dict[str, Any] = {
        "conditions[agencies][]": slug, "conditions[publication_date][gte]": since.isoformat(),
        "order": "newest", "per_page": 100,
        "fields[]": ["document_number", "citation", "publication_date", "type", "title"],
    }
    if until is not None:
        params["conditions[publication_date][lte]"] = until.isoformat()
    body = _get(f"{_FR_API}/documents.json", params=params).json()
    if not isinstance(body, dict) or "results" not in body and body.get("count") != 0:
        raise ProviderError(f"the Federal Register did not recognize the agency {agency!r}",
                            hint=f"Short names: {', '.join(sorted(AGENCIES))}; or the Register's own slug.")
    return [r for r in body.get("results") or [] if isinstance(r, dict)]
