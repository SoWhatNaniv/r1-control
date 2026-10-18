// Walking on the real robot through Unitree's locomotion controller. Touch joystick + actions.
import { h } from "../ui.js";

const ACTIONS = [
  ["stand_up", "Stand up (from lying)"], ["lie_down", "Lie down"], ["stance", "Stance"],
  ["start", "Start locomotion"], ["stop", "Stop moving"], ["damp", "Damp (go limp)"],
  ["wave_hand", "Wave hand"], ["shake_hand", "Shake hand"],
];

export default {
  id: "walk", title: "Walk", slot: "side",

  mount(el, { api }) {
    const notice = h("div.warnbox", { style: { marginBottom: "10px" } },
      "Walking uses Unitree's own balance controller on the real robot, so it isn't available in the simulator. ",
      "Choose “Real robot: walking” in the Robot tab.");
    const scale = h("input", { type: "range", min: 10, max: 100, value: 50 });
    const readout = h("div.pad-label", {}, "vx 0.00  vy 0.00  turn 0.00");

    // Touch/mouse joystick: up = forward, left/right = turn; vertical slider-like pad for sideways
    const knob = h("div.knob");
    const pad = h("div.pad", {}, knob);
    let vec = { x: 0, y: 0 }, active = false;
    const setKnob = (x, y) => { knob.style.left = `${60 + x * 60}px`; knob.style.top = `${60 + y * 60}px`; };
    const fromEvent = (e) => {
      const r = pad.getBoundingClientRect();
      let x = (e.clientX - r.left - r.width / 2) / (r.width / 2);
      let y = (e.clientY - r.top - r.height / 2) / (r.height / 2);
      const len = Math.hypot(x, y);
      if (len > 1) { x /= len; y /= len; }
      vec = { x, y }; setKnob(x, y);
    };
    pad.addEventListener("pointerdown", (e) => { if (!api.status?.walking) return; active = true; pad.setPointerCapture(e.pointerId); fromEvent(e); });
    // STOP wins over a held stick: drop it; it takes a fresh press to drive again
    let latched = false;
    api.on("stop", () => { active = false; latched = true; vec = { x: 0, y: 0 }; setKnob(0, 0); strafe.value = 0; strafe.blur(); });
    pad.addEventListener("pointermove", (e) => active && fromEvent(e));
    const release = () => {
      if (!active) return;
      active = false; vec = { x: 0, y: 0 }; setKnob(0, 0);
      readout.textContent = "vx 0.00  vy 0.00  turn 0.00";
      api.send({ type: "loco", action: "stop" });
    };
    pad.addEventListener("pointerup", release);
    pad.addEventListener("pointercancel", release);

    // Sideways is spring-loaded: it only drives while held (pointer or arrow key), however it's let go
    const strafe = h("input", { type: "range", min: -100, max: 100, value: 0 });
    const springBack = () => {
      if (Number(strafe.value) === 0) return;
      strafe.value = 0;
      api.send({ type: "loco", action: "stop" });
    };
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture", "keyup", "blur"]) strafe.addEventListener(ev, springBack);
    for (const ev of ["pointerdown", "keydown"]) strafe.addEventListener(ev, () => (latched = false));

    // Each Move() lasts 1 s on the robot: streaming at 10 Hz keeps it going, and if this page
    // dies the robot stops by itself within a second.
    setInterval(() => {
      const side = latched ? 0 : Number(strafe.value);
      if (!api.status?.walking || (!active && side === 0)) return;
      const k = Number(scale.value) / 100;
      const vx = -vec.y * 0.5 * k, wz = -vec.x * 1.0 * k, vy = (-side / 100) * 0.3 * k;
      readout.textContent = `vx ${vx.toFixed(2)}  vy ${vy.toFixed(2)}  turn ${wz.toFixed(2)}`;
      api.send({ type: "loco_move", vx, vy, wz });
    }, 100);

    const buttons = ACTIONS.map(([action, label]) =>
      h("button.btn" + (action === "damp" ? ".danger" : ""), { onclick: () => api.send({ type: "loco", action }) }, label));

    const refresh = () => {
      const on = !!api.status?.walking;
      notice.hidden = on;
      for (const b of buttons) b.disabled = !on;
      strafe.disabled = !on;
      pad.style.opacity = on ? 1 : 0.4;
    };
    api.on("status", refresh);

    el.append(notice,
      h("div.card", {}, h("h3", {}, "Drive"), pad,
        h("div.pad-label", {}, "Up/down: forward/back · left/right: turn"), readout,
        h("div.row", { style: { marginTop: "10px" } }, h("span.note", {}, "Sideways"), h("div.grow", {}, strafe)),
        h("div.row", {}, h("span.note", {}, "Speed limit"), h("div.grow", {}, scale)),
        h("div.note", {}, "Hard limits on the server: 0.5 m/s forward, 0.3 m/s sideways, 1 rad/s turning.")),
      h("div.card", {}, h("h3", {}, "Actions"), h("div.row", {}, buttons),
        h("div.note", { style: { marginTop: "8px" } },
          "Typical start: robot on the gantry → Stance → Start locomotion → lower it to the floor → drive. ",
          "Keep the remote's emergency stop in reach.")),
    );
    refresh();
  },
};
