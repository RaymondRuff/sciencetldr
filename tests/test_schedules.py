"""Workflow schedules: the things YAML will happily let you get wrong.

Nothing here runs a workflow. These are the cheap invariants that have already
cost real time: a cron renamed without the expression that tests for it, two
jobs writing the same files at once, and the mailbox polls' minutes.

Since 2026-12 the slots themselves live in the Cloudflare clock's schedule
(cloudflare/clock/schedule.json), and a workflow's own crons are backstops.
`slots()` reads the first, `crons()` the second.

Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import schedule_health  # noqa: E402
import select_friday_paper as friday  # noqa: E402

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
CLOCK = Path(__file__).resolve().parent.parent / "cloudflare" / "clock" / "schedule.json"
CRON_RE = re.compile(r"^\s*-\s*cron:\s*[\'\"](?P<cron>[^\'\"]+)[\'\"]", re.MULTILINE)


def crons(name: str) -> list[str]:
    """GitHub's crons for a workflow: the backstops."""
    return CRON_RE.findall((WORKFLOWS / name).read_text(encoding="utf-8"))


def clock_jobs(name: str) -> list[dict]:
    return [job for job in json.loads(CLOCK.read_text(encoding="utf-8"))["jobs"]
            if job["workflow"] == name]


def slots(name: str) -> list[str]:
    """The clock's crons for a workflow: the schedule itself."""
    return [job["cron"] for job in clock_jobs(name)]


def minutes(cron: str) -> list[int]:
    """The minutes a 5-field cron fires on: lists, ranges and steps.

    `int()` over the whole field raised ValueError on a perfectly ordinary
    `5-10`, which reads as a broken test rather than as the schedule it is.
    """
    fires: set[int] = set()
    for part in cron.split()[0].split(","):
        spec, _, step_text = part.partition("/")
        step = int(step_text) if step_text else 1
        if spec == "*":
            low, high = 0, 59
        elif "-" in spec:
            low_text, _, high_text = spec.partition("-")
            low, high = int(low_text), int(high_text)
        else:
            low = high = int(spec)
        fires.update(range(low, high + 1, step))
    return sorted(fires)


def schedule_comparisons(workflow: str) -> list[str]:
    """Cron strings a workflow compares `github.event.schedule` against.

    These decide behaviour — which scheduled run is the publish slot — so each
    one has to name a cron the workflow really declares.
    """
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    return re.findall(r"github\.event\.schedule == \'([^\']+)\'", text)


def sub_daily(cron: str) -> bool:
    """Whether this cron fires more than once a day.

    Counted over a week with schedule_health's cron arithmetic rather than
    guessed from the fields: a hand-rolled version read `0 9-17 * * *` — nine
    times a day — as daily.
    """
    start = datetime(2026, 11, 16, tzinfo=timezone.utc)  # a Monday
    return schedule_health.expected(cron, start, start + timedelta(days=7)) > 7


class MinuteParsingTests(unittest.TestCase):
    """The helper everything below is built on."""

    def test_a_list_of_minutes(self):
        self.assertEqual(minutes("9,24,39,54 * * * *"), [9, 24, 39, 54])

    def test_a_step_and_every_minute(self):
        self.assertEqual(minutes("*/30 * * * *"), [0, 30])
        self.assertEqual(len(minutes("* * * * *")), 60)

    def test_a_range_is_a_schedule_not_an_error(self):
        self.assertEqual(minutes("5-8 * * * *"), [5, 6, 7, 8])
        self.assertEqual(minutes("5-20/5 * * * *"), [5, 10, 15, 20])
        self.assertEqual(minutes("7,10-12 * * * *"), [7, 10, 11, 12])


class CongestedMinuteTests(unittest.TestCase):
    """The mailbox poll stays off :00 and :30 — a preference, not a cure.

    On 2026-11-13 the poll's `*/30` cron ran six times instead of forty-eight
    and somebody who subscribed in the evening heard nothing for hours, so
    every cron in the repository moved off the top and bottom of the hour. The
    data since says that was not the cause: scheduled runs here have been
    delivered four to seven times a day for eighteen days, before and after
    the change. The polls keep the odd minutes anyway, because they are the
    schedules somebody is actually waiting on and it costs nothing — but this
    is no longer asserted over every workflow, where it would only block a
    legitimate cron in the name of a theory that did not hold.
    """

    def test_the_mailbox_poll_does_not_fire_on_the_hour_or_the_half_hour(self):
        for cron in crons("mailing-list.yml"):
            with self.subTest(cron=cron):
                fires = minutes(cron)
                self.assertNotIn(0, fires, "fires on the hour")
                self.assertNotIn(30, fires, "fires on the half hour")


