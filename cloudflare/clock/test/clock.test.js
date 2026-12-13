import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { GitHub, readSchedule, tick } from "../src/clock.js";
import { fakeGitHub } from "./fake-github.js";

const REAL = JSON.parse(readFileSync(new URL("../schedule.json", import.meta.url), "utf8"));
const MINUTE = 60_000;
const quiet = () => {};

function oneJob(job) {
  return readSchedule({ repo: "o/r", jobs: [{ catchup_minutes: 30, ...job }] });
}

async function tickAt(iso, schedule, gh) {
  gh.now = new Date(new Date(iso).getTime() + 3_000); // runs are created a few seconds in
  const github = new GitHub({ token: "t0ken", repo: schedule.repo, fetch: gh.fetch });
  return tick({ now: new Date(iso), schedule, github, log: quiet });
}

test("the real schedule reads", () => {
  const schedule = readSchedule(REAL);
  assert.equal(schedule.repo, "RaymondRuff/sciencetldr");
  assert.equal(schedule.ref, "main");
  assert.ok(schedule.jobs.length >= 10);
});

test("a schedule that would misfire is refused", () => {
  const base = { workflow: "a.yml", cron: "* * * * *" };
  const bad = [
    [{ repo: "nope", jobs: [base] }, /owner\/name/],
    [{ repo: "o/r", jobs: [] }, /no jobs/],
    [{ repo: "o/r", jobs: [{ ...base, workflow: "a" }] }, /file name/],
    [{ repo: "o/r", jobs: [{ ...base, crom: "x" }] }, /unknown key "crom"/],
    [{ repo: "o/r", jobs: [{ ...base, cron: "61 * * * *" }] }, /cron/],
    [{ repo: "o/r", jobs: [{ ...base, catchup_minutes: 0 }] }, /catchup/],
    [{ repo: "o/r", jobs: [{ ...base, inputs: { publish: true } }] }, /must be a string/],
    [{ repo: "o/r", jobs: [{ ...base, inputs: { slot: "x" } }] }, /set by the clock/],
  ];
  for (const [raw, error] of bad) assert.throws(() => readSchedule(raw), error);
});

test("a due slot is started once, with its inputs and its slot", async () => {
  const schedule = oneJob({ workflow: "generate-episode.yml", cron: "11 14 * * *", inputs: { publish: "true" } });
  const gh = fakeGitHub();
  const first = await tickAt("2026-12-14T14:11:00Z", schedule, gh);
  assert.deepEqual(first.started, ["generate-episode.yml 2026-12-14T14:11Z"]);
  const second = await tickAt("2026-12-14T14:12:00Z", schedule, gh);
  assert.deepEqual(second.started, []);
  assert.deepEqual(second.present, ["generate-episode.yml 2026-12-14T14:11Z"]);
  assert.equal(gh.runs.length, 1);
  assert.deepEqual(gh.runs[0].inputs, { publish: "true", slot: "2026-12-14T14:11Z" });
});

test("the requests are the ones GitHub documents", async () => {
  const schedule = oneJob({ workflow: "email-digest.yml", cron: "50 11 * * 1" });
  const gh = fakeGitHub();
  await tickAt("2026-12-14T11:50:00Z", schedule, gh);
  const [list, dispatch] = gh.requests;
  assert.equal(list.method, "GET");
  assert.equal(list.url.origin, "https://api.github.com");
  assert.equal(list.url.pathname, "/repos/o/r/actions/workflows/email-digest.yml/runs");
  assert.equal(list.url.searchParams.get("event"), "workflow_dispatch");
  assert.equal(list.url.searchParams.get("created"), ">=2026-12-14T11:50:00Z");
  assert.equal(list.headers.authorization, "Bearer t0ken");
  assert.equal(list.headers["x-github-api-version"], "2022-11-28");
  assert.ok(list.headers["user-agent"], "GitHub refuses requests without a User-Agent");
  assert.equal(dispatch.method, "POST");
  assert.equal(dispatch.url.pathname, "/repos/o/r/actions/workflows/email-digest.yml/dispatches");
  assert.deepEqual(dispatch.body, { ref: "main", inputs: { slot: "2026-12-14T11:50Z" } });
});

