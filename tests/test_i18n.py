"""Hebrew interface: the translator (web/js/i18n.js) run under Node, if it's installed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web" / "js"
SAMPLES = {
    "Simulator: walking": "סימולטור: הליכה",
    "Turn arm control on": "הפעלת שליטה בזרועות",
    "  Stand  ": "  עמידה  ",                                   # surrounding spaces kept
    "Switch to Real robot: walking": "מעבר לרובוט אמיתי: הליכה",
    "✗ Wave: the arms are busy: turn arm control off, or wait for the running move to finish":
        "✗ נפנוף: הזרועות תפוסות: כבו את השליטה בזרועות, או חכו שהתנועה הנוכחית תסתיים",
    "forward 0.25 m/s · turning left": "קדימה 0.25 מ'/ש' · פונה שמאלה",
    "r shoulder pitch": "כתף – קדימה/אחורה (ימין)",
    "Backend: Real robot: walking on eth0": "מצב: רובוט אמיתי: הליכה דרך eth0",
    "A sentence nobody translated": "A sentence nobody translated",   # unknown text stays English
    "chime.wav": "chime.wav",
}


@pytest.mark.skipif(not shutil.which("node"), reason="Node isn't installed")
def test_hebrew_translations():
    script = f"""
        globalThis.localStorage = {{ getItem: () => "he", setItem() {{}} }};
        const {{ t }} = await import({json.dumps((WEB / "i18n.js").as_uri())});
        console.log(JSON.stringify(Object.fromEntries({json.dumps(list(SAMPLES))}.map((s) => [s, t(s)]))));
    """
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == SAMPLES


def test_language_switch_is_in_the_page():
    html = (WEB.parent / "index.html").read_text()
    assert 'id="lang"' in html and "data-no-translate" in html
