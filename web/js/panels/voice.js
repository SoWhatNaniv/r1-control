// The robot's voice, sounds and lights. On the real robot they come out of the robot; in the
// simulator this browser speaks and plays the sounds instead, so a show can be rehearsed.
import { h } from "../ui.js";

const PHRASES = ["Hello! I'm R1.", "Welcome!", "Thank you for coming!", "Nice to meet you!"];
const PHRASES_HE = ["שלום! אני הרובוט אר אחת.", "ברוכים הבאים!", "תודה שבאתם!", "נעים מאוד להכיר!"];
const COLOURS = [["White", [255, 255, 255]], ["Blue", [40, 90, 255]], ["Green", [30, 200, 90]],
  ["Purple", [150, 60, 230]], ["Orange", [255, 120, 0]], ["Off", [0, 0, 0]]];
const hex = (rgb) => "#" + rgb.map((v) => v.toString(16).padStart(2, "0")).join("");

export default {
  id: "voice", title: "Voice", slot: "side",

  mount(el, { api, toast }) {
    // ---- Simulator: this browser is the robot's speaker ----
    let player = null;
    api.on("log", (e) => {
      if (e.replay || !api.status?.simulated) return;   // old lines on (re)connect must not replay
      const play = (url) => {
        player?.pause();
        player = new Audio(url);
        player.play().catch(() => toast("Click anywhere on the page once, then play again: the browser blocks sound until you do", "error"));
      };
      if (e.clip) play(`/api/speech/${encodeURIComponent(e.clip)}`);   // Hebrew: made on the server, as on the robot
      else if (e.say && window.speechSynthesis) {
        speechSynthesis.cancel();
        speechSynthesis.speak(new SpeechSynthesisUtterance(e.say));
      }
      if (e.sound) play(`/api/sounds/${encodeURIComponent(e.sound)}`);
      if (e.sound_stop) { player?.pause(); window.speechSynthesis?.cancel(); }
    });
    api.on("stop", () => { player?.pause(); window.speechSynthesis?.cancel(); });

    // ---- Speech ----
    const text = h("input", { placeholder: "Type what the robot should say", maxLength: 300, dir: "auto", style: { flex: "1 1 200px" } });
    const say = (t) => t.trim() && api.send({ type: "say", text: t });
    const sayBtn = h("button.btn.primary", { onclick: () => say(text.value) }, "Say it");
    text.addEventListener("keydown", (e) => { if (e.key === "Enter") say(text.value); });
    const syncSay = () => (sayBtn.disabled = !text.value.trim());   // nothing typed: nothing to say
    text.addEventListener("input", syncSay);
    syncSay();
    const phrases = PHRASES.map((p) => h("button.btn", { onclick: () => say(p) }, p));
    const phrasesHe = PHRASES_HE.map((p) => h("button.btn", { onclick: () => say(p), dir: "rtl", lang: "he" }, p));

    // Hebrew is spoken by a voice on this PC (the robot's own voice has no Hebrew)
    const voices = api.info.hebrew_voices || [];
    const heVoice = h("select", { onchange: () => api.send({ type: "hebrew_voice", voice: heVoice.value }) },
      voices.map((v) => h("option", { value: v.id, disabled: !v.installed }, v.label + (v.installed ? "" : " (not installed)"))));
    const heNote = h("div.note");

    // ---- Sounds ----
    const soundList = h("div");
    const showSounds = ({ sounds }) => {
      soundList.replaceChildren(...sounds.map((s) => h("div.row.sound", {},
        h("button.btn", { onclick: () => api.send({ type: "play_sound", name: s.name }), title: "Play" }, "▶ ", s.name),
        h("span.note.grow", {}, s.bytes < 1024 * 1024 ? `${Math.ceil(s.bytes / 1024)} KB` : `${(s.bytes / 1024 / 1024).toFixed(1)} MB`),
        h("button.btn.ghost", { title: `Delete ${s.name}`, onclick: async () => {
          if (!confirm(`Delete ${s.name}?`)) return;
          try { showSounds(await api.del(`/api/sounds/${encodeURIComponent(s.name)}`)); } catch (e) { toast(e.message, "error"); }
        } }, "Delete"))));
      if (!sounds.length) soundList.append(h("div.note", {}, "No sounds yet. Add WAV files below."));
    };
    const loadSounds = () => api.get("/api/sounds").then(showSounds).catch((e) => toast(e.message, "error"));
    const upload = h("input", { type: "file", accept: ".wav,audio/wav", multiple: true, onchange: async () => {
      for (const f of upload.files) {
        const name = f.name.replace(/[^\w\- ().]/g, "_").replace(/\.wave?$/i, "") + ".wav";
        try {
          const res = await fetch(`/api/sounds/${encodeURIComponent(name)}`, { method: "PUT", body: f, credentials: "same-origin" });
          if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
          showSounds(await res.json());
        } catch (e) { toast(e.message.includes(f.name) ? e.message : `${f.name}: ${e.message}`, "error"); }
      }
      upload.value = "";
    } });

    // ---- Volume ----
    const volume = h("input", { type: "range", min: 0, max: 100, step: 5, value: 70 });
    const volVal = h("span.num", { style: { width: "44px", textAlign: "end" } }, "70%");
    volume.oninput = () => (volVal.textContent = `${volume.value}%`);
    volume.onchange = () => api.send({ type: "volume", percent: Number(volume.value) });

    // ---- Lights ----
    const picker = h("input", { type: "color", value: "#ffffff", onchange: () => {
      const v = picker.value; api.send({ type: "led", rgb: [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16)) });
    } });
    const swatches = COLOURS.map(([name, rgb]) => h("button.btn.swatch", { onclick: () => api.send({ type: "led", rgb }) },
      h("span.dot", { style: { background: name === "Off" ? "transparent" : hex(rgb) } }), name));
    const ledNow = h("span.pill.subtle", {}, "Lights: not set");

    const simNote = h("div.note", { hidden: true, style: { marginBottom: "8px" } },
      "Simulator: this browser speaks and plays the sounds instead of the robot. Volume and lights are only remembered.");
    api.on("status", (s) => {
      simNote.hidden = !s.simulated;
      if (s.hebrew_voice && document.activeElement !== heVoice) heVoice.value = s.hebrew_voice;
      heNote.textContent = s.hebrew_voice === "piper"
        ? "The natural voice may only be used for non-commercial events (its recordings' licence). Switch to the robotic voice for paid or commercial events."
        : "The robotic voice is free for any use, including paid events.";
      if (s.volume != null && document.activeElement !== volume) { volume.value = s.volume; volume.oninput(); }
      ledNow.textContent = s.led ? `Lights: ${hex(s.led)}` : "Lights: not set";
      ledNow.style.borderColor = s.led ? hex(s.led) : "";
    });

    el.append(simNote,
      h("div.card", {}, h("h3", {}, "Speak"), h("div.row", {}, text, sayBtn), h("div.row", { style: { marginTop: "8px" } }, phrases),
        h("div.row", { style: { marginTop: "8px" } }, phrasesHe),
        h("div.note", { style: { marginTop: "8px" } }, "English uses the robot's own voice. Hebrew is spoken by a voice on this PC and played through the robot's speaker.")),
      h("div.card", {}, h("h3", {}, "Hebrew voice"), h("div.row", {}, heVoice), heNote,
        voices.some((v) => !v.installed) ? h("div.note", {}, "To install the natural voice, run ", h("code", {}, "make hebrew-voice"), " and restart r1-web.") : null),
      h("div.card", {}, h("h3", {}, "Sounds"), soundList,
        h("div.row", { style: { marginTop: "8px" } }, h("button.btn", { onclick: () => api.send({ type: "stop_sound" }) }, "Stop sound"),
          h("label.btn", {}, "Add WAV files…", h("span", { hidden: true }, upload))),
        h("div.note", {}, "Any WAV file works; it's converted for the robot's speaker (16 kHz mono).")),
      h("div.card", {}, h("h3", {}, "Volume"), h("div.row", {}, h("div.grow", {}, volume), volVal)),
      h("div.card", {}, h("h3", {}, "Lights"), h("div.row", {}, swatches),
        h("div.row", { style: { marginTop: "8px" } }, h("span.note", {}, "Any colour"), picker, ledNow)),
    );
    loadSounds();
  },
};
