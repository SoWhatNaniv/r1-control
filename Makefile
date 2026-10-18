.PHONY: setup install install-robot fake-robot test web demo view dashboard teleop clean

VENV = .venv/bin

setup:
	bash setup.sh

install:
	$(VENV)/pip install -e ".[dev]"

# Unitree SDK + CycloneDDS 0.10.2 (built and patched locally, see the script)
install-robot:
	bash tools/install_robot_sdk.sh

fake-robot:
	$(VENV)/python tools/fake_robot.py --viewer

test:
	$(VENV)/pytest -q

web:
	$(VENV)/r1-web

demo:
	$(VENV)/r1 demo --hold

view:
	$(VENV)/r1 view

dashboard:
	$(VENV)/python -m app.dashboard

teleop:
	$(VENV)/python examples/04_teleoperate.py

clean:
	find . -path ./.venv -prune -o -name __pycache__ -type d -exec rm -rf {} +
	rm -rf .pytest_cache build *.egg-info src/*.egg-info
