// Backend selection (simulator / real robot), simulator options, home, log.
import { h, infobox, fixes } from "../ui.js";
import { isHebrew } from "../i18n.js";

export default {
  id: "robot", title: "Robot", slot: "side",

  mount(el, { api }) {
    const kinds = Object.entries(api.info.backends);
    let chosen = api.info.status.backend;

    const iface = h("input", { value: api.info.status.interface || "eth0", style: { width: "110px" } });
    const confirm = h("input", { type: "checkbox" });
    const realWarn = h("div.warnbox", {},
      h("b", {}, "Joint control switches OFF the robot's own balance controller. "),
      "It will not stay standing by itself. Hang it on its gantry or support it first, and keep the area clear.",
      h("label.check", { style: { marginTop: "8px" } }, confirm, "The robot is supported and the area is clear"));
    const simWalkNote = h("div.note", {}, "A stand-in for Unitree's walking controller: the robot is held up and glides over ",
      "the floor while its legs step. It follows the real controller's rules, but it is not a physics simulation of walking.");

    const HELP = {
      sim: "Practise gestures on the 3D robot. Nothing real moves.",
      sim_walk: "Practise walking, arm control, the robot's own moves and its voice.",
      real: "This app drives every motor. The robot can't balance: hang it on its gantry.",
      real_walk: "Unitree keeps it balanced and walking. Drive it, and take over the arms if you like.",
    };
    const choices = kinds.map(([k, label]) => h("label.choice", { "data-kind": k },
      h("input", { type: "radio", name: "backend", value: k, checked: k === chosen, onchange: () => { chosen = k; refresh(); } }),
      h("b", {}, label), h("small", {}, HELP[k] || "")));

    // Locked from the click until the server logs the result: a second click would start a second switch
    let switching = null;
    const doneSwitching = () => { clearTimeout(switching); switching = null; refresh(); };
    api.on("log", (e) => { if (switching && /^(Backend: |Could not start )/.test(e.msg)) doneSwitching(); });
    api.on("connection", (up) => { if (!up && switching) doneSwitching(); });
    const connectBtn = h("button.btn.primary", { onclick: () => {
      api.send({ type: "backend", kind: chosen, interface: iface.value.trim(), confirmed: confirm.checked });
      confirm.checked = false;
      switching = setTimeout(doneSwitching, 20000);
      refresh();
    } }, "Switch");

    const ifaceRow = h("div.row", {}, h("span.note", {}, "Network interface"), iface,
      h("span.note", {}, "the port wired to the robot, e.g. eth0 or enp3s0"));

    const pinned = h("input", { type: "checkbox", checked: api.info.status.fixed_base,
      onchange: (e) => api.send({ type: "fixed_base", value: e.target.checked }) });
    const pinnedRow = h("div", {}, h("label.check", {}, pinned, "Pin the pelvis (robot can't fall)"),
      h("div.note", {}, "Unpinned, it stands on the floor under gravity and falls within ~2 s: a biped needs a balance controller."));
    const simCard = h("div.card", {}, h("h3", {}, "Simulator options"), pinnedRow,
      h("div.row", {}, h("button.btn", { onclick: () => api.send({ type: "reset_sim" }) }, "Reset simulation")));

    // ---- Safety mode ----
    const safeOn = h("input", { type: "checkbox" });
    const speed = h("input", { type: "range", min: 5, max: 180, step: 5 });
    const stiff = h("input", { type: "range", min: 10, max: 100, step: 5 });
    const speedVal = h("span.num", { style: { width: "56px", textAlign: "end" } });
    const stiffVal = h("span.num", { style: { width: "56px", textAlign: "end" } });
    const confirmOff = h("button.btn.danger", { hidden: true, onclick: () => {
      api.send({ type: "safety", enabled: false }); confirmOff.hidden = true; } }, "Yes, turn safety off on the real robot");
    safeOn.onchange = () => {
      if (!safeOn.checked && !api.status?.simulated) { safeOn.checked = true; confirmOff.hidden = false; return; }
      api.send({ type: "safety", enabled: safeOn.checked });
    };
    speed.oninput = () => (speedVal.textContent = `${speed.value}°/s`);
    stiff.oninput = () => (stiffVal.textContent = `${stiff.value}%`);
    speed.onchange = () => api.send({ type: "safety", max_speed_deg: Number(speed.value) });
    stiff.onchange = () => api.send({ type: "safety", gain_scale: Number(stiff.value) / 100 });
    const safetyCard = h("div.card", {}, h("h3", {}, "Safety mode"),
      h("label.check", {}, safeOn, h("b", {}, "Slow & soft"), h("span.note", {}, " (always on when a real robot connects)")),
      h("div.row", {}, h("span.note", { style: { minWidth: "70px" } }, "Max speed"), h("div.grow", {}, speed), speedVal),
      h("div.row", {}, h("span.note", { style: { minWidth: "70px" } }, "Stiffness"), h("div.grow", {}, stiff), stiffVal),
      h("div.note", { style: { marginTop: "6px" } }, "Every joint moves at most this fast, whatever the gesture asks, and the motors ",
        "push softer so the robot gives way if it hits something. Gestures play in slow motion; slightly ",
        "softer joints also sag a little under gravity. Try it in the simulator first."),
      h("div.row", {}, confirmOff));

    const homeBtn = h("button.btn", { onclick: () => api.send({ type: "run_gesture", id: "py:home" }) }, "Home pose");
    const homeNotice = infobox();

    const logEl = h("div.log");
    api.on("log", (e) => {
      const t = new Date(e.t * 1000).toLocaleTimeString(isHebrew ? "he-IL" : undefined);
      logEl.append(h("div." + e.level, {}, h("time", {}, t), e.msg));
      while (logEl.childElementCount > 150) logEl.firstChild.remove();
      logEl.scrollTop = logEl.scrollHeight;
    });

    const refresh = () => {
      const s = api.status || api.info.status;
      realWarn.hidden = chosen !== "real";
      simWalkNote.hidden = chosen !== "sim_walk";
      for (const c of choices) c.classList.toggle("current", c.dataset.kind === s.backend);
      ifaceRow.hidden = chosen.startsWith("sim");
      connectBtn.disabled = !!switching || (chosen === "real" && !confirm.checked);
      connectBtn.textContent = switching ? "Connecting…"
        : chosen === s.backend ? "Reconnect" : `Switch to ${api.info.backends[chosen]}`;
      connectBtn.classList.toggle("primary", chosen !== s.backend);   // already connected: a quiet button
      simCard.hidden = !s.simulated;
      pinnedRow.hidden = s.backend !== "sim";
      pinned.checked = s.fixed_base;
      const sf = s.safety || {};
      safetyCard.hidden = !s.joint_control && !s.walking;
      safeOn.checked = !!sf.enabled;
      if (sf.enabled) confirmOff.hidden = true;
      if (document.activeElement !== speed) { speed.value = sf.max_speed_deg ?? 30; speed.oninput(); }
      if (document.activeElement !== stiff) { stiff.value = Math.round((sf.gain_scale ?? 0.5) * 100); stiff.oninput(); }
      if (s.fake_robot && !chosen.startsWith("sim") && iface.value === "eth0") iface.value = "lo";
      const armsTaken = s.walking && !s.arm_control;   // the walking controller has the arms
      homeBtn.disabled = armsTaken;
      homeNotice.set(armsTaken ? "Home pose moves the arms: the walking controller has them right now." : "",
        armsTaken ? fixes(api).armControl : []);
    };
    confirm.onchange = refresh;
    api.on("status", refresh);

    el.append(
      h("div.card", {}, h("h3", {}, "Connect to"), ...choices, ifaceRow, realWarn, simWalkNote, h("div.row", {}, connectBtn)),
      safetyCard,
      simCard,
      h("div.card", {}, h("h3", {}, "Shortcuts"), homeNotice,
        h("div.row", {},
          homeBtn,
          h("button.btn", { onclick: async () => { await api.post("/api/logout"); location.reload(); } }, "Log out")),
        h("div.note", { style: { marginTop: "10px" } }, "The red STOP button (or ", h("kbd", {}, "Esc"),
          ") cancels the motion and freezes every joint where it is.")),
      h("div.card", {}, h("h3", {}, "Log"), logEl),
    );
    refresh();
  },
};
