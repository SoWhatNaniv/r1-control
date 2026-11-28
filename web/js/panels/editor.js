// Keyframe gesture recorder: pose the robot (sliders, teleop, gestures), capture keyframes,
// preview, save. Saved gestures become buttons in the Gestures tab.
import { h, deg } from "../ui.js";

const MOVED = (0.5 * Math.PI) / 180;   // a joint "moved" if it changed by more than 0.5°

export default {
  id: "editor", title: "Editor", slot: "side",

  mount(el, ctx) {
    const { api, toast } = ctx;
    let frames = [];          // [{duration, hold, pose: {JOINT: rad}}]
    let editingId = null;     // "kf:..." when editing a saved gesture

    const label = h("input.grow", { type: "text", placeholder: "Name, e.g. Salute", "aria-label": "Gesture name" });
    const category = h("input", { type: "text", placeholder: "Category", value: "Recorded", "aria-label": "Category", style: { width: "130px" } });
    const returnHome = h("input", { type: "checkbox", checked: true });
    const onlyMoved = h("input", { type: "checkbox", checked: true });
    const list = h("div");
    const header = h("div.note");

    /** Current pose = joint targets (what you commanded), falling back to measured. While walking,
     *  only the joints arm control moves: the legs' angles are the controller's, not part of the pose. */
    const currentPose = () => {
      const j = api.latest?.joints || {};
      const upper = api.status?.upper_body ? new Set(api.status.upper_body) : null;
      return Object.fromEntries(Object.entries(j).filter(([n]) => !upper || upper.has(n)).map(([n, v]) => [n, v[3] ?? v[0]]));
    };

    /** Full pose reached at the end of frame i (frames may hold only the joints that moved). */
    const poseAt = (i) => {
      const pose = {};
      for (const f of frames.slice(0, i + 1)) Object.assign(pose, f.pose);
      return pose;
    };

    const capture = (replaceIndex = null) => {
      let pose = currentPose();
      if (onlyMoved.checked) {
        const before = replaceIndex === null ? poseAt(frames.length - 1) : poseAt(replaceIndex - 1);
        pose = Object.fromEntries(Object.entries(pose).filter(([n, v]) => Math.abs(v - (before[n] ?? 0)) > MOVED));
        if (!Object.keys(pose).length && replaceIndex === null) return toast("Nothing moved since the last keyframe. Move a joint, then add it.");
      }
      if (replaceIndex === null) frames.push({ duration: 1.0, hold: 0, pose });
      else frames[replaceIndex].pose = pose;
      render();
    };

    const play = (subset, home) => api.send({ type: "run_keyframes", keyframes: subset, return_home: home });

    const render = () => {
      header.textContent = editingId ? `Editing ${editingId}` : frames.length ? "New gesture (unsaved)" : "";
      saveBtn.textContent = editingId ? "Save changes" : "Save as new";
      delBtn.hidden = !editingId;
      list.replaceChildren(...frames.map((f, i) => {
        const num = (key, min, max) => h("input", { type: "number", min, max, step: 0.1, value: f[key],
          onchange: (e) => (f[key] = Math.min(max, Math.max(min, Number(e.target.value) || min))) });
        const move = (d) => () => { const j = i + d; if (j < 0 || j >= frames.length) return; [frames[i], frames[j]] = [frames[j], frames[i]]; render(); };
        const names = Object.entries(f.pose).map(([n, v]) => `${n.toLowerCase()} ${deg(v).toFixed(0)}°`).join(", ");
        return h("div.kf", {},
          h("span.idx", {}, i + 1),
          h("div.times", {}, "move", num("duration", 0.05, 30), "s  hold", num("hold", 0, 30), "s"),
          h("div.ops", {},
            h("button.btn.small", { title: "Go to this pose", onclick: () => play([{ ...f, pose: poseAt(i), duration: 1.0, hold: 0 }], false) }, "Go"),
            h("button.btn.small", { title: "Replace with the current pose", onclick: () => capture(i) }, "Set"),
            h("button.btn.small", { title: "Move up", onclick: move(-1) }, "↑"),
            h("button.btn.small", { title: "Move down", onclick: move(1) }, "↓"),
            h("button.btn.small.danger", { title: "Delete keyframe", onclick: () => { frames.splice(i, 1); render(); } }, "✕")),
          h("div.joints-list", {}, names || "(no joints changed)"));
      }));
      if (!frames.length) list.append(h("p.note", {}, "No keyframes yet. Pose the robot, then press Add keyframe."));
    };

    const save = async () => {
      if (!frames.length) return toast("Add at least one keyframe", "error");
      const body = { label: label.value.trim() || "Untitled", category: category.value.trim() || "Recorded",
        return_home: returnHome.checked, keyframes: frames };
      try {
        const res = editingId ? await api.put(`/api/gestures/${editingId}`, body) : await api.post("/api/gestures", body);
        editingId = res.id;
        api.emit("gestures-changed", res);
        toast(`Saved "${body.label}"`);
        render();
      } catch (e) { toast(e.message, "error"); }
    };

    const remove = async () => {
      if (!editingId || !del.confirming) { del.confirming = true; delBtn.textContent = "Click again to delete"; return; }
      try {
        api.emit("gestures-changed", await api.del(`/api/gestures/${editingId}`));
        toast("Gesture deleted");
        newGesture();
      } catch (e) { toast(e.message, "error"); }
    };
    const del = { confirming: false };

    const newGesture = () => {
      frames = []; editingId = null; label.value = ""; category.value = "Recorded"; returnHome.checked = true;
      del.confirming = false; delBtn.textContent = "Delete gesture";
      render();
    };

    api.on("edit-gesture", (g) => {
      frames = structuredClone(g.keyframes);
      editingId = g.id; label.value = g.label; category.value = g.category; returnHome.checked = g.return_home;
      del.confirming = false; delBtn.textContent = "Delete gesture";
      render();
    });

    const saveBtn = h("button.btn.primary", { onclick: save }, "Save as new");
    const delBtn = h("button.btn.danger", { onclick: remove, hidden: true }, "Delete gesture");

    el.append(
      h("div.card", {}, h("h3", {}, "How it works"),
        h("ol.steps", {},
          h("li", {}, "Pose the robot with the Joints tab, teleop, or a gesture."),
          h("li", {}, "Press ", h("b", {}, "Add keyframe"), ". Repeat for each pose."),
          h("li", {}, "Set how long each move takes, check it with ", h("b", {}, "Play"), ", then save."))),
      h("div.card", {},
        h("div.row", {},
          h("button.btn.primary", { onclick: () => capture() }, "Add keyframe"),
          h("button.btn", { onclick: () => frames.length && play(frames, returnHome.checked) }, "Play"),
          h("button.btn", { onclick: () => api.send({ type: "run_gesture", id: "py:home" }) }, "Home"),
          h("button.btn", { onclick: newGesture }, "Start over")),
        h("div.row", {}, h("label.check.note", {}, onlyMoved, "Store only joints that moved (gestures combine better)")),
        h("div.row", {}, header), list),
      h("div.card", {}, h("h3", {}, "Save gesture"),
        h("div.row", {}, label, category),
        h("div.row", {}, h("label.check", {}, returnHome, "Return to home pose at the end")),
        h("div.row", {}, saveBtn, delBtn)),
    );
    render();
  },
};
