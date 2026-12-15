// The Needs-you screen and the resolve dialog (WEB-FLOW §2).
// Everything worker-written (need, detail, options, commands, names) goes through
// h(), which only ever creates text nodes.
import { h, resolve, ApiError, hasToken } from "/static/api.js";
import { ageText, isStale, secondsSince, staleSeconds } from "/static/poll.js";

// Blocking first, then oldest. The server already sends this order; sorting again
// keeps the screen right if that ever changes.
export function sortInbox(inbox) {
  const when = (item) => Date.parse(item.esc.raised_at) || 0;
  return [...inbox].sort((a, b) =>
    (Number(Boolean(b.esc.blocking)) - Number(Boolean(a.esc.blocking))) || (when(a) - when(b)));
}

const raisedText = (iso) => `raised ${ageText(secondsSince(iso) ?? 0)} ago`;

// Called every second by the shell: ages move on without re-rendering the list.
export function tickAges(root) {
  for (const el of root.querySelectorAll("[data-raised]")) el.textContent = raisedText(el.dataset.raised);
}

const keyOf = (item) => `${item.repo_id}:${item.esc.id}`;

// Which rows the user has opened or closed. A row with no entry follows the default:
// open only for the top item.
const folds = new Map();

export function renderLoading(root) {
  root.replaceChildren(
    h("h1", { tabindex: "-1" }, "Needs you"),
    h("div", { "aria-busy": "true" },
      h("p", { class: "sr-only", role: "status" }, "Loading"),
      h("ul", { class: "list skeleton", "aria-hidden": "true" },
        [0, 1, 2].map(() => h("li", { class: "item" },
          h("span", { class: "sk wide" }), h("span", { class: "sk narrow" }))))));
}

export function renderNeeds(root, data, ctx) {
  const focusKey = document.activeElement?.dataset?.fkey;
  const items = sortInbox(data.inbox);
  const repos = new Map(data.repos.map((r) => [r.id, r]));
  const parts = [h("h1", { tabindex: "-1" }, "Needs you")];

  for (const repo of data.repos.filter((r) => r.error)) {
    parts.push(h("p", { class: "banner", role: "alert" },
      `Cannot read ${repo.name}: ${repo.error}. Its items may be missing or out of date.`));
  }
  if (!hasToken() && items.length) {
    parts.push(h("p", { class: "banner", role: "alert" },
      "This page has no token, so nothing can be resolved from here. Open the link that `company web` printed."));
  }

  if (!items.length) {
    parts.push(h("p", { class: "empty" }, "Nothing needs you"),
      h("p", { class: "muted" }, `Last checked ${ctx.lastChecked()}`));
  } else {
    const top = items[0];
    const group = (title, list) => list.length && [
      h("h2", null, title),
      h("ul", { class: "list" }, list.map((item) => row(item, repos.get(item.repo_id), item === top, data, ctx))),
    ];
    parts.push(group("Blocking", items.filter((i) => i.esc.blocking)),
      group("Not blocking", items.filter((i) => !i.esc.blocking)));
  }
  root.replaceChildren(...parts.flat().filter(Boolean));
  if (focusKey) root.querySelector(`[data-fkey="${CSS.escape(focusKey)}"]`)?.focus();
  syncDialog(data);
}

function row(item, repo, isTop, data, ctx) {
  const { esc } = item;
  const key = keyOf(item);
  const open = folds.get(key) ?? isTop;
  const canResolve = Array.isArray(esc.options) && esc.options.length > 0;
  const stale = repo && isStale(repo, data.generated_at);

  const details = h("details", { open },
    h("summary", {
      "data-fkey": `sum:${key}`,
      onclick: () => folds.set(key, !details.open),
    }, "Details"),
    h("dl", { class: "facts" },
      esc.detail && [h("dt", null, "Detail"), h("dd", { class: "prose" }, esc.detail)],
      canResolve && [h("dt", null, "Options"),
        h("dd", null, h("ul", { class: "plain" }, esc.options.map((o) => h("li", null, o))))],
      esc.commands?.length && [h("dt", null, "Commands"),
        h("dd", null, esc.commands.map((c) => h("pre", { class: "mono" }, c)))],
      h("dt", null, "Raised by"), h("dd", null, esc.raised_by || "unknown"),
      h("dt", null, "Escalation"), h("dd", null, esc.id),
      repo && [h("dt", null, "Repo path"), h("dd", { class: "mono" }, repo.repo)]));

  return h("li", { class: "item" },
    h("div", { class: "main" },
      h("p", { class: "need" }, esc.need),
      h("p", { class: "meta" },
        h("span", null, item.repo ? (repo?.name || item.repo) : ""),
        stale && h("span", { class: "tag" }, `stale ${ageText(staleSeconds(repo, data.generated_at))}`),
        h("span", null, esc.kind),
        esc.task && h("span", null, esc.task),
        h("span", { "data-raised": esc.raised_at }, raisedText(esc.raised_at)))),
    canResolve
      ? h("button", {
          type: "button",
          class: isTop ? "btn primary" : "btn",
          "data-fkey": `resolve:${key}`,
          disabled: !hasToken(),
          onclick: () => openResolve(item, repo, ctx),
        }, "Resolve")
      : h("p", { class: "muted action-note" }, "Resolve from the terminal"),
    h("div", { class: "fold" }, details));
}

// ---- the resolve dialog -------------------------------------------------------

let dlg = null;  // the live dialog's state, or null when closed

function shellQuote(arg) {
  return /^[\w@%+=:,./-]+$/.test(arg) ? arg : `'${arg.replaceAll("'", "'\\''")}'`;
}

