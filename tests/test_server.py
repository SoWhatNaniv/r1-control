"""Web server: auth, scene export, gesture CRUD, and live control over the WebSocket."""
import json
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from server.main import create_app

PIN = "123456"


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(PIN)) as c:
        yield c


@pytest.fixture(scope="module")
def authed(client):
    assert client.post("/api/login", json={"pin": PIN}).status_code == 200
    return client


def next_telemetry(ws):
    """First telemetry frame produced after this call (frames queue up while a test sleeps)."""
    after = time.time()
    while True:
        m = json.loads(ws.receive_text())
        if m["type"] == "telemetry" and m["t"] >= after:
            return m


def test_api_needs_login():
    with TestClient(create_app(PIN)) as c:
        assert c.get("/api/info").status_code == 401
        assert c.post("/api/login", json={"pin": "000000"}).status_code == 403


def test_page_always_has_the_stop_button(client):
    """The emergency stop must be in the page itself, before any JavaScript runs."""
    html = client.get("/").text
    assert html.count('id="stop"') == 1
    assert "Escape" in client.get("/static/js/app.js").text   # Esc also stops


def test_info_lists_all_joints(authed):
    info = authed.get("/api/info").json()
    assert len(info["joints"]) == 26
    assert info["status"]["backend"] == "sim"


def test_mesh_blob_matches_meta(authed):
    meta = authed.get("/api/scene").json()
    blob = authed.get("/api/scene/meshes.bin").content
    n_verts = sum(m["vert_count"] for m in meta["meshes"])
    n_faces = sum(m["face_count"] for m in meta["meshes"])
    assert meta["vert_bytes"] == n_verts * 12
    assert len(blob) == n_verts * 12 + n_faces * 12
    faces = np.frombuffer(blob[meta["vert_bytes"]:], dtype=np.uint32).reshape(-1, 3)
    m0 = meta["meshes"][0]
    assert faces[: m0["face_count"]].max() < m0["vert_count"]   # local indices
    assert len(meta["geoms"]) == 40


def test_gestures_are_discovered(authed):
    data = authed.get("/api/gestures").json()
    ids = {g["id"] for g in data["gestures"]}
    assert {"py:wave", "py:home", "py:hello_combo", "kf:victory"} <= ids
    assert data["errors"] == []
    wave = next(g for g in data["gestures"] if g["id"] == "py:wave")
    assert {"name": "arm", "type": "choice", "choices": ["right", "left"], "default": "right"} in wave["params"]


def test_keyframe_gesture_crud(authed):
    body = {"label": "Test Pose", "keyframes": [{"duration": 0.5, "pose": {"R_ELBOW": 1.0}}]}
    gid = authed.post("/api/gestures", json=body).json()["id"]
    assert gid == "kf:test_pose"
    body["label"] = "Test Pose v2"
    authed.put(f"/api/gestures/{gid}", json=body)
    labels = {g["id"]: g["label"] for g in authed.get("/api/gestures").json()["gestures"]}
    assert labels[gid] == "Test Pose v2"
    authed.delete(f"/api/gestures/{gid}")
    assert gid not in {g["id"] for g in authed.get("/api/gestures").json()["gestures"]}


def test_bad_keyframes_rejected(authed):
    r = authed.post("/api/gestures", json={"label": "x", "keyframes": [{"pose": {"NOSE": 1}}]})
    assert r.status_code == 400 and "unknown joints" in r.json()["detail"]
    assert authed.delete("/api/gestures/py:wave").status_code == 400   # python ones are files


def test_ws_rejects_without_cookie():
    with TestClient(create_app(PIN)) as c:
        with pytest.raises(Exception):
            with c.websocket_connect("/ws") as ws:
                ws.receive_text()


def test_ws_telemetry_and_control(authed):
    with authed.websocket_connect("/ws") as ws:
        assert json.loads(ws.receive_text())["type"] == "hello"
        t = next_telemetry(ws)
        assert len(t["poses"]) == 40 * 7 and "R_ELBOW" in t["joints"]

        ws.send_text(json.dumps({"type": "set_joints", "joints": {"WAIST_YAW": 0.5}}))
        time.sleep(1.5)
        assert next_telemetry(ws)["joints"]["WAIST_YAW"][0] == pytest.approx(0.5, abs=0.05)

        ws.send_text(json.dumps({"type": "run_gesture", "id": "py:wave", "params": {"reps": 5}}))
        time.sleep(0.5)
        assert next_telemetry(ws)["status"]["busy"] == "Wave"
        ws.send_text(json.dumps({"type": "set_joints", "joints": {"WAIST_YAW": 0}}))
        err = json.loads(ws.receive_text())
        while err["type"] != "error":
            err = json.loads(ws.receive_text())
        assert "STOP" in err["message"]

        ws.send_text(json.dumps({"type": "stop"}))
        time.sleep(0.3)
        assert next_telemetry(ws)["status"]["busy"] is None

        ws.send_text(json.dumps({"type": "loco", "action": "start"}))
        msg = json.loads(ws.receive_text())
        while msg["type"] != "error":
            msg = json.loads(ws.receive_text())
        assert "real robot" in msg["message"]


