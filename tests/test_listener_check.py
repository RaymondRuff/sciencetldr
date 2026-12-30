"""The listener check: what a podcast app would see, with the network faked."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import requests
from requests.structures import CaseInsensitiveDict

import feed_builder
import listener_check as lc

UTC = timezone.utc
FEED_URL = "https://raymondruff.github.io/sciencetldr/feed.xml"
AUDIO_BASE = "https://pub-example.r2.dev/"


class Resp:
    def __init__(self, status=200, headers=None, content=b"", payload=None):
        self.status_code = status
        self.headers = CaseInsensitiveDict(headers or {})
        self.content = content
        self._payload = payload
        self.closed = False

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def close(self):
        self.closed = True


def audio_ok(length):
    return Resp(206, {"Content-Type": "audio/mpeg", "Content-Range": f"bytes 0-0/{length}"})


def episode(number, when, length=1000):
    return {
        "episode_number": number,
        "title": f"Episode {number}",
        "description": "notes",
        "guid": f"guid-{number}",
        "enclosure_filename": f"{number:03d}-x.mp3",
        "enclosure_length_bytes": length,
        "duration_seconds": 600,
        "pub_date": format_datetime(when),
    }


def channel():
    return {
        "title": "Science TLDR", "link": "https://raymondruff.github.io/sciencetldr/",
        "description": "d", "language": "en", "author": "a", "owner_name": "o",
        "owner_email": "e@example.com", "image": "https://example.com/i.png",
        "category": "Science", "podcast_guid": "g", "audio_base_url": AUDIO_BASE,
    }


def feed_of(*episodes):
    ch = channel()
    return feed_builder.build_feed(ch, list(episodes), ch["link"])


class FeedTests(unittest.TestCase):
    def test_reads_the_feed_our_own_builder_writes(self):
        fri = datetime(2026, 12, 11, 11, 20, tzinfo=UTC)
        items = lc.live_items(feed_of(episode(108, fri - timedelta(days=4)), episode(109, fri, 4321)))
        self.assertEqual([i["guid"] for i in items], ["guid-109", "guid-108"])
        self.assertEqual(items[0]["url"], AUDIO_BASE + "episodes/109-x.mp3")
        self.assertEqual(items[0]["length"], 4321)
        self.assertEqual(items[0]["published"], fri)

    def test_main_newest_episode_in_the_live_feed_passes(self):
        fri = datetime(2026, 12, 11, 11, 20, tzinfo=UTC)
        live = lc.live_items(feed_of(episode(109, fri)))
        result = lc.check_feed(episode(109, fri), live, fri + timedelta(hours=5))
        self.assertFalse(result.problem)

    def test_a_deploy_gets_its_grace_then_fails(self):
        thu = datetime(2026, 12, 10, 11, 20, tzinfo=UTC)
        fri = datetime(2026, 12, 11, 11, 20, tzinfo=UTC)
        live = lc.live_items(feed_of(episode(108, thu)))
        waiting = lc.check_feed(episode(109, fri), live, fri + timedelta(minutes=20))
        self.assertFalse(waiting.problem)
        self.assertIn("not live yet", waiting.detail)
        failing = lc.check_feed(episode(109, fri), live, fri + timedelta(minutes=50))
        self.assertIn("episode 109 has been on main", failing.problem)
        self.assertIn("Pages", failing.problem)


class AudioTests(unittest.TestCase):
    item = {"url": AUDIO_BASE + "episodes/109-x.mp3", "length": 4321}

    def test_a_proper_range_answer_passes_and_is_closed(self):
        resp = audio_ok(4321)
        get = mock.Mock(return_value=resp)
        self.assertFalse(lc.check_audio(self.item, get=get).problem)
        self.assertEqual(get.call_args.kwargs["headers"]["Range"], "bytes=0-0")
        self.assertTrue(resp.closed)

    def test_wrong_size_or_whole_file_fails(self):
        self.assertIn("feed says 4,321", lc.check_audio(self.item, get=lambda *a, **k: audio_ok(99)).problem)
        whole = lc.check_audio(self.item, get=lambda *a, **k: Resp(200, {"Content-Type": "audio/mpeg"}))
        self.assertIn("HTTP 200", whole.problem)

    def test_throttling_is_retried_before_it_counts(self):
        answers = [Resp(429), audio_ok(4321)]
        self.assertFalse(lc.check_audio(self.item, get=lambda *a, **k: answers.pop(0)).problem)
        always = lc.check_audio(self.item, get=lambda *a, **k: Resp(429))
        self.assertIn("HTTP 429", always.problem)

    def test_no_answer_at_all_fails(self):
        def refuse(*a, **k):
            raise requests.ConnectionError("refused")
        self.assertIn("did not answer", lc.check_audio(self.item, get=refuse).problem)


class CadenceTests(unittest.TestCase):
    fri = datetime(2026, 12, 11, 11, 20, tzinfo=UTC)
    mon_morning = datetime(2026, 12, 14, 11, 23, tzinfo=UTC)

    def check(self, newest, now):
        return lc.check_cadence(newest, now)

    def test_monday_evening_with_monday_episode_passes(self):
        self.assertFalse(self.check(self.mon_morning, datetime(2026, 12, 14, 19, tzinfo=UTC)).problem)

    def test_monday_evening_without_one_fails(self):
        result = self.check(self.fri, datetime(2026, 12, 14, 18, 5, tzinfo=UTC))
        self.assertIn("Monday's was due by 18:00 UTC", result.problem)
        self.assertIn("Fri 11 Dec", result.problem)

    def test_before_the_deadline_the_last_one_counts(self):
        self.assertFalse(self.check(self.fri, datetime(2026, 12, 14, 12, tzinfo=UTC)).problem)
        self.assertFalse(self.check(self.fri, datetime(2026, 12, 12, 9, tzinfo=UTC)).problem)

    def test_it_stays_failing_until_an_episode_appears(self):
        self.assertTrue(self.check(self.fri, datetime(2026, 12, 15, 9, tzinfo=UTC)).problem)
        self.assertTrue(self.check(self.fri, datetime(2026, 12, 17, 9, tzinfo=UTC)).problem)
        tuesday = datetime(2026, 12, 15, 11, 30, tzinfo=UTC)
        self.assertFalse(self.check(tuesday, datetime(2026, 12, 15, 12, tzinfo=UTC)).problem)


class ClockTests(unittest.TestCase):
    now = datetime(2026, 12, 14, 14, 30, tzinfo=UTC)

    def run_(self, title, minutes_ago):
        created = (self.now - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")
        return {"display_title": title, "created_at": created}

    def test_never_started_is_not_an_alarm(self):
        result = lc.check_clock([self.run_("generate-episode", 3)], self.now)
        self.assertFalse(result.problem)
        self.assertIn("not deployed", result.detail)

    def test_recent_start_passes_and_silence_fails(self):
        recent = [self.run_("generate-episode", 2), self.run_("mailing-list · clock 2026-12-14T14:24Z", 6)]
        self.assertFalse(lc.check_clock(recent, self.now).problem)
        stale = [self.run_("listener-check · clock 2026-12-14T13:34Z", 56)]
        result = lc.check_clock(stale, self.now)
        self.assertIn("started nothing since", result.problem)
        self.assertIn("CLOCK_GITHUB_TOKEN", result.problem)


class StaleRunListTests(unittest.TestCase):
    """2026-12-30: GitHub intermittently served a day-old list of runs."""

    now = datetime(2026, 12, 30, 17, 58, tzinfo=timezone.utc)

    def run_at(self, stamp):
        return {"display_title": "mailing-list · clock x", "created_at": stamp}

    def check(self, *answers, slot=""):
        answers, self.params = list(answers), []

        def get(url, **kwargs):
            self.params.append(kwargs["params"])
            return Resp(200, payload={"workflow_runs": answers.pop(0) if len(answers) > 1 else answers[0]})

        return lc.clock_result("o/r", "t", self.now, slot=slot, get=get)

    OLD = "2026-12-29T12:09:37Z"

    def test_a_run_the_clock_started_is_its_own_proof(self):
        self.assertFalse(self.check([self.run_at(self.OLD)], slot="2026-12-30T17:49Z").problem)
        self.assertEqual(self.params, [])

    def test_a_rerun_with_an_old_or_odd_slot_proves_nothing(self):
        for slot in ("2026-12-29T12:04Z", "nonsense", ""):
            with self.subTest(slot=slot):
                self.assertTrue(self.check([self.run_at(self.OLD)], slot=slot).problem)

    def test_an_old_list_is_asked_for_again_by_date(self):
        old, fresh = [self.run_at(self.OLD)], [self.run_at("2026-12-30T17:54:38Z")]
        self.assertFalse(self.check(old, old, fresh).problem)
        self.assertNotIn("created", self.params[0])
        self.assertEqual(self.params[1]["created"], ">=2026-12-30T17:13:00Z")

    def test_a_clock_that_really_stopped_still_fails(self):
        result = self.check([self.run_at(self.OLD)], [])
        self.assertIn("Tue 29 Dec 12:09", result.problem)
        self.assertEqual(len(self.params), 1 + len(lc.CLOCK_RECHECKS))

    def test_the_workflow_passes_the_slot_in(self):
        text = (lc.ROOT / ".github/workflows/listener-check.yml").read_text(encoding="utf-8")
        self.assertIn("CLOCK_SLOT: ${{ inputs.slot }}", text)


class TokenTests(unittest.TestCase):
    now = datetime(2026, 12, 14, tzinfo=UTC)

    def test_only_clock_runs_carry_an_expiry(self):
        self.assertIsNone(lc.check_token("", self.now))

    def test_far_off_passes_close_fails(self):
        self.assertFalse(lc.check_token("2027-12-13 00:00:00 UTC", self.now).problem)
        self.assertFalse(lc.check_token("2027-12-13 00:00:00 -0800", self.now).problem)
        soon = lc.check_token("2026-12-20 00:00:00 UTC", self.now)
        self.assertIn("expires 20 Dec 2026", soon.problem)
        self.assertIn("(6 days)", soon.problem)

    def test_an_unreadable_expiry_is_said_not_alarmed(self):
        result = lc.check_token("next tuesday", self.now)
        self.assertFalse(result.problem)


class EndToEndTests(unittest.TestCase):
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.episodes = Path(tmp.name)
        fri = datetime(2026, 12, 11, 11, 20, tzinfo=UTC)
        for ep in (episode(108, fri - timedelta(days=4)), episode(109, fri, 4321)):
            (self.episodes / f"{ep['episode_number']}.json").write_text(json.dumps(ep))
        self.feed = feed_of(*(json.loads(p.read_text()) for p in self.episodes.glob("*.json")))
        self.clock_runs = [{"display_title": "mailing-list · clock 2026-12-11T11:54Z",
                            "created_at": "2026-12-11T11:54:02Z"}]
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url == FEED_URL:
            return Resp(200, content=self.feed)
        if url.startswith(AUDIO_BASE):
            return audio_ok(4321)
        if url == "https://api.github.com/repos/o/r/actions/runs":
            if self.clock_runs is None:
                return Resp(503)
            return Resp(200, payload={"workflow_runs": self.clock_runs})
        return Resp(404)

    def run_checks(self, **overrides):
        args = dict(now=self.now, feed_url=FEED_URL, repo="o/r", token="t", token_expires="",
                    episodes_dir=self.episodes, get=self.get)
        args.update(overrides)
        return {r.name: r for r in lc.run_checks(**args)}

    def test_a_healthy_pipeline_passes_every_check(self):
        results = self.run_checks(token_expires="2027-12-13 00:00:00 UTC")
        self.assertEqual(sorted(results), ["audio", "cadence", "clock", "feed", "token"])
        self.assertEqual([r.problem for r in results.values() if r.problem], [])
        github = [kw for url, kw in self.calls if "api.github.com" in url][0]
        self.assertEqual(github["params"]["event"], "workflow_dispatch")
        self.assertEqual(github["headers"]["Authorization"], "Bearer t")

    def test_a_feed_that_will_not_load_is_a_problem(self):
        self.feed = b"<html>404</html"
        results = self.run_checks()
        self.assertIn("did not load", results["feed"].problem)
        self.assertNotIn("audio", results)

    def test_github_being_unreachable_is_not_a_listener_problem(self):
        self.clock_runs = None  # GitHub answers 503
        results = self.run_checks()
        self.assertFalse(results["clock"].problem)
        self.assertIn("could not ask GitHub", results["clock"].detail)

    def test_main_fails_with_the_problems_last(self):
        results = [lc.Result("feed", detail="fine"), lc.Result("audio", problem="HTTP 429")]
        out = io.StringIO()
        with mock.patch.object(lc, "run_checks", return_value=results), \
                mock.patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": ""}), redirect_stdout(out):
            self.assertEqual(lc.main(), 1)
        self.assertTrue(out.getvalue().rstrip().endswith("::error title=listener check: audio::HTTP 429"))


if __name__ == "__main__":
    unittest.main()