class CrowdingTests(unittest.TestCase):
    """The workflow that owns the publish slot asks for three ticks a day.

    Measured over eighteen days, generate-episode was delivered 102 of the 918
    ticks its crons asked for — about five a day, at times matching none of its
    three sweeps — while a neighbouring workflow's single weekly cron was
    delivered every time. GitHub appears to hand a workflow roughly five
    scheduled runs a day however many it asks for, so a half-hourly cron
    sharing a workflow with the daily sweeps spends the budget the sweeps need.

    This pins the experiment: re-adding a sub-daily cron here would quietly put
    the publish slot and the PDF windows back in the lottery. A poll belongs in
    a workflow of its own, where the thing it starves is only itself.
    """

    def test_the_sub_daily_test_recognises_a_busy_cron(self):
        # The guard below is only as good as this.
        self.assertTrue(sub_daily("13,43 * * * *"))
        self.assertTrue(sub_daily("*/30 * * * *"))
        self.assertTrue(sub_daily("0 9-17 * * *"))
        self.assertTrue(sub_daily("0 */4 * * *"))
        self.assertFalse(sub_daily("11 14 * * *"))
        self.assertFalse(sub_daily("8 11 * * 4"))
        self.assertFalse(sub_daily("23 9 * * 1"))

    def test_generate_episode_has_only_daily_schedules(self):
        for cron in crons("generate-episode.yml") + slots("generate-episode.yml"):
            with self.subTest(cron=cron):
                self.assertFalse(
                    sub_daily(cron),
                    f"{cron} fires more than once a day in the workflow that owns "
                    "the publish slot; give it its own workflow",
                )

    def test_the_clock_publishes_at_1411_and_at_no_other_slot(self):
        publishing = [job["cron"] for job in clock_jobs("generate-episode.yml")
                      if job.get("inputs", {}).get("publish") == "true"]
        self.assertEqual(publishing, ["11 14 * * *"])


class ScheduleComparisonTests(unittest.TestCase):
    """A slot's behaviour travels as an input, never as `github.event.schedule`.

    The publish slot used to be `github.event.schedule == '11 14 * * *'`. The
    clock's runs are dispatches, which carry no cron, so a comparison like that
    would quietly stop being true the day the clock took over; and GitHub's
    crons are only backstops now, so the behaviour must not hang on them.
    """

    def test_no_workflow_decides_anything_by_which_cron_fired(self):
        for path in sorted(WORKFLOWS.glob("*.yml")):
            with self.subTest(workflow=path.name):
                self.assertEqual(schedule_comparisons(path.name), [])

    def test_the_publish_slot_is_the_publish_input(self):
        text = (WORKFLOWS / "generate-episode.yml").read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if l.strip().startswith("PUBLISH_SLOT:"))
        self.assertIn("inputs.publish", line)
        self.assertNotIn("schedule", line)


class MailingListWorkflowTests(unittest.TestCase):
    """Its two jobs write the same two files from two clones.

    On a workflow_dispatch they both ran at once — observed starting a second
    apart — and git stopped the lost update by rejecting the second push,
    which turns clicking "Run workflow" into a failed run and an alert Issue.
    """

    def setUp(self) -> None:
        self.text = (WORKFLOWS / "mailing-list.yml").read_text(encoding="utf-8")

    def test_a_dispatch_queues_behind_a_run_already_going(self):
        self.assertRegex(self.text, r"(?m)^concurrency:\n  group: mailing-list$")
        self.assertIn("cancel-in-progress: false", self.text)

    def test_the_sync_job_waits_for_the_poll(self):
        self.assertIn("\n  sync:\n", self.text)
        self.assertIn("needs: poll", self.text.split("\n  sync:\n", 1)[1])


if __name__ == "__main__":
    unittest.main()


# --------------------------------------------------------------------------- #
# The Friday pick's window
#
# A pick becomes a Friday episode only if it is staged between Thursday 08:00
# and Friday 08:00 UTC, because the writer routine chooses at 08:00 and takes
# the oldest staged Issue. On 2026-12-04 the one Thursday tick was delivered
# 20h11 late, at 07:19 on the Friday, with thirty-six minutes of that window
# left. These are the invariants that keep the margin from vanishing again.
# --------------------------------------------------------------------------- #

WINDOW_OPENS = friday.THURSDAY * 1440 + friday.WRITER_HOUR_UTC * 60
WINDOW_CLOSES = WINDOW_OPENS + 1440