def test_files_are_revalidated(authed):
    """Without this, browsers mix cached and fresh files after an update (old JS, old meshes)."""
    for path in ("/", "/static/js/app.js", "/api/scene"):
        assert authed.get(path).headers["cache-control"] == "no-cache"
    assert len(authed.get("/api/scene").json()["version"]) == 12   # meshes.bin?v=... can't go stale


def test_gesture_settings_are_checked(authed):
    with authed.websocket_connect("/ws") as ws:
        ws.receive_text()
        for params, needle in (({"arm": "middle"}, "arm must be one of"), ({"bogus": 1}, "no setting bogus"),
                               ({"reps": "lots"}, "must be a number")):
            ws.send_text(json.dumps({"type": "run_gesture", "id": "py:wave", "params": params}))
            msg = json.loads(ws.receive_text())
            while msg["type"] != "error":
                msg = json.loads(ws.receive_text())
            assert needle in msg["message"]
    wave = authed.app.state.session.registry.get("py:wave")
    assert wave.check_params({"reps": 500}) == {"arm": "right", "reps": 10}    # clamped to the range
    assert wave.check_params({"reps": 2.6})["reps"] == 3                       # whole number


def test_stop_jumps_a_slow_command(authed, monkeypatch):
    """A command stuck waiting on the robot must not delay STOP or freeze the server."""
    session = authed.app.state.session
    stopped = []
    monkeypatch.setattr(session, "reset_sim", lambda: time.sleep(3))
    monkeypatch.setattr(session, "stop", lambda: stopped.append(time.time()))
    with authed.websocket_connect("/ws") as ws:
        ws.receive_text()
        t0 = time.time()
        ws.send_text(json.dumps({"type": "reset_sim"}))
        ws.send_text(json.dumps({"type": "stop"}))
        next_telemetry(ws)                                   # telemetry keeps flowing meanwhile
        assert authed.get("/api/info").status_code == 200    # and so do requests
        deadline = time.time() + 2
        while not stopped and time.time() < deadline:
            time.sleep(0.02)
        assert stopped and stopped[0] - t0 < 1.0


def test_walking_moves_never_queue_up(authed):
    """With a slow robot, only the newest move is sent: a backlog would keep it walking after you let go."""
    session = authed.app.state.session
    calls = []

    class SlowLoco:
        def move(self, *v):
            calls.append(v)
            time.sleep(0.3)

    old = session.backend, session.loco
    session.backend, session.loco = "real_walk", SlowLoco()
    try:
        for i in range(30):                      # 3 s of joystick at 10 Hz, sent in a burst
            session.loco_move(0.1 * (i % 5), 0, 0)
        time.sleep(1.0)
        assert 1 <= len(calls) <= 3
        assert calls[-1] == (0.1 * (29 % 5), 0.0, 0.0)  # the newest one
    finally:
        session.backend, session.loco = old


def test_page_files_have_a_versioned_address(client):
    """Browsers that saved older copies can't reuse them: every update gets a new address."""
    html = client.get("/").text
    src = html.split('<script type="module" src="')[1].split('"')[0]
    assert src.startswith("/static/") and src.count("/") == 4    # /static/<version>/js/app.js
    assert client.get(src).status_code == 200
    assert '"/static/vendor/' not in html                         # the import map follows too


def test_malformed_keyframes_get_a_clear_error(authed):
    for body in ({"keyframes": [{"pose": {"R_ELBOW": None}}]}, {"keyframes": ["not a keyframe"]},
                 {"keyframes": [{"pose": {"R_ELBOW": 1}, "duration": None}]}):
        r = authed.post("/api/gestures", json=body)
        assert r.status_code == 400, r.text


def test_hot_motors_warn_and_block_new_motions(authed, monkeypatch):
    """A warm motor is reported once, a hot one also refuses new motions, and cooling down is announced."""
    from server.session import HOT_C, WARM_C, motor_heat
    session = authed.app.state.session
    real_state = session.robot.get_state
    temps = {"L_KNEE": WARM_C + 1}

    def heated():
        s = real_state()
        for jid, js in s.joints.items():
            js.temperature = temps.get(jid.name, 35.0)
        return s

    monkeypatch.setattr(session.robot, "get_state", heated)
    seq = session.logs_since(0)[-1]["seq"]
    for _ in range(3):
        session.snapshot()
    heat = session.snapshot()[0]["heat"]
    assert heat["level"] == "warm" and heat["motors"][0]["label"] == "left knee"
    assert session.snapshot()[0]["joints"]["L_KNEE"][4] == round(WARM_C + 1)
    warned = [e for e in session.logs_since(seq) if "warm" in e["msg"]]
    assert len(warned) == 1                                   # once, not every frame

    temps["L_KNEE"] = HOT_C + 2
    session.snapshot()
    with pytest.raises(Exception, match="left knee motor is .*cool down"):
        session.run_gesture("py:wave")
    assert session.busy is None

    temps["L_KNEE"] = WARM_C - 2                              # still near the line: no "cooled" yet
    session.snapshot()
    assert not any("cooled" in e["msg"] for e in session.logs_since(seq))
    temps.clear()
    session.snapshot()
    assert any("left knee motor has cooled down" in e["msg"] for e in session.logs_since(seq))
    assert motor_heat(heated())["level"] == "ok"
