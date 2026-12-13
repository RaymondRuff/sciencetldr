// A stand-in for the two GitHub endpoints the clock uses. A dispatch becomes
// a run titled the way the workflows' run-name titles it, so the clock's
// "already started?" check reads it back just as it would on GitHub.

export function fakeGitHub({ expiry = null } = {}) {
  const state = {
    now: new Date("2026-12-14T00:00:00Z"),
    runs: [],
    requests: [],
    failDispatch: new Map(), // workflow -> HTTP status
    failList: new Map(),
    expiry,
  };
  const reply = (status, body) =>
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: state.expiry ? { "github-authentication-token-expiration": state.expiry } : {},
    });

  state.fetch = async (url, init = {}) => {
    const u = new URL(url);
    const body = init.body ? JSON.parse(init.body) : undefined;
    state.requests.push({ method: init.method, url: u, headers: init.headers, body });
    const match = /^\/repos\/[^/]+\/[^/]+\/actions\/workflows\/([^/]+)\/(runs|dispatches)$/.exec(u.pathname);
    if (!match) return reply(404, { message: "Not Found" });
    const [, workflow, what] = match;
    if (what === "runs" && init.method === "GET") {
      if (state.failList.has(workflow)) return reply(state.failList.get(workflow), { message: "nope" });
      const since = new Date(u.searchParams.get("created").replace(/^>=/, ""));
      const event = u.searchParams.get("event");
      const workflowRuns = state.runs
        .filter((r) => r.workflow === workflow && r.event === event && new Date(r.created_at) >= since)
        .reverse();
      return reply(200, { total_count: workflowRuns.length, workflow_runs: workflowRuns });
    }
    if (what === "dispatches" && init.method === "POST") {
      if (state.failDispatch.has(workflow)) {
        return reply(state.failDispatch.get(workflow), { message: "Unexpected inputs provided" });
      }
      state.runs.push({
        workflow,
        event: "workflow_dispatch",
        created_at: state.now.toISOString(),
        display_title: `${workflow.replace(/\.ya?ml$/, "")} · clock ${body.inputs.slot}`,
        inputs: body.inputs,
      });
      return reply(204);
    }
    return reply(405, { message: "Method not allowed" });
  };
  return state;
}
