// The robot's own arm moves: Unitree's presets, and moves recorded on the robot with its
// teaching feature. They need a walking backend with arm control off.
import { h, infobox, fixes } from "../ui.js";

const RELEASE_ID = 99;
const READY_FSM = [4, 811];   // standing, ready to walk (arm actions error 7404 otherwise)
const nice = (name) => { const s = String(name).replace(/_/g, " "); return s[0].toUpperCase() + s.slice(1); };

export default {
  id: "moves", title: "Moves", slot: "side",

  mount(el, { api, toast, showPanel }) {
    const notice = infobox();
    const simNote = h("div.note", { hidden: true, style: { marginBottom: "8px" } },
      "Simulator stand-ins, played by our own gestures. On the real robot this list comes from the robot ",
      "and shows Unitree's presets for its firmware.");
    const presets = h("div.row");
    const recorded = h("div.row");
    const recordedNote = h("div.note");
    const buttons = [];
    let loadedFor = null;

    const button = (label, msg, extra = "") => {
      const b = h("button.btn" + extra, { onclick: () => api.send({ type: "arm_action", ...msg }) }, label);
      buttons.push(b);
      return b;
    };

    async function load() {
      const s = api.status || {};
      loadedFor = s.backend;
      buttons.length = 0;
      presets.replaceChildren(h("span.note", {}, "Asking the robot…"));
      recorded.replaceChildren();
      recordedNote.textContent = "";
      try {
        const list = await api.get("/api/arm_actions");
        simNote.hidden = !list.simulated;
        const moves = list.presets.filter((p) => p.id !== RELEASE_ID);
        presets.replaceChildren(...moves.map((p) => button(nice(p.name), { id: p.id, name: nice(p.name) })));
        if (!moves.length) presets.replaceChildren(h("span.note", {}, "The robot didn't list any preset moves."));
        recorded.replaceChildren(...list.recorded.map((r) =>
          button(`${r.name}${r.time ? ` (${Number(r.time).toFixed(0)} s)` : ""}`, { name: r.name })));
        recordedNote.textContent = list.recorded.length ? ""
          : "None yet. Moves you record on the robot with Unitree's teaching feature appear here.";
      } catch (e) {
        presets.replaceChildren(h("span.note", {}, e.message));
      }
      refresh();
    }

    const releaseBtn = h("button.btn", { onclick: () => api.send({ type: "arm_action", id: RELEASE_ID, name: "release" }) }, "Release arms");
    const reloadBtn = h("button.btn", { onclick: () => load().catch((e) => toast(e.message, "error")) }, "Refresh list");

    const refresh = () => {
      const s = api.status || {};
      const why = !s.walking ? "The robot's own moves need its walking controller (or the simulator's stand-in)."
        : s.arm_control ? "Arm control is on, so this app has the arms. The robot's own moves need them back."
        : "";
      // The robot refuses moves unless it is standing or ready to walk. Only a hint: on the real
      // robot the state can be unknown, and the robot has the last word
      const notReady = s.walking && !why && s.fsm != null && !READY_FSM.includes(s.fsm);
      notice.set(why || (notReady ? `The robot is “${s.fsm_label}”. Its own moves need it standing: use Stand or Get up in the Walk tab.` : ""),
        !s.walking ? fixes(api).walkSim : s.arm_control ? fixes(api).armControlOff : notReady ? ["Open the Walk tab", () => showPanel("walk")] : []);
      for (const b of [...buttons, releaseBtn]) b.disabled = !!why || !!s.busy;
      reloadBtn.disabled = !s.walking;   // the list only exists under a walking controller
      if (s.walking && loadedFor !== s.backend) load();
      if (!s.walking) { loadedFor = null; presets.replaceChildren(); recorded.replaceChildren(); }
    };
    api.on("status", refresh);

    el.append(notice,
      h("div.card", {}, h("h3", {}, "Preset moves"), simNote, presets,
        h("div.row", { style: { marginTop: "10px" } }, releaseBtn,
          reloadBtn),
        h("div.note", { style: { marginTop: "8px" } },
          "A move plays to the end; STOP can't cut a preset short. Some moves, like the handshake, hold their last ",
          "pose until you press Release arms (or the same move again).")),
      h("div.card", {}, h("h3", {}, "Recorded on the robot"), recorded, recordedNote,
        h("div.note", { style: { marginTop: "8px" } }, "STOP ends a recorded move and the arms go back to rest.")),
    );
    refresh();
  },
};
