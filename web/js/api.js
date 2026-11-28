// Connection to the server: REST helpers + one WebSocket with auto-reconnect + a tiny event bus.
//
//   api.on("telemetry", t => ...)   every frame (~30/s)
//   api.on("status", s => ...)      backend / busy changes
//   api.on("log", entry => ...)     server log lines
//   api.send({type: "stop"})        command (see server/main.py handlers)
//   api.latest                      most recent telemetry frame

const listeners = new Map();
let ws = null, retry = 500, logSeq = 0, boot = null;
const emitLogs = (logs, extra) => {
  for (const l of logs) {
    if (l.seq <= logSeq) continue;   // already shown (history and live frames overlap on connect)
    logSeq = l.seq;
    api.emit("log", extra ? { ...l, ...extra } : l);
  }
};

export const api = {
  latest: null,
  status: null,
  info: null,

  on(type, fn) {
    if (!listeners.has(type)) listeners.set(type, new Set());
    listeners.get(type).add(fn);
    return () => listeners.get(type).delete(fn);
  },
  emit(type, data) { for (const fn of listeners.get(type) || []) fn(data); },

  send(msg) {
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
    else api.emit("error", "Not connected to the server");
  },

  async get(path) { return request("GET", path); },
  async post(path, body) { return request("POST", path, body); },
  async put(path, body) { return request("PUT", path, body); },
  async del(path) { return request("DELETE", path); },

  connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => { retry = 500; api.emit("connection", true); };
    ws.onclose = (ev) => {
      api.emit("connection", false);
      if (ev.code === 4401) return api.emit("unauthorized");
      const again = () => { setTimeout(() => api.connect(), retry); retry = Math.min(retry * 2, 5000); };
      // After a server restart the old login is refused, but the browser only reports a generic
      // close. Ask: if the login is gone, show the PIN screen instead of "Reconnecting" forever.
      fetch("/api/info", { credentials: "same-origin" })
        .then((r) => (r.status === 401 ? api.emit("unauthorized") : again()), again);
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "telemetry") {
        api.latest = msg;
        setStatus(msg.status);
        emitLogs(msg.logs);
        api.emit("telemetry", msg);
      } else if (msg.type === "hello") {
        setStatus(msg.status);
        if (msg.boot !== boot) { boot = msg.boot; logSeq = 0; }   // server restarted: numbering began again
        emitLogs(msg.logs, { replay: true });   // history: shown, not acted on
      } else if (msg.type === "error") {
        api.emit("error", msg.message);
      }
    };
  },
};

function setStatus(s) {
  const changed = JSON.stringify(s) !== JSON.stringify(api.status);
  api.status = s;
  if (changed) api.emit("status", s);
}

async function request(method, path, body) {
  const res = await fetch(path, {
    method, credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) { api.emit("unauthorized"); throw new Error("Log in first"); }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  const type = res.headers.get("content-type") || "";
  return type.includes("json") ? res.json() : res.arrayBuffer();
}
