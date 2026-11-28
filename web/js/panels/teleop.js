// Keyboard and gamepad teleoperation. Hold keys / push sticks to move joints at a set speed.
// In walking mode the gamepad sticks drive the robot instead (see walk.js for the on-screen pad).
import { h, rad, infobox, jointsBlocked } from "../ui.js";

// key → [joint, direction]. Edit freely.
const KEYS = {
  q: ["R_SHOULDER_PITCH", -1], a: ["R_SHOULDER_PITCH", +1],
  w: ["R_SHOULDER_ROLL", -1],  s: ["R_SHOULDER_ROLL", +1],
  e: ["R_ELBOW", -1],          d: ["R_ELBOW", +1],
  y: ["L_SHOULDER_PITCH", -1], h: ["L_SHOULDER_PITCH", +1],
  u: ["L_SHOULDER_ROLL", +1],  j: ["L_SHOULDER_ROLL", -1],
  i: ["L_ELBOW", -1],          k: ["L_ELBOW", +1],
  z: ["WAIST_YAW", +1],        x: ["WAIST_YAW", -1],
  c: ["WAIST_ROLL", +1],       v: ["WAIST_ROLL", -1],
  o: ["HEAD_PITCH", -1],       l: ["HEAD_PITCH", +1],
  n: ["HEAD_YAW", +1],         m: ["HEAD_YAW", -1],
};

// The physical key, so the letters work whatever the keyboard layout (Hebrew Q types "/")
const keyOf = (e) => (/^Key[A-Z]$/.test(e.code) ? e.code.slice(3).toLowerCase() : e.key.toLowerCase());

// Standard gamepad layout: axes 0/1 left stick, 2/3 right stick; buttons 6/7 triggers, 4/5 bumpers
const PAD_AXES = [
  [1, "R_SHOULDER_PITCH", +1], [0, "R_SHOULDER_ROLL", +1],
  [3, "L_SHOULDER_PITCH", +1], [2, "L_SHOULDER_ROLL", +1],
];
const PAD_BUTTONS = [[7, "R_ELBOW", -1], [6, "L_ELBOW", -1], [5, "WAIST_YAW", -1], [4, "WAIST_YAW", +1]];
const DEADZONE = 0.15, RATE_HZ = 20, MAX_DT = 0.2;   // s; the server also caps each nudge

