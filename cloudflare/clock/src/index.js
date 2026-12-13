// Cloudflare entry point. One cron trigger, every minute; everything else is
// in clock.js and schedule.json.

import rawSchedule from "../schedule.json" with { type: "json" };
import { GitHub, readSchedule, tick } from "./clock.js";

const schedule = readSchedule(rawSchedule);

export async function run(controller, env, { fetcher, log = console.log } = {}) {
  if (!env.GITHUB_TOKEN) {
    // Thrown, so the invocation shows as failed in Cloudflare's logs. The
    // listener check notices the silence from GitHub's side within the hour.
    throw new Error("no GITHUB_TOKEN secret: the clock cannot start anything");
  }
  const github = new GitHub({ token: env.GITHUB_TOKEN, repo: schedule.repo, fetch: fetcher });
  const outcome = await tick({ now: new Date(controller.scheduledTime), schedule, github, log });
  if (outcome.failed.length) {
    throw new Error(`${outcome.failed.length} slot(s) not started: ${outcome.failed.join("; ")}`);
  }
  return outcome;
}

export default {
  async scheduled(controller, env) {
    // Wrapped: a bare reference to fetch, called later as a method of
    // another object, throws "Illegal invocation" in Workers.
    await run(controller, env, { fetcher: (input, init) => fetch(input, init) });
  },
};
