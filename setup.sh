#!/usr/bin/env bash
# One-shot setup. Run from the project folder: bash setup.sh
#
# Uses Python 3.12 (installed with uv, no sudo) because Unitree's SDK needs cyclonedds 0.10.2,
# which doesn't work on Python 3.13+. Ubuntu 26.04's own python3 is 3.14.
set -euo pipefail
cd "$(dirname "$0")"

echo "[1/4] System packages (needs sudo)..."
sudo apt-get install -y python3-venv build-essential git cmake libgl1 libegl1

echo "[2/4] Python 3.12..."
if ! command -v uv >/dev/null; then
  python3 -m venv "$HOME/.local/share/r1-uv"
  "$HOME/.local/share/r1-uv/bin/pip" install -q uv
  mkdir -p "$HOME/.local/bin" && ln -sf "$HOME/.local/share/r1-uv/bin/uv" "$HOME/.local/bin/uv"
fi
UV=$(command -v uv || echo "$HOME/.local/bin/uv")
"$UV" python install 3.12
PY312=$("$UV" python find 3.12)

echo "[3/4] Project environment in .venv ..."
if [ -x .venv/bin/python ] && ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
  echo "  .venv is not Python 3.12, rebuilding it"
  rm -rf .venv
fi
[ -x .venv/bin/python ] || "$PY312" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[dev]"

echo "[4/4] Real-robot SDK..."
bash tools/install_robot_sdk.sh

echo
echo "Done. Try:"
echo "  source .venv/bin/activate"
echo "  r1-web                # web app (PIN shown in the terminal)"
echo "  make test             # run the test suite"
