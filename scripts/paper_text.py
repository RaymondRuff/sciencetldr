"""Get the full text of a paper for script generation.

Abstracts are not enough: the skeptical content of an episode lives in the
results, the methods and the authors' own limitations paragraph. This module
tries, in order:

  1. A bundle built from a supplied PDF by paper_bundle.py — body text with
     the figure and table captions collected at the end, beside the figure
     images. Best quality: extraction alone scatters captions through the
     prose and loses everything drawn inside a raster figure.
  2. A PDF supplied by hand (issue-NN.pdf, or any PDF whose name contains the
     DOI suffix): first one emailed in and saved to the runner's temp
     directory by pdf_mailbox.py, then one committed to `inbox/pdfs/`.
  3. Europe PMC full text XML, for anything in the PMC open-access subset.
  4. The same text from NCBI's own PMC, for when Europe PMC is having a
     bad half hour. Both serve the one open-access corpus; neither is a
     better copy, they are just separate hosts that fail separately.
  5. The open-access PDF URL recorded on the Issue.
  6. The publisher's HTML landing page.

Publishers routinely answer scripted requests with 403 even for open-access
articles, so (3) and (4) fail often; that is expected, and the caller should
fall back to asking for a manual PDF drop rather than treating it as an error.
"""
from __future__ import annotations

import io
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
PDF_INBOX = ROOT / "inbox" / "pdfs"

EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"

# PMC has two independent front doors: Europe PMC, at EBI, and NCBI's own
# eutils. They serve the same open-access corpus, so for full text either
# will do — which is the point. On 2026-12-04 EBI read-timed out in the
# middle of the Friday pick and PROACT 2.0 was recorded as having no open
# full text, while its full text sat in PMC the whole time; the slot went
# to a paywalled paper and Friday had no episode. One host's bad half hour
# should not cost an episode, so every PMC lookup here has a second door.
NCBI_EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
NCBI_IDCONV = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/"
# NCBI asks scripted callers to name a tool, and lifts the rate limit for a
# key. It also invites an email address: we do not send one. Ray's address
# is his, and the tool name is enough to be a good citizen.
NCBI_TOOL = "sciencetldr"
TIMEOUT = 30

# NCBI answers 429 when a caller goes too fast: three requests a second
# without an API key, ten with one. On 2026-12-11 a single 429 from
# esummary.fcgi aborted an entire Friday pick, because the trending crawl in
# select_friday_paper.py called eutils in a tight loop over ten papers with no
# key, no tool name and no retry — while NCBI_API_KEY sat in the workflow's
# environment, used only here. The pacing and the retry live in ncbi_get so
# that every NCBI call in this repo is a good citizen by construction, rather
# than each call site having to remember.
NCBI_MIN_INTERVAL = 0.15
NCBI_TRIES = 4
NCBI_BACKOFF = 2.0
NCBI_RETRY_STATUS = (429, 500, 502, 503, 504)
_ncbi_last_call = 0.0

# A browser UA gets through some publisher edge rules; many still refuse.
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
MIN_USEFUL_CHARS = 4000


def _clean(text: str) -> str:
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class TransientFetchError(RuntimeError):
    """No full text was found, but at least one source failed only temporarily.

    A rate limit or server error says nothing about whether the paper is open,
    so the caller should retry on a later run rather than ask for a PDF.
    """


_transient: list[str] = []


