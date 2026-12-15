// Network layer and the one DOM helper every screen shares.
// Same-origin only: relative URLs, no CORS. The token is read once from the URL
// fragment (#t=<token>), held in memory, and sent only as X-Company-Token on POST.

let token = null;

export function readToken(hash = location.hash) {
  const m = /(?:^#|&)t=([^&]+)/.exec(hash);
  token = m ? decodeURIComponent(m[1]) : null;
  return token;
}

export const hasToken = () => token !== null;

// A failed call. status 0 means the server could not be reached at all.
export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function readError(res) {
  try {
    const body = await res.json();
    if (body && typeof body.error === "string") return body.error;
  } catch (_) { /* not JSON */ }
  return `${res.status} ${res.statusText}`.trim();
}

let etag = null;

// Resolves to the payload, or to null when the server answered 304 (nothing changed).
export async function getPortfolio() {
  let res;
  try {
    res = await fetch("/api/portfolio", {
      cache: "no-store",
      headers: etag ? { "If-None-Match": etag } : {},
    });
  } catch (_) {
    throw new ApiError(0, "The server is not reachable");
  }
  if (res.status === 304) return null;
  if (!res.ok) throw new ApiError(res.status, await readError(res));
  const body = await res.json();
  etag = res.headers.get("ETag");
  return body;
}

// POST /api/resolve. The client sends ids and the option's text, never argv.
export async function resolve(repoId, escId, option, dryRun) {
  if (!token) throw new ApiError(403, "This page has no token. Open the link that `company web` printed.");
  let res;
  try {
    res = await fetch("/api/resolve", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Company-Token": token },
      body: JSON.stringify({ repo_id: repoId, esc_id: escId, option, dry_run: dryRun }),
    });
  } catch (_) {
    throw new ApiError(0, "The server is not reachable");
  }
  if (!res.ok) throw new ApiError(res.status, await readError(res));
  return res.json();
}

// Builds an element. Every string child goes in as a text node, so worker text can
// never become markup; nothing in this client parses a string as markup.
// h("button", {class: "x", onclick: fn, disabled: true}, "Label", otherNode)
export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === false || value == null) continue;
    if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (key === "text") node.textContent = value;
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}
