"""Resolve a paper to an open-access PDF URL when possible.

Tries, in order: PMC (if PMID has PMCID) → Unpaywall (DOI). Returns None if no
open-access version is available; in that case the calling script should ask
the user to drop the PDF into inbox/pdfs/ as a fallback.
"""
from __future__ import annotations

import os
from typing import Optional

import requests

import paper_text

UNPAYWALL_EMAIL = os.environ.get("UNPAYWALL_EMAIL", "sciencetldrpod@gmail.com")

# elink's name for "this PubMed record's own full text in PMC". Its siblings,
# pubmed_pmc_refs and the rest, point at other papers.
PMC_SELF_LINK = "pubmed_pmc"


def pmid_to_pmcid(pmid: str) -> Optional[str]:
    """The PMCID for a PMID, from NCBI elink.

    Through paper_text.ncbi_get, so it is paced and retried like every other
    NCBI call here. This sits in the pick path — plan_pick resolves a PDF for
    each candidate — so an unretried 429 here would cost an episode just as
    the one in the trending crawl did on 2026-12-11. It also used to read
    NCBI_API_KEY once at import, which ncbi_get now does per call.

    Only the `pubmed_pmc` link is the paper itself. Asked for pubmed→pmc
    without a link name, elink also answers `pubmed_pmc_refs`: the PMC
    articles that *cite* the paper. This used to take the first set it got,
    so a paper not in PMC but cited by one that is resolved to the citing
    paper's PDF. On 2026-12-18 two Friday stand-ins, a 2013 Obes Surg paper
    and a 2006 JCEM paper, resolved to a Childhood Obesity paper and a 2026
    Nutrients paper. PMC answered both with a page rather than a PDF, so
    nothing was staged; had it served the PDFs, an episode would have been
    written from another paper under this one's title. So the link name is
    asked for and checked.
    """
    resp = paper_text.ncbi_get(
        f"{paper_text.NCBI_EUTILS}/elink.fcgi",
        {
            "dbfrom": "pubmed",
            "db": "pmc",
            "linkname": PMC_SELF_LINK,
            "id": pmid,
            "retmode": "json",
        },
        timeout=20,
    )
    for linkset in resp.json().get("linksets", []):
        for db in linkset.get("linksetdbs", []):
            if db.get("linkname") == PMC_SELF_LINK and db.get("links"):
                return f"PMC{db['links'][0]}"
    return None


def pmc_pdf_url(pmcid: str) -> str:
    pmcid = pmcid.upper()
    if not pmcid.startswith("PMC"):
        pmcid = f"PMC{pmcid}"
    return f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}/pdf/"


def unpaywall_pdf(doi: str) -> Optional[str]:
    if not doi:
        return None
    try:
        resp = requests.get(
            f"https://api.unpaywall.org/v2/{doi}",
            params={"email": UNPAYWALL_EMAIL},
            timeout=20,
        )
        resp.raise_for_status()
    except requests.HTTPError:
        return None
    data = resp.json()
    best = data.get("best_oa_location")
    if best and best.get("url_for_pdf"):
        return best["url_for_pdf"]
    for loc in data.get("oa_locations", []) or []:
        if loc.get("url_for_pdf"):
            return loc["url_for_pdf"]
    return None


def resolve_pdf(*, doi: str = "", pmid: str = "") -> Optional[str]:
    if pmid:
        try:
            pmcid = pmid_to_pmcid(pmid)
            if pmcid:
                return pmc_pdf_url(pmcid)
        except Exception:
            pass
    if doi:
        return unpaywall_pdf(doi)
    return None
