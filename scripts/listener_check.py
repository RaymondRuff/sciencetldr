"""What a listener gets, checked from outside, every fifteen minutes.

On 2026-12-11 episode 109 was written, checked, published to main and never
served: GitHub Pages refused to deploy a 1.4 GB site, and every workflow this
repository watches had succeeded. Nothing failed, so nothing said so; Ray found
out from his podcast app. This checks the things a listener would notice,
rather than the workflows that are supposed to produce them:

  feed     The live feed carries main's newest episode within 45 minutes of
           its publication. Catches a Pages deploy that failed or never ran.
  audio    The live feed's newest episode answers a byte-range request with
           the right number of bytes, as Apple Podcasts needs. Catches r2.dev
           refusing or throttling, and an upload that went wrong.
  cadence  By 18:00 UTC on a Monday or a Friday, an episode has come out that
           day. Catches the whole chain stopping, as on 2026-12-04 and 12-06,
           whatever the reason. It stays failing until an episode appears.
  clock    The Cloudflare clock has started something in the last 45 minutes,
           once it has ever started anything. GitHub's own schedule is the
           backstop that runs this check when the clock is down. A run the
           clock started is its own proof. Otherwise a list that looks old is
           asked for again: on 2026-12-30 GitHub kept serving a day-old one,
           and seven checks called a working clock stopped.
  token    The clock's GitHub token is not about to expire. The clock passes
           its expiry in; an expired token is the one failure that stops the
           clock outright.

Any failing check fails the run, and alert-on-failure turns that into the
usual pipeline-alert Issue, which notifies Ray and closes itself when a later
run passes. Alerts go through GitHub's bot on purpose: an Issue opened with
Ray's own token would not notify him.

Read-only. Needs GH_TOKEN with actions: read for the clock check.

Usage:
  uv run python scripts/listener_check.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree

import requests

import audio_store

ROOT = Path(__file__).resolve().parent.parent
CHANNEL = ROOT / "channel.json"
EPISODES = ROOT / "episodes"

FEED_GRACE = timedelta(minutes=45)
# Monday and Friday (datetime.weekday()), and the UTC hour by which that day's
# episode should be out. They publish around 11:25.
CADENCE = {0: 18, 4: 18}
CLOCK_SILENCE = timedelta(minutes=45)
# Waits before asking GitHub again when its run list says the clock stopped.
CLOCK_RECHECKS = (10, 20, 40)
TOKEN_WARNING = timedelta(days=14)
TRIES = 3
BACKOFF = 5.0
TIMEOUT = 30
USER_AGENT = "sciencetldr-listener-check"
CLOCK_MARK = " · clock "


@dataclass
class Result:
    name: str
    problem: str = ""
    detail: str = ""


def _under_test() -> bool:
    return "unittest" in sys.modules or "pytest" in sys.modules


def _sleep(seconds: float) -> None:
    if not _under_test():
        time.sleep(seconds)


def _with_retries(action: Callable[[], object]):
    """A listener's app retries; so does this, before calling it a problem."""
    for attempt in range(TRIES):
        try:
            return action()
        except requests.RequestException:
            if attempt == TRIES - 1:
                raise
            _sleep(BACKOFF * 2**attempt)


def _when(text: str) -> datetime:
    return parsedate_to_datetime(text).astimezone(timezone.utc)


def _stamp(when: datetime) -> str:
    return when.strftime("%a %d %b %H:%M UTC")


def live_items(xml: bytes) -> list[dict]:
    """The feed's episodes, newest first by publication date."""
    items = []
    for item in ElementTree.fromstring(xml).iter("item"):
        enclosure = item.find("enclosure")
        items.append({
            "guid": (item.findtext("guid") or "").strip(),
            "title": (item.findtext("title") or "").strip(),
            "published": _when(item.findtext("pubDate") or ""),
            "url": enclosure.get("url") if enclosure is not None else "",
            "length": int(enclosure.get("length", "0")) if enclosure is not None else 0,
        })
    return sorted(items, key=lambda i: i["published"], reverse=True)


def newest_on_main(episodes_dir: Path = EPISODES) -> dict:
    episodes = [json.loads(p.read_text(encoding="utf-8")) for p in episodes_dir.glob("*.json")]
    if not episodes:
        raise RuntimeError(f"no episodes in {episodes_dir}")
    return max(episodes, key=lambda ep: _when(ep["pub_date"]))