test("a tick that was missed is caught up inside the window, and only there", async () => {
  const schedule = oneJob({ workflow: "generate-episode.yml", cron: "11 14 * * *", catchup_minutes: 120 });
  const gh = fakeGitHub();
  // Cloudflare skipped 14:11 to 14:59; the 15:00 tick still starts the slot.
  const late = await tickAt("2026-12-14T15:00:00Z", schedule, gh);
  assert.deepEqual(late.started, ["generate-episode.yml 2026-12-14T14:11Z"]);
  const tooLate = fakeGitHub();
  const missed = await tickAt("2026-12-14T16:11:00Z", schedule, tooLate);
  assert.deepEqual(missed.started, []);
  assert.equal(tooLate.requests.length, 0, "outside every window, a tick asks GitHub nothing");
});

test("a run for another slot, or not started by the clock, does not count", async () => {
  const schedule = oneJob({ workflow: "mailing-list.yml", cron: "9,24,39,54 * * * *", catchup_minutes: 10 });
  const gh = fakeGitHub();
  gh.runs.push(
    { workflow: "mailing-list.yml", event: "workflow_dispatch", created_at: "2026-12-14T14:24:30Z", display_title: "mailing-list" },
    { workflow: "mailing-list.yml", event: "workflow_dispatch", created_at: "2026-12-14T14:24:40Z", display_title: "mailing-list · clock 2026-12-14T14:09Z" },
    { workflow: "mailing-list.yml", event: "schedule", created_at: "2026-12-14T14:25:00Z", display_title: "mailing-list · clock 2026-12-14T14:24Z" },
  );
  const outcome = await tickAt("2026-12-14T14:26:00Z", schedule, gh);
  assert.deepEqual(outcome.started, ["mailing-list.yml 2026-12-14T14:24Z"]);
});

test("a run cancelled by the concurrency queue is started again; a failed one is not", async () => {
  const schedule = oneJob({ workflow: "generate-episode.yml", cron: "11 14 * * *", catchup_minutes: 120 });
  const gh = fakeGitHub();
  await tickAt("2026-12-14T14:11:00Z", schedule, gh);
  gh.runs[0].conclusion = "cancelled";
  const again = await tickAt("2026-12-14T14:40:00Z", schedule, gh);
  assert.deepEqual(again.started, ["generate-episode.yml 2026-12-14T14:11Z"]);
  gh.runs[1].conclusion = "failure";
  const after = await tickAt("2026-12-14T14:41:00Z", schedule, gh);
  assert.deepEqual(after.started, []);
  assert.equal(gh.runs.length, 2);
});

test("one refused start is reported and the others still go", async () => {
  const schedule = readSchedule({
    repo: "o/r",
    jobs: [
      { workflow: "broken.yml", cron: "0 12 * * *" },
      { workflow: "fine.yml", cron: "0 12 * * *" },
    ],
  });
  const gh = fakeGitHub();
  gh.failDispatch.set("broken.yml", 422);
  const outcome = await tickAt("2026-12-14T12:00:00Z", schedule, gh);
  assert.deepEqual(outcome.started, ["fine.yml 2026-12-14T12:00Z"]);
  assert.equal(outcome.failed.length, 1);
  assert.match(outcome.failed[0], /broken\.yml 2026-12-14T12:00Z: POST .* answered 422/);
  // The next tick tries again.
  gh.failDispatch.clear();
  const retry = await tickAt("2026-12-14T12:01:00Z", schedule, gh);
  assert.deepEqual(retry.started, ["broken.yml 2026-12-14T12:00Z"]);
});

