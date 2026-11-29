"""Pick the Friday trending paper, open a podcast Issue.

Source order:
  1. r/science top/week — the highest-ranked peer-reviewed paper we can
     resolve to a DOI *and get the full text of*, skipping anything already
     published or pending.
  2. PubMed trending — automatic fallback when Reddit yields nothing
     usable (network, schema drift, all candidates were preprints, etc.).

The full text matters because the routine that writes the script cannot
reach any paper source: the text is staged in the private papers repository
here, while Actions can still reach it. A paywalled top paper opens a PDF
window (see pdf_window.py): Ray is emailed once with a deadline and the
runner-up — the best of the next few that can be had — which stands in if no
PDF arrives.

Reddit picks are enriched via Crossref so the issue title and metadata
come from the journal record, not the redditor's editorialised headline.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import paper_resolver
import github_issue
import select_monday_paper
import crossref_lookup

ROOT = Path(__file__).resolve().parent.parent
EPISODES_DIR = ROOT / "episodes"

# PubMed trending is the Friday source. It was the fallback until
# 2026-11-29, behind a crawl of r/science top-of-week; see the Friday strand
# note in docs/subscription-pipeline-handoff.md for why that went.
PUBMED_TRENDING_URL = "https://pubmed.ncbi.nlm.nih.gov/trending/"
PUBMED_UA = "ScienceTLDR-bot/1.0 (https://github.com/RaymondRuff/sciencetldr)"
MIN_PUBMED_TRENDING_ENTRIES = 10
MAX_PUBMED_CANDIDATES = 10


def already_seen_dois() -> set[str]:
    """DOIs of episodes already published or queued in an open issue."""
    seen: set[str] = set()
    for path in EPISODES_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        doi = ((data.get("source_metadata") or {}).get("doi") or "").strip()
        if doi:
            seen.add(doi.lower())
    try:
        pending = github_issue.list_pending_issues()
    except Exception as exc:
        print(f"[select-friday] warning: could not list pending issues: {exc}")
        pending = []
    for issue in pending:
        meta = github_issue.parse_metadata(issue.get("body") or "") or {}
        doi = (meta.get("doi") or "").strip()
        if doi:
            seen.add(doi.lower())
    return seen


# How many surviving candidates to gather before checking their full text.
MAX_CANDIDATES = 8


def already_seen_urls() -> set[str]:
    """Source URLs of papers already published or queued, for DOI-less papers."""
    seen: set[str] = set()
    for path in EPISODES_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        url = ((data.get("source_metadata") or {}).get("source_url") or "").strip()
        if url:
            seen.add(url.lower())
    try:
        pending = github_issue.list_pending_issues()
    except Exception as exc:  # noqa: BLE001
        print(f"[select-friday] warning: could not list pending issues: {exc}")
        pending = []
    for issue in pending:
        meta = github_issue.parse_metadata(issue.get("body") or "") or {}
        url = (meta.get("source_url") or "").strip()
        if url:
            seen.add(url.lower())
    return seen


def pick_from_reddit(seen: set[str]) -> dict | None:
    """The top surviving r/science candidate, without checking its full text."""
    found = reddit_candidates(seen, limit=1)
    return found[0] if found else None


def fetch_pubmed_trending() -> list[dict]:
    resp = requests.get(PUBMED_TRENDING_URL, headers={"User-Agent": PUBMED_UA}, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    entries = []
    for art in soup.select("article.full-docsum"):
        title_el = art.select_one("a.docsum-title")
        if not title_el:
            continue
        pmid = (title_el.get("data-article-id") or "").strip()
        title = " ".join(title_el.get_text().split())
        journal_el = art.select_one(".docsum-journal-citation")
        journal = " ".join(journal_el.get_text().split()) if journal_el else ""
        entries.append({"pmid": pmid, "title": title, "journal_citation": journal})
    return entries


def fetch_doi_for_pmid(pmid: str) -> str:
    resp = requests.get(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        params={"db": "pubmed", "id": pmid, "retmode": "json"},
        timeout=20,
    )
    resp.raise_for_status()
    s = resp.json().get("result", {}).get(pmid, {})
    for aid in s.get("articleids", []):
        if aid.get("idtype") == "doi":
            return aid.get("value", "")
    return ""


def pubmed_candidates(seen: set[str], limit: int = MAX_CANDIDATES) -> list[dict]:
    entries = fetch_pubmed_trending()
    print(f"[select-friday] pubmed: {len(entries)} trending entries")
    if len(entries) < MIN_PUBMED_TRENDING_ENTRIES:
        sys.exit(
            f"Only parsed {len(entries)} PubMed trending entries — expected "
            f">= {MIN_PUBMED_TRENDING_ENTRIES}. Markup may have changed; aborting."
        )
    found: list[dict] = []
    for rank, entry in enumerate(entries[:MAX_PUBMED_CANDIDATES], start=1):
        if len(found) >= limit:
            break
        doi = fetch_doi_for_pmid(entry["pmid"]) if entry["pmid"] else ""
        if doi and doi.lower() in seen:
            print(f"[select-friday]  p#{rank} skip (already seen): {entry['title'][:70]} [{doi}]")
            continue
        meta = crossref_lookup.crossref_metadata(doi) if doi else None
        if (meta and meta.get("is_preprint")) or doi.lower().startswith("10.1101/"):
            print(f"[select-friday]  p#{rank} skip (preprint): {entry['title'][:70]} [{doi}]")
            continue
        found.append({
            "rank": rank,
            "doi": doi,
            "pmid": entry["pmid"],
            "title": (meta or {}).get("title") or entry["title"],
            "journal_citation": entry["journal_citation"],
            "raw": (
                f"PubMed Trending #{rank}\n"
                f"PMID: {entry['pmid']}\n"
                f"Citation: {entry['journal_citation']}"
            ),
        })
    return found


def pick_from_pubmed(seen: set[str]) -> dict | None:
    found = pubmed_candidates(seen, limit=1)
    return found[0] if found else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Pick a Friday trending paper.")
    parser.add_argument("--dry-run", action="store_true", help="print pick, do not open issue")
    parser.add_argument(
        "--source",
        choices=["pubmed"],
        default="pubmed",
        help="PubMed trending, which is the only Friday source",
    )
    args = parser.parse_args()

    if not args.dry_run:
        github_issue.ensure_auth()

    seen = already_seen_dois()
    print(f"[select-friday] {len(seen)} DOIs already published or pending")

    candidates: list[dict] = []
    primary_label = "friday-trending"
    print("[select-friday] using PubMed trending")
    candidates = pubmed_candidates(seen)

    if not candidates:
        print("[select-friday] no candidates — nothing new to publish this week.")
        return

    # Trending rank is popularity, not a score two papers can tie on, so any
    # stand-in for the top paper is Ray's call: a paywalled top pick always
    # opens a PDF window, with the best open candidate named as the runner-up.
    plan = select_monday_paper.plan_pick(candidates)
    chosen = plan.chosen
    print(f"[select-friday] picking {primary_label} #{chosen['rank']}: {chosen['title'][:80]}")
    for note in plan.notes:
        print(f"[select-friday]  also tried: {note}")
    if plan.fetched is not None:
        print(f"[select-friday] full text: {plan.fetched.provenance}")
    elif plan.runner_up:
        print(f"[select-friday] no open full text; runner-up #{plan.runner_up['rank']}: "
              f"{plan.runner_up['title'][:80]}")
    else:
        print(f"[select-friday] no open full text among the first {len(candidates)} candidates")

    issue_title = f"📈 {chosen['title'][:160]}"

    labels = [github_issue.PENDING_LABEL, primary_label]

    if args.dry_run:
        _, body, _, _ = select_monday_paper.render_pick(plan, primary_label)
        print("[select-friday] DRY RUN — would open issue:")
        print(f"  title: {issue_title}")
        print(f"  labels: {', '.join(labels)}")
        print("  body:")
        print("  " + body.replace("\n", "\n  "))
        return

    select_monday_paper.open_pick(
        plan,
        source=primary_label,
        title=issue_title,
        labels=labels,
        journal=chosen.get("journal_citation", ""),
    )


if __name__ == "__main__":
    main()
