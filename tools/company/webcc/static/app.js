// The shell: header (summary line, freshness, nav, menu), screen routing, polling.
// Screens are modules that export render(root, data, ctx). Needs you lives in
// needs.js; Board, Agents and Pipeline are loaded on demand from their own files and
// show a plain notice until they exist.
import { ApiError, getPortfolio, h, readToken } from "/static/api.js";
import { ageText, createPoller } from "/static/poll.js";
import { renderLoading, renderNeeds, tickAges } from "/static/needs.js";

const NAV = [
  { name: "needs", label: "Needs you" },
  { name: "board", label: "Board" },
  { name: "agents", label: "Agents" },
];
const MODULES = { board: "/static/board.js", agents: "/static/agents.js", pipeline: "/static/pipeline.js" };

const app = {
  data: null,        // the last payload
  okAt: null,        // Date.now() of the last successful poll
  error: null,       // ApiError from the latest poll, or null
  route: null,       // { name, params }; null until the landing is decided
};

const $ = (id) => document.getElementById(id);
const main = $("main");

const ctx = {
  navigate(name, params = {}) { go({ name, params }, true); },
  refresh: () => poller.refresh(),
  notify,
  lastChecked: () => (app.okAt ? new Date(app.okAt).toLocaleTimeString() : "not yet"),
};

// ---- header -------------------------------------------------------------------

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function paintSummary() {
  const d = app.data;
  const summary = $("summary");
  if (!d) { summary.textContent = ""; return; }
  const sum = (key) => d.repos.reduce((n, r) => n + (r[key] || 0), 0);
  summary.textContent = [plural(d.repos.length, "repo"), `${sum("blocking_escalations")} blocking`,
                         plural(sum("running_workers"), "worker")].join(", ");
}

function paintFreshness() {
  const el = $("freshness");
  if (app.okAt === null) { el.textContent = app.error ? "Not connected" : "Connecting"; el.className = "muted"; return; }
  const ago = ageText((Date.now() - app.okAt) / 1000);
  el.className = app.error ? "warn" : "muted";
  el.textContent = app.error ? `Server not responding, data from ${ago} ago` : `Updated ${ago} ago`;
}

function paintNav() {
  const open = app.data ? app.data.inbox.length : 0;
  const active = app.route?.name === "pipeline" ? "board" : app.route?.name;
  const nav = $("nav");
  nav.replaceChildren(...NAV.map(({ name, label }) => h("button", {
    type: "button", class: "navlink", "aria-current": active === name ? "page" : false,
    onclick: () => go({ name, params: {} }, true),
  }, label, name === "needs" && open > 0 && h("span", { class: "count" }, ` ${open}`))));
  document.title = `${open > 0 ? `(${open}) ` : ""}Company`;
}

function paintMenuInfo() {
  const d = app.data;
  $("about").textContent = d
    ? `Data version ${d.version}, generated ${new Date(d.generated_at).toLocaleTimeString()}, served from ${location.host}`
    : `Served from ${location.host}`;
}

function notify(text) {
  const box = $("notice");
  box.replaceChildren(h("span", null, text),
    h("button", { type: "button", class: "btn quiet", onclick: () => box.replaceChildren() }, "Dismiss"));
}

// ---- screens ------------------------------------------------------------------

function go(route, focus) {
  app.route = route;
  paintNav();
  draw();
  if (focus) main.querySelector("h1")?.focus();
}

async function draw() {
  const route = app.route;
  if (app.data === null) {
    if (app.error) return drawError();
    return renderLoading(main);
  }
  if (route.name === "needs") return renderNeeds(main, app.data, { ...ctx, params: route.params });
  const path = MODULES[route.name];
  let mod = null;
  try { mod = path ? await import(path) : null; } catch (_) { /* not installed */ }
  if (app.route !== route) return; // the user moved on while the module loaded
  if (mod && typeof mod.render === "function") return mod.render(main, app.data, { ...ctx, params: route.params });
  main.replaceChildren(h("h1", { tabindex: "-1" }, NAV.find((n) => n.name === route.name)?.label || "Not found"),
    h("p", { class: "muted" }, "This screen is not part of this build yet."));
}

function drawError() {
  const e = app.error;
  main.replaceChildren(h("h1", { tabindex: "-1" }, "Cannot load the portfolio"),
    h("p", { class: "banner", role: "alert" }, e.message),
    h("button", { type: "button", class: "btn primary", onclick: () => poller.refresh() }, "Try again"));
}

// ---- polling ------------------------------------------------------------------

async function fetchOnce() {
  try {
    const data = await getPortfolio();
    app.error = null;
    app.okAt = Date.now();
    if (data) {
      const first = app.data === null;
      app.data = data;
      if (first && app.route === null) app.route = { name: data.inbox.length ? "needs" : "board", params: {} };
      paintSummary(); paintNav(); paintMenuInfo();
      await draw();
    } // a 304 follows a 200 this page already drew: nothing to redraw
  } catch (err) {
    app.error = err instanceof ApiError ? err : new ApiError(0, String(err));
    if (app.data === null) await draw();
  }
  paintFreshness();
}

const poller = createPoller(fetchOnce);

// ---- menu ---------------------------------------------------------------------

const menu = $("menu");
document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.open = false; });
menu.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && menu.open) { menu.open = false; menu.querySelector("summary").focus(); }
});

// ---- start --------------------------------------------------------------------

readToken();
app.route = null;
renderLoading(main);
paintNav(); paintFreshness(); paintMenuInfo();
setInterval(() => {
  if (document.hidden) return;
  paintFreshness();
  tickAges(main);
}, 1000);
poller.start();
