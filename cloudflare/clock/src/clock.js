// The clock: start each GitHub workflow at its slot, once.
//
// GitHub's own scheduler delays scheduled runs under load and drops some
// outright, silently; in the week of 2026-12-07 it delivered one of six
// Friday ticks. A manual-run dispatch starts within seconds and is never
// dropped, so this Worker keeps the time and GitHub only does the work.
//
// No state of its own. Every run it starts carries its slot in its title
// ("generate-episode · clock 2026-12-14T14:11Z", from the workflow's
// run-name), so "has this slot been started?" is a question for GitHub's run
// history. That makes a missed tick harmless: each job has a catch-up window,
// and any tick inside it starts a slot that has no run yet.

import { parseCron, slotsWithin, slotId } from "./cron.js";

const API = "https://api.github.com";
const JOB_KEYS = new Set(["workflow", "cron", "inputs", "catchup_minutes", "token_expiry", "why"]);

export function readSchedule(raw) {
  if (!/^[\w.-]+\/[\w.-]+$/.test(raw.repo ?? "")) {
    throw new Error(`schedule: repo ${JSON.stringify(raw.repo)} is not owner/name`);
  }
  const jobs = (raw.jobs ?? []).map((job, index) => {
    const where = `schedule job ${index} (${job.workflow})`;
    for (const key of Object.keys(job)) {
      if (!JOB_KEYS.has(key)) throw new Error(`${where}: unknown key ${JSON.stringify(key)}`);
    }
    if (!/^[\w.-]+\.ya?ml$/.test(job.workflow ?? "")) {
      throw new Error(`${where}: workflow must be a file name like generate-episode.yml`);
    }
    const catchupMinutes = job.catchup_minutes ?? 30;
    if (!Number.isInteger(catchupMinutes) || catchupMinutes < 1 || catchupMinutes > 1440) {
      throw new Error(`${where}: catchup_minutes must be a whole number from 1 to 1440`);
    }
    const inputs = job.inputs ?? {};
    for (const [key, value] of Object.entries(inputs)) {
      if (typeof value !== "string") throw new Error(`${where}: input ${key} must be a string`);
      if (key === "slot" || key === "token_expires") {
        throw new Error(`${where}: input ${key} is set by the clock itself`);
      }
    }
    return {
      workflow: job.workflow,
      cron: parseCron(job.cron),
      catchupMinutes,
      inputs,
      tokenExpiry: job.token_expiry === true,
    };
  });
  if (!jobs.length) throw new Error("schedule: no jobs");
  return { repo: raw.repo, ref: raw.ref ?? "main", jobs };
}

// GitHub's `created` filter takes whole seconds.
function isoSeconds(date) {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

export class GitHub {
  constructor({ token, repo, fetch }) {
    this.token = token;
    this.repo = repo;
    this.fetcher = fetch;
    // From the GitHub-Authentication-Token-Expiration header, when the token
    // has an expiry. Passed to the listener check, which warns ahead of it:
    // an expired token is the one failure that stops the clock outright.
    this.tokenExpires = null;
  }

  async call(method, path, body) {
    const headers = {
      authorization: `Bearer ${this.token}`,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "sciencetldr-clock",
    };
    if (body !== undefined) headers["content-type"] = "application/json";
    const res = await this.fetcher(API + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const expiry = res.headers.get("github-authentication-token-expiration");
    if (expiry) this.tokenExpires = expiry;
    const text = await res.text();
    if (!res.ok) {
      throw new Error(`${method} ${path.split("?")[0]} answered ${res.status}: ${text.slice(0, 300)}`);
    }
    return text ? JSON.parse(text) : null;
  }

  // Whether a run for this slot exists. A run that failed counts: that is
  // alert-on-failure's business, not a reason to start it again. A cancelled
  // one does not. GitHub's concurrency queue cancels a waiting run when
  // another arrives behind it, so the 14:11 publish sweep, queued behind a
  // long sweep, could lose the day's publish slot to an Issue event. Inside
  // the catch-up window it is started again. (To stop the pipeline, pause the
  // clock's trigger or use AUTO_PUBLISH; cancelling a clock run is not it.)
  async slotStarted(workflow, slot) {
    const query = new URLSearchParams({
      event: "workflow_dispatch",
      created: `>=${isoSeconds(slot)}`,
      per_page: "100",
    });
    const data = await this.call(
      "GET",
      `/repos/${this.repo}/actions/workflows/${workflow}/runs?${query}`,
    );
    const title = `clock ${slotId(slot)}`;
    return (data?.workflow_runs ?? []).some(
      (run) => (run.display_title ?? "").endsWith(title) && run.conclusion !== "cancelled",
    );
  }

  async dispatch(workflow, ref, inputs) {
    await this.call("POST", `/repos/${this.repo}/actions/workflows/${workflow}/dispatches`, {
      ref,
      inputs,
    });
  }
}

// One tick: start every slot inside its job's catch-up window that has no run.
// A failure on one slot is reported and the rest carry on; the next tick
// inside the window tries that slot again.
export async function tick({ now, schedule, github, log = console.log }) {
  const outcome = { started: [], present: [], failed: [] };
  for (const job of schedule.jobs) {
    for (const slot of slotsWithin(job.cron, now, job.catchupMinutes)) {
      const label = `${job.workflow} ${slotId(slot)}`;
      try {
        if (await github.slotStarted(job.workflow, slot)) {
          outcome.present.push(label);
          continue;
        }
        const inputs = { ...job.inputs, slot: slotId(slot) };
        if (job.tokenExpiry && github.tokenExpires) inputs.token_expires = github.tokenExpires;
        await github.dispatch(job.workflow, schedule.ref, inputs);
        outcome.started.push(label);
        log(`started ${label}`);
      } catch (err) {
        outcome.failed.push(`${label}: ${err.message}`);
        log(`could not start ${label}: ${err.message}`);
      }
    }
  }
  return outcome;
}
