// App shell: login, top bar, STOP, and the panel system.
//
// To add a feature: write web/js/panels/<name>.js exporting
//   export default { id, title, slot: "side" | "bottom", mount(el, ctx) }
// and add it to PANELS below. To remove one, delete its line.
import { api } from "./api.js";
import { h, toast } from "./ui.js";
import { isHebrew, setLang, startTranslating } from "./i18n.js";

import robot from "./panels/robot.js";
import gestures from "./panels/gestures.js";
import editor from "./panels/editor.js";
import joints from "./panels/joints.js";
import teleop from "./panels/teleop.js";
import walk from "./panels/walk.js";
import moves from "./panels/moves.js";
import voice from "./panels/voice.js";
import charts from "./panels/charts.js";

const PANELS = [robot, gestures, editor, joints, teleop, walk, moves, voice, charts];

const $ = (id) => document.getElementById(id);

// Handy in the browser console: r1.api.latest.joints, r1.api.send({type: "run_gesture", id: "py:wave"})
window.r1 = { api };

async function start() {
  startTranslating();   // Hebrew: right-to-left, every text translated as it appears
  const langBtn = $("lang");
  langBtn.textContent = isHebrew ? "English" : "עברית";
  langBtn.lang = isHebrew ? "en" : "he";
  langBtn.title = isHebrew ? "Switch to English" : "החלפה לעברית";
  langBtn.onclick = () => setLang(isHebrew ? "en" : "he");
  try {
    api.info = await api.get("/api/info");
  } catch {
    return showLogin();
  }
  $("login").hidden = true;
  api.connect();
  wireTopBar();
  mountPanels();
  // three.js is 1.3 MB: load it only after login, so the PIN screen and panels appear at once
  import("./viewer3d.js")
    .then(({ createViewer }) => createViewer($("viewer"), $("viewer-msg")))
    .catch((e) => { $("viewer-msg").textContent = "The 3D view couldn't start: " + e.message; });
}

function showLogin() {
  $("login").hidden = false;
  $("pin").focus();
  $("login-form").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await api.post("/api/login", { pin: $("pin").value.trim() });
      location.reload();
    } catch (e) {
      $("login-error").textContent = e.message;
      $("pin").select();   // typing again replaces the wrong PIN
    }
  };
}

function wireTopBar() {
  const stopBtn = $("stop");
  const stop = () => {
    api.send({ type: "stop" });
    api.emit("stop");                               // panels drop whatever they're streaming
    stopBtn.classList.add("pressed");               // visible feedback, also when triggered by Esc
    setTimeout(() => stopBtn.classList.remove("pressed"), 160);
  };
  stopBtn.onclick = stop;
  window.addEventListener("keydown", (e) => { if (e.key === "Escape") stop(); });

  // "Connected" = this page ↔ r1-web. On a real robot it also needs the robot ↔ r1-web link,
  // which telemetry reports: a pulled cable or a robot that stopped answering shows here.
  let pageUp = false, robotUp = true, robotError = null;
  const showConn = () => {
    const ok = pageUp && robotUp && !robotError;
    $("conn").textContent = !pageUp ? "Reconnecting" : robotError ? "Robot control error" : robotUp ? "Connected" : "Robot not responding";
    $("conn").title = robotError || "";
    $("conn").className = "pill " + (ok ? "ok" : "bad");
  };
  api.on("connection", (up) => { pageUp = up; showConn(); });

  // Motor temperature: amber when one is warm, red when one is too hot (the server then refuses
  // new motions). The badge names the hottest motor; hover for the full list.
  let heatKey = "";
  api.on("telemetry", (t) => {
    const heat = t.heat || { level: "ok", motors: [] };
    const shown = heat.motors.filter((m) => m.level !== "cooling");
    const key = heat.level + shown.map((m) => m.name + m.temp).join();
    if (key === heatKey) return;
    heatKey = key;
    const el = $("heat"), top = shown[0];
    el.hidden = heat.level === "ok";
    if (!top) return;
    const more = shown.length > 1 ? ` +${shown.length - 1}` : "";
    const name = top.label[0].toUpperCase() + top.label.slice(1);
    el.textContent = heat.level === "hot" ? `${name} too hot ${top.temp}°C${more}` : `${name} warm ${top.temp}°C${more}`;
    el.className = "pill " + heat.level;
    el.title = (heat.level === "hot" ? "Stop and let the motors cool down. New motions are refused until then.\n"
      : "Give the motors a break soon.\n") + shown.map((m) => `${m.label}: ${m.temp}°C`).join("\n");
  });
  api.on("telemetry", (t) => {
    const up = t.status.simulated || !!t.connected, err = t.status.robot_error || null;
    if (up !== robotUp || err !== robotError) { robotUp = up; robotError = err; showConn(); }
  });
  api.on("status", (s) => {
    $("backend-label").textContent = s.backend_label + (s.arm_control ? " · arm control on" : "");
    $("backend-label").hidden = !s.backend_label;
    $("safe").hidden = !(s.joint_control && s.safety?.enabled);
    $("safe").textContent = `Safety mode ${Math.round(s.safety?.max_speed_deg ?? 0)}°/s`;
    $("busy").hidden = !s.busy;
    $("busy").textContent = s.busy ? `Running ${s.busy}` : "";
  });
  api.on("error", (m) => toast(m, "error"));
  // Failures that happen in the background (a move the robot refused, a sound that failed) are
  // logged, not answered: pop them up too, or the click looks like it did nothing
  api.on("log", (e) => { if (e.level === "error" && !e.replay && !e.quiet) toast(e.msg, "error"); });
  api.on("unauthorized", () => location.reload());
}

function mountPanels() {
  const tabs = $("tabs");
  const side = $("slot-side");
  const ctx = { api, toast, showPanel: null };
  const views = new Map();

  const showPanel = (id) => {
    for (const [pid, { el, btn }] of views) {
      el.hidden = pid !== id;
      btn.classList.toggle("active", pid === id);
    }
    try { localStorage.setItem("r1.tab", id); } catch {}
  };
  ctx.showPanel = showPanel;

  for (const p of PANELS) {
    const el = h("div.panel", { id: "panel-" + p.id });
    if (p.slot === "bottom") {
      $("slot-bottom").append(el);
    } else {
      const btn = h("button", { onclick: () => showPanel(p.id) }, p.title);
      tabs.append(btn);
      side.append(el);
      views.set(p.id, { el, btn });
    }
    try { p.mount(el, ctx); }
    catch (e) { el.append(h("div.warnbox", {}, `${p.title} failed to load: ${e.message}`)); console.error(e); }
  }
  let saved = null;
  try { saved = localStorage.getItem("r1.tab"); } catch {}
  showPanel(views.has(saved) ? saved : PANELS[0].id);
}

start();