def _record(exc: Exception) -> None:
    """Remember failures that might succeed on a later run."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if (
        isinstance(exc, (requests.Timeout, requests.ConnectionError))
        or status == 429
        or (status is not None and status >= 500)
    ):
        _transient.append(f"{type(exc).__name__}: {exc}")


def pdf_dirs() -> list[tuple[Path, str]]:
    """Where a manually supplied PDF may be: (directory, provenance label).

    The emailed-PDF drop directory comes first — it lives only on the runner,
    which is where paywalled PDFs belong. `inbox/pdfs/` in the repo is public
    and suits only openly licensed papers.
    """
    import pdf_mailbox  # stdlib-only; imported here to keep this module's deps light

    dirs = [(pdf_mailbox.drop_dir(), "emailed-pdf"), (PDF_INBOX, "repo-pdf")]
    return [(d, label) for d, label in dirs if d.is_dir()]


def from_bundle(issue_number: int | None) -> Optional[tuple[str, str]]:
    """Text from a bundle already pulled down this run, if there is one.

    Deliberately local-only: `paper_bundle.sync_all` does the one clone that
    fills the cache, so resolving a dozen Issues costs no extra network.
    """
    if issue_number is None:
        return None
    try:
        import paper_bundle
    except ImportError:
        return None
    bundle = paper_bundle.cached(issue_number)
    if bundle is None:
        return None
    text = (bundle / "paper.txt").read_text(encoding="utf-8")
    if len(text) < MIN_USEFUL_CHARS:
        return None
    return text, f"bundle:issue-{issue_number}"


def from_local_pdf(doi: str, issue_number: int | None) -> Optional[tuple[str, str]]:
    """Text from a supplied PDF matching this paper, if there is one."""
    suffix = doi.rsplit("/", 1)[-1].lower() if doi else ""
    for directory, label in pdf_dirs():
        candidates: list[Path] = []
        if issue_number is not None:
            candidates += list(directory.glob(f"issue-{issue_number}.pdf"))
            candidates += list(directory.glob(f"issue-{issue_number:03d}.pdf"))
        if suffix:
            candidates += [
                p for p in directory.glob("*.pdf") if suffix in p.name.lower()
            ]
        for path in candidates:
            text = pdf_bytes_to_text(path.read_bytes())
            if text and len(text) >= MIN_USEFUL_CHARS:
                return text, f"{label}:{path.name}"
    return None


def pdf_bytes_to_text(data: bytes) -> Optional[str]:
    try:
        from pypdf import PdfReader
    except ImportError:
        print("  [paper] pypdf not installed; cannot read PDFs")
        return None
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        return _clean("\n\n".join(pages)) or None
    except Exception as exc:  # noqa: BLE001 - any malformed PDF is just a miss
        print(f"  [paper] PDF parse failed: {exc}")
        return None


def europe_pmc_record(doi: str) -> Optional[dict]:
    """Europe PMC's record for a DOI, or None. Raises on a failed request."""
    if not doi:
        return None
    search = requests.get(
        f"{EUROPEPMC}/search",
        params={"query": f"DOI:{doi}", "format": "json", "resultType": "core"},
        timeout=TIMEOUT,
    )
    search.raise_for_status()
    results = search.json().get("resultList", {}).get("result", [])
    return results[0] if results else None


def jats_body(content: bytes, provenance: str) -> Optional[tuple[str, str]]:
    """Body text from a JATS document, or None if it carries no usable body.

    Europe PMC serves a bare <article>; efetch wraps the same article in a
    <pmc-articleset>. Searching for .//body reaches it in either, so the two
    doors do not get two parsers that can drift apart.
    """
    body = ET.fromstring(content).find(".//body")
    if body is None:
        return None
    text = _clean("\n\n".join(t.strip() for t in body.itertext() if t.strip()))
    if len(text) < MIN_USEFUL_CHARS:
        return None
    return text, provenance


def europe_pmc_xml(pmcid: str) -> Optional[tuple[str, str]]:
    """The body text of a PMC article's full-text XML. Raises on a failed request."""
    full = requests.get(f"{EUROPEPMC}/{pmcid}/fullTextXML", timeout=TIMEOUT)
    full.raise_for_status()
    return jats_body(full.content, f"europepmc:{pmcid}")


def from_europe_pmc(doi: str) -> Optional[tuple[str, str]]:
    """Full text XML from Europe PMC, for papers in the PMC OA subset."""
    if not doi:
        return None
    try:
        record = europe_pmc_record(doi)
        if not record:
            return None
        pmcid = record.get("pmcid")
        if not pmcid or record.get("inPMC") != "Y":
            print("  [paper] Europe PMC: metadata only, no full text")
            return None
        return europe_pmc_xml(pmcid)
    except Exception as exc:  # noqa: BLE001
        _record(exc)
        print(f"  [paper] Europe PMC lookup failed: {exc}")
        return None


