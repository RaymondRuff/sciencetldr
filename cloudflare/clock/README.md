# The clock

A Cloudflare Worker that starts the pipeline's scheduled GitHub workflows on
time. GitHub keeps doing all the work; the Worker only keeps the time.

## Why

GitHub's scheduler delays scheduled runs under load and drops some outright,
and a dropped run fails nothing. `scripts/schedule_health.py` has measured it
here since November 2026:

- In the week of 2026-12-07 it delivered one of six Friday ticks.
- The mailbox poll asks for 96 runs a day and got one in the 38 hours to
  2026-12-13 00:47 UTC.

A *dispatch* (what "Run workflow" does) starts within seconds and is never
dropped. Every recovery that week was a dispatch.

## How it works

- **One trigger.** Cloudflare runs the Worker every minute, using one of the
  five cron triggers the free plan allows. Each run is well inside the free
  plan's 100,000 requests a day and 10 ms of CPU.
- **The schedule is `schedule.json`.** Each job names a workflow, a cron (UTC)
  and the inputs to dispatch with. When a slot comes due, the Worker
  dispatches that workflow on `main` with those inputs plus `slot`, for
  example `2026-12-14T14:11Z`.
- **No state of its own.** Each workflow's `run-name` puts the slot in the
  run's title (`generate-episode · clock 2026-12-14T14:11Z`). Before starting
  a slot, the Worker asks GitHub whether a run with that title exists. So a
  slot is started once, however many times the Worker runs.
- **Missed ticks are caught up.** Each job has a catch-up window
  (`catchup_minutes`). If Cloudflare skips a minute, any later tick inside the
  window starts the slot. A dispatch GitHub refuses is retried the same way.
- **Cancelled runs are restarted inside the window.** GitHub's concurrency
  queue cancels a waiting run when another arrives behind it. Without this,
  the 14:11 publish sweep could lose its slot to an Issue event. A run that
  *failed* is not restarted; that is the alert's job. To stop the pipeline,
  pause the trigger (below) or set `AUTO_PUBLISH`; don't cancel clock runs.
- **Behaviour travels as inputs.** Two examples:
  - The 14:11 sweep is the publish slot because the clock ticks `publish`.
    It is not because of which cron fired: dispatches carry no cron, and no
    workflow may compare `github.event.schedule` any more.
  - The Friday pick is started with `force` unticked, so its window gate
    decides exactly as it did for a scheduled run.

## The backstops

Each workflow keeps one or two GitHub crons, at minutes the clock never uses
and after the clock's own slots. When the clock is running, a backstop that
GitHub does deliver finds the work done and stops: every job here was built to
be idempotent, and concurrency groups queue a backstop behind a clock run.
When the clock is down, the backstops run the pipeline at fewer, later times.

| Workflow | Clock (UTC) | GitHub backstop |
|---|---|---|
| mailing-list | every 15 min (:09 :24 :39 :54) | hourly at :47 |
| listener-check | every 15 min (:04 :19 :34 :49) | hourly at :41 |
| generate-episode | 05:17, 07:28, 14:11 (publish) | 05:47, never publishes |
| friday-podcast | Thu 08:38 12:08 16:23 20:53, Fri 01:18 05:43 | Thu 16:41, Fri 01:33 |
| email-digest | Mon 11:50 12:50 13:50 | Mon 14:20 |
| schedule-health | Mon 09:23 | none (a report, not the pipeline) |

`tests/test_clock_schedule.py` holds these rules in place:

- Every input the clock sends is declared by the workflow.
- Every clock-driven workflow carries the `run-name`.
- No backstop shares a minute with a clock slot.
- Nothing is scheduled on GitHub alone.

## Knowing it works

- **`listener-check`** fails, and so raises the usual pipeline-alert Issue, if
  the clock has started nothing for 45 minutes. GitHub's hourly backstop of
  that check is what notices a dead clock. It also warns 14 days before the
  clock's GitHub token expires: the Worker passes the token's expiry in from
  GitHub's `GitHub-Authentication-Token-Expiration` header.
- **`schedule-health`** reports, every Monday, how many slots the clock
  started and how late. A run's title says which slot it was for, so the
  lateness is measured, not inferred.
- **Cloudflare dashboard** → Workers & Pages → `sciencetldr-clock` → Logs shows
  each tick's `started …` lines and any refusal.

## Deploying

`.github/workflows/deploy-clock.yml` runs the tests and deploys on every push
to `main` that touches this directory, or when run by hand. It needs:

| Secret | What |
|---|---|
| `CLOUDFLARE_API_TOKEN` | A Cloudflare API token from the **Edit Cloudflare Workers** template, limited to this account, with the template's **Workers R2 Storage**, **Workers KV Storage** and **Cloudflare Pages** rows removed. Deploying needs none of them, and without R2 the token cannot touch the audio or its lock. |
| `R2_ACCOUNT_ID` | Already there for the audio; the same account. |
| `CLOCK_GITHUB_TOKEN` | A fine-grained GitHub token, **only** `RaymondRuff/sciencetldr`, permission **Actions: Read and write**, nothing else. |

Until all three exist, a push only runs the tests and says so.

**Why the narrow token.** This token lives outside GitHub, so it is the least
it can be:

- It can start and read workflow runs, and nothing else.
- It cannot push, open Issues or read secrets.
- It is not `GH_PAT`.

Alerts go through GitHub's own bot (`alert-on-failure.yml`) for a second
reason: an Issue opened with Ray's token would not notify Ray.

### The token

When the expiry warning comes, or the clock has stopped:

1. Make a new token with the same settings: GitHub → Settings → Developer
   settings → Fine-grained tokens.
2. Replace the `CLOCK_GITHUB_TOKEN` secret.
3. Run **deploy-clock** from the Actions tab.

Choose the longest expiry GitHub offers.

### Pausing it

Cloudflare dashboard → Workers & Pages → `sciencetldr-clock` → Settings →
Triggers → delete the cron trigger. The next deploy puts it back. While it is
paused, the backstops run and `listener-check` reports the clock as stopped.

## Changing the schedule

1. Edit `schedule.json`. Behaviour belongs in `inputs`; the cron is only the
   time.
2. If you add a workflow, give it a `slot` input and the `run-name` line (copy
   them from any workflow here), and add it to `alert-on-failure.yml`.
3. Run the tests:

   ```sh
   npm test                                      # here
   uv run python -m unittest discover tests      # from the root; runs npm test too
   ```

## The audio bucket lock

Not part of this Worker, but set up at the same time. The R2 bucket
`sciencetldr-audio` has a bucket lock rule on `episodes/` with a 365-day
retention. Within that period no object there can be deleted or overwritten,
even with a leaked key.

- **The pipeline is unaffected:** it never overwrites, because episode
  filenames are never reused.
- **A year, not forever,** so a takedown stays possible.

The rule is in the Cloudflare dashboard → R2 → `sciencetldr-audio` →
Settings → Bucket lock rules. CI holds no token that could change it.
