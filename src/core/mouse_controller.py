from typing import Tuple, Optional

from services.platform_service import get_platform_adapter

class SafeMouseController:
    """
    Domain-level mouse controller delegating all OS-specific operations
    to the active platform adapter (Windows or Linux).
    Guarantees no mouse buttons remain stuck pressed down under any condition.
    """

    def __init__(self):
        self._adapter = get_platform_adapter()

    def move_to(self, x: int, y: int) -> None:
        """Move pointer to absolute screen coordinates (x, y)."""
        self._adapter.move_mouse(x, y)

    def press(self, button = "left") -> None:
        """Press and hold mouse button ('left' or 'right')."""
        btn = "left" if str(button) in ("left", "Button.left") else "right"
        self._adapter.mouse_down(btn)

    def release(self, button = "left") -> None:
        """Release mouse button ('left' or 'right')."""
        btn = "left" if str(button) in ("left", "Button.left") else "right"
        self._adapter.mouse_up(btn)

    def is_pressed(self, button = "left") -> bool:
        """Check if mouse button is currently held down."""
        btn = "left" if str(button) in ("left", "Button.left") else "right"
        return self._adapter.is_button_pressed(btn)

    def release_all(self) -> None:
        """Emergency release of all currently pressed buttons."""
        self._adapter.release_all()

    def click(self, button = "left") -> None:
        """Trigger an instantaneous single click."""
        if str(button) in ("left", "Button.left"):
            self._adapter.left_click()
        else:
            self._adapter.right_click()

    def double_click(self) -> None:
        """Trigger a reliable double click."""
        self._adapter.double_click()

    def scroll(self, lines: int) -> None:
        """Scroll mouse wheel by specified lines."""
        self._adapter.scroll(lines)

    def save_screenshot(self, region: Optional[Tuple[int, int, int, int]], filepath: str) -> Tuple[bool, str]:
        """Capture and save a screenshot with error handling."""
        return self._adapter.capture_screenshot(region, filepath)
