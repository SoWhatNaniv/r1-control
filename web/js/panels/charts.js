// Live line chart under the 3D view: pick joints and a quantity, see the last N seconds.
// Draws only when new data arrives and the chart is visible. Hover shows a crosshair readout.
import { h, deg } from "../ui.js";
import { t } from "../i18n.js";

// Validated categorical order (dataviz reference palette, light surface #FBFCFD). Fixed order, never cycled.
const SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"];
const MAX_SERIES = SERIES.length;
const niceStep = (raw) => {
  const p = 10 ** Math.floor(Math.log10(raw)), f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
};
const QUANTITIES = { position: [0, "°", deg], velocity: [1, "°/s", deg], torque: [2, "Nm", (v) => v], target: [3, "°", deg], temperature: [4, "°C", (v) => v] };
const fmt = (v, digits) => (Number(v.toFixed(digits)) || 0).toFixed(digits);   // never "-0.0"
const INK = "#1d2230", MUTED = "#697185", GRID = "#e6e9ef", AXIS = "#c4cad6";
// The canvas isn't translated with the page (i18n.js), so its labels go through t() here
const label = (name) => t({ IMU_ROLL: "body roll", IMU_PITCH: "body pitch" }[name] || name.toLowerCase().replace(/_/g, " "));

export default {
  id: "charts", title: "Charts", slot: "bottom",

  mount(el, { api }) {
    // Each series keeps its colour slot for life, so removing one never repaints the others
    let series = [{ name: "R_SHOULDER_PITCH", slot: 0 }, { name: "R_ELBOW", slot: 1 }, { name: "WAIST_YAW", slot: 2 }];
    let quantity = "position", windowS = 10, paused = false, collapsed = false, dirty = true, hoverX = null;
    const buf = [];

    const canvas = h("canvas", { "aria-label": "Live joint chart" });
    const tip = h("div.chart-tip", { hidden: true });
    const legend = h("div.legend");
    const freeSlot = () => [...Array(MAX_SERIES).keys()].find((i) => !series.some((s) => s.slot === i));
    const addSel = h("select", { "aria-label": "Add a series", onchange: (e) => {
      const n = e.target.value; e.target.value = "";
      if (!n || series.some((s) => s.name === n)) return;
      if (series.length >= MAX_SERIES) return;
      series.push({ name: n, slot: freeSlot() }); renderLegend(); dirty = true;
    } },
      h("option", { value: "" }, "Add a line"),
      [h("option", { value: "IMU_ROLL" }, "body roll"), h("option", { value: "IMU_PITCH" }, "body pitch"),
       ...api.info.joints.map((j) => h("option", { value: j.name }, label(j.name)))]);
    const qSel = h("select", { "aria-label": "Quantity", onchange: (e) => { quantity = e.target.value; renderLegend(); dirty = true; } },
      Object.keys(QUANTITIES).map((q) => h("option", { value: q }, q)));
    const wSel = h("select", { "aria-label": "Time window", onchange: (e) => { windowS = Number(e.target.value); dirty = true; } },
      [5, 10, 30, 60].map((s) => h("option", { value: s, selected: s === 10 }, `Last ${s} s`)));
    const body = h("div.chart-wrap", {}, canvas, tip);

    const renderLegend = () => {
      legend.replaceChildren(...series.map((s) => h("button.legend-item" + (shown(s.name) ? "" : ".off"),
        { title: shown(s.name) ? "Remove this line" : "Body tilt is only drawn on the position and target charts. Click to remove.",
        onclick: () => { series = series.filter((x) => x !== s); renderLegend(); dirty = true; } },
        h("span.swatch", { style: { background: SERIES[s.slot] } }), label(s.name), h("span.x", { "aria-hidden": "true" }, "×"))));
      // Full: say why the menu is greyed out. Lines already drawn can't be picked twice
      const full = series.length >= MAX_SERIES;
      addSel.disabled = full;
      addSel.options[0].textContent = full ? "Chart full: remove a line first" : "Add a line";
      for (const o of [...addSel.options].slice(1)) o.disabled = series.some((s) => s.name === o.value);
    };

    api.on("telemetry", (t) => {
      if (paused) return;
      buf.push({ t: t.t, joints: t.joints, imu: t.imu });
      while (buf.length && buf[0].t < t.t - 60) buf.shift();
      dirty = true;
    });

    // Body tilt is an angle: drawn only on the degree charts, never against an Nm or °/s axis
    const shown = (name) => !name.startsWith("IMU") || QUANTITIES[quantity][1] === "°";
    const value = (sample, name) => {
      if (!shown(name)) return null;
      if (name === "IMU_ROLL") return sample.imu.rpy[0];     // the server already sends degrees
      if (name === "IMU_PITCH") return sample.imu.rpy[1];
      const [idx, , f] = QUANTITIES[quantity];
      const v = sample.joints[name]?.[idx];
      return v === null || v === undefined ? null : f(v);
    };
    const unit = () => QUANTITIES[quantity][1];

    canvas.addEventListener("pointermove", (e) => { hoverX = e.offsetX; dirty = true; });
    canvas.addEventListener("pointerleave", () => { hoverX = null; tip.hidden = true; dirty = true; });

    const draw = () => {
      requestAnimationFrame(draw);
      if (!dirty || collapsed || document.hidden || !canvas.isConnected) return;
      dirty = false;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const W = canvas.clientWidth, H = canvas.clientHeight;
      if (canvas.width !== Math.round(W * dpr)) { canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); }
      const c = canvas.getContext("2d");
      c.setTransform(dpr, 0, 0, dpr, 0, 0);
      c.clearRect(0, 0, W, H);
      if (!series.length) {   // empty state: say how to fill it
        const msg = t("No lines. Pick a joint from “Add a line” to chart it.");
        c.save();
        c.fillStyle = MUTED; c.font = "14px Barlow, Heebo, system-ui"; c.textAlign = "center"; c.textBaseline = "middle";
        c.direction = /[\u0590-\u05FF]/.test(msg) ? "rtl" : "ltr";   // the canvas itself is LTR
        c.fillText(msg, W / 2, H / 2);
        c.restore();
        return;
      }
      if (!buf.length) return;
      const tEnd = buf[buf.length - 1].t, tStart = tEnd - windowS;
      const vis = buf.filter((s) => s.t >= tStart);
      let lo = Infinity, hi = -Infinity;
      for (const s of vis) for (const { name } of series) { const v = value(s, name); if (v !== null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }
      if (!isFinite(lo)) return;
      if (hi - lo < 2) { const m = (hi + lo) / 2; lo = m - 1; hi = m + 1; }
      // round ticks (1, 2 or 5 × 10ⁿ apart) and an axis that starts and ends on one
      const step = niceStep((hi - lo) / 3);
      lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
      const ticks = [];
      for (let v = lo; v <= hi + step / 2; v += step) ticks.push(v);
      const digits = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
      const direct = series.length <= 4;                 // ≤4 lines: name them at the line ends
      const L = 52, R = direct ? 118 : 8, T = 8, B = 8;
      const x = (t) => L + ((t - tStart) / windowS) * (W - L - R);
      const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);

      // recessive grid + axis labels in muted ink
      c.font = "12px Barlow, Heebo, system-ui"; c.lineWidth = 1;
      ticks.forEach((v, i) => {
        const yy = Math.round(y(v)) + 0.5, top = i === ticks.length - 1;
        c.strokeStyle = i === 0 ? AXIS : GRID;
        c.beginPath(); c.moveTo(L, yy); c.lineTo(W - R, yy); c.stroke();
        c.fillStyle = MUTED; c.textAlign = "right";
        c.fillText(fmt(v, digits) + (top ? ` ${QUANTITIES[quantity][1]}` : ""), L - 6, yy + 4);
      });
      c.textAlign = "left";

      // 2px lines, round joins
      c.lineWidth = 2; c.lineJoin = "round"; c.lineCap = "round";
      const ends = [];
      for (const s of series) {
        c.strokeStyle = SERIES[s.slot]; c.beginPath();
        let started = false, lastV = null;
        for (const smp of vis) {
          const v = value(smp, s.name);
          if (v === null) continue;
          started ? c.lineTo(x(smp.t), y(v)) : c.moveTo(x(smp.t), y(v));
          started = true; lastV = v;
        }
        c.stroke();
        if (lastV !== null) ends.push({ s, y: y(lastV), v: lastV });
      }

      // direct labels: text in ink, colour carried by the short mark beside it; nudge apart to avoid overlap
      if (direct) {
        ends.sort((a, b) => a.y - b.y);
        for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 15) ends[i].y = ends[i - 1].y + 15;
        for (const e of ends) {
          const lx = W - R + 8, ly = Math.min(H - B, Math.max(T + 8, e.y));
          c.fillStyle = SERIES[e.s.slot]; c.fillRect(lx, ly - 1.5, 10, 3);
          c.fillStyle = INK; c.fillText(label(e.s.name), lx + 15, ly + 4);
        }
      }

      // hover crosshair + readout
      if (hoverX !== null && hoverX >= L && hoverX <= W - R) {
        const tHover = tStart + ((hoverX - L) / (W - L - R)) * windowS;
        let best = vis[0];
        for (const smp of vis) if (Math.abs(smp.t - tHover) < Math.abs(best.t - tHover)) best = smp;
        const xx = Math.round(x(best.t)) + 0.5;
        c.strokeStyle = AXIS; c.lineWidth = 1; c.beginPath(); c.moveTo(xx, T); c.lineTo(xx, H - B); c.stroke();
        const rows = [];
        for (const s of series) {
          const v = value(best, s.name);
          if (v === null) continue;
          c.fillStyle = SERIES[s.slot]; c.strokeStyle = "#fbfcfd"; c.lineWidth = 2;
          c.beginPath(); c.arc(xx, y(v), 4, 0, Math.PI * 2); c.fill(); c.stroke();
          rows.push(h("div", {}, h("span.swatch", { style: { background: SERIES[s.slot] } }), `${label(s.name)}  ${fmt(v, 1)} ${unit()}`));
        }
        tip.replaceChildren(h("div", { style: { color: "#b8bfd0" } }, `${(best.t - tEnd).toFixed(1)} s`), ...rows);
        tip.style.left = `${Math.min(xx, W - 200)}px`; tip.style.top = `${H / 2}px`;
        tip.hidden = false;
      }
    };

    const pauseBtn = h("button.btn.small", { onclick: () => { paused = !paused; pauseBtn.textContent = paused ? "Resume" : "Pause"; } }, "Pause");
    const toggle = h("button.btn.small", { onclick: () => {
      collapsed = !collapsed; body.hidden = collapsed; legend.hidden = collapsed; dirty = true;
      toggle.textContent = collapsed ? "Show" : "Hide"; } }, "Hide");
    el.append(h("div.charts", {},
      h("div.charts-head", {}, h("b", {}, "Charts"), qSel, wSel, addSel, h("div.spacer"), pauseBtn, toggle),
      legend, body));
    renderLegend();
    new ResizeObserver(() => (dirty = true)).observe(canvas);
    draw();
  },
};