function openResolve(item, repo, ctx) {
  const dialog = document.getElementById("resolve-dialog");
  const { esc } = item;
  const options = esc.options;
  const title = h("h2", { id: "resolve-title" }, `Resolve ${esc.id}`);
  const status = h("p", { class: "dlg-status", role: "alert" });
  const where = h("p", { class: "mono dlg-cwd" });
  const argv = h("pre", { class: "mono dlg-argv" });
  const preview = h("div", { "aria-live": "polite" }, where, argv);
  const output = h("details", { class: "dlg-output", hidden: true },
    h("summary", null, "Output"), h("pre", { class: "mono" }));
  const cancel = h("button", { type: "button", class: "btn", onclick: () => close() }, "Cancel");
  const run = h("button", { type: "button", class: "btn primary", onclick: () => run_() }, "Run");

  const state = { item, option: options.length === 1 ? options[0] : null, phase: "choose",
                  argv: null, cwd: null, message: "", output: "", seq: 0, ctx };
  dlg = { state, dialog, paint };

  const radios = options.map((opt) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "resolve-option", value: opt,
                 checked: options.length === 1, onchange: () => choose(opt) }), opt));

  dialog.setAttribute("aria-labelledby", "resolve-title");
  dialog.replaceChildren(
    title,
    h("p", { class: "prose" }, esc.need),
    h("p", { class: "muted" }, `${repo?.name || item.repo}${esc.task ? `, task ${esc.task}` : ""}`),
    h("fieldset", { class: "options" }, h("legend", null, "Option"), radios),
    preview, status, output,
    h("div", { class: "buttons" }, cancel, run));
  dialog.addEventListener("cancel", onCancel);
  dialog.addEventListener("close", onClosed, { once: true });
  paint();
  dialog.showModal();
  if (state.option) choose(state.option);

  function paint() {
    const s = state;
    cancel.disabled = s.phase === "running";
    cancel.textContent = s.phase === "gone" ? "Close" : "Cancel";
    run.disabled = !(s.phase === "ready");
    for (const input of dialog.querySelectorAll("input")) {
      input.disabled = s.phase === "running" || s.phase === "gone";
    }
    run.setAttribute("aria-busy", String(s.phase === "running"));
    run.replaceChildren(...(s.phase === "running"
      ? [h("span", { class: "spinner", "aria-hidden": "true" }), "Running"] : ["Run"]));
    where.textContent = s.cwd ? `cwd ${s.cwd}` : "";
    argv.textContent = s.argv ? s.argv.map(shellQuote).join(" ")
      : s.phase === "loading" ? "Checking the command"
      : "Choose an option to see the command that will run.";
    status.textContent = s.message;
    output.hidden = !s.output;
    output.querySelector("pre").textContent = s.output;
  }

  async function choose(opt) {
    const s = state;
    s.option = opt; s.argv = null; s.cwd = null; s.message = ""; s.output = "";
    s.phase = "loading"; paint();
    const mine = ++s.seq;
    try {
      const plan = await resolve(item.repo_id, esc.id, opt, true);
      if (mine !== s.seq || dlg?.state !== s) return;
      s.argv = plan.argv; s.cwd = plan.cwd; s.phase = "ready";
    } catch (err) {
      if (mine !== s.seq || dlg?.state !== s) return;
      fail(err);
    }
    paint();
  }

  async function run_() {
    const s = state;
    if (s.phase !== "ready") return; // locked while running, and until a plan is shown
    s.phase = "running"; s.message = ""; s.output = ""; paint();
    try {
      const out = await resolve(item.repo_id, esc.id, s.option, false);
      if (out.ok) {
        s.phase = "done";
        ctx.notify(`Resolved ${esc.id} in ${repo?.name || item.repo}: ${out.last_line || "done"}`);
        close(true);
        ctx.refresh();
        return;
      }
      s.phase = "ready"; // a failing verb can be retried or cancelled
      s.message = `Failed (exit ${out.exit}): ${out.last_line || "no output"}`;
      s.output = out.last_line || "";
      ctx.refresh();
    } catch (err) {
      fail(err);
    }
    paint();
  }

  function fail(err) {
    const s = state;
    const text = err instanceof ApiError ? err.message : String(err);
    if (err instanceof ApiError && err.status === 404) {
      s.phase = "gone";
      s.message = `${text}. It is no longer open; the list has been refreshed.`;
      ctx.refresh();
    } else {
      s.phase = s.argv ? "ready" : "choose";
      s.message = err instanceof ApiError && err.status === 403
        ? `${text}. Resolving needs the token in this page's address.` : text;
    }
  }

  function onCancel(event) {
    if (state.phase === "running") event.preventDefault(); // Esc must not abandon a running verb
  }

  function close() {
    if (state.phase !== "running" && dialog.open) dialog.close();
  }

  function onClosed() {
    dialog.removeEventListener("cancel", onCancel);
    const back = document.querySelector(`[data-fkey="resolve:${keyOf(item)}"]`);
    dlg = null;
    if (back) back.focus();
    else document.getElementById("main")?.querySelector("h1")?.focus();
  }
}

// A poll finished while the dialog is open: if the item has vanished (resolved
// elsewhere), say so and keep Run locked.
function syncDialog(data) {
  if (!dlg) return;
  const { state, paint } = dlg;
  if (["running", "done", "gone"].includes(state.phase)) return;
  const still = data.inbox.some((i) => keyOf(i) === keyOf(state.item));
  if (!still) {
    state.phase = "gone";
    state.message = "This item is no longer open. It was resolved elsewhere.";
    paint();
  }
}

export function dialogIsOpen() {
  return dlg !== null;
}
