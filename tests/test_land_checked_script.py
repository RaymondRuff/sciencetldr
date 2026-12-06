"""The gate that lets a routine's fact-checked script onto main.

2026-12-06 is the case these tests are built around: the writer drafted
Issue 165's script, the checker fact-checked it and set `checked: true`, and
then the harness refused the checker's push to `main`, so the episode did not
drop. Everything the gate needs was already on the branch.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import land_checked_script as lcs  # noqa: E402


SCRIPT_165 = "generated/routine/issue-165.script.json"
RENDER_165 = "generated/routine/issue-165.script.md"


class FakeGit:
    """A git that answers only the three questions the gate asks."""

    def __init__(self, *, changed, blobs=None, base="aaa1111", shared_history=True):
        self.changed = list(changed)
        self.blobs = dict(blobs or {})
        self.base = base
        self.shared_history = shared_history
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> str:
        self.calls.append(list(args))
        if args[0] == "merge-base":
            return f"{self.base}\n" if self.shared_history else "\n"
        if args[0] == "diff":
            expected = f"{self.base}..{args[-1].split('..')[-1]}"
            assert args[-1].startswith(self.base), (
                f"diff must start from the merge base, got {args[-1]!r} "
                f"(expected to start {self.base!r}; {expected})"
            )
            return "\n".join(self.changed) + "\n"
        if args[0] == "show":
            ref = args[1]
            if ref not in self.blobs:
                raise lcs.Refused(f"git show {ref}: path does not exist")
            return self.blobs[ref]
        raise AssertionError(f"unexpected git call: {args}")


def script_json(issue=165, checked=True, **extra):
    body = {"issue": issue, "writer": "routine", "checked": checked, "turns": []}
    body.update(extra)
    return json.dumps(body)


class BranchNameTests(unittest.TestCase):
    def test_a_routine_branch_names_its_issue(self):
        self.assertEqual(lcs.issue_number("claude/routine-issue-165"), 165)
        self.assertEqual(lcs.issue_number("claude/routine-issue-7"), 7)

    def test_another_branch_is_refused_rather_than_guessed_at(self):
        for name in (
            "claude/land-issue-165-1796570147",
            "claude/routine-issue-",
            "claude/routine-issue-165-retry",
            "main",
            "claude/cool-carson-EVfrp",
        ):
            with self.subTest(branch=name):
                with self.assertRaises(lcs.Refused):
                    lcs.issue_number(name)

    def test_only_the_two_script_files_are_landable(self):
        self.assertEqual(
            lcs.landable_paths(165),
            (SCRIPT_165, RENDER_165),
        )


class DecisionTests(unittest.TestCase):
    def test_the_checkers_finished_script_lands(self):
        git = FakeGit(
            changed=[SCRIPT_165, RENDER_165],
            blobs={f"claude/routine-issue-165:{SCRIPT_165}": script_json()},
        )
        land, reason = lcs.decide("claude/routine-issue-165", run=git)
        self.assertTrue(land)
        self.assertIn("fact-checked", reason)

    def test_the_writers_own_push_waits_quietly(self):
        git = FakeGit(
            changed=[SCRIPT_165, RENDER_165],
            blobs={
                f"claude/routine-issue-165:{SCRIPT_165}": script_json(checked=False)
            },
        )
        land, reason = lcs.decide("claude/routine-issue-165", run=git)
        self.assertFalse(land)
        self.assertIn("not fact-checked yet", reason)

    def test_a_held_back_script_is_not_an_error(self):
        """The checker's own verdict that a script should not be published."""
        git = FakeGit(
            changed=[SCRIPT_165],
            blobs={
                f"claude/routine-issue-165:{SCRIPT_165}": script_json(checked=False)
            },
        )
        land, _ = lcs.decide("claude/routine-issue-165", run=git)
        self.assertFalse(land)

    def test_a_missing_checked_field_waits_rather_than_lands(self):
        body = json.dumps({"issue": 165, "turns": []})
        git = FakeGit(
            changed=[SCRIPT_165],
            blobs={f"claude/routine-issue-165:{SCRIPT_165}": body},
        )
        land, reason = lcs.decide("claude/routine-issue-165", run=git)
        self.assertFalse(land)
        self.assertIn("None", reason)

    def test_a_truthy_non_true_checked_value_does_not_count(self):
        for value in ("true", 1, "yes"):
            with self.subTest(checked=value):
                git = FakeGit(
                    changed=[SCRIPT_165],
                    blobs={
                        f"claude/routine-issue-165:{SCRIPT_165}": json.dumps(
                            {"issue": 165, "checked": value}
                        )
                    },
                )
                land, _ = lcs.decide("claude/routine-issue-165", run=git)
                self.assertFalse(land)

    def test_a_branch_touching_anything_else_lands_nothing(self):
        git = FakeGit(
            changed=[SCRIPT_165, ".claude/settings.json"],
            blobs={f"claude/routine-issue-165:{SCRIPT_165}": script_json()},
        )
        with self.assertRaises(lcs.Refused) as caught:
            lcs.decide("claude/routine-issue-165", run=git)
        self.assertIn(".claude/settings.json", str(caught.exception))

    def test_another_issues_script_on_this_branch_is_refused(self):
        git = FakeGit(
            changed=[SCRIPT_165],
            blobs={f"claude/routine-issue-165:{SCRIPT_165}": script_json(issue=164)},
        )
        with self.assertRaises(lcs.Refused) as caught:
            lcs.decide("claude/routine-issue-165", run=git)
        self.assertIn("164", str(caught.exception))

    def test_a_render_without_its_script_waits(self):
        git = FakeGit(changed=[RENDER_165])
        land, reason = lcs.decide("claude/routine-issue-165", run=git)
        self.assertFalse(land)
        self.assertIn(SCRIPT_165, reason)

    def test_a_branch_that_changes_nothing_waits(self):
        git = FakeGit(changed=[])
        land, reason = lcs.decide("claude/routine-issue-165", run=git)
        self.assertFalse(land)
        self.assertIn("nothing", reason)

    def test_unparseable_json_is_refused_not_landed(self):
        git = FakeGit(
            changed=[SCRIPT_165],
            blobs={f"claude/routine-issue-165:{SCRIPT_165}": "{not json"},
        )
        with self.assertRaises(lcs.Refused):
            lcs.decide("claude/routine-issue-165", run=git)

    def test_a_json_list_is_refused(self):
        git = FakeGit(
            changed=[SCRIPT_165],
            blobs={f"claude/routine-issue-165:{SCRIPT_165}": "[]"},
        )
        with self.assertRaises(lcs.Refused):
            lcs.decide("claude/routine-issue-165", run=git)

    def test_unrelated_histories_are_refused(self):
        git = FakeGit(changed=[SCRIPT_165], shared_history=False)
        with self.assertRaises(lcs.Refused) as caught:
            lcs.decide("claude/routine-issue-165", run=git)
        self.assertIn("no history", str(caught.exception))

    def test_commits_that_landed_on_main_meanwhile_are_not_read_as_the_routines(self):
        """The diff is taken from the merge base, so main moving on is invisible.

        On 2026-12-06 main gained a digest commit and two publish commits while
        Issue 165's script sat on its branch. Diffing against origin/main itself
        would have shown those as files the branch 'touches' and refused it.
        """
        git = FakeGit(
            changed=[SCRIPT_165, RENDER_165],
            base="d9c71b8",
            blobs={f"claude/routine-issue-165:{SCRIPT_165}": script_json()},
        )
        land, _ = lcs.decide("claude/routine-issue-165", run=git)
        self.assertTrue(land)
        self.assertEqual(git.calls[0], ["merge-base", "origin/main", "claude/routine-issue-165"])


class OutputTests(unittest.TestCase):
    def test_the_workflow_is_told_the_issue_and_both_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "github_output")
            lcs.emit({"land": "true", "issue": "165", "files": "a b"}, path=out)
            written = Path(out).read_text(encoding="utf-8")
        self.assertIn("land=true\n", written)
        self.assertIn("issue=165\n", written)
        self.assertIn("files=a b\n", written)

    def test_emitting_without_a_destination_is_harmless(self):
        saved = os.environ.pop("GITHUB_OUTPUT", None)
        try:
            lcs.emit({"land": "false"})
        finally:
            if saved is not None:
                os.environ["GITHUB_OUTPUT"] = saved


if __name__ == "__main__":
    unittest.main()