def check_feed(main: dict, live: list[dict], now: datetime) -> Result:
    published = _when(main["pub_date"])
    number = main.get("episode_number")
    if any(item["guid"] == main["guid"] for item in live):
        return Result("feed", detail=f"episode {number} is in the live feed")
    age = now - published
    newest = live[0]["title"][:60] if live else "nothing"
    if age < FEED_GRACE:
        return Result("feed", detail=(
            f"episode {number} reached main {int(age.total_seconds() // 60)} minutes ago "
            "and is not live yet; Pages has until "
            f"{_stamp(published + FEED_GRACE)}"
        ))
    return Result("feed", problem=(
        f"episode {number} has been on main since {_stamp(published)}, but the live feed "
        f"still ends at {newest!r}. The Pages deploy failed or never ran: see the "
        "'pages build and deployment' runs in Actions."
    ))


def check_audio(item: dict, get: Callable = requests.get) -> Result:
    url = item["url"]

    def ask():
        resp = get(url, headers={"Range": "bytes=0-0", "User-Agent": USER_AGENT},
                   stream=True, timeout=TIMEOUT)
        try:
            problem = audio_store._range_problem(resp, item["length"])
            if problem and resp.status_code in (429, 500, 502, 503, 504):
                # Worth another try before calling it a listener's problem.
                raise requests.HTTPError(problem)
            return problem
        finally:
            resp.close()

    try:
        problem = _with_retries(ask)
    except requests.RequestException as exc:
        problem = f"did not answer ({exc})"
    if problem:
        return Result("audio", problem=f"the newest episode's audio {problem}: {url}")
    return Result("audio", detail=f"{item['length']:,} bytes served from {url}")


def check_cadence(newest: datetime, now: datetime) -> Result:
    """The most recent Monday or Friday deadline must have its day's episode."""
    for days_back in range(8):
        day = (now - timedelta(days=days_back)).date()
        hour = CADENCE.get(day.weekday())
        if hour is None:
            continue
        deadline = datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)
        if deadline > now:
            continue
        start_of_day = deadline.replace(hour=0)
        if newest >= start_of_day:
            return Result("cadence", detail=f"{day:%A}'s episode is out")
        return Result("cadence", problem=(
            f"no episode since {_stamp(newest)}. {day:%A}'s was due by {hour:02d}:00 UTC. "
            "Look for a parked Issue (needs-pdf or generation-failed) or a failed run "
            "of the writer, checker or generate-episode."
        ))
    return Result("cadence", detail="no deadline in the last week")  # unreachable with CADENCE set


def check_clock(runs: list[dict], now: datetime) -> Result:
    """Runs are workflow_dispatch runs, newest first; the clock titles its own."""
    started = [r for r in runs if CLOCK_MARK in (r.get("display_title") or "")]
    if not started:
        return Result("clock", detail="the clock has not started anything yet (not deployed?)")
    last = _iso(started[0]["created_at"])
    silence = now - last
    if silence <= CLOCK_SILENCE:
        return Result("clock", detail=f"last start {int(silence.total_seconds() // 60)} minutes ago")
    return Result("clock", problem=(
        f"the Cloudflare clock has started nothing since {_stamp(last)}. GitHub's backstop "
        "crons are running the pipeline at fewer, later times until it is back. Check the "
        "sciencetldr-clock Worker's logs in Cloudflare; an expired or revoked "
        "CLOCK_GITHUB_TOKEN is the likeliest cause (see cloudflare/clock/README.md)."
    ))


def _iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def _token_expiry(text: str) -> datetime | None:
    """GitHub's header reads like '2027-12-13 00:00:00 UTC' or '... -0800'."""
    text = text.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)
    return None


def check_token(expires: str, now: datetime) -> Result | None:
    if not expires.strip():
        return None  # not a clock run, or a token with no expiry
    when = _token_expiry(expires)
    if when is None:
        return Result("token", detail=f"could not read the expiry {expires!r}")
    left = when - now
    if left > TOKEN_WARNING:
        return Result("token", detail=f"the clock's token expires {when:%d %b %Y}")
    return Result("token", problem=(
        f"the clock's GitHub token expires {when:%d %b %Y %H:%M UTC} "
        f"({max(left.days, 0)} days). Make a new one and replace the CLOCK_GITHUB_TOKEN "
        "secret, then run deploy-clock (cloudflare/clock/README.md, 'The token')."
    ))


