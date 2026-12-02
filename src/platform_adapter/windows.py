import os
import time
from typing import Tuple, List, Optional
from platform_adapter.base import BasePlatformAdapter

import pyautogui as pag
from pynput.mouse import Button, Controller

# Disable PyAutoGUI delay and corner fail-safe for real-time responsiveness
pag.FAILSAFE = False
pag.PAUSE = 0

class WindowsPlatformAdapter(BasePlatformAdapter):
    """
    Windows-specific platform adapter.
    Uses Win32 APIs via PyAutoGUI, Pynput, and Screeninfo.
    Does NOT execute any Linux-specific commands or APIs.
    """

    def __init__(self):
        self._mouse_con = Controller()
        self._pressed_buttons = set()
        from platform_adapter.camera import WindowsCameraAdapter
        self._camera_adapter = WindowsCameraAdapter()

    def get_platform_name(self) -> str:
        return "Windows"

    def get_display_server(self) -> str:
        return "Desktop Window Manager (DWM)"

    def is_wayland(self) -> bool:
        return False

    def is_wsl(self) -> bool:
        return False

    def open_camera(self, preferred_index: int = 0, width: int = 640, height: int = 480):
        return self._camera_adapter.open_camera(preferred_index=preferred_index, width=width, height=height)

    def check_environment(self) -> List[str]:
        # Windows environment is standard; return empty warning list
        return []

    def get_screen_size(self) -> Tuple[int, int]:
        w, h = pag.size()
        return (int(w), int(h))

    def get_monitors(self) -> List[Tuple[int, int, int, int]]:
        monitors = []
        try:
            import screeninfo
            for m in screeninfo.get_monitors():
                monitors.append((m.x, m.y, m.width, m.height))
            if monitors:
                monitors.sort(key=lambda m: m[0])
                return monitors
        except Exception:
            pass

        w, h = self.get_screen_size()
        return [(0, 0, w, h)]

    def move_mouse(self, x: int, y: int) -> None:
        pag.moveTo(int(x), int(y))

    def left_click(self) -> None:
        self._mouse_con.press(Button.left)
        time.sleep(0.01)
        self._mouse_con.release(Button.left)
        self._pressed_buttons.discard(Button.left)

    def right_click(self) -> None:
        self._mouse_con.press(Button.right)
        time.sleep(0.01)
        self._mouse_con.release(Button.right)
        self._pressed_buttons.discard(Button.right)

    def double_click(self) -> None:
        self.left_click()
        time.sleep(0.05)
        self.left_click()

    def mouse_down(self, button: str = "left") -> None:
        btn = Button.left if button == "left" else Button.right
        if btn not in self._pressed_buttons:
            self._mouse_con.press(btn)
            self._pressed_buttons.add(btn)

    def mouse_up(self, button: str = "left") -> None:
        btn = Button.left if button == "left" else Button.right
        if btn in self._pressed_buttons:
            try:
                self._mouse_con.release(btn)
            finally:
                self._pressed_buttons.discard(btn)

    def is_button_pressed(self, button: str = "left") -> bool:
        btn = Button.left if button == "left" else Button.right
        return btn in self._pressed_buttons

    def release_all(self) -> None:
        for btn in list(self._pressed_buttons):
            try:
                self._mouse_con.release(btn)
            except Exception:
                pass
        self._pressed_buttons.clear()

    def scroll(self, amount: int) -> None:
        pag.scroll(int(amount))

    def capture_screenshot(self, region: Optional[Tuple[int, int, int, int]], filepath: str) -> Tuple[bool, str]:
        try:
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            img = pag.screenshot(region=region)
            img.save(filepath)
            return True, f"Screenshot saved to {filepath}"
        except Exception as e:
            return False, f"Screenshot capture failed: {e}"

