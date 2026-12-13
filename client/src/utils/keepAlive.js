/**
 * Keep-alive ping for the Render free tier backend.
 * Render spins down free services after 15 minutes of inactivity.
 * Pinging every 14 minutes keeps it awake as long as anyone has the app open.
 */

const PING_INTERVAL_MS = 14 * 60 * 1000; // 14 minutes
const HEALTH_URL = '/api/health/';

function ping() {
  fetch(HEALTH_URL, { method: 'GET', credentials: 'same-origin' })
    .then((r) => {
      if (r.ok) console.debug('[keep-alive] backend is awake');
    })
    .catch(() => {
      console.debug('[keep-alive] ping failed — backend may be sleeping');
    });
}

/**
 * Start the keep-alive interval.
 * Call once from main.jsx — safe to call multiple times (guards against double-start).
 */
let started = false;
export function startKeepAlive() {
  if (started) return;
  started = true;
  // Ping immediately on startup, then every 14 minutes
  ping();
  setInterval(ping, PING_INTERVAL_MS);
}
