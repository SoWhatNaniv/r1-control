// One key per gesture, grouped by category, generated from the server's registry.
// Python gestures come from gestures/*.py, recorded ones from gestures/keyframes/*.json.
import { h, infobox, jointsBlocked } from "../ui.js";

export default {
  id: "gestures", title: "Gestures", slot: "side",

  mount(el, ctx) {
    const { api } = ctx;
    const list = h("div");
    const errors = h("div");
    const notice = infobox();
    let gestures = [];
    let filter = "";
    const tiles = [];                 // [{g, el, runBtn}] for in-place state updates
    const remembered = new Map();     // gesture id → param values, kept across rebuilds

    const read = (input, p) => (p.type === "bool" ? input.checked : p.type === "number" ? Number(input.value) : input.value);

    const tile = (g) => {
      const inputs = {};
      const saved = remembered.get(g.id) || {};
      const params = g.params.map((p) => {
        const v = p.name in saved ? saved[p.name] : p.default;
        let input;
        if (p.type === "choice") input = h("select", {}, p.choices.map((c) => h("option", { value: c, selected: c === v }, c)));
        else if (p.type === "number") input = h("input", { type: "number", min: p.min, max: p.max, step: "any", value: v });
        else input = h("input", { type: "checkbox", checked: v });
        input.addEventListener("change", () => remembered.set(g.id, { ...remembered.get(g.id), [p.name]: read(input, p) }));
        inputs[p.name] = { input, p };
        return [h("label", {}, p.name.replace(/_deg$/, " (°)").replace(/_/g, " ")), input];
      });
      const run = () => {
        if (el.classList.contains("disabled")) return;
        api.send({ type: "run_gesture", id: g.id, params: Object.fromEntries(Object.entries(inputs).map(([n, { input, p }]) => [n, read(input, p)])) });
      };
      const runBtn = h("button.gesture-run", { onclick: run, title: g.description || `Run ${g.label}` },
        h("span.name", {}, g.label), h("span.play", { "aria-hidden": "true" }, "▶"));
      const el = h("div.gesture", {}, runBtn,
        params.length ? h("div.params", {}, params) : null,
        g.kind === "keyframes" ? h("div.footer", {}, h("span.badge", {}, "Recorded"),
          h("button.btn.small", { onclick: () => { api.emit("edit-gesture", g); ctx.showPanel("editor"); } }, "Edit")) : null);
      tiles.push({ g, el, runBtn });
      return el;
    };

    const build = () => {
      tiles.length = 0;
      const byCat = new Map();
      for (const g of gestures) {
        if (filter && !`${g.label} ${g.category}`.toLowerCase().includes(filter)) continue;
        if (!byCat.has(g.category)) byCat.set(g.category, []);
        byCat.get(g.category).push(g);
      }
      list.replaceChildren(...[...byCat].map(([cat, items]) =>
        h("div.card", {}, h("h3", {}, cat), h("div.gesture-grid", {}, items.map(tile)))));
      if (!byCat.size) list.append(h("p.note", {}, filter ? `No gesture matches “${filter}”.` : "No gestures yet. Record one in the Editor."));
      update();
    };

    // Cheap: runs on every status change, touches only classes and the disabled flag
    const update = () => {
      const s = api.status || api.info.status;
      const [why, fix] = jointsBlocked(api, s);
      notice.set(s.joint_control ? (s.walking ? "Arm control is on: gestures play on the arms, waist turn and head; the legs keep walking." : "") : why, fix);
      for (const { g, el, runBtn } of tiles) {
        const running = s.busy_id ? s.busy_id === g.id : false;
        const disabled = !s.joint_control || (!!s.busy && !running);
        el.classList.toggle("running", running);
        el.classList.toggle("disabled", disabled);
        runBtn.setAttribute("aria-disabled", String(disabled));
      }
    };

    const load = async (path = "/api/gestures", method = "get") => {
      const data = await api[method](path);
      gestures = data.gestures;
      errors.replaceChildren(...data.errors.map((e) => h("div.warnbox", { style: { marginBottom: "8px" } }, "Couldn't load " + e)));
      build();
    };

    api.on("gestures-changed", (data) => { gestures = data.gestures; build(); });
    api.on("status", update);

    el.append(
      h("div.row.search-row", {},
        h("input.grow", { type: "text", placeholder: "Find a gesture", "aria-label": "Find a gesture",
          oninput: (e) => { filter = e.target.value.trim().toLowerCase(); build(); } }),
        h("button.btn", { title: "Rescan the gestures folder after adding, editing or deleting files",
          onclick: () => load("/api/gestures/reload", "post").then(() => ctx.toast("Gestures reloaded")) }, "Reload")),
      notice, errors, list,
      h("div.card", {}, h("h3", {}, "Add your own"),
        h("p.note", { style: { margin: 0 } }, "Record one in the Editor tab, or write a function in ", h("code", {}, "gestures/my_gestures.py"),
          " and press Reload. To remove one, delete it in the Editor or delete its function.")),
    );
    load().catch((e) => ctx.toast(e.message, "error"));
  },
};
