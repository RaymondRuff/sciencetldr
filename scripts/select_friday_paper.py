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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import paper_resolver
import paper_text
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

# ------------------------------------------------------------------------- #
# When a Friday pick may be made
#
# The writer routine chooses what to write at 08:00 UTC, and takes the oldest
# Issue whose paper is already staged. So a Friday pick staged before Thursday
# 08:00 is written on Thursday and drops a day early, and one staged after
# Friday 08:00 misses the Friday writer and drops a day late. That hour on
# Thursday to that hour on Friday is the whole of the usable window.
#
# GitHub does not deliver this workflow's schedule anywhere near on time. Over
# the six weeks to 2026-12-04 the single Thursday 11:08 tick arrived 7h30,
# 8h20, 8h57, 20h11, 29h48 and 30h40 late, landing on a Friday three times of
# the six; on 2026-12-04 it got in with thirty-six minutes to spare. One tick
# is not a schedule, so friday-podcast.yml now has several spread across the
# window and this gate decides which of them acts: the first one inside the
# window picks, and the rest find the pick made and stop.
#
# The ticks are hours apart rather than minutes because lateness shifts a
# workflow's whole schedule together — email-digest's three Monday crons, an
# hour apart, were all seven to nine hours late on 2026-11-16. Ticks an hour
# apart would be the same coin tossed three times.
# ------------------------------------------------------------------------- #
WRITER_HOUR_UTC = 8
THURSDAY = 3
FRIDAY = 4


def next_writer(now: datetime) -> datetime:
    """When the writer routine next chooses what to write.

    This is the whole mechanism: a paper staged now is written by this run
    and the episode drops the same day. Everything else here follows from it.
    """
    today = now.replace(hour=WRITER_HOUR_UTC, minute=0, second=0, microsecond=0)
    return today if now < today else today + timedelta(days=1)


def pick_window(now: datetime) -> tuple[datetime, datetime, date]:
    """The window `now` falls in, as [opens, closes), and the day it feeds.

    `closes` is the writer run that would pick a paper staged now, so the day
    it returns is the day the episode would drop — Friday or otherwise. The
    window always contains `now` by construction; whether picking is right is
    a question about which day that is, which why_not_picking() answers.
    """
    closes = next_writer(now)
    return closes - timedelta(days=1), closes, closes.date()


def last_pick_at(label: str) -> datetime | None:
    """When the most recent Issue with this label was opened, or None.

    Closed Issues count: by Friday afternoon Thursday's pick is published and
    closed, and it still means this week is done.
    """
    stamps = []
    for issue in github_issue.issues_with_label(label):
        stamp = (issue.get("createdAt") or "").strip()
        if stamp:
            stamps.append(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
    return max(stamps) if stamps else None


def why_not_picking(
    now: datetime,
    opens: datetime,
    closes: datetime,
    friday: date,
    latest: datetime | None,
) -> str | None:
    """Why this run must not pick, or None if it should go ahead."""
    if closes.weekday() != FRIDAY:
        return (
            f"a pick now is written at {closes:%a %Y-%m-%d %H:%M} UTC and drops "
            f"on {closes:%A} {friday.isoformat()}, not Friday. The window for a "
            f"Friday episode is Thursday {WRITER_HOUR_UTC:02d}:00 to Friday "
            f"{WRITER_HOUR_UTC:02d}:00 UTC"
        )
    if latest is not None and latest >= opens:
        return (
            f"Friday {friday.isoformat()} was already picked at "
            f"{latest:%a %Y-%m-%d %H:%M} UTC"
        )
    return None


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
    """The DOI for a PMID, via paper_text.ncbi_get so the call is paced and keyed.

    It used to call eutils directly, with no API key, no tool name and no
    retry, which is what a 429 killed on 2026-12-11.
    """
    resp = paper_text.ncbi_get(
        f"{paper_text.NCBI_EUTILS}/esummary.fcgi",
        {"db": "pubmed", "id": pmid, "retmode": "json"},
        timeout=20,
    )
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
    refused = 0
    for rank, entry in enumerate(entries[:MAX_PUBMED_CANDIDATES], start=1):
        if len(found) >= limit:
            break
        try:
            doi = fetch_doi_for_pmid(entry["pmid"]) if entry["pmid"] else ""
        except requests.RequestException as exc:
            # One PMID that NCBI will not answer for must not cost the whole
            # Friday, which is exactly what happened on 2026-12-11. Skip it;
            # if NCBI is refusing everything, the check after the loop fails
            # the run loudly so the alert fires.
            refused += 1
            print(f"[select-friday]  p#{rank} skip (NCBI refused: {exc})")
            continue
        if not doi:
            # No DOI means nothing to de-duplicate, enrich or cite, and the
            # Issue needs one.
            print(f"[select-friday]  p#{rank} skip (no DOI): {entry['title'][:70]}")
            continue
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
    if not found and refused:
        sys.exit(
            f"NCBI refused all {refused} DOI lookups — no candidate could be "
            f"resolved. Failing rather than reporting nothing to publish, "
            f"because those are not the same thing."
        )
    return found


def pick_from_pubmed(seen: set[str]) -> dict | None:
    found = pubmed_candidates(seen, limit=1)
    return found[0] if found else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Pick a Friday trending paper.")
    parser.add_argument("--dry-run", action="store_true", help="print pick, do not open issue")
    parser.add_argument(
        "--force",
        action="store_true",
        help="pick whatever the day and whatever has been picked already",
    )
    parser.add_argument(
        "--source",
        choices=["pubmed"],
        default="pubmed",
        help="PubMed trending, which is the only Friday source",
    )
    args = parser.parse_args()

    primary_label = "friday-trending"

    if not args.dry_run:
        github_issue.ensure_auth()

    now = datetime.now(timezone.utc)
    opens, closes, friday = pick_window(now)
    if args.force:
        print(f"[select-friday] --force: picking for Friday {friday.isoformat()}")
    else:
        try:
            latest = last_pick_at(primary_label)
        except Exception as exc:  # noqa: BLE001
            print(
                f"[select-friday] could not tell whether this week was picked "
                f"({exc}); not picking, rather than risk a second Issue. "
                f"A later tick will try again."
            )
            return
        reason = why_not_picking(now, opens, closes, friday, latest)
        if reason and not args.dry_run:
            print(f"[select-friday] not picking: {reason}")
            return
        if reason:
            print(f"[select-friday] DRY RUN — a scheduled run would stop here: {reason}")
        else:
            print(
                f"[select-friday] picking for Friday {friday.isoformat()} "
                f"({now:%a %H:%M} UTC, window closes {closes:%a %H:%M})"
            )

    seen = already_seen_dois()
    print(f"[select-friday] {len(seen)} DOIs already published or pending")

    candidates: list[dict] = []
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
