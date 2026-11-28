# Notes for working on this project

User-facing docs are in `README.md`. This file is the handover for the next coding session:
what is verified, the rules that past bugs taught us, and what is still open.

The owner is not a robotics engineer. Explain things plainly and show results (3D view,
screenshots) rather than only describing them.

## Setup and checks

- `bash setup.sh` rebuilds `.venv` (Python **3.12**, not 3.13+: cyclonedds 0.10.2 breaks there)
  and the git-ignored `third_party/cyclonedds` + `third_party/unitree_sdk2_python`.
- `make test` runs 138 tests (about 45 s) and must stay green. The Hebrew translator test needs Node.
- Entry points: `r1` (app/cli.py), `r1-web` (server/main.py), `r1-dashboard`.
- When killing test servers, don't put the pkill pattern in a command whose own text matches it
  (that kills the shell itself, exit 144). Use `pgrep -f "r1-we[b]"`, and kill and restart in
  separate commands: a restart's own `--port 8765` also matches a `port 876[5]` pattern.

## Verified facts (taken from Unitree's own files; no need to re-check)

- `JointId` values are the HG DDS motor slots from
  `unitree_sdk2_python/example/r1/low_level/r1_low_level_example.py`: legs 0–11, waist roll 12 /
  yaw 13, left arm 15–19, right arm 22–26, head 29–30. Slots 14, 20, 21, 27, 28 are unused.
  An early version guessed the layout from spec sheets and got it wrong. Never guess joints.
- The official MuJoCo model (`simulator/assets/r1`, from unitree_mujoco, BSD-3) has no head
  joints. **Our copy adds them** (head_pitch/head_yaw bodies, joints, actuators 29/30) and moves the
  head's mass out of the torso, all from `unitree_ros/robots/r1_description/R1.urdf` (2026-10-23).
  If you re-download the model, redo that edit. Actuator index equals the motor slot.
