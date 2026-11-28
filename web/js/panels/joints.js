// One slider per motor, grouped by body part. Sliders follow the robot until you drag one.
import { h, deg, rad, fmtDeg, throttle, infobox, jointsBlocked } from "../ui.js";

export default {
  id: "joints", title: "Joints", slot: "side",

  mount(el, { api }) {
    const rows = new Map();   // name → {slider, val, meas}
    let dragging = null;
    const pending = {};
    const flush = throttle(() => {
      const joints = { ...pending };
      for (const k of Object.keys(pending)) delete pending[k];
      if (Object.keys(joints).length) api.send({ type: "set_joints", joints });
    }, 50);

    window.addEventListener("pointerup", () => (dragging = null));
    const groups = new Map();
    for (const j of api.info.joints) {
      if (!groups.has(j.group)) groups.set(j.group, []);
      groups.get(j.group).push(j);
    }
    const notice = infobox();

    for (const [group, joints] of groups) {
      const det = h("details.group", { open: group.includes("arm") || group === "Waist" }, h("summary", {}, group));
      for (const j of joints) {
        // limits rounded inwards to the 0.5° grid, so the steps land on 0
        const slider = h("input", { type: "range", min: Math.ceil(deg(j.lower) * 2) / 2, max: Math.floor(deg(j.upper) * 2) / 2, step: 0.5, value: 0 });
        const val = h("span.val", {}, "0°");
        const meas = h("small");
        slider.addEventListener("pointerdown", () => (dragging = j.name));
        slider.addEventListener("pointerup", () => (dragging = null));
        slider.addEventListener("lostpointercapture", () => (dragging = null));   // released outside the track
        slider.addEventListener("input", () => {
          val.textContent = fmtDeg(rad(Number(slider.value)));
          pending[j.name] = rad(Number(slider.value));
          flush();
        });
        slider.addEventListener("dblclick", () => { slider.value = 0; slider.dispatchEvent(new Event("input")); });
        const name = h("div.name", { title: `motor slot ${j.slot}` }, j.name.replace(/^(L|R)_/, "").toLowerCase().replace(/_/g, " "), " ",
          j.in_sim ? meas : h("small", {}, "(real only)"));
        det.append(h("div.joint", {}, name, slider, val));
        rows.set(j.name, { slider, val, meas });
      }
      el.append(det);
    }
    el.prepend(notice);
    el.append(h("p.note", {}, "Drag to move. Double-click a slider to zero it. The small number under each name is the measured angle."));

    const setEnabled = (s) => {
      const [off, fix] = jointsBlocked(api, s);
      notice.set(off || (s.upper_body ? "Walking: the legs belong to the walking controller, so their sliders are locked." : ""), fix);
      const upper = s?.upper_body ? new Set(s.upper_body) : null;   // walking: the controller keeps the rest
      for (const [name, { slider }] of rows) slider.disabled = !!off || (upper && !upper.has(name));
    };
    api.on("status", setEnabled);
    setEnabled(api.info.status);

    let frame = 0;
    api.on("telemetry", (t) => {
      if (++frame % 3) return;   // 10 Hz is plenty for the sliders
      const heat = Object.fromEntries((t.heat?.motors || []).filter((m) => m.level !== "cooling").map((m) => [m.name, m.level]));
      for (const [name, [pos, , , target, temp]] of Object.entries(t.joints)) {
        const r = rows.get(name);
        if (!r) continue;
        r.meas.textContent = `now ${fmtDeg(pos)}` + (heat[name] ? `, ${temp}°C` : "");
        r.meas.className = heat[name] || "";
        if (dragging !== name && target !== null && !(name in pending)) {
          r.slider.value = deg(target).toFixed(1);
          r.val.textContent = fmtDeg(target);
        }
      }
    });
  },
};