def slot_result(slot: str, now: datetime) -> Result | None:
    """A pass if the clock started this very run, else None.

    The slot has to be recent: re-running an old run by hand keeps its inputs,
    and says nothing about the clock today.
    """
    try:
        started = datetime.strptime(slot.strip(), "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if abs(now - started) > CLOCK_SILENCE:
        return None
    return Result("clock", detail=f"started this run, for its {started:%H:%M} UTC slot")


def clock_result(repo: str, token: str, now: datetime, slot: str = "",
                 get: Callable = requests.get) -> Result:
    """Whether the clock is running, not taking one old-looking list's word."""
    own = slot_result(slot, now)
    if own:
        return own
    result = check_clock(github_runs(repo, token, get=get), now)
    for wait in CLOCK_RECHECKS:
        if not result.problem:
            break
        _sleep(wait)
        # A different question, so not the same cached answer.
        recent = github_runs(repo, token, get=get, since=now - CLOCK_SILENCE)
        if any(CLOCK_MARK in (r.get("display_title") or "") for r in recent):
            result = check_clock(recent, now)
    return result


def github_runs(repo: str, token: str, get: Callable = requests.get,
                since: datetime | None = None) -> list[dict]:
    params = {"event": "workflow_dispatch", "per_page": 100}
    if since:
        params["created"] = f">={since:%Y-%m-%dT%H:%M:%SZ}"
    resp = _with_retries(lambda: get(
        f"https://api.github.com/repos/{repo}/actions/runs",
        params=params,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        },
        timeout=TIMEOUT,
    ))
    resp.raise_for_status()
    return resp.json()["workflow_runs"]


def run_checks(*, now: datetime, feed_url: str, repo: str, token: str, token_expires: str,
               slot: str = "", episodes_dir: Path = EPISODES, get: Callable = requests.get) -> list[Result]:
    results: list[Result] = []
    main = newest_on_main(episodes_dir)
    try:
        resp = _with_retries(lambda: get(feed_url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT))
        resp.raise_for_status()
        live = live_items(resp.content)
    except (requests.RequestException, ElementTree.ParseError) as exc:
        live = None
        results.append(Result("feed", problem=f"the live feed at {feed_url} did not load: {exc}"))
    if live is not None:
        results.append(check_feed(main, live, now))
        if live:
            results.append(check_audio(live[0], get=get))
        else:
            results.append(Result("audio", problem="the live feed has no episodes"))
    results.append(check_cadence(_when(main["pub_date"]), now))
    try:
        results.append(clock_result(repo, token, now, slot=slot, get=get))
    except (requests.RequestException, KeyError, ValueError) as exc:
        # Our own plumbing, not something a listener meets: said, not alerted.
        results.append(Result("clock", detail=f"could not ask GitHub ({exc})"))
    token_result = check_token(token_expires, now)
    if token_result:
        results.append(token_result)
    return results


def report(results: list[Result]) -> str:
    lines = ["| check | result |", "|---|---|"]
    for r in results:
        text = (r.problem or r.detail).replace("|", "\\|")
        lines.append(f"| {r.name} | {'**FAILING:** ' if r.problem else ''}{text} |")
    return "\n".join(lines)


def main() -> int:
    channel = json.loads(CHANNEL.read_text(encoding="utf-8"))
    results = run_checks(
        now=datetime.now(tz=timezone.utc),
        feed_url=channel["link"].rstrip("/") + "/feed.xml",
        repo=os.environ.get("GITHUB_REPOSITORY", "RaymondRuff/sciencetldr"),
        token=os.environ.get("GH_TOKEN", ""),
        token_expires=os.environ.get("TOKEN_EXPIRES", ""),
        slot=os.environ.get("CLOCK_SLOT", ""),
    )
    for r in results:
        print(f"[listener] {r.name}: {r.problem or r.detail}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("## What a listener gets\n\n" + report(results) + "\n")
    problems = [r for r in results if r.problem]
    # Last, so they are the end of the log the alert Issue quotes.
    for r in problems:
        print(f"::error title=listener check: {r.name}::{r.problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
