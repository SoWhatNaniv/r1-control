"""CycloneDDS can only be initialised once per process. Every real-robot component goes through here."""
from __future__ import annotations

import threading

_lock = threading.Lock()
_interface: str | None = None


def init_dds(interface: str) -> None:
    global _interface
    with _lock:
        if _interface == interface:
            return
        if _interface is not None:
            raise RuntimeError(f"DDS already running on '{_interface}'. Restart the program to use '{interface}'.")
        from unitree_sdk2py.core.channel import ChannelFactoryInitialize
        # Returns False instead of raising, e.g. when the interface name doesn't exist
        if ChannelFactoryInitialize(0, interface) is False:
            raise RuntimeError(f"Could not start DDS on '{interface}'. Check the name with `ip link`.")
        _interface = interface
