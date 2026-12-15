// The Pipeline screen (WEB-FLOW §2): one repo's tasks as an indented text tree with
// a gate column. Each task lists what it waits on beneath it, so a blocked task is
// followed upstream by reading down. Done subtrees fold. Cycles and missing
// dependencies are labelled, never followed. No graph, no animation.
import { ApiError, h } from "/static/api.js";
import { ageText } from "/static/poll.js";
import { ensureStyles, repoKind, staleTag } from "/static/board.js";

// ---- data ---------------------------------------------------------------------

async function getPipeline(repoId) {
  let res;
  try {
    res = await fetch(`/api/repo/${encodeURIComponent(repoId)}/pipeline`, { cache: "no-store" });
  } catch (_) {
    throw new ApiError(0, "The server is not reachable");
  }
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`.trim();
    try { const body = await res.json(); if (typeof body?.error === "string") msg = body.error; } catch (_) { /* not JSON */ }
    throw new ApiError(res.status, msg);
  }
  const nodes = await res.json();
  if (!Array.isArray(nodes)) throw new ApiError(0, "The server sent a pipeline this page cannot read");
  return nodes;
}

const DONE = new Set(["DONE", "MERGED"]);
const BLOCKING = new Set(["BLOCKED", "ESCALATED", "FAILED"]);

// Builds the tree. Pure, so it can be exercised without a browser.
// Returns {roots, byId, dependents}; a tree node is
//   {task, kind: "task"|"seen"|"cycle"|"missing", id, children, doneKids}
// "seen" is a task already drawn elsewhere in the tree (a shared dependency is
// drawn once); "cycle" is a dependency that leads back into its own path.
export function buildTree(nodes) {
  const byId = new Map();
  for (const n of nodes) if (!byId.has(n.id)) byId.set(n.id, n);
  const deps = (n) => (Array.isArray(n.deps) ? n.deps : []);
  const dependents = new Map([...byId.keys()].map((id) => [id, []]));
  for (const n of byId.values()) for (const d of deps(n)) dependents.get(d)?.push(n.id);

  // A task is fully done when it and everything it waits on is done. A cycle or a
  // missing dependency is never done.
  const doneMemo = new Map();
  const fullyDone = (id, path = new Set()) => {
    if (doneMemo.has(id)) return doneMemo.get(id);
    const n = byId.get(id);
    if (!n || path.has(id)) return false;
    path.add(id);
    const ok = DONE.has(n.status) && deps(n).every((d) => fullyDone(d, path));
    path.delete(id);
    doneMemo.set(id, ok);
    return ok;
  };

  // "seen" counts too: a finished task shared by two tasks sits in both done folds.
  const isDoneKid = (k) => (k.kind === "task" || k.kind === "seen") && fullyDone(k.id);
  const drawn = new Set();
  const build = (id, path) => {
    const task = byId.get(id);
    if (!task) return { kind: "missing", id, children: [], doneKids: [] };
    if (path.has(id)) return { kind: "cycle", id, task, children: [], doneKids: [] };
    if (drawn.has(id)) return { kind: "seen", id, task, children: [], doneKids: [] };
    drawn.add(id);
    path.add(id);
    const kids = deps(task).map((d) => build(d, path));
    path.delete(id);
    return { kind: "task", id, task,
             children: kids.filter((k) => !isDoneKid(k)),
             doneKids: kids.filter(isDoneKid) };
  };

  // Tasks nothing waits on are the roots; open work first, then by payload order.
  const open = [...byId.keys()].filter((id) => !fullyDone(id));
  const sinks = open.filter((id) => !dependents.get(id).length);
  const roots = [], doneRoots = [];
  for (const id of sinks) roots.push(build(id, new Set()));
  // What remains unvisited sits on a cycle with no sink: start there so it is still shown.
  for (const id of open) if (!drawn.has(id)) roots.push(build(id, new Set()));
  for (const id of byId.keys()) {
    if (fullyDone(id) && !dependents.get(id).length) doneRoots.push(build(id, new Set()));
  }
  return { roots, doneRoots, byId, dependents };
}

export const countTasks = (tree) => {
  const walk = (t) => 1 + [...t.children, ...t.doneKids].reduce((n, k) => n + (k.kind === "task" ? walk(k) : 0), 0);
  return tree.doneRoots.reduce((n, t) => n + walk(t), 0);
};

// ---- screen state -------------------------------------------------------------

const view = {
  repoId: null,
  nodes: null,      // last good payload for repoId
  error: null,      // ApiError from the latest fetch, or null
  loadedAt: null,   // Date.now() of the last good fetch
  inflight: null,   // repoId being fetched, to avoid doubling up
};
const opened = new Map();   // "repo:task" -> open or closed, kept across redraws
const foldOpen = new Map(); // fold id -> open

// ---- render -------------------------------------------------------------------

export function render(root, data, ctx) {
  ensureStyles();
  const onboarded = data.repos.filter((r) => r.onboarded);
  const wanted = ctx.params?.repo_id;
  const repo = data.repos.find((r) => r.id === wanted) || onboarded[0] || null;

  const head = [h("h1", { tabindex: "-1" }, repo ? `Pipeline: ${repo.name}` : "Pipeline"),
    h("div", { class: "toolbar" },
      h("button", { type: "button", class: "btn quiet", onclick: () => ctx.navigate("board", {}) }, "Back to Board"),
      switcher(data.repos, repo, ctx),
      repo && staleTag(repo, data.generated_at))];

  if (!repo) {
    root.replaceChildren(...head, h("p", { class: "empty" }, "No onboarded repos."),
      h("p", { class: "muted" }, "Open the terminal app inside a repo and onboard it; it will appear here."));
    return;
  }
  if (view.repoId !== repo.id) Object.assign(view, { repoId: repo.id, nodes: null, error: null, loadedAt: null });

  const draw = () => {
    if (!root.isConnected || view.repoId !== repo.id || root.dataset.pipeline !== repo.id) return;
    const body = root.querySelector("[data-body]");
    if (!body) return;
    const focusKey = document.activeElement?.dataset?.fkey;
    body.replaceChildren(...bodyFor(repo, data, ctx, load));
    if (focusKey) body.querySelector(`[data-fkey="${CSS.escape(focusKey)}"]`)?.focus();
  };
  const load = async () => {
    if (view.inflight === repo.id) return;
    view.inflight = repo.id;
    try {
      const nodes = await getPipeline(repo.id);
      if (view.repoId !== repo.id) return;
      const same = JSON.stringify(nodes) === JSON.stringify(view.nodes) && !view.error;
      Object.assign(view, { nodes, error: null, loadedAt: Date.now() });
      if (!same) draw();
    } catch (err) {
      if (view.repoId !== repo.id) return;
      view.error = err instanceof ApiError ? err : new ApiError(0, String(err));
      draw();
    } finally {
      if (view.inflight === repo.id) view.inflight = null;
    }
  };

  root.dataset.pipeline = repo.id;
  root.replaceChildren(...head, h("div", { "data-body": "" }));
  draw();
  if (repo.onboarded) load(); // a folder that is missing or not onboarded has no log to ask for
  // fetch again on every redraw: the portfolio changed, so tasks may have too
}

function switcher(repos, current, ctx) {
  const choices = repos.filter((r) => r.onboarded || r === current);
  if (choices.length < 2) return null;
  return h("label", { class: "switch" }, "Repo ",
    h("select", { onchange: (e) => ctx.navigate("pipeline", { repo_id: e.target.value }) },
      choices.map((r) => h("option", { value: r.id, selected: current && r.id === current.id }, r.name))));
}

function bodyFor(repo, data, ctx, reload) {
  const out = [];
  const kind = repoKind(repo);
  if (kind !== "ok") {
    out.push(h("p", { class: kind === "unreadable" ? "banner" : "muted", role: kind === "unreadable" ? "alert" : false },
      kind === "unreadable" ? `Cannot read ${repo.name}: ${repo.error}` : `${repo.name} is ${kind.replace("-", " ")}: ${repo.error}`));
  }
  const err = view.error;
  if (err) {
    const gone = err.status === 404;
    out.push(h("p", { class: "banner", role: "alert" },
      gone ? "This repo is no longer in the registry." : `Cannot load tasks: ${err.message}`),
      view.nodes && !gone ? h("p", { class: "muted" }, `Showing the list from ${ageText((Date.now() - view.loadedAt) / 1000)} ago.`) : null,
      h("button", { type: "button", class: "btn", onclick: reload }, "Try again"));
    if (!view.nodes || gone) return out.filter(Boolean);
  }
  if (!view.nodes) {
    if (kind !== "ok") return out; // not onboarded or missing: nothing to load
    return [h("div", { "aria-busy": "true" }, h("p", { class: "sr-only", role: "status" }, "Loading tasks"),
      h("ul", { class: "list skeleton", "aria-hidden": "true" },
        [0, 1, 2].map(() => h("li", { class: "item" }, h("span", { class: "sk wide" }), h("span", { class: "sk narrow" })))))];
  }
  if (!view.nodes.length) return [...out, h("p", { class: "empty" }, "No tasks yet.")];

  const tree = buildTree(view.nodes);
  const ctxt = { repoId: repo.id, tree };
  out.push(h("p", { class: "muted" }, "Each task lists what it waits on beneath it."),
    h("div", { class: `tree${err ? " grey" : ""}` },
      h("p", { class: "colhead", "aria-hidden": "true" },
        h("span", null, "Task"), h("span", null, "Status"), h("span", null, "Gates")),
      tree.roots.length ? h("ul", { class: "nodes" }, tree.roots.map((t) => item(t, ctxt)))
        : h("p", { class: "muted" }, "Nothing open: every task is done."),
      tree.doneRoots.length ? doneFold("done:roots", `Done (${countTasks(tree)})`, tree.doneRoots, ctxt) : null));
  return out.filter(Boolean);
}

function doneFold(id, label, kids, ctxt) {
  const key = `${ctxt.repoId}:${id}`;
  return h("details", { class: "fold donefold", open: foldOpen.get(key) === true,
                        ontoggle: (e) => foldOpen.set(key, e.target.open) },
    h("summary", { "data-fkey": `fold:${key}` }, label),
    h("ul", { class: "nodes" }, kids.map((t) => item(t, ctxt))));
}

function gateCell(gates) {
  const entries = Object.entries(gates && typeof gates === "object" ? gates : {});
  if (!entries.length) return h("span", { class: "gates muted" }, "—");
  return h("span", { class: "gates" }, entries.map(([name, ok]) => h("span", { class: ok ? "" : "muted" },
    `${name} `, h("span", { "aria-hidden": "true" }, ok ? "✓" : "○"), h("span", { class: "sr-only" }, ok ? " passed" : " not yet"))));
}

function item(t, ctxt) {
  if (t.kind === "missing") {
    return h("li", { class: "node note" }, h("span", { class: "tag" }, `? ${t.id} (missing)`),
      h("span", { class: "muted" }, " no task with this id exists"));
  }
  if (t.kind === "cycle") {
    return h("li", { class: "node note" }, h("span", { class: "tag" }, `${t.id} ${t.task.title || ""} (cycle)`),
      h("span", { class: "muted" }, " waits on a task that leads back here; not followed"));
  }
  if (t.kind === "seen" && DONE.has(t.task.status)) {
    return h("li", { class: "node note muted" }, `${t.id} ${t.task.title || ""} (done)`);
  }
  if (t.kind === "seen") {
    return h("li", { class: "node note muted" }, `${t.id} ${t.task.title || ""} (listed above)`);
  }
  const { task } = t;
  const key = `${ctxt.repoId}:${task.id}`;
  const status = h("span", { class: BLOCKING.has(task.status) ? "bad status" : "status" }, task.status || "UNKNOWN");
  const details = h("details", { open: opened.get(key) === true, ontoggle: (e) => opened.set(key, e.target.open) },
    h("summary", { class: "row", "data-fkey": `node:${key}` },
      h("span", { class: "label" }, h("span", { class: "mono" }, task.id), ` ${task.title || ""}`), status, gateCell(task.gates)),
    detailBody(task, ctxt));
  return h("li", { class: "node" }, details,
    t.children.length ? h("ul", { class: "nodes" }, t.children.map((k) => item(k, ctxt))) : null,
    t.doneKids.length ? doneFold(`up:${task.id}`, `${t.doneKids.length} done upstream`, t.doneKids, ctxt) : null);
}

function detailBody(task, ctxt) {
  const { byId, dependents } = ctxt.tree;
  const deps = Array.isArray(task.deps) ? task.deps : [];
  const gates = Object.entries(task.gates || {});
  return h("dl", { class: "facts" },
    h("dt", null, "Task"), h("dd", null, `${task.id} ${task.title || ""}`),
    h("dt", null, "Status"), h("dd", null, task.status || "UNKNOWN"),
    h("dt", null, "Gates"), h("dd", null, gates.length ? gates.map(([n, ok]) => `${n} ${ok ? "passed" : "not yet"}`).join(", ") : "none"),
    h("dt", null, "Waits on"), h("dd", null, deps.length
      ? deps.map((d) => byId.has(d) ? `${d} ${byId.get(d).title || ""} (${byId.get(d).status})` : `${d} (missing)`).join("; ") : "nothing"),
    h("dt", null, "Needed by"), h("dd", null, (dependents.get(task.id) || []).length
      ? dependents.get(task.id).map((d) => `${d} ${byId.get(d).title || ""}`).join("; ") : "nothing"));
}
