// Walking through Unitree's locomotion controller (or its simulator stand-in): touch joystick,
// controller actions, and "arm control" (our motions on the upper body while it walks).
import { h, infobox, fixes } from "../ui.js";

// In the order you normally use them
const READY = [["stance", "Stand"], ["start", "Start walking mode"], ["stop", "Stop moving"], ["damp", "Damp (go limp)"]];
const FLOOR = [["stand_up", "Get up (from lying)"], ["lie_down", "Lie down"]];
const HANDS = [["wave_hand", "Wave hand"], ["shake_hand", "Shake hand (press again to let go)"]];
const KEYS = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };

export default {
  id: "walk", title: "Walk", slot: "side",

  mount(el, { api }) {
    const notice = infobox();
    const fsmPill = h("span.pill", {}, "…");
    const scale = h("input", { type: "range", min: 10, max: 100, value: 50 });
    const idle = "Not moving";
    const readout = h("div.pad-label", {}, idle);
    const describe = (vx, vy, wz) => [
      Math.abs(vx) > 0.005 && `${vx > 0 ? "forward" : "back"} ${Math.abs(vx).toFixed(2)} m/s`,
      Math.abs(vy) > 0.005 && `${vy > 0 ? "left" : "right"} ${Math.abs(vy).toFixed(2)} m/s`,
      Math.abs(wz) > 0.005 && `turning ${wz > 0 ? "left" : "right"}`,
    ].filter(Boolean).join(" · ") || idle;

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
    api.on("stop", () => { active = false; latched = true; vec = { x: 0, y: 0 }; setKnob(0, 0); strafe.value = 0; strafe.blur(); keys.clear(); });
    pad.addEventListener("pointermove", (e) => active && fromEvent(e));
    const release = () => {
      if (!active) return;
      active = false; vec = { x: 0, y: 0 }; setKnob(0, 0);
      readout.textContent = idle;
      api.send({ type: "loco", action: "stop" });
    };

    // Arrow keys drive too (Shift + left/right steps sideways) while this tab is open
    const keys = new Set();
    const keyVec = () => {
      let x = 0, y = 0, side = 0;
      for (const k of keys) { const [kx, ky] = KEYS[k.replace("Shift+", "")]; if (k.startsWith("Shift+")) side += kx; else { x += kx; y += ky; } }
      return { x, y, side };
    };
    window.addEventListener("keydown", (e) => {
      if (el.hidden || !(e.key in KEYS) || !api.status?.walking || (e.target instanceof Element && e.target.matches("input, select, textarea"))) return;
      e.preventDefault();
      if (!e.repeat) { latched = false; keys.add((e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowRight") ? "Shift+" : "") + e.key); }
    });
    window.addEventListener("keyup", (e) => {
      if (!(e.key in KEYS)) return;
      const had = keys.size;
      keys.delete(e.key); keys.delete("Shift+" + e.key);
      if (had && !keys.size) { readout.textContent = idle; api.send({ type: "loco", action: "stop" }); }
    });
    window.addEventListener("blur", () => { if (keys.size) { keys.clear(); api.send({ type: "loco", action: "stop" }); } });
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
      const kv = latched ? { x: 0, y: 0, side: 0 } : keyVec();
      const stick = active ? vec : kv;
      const side = latched ? 0 : Number(strafe.value) / 100 || kv.side;
      if (!api.status?.walking || (!active && !kv.x && !kv.y && side === 0)) return;
      const k = Number(scale.value) / 100;
      const vx = -stick.y * 0.5 * k, wz = -stick.x * 1.0 * k, vy = -side * 0.3 * k;
      readout.textContent = describe(vx, vy, wz);
      api.send({ type: "loco_move", vx, vy, wz });
    }, 100);

    const action = ([name, label]) => h("button.btn" + (name === "damp" ? ".danger" : ""),
      { onclick: () => api.send({ type: "loco", action: name }), "data-action": name }, label);
    const ready = READY.map(action), floor = FLOOR.map(action), hands = HANDS.map(action);
    const buttons = [...ready, ...floor, ...hands];

    const speedMode = h("select", { onchange: () => api.send({ type: "loco_speed", mode: Number(speedMode.value) }) },
      [0, 1, 2, 3].map((v) => h("option", { value: v }, v === 0 ? "0 (default)" : String(v))));

    // Arm control: the arm SDK. Our gestures/sliders/teleop drive the arms, waist turn and head;
    // the controller keeps the legs. Switching blends over a second either way.
    const armBtn = h("button.btn.primary", { onclick: () => api.send({ type: "arm_control", on: !api.status?.arm_control }) });
    const armState = h("span.pill", {});
    const armCard = h("div.card", {}, h("h3", {}, "Arm control while walking"),
      h("div.row", {}, armBtn, armState),
      h("div.note", { style: { marginTop: "8px" } },
        "On: gestures, the Joints sliders and Teleop move the arms, waist turn and head, while the controller keeps the ",
        "legs balancing and walking. Leg parts of a gesture are skipped. Off: the controller swings the arms itself, ",
        "and the robot's own moves (Moves tab) work again."));

    const startNote = h("div.note", { style: { marginTop: "8px" } });

    const refresh = () => {
      const s = api.status || {};
      const on = !!s.walking;
      notice.set(on ? "" : "Walking needs a walking controller: Unitree's on the real robot, or the simulator's stand-in to practise.",
        on ? [] : fixes(api).walkSim);
      // Highlight the next step: limp or lying → Stand, standing → Start walking mode
      const next = !on || s.fsm === 811 ? null : s.fsm === 4 ? "start" : "stance";
      for (const b of ready) b.classList.toggle("primary", b.dataset.action === next);
      for (const b of buttons) b.disabled = !on;
      for (const b of hands) b.disabled = !on || !!s.arm_control;
      strafe.disabled = !on;
      speedMode.disabled = !on;
      pad.style.opacity = on ? 1 : 0.4;
      fsmPill.textContent = on ? `Controller: ${s.fsm_label ?? "not answering"}` : "No walking controller";
      fsmPill.className = "pill " + (s.fsm === 811 ? "ok" : on && s.fsm == null ? "bad" : "");
      if (s.speed_mode != null && document.activeElement !== speedMode) speedMode.value = s.speed_mode;
      armCard.hidden = !on;
      armBtn.textContent = s.arm_control ? "Turn arm control off" : "Turn arm control on";
      armState.textContent = s.arm_control ? "Arms follow this app" : "Controller has the arms";
      armState.className = "pill " + (s.arm_control ? "ok" : "");
      startNote.textContent = s.simulated
        ? "Practice run: Stand → Start walking mode → drive. The simulator holds the robot up, so it can't fall."
        : "Typical start: robot on the gantry → Stand → Start walking mode → lower it to the floor → drive. Keep the remote's emergency stop in reach.";
    };
    api.on("status", refresh);

    el.append(notice,
      h("div.row", { style: { marginBottom: "10px" } }, fsmPill),
      h("div.card", {}, h("h3", {}, "Get ready"), h("div.row", {}, ready), startNote,
        h("div.row", { style: { marginTop: "8px" } }, floor)),
      h("div.card", {}, h("h3", {}, "Drive"), pad,
        h("div.pad-label", {}, "Drag the knob: up/down = forward/back, left/right = turn. Or hold the arrow keys ",
          "(", h("kbd", {}, "Shift"), " + ", h("kbd", {}, "←"), h("kbd", {}, "→"), " steps sideways)."), readout,
        h("div.row", { style: { marginTop: "10px" } }, h("span.note", {}, "Sideways"), h("div.grow", {}, strafe)),
        h("div.row", {}, h("span.note", {}, "Speed limit"), h("div.grow", {}, scale)),
        h("div.note", {}, "Hard limits on the server: 0.5 m/s forward, 0.3 m/s sideways, 1 rad/s turning.")),
      armCard,
      h("div.card", {}, h("h3", {}, "Unitree's hand gestures"), h("div.row", {}, hands),
        h("div.note", { style: { marginTop: "8px" } }, "Played by the walking controller (arm control must be off). More in the Moves tab.")),
      h("details.group", {}, h("summary", {}, "More settings"),
        h("div.row", { style: { margin: "8px 0" } }, h("span.note", {}, "Speed mode"), speedMode,
          h("span.note", {}, "Unitree's setting; what 1–3 change isn't documented yet."))),
    );
    refresh();
  },
};
