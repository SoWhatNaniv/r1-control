// Interface language. English is the source text everywhere; in Hebrew, translate() swaps each
// text node and placeholder/title/aria-label for its translation as it appears or changes
// (a MutationObserver), so panels and server messages stay plain English in the code.
// Texts not in the dictionary stay English: add them to i18n_he.js.
import HE from "./i18n_he.js";

const KEY = "r1.lang";
// The saved choice, else the device's language (a phone set to Hebrew opens in Hebrew)
export const lang = (() => {
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch {}
  return saved || ((navigator.language || "").toLowerCase().startsWith("he") ? "he" : "en");
})();
export const isHebrew = lang === "he";

export function setLang(l) {
  try { localStorage.setItem(KEY, l); } catch {}
  location.reload();
}

const exact = new Map(Object.entries(HE.exact));
const cache = new Map();

/** English → current language. Keeps surrounding spaces; unknown text comes back unchanged. */
export function t(s) {
  if (!isHebrew || typeof s !== "string" || !/[A-Za-z]/.test(s)) return s;
  const hit = cache.get(s);
  if (hit !== undefined) return hit;
  const core = s.trim();
  let out = exact.get(core);
  if (out === undefined) {
    for (const [re, fn] of HE.patterns) {
      const m = re.exec(core);
      if (m) { out = fn(...m.slice(1)); break; }
    }
  }
  out = out === undefined ? s : s.slice(0, s.indexOf(core)) + out + s.slice(s.indexOf(core) + core.length);
  if (cache.size > 5000) cache.clear();   // live readouts ("now 12°") would otherwise grow it forever
  cache.set(s, out);
  return out;
}

const ATTRS = ["placeholder", "title", "aria-label"];

/** Hebrew: right-to-left page, and every text translated now and whenever it changes. */
export function startTranslating(root = document.documentElement) {
  if (!isHebrew) return;
  document.documentElement.lang = "he";
  document.documentElement.dir = "rtl";
  const text = (n) => { const v = t(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; };
  const attrs = (el) => { for (const a of ATTRS) if (el.hasAttribute(a)) { const v = el.getAttribute(a), tv = t(v); if (tv !== v) el.setAttribute(a, tv); } };
  const walk = (node) => {
    if (node.nodeType === Node.TEXT_NODE) return text(node);
    if (node.nodeType !== Node.ELEMENT_NODE || node.closest("code, kbd, [data-no-translate]")) return;
    attrs(node);
    const it = document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.nodeType === Node.ELEMENT_NODE && n.matches("code, kbd, script, style, [data-no-translate]")
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) });
    for (let n = it.nextNode(); n; n = it.nextNode()) n.nodeType === Node.TEXT_NODE ? text(n) : attrs(n);
  };
  walk(root);
  document.title = t(document.title);
  new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === "childList") m.addedNodes.forEach(walk);
      else if (m.type === "characterData") { if (!m.target.parentElement?.closest("code, kbd, [data-no-translate]")) text(m.target); }
      else attrs(m.target);
    }
  }).observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
}
