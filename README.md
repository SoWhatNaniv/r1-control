# Unitree R1 control

Python code for the Unitree R1. It runs in a 3D physics simulator today and on the real
robot when it arrives, with the same API.

## Quick start: web app

```bash
source .venv/bin/activate
r1-web                  # or: make web
```

It prints two addresses and a PIN. Open `http://localhost:8000` on this PC, or the
`http://10.0.0.x:8000` address on your phone (same Wi-Fi), and enter the PIN.

| Tab | What it's for |
|---|---|
| Robot | switch Simulator / Simulator: walking / Real robot (joint control) / Real robot (walking), sim options, log |
| Gestures | one button per gesture, with its parameters; ⟳ Reload after editing files |
| Editor | record a gesture: pose the robot, **+ Keyframe**, repeat, ▶ Play, Save |
| Joints | a slider per motor |
| Teleop | hold keys (or use a gamepad) to move arms, waist and head |
| Walk | get-ready steps, joystick or arrow keys, and **arm control** (gestures on the arms while it walks) |
| Moves | the robot's own arm moves: Unitree's presets and moves recorded on the robot |
| Voice | make the robot speak (English or Hebrew), play WAV sounds (files in `sounds/`), volume, LED colour |
| Charts | under the 3D view: angles, velocities, torques, IMU over time |

**STOP** (the red button in the 3D view, or `Esc`) cancels the motion and freezes every joint where it is.
The PIN changes every start; fix it with `r1-web --pin 1234` or `R1_PIN=1234`.

Gamepads only work on `localhost` (browsers block them on plain-http Wi-Fi pages).

### Adding and removing gestures

- **Record:** Editor tab → saved to `gestures/keyframes/<name>.json`. Delete it from the Editor.
- **Code:** add a function to any `.py` file in `gestures/` (see `gestures/my_gestures.py`),
  then press ⟳ Reload. Delete the function or file to remove it.

```python
from r1.gestures import gesture

@gesture(label="Bow", category="Custom", params={"angle_deg": (5, 40, 20)})
def bow(robot, motion, angle_deg=20):
    ...   # use robot.move_to_pose(...) and robot.wait(...) so STOP works
```

### Adding a panel to the web app

Create `web/js/panels/<name>.js` exporting `{ id, title, slot, mount(el, ctx) }` and add it to
`PANELS` in `web/js/app.js`. New server commands go in the `handlers` table in `server/main.py`.

### Hebrew

**Screens:** the language button at the top right switches the whole app to Hebrew (right to
left). A phone or PC set to Hebrew opens in Hebrew. To translate something new, add its English
text to `web/js/i18n_he.js`.

**Speech:** the robot's own voice only speaks Chinese and English, so Hebrew is spoken by a voice on
this PC and played through the robot's speaker (in the simulator, through the browser). Pick the
voice in the Voice tab:

| Voice | Sound | Licence |
|---|---|---|
| Robotic (eSpeak) | clearly synthetic | free for any use, including paid events (installed by `setup.sh`) |
| Natural (Piper) | natural Hebrew | **non-commercial use only** (its training recordings' licence). Install with `make hebrew-voice` |

The app always starts with the robotic voice, so a paid event can't use the natural one by accident.

### Walking, arm control and the robot's own features

Choose **Simulator: walking** in the Robot tab to practise everything that needs Unitree's
walking controller before the robot arrives. A stand-in controller holds the robot up and slides
it over the floor while its legs step; it follows the real controller's rules (walk only after
*Start walking mode*, the robot's own moves only with arm control off, and so on). It is a
rehearsal aid, not a physics simulation of walking. **Real robot: walking** works the same way.

- **Arm control** (Walk tab): while the controller keeps the legs balancing and walking, your
  gestures, sliders and teleop move the arms, waist turn and head (Unitree's "arm SDK"). Leg
  parts of a gesture are skipped. Switching on or off blends over one second.
- **Moves tab:** the robot's built-in arm moves and moves recorded with Unitree's teaching
  feature. In the simulator, a few made-up stand-ins play instead.
- **Voice tab:** on the real robot, speech and sounds come out of the robot. In the simulator,
  your browser speaks and plays them instead.

The head moves in the simulator too: Unitree's MuJoCo model has no head joints, so ours adds
them from Unitree's newer R1 description (see `simulator/assets/r1/R1_C++.xml`).

## Desktop simulator

```bash
r1 demo --hold          # 3D window: the robot runs every gesture
```

In the window: left-drag rotates, right-drag pans, scroll zooms, Backspace resets.

## Commands

| Command | What it does |
|---|---|
| `r1 demo --hold` | every gesture in a row |
| `r1 view` | open the simulator and just look |
| `r1 wave --arm left` | one gesture: `wave raise-arms t-pose flex clap look-around lean march dance home` |
| `r1 joint R_ELBOW -30` | move one joint (degrees) |
| `r1 joints` | list every joint, its motor slot, limits and gains |
| `r1 state` | print current joint positions/torques |
| `python -m app.dashboard` | live joint table; press keys to trigger gestures |
| `python examples/04_teleoperate.py` | drive joints from the keyboard |
| `make test` | 105 tests |

Add `--free` to unpin the robot (it then falls: see example 03). Add `--mode real` for hardware.

## Writing your own code

```python
import math
from r1 import make_robot, MotionController, JointId

with make_robot("mujoco") as robot:            # "real" for the robot, "sim" for headless
    robot.move_to_pose({JointId.R_SHOULDER_PITCH: math.radians(-90)}, duration=1.0)
    MotionController(robot).wave()
    print(robot.get_state().joints[JointId.R_SHOULDER_PITCH].torque)
```

Joint directions on the R1: shoulder pitch negative = arm forward/up; shoulder roll
right-negative/left-positive = arm out; **elbow 0 = forearm bent 90°**, +1.57 = straight.

## Layout

```
src/r1/joints.py      joint table: IDs = SDK motor slots, limits from Unitree's model, SDK gains
src/r1/robot.py       Robot API + SimRobot (headless) + RealRobot (unitree_sdk2_python, 500 Hz)
src/r1/motion.py      gesture building blocks
src/r1/gestures.py    gesture registry (@gesture plugins + keyframe JSON)
src/r1/loco.py        walking via Unitree's LocoClient (real robot only)
gestures/             YOUR gestures: *.py plugins and keyframes/*.json
server/               web server: session (owns the robot), scene (3D meshes/poses), main (API, PIN)
web/                  browser app: js/panels/*.js one file per tab, three.js vendored
src/r1/arm_actions.py the robot's own arm moves (real robot)
src/r1/audio.py       speech, sounds, volume, LED (real robot)
src/r1/speech.py      Hebrew speech made on the PC (eSpeak / Piper)
simulator/            MuJoCo backend + official R1 model (assets/r1, BSD-3 from unitree_mujoco, head added)
simulator/pretend.py  stand-ins for the robot's walking and arm-move services
sounds/               WAV files for the Voice tab
voices/               downloaded voice models (git-ignored; make hebrew-voice)
web/js/i18n*.js       Hebrew interface: translator + dictionary
app/                  CLI, terminal dashboard
examples/             01 hello · 02 joint control · 03 gravity · 04 teleop · 05 real-robot walking
```

## Real robot

The SDK is installed by `bash setup.sh` (or `make install-robot` on its own). Notes:
- `.venv` uses **Python 3.12**: Unitree's SDK needs cyclonedds 0.10.2, which breaks on 3.13+.
- CycloneDDS is built into `third_party/cyclonedds` with a one-line fix
  (`third_party/cyclonedds-0.10.2-fortify.patch`): without it, Ubuntu 26.04's compiler checks
  crash the program as soon as you pick a network interface. If you move the project folder,
  run `make install-robot` again.

### Rehearse now, without the robot

`tools/fake_robot.py` speaks the R1's exact protocol on your PC's loopback, with MuJoCo physics
behind it, so the real-robot code runs for real:

```bash
make fake-robot                    # terminal 1 (opens a window; or: python tools/fake_robot.py)
r1-web --fake-robot                # terminal 2 → Robot tab → Real robot: joint control → interface lo
```

`python tools/fake_robot.py --walking` instead acts as if Unitree's walking controller were
running and answers the walking, arm-move, voice and arm-SDK requests too (choose *Real robot:
walking* in the app). It prints what the robot would say and which lights it would show.

### Delivery day

1. **Network.** Ethernet from your PC to the robot. Give the PC a fixed address:
   ```bash
   ip link                          # your Ethernet port name, e.g. enp3s0
   nmcli con add type ethernet ifname enp3s0 con-name r1 ipv4.method manual ipv4.addresses 192.168.123.222/24
   nmcli con up r1
   ping 192.168.123.164             # R1-EDU onboard computer answers → connected
   ```
2. **Watch first.** `r1-web` → Robot tab → *Real robot: walking*, interface `enp3s0`. This mode
   only listens: the 3D view mirrors the real robot. Move an arm by hand and watch it.
3. **Joint control, on the gantry.** Hang the robot, emergency stop on the remote in hand
   (check the key combo in Unitree's manual), then *Real robot: joint control*. This switches
   off Unitree's balance controller: the gantry is the real-world "pin the pelvis".
4. **Safety mode is on** for every new hardware connection: joints move at most 30°/s and with
   50% stiffness (Robot tab → Safety mode, or `r1 --mode real --no-safety ...`).
5. **Check each joint** with small slider moves (±10°) before running gestures. Directions are
   verified on the official simulation model only; head limits come from Unitree's R1 description.
6. Then run your gestures, recorded keyframes and teleop, exactly as in the simulator.

**Motor temperature.** A badge in the top bar turns amber when a motor reaches 65°C and red at
80°C; while one is that hot, new gestures are refused until it cools down. These limits are
cautious guesses: ask Unitree for the R1's real ones and change `WARM_C` / `HOT_C` in
`server/session.py`. Rehearse it with `python tools/fake_robot.py --heat L_KNEE`.

**Standing or walking on its own:** use *Real robot: walking* (Unitree's controller, Walk tab).
Turn on *arm control* there to play your gestures on the upper body while it walks. Try it with
the robot standing on the gantry first, safety mode on.