def _ncbi_params(**extra: str) -> dict:
    """Query parameters for an NCBI call: who we are, and a key if we have one."""
    params = {"tool": NCBI_TOOL, **extra}
    key = os.environ.get("NCBI_API_KEY", "").strip()
    if key:
        params["api_key"] = key
    return params


def _sleep(seconds: float) -> None:
    """Wait — unless we are under a test runner, where waiting is just slowness.

    The retry logic is still exercised by the tests; the ones that care about
    the delays pass their own `sleep` and assert on what it was asked to wait.
    Without this, mocked NCBI failures turned a five-second suite into minutes
    of real backoff. Same test-runner guard as PapersRepo uses.
    """
    if "unittest" in sys.modules or "pytest" in sys.modules:
        return
    time.sleep(seconds)


def _retry_after(resp) -> float:
    """The Retry-After header in seconds, when NCBI sends one we can believe."""
    raw = (getattr(resp, "headers", None) or {}).get("Retry-After", "")
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return 0.0
    return value if 0 < value <= 60 else 0.0


def ncbi_get(
    url: str,
    params: dict,
    *,
    timeout: int = TIMEOUT,
    tries: int = NCBI_TRIES,
    get=None,
    sleep=None,
    clock=None,
) -> "requests.Response":
    """GET an NCBI endpoint: identified, paced, and retried when throttled.

    Raises the last error if every attempt is refused, so a real outage still
    fails loudly instead of quietly looking like "nothing to publish".
    """
    global _ncbi_last_call
    do_get = get or requests.get
    do_sleep = sleep or _sleep
    tick = clock or time.monotonic

    last_error: Optional[Exception] = None
    for attempt in range(1, max(1, tries) + 1):
        gap = tick() - _ncbi_last_call
        if gap < NCBI_MIN_INTERVAL:
            do_sleep(NCBI_MIN_INTERVAL - gap)
        resp = do_get(url, params=_ncbi_params(**params), timeout=timeout)
        _ncbi_last_call = tick()
        if resp.status_code not in NCBI_RETRY_STATUS:
            resp.raise_for_status()
            return resp
        last_error = requests.HTTPError(
            f"{resp.status_code} from {url}", response=resp
        )
        if attempt >= tries:
            break
        wait = _retry_after(resp) or NCBI_BACKOFF * (2 ** (attempt - 1))
        print(
            f"  [ncbi] {resp.status_code}; waiting {wait:.1f}s then retrying "
            f"(attempt {attempt} of {tries})"
        )
        do_sleep(wait)
    raise last_error if last_error else RuntimeError("ncbi_get made no attempt")


def ncbi_pmcid(doi: str) -> Optional[str]:
    """The PMCID for a DOI, from NCBI's ID converter. Raises on a failed request."""
    resp = ncbi_get(NCBI_IDCONV, {"ids": doi, "format": "json"})
    for record in resp.json().get("records", []):
        pmcid = (record.get("pmcid") or "").strip()
        if pmcid:
            return pmcid
    return None


def ncbi_pmc_xml(pmcid: str) -> Optional[tuple[str, str]]:
    """A PMC article's body text from NCBI efetch. Raises on a failed request."""
    resp = ncbi_get(
        f"{NCBI_EUTILS}/efetch.fcgi", {"db": "pmc", "id": pmcid, "retmode": "xml"}
    )
    return jats_body(resp.content, f"ncbi-pmc:{pmcid}")


def from_ncbi_pmc(doi: str, pmcid: str = "") -> Optional[tuple[str, str]]:
    """Full text XML from NCBI's PMC — the same corpus as Europe PMC, other host.

    Pass `pmcid` when a lookup has already found one, to skip the conversion;
    without it the DOI is converted here, so this works when EBI is the thing
    that is down.
    """
    if not doi and not pmcid:
        return None
    try:
        found = pmcid or ncbi_pmcid(doi)
        if not found:
            print("  [paper] NCBI PMC: no PMCID for this DOI")
            return None
        return ncbi_pmc_xml(found)
    except Exception as exc:  # noqa: BLE001
        _record(exc)
        print(f"  [paper] NCBI PMC lookup failed: {exc}")
        return None