- Arm SDK (R1): publish HG `LowCmd_` on `rt/arm_sdk`; the blend weight is `mode_pr` 0–100 (the G1
  puts it in motor 29's q instead). 13 joints: both arms, waist yaw, head (`ARM_SDK_JOINTS`). From
  `unitree_sdk2` (C++) `example/r1/high_level/r1_arm_sdk_dds_example.cpp`; not in the Python SDK.
- Arm actions (service "arm", 7106/7107/7108/7113), voice (service "voice", same API as the G1),
  loco extras (GetFsmMode 7002, SetSpeedMode 7107) also exist only in the C++ SDK. Our Python
  clients in `src/r1/arm_actions.py`, `audio.py`, `loco.py` follow the C++ request formats.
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
  the same way. Any new client-side stream (walk, teleop) must obey the "stop" event latch. The Walk tab's
  "Stop moving" latches the same way (`dropInput`), or a held key re-sends "walk" 0.1 s later.
- **No browser caching.** Middleware sends `Cache-Control: no-cache`, the mesh URL carries
  `?v=<hash>`, and `index.html` links `/static/<web_version()>/...`. Keep CSS font URLs relative.
- Unitree SDK wrappers (`Move`, `Damp`, `StandUp`...) drop the RPC result code, so
  `src/r1/loco.py` calls `SetVelocity` / `SetFsmId` / `SetTaskId` directly and raises on non-zero.
- `clamp_joint` raises on NaN/inf (NaN used to become the upper limit).
- `RealRobot` reports `connected=False` after 0.5 s without lowstate. Its control loop survives
  exceptions (`status.robot_error`).
- Safety mode (`SafetyLimits` in `robot.py`: 30°/s, 50% kp) is ON by default for real hardware.
- Regression tests for all of this are in `tests/test_server.py` and `tests/test_safety.py`.
- Walking backends (`sim_walk`, `real_walk`) share one code path; `simulator/pretend.py` mirrors the
  real services' rules and error texts. Change both together, and `tools/fake_robot.py --walking`
  serves the same stand-ins over DDS so the real clients can be tested end to end.
- `Robot.controllable_joints()`: home/hold/STOP only touch those (arm-SDK joints while walking), or
  every gesture ending in home would "skip the legs" and pretend moves would freeze the stand-in's legs.
- Loco `shake_hand` starts with task 2 (offer), then 3, like Unitree's clients.
- Hebrew speech (`src/r1/speech.py`): the robot's TTS has no Hebrew, so text with Hebrew letters is
  synthesised on the PC and streamed like a sound file. eSpeak goes through ctypes on the
  espeakng-loader library (the call is `espeak_Synth`, not espeak_Synthesize). Every good offline
  Hebrew voice is NON-COMMERCIAL (Piper he_IL-saspeech: SASPEECH licence; Phonikud and MMS: CC-BY-NC),
  so the session always starts on eSpeak and the Voice tab shows the licence. The Piper model is
  not committed (`voices/`, `make hebrew-voice`, md5-checked).
- Hebrew UI (`web/js/i18n.js`): panels keep writing English; a MutationObserver translates text
  nodes and placeholder/title/aria-label via `i18n_he.js` (exact texts + regex patterns, groups
  re-translated). `h()` merges neighbouring strings so split sentences are one key. Canvas text
  must call `t()` itself (charts.js). Numbers with units need `.num` (LTR isolate) and range
  inputs stay LTR, or "30°/s" shows as "s/30°" and the sideways slider would reverse.
- Every non-replayed `error` log entry pops up in the browser (app.js), because background failures
  (a move the robot refused) would otherwise look like a dead button. When a handler both logs and
  raises, log with `quiet=True` so the clicker doesn't get two pop-ups.
- Keyboard shortcuts for letters use `e.code` (physical key), not `e.key`: on a Hebrew layout Q types "/".
- Session methods reached outside the lock (HTTP endpoints) must handle `loco`/`arms` being None
  mid-switch: `_shutdown` clears them before the backend name changes.
- Log entries can carry browser instructions (`say`, `sound`, `sound_stop`); the browser ignores
  them on replayed history (`replay: true` on the hello message), or reconnecting would re-speak.

## Web UI conventions ("lab test bench" look)

- Tokens: bench `#EEF0F4`, surfaces `#FBFCFD`, ink `#1D2230`, 3D cell `#1B2130`, interactive
  indigo `#4351D6`. Red `#D3261C` and safety yellow `#F5C400` are **only** for stop and hardware
  warnings (`.warnbox` hazard stripe).
- Fonts: Barlow + Barlow Condensed 600, vendored in `web/vendor/fonts` (no CDNs: the app must
  work offline at events).
- E-stop mushroom: in the 3D cell corner on desktop, fixed at thumb reach on phones. It must never
  cover controls, and a test asserts it is in the HTML.
- New panels reuse `.card` / `.btn` / `.warnbox`. Sections are separated by hairlines, headings are sentence case.
- "Why is this unavailable" notices use `infobox()` from `ui.js` (indigo, with a fix-it button from
  `fixes(api)`), not `.warnbox`, which stays for real hardware hazards.
- Performance: 3D renders on demand, three.js lazy-loads after login, DPR capped at 1.5, charts
  redraw only when dirty.
- Browser checks: Playwright plugin with Chrome; save screenshots under `.playwright-mcp/` (git-ignored).

## Status (2026-11-28)

- No hardware yet. All real-robot paths have only been tested against `tools/fake_robot.py`
  (`r1-web --fake-robot`, interface `lo`; `--walking` for the walking services).
- Unverified on hardware: joint sign conventions, motor heat limits (`WARM_C` 65 / `HOT_C` 80 in
  `server/session.py` are guesses), the arm SDK, the robot's preset move list (only id 27 =
  handshake and 99 = release are documented), speed mode values, the GetVolume reply format.
- Unitree now sells R1 variants (standard, A5, A7 with wrist pitch/yaw, Air, wheeled R1-D). The
  code targets the standard R1; confirm which one is coming.
- Questions for Unitree: what mode name re-enables the walking controller after joint control's
  `ReleaseMode`? What are the real motor temperature limits? What do speed modes 0–3 mean?
- No walking physics in the simulator: `unitree_rl_mjlab` has an R1 training setup but no trained
  policy, and training needs an NVIDIA GPU (this PC has none).
- End goal: an app to take to events and make the robot perform. Next steps offered but not
  started: an "event screen" (big buttons, show sequences, locked settings), and running the app
  on the robot's onboard PC with a travel router so no cable is needed.
- The reseller question list and event plan are in the "R1 Robot Guide" doc:
  https://claude.ai/code/artifact/5d7d2c13-219a-4056-8a81-5ed8ed48b345
