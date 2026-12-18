"""A broken workflow notifies once, and its recovery once more.

Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import pipeline_alert as pa  # noqa: E402


class DecideTests(unittest.TestCase):
    def test_a_first_failure_opens_an_alert(self):
        self.assertEqual(pa.decide("failure", None), pa.OPEN)
        self.assertEqual(pa.decide("timed_out", None), pa.OPEN)

    def test_a_repeat_failure_only_updates_it(self):
        self.assertEqual(pa.decide("failure", {"number": 5}), pa.UPDATE)

    def test_success_closes_an_open_alert_and_is_otherwise_silent(self):
        self.assertEqual(pa.decide("success", {"number": 5}), pa.CLOSE)
        self.assertEqual(pa.decide("success", None), pa.NOTHING)

    def test_cancelled_and_skipped_runs_say_nothing(self):
        for conclusion in ("cancelled", "skipped", "neutral"):
            self.assertEqual(pa.decide(conclusion, {"number": 5}), pa.NOTHING)
            self.assertEqual(pa.decide(conclusion, None), pa.NOTHING)


class RunTests(unittest.TestCase):
    FULL_SWEEP = (
        {"name": "Set up job", "conclusion": "success"},
        {"name": "Checkout", "conclusion": "success"},
        {"name": "Generate episode draft(s)", "conclusion": "success"},
        {"name": "Post Checkout", "conclusion": "success"},
        {"name": "Complete job", "conclusion": "success"},
    )

    def run_alert(self, conclusion, open_alerts, steps=FULL_SWEEP, workflow="publish"):
        calls = []

        def fake_gh(*args):
            calls.append(args)
            if args[:2] == ("issue", "list"):
                return json.dumps(open_alerts)
            if args[:2] == ("run", "view") and "--json" in args:
                return json.dumps({"jobs": [{"steps": list(steps)}]})
            if args[:2] == ("run", "view"):
                return "generate\tstep\t2026-11-04T14:00:00Z boom\n"
            return "https://github.com/x/y/issues/9\n"

        env = {
            "WORKFLOW": workflow, "CONCLUSION": conclusion, "RUN_URL": "https://run",
            "RUN_ID": "42", "EVENT": "push", "OWNER": "RaymondRuff",
        }
        with mock.patch.dict(os.environ, env), \
             mock.patch.object(pa, "gh", fake_gh), \
             mock.patch.object(pa.subprocess, "run"):
            pa.main()
        return calls

    def test_open_assigns_the_owner_and_carries_the_log(self):
        calls = self.run_alert("failure", [])
        create = next(c for c in calls if c[:2] == ("issue", "create"))
        self.assertIn("Pipeline failing: publish", create)
        self.assertIn("RaymondRuff", create)
        body = create[create.index("--body") + 1]
        self.assertIn("boom", body)
        self.assertIn("**Failed runs:** 1", body)

    def test_update_counts_and_keeps_the_first_failure(self):
        existing = {
            "number": 9, "title": "Pipeline failing: publish",
            "body": "**First failed:** 2026-11-01 14:00 UTC\n**Failed runs:** 2\n",
        }
        calls = self.run_alert("failure", [existing])
        edit = next(c for c in calls if c[:2] == ("issue", "edit"))
        body = edit[edit.index("--body") + 1]
        self.assertIn("**Failed runs:** 3", body)
        self.assertIn("**First failed:** 2026-11-01 14:00 UTC", body)
        self.assertFalse(any(c[:2] in {("issue", "create"), ("issue", "comment")} for c in calls))

    def test_an_alert_for_another_workflow_is_left_alone(self):
        other = {"number": 3, "title": "Pipeline failing: generate-episode", "body": ""}
        calls = self.run_alert("success", [other])
        self.assertFalse(any(c[:2] == ("issue", "close") for c in calls))

    def test_a_poll_that_skipped_its_work_is_not_a_recovery(self):
        # The mailbox poll succeeds without running the sweep that failed.
        poll = (
            {"name": "Set up job", "conclusion": "success"},
            {"name": "Check mailbox for emailed PDFs", "conclusion": "success"},
            {"name": "Install ffmpeg", "conclusion": "skipped"},
            {"name": "Generate episode draft(s)", "conclusion": "skipped"},
            {"name": "Complete job", "conclusion": "success"},
        )
        existing = {"number": 9, "title": "Pipeline failing: publish", "body": ""}
        calls = self.run_alert("success", [existing], steps=poll)
        self.assertFalse(any(c[:2] in {("issue", "close"), ("issue", "comment")} for c in calls))

    def test_a_sweep_that_needed_no_ffmpeg_still_counts_as_recovery(self):
        # Skipping that install is now normal: audio only comes from a checked
        # script. The old "nothing skipped" rule would have kept #116 open.
        sweep = (
            {"name": "Set up job", "conclusion": "success"},
            {"name": "Check mailbox for emailed PDFs", "conclusion": "success"},
            {"name": "Decide whether this run makes audio", "conclusion": "success"},
            {"name": "Install ffmpeg", "conclusion": "skipped"},
            {"name": "Generate episode draft(s)", "conclusion": "success"},
            {"name": "Post Checkout", "conclusion": "success"},
            {"name": "Complete job", "conclusion": "success"},
        )
        existing = {"number": 9, "title": "Pipeline failing: publish", "body": ""}
        calls = self.run_alert("success", [existing], steps=sweep)
        self.assertIn(("issue", "close", "9"), calls)

    def test_the_runners_own_steps_are_ignored(self):
        self.assertEqual(
            [s["name"] for s in pa.substantive(list(self.FULL_SWEEP))],
            ["Checkout", "Generate episode draft(s)"],
        )

    def test_recovery_comments_and_closes(self):
        existing = {"number": 9, "title": "Pipeline failing: publish", "body": ""}
        calls = self.run_alert("success", [existing])
        self.assertIn(("issue", "close", "9"), calls)

    # A clock-started run is titled for its slot. Keyed on that title, every
    # failed slot opened a new Issue and no success could close one.
    def test_a_second_failed_clock_slot_updates_the_same_alert(self):
        existing = {"number": 9, "title": "Pipeline failing: publish",
                    "body": "**Failed runs:** 1\n**First failure:** earlier"}
        calls = self.run_alert("failure", [existing],
                               workflow="publish · clock 2026-12-15T11:24Z")
        self.assertEqual([c[:2] for c in calls if c[0] == "issue"],
                         [("issue", "list"), ("issue", "edit")])

    def test_a_clock_slot_that_succeeds_closes_the_alert(self):
        existing = {"number": 9, "title": "Pipeline failing: publish", "body": ""}
        calls = self.run_alert("success", [existing],
                               workflow="publish · clock 2026-12-15T11:39Z")
        self.assertIn(("issue", "close", "9"), calls)

    def test_a_new_alert_is_titled_for_the_workflow_not_the_slot(self):
        calls = self.run_alert("failure", [], workflow="publish · clock 2026-12-15T11:24Z")
        create = next(c for c in calls if c[:2] == ("issue", "create"))
        self.assertEqual(create[create.index("--title") + 1], "Pipeline failing: publish")


class WorkflowNameTests(unittest.TestCase):
    def test_the_clock_suffix_comes_off(self):
        self.assertEqual(pa.workflow_name("mailing-list · clock 2026-12-15T11:24Z"), "mailing-list")
        self.assertEqual(pa.workflow_name("listener-check · clock 2026-12-15T11:19Z"),
                         "listener-check")

    def test_plain_names_are_untouched(self):
        for name in ("publish", "deploy-clock", "listener-check", "friday-podcast"):
            with self.subTest(name=name):
                self.assertEqual(pa.workflow_name(name), name)

    def test_the_watchmans_own_intro_is_found_for_a_clock_run(self):
        self.assertIn(pa.workflow_name("listener-check · clock 2026-12-15T11:19Z"), pa.INTROS)


class RetryTests(unittest.TestCase):
    """gh against GitHub's API, two hundred and fifty times a day."""

    def gh_with(self, *outcomes):
        results = [subprocess.CompletedProcess([], code, stdout="ok", stderr=err)
                   for code, err in outcomes]
        with mock.patch.object(pa.subprocess, "run", side_effect=results) as run, \
             mock.patch.object(pa.time, "sleep") as sleep:
            try:
                out = pa.gh("issue", "list")
            except RuntimeError as exc:
                out = exc
        return out, run.call_count, [c.args[0] for c in sleep.call_args_list]

    def test_the_500_that_started_this_is_retried(self):
        out, calls, waits = self.gh_with(
            (1, 'non-200 OK status code: 500 Internal Server Error body: ""'), (0, ""))
        self.assertEqual((out, calls, waits), ("ok", 2, [5]))

    def test_it_gives_up_after_three_attempts(self):
        out, calls, waits = self.gh_with(*[(1, "HTTP 502: Bad Gateway")] * 3)
        self.assertIsInstance(out, RuntimeError)
        self.assertEqual((calls, waits), (3, [5, 15]))

    def test_a_real_answer_is_not_retried(self):
        out, calls, waits = self.gh_with((1, "HTTP 404: Not Found"))
        self.assertIsInstance(out, RuntimeError)
        self.assertEqual((calls, waits), (1, []))


