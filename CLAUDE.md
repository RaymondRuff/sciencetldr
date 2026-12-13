# Science TLDR

A two-host science podcast built by a pipeline: Claude Code routines write and
fact-check the scripts on the subscription; GitHub Actions fetches papers,
synthesises audio and publishes. `docs/subscription-pipeline-handoff.md` is the
full picture.

## If you are a scheduled routine

The current instructions for the daily routines live in this repository:

- writer: `prompts/routine_writer_daily.md`
- checker: `prompts/routine_checker_daily.md`

They supersede the text a routine's trigger may still carry from before
2026-11-04. Where the two differ, follow the file. In particular:

- **Choose the Issue with `python scripts/routine_tools.py queue`**, not by
  listing Issues yourself.
- **Never send a push notification about a paper you cannot get.** Park it
  with `python scripts/routine_tools.py park --issue <N> --label needs-pdf`
  and move on; GitHub Actions emails the one request for its PDF. The only
  push either routine sends is for an Issue it parks `generation-failed`.
- **Never push to `main`.** The harness refuses it, and on 2026-12-06 a
  refused push cost a finished episode: Issue 165 was written and fact-checked
  and then stranded on its branch. Commit on `claude/routine-issue-<N>` and
  push that branch; `land-checked-script.yml` lands it on `main` once the
  script says `checked: true` and the validator passes, then deletes the
  branch. Send git commands one per call — a chained command is judged whole.
- **GitHub is REST only** (`gh api repos/...`). GraphQL is refused in every
  session here, not just the routine sandbox, so no `gh issue` or `gh pr`
  subcommands.
- The sandbox cannot reach doi.org, Europe PMC, Unpaywall or any publisher.
  Papers arrive staged in the private papers repository cloned beside this
  one; otherwise use the PubMed and bioRxiv connectors.

## Conventions

- Branch, PR, merge — merge with
  `gh api -X PUT repos/RaymondRuff/sciencetldr/pulls/<N>/merge`. `gh pr merge`
  does not work in any session here, because GraphQL is refused, so the
  `Bash(gh pr merge:*)` grant in `.claude/settings.json` has never been usable;
  the REST call is an ordinary Bash command and needs no grant.
- `uv run python ...` for anything in `scripts/`. Tests:
  `uv run python -m unittest discover tests`, which also runs the clock
  Worker's node tests. Lint workflows with `actionlint`.
- The schedule is the Cloudflare clock's, `cloudflare/clock/schedule.json`:
  it dispatches each slot, and a workflow's own crons are only backstops. A
  slot's behaviour travels as a dispatch input; never branch on
  `github.event.schedule`. A workflow the clock starts needs a `slot` input
  and the clock's `run-name` line. `cloudflare/clock/README.md` explains.
- Mock model and network clients in tests; never spend money to test plumbing.
  `PapersRepo` refuses a remote papers repository under a test runner, because
  a forgotten stub once pushed a commit to it from a unit test.
  `MAX_EPISODES_PER_RUN` is `0` and there is no API fallback for scripts.
- Never commit a paper's text, a PDF, or anything under `/tmp`. The papers
  repository is a private staging area for other people's copyrighted work,
  not an archive.
- Never commit an episode mp3. Audio is served from Cloudflare R2, at
  `channel.json`'s `audio_base_url`, because GitHub Pages will not deploy a
  site over 1 GB: on 2026-12-11 the mp3s took it to 1.4 GB and episode 109
  never reached the feed. `publish.yml` uploads each episode;
  `scripts/audio_store.py` explains the rest.
- In dialogue every number is spelled out in words; the validator enforces it.
  Show notes, read on a screen, use digits.
- The hosts are fair but sceptical — never credulous about a paper's claims.
