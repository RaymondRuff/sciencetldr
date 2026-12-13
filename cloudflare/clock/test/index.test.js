import { test } from "node:test";
import assert from "node:assert/strict";
import { run } from "../src/index.js";
import { fakeGitHub } from "./fake-github.js";

const quiet = () => {};

test("without its token the clock fails loudly rather than idling", async () => {
  await assert.rejects(
    run({ scheduledTime: Date.parse("2026-12-14T14:11:00Z") }, {}, { fetcher: fakeGitHub().fetch, log: quiet }),
    /no GITHUB_TOKEN/,
  );
});

test("a tick uses the time it was scheduled for, not the time it ran", async () => {
  const gh = fakeGitHub();
  gh.now = new Date("2026-12-14T14:11:07Z");
  const outcome = await run(
    { scheduledTime: Date.parse("2026-12-14T14:11:00Z") },
    { GITHUB_TOKEN: "t" },
    { fetcher: gh.fetch, log: quiet },
  );
  // A Monday at 14:11: the publish slot, plus the slots of other jobs whose
  // catch-up windows are still open (the 13:50 digest retry among them).
  assert.ok(outcome.started.includes("generate-episode.yml 2026-12-14T14:11Z"), outcome.started);
  assert.ok(outcome.started.includes("email-digest.yml 2026-12-14T13:50Z"));
  assert.ok(!outcome.started.some((s) => s.includes("14:12")));
  const publish = gh.runs.find((r) => r.workflow === "generate-episode.yml");
  assert.equal(publish.inputs.publish, "true");
  assert.ok(gh.requests.every((r) => r.url.pathname.startsWith("/repos/RaymondRuff/sciencetldr/actions/workflows/")));
});

test("a refused start fails the invocation, so Cloudflare logs it", async () => {
  const gh = fakeGitHub();
  gh.failDispatch.set("mailing-list.yml", 422);
  await assert.rejects(
    run({ scheduledTime: Date.parse("2026-12-14T14:09:00Z") }, { GITHUB_TOKEN: "t" }, { fetcher: gh.fetch, log: quiet }),
    /1 slot\(s\) not started: mailing-list\.yml 2026-12-14T14:09Z/,
  );
});
