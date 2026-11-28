// Tiny DOM helpers shared by every panel.

/** h("button.btn.primary", {onclick}, "Text", child...) → element */
export function h(spec, attrs = {}, ...children) {
  const [tag, ...classes] = spec.split(".");
  const el = document.createElement(tag || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  // Neighbouring strings become one text node, so a sentence split over lines is translated whole (i18n.js)
  let text = null;
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    if (c instanceof Node) { text = null; el.append(c); }
    else if (text) text.nodeValue += String(c);
    else el.append((text = document.createTextNode(String(c))));
  }
  return el;
}

/**
 * A notice that says why something is unavailable and offers the fix as a button.
 * box.set(message, [buttonLabel, onClick]) shows it; box.set("") hides it.
 */
export function infobox() {
  const text = h("span");
  const btn = h("button.btn.small.primary", { hidden: true });
  const box = h("div.infobox", { hidden: true, role: "status" }, text, btn);
  box.set = (msg, [label, onclick] = []) => {
    box.hidden = !msg;
    text.textContent = msg || "";
    btn.hidden = !label;
    btn.textContent = label || "";
    btn.onclick = onclick || null;
  };
  return box;
}

/** The fix-it actions those notices offer. */
export const fixes = (api) => ({
  armControl: ["Turn arm control on", () => api.send({ type: "arm_control", on: true })],
  walkSim: ["Switch to Simulator: walking", () => api.send({ type: "backend", kind: "sim_walk" })],
  armControlOff: ["Turn arm control off", () => api.send({ type: "arm_control", on: false })],
});

/** Why moving joints is unavailable right now, with the fix ("" = available). */
export function jointsBlocked(api, s = api.status || api.info.status) {
  if (s.joint_control) return s.busy ? [`“${s.busy}” is running. Press STOP to take over.`] : [""];
  return ["The walking controller has the arms right now. Turn arm control on to move the arms, waist turn and head while it walks.",
    fixes(api).armControl];
}

export function toast(msg, kind = "info", ms = kind === "error" ? 7000 : 3500) {
  const box = document.getElementById("toasts");
  for (const old of box.children) if (old.textContent === msg) old.remove();   // the same message once
  const el = h("div.toast" + (kind === "error" ? ".error" : ""), { title: "Click to close", onclick: () => el.remove() }, msg);
  box.append(el);
  while (box.childElementCount > 4) box.firstChild.remove();   // a burst of errors can't fill the screen
  setTimeout(() => el.remove(), ms);
}

export const deg = (rad) => (rad * 180) / Math.PI;
export const rad = (d) => (d * Math.PI) / 180;

/** Radians → "12°", never "-0°". */
export const fmtDeg = (r, digits = 0) => `${(Number(deg(r).toFixed(digits)) || 0).toFixed(digits)}°`;

/** Call fn at most every `ms`, always delivering the latest arguments. */
export function throttle(fn, ms) {
  let last = 0, timer = null, pending = null;
  return (...args) => {
    pending = args;
    const wait = last + ms - Date.now();
    if (wait <= 0) { last = Date.now(); fn(...pending); pending = null; }
    else if (!timer) timer = setTimeout(() => { timer = null; last = Date.now(); if (pending) fn(...pending); pending = null; }, wait);
  };
}
