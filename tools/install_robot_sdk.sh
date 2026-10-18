#!/usr/bin/env bash
# Installs everything needed to talk to the real R1 into .venv:
#   1. CycloneDDS 0.10.2 C library (the version Unitree's SDK pins), built into third_party/cyclonedds
#      with a fix for a CycloneDDS bug that Ubuntu 26.04's stricter compiler checks turn into a crash
#   2. the cyclonedds Python binding, built against it
#   3. unitree_sdk2_python
# Then self-tests DDS on the loopback interface. Safe to re-run.
#
# Needs Python <= 3.12 in .venv: cyclonedds 0.10.2 breaks on 3.13+ (setup.sh takes care of that).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
PY=.venv/bin/python
PREFIX=$ROOT/third_party/cyclonedds
SRC=$ROOT/third_party/cyclonedds-src
PATCH=$ROOT/third_party/cyclonedds-0.10.2-fortify.patch

ver=$($PY -c 'import sys; print("%d.%d" % sys.version_info[:2])')
if $PY -c 'import sys; sys.exit(sys.version_info < (3, 13))'; then
  echo "ERROR: .venv uses Python $ver. Unitree's SDK (cyclonedds 0.10.2) needs Python 3.12 or older."
  echo "Run 'bash setup.sh' to rebuild .venv with Python 3.12."
  exit 1
fi

if [ ! -f "$PREFIX/lib/libddsc.so" ]; then
  echo "[1/3] Building CycloneDDS 0.10.2 (a few minutes)..."
  [ -d "$SRC" ] || git -c advice.detachedHead=false clone -q --depth 1 -b 0.10.2 https://github.com/eclipse-cyclonedds/cyclonedds.git "$SRC"
  if git -C "$SRC" apply --check "$PATCH" 2>/dev/null; then git -C "$SRC" apply "$PATCH"; fi
  cmake -S "$SRC" -B "$SRC/build" -DCMAKE_INSTALL_PREFIX="$PREFIX" -DBUILD_EXAMPLES=OFF -DBUILD_TESTING=OFF \
        -DENABLE_SSL=OFF -DENABLE_SECURITY=OFF > "$SRC/cmake.log" 2>&1
  cmake --build "$SRC/build" --target install -j"$(nproc)" > "$SRC/build.log" 2>&1 \
    || { echo "Build failed, see $SRC/build.log"; exit 1; }
  rm -rf "$SRC"   # the installed library is all that's needed
else
  echo "[1/3] CycloneDDS already built in third_party/cyclonedds"
fi

echo "[2/3] Python binding..."
CYCLONEDDS_HOME=$PREFIX .venv/bin/pip install -q --no-binary cyclonedds cyclonedds==0.10.2

echo "[3/3] unitree_sdk2_python..."
[ -d third_party/unitree_sdk2_python ] || git clone -q --depth 1 https://github.com/unitreerobotics/unitree_sdk2_python.git third_party/unitree_sdk2_python
CYCLONEDDS_HOME=$PREFIX .venv/bin/pip install -q -e third_party/unitree_sdk2_python

echo "Self-test..."
$PY - <<'EOF'
from unitree_sdk2py.core.channel import ChannelFactoryInitialize
from unitree_sdk2py.idl.default import unitree_hg_msg_dds__LowCmd_
from unitree_sdk2py.utils.crc import CRC
from unitree_sdk2py.r1.loco.r1_loco_client import LocoClient
assert ChannelFactoryInitialize(0, "lo") is not False, "DDS init failed"
assert len(unitree_hg_msg_dds__LowCmd_().motor_cmd) == 35
CRC().Crc(unitree_hg_msg_dds__LowCmd_())
print("  OK: DDS starts, R1 messages and CRC work")
EOF
echo
echo "Done. Rehearse without the robot:  python tools/fake_robot.py   then   r1-web --fake-robot"
