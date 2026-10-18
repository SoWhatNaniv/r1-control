"""MuJoCo simulator for the Unitree R1 (official model from unitree_mujoco)."""
import os

# On GNOME/Wayland, GLFW's native Wayland backend opens windows without a title bar or
# close button. Use the X11 build (via XWayland) whenever an X display is available.
if os.environ.get("DISPLAY"):
    os.environ.setdefault("PYGLFW_LIBRARY_VARIANT", "x11")
