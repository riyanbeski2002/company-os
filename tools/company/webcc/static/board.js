// The Board screen (WEB-FLOW §2): one plain table, one row per repo. Opening a repo
// opens its Pipeline. Also exports the few helpers Agents and Pipeline share.
// Every string from the server goes through h(), which only makes text nodes.
import { h } from "/static/api.js";
import { ageText, isStale, secondsSince, staleSeconds } from "/static/poll.js";

// screens.css holds the table, agent-row and tree styles; base.css is the shell's.
export function ensureStyles() {
  if (document.querySelector("link[data-screens]")) return;
  document.head.append(h("link", { rel: "stylesheet", href: "/static/screens.css", "data-screens": "" }));
  // "4m ago" cells carry their timestamp, so they stay true between redraws
  // (a redraw only happens when the data changes).
  setInterval(() => {
    if (document.hidden) return;
    for (const el of document.querySelectorAll("[data-ago]")) {
      el.textContent = `${ageText(secondsSince(el.dataset.ago) ?? 0)} ago`;
    }
  }, 10000);
}

export const staleTag = (repo, generatedAt) =>
  isStale(repo, generatedAt) && h("span", { class: "tag" }, `stale ${ageText(staleSeconds(repo, generatedAt))}`);

export const money = (n) => (typeof n !== "number" ? "—" : n > 0 && n < 0.01 ? "<$0.01" : `$${n.toFixed(2)}`);

// What kind of row a repo is. The server puts the reason in `error`; the first two
// are expected states (dim), the rest are failures (red).
export function repoKind(repo) {
  if (!repo.error) return "ok";
  if (!repo.onboarded && /^folder missing/i.test(repo.error)) return "missing";
  if (!repo.onboarded) return "not-onboarded";
  return "unreadable";
}

// Task states, grouped into the words a person scanning the board uses.
const GROUPS = [
  ["in progress", ["IN_PROGRESS", "RETRYING"]],
  ["in review", ["IMPLEMENTATION_READY", "REVIEW", "QA", "SECURITY_REVIEW", "INTEGRATION"]],
  ["ready", ["READY", "PLANNED"]],
  ["blocked", ["BLOCKED", "WAITING", "ESCALATED", "FAILED"]],
  ["done", ["DONE", "MERGED"]],
];

export function taskCounts(counts) {
  const seen = new Set();
  const out = [];
  for (const [label, states] of GROUPS) {
    const n = states.reduce((sum, s) => sum + (counts[s] || 0), 0);
    states.forEach((s) => seen.add(s));
    if (n) out.push(`${n} ${label}`);
  }
  const other = Object.entries(counts).filter(([s]) => !seen.has(s)).reduce((sum, [, n]) => sum + n, 0);
  if (other) out.push(`${other} other`);
  return out.join(", ");
}

// Blocking first, then stalled workers, then most recent activity. Array.sort is
// stable, so repos that tie keep the registry order.
export function sortRepos(repos, stuckByRepo) {
  const when = (r) => Date.parse(r.last_activity) || 0;
  return [...repos].sort((a, b) =>
    (Number(b.blocking_escalations > 0) - Number(a.blocking_escalations > 0))
    || (Number((stuckByRepo.get(b.id) || 0) > 0) - Number((stuckByRepo.get(a.id) || 0) > 0))
    || (when(b) - when(a)));
}

const HEAD = ["Repo", "Workers", "Tasks", "Blocking", "Last activity", "Settled today", "Flag"];

export function render(root, data, ctx) {
  ensureStyles();
  const stuck = new Map();
  for (const a of data.agents) if (a.flag === "STUCK") stuck.set(a.repo_id, (stuck.get(a.repo_id) || 0) + 1);
  const parts = [h("h1", { tabindex: "-1" }, "Board")];

  if (!data.repos.length) {
    parts.push(h("p", { class: "empty" }, "No repos yet."),
      h("p", { class: "muted" }, "Open the terminal app inside an onboarded repo and it will appear here."),
      h("p", { class: "muted" }, `Last checked ${ctx.lastChecked()}`));
    root.replaceChildren(...parts);
    return;
  }

  const spend = data.repos.reduce((n, r) => n + (r.settled_spend_today || 0), 0);
  parts.push(h("p", { class: "muted" }, `${money(spend)} settled today across all repos`));
  if (data.repos.length === 1) {
    parts.push(h("p", { class: "muted" }, "Add more repos by opening the app in them."));
  }

  const focusKey = document.activeElement?.dataset?.fkey;
  const rows = sortRepos(data.repos, stuck).map((repo) => row(repo, data, stuck.get(repo.id) || 0, ctx));
  parts.push(h("table", { class: "grid board" },
    h("caption", { class: "sr-only" }, "Repos, most urgent first"),
    h("thead", null, h("tr", null, HEAD.map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", null, rows)));
  root.replaceChildren(...parts);
  if (focusKey) root.querySelector(`[data-fkey="${CSS.escape(focusKey)}"]`)?.focus();
}

function row(repo, data, stuckCount, ctx) {
  const kind = repoKind(repo);
  const loading = !repo.read_at;
  const down = kind !== "ok";           // numbers are empty: nothing real to show
  const dim = kind === "missing" || kind === "not-onboarded";
  const blocking = repo.blocking_escalations || 0;
  const hot = blocking > 0 || stuckCount > 0;
  const cell = (v, cls) => h("td", { class: cls || false }, loading ? "…" : down ? "—" : v);

  const name = repo.onboarded && !loading
    ? h("button", { type: "button", class: "linkish", "data-fkey": `repo:${repo.id}`,
                    onclick: () => ctx.navigate("pipeline", { repo_id: repo.id }) }, repo.name)
    : h("span", null, repo.name);

  const reason = kind === "missing" ? "missing"
    : kind === "not-onboarded" ? "not onboarded"
    : kind === "unreadable" ? `unreadable: ${repo.error}` : null;

  const first = h("th", { scope: "row" },
    name,
    h("span", { class: "meta" },
      h("span", { class: "mono path" }, repo.repo),
      reason && h("span", { class: kind === "unreadable" ? "bad" : false }, reason),
      kind === "not-onboarded" && h("span", null, "Run company onboard in that folder"),
      !loading && h("span", null, `read ${ageText(staleSeconds(repo, data.generated_at))} ago`),
      staleTag(repo, data.generated_at)));

  const cls = [dim ? "dim" : "", kind === "unreadable" ? "grey" : "", hot ? "hot" : ""].filter(Boolean).join(" ");
  return h("tr", { class: cls || false },
    first,
    cell(String(repo.running_workers || 0)),
    cell(taskCounts(repo.counts_by_state || {}) || "none yet"),
    cell(blocking ? `${blocking} open` : "0", blocking ? "bad" : false),
    loading || down || !repo.last_activity
      ? cell("none yet")
      : h("td", { "data-ago": repo.last_activity }, `${ageText(secondsSince(repo.last_activity) ?? 0)} ago`),
    cell(money(repo.settled_spend_today)),
    h("td", { class: stuckCount ? "bad" : false }, loading || down ? "" : stuckCount ? `STUCK ${stuckCount}` : ""));
}