export default {
  id: "teleop", title: "Teleop", slot: "side",

  mount(el, { api, toast }) {
    let enabled = false;
    const held = new Set();
    const speed = h("input", { type: "range", min: 10, max: 120, value: 45 });
    const speedLabel = h("span", {}, "45°/s");
    speed.oninput = () => (speedLabel.textContent = `${speed.value}°/s`);
    const padStatus = h("div.note", {}, "No gamepad detected. Plug one in and press a button.");
    const toggle = h("input", { type: "checkbox", onchange: (e) => { enabled = e.target.checked; held.clear(); } });

    window.addEventListener("keydown", (e) => {
      // Text boxes keep their keys; checkboxes, sliders and buttons don't (the enable box itself has focus)
      const typing = e.target instanceof Element && e.target.matches("select, textarea, input:not([type=checkbox], [type=radio], [type=range], [type=button])");
      if (!enabled || typing || e.ctrlKey || e.metaKey || e.altKey) return;
      const key = keyOf(e);
      if (key in KEYS) { held.add(key); e.preventDefault(); }
      if (key === " ") { if (!e.repeat) api.send({ type: "run_gesture", id: "py:home" }); e.preventDefault(); }
    });
    window.addEventListener("keyup", (e) => held.delete(keyOf(e)));
    window.addEventListener("blur", () => held.clear());

    // After STOP, held keys and pushed sticks do nothing until everything is let go once
    let latched = false;
    api.on("stop", () => { latched = true; held.clear(); });

    let walkingSent = false, aWasPressed = false, lastTick = performance.now();
    setInterval(() => {
      // Step by the time that really passed, so a busy or slow device doesn't slow the joints down
      const now = performance.now(), dt = Math.min((now - lastTick) / 1000, MAX_DT);
      lastTick = now;
      if (!enabled) return;
      const step = rad(Number(speed.value)) * dt;
      const deltas = {};
      for (const k of held) {
        const [joint, dir] = KEYS[k];
        deltas[joint] = (deltas[joint] || 0) + dir * step;
      }

      // Nudging joints needs joint control: without it the server would refuse every nudge
      if (!api.status?.joint_control || api.status?.busy) for (const k of Object.keys(deltas)) delete deltas[k];

      let walk = null;
      const pad = [...(navigator.getGamepads?.() || [])].find(Boolean);
      if (pad) {
        padStatus.textContent = `Gamepad: ${pad.id.slice(0, 40)}`;
        const ax = (i) => (Math.abs(pad.axes[i] || 0) > DEADZONE ? pad.axes[i] : 0);
        if (pad.buttons[1]?.pressed) { api.send({ type: "stop" }); api.emit("stop"); }   // B / circle = STOP
        if (api.status?.walking) {
          walk = { vx: -ax(1) * 0.5, vy: -ax(0) * 0.3, wz: -ax(2) * 1.0 };
        } else {
          for (const [i, joint, dir] of PAD_AXES) if (ax(i)) deltas[joint] = (deltas[joint] || 0) + dir * ax(i) * step;
          for (const [b, joint, dir] of PAD_BUTTONS) {
            const v = pad.buttons[b]?.value || 0;
            if (v > DEADZONE) deltas[joint] = (deltas[joint] || 0) + dir * v * step;
          }
          const a = !!pad.buttons[0]?.pressed;   // A / cross = home, once per press
          if (a && !aWasPressed && !latched) api.send({ type: "run_gesture", id: "py:home" });
          aWasPressed = a;
        }
      }

      const walking = walk && (walk.vx || walk.vy || walk.wz);
      if (latched) {
        if (!walking && !Object.keys(deltas).length) latched = false;
        walkingSent = false;
        return;
      }
      if (walk) {
        if (walking) { api.send({ type: "loco_move", ...walk }); walkingSent = true; }
        else if (walkingSent) { api.send({ type: "loco", action: "stop" }); walkingSent = false; }
        return;
      }
      if (Object.keys(deltas).length) api.send({ type: "jog", deltas });
    }, 1000 / RATE_HZ);

    window.addEventListener("gamepadconnected", (e) => toast(`Gamepad connected: ${e.gamepad.id.slice(0, 40)}`));
    const secure = window.isSecureContext;

    const keyRows = Object.entries(KEYS).reduce((acc, [k, [j, d]]) => {
      (acc[j] ||= {})[d > 0 ? "plus" : "minus"] = k;
      return acc;
    }, {});

    const notice = infobox();
    const refresh = (s) => {
      const [why, fix] = jointsBlocked(api, s);
      notice.set(why && (s.walking ? why + " The gamepad sticks still drive the walking." : why), fix);
    };
    api.on("status", refresh);
    refresh(api.info.status);

    el.append(notice,
      h("div.card", {},
        h("label.check", {}, toggle, h("b", {}, "Control with keyboard and gamepad")),
        h("div.row", {}, h("span.note", {}, "Speed"), h("div.grow", {}, speed), speedLabel),
        h("div.note", { style: { marginTop: "6px" } }, "Hold keys to move. ", h("kbd", {}, "Space"), " = home, ",
          h("kbd", {}, "Esc"), " = STOP. Keys are ignored while you type in a text box.")),
      h("div.card", {}, h("h3", {}, "Keyboard"),
        h("div", { style: { display: "grid", gridTemplateColumns: "1fr auto auto", gap: "4px 10px", fontSize: "13px" } },
          Object.entries(keyRows).map(([j, { minus, plus }]) => [
            h("span", {}, j.toLowerCase().replace(/_/g, " ")), h("kbd", {}, minus), h("kbd", {}, plus)]))),
      h("div.card", {}, h("h3", {}, "Gamepad"), padStatus,
        h("div.note", {}, "Left stick: right arm · Right stick: left arm · Triggers: elbows · Bumpers: waist · A: home · B: STOP. ",
          "In walking mode: left stick walks, right stick turns."),
        secure ? null : h("div.warnbox", { style: { marginTop: "6px" } },
          "Browsers only allow gamepads on secure pages. Use the gamepad on the PC running the server (http://localhost), not over Wi-Fi.")),
    );
  },
};