test("a GitHub outage starts nothing twice", async () => {
  const schedule = oneJob({ workflow: "a.yml", cron: "0 12 * * *" });
  const gh = fakeGitHub();
  gh.failList.set("a.yml", 503);
  const outcome = await tickAt("2026-12-14T12:00:00Z", schedule, gh);
  assert.deepEqual(outcome.started, []);
  assert.match(outcome.failed[0], /answered 503/);
  assert.equal(gh.runs.length, 0);
});

test("the token's expiry goes to the listener check, and only there", async () => {
  const schedule = readSchedule({
    repo: "o/r",
    jobs: [
      { workflow: "listener-check.yml", cron: "4 * * * *", token_expiry: true },
      { workflow: "other.yml", cron: "4 * * * *" },
    ],
  });
  const gh = fakeGitHub({ expiry: "2027-12-13 00:00:00 UTC" });
  await tickAt("2026-12-14T14:04:00Z", schedule, gh);
  const inputs = Object.fromEntries(gh.runs.map((r) => [r.workflow, r.inputs]));
  assert.equal(inputs["listener-check.yml"].token_expires, "2027-12-13 00:00:00 UTC");
  assert.equal(inputs["other.yml"].token_expires, undefined);

  const noExpiry = fakeGitHub();
  await tickAt("2026-12-14T14:04:00Z", schedule, noExpiry);
  assert.equal(noExpiry.runs[0].inputs.token_expires, undefined);
});

// The whole real schedule, a tick a minute for a week: every slot is started
// exactly once and nothing else is.
test("a week of the real schedule starts every slot exactly once", async () => {
  const schedule = readSchedule(REAL);
  const gh = fakeGitHub();
  const start = Date.parse("2026-12-14T00:00:00Z"); // a Monday
  for (let t = start; t < start + 7 * 24 * 60 * MINUTE; t += MINUTE) {
    await tickAt(new Date(t).toISOString(), schedule, gh);
  }
  // The first tick also catches up Sunday's last slots, still inside their
  // windows; count the week's own.
  const week = gh.runs.filter((r) => Date.parse(r.inputs.slot.replace("Z", ":00Z")) >= start);
  assert.deepEqual(
    gh.runs.filter((r) => !week.includes(r)).map((r) => `${r.workflow} ${r.inputs.slot}`),
    ["mailing-list.yml 2026-12-13T23:54Z"],
  );
  gh.runs = week;
  const count = (workflow) => gh.runs.filter((r) => r.workflow === workflow).length;
  assert.equal(count("mailing-list.yml"), 7 * 24 * 4);
  assert.equal(count("listener-check.yml"), 7 * 24 * 4);
  assert.equal(count("generate-episode.yml"), 7 * 3);
  assert.equal(count("friday-podcast.yml"), 6);
  assert.equal(count("email-digest.yml"), 3);
  assert.equal(count("schedule-health.yml"), 1);
  const slots = gh.runs.map((r) => `${r.workflow} ${r.inputs.slot}`);
  assert.equal(new Set(slots).size, slots.length, "no slot started twice");
  const publishes = gh.runs.filter((r) => r.inputs.publish === "true").map((r) => r.inputs.slot);
  assert.equal(publishes.length, 7);
  assert.ok(publishes.every((slot) => slot.endsWith("T14:11Z")), "only 14:11 is the publish slot");
  assert.ok(
    gh.runs.filter((r) => r.workflow === "friday-podcast.yml").every((r) => r.inputs.force === "false"),
    "the clock never forces the Friday pick",
  );
  // Each slot started within a minute of its time.
  for (const run of gh.runs) {
    const lag = Date.parse(run.created_at) - Date.parse(run.inputs.slot.replace("Z", ":00Z"));
    assert.ok(lag >= 0 && lag < MINUTE, `${run.workflow} ${run.inputs.slot} started ${lag} ms late`);
  }
});
