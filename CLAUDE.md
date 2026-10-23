# Notes for working on this project

User-facing docs are in `README.md`. This file is the handover for the next coding session:
what is verified, the rules that past bugs taught us, and what is still open.

The owner is not a robotics engineer. Explain things plainly and show results (3D view,
screenshots) rather than only describing them.

## Setup and checks

- `bash setup.sh` rebuilds `.venv` (Python **3.12**, not 3.13+: cyclonedds 0.10.2 breaks there)
  and the git-ignored `third_party/cyclonedds` + `third_party/unitree_sdk2_python`.
- `make test` runs 105 tests (about 35 s) and must stay green.
- Entry points: `r1` (app/cli.py), `r1-web` (server/main.py), `r1-dashboard`.
- When killing test servers, don't put the pkill pattern in a command whose own text matches it
  (that kills the shell itself, exit 144). Use `pgrep -f "r1-we[b]"`.

## Verified facts (taken from Unitree's own files; no need to re-check)

- `JointId` values are the HG DDS motor slots from
  `unitree_sdk2_python/example/r1/low_level/r1_low_level_example.py`: legs 0–11, waist roll 12 /
  yaw 13, left arm 15–19, right arm 22–26, head 29–30. Slots 14, 20, 21, 27, 28 are unused.
  An early version guessed the layout from spec sheets and got it wrong. Never guess joints.
- The official MuJoCo model (`simulator/assets/r1`, from unitree_mujoco, BSD-3) has **no head
  joints**. Its actuator index equals the motor slot.
- Elbow 0 means the forearm is bent 90°; +1.57 means straight. Shoulder pitch negative = arm forward/up.
- With `fixed_base=False` the robot falls within 1–2 s: joint PD control alone can't balance it.
- GNOME/Wayland: the MuJoCo viewer needs `PYGLFW_LIBRARY_VARIANT=x11` (set in
  `simulator/__init__.py`), and the viewer thread must be joined before exit or GLFW segfaults.
- Check new gestures visually (offscreen render with `MUJOCO_GL=egl`, or the web 3D view)
  before saying they work.

## Rules learned from real bugs

- **Never block the asyncio loop in `server/`.** Robot calls (LocoClient RPCs time out after
  3–10 s) and the session lock run through `asyncio.to_thread` from a per-connection queue.
  STOP skips the queue and empties it. Walking moves go through the single "newest only" sender
  thread (`session._loco_sender`). Any new handler that touches hardware or the lock goes
  the same way. Any new client-side stream (walk, teleop) must obey the "stop" event latch.
- **No browser caching.** Middleware sends `Cache-Control: no-cache`, the mesh URL carries
  `?v=<hash>`, and `index.html` links `/static/<web_version()>/...`. Keep CSS font URLs relative.
- Unitree SDK wrappers (`Move`, `Damp`, `StandUp`...) drop the RPC result code, so
  `src/r1/loco.py` calls `SetVelocity` / `SetFsmId` / `SetTaskId` directly and raises on non-zero.
- `clamp_joint` raises on NaN/inf (NaN used to become the upper limit).
- `RealRobot` reports `connected=False` after 0.5 s without lowstate. Its control loop survives
  exceptions (`status.robot_error`).
- Safety mode (`SafetyLimits` in `robot.py`: 30°/s, 50% kp) is ON by default for real hardware.
- Regression tests for all of this are in `tests/test_server.py` and `tests/test_safety.py`.

## Web UI conventions ("lab test bench" look)

- Tokens: bench `#EEF0F4`, surfaces `#FBFCFD`, ink `#1D2230`, 3D cell `#1B2130`, interactive
  indigo `#4351D6`. Red `#D3261C` and safety yellow `#F5C400` are **only** for stop and hardware
  warnings (`.warnbox` hazard stripe).
- Fonts: Barlow + Barlow Condensed 600, vendored in `web/vendor/fonts` (no CDNs: the app must
  work offline at events).
- E-stop mushroom: in the 3D cell corner on desktop, fixed at thumb reach on phones. It must never
  cover controls, and a test asserts it is in the HTML.
- New panels reuse `.card` / `.btn` / `.warnbox`. Sections are separated by hairlines, headings are sentence case.
- Performance: 3D renders on demand, three.js lazy-loads after login, DPR capped at 1.5, charts
  redraw only when dirty.
- Browser checks: Playwright plugin with Chrome; save screenshots under `.playwright-mcp/` (git-ignored).

## Status (2026-10-23)

- No hardware yet. All real-robot paths have only been tested against `tools/fake_robot.py`
  (`r1-web --fake-robot`, interface `lo`).
- Unverified on hardware: head limits, joint sign conventions, motor heat limits
  (`WARM_C` 65 / `HOT_C` 80 in `server/session.py` are guesses).
- Questions for Unitree: does the R1 have an arm SDK like the G1/H2 (custom arm moves while
  Unitree balances)? What mode name re-enables the walking controller after joint control's
  `ReleaseMode`? What are the real motor temperature limits?
- End goal: an app to take to events and make the robot perform. Next steps offered but not
  started: an "event screen" (big buttons, show sequences, locked settings), and running the app
  on the robot's onboard PC with a travel router so no cable is needed.
- The reseller question list and event plan are in the "R1 Robot Guide" doc:
  https://claude.ai/code/artifact/5d7d2c13-219a-4056-8a81-5ed8ed48b345