def from_pdf_url(pdf_url: str) -> Optional[tuple[str, str]]:
    if not pdf_url:
        return None
    try:
        resp = requests.get(
            pdf_url, headers={"User-Agent": BROWSER_UA}, timeout=TIMEOUT
        )
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - 403 from publishers is routine
        _record(exc)
        print(f"  [paper] PDF download failed: {exc}")
        return None
    text = pdf_bytes_to_text(resp.content)
    if text and len(text) >= MIN_USEFUL_CHARS:
        return text, "pdf-url"
    return None


def from_publisher_html(doi: str) -> Optional[tuple[str, str]]:
    """Last resort: the article landing page, following the DOI."""
    if not doi:
        return None
    try:
        resp = requests.get(
            f"https://doi.org/{doi}",
            headers={"User-Agent": BROWSER_UA},
            timeout=TIMEOUT,
            allow_redirects=True,
        )
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        _record(exc)
        print(f"  [paper] publisher HTML fetch failed: {exc}")
        return None
    soup = BeautifulSoup(resp.text, "lxml")
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body
    if main is None:
        return None
    text = _clean(main.get_text("\n"))
    if len(text) < MIN_USEFUL_CHARS:
        print(f"  [paper] publisher HTML too short ({len(text)} chars)")
        return None
    return text, "publisher-html"


def resolve(
    *, doi: str = "", pdf_url: str = "", issue_number: int | None = None
) -> Optional[tuple[str, str]]:
    """Return (full_text, provenance), or None if no full text is reachable.

    Raises TransientFetchError if nothing was found but a source failed with a
    rate limit, server error or timeout — worth retrying, not a missing PDF.
    """
    _transient.clear()
    for attempt in (
        lambda: from_bundle(issue_number),
        lambda: from_local_pdf(doi, issue_number),
        lambda: from_europe_pmc(doi),
        lambda: from_ncbi_pmc(doi),
        lambda: from_pdf_url(pdf_url),
        lambda: from_publisher_html(doi),
    ):
        result = attempt()
        if result:
            text, source = result
            print(f"  [paper] full text via {source} ({len(text)} chars)")
            return text, source
    if _transient:
        raise TransientFetchError("; ".join(_transient))
    return None


# --------------------------------------------------------------------------- #
# Fetching to stage
#
# The routines that write the scripts run in a sandbox that cannot reach any
# paper source: doi.org, Europe PMC, Unpaywall and the publishers are all
# refused there. GitHub Actions can reach them. So Actions fetches whatever is
# open, once, and stages it as a bundle in the private papers repository,
# which the routines can read. This is the fetch half of that.
# --------------------------------------------------------------------------- #

EUROPEPMC_PDF = "https://europepmc.org/backend/ptpmcrender.fcgi"

# A paywalled landing page is an abstract followed by a long reference list,
# which clears MIN_USEFUL_CHARS easily. Staging it would have a routine write
# an episode from the abstract, so a staged paper must carry this much body
# text *before* its last references heading: well above a structured abstract
# (two to three thousand characters), well below a research article's body.
MIN_STAGED_BODY_CHARS = 12_000


@dataclass
class Fetched:
    """Full text from an open source, with the PDF itself when that's what came."""

    text: str
    provenance: str
    pdf: Optional[bytes] = None


def body_chars(text: str) -> int:
    """Characters before the last references heading — the paper, not its citations."""
    matches = list(REFERENCES_RE.finditer(text))
    return matches[-1].start() if matches else len(text)


def looks_like_full_text(text: str) -> bool:
    return bool(text) and body_chars(text) >= MIN_STAGED_BODY_CHARS


def _download_pdf(url: str) -> Optional[bytes]:
    """The bytes at `url` if they are a PDF. Publishers often answer with HTML."""
    try:
        resp = requests.get(url, headers={"User-Agent": BROWSER_UA}, timeout=TIMEOUT)
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - a 403 from a publisher is routine
        _record(exc)
        print(f"  [paper] PDF download failed ({url[:60]}): {exc}")
        return None
    if not resp.content.lstrip()[:5].startswith(b"%PDF"):
        print(f"  [paper] {url[:60]} answered with something other than a PDF")
        return None
    return resp.content