def tick_offset(cron: str) -> int:
    """Minutes from Monday 00:00 UTC at which a single-valued cron fires.

    cron counts days from Sunday, datetime.weekday() from Monday, and the
    two are only ever one apart where it does not matter. Convert.
    """
    minute, hour, _, _, weekday = cron.split()
    return (int(weekday) + 6) % 7 * 1440 + int(hour) * 60 + int(minute)


class FridayWindowTests(unittest.TestCase):
    def setUp(self):
        self.ticks = sorted(tick_offset(c) for c in slots("friday-podcast.yml"))

    def test_every_tick_lands_inside_the_window(self):
        self.assertTrue(self.ticks, "the Friday pick has no schedule at all")
        # The backstops too: a GitHub tick outside the window picks for the
        # wrong day whether or not the clock is up.
        for cron in slots("friday-podcast.yml") + crons("friday-podcast.yml"):
            offset = tick_offset(cron)
            self.assertGreaterEqual(
                offset, WINDOW_OPENS,
                f"{cron} fires before the Thursday writer, so it would drop a day early",
            )
            self.assertLess(
                offset, WINDOW_CLOSES,
                f"{cron} fires after the Friday writer, so it would drop a day late",
            )

    def test_the_ticks_are_hours_apart_not_minutes(self):
        # Lateness moves a workflow's whole schedule together, so ticks close
        # together are one coin tossed repeatedly.
        gaps = [b - a for a, b in zip(self.ticks, self.ticks[1:])]
        self.assertTrue(gaps, "one tick is not a schedule, it is a coin toss")
        self.assertGreaterEqual(min(gaps), 120, "these ticks will all be late together")

    def test_there_is_a_tick_early_in_the_window_and_one_late_in_it(self):
        # The early ones carry a day of lateness; the late ones cover the weeks
        # the early ones are dropped entirely.
        span = WINDOW_CLOSES - WINDOW_OPENS
        self.assertLess(
            self.ticks[0] - WINDOW_OPENS, span // 4,
            "nothing fires early in the window, so a late delivery has no margin",
        )
        self.assertGreater(
            self.ticks[-1] - WINDOW_OPENS, span * 3 // 4,
            "nothing fires late in the window, so a dropped early tick loses the week",
        )


class PickGateTests(unittest.TestCase):
    """Which of the six ticks actually picks."""

    THURSDAY = datetime(2026, 12, 3, tzinfo=timezone.utc)
    FRIDAY = datetime(2026, 12, 4, tzinfo=timezone.utc)

    def reason(self, now, latest=None):
        opens, closes, friday_date = friday.pick_window(now)
        return friday.why_not_picking(now, opens, closes, friday_date, latest)

    def test_the_window_is_the_day_between_two_writers(self):
        opens, closes, friday_date = friday.pick_window(
            self.THURSDAY.replace(hour=12)
        )
        self.assertEqual(opens, self.THURSDAY.replace(hour=friday.WRITER_HOUR_UTC))
        self.assertEqual(closes, self.FRIDAY.replace(hour=friday.WRITER_HOUR_UTC))
        self.assertEqual(friday_date, self.FRIDAY.date())

    def test_the_first_tick_inside_the_window_picks(self):
        self.assertIsNone(self.reason(self.THURSDAY.replace(hour=8, minute=38)))

    def test_a_later_tick_finds_the_pick_made_and_stops(self):
        made = self.THURSDAY.replace(hour=8, minute=40)
        reason = self.reason(self.THURSDAY.replace(hour=20, minute=53), latest=made)
        self.assertIn("already picked", reason)

    def test_a_tick_before_the_thursday_writer_would_drop_a_day_early(self):
        reason = self.reason(self.THURSDAY.replace(hour=7))
        self.assertIn("Thursday", reason)

    def test_a_tick_after_the_friday_writer_would_drop_a_day_late(self):
        reason = self.reason(self.FRIDAY.replace(hour=9))
        self.assertIn("Saturday", reason)

    def test_last_week_s_pick_does_not_stop_this_week_s(self):
        self.assertIsNone(
            self.reason(
                self.THURSDAY.replace(hour=9),
                latest=self.THURSDAY - timedelta(days=7) + timedelta(hours=9),
            )
        )

    def test_the_run_of_2026_12_04_was_inside_the_window_after_all(self):
        # Twenty hours late and it still had thirty-six minutes to spare. The
        # lateness is not what cost that Friday its episode — the margin is
        # what this gate and the six ticks are protecting.
        late = self.FRIDAY.replace(hour=7, minute=19)
        self.assertIsNone(self.reason(late))
        _, closes, _ = friday.pick_window(late)
        self.assertEqual((closes - late), timedelta(minutes=41))