class OutcomeTests(unittest.TestCase):
    """What an error means depends on what the run being reported did."""

    def outcome(self, conclusion):
        def broken(*args):
            raise RuntimeError("gh issue list failed: 500 Internal Server Error")
        env = {"WORKFLOW": "mailing-list · clock 2026-12-15T11:24Z",
               "CONCLUSION": conclusion, "RUN_ID": "42"}
        with mock.patch.dict(os.environ, env), mock.patch.object(pa, "gh", broken):
            return pa.run()

    def test_after_a_success_it_is_a_warning_not_a_failed_job(self):
        self.assertEqual(self.outcome("success"), 0)

    def test_after_a_failure_the_job_still_fails_visibly(self):
        for conclusion in sorted(pa.FAILED):
            with self.subTest(conclusion=conclusion):
                out = self.outcome(conclusion)
                self.assertIsInstance(out, str)
                self.assertIn("could not record the failure", out)


class WiringTests(unittest.TestCase):
    WORKFLOW = Path(__file__).resolve().parent.parent / ".github/workflows/alert-on-failure.yml"

    def test_alerts_are_keyed_on_the_workflow_not_the_runs_title(self):
        text = self.WORKFLOW.read_text(encoding="utf-8")
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("workflow_run.name", code)
        self.assertIn("WORKFLOW: ${{ github.event.workflow.name }}", code)
        self.assertIn("group: alert-${{ github.event.workflow.name }}", code)


