"""
Platform Service for Virtual Mouse.
Provides singleton host platform adapter access, monitor enumeration,
and environment diagnostics (Windows vs Ubuntu/Linux).
"""

import config
from typing import List, Tuple, Optional
from platform_adapter import PlatformFactory, BaseCameraAdapter
from platform_adapter.base import BasePlatformAdapter

# Global cached platform adapter instance
_adapter: Optional[BasePlatformAdapter] = None

def get_platform_adapter() -> BasePlatformAdapter:
    """Return the singleton platform adapter for the current host OS (or configured MOUSE_BACKEND)."""
    global _adapter
    if _adapter is None:
        mouse_backend = getattr(config, "MOUSE_BACKEND", "auto")
        _adapter = PlatformFactory.create(platform_override=mouse_backend)
    return _adapter

def get_camera_adapter(platform_override: Optional[str] = None) -> BaseCameraAdapter:
    """Return the camera adapter for the current host OS (or configured CAM_BACKEND)."""
    return PlatformFactory.create_camera(platform_override=platform_override)

def get_os() -> str:
    """Return detected operating system name ('Windows' or 'Linux')."""
    return get_platform_adapter().get_platform_name()

def check_environment() -> List[str]:
    """Check operating system environment and report advisory warnings."""
    return get_platform_adapter().check_environment()

def get_monitors() -> List[Tuple[int, int, int, int]]:
    """Return list of active displays as (x, y, width, height)."""
    return get_platform_adapter().get_monitors()

def get_display_server() -> str:
    """Return active display server name (DWM, X11, Wayland)."""
    return get_platform_adapter().get_display_server()

def is_wayland() -> bool:
    """Check if Wayland display server is active on Linux."""
    return get_platform_adapter().is_wayland()

def is_wsl() -> bool:
    """Check if running inside WSL/WSL2 on Linux."""
    return get_platform_adapter().is_wsl()


