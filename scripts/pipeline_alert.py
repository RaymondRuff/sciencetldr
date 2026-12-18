"""Tell the owner when a pipeline workflow fails — once per breakage.

Run by .github/workflows/alert-on-failure.yml after every completed run of the
pipeline's workflows. A failure opens one Issue, assigned to the repository
owner so GitHub notifies them. Further failures of the same workflow only edit
that Issue's body, and an edit notifies nobody. The next success that really
ran — not a poll that skipped its work — closes it with a one-line comment. So
a workflow that breaks and stays broken costs one notification, and its
recovery one more.

Standard library and the `gh` CLI only, so the job needs no dependency install.

Since the Cloudflare clock, this runs after every clock-started run too — about
two hundred and fifty times a day, nearly all of them successes with nothing
to close. Two things follow. A run's own title is "mailing-list · clock
2026-12-15T11:24Z", unique to that run, so the alert is keyed on the workflow's
name with any clock suffix removed (`workflow_name`); keyed on the title, every
failed slot opened its own Issue and no success could ever close one. And at
that volume GitHub's API will sometimes answer 500, so `gh` retries what looks
transient, and an error while merely checking for an alert to close is a
warning, not a failed job — on 2026-12-15 one such 500 sent the owner a "run
failed" email about a run that had succeeded. A failure that cannot be
recorded still fails the job, so GitHub's own failure email remains the alarm
of last resort.

Environment (set by the workflow):
  WORKFLOW, CONCLUSION, RUN_URL, RUN_ID, EVENT, OWNER, GH_TOKEN, GH_REPO
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

ALERT_LABEL = "pipeline-alert"
FAILED = {"failure", "timed_out", "startup_failure"}
LOG_LINES = 40

OPEN, UPDATE, CLOSE, NOTHING = "open", "update", "close", "nothing"


# The clock's run-name suffix: "<workflow> · clock 2026-12-15T11:24Z".
CLOCK_SUFFIX = re.compile(r"\s+·\s+clock\s+\S+$")

# gh's stderr for an error worth one more try: a 5xx, or the connection
# dropping. A 4xx is a real answer and is not retried.
TRANSIENT = re.compile(
    r"\b50[0-4]\b|Internal Server Error|Bad Gateway|Service Unavailable|"
    r"Gateway Time-?out|timed out|connection reset|unexpected EOF",
    re.IGNORECASE,
)
RETRY_WAITS = (5, 15)  # seconds before the second and third attempts


def workflow_name(raw: str) -> str:
    """The workflow a run belongs to, whatever that run was titled."""
    return CLOCK_SUFFIX.sub("", raw.strip())


def title_for(workflow: str) -> str:
    return f"Pipeline failing: {workflow}"


def decide(conclusion: str, existing: dict | None) -> str:
    """What to do about one completed run, given the open alert for its workflow."""
    if conclusion in FAILED:
        return UPDATE if existing else OPEN
    if conclusion == "success" and existing:
        return CLOSE
    return NOTHING  # cancelled, skipped, or a success with nothing to close


def count_from(body: str) -> int:
    for line in body.splitlines():
        if line.startswith("**Failed runs:**"):
            digits = "".join(ch for ch in line if ch.isdigit())
            return int(digits) if digits else 1
    return 1


# What a failure means, for a workflow where it is not "the pipeline stopped".
INTROS = {
    "listener-check": (
        "The **listener check** found something a listener would notice, or that "
        "the Cloudflare clock has stopped. The end of the failed log says what."
    ),
    "land-checked-script": (
        "**land-checked-script** could not put a fact-checked script on main. "
        "Nothing is lost: the script is still on its `claude/routine-issue-<N>` "
        "branch, which the run's log names. But no audio is made for it "
        "until it lands. Once the cause is fixed, Actions → land-checked-script "
        "→ Run workflow with that branch lands it. A script the checker held "
        "back is not a failure and never opens this Issue."
    ),
    "schedule-health": (
        "**schedule-health** could not produce its weekly report on whether "
        "scheduled runs happen. Nothing in the pipeline depends on the report, "
        "so episodes are unaffected; the listener check is what notices a "
        "stopped clock."
    ),
}


def render_body(*, workflow: str, run_url: str, event: str, count: int, first: str, log: str) -> str:
    now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    tail = f"\n\n<details open><summary>End of the failed log</summary>\n\n```\n{log}\n```\n</details>" if log else ""
    intro = INTROS.get(
        workflow,
        f"The **{workflow}** workflow is failing. Nothing downstream of it will run "
        "until it is fixed.",
    )
    return (
        f"{intro}\n\n"
        f"**First failed:** {first}\n"
        f"**Latest failure:** {now}, [{event} run]({run_url})\n"
        f"**Failed runs:** {count}\n\n"
        "Later failures only update this Issue, so it notifies once. It closes by "
        "itself on the workflow's next successful run."
        f"{tail}\n"
    )


def gh(*args: str) -> str:
    """Run gh, retrying an error that looks transient.

    Writes are retried too: if a create did land before a 502, the cost is a
    duplicate alert, which is better than a lost one.
    """
    for wait in (*RETRY_WAITS, None):
        result = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
        if result.returncode == 0:
            return result.stdout
        error = result.stderr.strip()
        if wait is None or not TRANSIENT.search(error):
            raise RuntimeError(f"gh {' '.join(args[:2])} failed: {error}")
        print(f"[alert] gh {' '.join(args[:2])} failed ({error[:120]}); retrying in {wait}s")
        time.sleep(wait)
    raise AssertionError("unreachable")


def open_alert(workflow: str) -> dict | None:
    found = json.loads(
        gh("issue", "list", "--label", ALERT_LABEL, "--state", "open",
           "--json", "number,title,body", "--limit", "50")
    )
    title = title_for(workflow)
    return next((i for i in found if i["title"] == title), None)


def failed_log(run_id: str) -> str:
    try:
        log = gh("run", "view", run_id, "--log-failed")
    except RuntimeError as exc:
        return f"(log unavailable: {exc})"
    # Each line is "job<TAB>step<TAB>timestamp text"; keep the text.
    lines = [line.split("\t")[-1] for line in log.splitlines() if line.strip()]
    return "\n".join(lines[-LOG_LINES:])


# Steps the runner adds around the job; they say nothing about the work.
SCAFFOLDING = ("set up job", "complete job", "post job cleanup")


def substantive(steps: list[dict]) -> list[dict]:
    """The job's own steps, without the runner's setup and teardown."""
    kept = []
    for step in steps:
        name = str(step.get("name", "")).strip().lower()
        if name in SCAFFOLDING or name.startswith("post "):
            continue
        kept.append(step)
    return kept


def did_its_work(run_id: str) -> bool:
    """Whether a successful run actually did the job, or only skipped past it.

    generate-episode's half-hourly mailbox poll succeeds by skipping every
    step after the mailbox check, so its success says nothing about the sweep
    that failed. On 2026-11-04 and 11-05 such a poll closed the alert an hour
    after it opened, and the next day's identical failure opened a fresh one:
    a notification a day plus a false recovery, for one unfixed problem.

    The test is the job's **last** step, not whether anything was skipped:
    a sweep legitimately skips installing ffmpeg when it has no audio to
    make, and that run still proves the pipeline works. A run that cannot be
    inspected does not count.
    """
    try:
        jobs = json.loads(gh("run", "view", run_id, "--json", "jobs"))["jobs"]
    except (RuntimeError, ValueError, KeyError) as exc:
        print(f"[alert] could not inspect run {run_id} ({exc}); not treating it as a recovery")
        return False
    for job in jobs:
        steps = substantive(job.get("steps") or [])
        if not steps or steps[-1].get("conclusion") != "success":
            return False
    return bool(jobs)


def first_failed(body: str) -> str:
    for line in body.splitlines():
        if line.startswith("**First failed:**"):
            return line.split("**First failed:**", 1)[1].strip()
    return ""


def main() -> None:
    workflow = workflow_name(os.environ["WORKFLOW"])
    conclusion = os.environ.get("CONCLUSION", "")
    run_url = os.environ.get("RUN_URL", "")
    run_id = os.environ.get("RUN_ID", "")
    event = os.environ.get("EVENT", "")
    owner = os.environ.get("OWNER", "")

    existing = open_alert(workflow)
    action = decide(conclusion, existing)
    print(f"[alert] {workflow}: {conclusion} -> {action}")
    if action == NOTHING:
        return
    if action == CLOSE and not (run_id and did_its_work(run_id)):
        print(f"[alert] {workflow}: this success skipped its work, so the alert stays open")
        return
    if action == CLOSE:
        gh("issue", "comment", str(existing["number"]),
           "--body", f"Recovered: [this run]({run_url}) succeeded.")
        gh("issue", "close", str(existing["number"]))
        return

    now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    log = failed_log(run_id) if run_id else ""
    if action == UPDATE:
        body = render_body(
            workflow=workflow, run_url=run_url, event=event,
            count=count_from(existing["body"]) + 1,
            first=first_failed(existing["body"]) or now, log=log,
        )
        gh("issue", "edit", str(existing["number"]), "--body", body)
        return

    subprocess.run(
        ["gh", "label", "create", ALERT_LABEL, "--color", "b60205",
         "--description", "A pipeline workflow is failing", "--force"],
        capture_output=True,
    )
    body = render_body(workflow=workflow, run_url=run_url, event=event, count=1, first=now, log=log)
    args = ["issue", "create", "--title", title_for(workflow), "--body", body,
            "--label", ALERT_LABEL]
    if owner:
        args += ["--assignee", owner]
    print(gh(*args).strip())


def run() -> int | str:
    """main(), with what an error means decided by the run it was about."""
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - say why
        if os.environ.get("CONCLUSION", "") in FAILED:
            # Fail visibly: GitHub's own failure email is the last alarm left.
            return f"[alert] could not record the failure: {exc}"
        # Only housekeeping after a success. Nothing is broken, and the
        # workflow's next success looks for an alert to close again.
        print(f"::warning title=alert housekeeping skipped::"
              f"could not check for an alert to close: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
