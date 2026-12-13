"""The Cloudflare clock's schedule against the workflows it starts.

The clock lives in cloudflare/clock/ and is tested there with node (run by
test_clock_worker.py). What only Python can see from here is the other half of
each start: the workflow it dispatches has to accept it. A dispatch naming an
input the workflow does not declare is refused with a 422, and a workflow
without the clock's run-name is started again every minute of its catch-up
window, because the clock never finds the run it started.

Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import schedule_health  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
CLOCK_DIR = ROOT / "cloudflare" / "clock"
SCHEDULE = json.loads((CLOCK_DIR / "schedule.json").read_text(encoding="utf-8"))
CRON_RE = re.compile(r"^\s*-\s*cron:\s*['\"](?P<cron>[^'\"]+)['\"]", re.MULTILINE)
RUN_NAME = (
    "run-name: ${{ inputs.slot && format('{0} · clock {1}', github.workflow, "
    "inputs.slot) || '' }}"
)
# A report, not part of the pipeline: a week without it is not an outage.
NO_BACKSTOP = {"schedule-health.yml"}


def text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def dispatch_inputs(name: str) -> dict[str, str]:
    """The workflow_dispatch inputs a workflow declares, with their types."""
    lines = text(name).splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if re.match(r"^  workflow_dispatch:", l))
    except StopIteration:
        return {}
    found: dict[str, str] = {}
    current = None
    for line in lines[start + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent <= 2:
            break
        key = re.match(r"^      ([\w-]+):\s*$", line)
        if key:
            current = key.group(1)
            found[current] = "string"
            continue
        kind = re.match(r"^        type:\s*(\w+)", line)
        if kind and current:
            found[current] = kind.group(1)
    return found


def clock_workflows() -> list[str]:
    return sorted({job["workflow"] for job in SCHEDULE["jobs"]})


def week_minutes(cron: str) -> set[datetime]:
    start = datetime(2026, 12, 14, tzinfo=timezone.utc)  # a Monday
    minute = timedelta(minutes=1)
    return {
        start + i * minute
        for i in range(7 * 24 * 60)
        if schedule_health.expected(cron, start + i * minute, start + (i + 1) * minute)
    }


class DispatchTests(unittest.TestCase):
    def test_every_workflow_the_clock_starts_exists(self):
        for name in clock_workflows():
            with self.subTest(workflow=name):
                self.assertTrue((WORKFLOWS / name).exists())

    def test_every_input_the_clock_sends_is_declared(self):
        for job in SCHEDULE["jobs"]:
            declared = dispatch_inputs(job["workflow"])
            sent = {"slot": "x", **job.get("inputs", {})}
            if job.get("token_expiry"):
                sent["token_expires"] = "x"
            for key, value in sent.items():
                with self.subTest(workflow=job["workflow"], cron=job["cron"], input=key):
                    self.assertIn(key, declared, "GitHub refuses a dispatch with an undeclared input")
                    if declared[key] == "boolean":
                        self.assertIn(value, ("true", "false"))

    def test_the_parser_reads_a_real_declaration(self):
        # The test above is only as good as this.
        self.assertEqual(dispatch_inputs("generate-episode.yml"),
                         {"issue": "string", "publish": "boolean", "slot": "string"})

    def test_every_workflow_the_clock_starts_titles_the_run_with_its_slot(self):
        for name in clock_workflows():
            with self.subTest(workflow=name):
                self.assertIn(RUN_NAME, text(name))

    def test_the_clock_never_forces_the_friday_pick_or_syncs_the_list(self):
        for job in SCHEDULE["jobs"]:
            if job["workflow"] == "friday-podcast.yml":
                self.assertEqual(job["inputs"], {"force": "false"})
            if job["workflow"] == "mailing-list.yml":
                self.assertEqual(job["inputs"], {"sync": "false"})


class BackstopTests(unittest.TestCase):
    """GitHub's crons are backstops for the clock, and only that."""

    def test_nothing_is_left_on_github_alone(self):
        for path in sorted(WORKFLOWS.glob("*.yml")):
            if CRON_RE.search(path.read_text(encoding="utf-8")):
                with self.subTest(workflow=path.name):
                    self.assertIn(path.name, clock_workflows())

    def test_each_part_of_the_pipeline_keeps_a_backstop(self):
        for name in clock_workflows():
            if name in NO_BACKSTOP:
                continue
            with self.subTest(workflow=name):
                self.assertTrue(CRON_RE.findall(text(name)), "nothing runs this if the clock stops")

    def test_a_backstop_never_lands_on_a_clock_slot(self):
        # A punctual GitHub tick and the clock in the same minute would start
        # the same work twice at once. Off by minutes, the second finds it done.
        for name in clock_workflows():
            clock = set().union(*(week_minutes(job["cron"]) for job in SCHEDULE["jobs"]
                                  if job["workflow"] == name))
            for cron in CRON_RE.findall(text(name)):
                with self.subTest(workflow=name, backstop=cron):
                    self.assertFalse(week_minutes(cron) & clock)

    def test_failures_of_what_the_clock_starts_are_alerted(self):
        watched = text("alert-on-failure.yml").split("types:", 1)[0]
        for name in clock_workflows() + ["deploy-clock.yml"]:
            if name in NO_BACKSTOP:
                continue
            with self.subTest(workflow=name):
                self.assertIn(f"- {name.removesuffix('.yml')}\n", watched)


class DeployTests(unittest.TestCase):
    def test_one_trigger_every_minute_and_nothing_served(self):
        toml = (CLOCK_DIR / "wrangler.toml").read_text(encoding="utf-8")
        self.assertIn('crons = ["* * * * *"]', toml)
        self.assertIn("workers_dev = false", toml)
        self.assertNotIn("routes", toml)

    def test_wrangler_is_pinned_exactly_and_locked(self):
        package = json.loads((CLOCK_DIR / "package.json").read_text(encoding="utf-8"))
        version = package["devDependencies"]["wrangler"]
        self.assertRegex(version, r"^\d+\.\d+\.\d+$", "an exact version, not a range")
        lock = json.loads((CLOCK_DIR / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["packages"]["node_modules/wrangler"]["version"], version)

    def test_the_deploy_installs_from_the_lockfile(self):
        deploy = text("deploy-clock.yml")
        self.assertIn("npm ci", deploy)
        self.assertNotIn("npm install", deploy)
        self.assertNotIn("wrangler@", deploy)


if __name__ == "__main__":
    unittest.main()
