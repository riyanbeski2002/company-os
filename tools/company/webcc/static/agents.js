// The Agents screen (WEB-FLOW §2): a list, STUCK first. Names come from the server
// and are stable per actor (the one allowed personality touch: Phase C reuses them).
import { h } from "/static/api.js";
import { ensureStyles, repoKind, staleTag } from "/static/board.js";

const PHASES = new Set(["reviewing", "waiting", "working"]);
const RANK = { STUCK: 0, EARLY: 1 };

// STUCK, then EARLY, then the rest. Array.sort is stable, so equal rows keep the
// server's order (per repo, registry order) and a name never jumps between polls.
export function sortAgents(agents) {
  return [...agents].sort((a, b) => (RANK[a.flag] ?? 2) - (RANK[b.flag] ?? 2));
}

export function duration(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

export function render(root, data, ctx) {
  ensureStyles();
  const repos = new Map(data.repos.map((r) => [r.id, r]));
  const parts = [h("h1", { tabindex: "-1" }, "Agents")];

  // A repo we could not read may have workers we cannot see: say so, never drop it quietly.
  for (const repo of data.repos.filter((r) => repoKind(r) === "unreadable")) {
    parts.push(h("p", { class: "banner", role: "alert" },
      `Cannot read ${repo.name}: ${repo.error}. Its agents may be missing.`));
  }

  const agents = sortAgents(data.agents);
  if (!agents.length) {
    const idle = data.repos.filter((r) => repoKind(r) === "ok").map((r) => r.name);
    parts.push(h("p", { class: "empty" }, "No agents running."),
      idle.length ? h("p", { class: "muted" }, `Idle repos: ${idle.join(", ")}`) : null,
      h("p", { class: "muted" }, `Last checked ${ctx.lastChecked()}`));
  } else {
    const stuck = agents.filter((a) => a.flag === "STUCK").length;
    parts.push(h("p", { class: stuck ? "bad" : "muted" },
      stuck ? `${stuck} stuck of ${agents.length} running` : `${agents.length} running, none stuck`),
      h("ul", { class: "list agents" }, agents.map((a) => row(a, repos.get(a.repo_id), data))));
  }
  root.replaceChildren(...parts.filter(Boolean));
}

function row(a, repo, data) {
  const phase = PHASES.has(a.phase) ? a.phase : "unknown";
  return h("li", { class: `item agent${a.flag === "STUCK" ? " hot" : ""}` },
    h("div", { class: "main" },
      h("p", { class: "who" }, h("strong", null, a.name), h("span", { class: "muted" }, ` ${a.role}`)),
      h("p", { class: "meta" },
        h("span", null, repo ? repo.name : a.repo),
        repo && staleTag(repo, data.generated_at),
        h("span", null, a.task ? `${a.task}${a.task_title ? ` ${a.task_title}` : ""}` : "no task"),
        h("span", null, `phase ${phase}`),
        h("span", null, `running ${duration(a.elapsed_s)}`),
        h("span", null, "spend —"))),
    a.flag === "STUCK" ? h("p", { class: "bad flag" }, "STUCK")
      : a.flag === "EARLY" ? h("p", { class: "tag flag" }, "EARLY") : null);
}
