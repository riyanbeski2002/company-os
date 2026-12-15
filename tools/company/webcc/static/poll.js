// Polling and time helpers. Polls every 3s while the tab is visible, stops when it
// is hidden, and fetches once when it becomes visible again.

export const INTERVAL_MS = 3000;
// The server re-reads every repo at least every 30s, so a read older than this is
// not just waiting for its next safety refresh.
export const STALE_AFTER_S = 45;

// fetchOnce(): Promise<void> (it reports through its own callbacks).
// doc and timers are parameters so the logic can be exercised without a browser.
export function createPoller(fetchOnce, { doc = document, setTimer = setTimeout,
                                          clearTimer = clearTimeout, interval = INTERVAL_MS } = {}) {
  let timer = null;
  let running = false;
  let inflight = false;

  async function tick() {
    timer = null;
    if (doc.hidden || !running) return;
    if (!inflight) {
      inflight = true;
      try { await fetchOnce(); } finally { inflight = false; }
    }
    if (running && !doc.hidden && timer === null) timer = setTimer(tick, interval);
  }

  function onVisibility() {
    if (!running) return;
    if (doc.hidden) {
      if (timer !== null) { clearTimer(timer); timer = null; }
    } else if (timer === null) {
      tick(); // one fetch right away; the loop continues from there
    }
  }

  return {
    start() {
      if (running) return;
      running = true;
      doc.addEventListener("visibilitychange", onVisibility);
      tick();
    },
    stop() {
      running = false;
      doc.removeEventListener("visibilitychange", onVisibility);
      if (timer !== null) { clearTimer(timer); timer = null; }
    },
    // Fetch now (after a resolve), without waiting for the next tick.
    async refresh() {
      if (timer !== null) { clearTimer(timer); timer = null; }
      await tick();
    },
  };
}

const parse = (iso) => Date.parse(iso);

// Seconds the server's view of a repo lags behind the payload it was served in.
export function staleSeconds(repo, generatedAt) {
  const read = parse(repo.read_at), made = parse(generatedAt);
  if (Number.isNaN(read) || Number.isNaN(made)) return 0;
  return Math.max(0, Math.round((made - read) / 1000));
}

export const isStale = (repo, generatedAt) => staleSeconds(repo, generatedAt) > STALE_AFTER_S;

// "4s", "3m", "2h", "5d": the one coarse unit a row needs.
export function ageText(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

export function secondsSince(iso, now = Date.now()) {
  const t = parse(iso);
  return Number.isNaN(t) ? null : (now - t) / 1000;
}
