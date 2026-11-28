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
        assert "walking mode" in msg["message"]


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


def wait_for(ws, check, timeout=5.0):
    """Telemetry frames until check(frame) is true."""
    end = time.time() + timeout
    while time.time() < end:
        t = next_telemetry(ws)
        if check(t):
            return t
    raise AssertionError("timed out")


def next_error(ws):
    while True:
        m = json.loads(ws.receive_text())
        if m["type"] == "error":
            return m["message"]


def test_simulator_walking_mode(authed):
    with authed.websocket_connect("/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "backend", "kind": "sim_walk"}))
        t = wait_for(ws, lambda t: t["status"]["backend"] == "sim_walk")
        assert t["status"]["walking"] and t["status"]["fsm"] == 4 and t["status"]["arm_control"] is False
        assert not t["status"]["joint_control"]

        # Arms belong to the controller until arm control is on
        ws.send_text(json.dumps({"type": "run_gesture", "id": "py:wave"}))
        assert "arm control" in next_error(ws)
        names = {p["name"] for p in authed.get("/api/arm_actions").json()["presets"]}
        assert "shake_hand" in names

        ws.send_text(json.dumps({"type": "loco", "action": "start"}))
        for _ in range(10):
            ws.send_text(json.dumps({"type": "loco_move", "vx": 0.4, "vy": 0, "wz": 0}))
            time.sleep(0.1)
        t = wait_for(ws, lambda t: t["status"]["fsm"] == 811)
        assert t["status"]["fsm_label"] == "Ready to walk"
        pelvis_x = t["poses"][0]
        assert pelvis_x > 0.1   # glided forward

        ws.send_text(json.dumps({"type": "arm_control", "on": True}))
        wait_for(ws, lambda t: t["status"]["arm_control"] and t["status"]["joint_control"])
        ws.send_text(json.dumps({"type": "arm_action", "id": 27}))
        assert "arm control off" in next_error(ws)
        ws.send_text(json.dumps({"type": "run_gesture", "id": "py:march", "params": {"steps": 2}}))
        t = wait_for(ws, lambda t: any("skipped" in l["msg"] for l in t["logs"]), timeout=15)

        ws.send_text(json.dumps({"type": "arm_control", "on": False}))
        wait_for(ws, lambda t: t["status"]["arm_control"] is False)
        ws.send_text(json.dumps({"type": "backend", "kind": "sim"}))
        wait_for(ws, lambda t: t["status"]["backend"] == "sim")


def test_simulator_speaks_through_the_browser(authed):
    with authed.websocket_connect("/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "say", "text": "  Hello   there "}))
        t = wait_for(ws, lambda t: any(l.get("say") for l in t["logs"]))
        assert [l["say"] for l in t["logs"] if l.get("say")] == ["Hello there"]
        ws.send_text(json.dumps({"type": "led", "rgb": [0, 300, -5]}))
        ws.send_text(json.dumps({"type": "volume", "percent": 40}))
        t = wait_for(ws, lambda t: t["status"]["volume"] == 40)
        assert t["status"]["led"] == [0, 255, 0]


def test_sound_files(authed, tmp_path, monkeypatch):
    import io
    import wave
    import server.main
    import server.session
    monkeypatch.setattr(server.session, "SOUNDS", tmp_path)
    monkeypatch.setattr(server.main, "SOUNDS", tmp_path)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:   # 44.1 kHz stereo: the server converts it for the robot
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100); w.writeframes(b"\0\0" * 2 * 4410)
    assert authed.put("/api/sounds/beep.wav", content=buf.getvalue()).json()["sounds"] == [{"name": "beep.wav", "bytes": len(buf.getvalue())}]
    assert authed.put("/api/sounds/bad.wav", content=b"not a wav").status_code == 400
    assert not (tmp_path / "bad.wav").exists() and not list(tmp_path.glob("*.upload"))
    assert authed.get("/api/sounds/beep.wav").content == buf.getvalue()
    for bad in ("..%2Fpyproject.toml", ".hidden.wav", "x.mp3"):
        assert authed.get(f"/api/sounds/{bad}").status_code in (400, 404)
    with authed.websocket_connect("/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "play_sound", "name": "beep.wav"}))
        wait_for(ws, lambda t: any(l.get("sound") == "beep.wav" for l in t["logs"]))
        ws.send_text(json.dumps({"type": "stop"}))
        wait_for(ws, lambda t: any(l.get("sound_stop") for l in t["logs"]))
    assert authed.delete("/api/sounds/beep.wav").json()["sounds"] == []


def test_wav_conversion_for_the_robot(tmp_path):
    import wave
    from r1.audio import RATE, load_wav
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes((np.full((48000, 2), 1000, "<i2")).tobytes())   # 1 s, stereo
    pcm = np.frombuffer(load_wav(path), "<i2")
    assert len(pcm) == RATE and abs(int(pcm[100]) - 1000) <= 1


def test_turning_arm_control_off_keeps_walking():
    from r1.gestures import GestureRegistry
    from server.main import GESTURES
    from server.session import RobotSession
    s = RobotSession(GestureRegistry(GESTURES))
    try:
        s.switch_backend("sim_walk")
        s.loco_action("start")
        s.set_arm_control(True)
        s.robot.set_walk_velocity(0.3, 0, 0, 5.0)
        s.set_arm_control(False)
        assert s.robot._walk_cmd == (0.3, 0, 0) and s.robot.sim_time < s.robot._walk_until
    finally:
        s.close()


def test_moves_list_mid_switch_says_wait_not_crash():
    """Found by clicking: the Moves tab asked for the list while a switch had cleared the clients
    but not yet the backend name, and the server answered with a 500 (AttributeError)."""
    from r1.gestures import GestureRegistry
    from server.main import GESTURES
    from server.session import RobotSession, SessionError
    s = RobotSession(GestureRegistry(GESTURES))
    try:
        s.switch_backend("sim_walk")
        s.loco = s.arms = None   # what _shutdown leaves while the new backend starts
        for call in (s.arm_action_list, lambda: s.run_arm_action(27), lambda: s.loco_action("stop")):
            with pytest.raises(SessionError, match="Still connecting"):
                call()
    finally:
        s.close()


def test_failed_controller_command_is_reported_once():
    """The clicker gets the error as a reply, so the log line is marked quiet: no second pop-up."""
    from r1.gestures import GestureRegistry
    from server.main import GESTURES
    from server.session import RobotSession, SessionError
    s = RobotSession(GestureRegistry(GESTURES))
    try:
        s.switch_backend("sim_walk")
        def refuse():
            raise RuntimeError("the controller refused")
        s.loco.start = refuse
        with pytest.raises(SessionError):
            s.loco_action("start")
        errors = [e for e in s.logs_since(0) if e["level"] == "error"]
        assert errors and all(e.get("quiet") for e in errors)
    finally:
        s.close()


def test_half_started_backend_is_closed(monkeypatch):
    """The robot connected but the walking service failed: the connection must not be left open."""
    import r1.loco
    from r1.gestures import GestureRegistry
    from server import session as sess
    from server.main import GESTURES
    closed = []

    class FakeArmSdk:
        def __init__(self, *a, **k): ...
        def set_safety(self, **k): ...
        def connect(self): ...
        def disconnect(self): closed.append(True)

    def no_loco(*a, **k):
        raise RuntimeError("walking service missing")

    monkeypatch.setattr(sess, "ArmSdkRobot", FakeArmSdk)
    monkeypatch.setattr(r1.loco, "Loco", no_loco)
    s = sess.RobotSession(GestureRegistry(GESTURES))
    try:
        s.switch_backend("real_walk", "lo")
        assert closed == [True] and s.backend == "sim" and s.loco is None
    finally:
        s.close()


def test_huge_sound_upload_refused_before_reading(authed):
    r = authed.put("/api/sounds/big.wav", content=b"x", headers={"content-length": str(50 * 1024 * 1024)})
    assert r.status_code == 413


def test_hebrew_is_spoken_by_a_voice_on_the_pc(authed, monkeypatch):
    from r1 import speech
    with authed.websocket_connect("/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "say", "text": "שלום לכולם"}))
        t = wait_for(ws, lambda t: any(l.get("clip") for l in t["logs"]))
        clip = next(l["clip"] for l in t["logs"] if l.get("clip"))
        wav = authed.get(f"/api/speech/{clip}")
        assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
        assert authed.get("/api/speech/999.wav").status_code == 404

        monkeypatch.setattr(speech, "available", lambda: {"espeak": True, "piper": False})
        ws.send_text(json.dumps({"type": "hebrew_voice", "voice": "piper"}))
        assert "make hebrew-voice" in next_error(ws)
    voices = {v["id"]: v for v in authed.get("/api/info").json()["hebrew_voices"]}
    assert set(voices) == {"espeak", "piper"} and "non-commercial" in voices["piper"]["label"]
