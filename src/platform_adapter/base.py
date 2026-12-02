import abc
from typing import Tuple, List, Optional

class BasePlatformAdapter(abc.ABC):
    """
    Abstract Base Class for OS-level platform adapters.
    All OS-specific operations (mouse injection, monitor enumeration,
    screenshots, display server checks) must be implemented behind this interface.
    """

    @abc.abstractmethod
    def get_platform_name(self) -> str:
        """Return the friendly OS name: 'Windows' or 'Linux'."""
        pass

    @abc.abstractmethod
    def get_display_server(self) -> str:
        """Return the display server/compositor in use (e.g. 'DWM', 'X11', 'Wayland')."""
        pass

    @abc.abstractmethod
    def is_wayland(self) -> bool:
        """Return True if running on Linux under Wayland; False otherwise."""
        pass

    @abc.abstractmethod
    def check_environment(self) -> List[str]:
        """Return a list of diagnostic warnings or instructions for the current environment."""
        pass

    @abc.abstractmethod
    def get_screen_size(self) -> Tuple[int, int]:
        """Return primary screen dimensions (width, height)."""
        pass

    @abc.abstractmethod
    def get_monitors(self) -> List[Tuple[int, int, int, int]]:
        """Return list of monitors as (x, y, width, height) sorted by x coordinate."""
        pass

    @abc.abstractmethod
    def move_mouse(self, x: int, y: int) -> None:
        """Move pointer to absolute screen coordinates (x, y)."""
        pass

    @abc.abstractmethod
    def left_click(self) -> None:
        """Execute a single left mouse click."""
        pass

    @abc.abstractmethod
    def right_click(self) -> None:
        """Execute a single right mouse click."""
        pass

    @abc.abstractmethod
    def double_click(self) -> None:
        """Execute a double left mouse click."""
        pass

    @abc.abstractmethod
    def mouse_down(self, button: str = "left") -> None:
        """Press and hold mouse button ('left' or 'right')."""
        pass

    @abc.abstractmethod
    def mouse_up(self, button: str = "left") -> None:
        """Release mouse button ('left' or 'right')."""
        pass

    @abc.abstractmethod
    def is_button_pressed(self, button: str = "left") -> bool:
        """Check if button is currently pressed."""
        pass

    @abc.abstractmethod
    def release_all(self) -> None:
        """Emergency release of all pressed mouse buttons."""
        pass

    @abc.abstractmethod
    def scroll(self, amount: int) -> None:
        """Scroll mouse wheel by specified lines (positive = up, negative = down)."""
        pass

    def is_wsl(self) -> bool:
        """Return True if running inside WSL/WSL2 on Linux; False otherwise."""
        return False

    def get_mouse_backend_name(self) -> str:
        """Return the name of the active mouse injection backend."""
        return "Win32 SendInput" if self.get_platform_name() == "Windows" else "Xlib XTest"

    def is_mouse_control_available(self) -> bool:
        """Return True if the selected mouse backend is operational and capable of injecting input."""
        return not self.is_wayland()

    def get_last_mouse_error(self) -> Optional[str]:
        """Return the most recent mouse backend diagnostic error if mouse injection failed."""
        return None

    @abc.abstractmethod
    def capture_screenshot(self, region: Optional[Tuple[int, int, int, int]], filepath: str) -> Tuple[bool, str]:
        """
        Capture screenshot of region (x, y, w, h) and save to filepath.
        Returns (success: bool, message: str).
        """
        pass

    def open_camera(self, preferred_index: int = 0, width: int = 640, height: int = 480):
        """
        Open and validate a camera capture device using the platform-appropriate camera adapter.
        Returns CameraInitResult.
        """
        from platform_adapter.camera import create_camera_adapter
        target = "windows" if self.get_platform_name() == "Windows" else "linux"
        return create_camera_adapter(target).open_camera(
            preferred_index=preferred_index,
            width=width,
            height=height
        )