class CoverageTests(unittest.TestCase):
    """Every workflow either alerts on failure or is exempted here, with a reason.

    The alert Issue is the only failure email once GitHub's own per-run
    "Run failed" mail is switched off, so a workflow missing from the list
    would fail in silence. And workflow_run ignores a name that matches no
    workflow, so a typo in the list would too.
    """

    WORKFLOWS = Path(__file__).resolve().parent.parent / ".github/workflows"

    # Started by hand, so whoever started it is watching it.
    EXEMPT = {
        "add-paper": "run by hand from Actions; its result is on screen",
        "migrate-audio": "the one-off move to R2, run by hand",
        "alert-on-failure": "the alerter itself; watching it would loop",
    }

    def names(self) -> set[str]:
        found = set()
        for path in self.WORKFLOWS.glob("*.y*ml"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("name:"):
                    found.add(line.split(":", 1)[1].strip().strip("'\""))
                    break
        return found

    def watched(self) -> list[str]:
        text = (self.WORKFLOWS / "alert-on-failure.yml").read_text(encoding="utf-8")
        block = text.split("    workflows:\n", 1)[1].split("    types:", 1)[0]
        return [l.strip()[2:].strip() for l in block.splitlines() if l.strip().startswith("- ")]

    def test_every_workflow_alerts_or_is_exempt(self):
        silent = self.names() - set(self.watched()) - set(self.EXEMPT)
        self.assertEqual(silent, set(), "add these to alert-on-failure.yml, or exempt them here")

    def test_every_watched_name_is_a_real_workflow(self):
        self.assertEqual(set(self.watched()) - self.names(), set())

    def test_nothing_is_both_watched_and_exempt(self):
        self.assertEqual(set(self.watched()) & set(self.EXEMPT), set())

    def test_the_two_that_were_missing_are_watched(self):
        self.assertIn("land-checked-script", self.watched())
        self.assertIn("schedule-health", self.watched())

    def test_their_alerts_say_what_a_failure_means(self):
        for name in ("land-checked-script", "schedule-health"):
            with self.subTest(name=name):
                body = pa.render_body(workflow=name, run_url="u", event="push",
                                      count=1, first="f", log="")
                self.assertNotIn("Nothing downstream of it will run", body)


if __name__ == "__main__":
    unittest.main()