def _pdf_fetched(data: Optional[bytes], provenance: str) -> Optional[Fetched]:
    if not data:
        return None
    text = pdf_bytes_to_text(data)
    if not text or not looks_like_full_text(text):
        print(f"  [paper] {provenance}: PDF is not the full paper")
        return None
    return Fetched(text, provenance, data)


def fetch_open_text(*, doi: str = "", pdf_url: str = "") -> Optional[Fetched]:
    """The paper's full text from open sources only, or None.

    Prefers a PDF, because a bundle built from one keeps the figure images —
    and the values drawn in a figure exist nowhere in any extraction. Falls
    back to Europe PMC's XML and then the publisher's page as text.

    Stricter than resolve(): what this returns gets staged for an unattended
    writer, so text that looks like an abstract plus references is refused.
    Raises TransientFetchError when nothing was found but a source failed
    only temporarily, so the caller can try again rather than ask for a PDF.
    """
    _transient.clear()

    found = _pdf_fetched(_download_pdf(pdf_url), "pdf-url") if pdf_url else None
    if found:
        return found

    record = None
    if doi:
        try:
            record = europe_pmc_record(doi)
        except Exception as exc:  # noqa: BLE001
            _record(exc)
            print(f"  [paper] Europe PMC lookup failed: {exc}")
    pmcid = (record or {}).get("pmcid")
    if pmcid and record.get("inPMC") == "Y":
        if record.get("isOpenAccess") == "Y":
            found = _pdf_fetched(
                _download_pdf(f"{EUROPEPMC_PDF}?accid={pmcid}&blobtype=pdf"),
                f"europepmc-pdf:{pmcid}",
            )
            if found:
                return found
        try:
            xml = europe_pmc_xml(pmcid)
        except Exception as exc:  # noqa: BLE001
            _record(exc)
            print(f"  [paper] Europe PMC full text failed: {exc}")
            xml = None
        if xml and looks_like_full_text(xml[0]):
            return Fetched(*xml)

    # Europe PMC gave nothing usable. It may be down, or the article may not
    # be open; NCBI answers the same question from another host, and a PMCID
    # already in hand saves the conversion call.
    xml = from_ncbi_pmc(doi, pmcid or "")
    if xml and looks_like_full_text(xml[0]):
        return Fetched(*xml)

    html = from_publisher_html(doi)
    if html and looks_like_full_text(html[0]):
        return Fetched(*html)
    if html:
        print("  [paper] publisher page is an abstract and references, not the paper")

    if _transient:
        raise TransientFetchError("; ".join(_transient))
    return None


# Papers arrive with reference lists, supplementary tables and publisher
# boilerplate; past this length the extra text costs money without improving
# the script. 120k chars is ~30k tokens — room for any main text we've seen.
MAX_PAPER_CHARS = 120_000
REFERENCES_RE = re.compile(
    r"\n\s*(References|REFERENCES|Bibliography|Literature Cited)\s*\n"
)

# The heading paper_bundle.py puts above the collected figure and table
# captions. Everything from here on is the most valuable part of the text and
# must survive trimming, even though it sits past the references heading.
FIGURES_MARKER = "\nFIGURES AND TABLES\n"


def prepare_paper_text(text: str) -> str:
    """Drop the reference list and cap the length, logging what was cut.

    Safe to run twice: a bundle's collected captions are held back, trimmed
    around, and reattached, so preparing an already-prepared bundle is a
    no-op rather than the loss of its best section.
    """
    original = len(text)
    body, marker, captions = text.partition(FIGURES_MARKER)
    # Only treat a References heading as the tail if it's in the back half —
    # an early match is more likely a table of contents or a figure label.
    matches = [m for m in REFERENCES_RE.finditer(body) if m.start() > len(body) * 0.5]
    if matches:
        body = body[: matches[-1].start()]
    if len(body) > MAX_PAPER_CHARS:
        body = body[:MAX_PAPER_CHARS]
    text = body + marker + captions
    if len(text) < original:
        print(f"  [paper] text trimmed {original:,} -> {len(text):,} chars")
    return text
