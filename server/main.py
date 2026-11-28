"""
R1 web control server.

    r1-web                       # http://<this-pc>:8000, PIN printed in the terminal
    r1-web --pin 4321 --port 8080
    r1-web --desktop-viewer      # also open the MuJoCo desktop window

Anyone on your Wi-Fi who knows the PIN can move the robot. The PIN changes every start
unless you pass --pin or set R1_PIN.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import socket
import time
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from r1.gestures import GestureRegistry
from server.scene import Scene
from server.session import BACKENDS, SOUNDS, RobotSession, SessionError, joint_groups, sound_file

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
GESTURES = ROOT / "gestures"
COOKIE = "r1_auth"
TELEMETRY_HZ = 30
MAX_SOUND_BYTES = 20 * 1024 * 1024


class Auth:
    """PIN login → random session token in an HttpOnly cookie. Slows down guessing."""

    def __init__(self, pin: str) -> None:
        self.pin = pin
        self.token = secrets.token_urlsafe(32)
        self._failures = 0
        self._locked_until = 0.0

    def login(self, pin: str) -> bool:
        if time.time() < self._locked_until:
            raise HTTPException(429, "Too many wrong PINs. Wait a minute.")
        if hmac.compare_digest(str(pin), self.pin):
            self._failures = 0
            return True
        self._failures += 1
        if self._failures >= 5:
            self._locked_until, self._failures = time.time() + 60, 0
        return False

    def ok(self, token: str | None) -> bool:
        return token is not None and hmac.compare_digest(token, self.token)


def web_version() -> str:
    h = hashlib.sha1()
    for f in sorted(WEB.rglob("*")):
        if f.is_file():
            st = f.stat()
            h.update(f"{f.relative_to(WEB)}:{st.st_size}:{st.st_mtime_ns}".encode())
    return h.hexdigest()[:10]


def create_app(pin: str, desktop_viewer: bool = False, fake_robot: bool = False) -> FastAPI:
    auth = Auth(pin)
    boot = secrets.token_hex(4)   # log numbers restart with the server; the page uses this to notice
    registry = GestureRegistry(GESTURES)
    scene = Scene()
    clients: set[WebSocket] = set()
    state: dict = {}

    def telemetry_frame(session: RobotSession, last_log: int) -> tuple[str, int]:
        snap, positions, base = session.snapshot()
        logs = session.logs_since(last_log)
        if logs:
            last_log = logs[-1]["seq"]
        msg = json.dumps({"type": "telemetry", "t": time.time(), "status": session.status(),
                          "poses": scene.poses(positions, base), "logs": logs, **snap})
        return msg, last_log

    async def telemetry_loop():
        last_log = 0
        while True:
            await asyncio.sleep(1 / TELEMETRY_HZ)
            session: RobotSession = state["session"]
            if not clients:
                continue
            try:
                # in a worker thread: snapshot() waits while a backend switch holds the session lock
                msg, last_log = await asyncio.to_thread(telemetry_frame, session, last_log)
            except Exception as e:   # e.g. mid backend switch
                print("telemetry:", e)
                continue
            for ws in list(clients):
                try:
                    await ws.send_text(msg)
                except Exception:
                    clients.discard(ws)

    @asynccontextmanager
    async def lifespan(app):
        state["session"] = app.state.session = RobotSession(registry, desktop_viewer=desktop_viewer,
                                                            fake_robot=fake_robot)
        task = asyncio.create_task(telemetry_loop())
        yield
        task.cancel()
        state["session"].close()

    app = FastAPI(title="R1 control", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    @app.middleware("http")
    async def revalidate(request: Request, call_next):
        # Browsers must check back every time (a cheap 304 when unchanged). Otherwise they mix
        # cached and fresh files after an update: old JS, or an old mesh blob with new metadata.
        resp = await call_next(request)
        resp.headers.setdefault("Cache-Control", "no-cache")
        return resp
    app.state.auth = auth

    def require_auth(request: Request):
        if not auth.ok(request.cookies.get(COOKIE)):
            raise HTTPException(401, "Log in first")

    def session() -> RobotSession:
        return state["session"]

    # ---- Pages & auth ----

    # The page loads its files from /static/<version>/..., a fresh address whenever any file in
    # web/ changes. Copies a browser saved under an older address can then never be used by mistake.
    version = web_version()

    @app.get("/")
    def index():
        html = (WEB / "index.html").read_text().replace('"/static/', f'"/static/{version}/')
        return HTMLResponse(html)

    app.mount(f"/static/{version}", StaticFiles(directory=WEB), name="static_versioned")
    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.post("/api/login")
    async def login(request: Request):
        body = await request.json()
        if not auth.login(str(body.get("pin", ""))):
            raise HTTPException(403, "Wrong PIN")
        resp = JSONResponse({"ok": True})
        resp.set_cookie(COOKIE, auth.token, httponly=True, samesite="strict", max_age=7 * 24 * 3600)
        return resp

    @app.post("/api/logout")
    def logout():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE)
        return resp

    # ---- Read-only info ----

    @app.get("/api/info", dependencies=[Depends(require_auth)])
    def info():
        from r1 import speech
        installed = speech.available()
        return {"joints": joint_groups(), "backends": BACKENDS, "status": session().status(),
                "hebrew_voices": [{"id": v, "label": label, "installed": installed[v]} for v, label in speech.VOICES.items()]}

    @app.get("/api/speech/{clip}", dependencies=[Depends(require_auth)])
    def speech_clip(clip: str):
        try:
            return Response(session().speech_clip(clip), media_type="audio/wav")
        except SessionError as e:
            raise HTTPException(404, str(e))

    @app.get("/api/scene", dependencies=[Depends(require_auth)])
    def scene_meta():
        return Response(scene.meta_json(), media_type="application/json")

    @app.get("/api/scene/meshes.bin", dependencies=[Depends(require_auth)])
    def scene_meshes():
        return Response(scene.mesh_blob(), media_type="application/octet-stream",
                        headers={"Cache-Control": "private, max-age=86400"})

    # ---- Gestures ----

    def gestures_payload():
        return {"gestures": [g.to_json() for g in registry.all()], "errors": registry.errors}

    @app.get("/api/gestures", dependencies=[Depends(require_auth)])
    def list_gestures():
        return gestures_payload()

    @app.post("/api/gestures/reload", dependencies=[Depends(require_auth)])
    def reload_gestures():
        registry.reload()
        return gestures_payload()

    @app.post("/api/gestures", dependencies=[Depends(require_auth)])
    async def create_gesture(request: Request):
        try:
            gid = registry.save_keyframes(await request.json())
        except ValueError as e:
            raise HTTPException(400, str(e))
        session().log(f"Saved gesture {gid}")
        return {"id": gid, **gestures_payload()}

    @app.put("/api/gestures/{gid}", dependencies=[Depends(require_auth)])
    async def update_gesture(gid: str, request: Request):
        try:
            registry.save_keyframes(await request.json(), gid=gid)
        except ValueError as e:
            raise HTTPException(400, str(e))
        session().log(f"Updated gesture {gid}")
        return {"id": gid, **gestures_payload()}

    @app.delete("/api/gestures/{gid}", dependencies=[Depends(require_auth)])
    def delete_gesture(gid: str):
        try:
            registry.delete_keyframes(gid)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except KeyError as e:
            raise HTTPException(404, str(e))
        session().log(f"Deleted gesture {gid}")
        return gestures_payload()

    # ---- The robot's own moves ----

    @app.get("/api/arm_actions", dependencies=[Depends(require_auth)])
    def arm_actions():   # plain def: FastAPI runs it in a worker thread, so a slow robot can't block
        try:
            return session().arm_action_list()
        except SessionError as e:
            raise HTTPException(400, str(e))

    # ---- Sounds (WAV files in sounds/) ----

    def sounds_payload():
        SOUNDS.mkdir(exist_ok=True)
        files = sorted(SOUNDS.glob("*.wav"), key=lambda f: f.name.lower())
        return {"sounds": [{"name": f.name, "bytes": f.stat().st_size} for f in files]}

    def checked_sound(name: str) -> Path:
        try:
            return sound_file(name)
        except SessionError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/sounds", dependencies=[Depends(require_auth)])
    def list_sounds():
        return sounds_payload()

    @app.get("/api/sounds/{name}", dependencies=[Depends(require_auth)])
    def get_sound(name: str):
        path = checked_sound(name)
        if not path.is_file():
            raise HTTPException(404, f"No sound called {name}")
        return FileResponse(path, media_type="audio/wav")

    @app.put("/api/sounds/{name}", dependencies=[Depends(require_auth)])
    async def upload_sound(name: str, request: Request):
        path = checked_sound(name)
        too_big = HTTPException(413, "That file is too big (20 MB at most)")
        if int(request.headers.get("content-length") or 0) > MAX_SOUND_BYTES:
            raise too_big   # before reading it into memory
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_SOUND_BYTES:
                raise too_big
        def save():
            from r1.audio import load_wav
            SOUNDS.mkdir(exist_ok=True)
            tmp = path.with_suffix(".upload")
            tmp.write_bytes(body)
            try:
                load_wav(tmp)   # refuse anything the robot couldn't play
            except Exception as e:
                tmp.unlink()
                raise HTTPException(400, f"{name} isn't a WAV file the robot can play ({e})")
            tmp.replace(path)
        await asyncio.to_thread(save)
        session().log(f"Added sound {name}")
        return sounds_payload()

    @app.delete("/api/sounds/{name}", dependencies=[Depends(require_auth)])
    def delete_sound(name: str):
        path = checked_sound(name)
        if not path.is_file():
            raise HTTPException(404, f"No sound called {name}")
        path.unlink()
        session().log(f"Deleted sound {name}")
        return sounds_payload()

    # ---- Live control ----

    # Every command runs in a worker thread: one that waits on the robot (or on a backend switch)
    # must never freeze the event loop, which also serves STOP, telemetry and page loads.
    def handlers(s: RobotSession):
        return {
            "stop":          lambda m: s.stop(),
            "run_gesture":   lambda m: s.run_gesture(m["id"], m.get("params")),
            "run_keyframes": lambda m: s.run_keyframes(m["keyframes"], m.get("return_home", False)),
            "set_joints":    lambda m: s.set_joints(m["joints"]),
            "jog":           lambda m: s.jog(m["deltas"]),
            "backend":       lambda m: s.switch_backend(m["kind"], m.get("interface", "eth0"),
                                                        m.get("fixed_base"), bool(m.get("confirmed"))),
            "fixed_base":    lambda m: s.set_fixed_base(bool(m["value"])),
            "reset_sim":     lambda m: s.reset_sim(),
            "loco":          lambda m: s.loco_action(m["action"]),
            "loco_move":     lambda m: s.loco_move(m["vx"], m["vy"], m["wz"]),
            "safety":        lambda m: s.set_safety(m.get("enabled"), m.get("max_speed_deg"), m.get("gain_scale")),
            "loco_speed":    lambda m: s.set_speed_mode(m["mode"]),
            "arm_control":   lambda m: s.set_arm_control(bool(m["on"])),
            "arm_action":    lambda m: s.run_arm_action(m.get("id"), m.get("name")),
            "say":           lambda m: s.say(m["text"]),
            "hebrew_voice":  lambda m: s.set_hebrew_voice(m["voice"]),
            "volume":        lambda m: s.set_volume(m["percent"]),
            "led":           lambda m: s.set_led(*m["rgb"]),
            "play_sound":    lambda m: s.play_sound(m["name"]),
            "stop_sound":    lambda m: s.stop_sound(),
        }

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        if not auth.ok(ws.cookies.get(COOKIE)):
            await ws.close(code=4401)
            return
        await ws.accept()
        clients.add(ws)
        s = session()
        await ws.send_text(json.dumps({"type": "hello", "boot": boot, "status": s.status(), "logs": s.logs_since(0)[-30:]}))
        async def run(msg: dict) -> None:
            entry = handlers(session()).get(msg.get("type"))
            try:
                if entry is None:
                    raise ValueError(f"Unknown command {msg.get('type')}")
                await asyncio.to_thread(entry, msg)
            except (SessionError, KeyError, ValueError) as e:
                await ws.send_text(json.dumps({"type": "error", "message": str(e).strip("'\"")}))
            except Exception as e:   # a bug, not a user mistake: report it and keep serving
                traceback.print_exc()
                await ws.send_text(json.dumps({"type": "error", "message": f"{type(e).__name__}: {e}"}))

        # Commands run in order from a queue. STOP jumps it: it runs at once, even while a slow
        # command is still waiting on the robot, and throws away whatever was queued behind it.
        queue: asyncio.Queue = asyncio.Queue()

        async def worker() -> None:
            while True:
                await run(await queue.get())

        worker_task = asyncio.create_task(worker())
        try:
            while True:
                msg = json.loads(await ws.receive_text())
                if msg.get("type") == "stop":
                    while not queue.empty():
                        queue.get_nowait()
                    await run(msg)
                else:
                    if queue.qsize() >= 50:   # stuck behind a slow call: old jogs are stale anyway
                        queue.get_nowait()
                    queue.put_nowait(msg)
        except WebSocketDisconnect:
            pass
        finally:
            worker_task.cancel()
            clients.discard(ws)

    return app


def _lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))   # no packet is sent; just picks the outgoing interface
            return s.getsockname()[0]
    except OSError:
        return None


def main() -> None:
    import uvicorn
    p = argparse.ArgumentParser(description="R1 web control")
    p.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable on your Wi-Fi, 127.0.0.1 = this PC only")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--pin", default=os.environ.get("R1_PIN"), help="Login PIN (default: random each start)")
    p.add_argument("--desktop-viewer", action="store_true", help="Also open the MuJoCo desktop window")
    p.add_argument("--fake-robot", action="store_true",
                   help="Rehearse with tools/fake_robot.py: choose 'Real robot: joint control', interface lo")
    a = p.parse_args()
    pin = a.pin or f"{secrets.randbelow(10**6):06d}"

    print("\n  Unitree R1 web control")
    print(f"  This PC:   http://localhost:{a.port}")
    if a.host == "0.0.0.0" and (ip := _lan_ip()):
        print(f"  Phone:     http://{ip}:{a.port}   (same Wi-Fi)")
    print(f"  PIN:       {pin}")
    if a.fake_robot:
        print("  Fake-robot rehearsal: Robot tab → 'Real robot: joint control', interface 'lo'")
    print()
    uvicorn.run(create_app(pin, a.desktop_viewer, a.fake_robot), host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
