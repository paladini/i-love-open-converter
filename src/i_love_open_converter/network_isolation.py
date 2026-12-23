"""Checks for workers that must run without network access."""

from __future__ import annotations

import ctypes
import os
import platform
import socket
import sys


def office_isolated() -> bool:
    """Require Linux and a network namespace without external interfaces."""
    if (
        sys.platform != "linux"
        or platform.machine().lower() not in {"x86_64", "aarch64"}
        or os.environ.get("OFFICE_NETWORK_ISOLATED") != "1"
    ):
        return False
    try:
        if {name for _, name in socket.if_nameindex()} != {"lo"}:
            return False
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.syscall(444, 0, 0, 1) >= 1
    except OSError:
        return False
