"""Decide whether a routine branch's checked script may land on main.

The checker routine cannot push to `main`. The harness refuses it, and on
2026-12-06 that cost a Friday episode: the script for Issue 165 was written,
fact-checked and left sitting on `claude/routine-issue-165` while the feed
stayed empty. `.claude/settings.json` has never granted that push, so every
episode before it landed on a per-call judgement that happened to go the
routine's way.

`promote-digest.yml` already solves the same problem for the weekly digest by
promoting the routine's own branch from Actions, which needs no grant at all:
the checker pushes its branch, which it is allowed to do, and GitHub Actions
does the rest. This module is the gate for the episode-script version of that
arrangement, and it asks a stronger question than the digest workflow does.
The digest workflow trusts the commit's author; this one reads the script and
refuses anything that is not `checked: true`, for the right Issue, with
nothing but its own two files touched.

Three outcomes, because a script that is not ready is not a failure:

- **land** — the checker has been through it and said so.
- **wait** (exit 0, quietly) — the writer's own push, or a script the checker
  deliberately held back with `checked` still false. Neither is an error and
  neither should wake anybody.
- **refuse** (exit 1, loudly) — the branch is not shaped like a routine's
  script at all. `alert-on-failure.yml` turns that into a notification,
  because it means something is wrong with the pipeline rather than with one
  paper.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from typing import Callable

BRANCH_RE = re.compile(r"^claude/routine-issue-(\d+)$")
SCRIPT_DIR = "generated/routine"
DEFAULT_BASE_REF = "origin/main"

Runner = Callable[[list[str]], str]


class Refused(Exception):
    """The branch is not shaped like a routine's checked script."""


def git(args: list[str]) -> str:
    """Run a git command, raising Refused with git's own complaint on failure."""
    try:
        done = subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip().splitlines()
        first = detail[0] if detail else f"exit {exc.returncode}"
        raise Refused(f"git {' '.join(args)}: {first}") from exc
    return done.stdout


def issue_number(branch: str) -> int:
    """The Issue a routine branch belongs to."""
    match = BRANCH_RE.match(branch)
    if match is None:
        raise Refused(f"{branch!r} is not a claude/routine-issue-<N> branch")
    return int(match.group(1))


def landable_paths(issue: int) -> tuple[str, str]:
    """The only two files a routine branch may change: the script and its render."""
    return (
        f"{SCRIPT_DIR}/issue-{issue}.script.json",
        f"{SCRIPT_DIR}/issue-{issue}.script.md",
    )


def changed_files(branch: str, base_ref: str, *, run: Runner) -> list[str]:
    """What the branch changes against the commit it last shared with base_ref.

    Compared against the merge base, not base_ref itself, so commits that
    landed on main after the writer branched are not mistaken for the
    routine's own work.
    """
    base = run(["merge-base", base_ref, branch]).strip()
    if not base:
        raise Refused(f"{branch} and {base_ref} share no history")
    listing = run(["diff", "--name-only", f"{base}..{branch}"])
    return [line.strip() for line in listing.splitlines() if line.strip()]


def decide(
    branch: str, *, base_ref: str = DEFAULT_BASE_REF, run: Runner = git
) -> tuple[bool, str]:
    """Return (land, reason). Raises Refused for a branch we should not have seen."""
    issue = issue_number(branch)
    script_path, render_path = landable_paths(issue)
    allowed = {script_path, render_path}

    changed = changed_files(branch, base_ref, run=run)
    if not changed:
        return False, f"{branch} changes nothing against {base_ref}"

    stray = sorted(set(changed) - allowed)
    if stray:
        raise Refused(
            f"{branch} touches {', '.join(stray)}, outside Issue {issue}'s own "
            f"script files; not landing anything"
        )
    if script_path not in changed:
        return False, f"{branch} does not change {script_path}"

    raw = run(["show", f"{branch}:{script_path}"])
    try:
        script = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise Refused(f"{script_path} on {branch} is not valid JSON: {exc}") from exc
    if not isinstance(script, dict):
        raise Refused(f"{script_path} on {branch} is not a JSON object")

    stated = script.get("issue")
    if stated != issue:
        raise Refused(
            f"{script_path} is for Issue {stated!r} but sits on {branch}; "
            f"refusing to land one Issue's script under another's number"
        )

    checked = script.get("checked")
    if checked is not True:
        return False, (
            f"Issue {issue}'s script is not fact-checked yet (checked={checked!r}); "
            f"leaving it on {branch}"
        )

    return True, f"Issue {issue}'s script is fact-checked and touches only its own files"


def emit(outputs: dict[str, str], path: str | None = None) -> None:
    """Hand the decision to the workflow through GITHUB_OUTPUT."""
    target = path or os.environ.get("GITHUB_OUTPUT")
    if not target:
        return
    with open(target, "a", encoding="utf-8") as handle:
        for key, value in outputs.items():
            handle.write(f"{key}={value}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gate a routine branch's script.")
    parser.add_argument("--branch", required=True, help="claude/routine-issue-<N>")
    parser.add_argument("--base-ref", default=DEFAULT_BASE_REF)
    args = parser.parse_args(argv)

    try:
        land, reason = decide(args.branch, base_ref=args.base_ref)
        issue = issue_number(args.branch)
    except Refused as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    print(f"::notice::{reason}")
    emit(
        {
            "land": "true" if land else "false",
            "issue": str(issue),
            "files": " ".join(landable_paths(issue)),
        }
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
