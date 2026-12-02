import os
import re
import time
import subprocess
from typing import Tuple, List, Optional
from platform_adapter.base import BasePlatformAdapter

import pyautogui as pag
from pynput.mouse import Button, Controller

# Disable PyAutoGUI delay and corner fail-safe for real-time responsiveness
pag.FAILSAFE = False
pag.PAUSE = 0

class LinuxPlatformAdapter(BasePlatformAdapter):
    """
    Linux-specific platform adapter.
    Handles Linux X11 display server, Wayland detection/warnings,
    WSL2 Host Desktop Bridge integration, and Linux monitor enumeration.
    """

    def __init__(self):
        try:
            self._mouse_con = Controller()
        except Exception:
            self._mouse_con = None
        self._pressed_buttons = set()
        from platform_adapter.camera import LinuxCameraAdapter, is_wsl_environment
        self._camera_adapter = LinuxCameraAdapter()
        self._is_wsl_fn = is_wsl_environment
        self._last_action_ok: Optional[bool] = None
        self._mouse_error: Optional[str] = None

    def _get_mouse_mode(self) -> str:
        import config
        wsl_mode = getattr(config, "WSL_MOUSE_MODE", "auto").strip().lower()
        mouse_backend = getattr(config, "MOUSE_BACKEND", "auto").strip().lower()
        if mouse_backend in ("x11", "host"):
            return mouse_backend
        if wsl_mode in ("auto", "host", "x11"):
            return wsl_mode
        return "auto"

    def _get_wsl_host_bridge(self):
        """Lazily obtain the shared authenticated WSL2 Host Desktop Bridge when running in WSL2."""
        if not self.is_wsl():
            return None
        if self._get_mouse_mode() == "x11":
            return None
        try:
            from platform_adapter.wsl_bridge import get_shared_wsl_desktop_bridge
            bridge = get_shared_wsl_desktop_bridge()
            if bridge is not None and bridge.is_available:
                return bridge
            return None
        except Exception:
            return None

    def _has_wayland_env(self) -> bool:
        session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
        return session_type == "wayland" or "WAYLAND_DISPLAY" in os.environ

    def _has_x11_display(self) -> bool:
        return bool(os.environ.get("DISPLAY")) and self._mouse_con is not None

    def get_platform_name(self) -> str:
        return "Linux"

    def get_display_server(self) -> str:
        session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
        if self.is_wsl():
            bridge = self._get_wsl_host_bridge()
            if bridge is not None and self._last_action_ok is not False:
                return "WSLg + Host Desktop Bridge"
            mode = self._get_mouse_mode()
            if mode != "host" and self._has_x11_display():
                return "X11 (WSLg Fallback)" if mode == "auto" else "X11 (WSLg)"
            if self._has_wayland_env():
                return "WSLg (Host Bridge Unavailable)"
            return "WSL2 (No Display)"
        if self._has_wayland_env():
            return "Wayland"
        elif session_type == "x11" or "DISPLAY" in os.environ:
            return "X11 (Xorg)"
        return session_type.capitalize() if session_type else "X11 (Default)"

    def is_wayland(self) -> bool:
        """
        Return True only on native Linux Wayland sessions where Wayland security
        restricts synthetic mouse input and where an Ubuntu display manager exists.
        In WSL2, mouse input is routed via WSLHostDesktopBridge or WSLg X11.
        """
        if self.is_wsl():
            return False
        return self._has_wayland_env()

    def is_wsl(self) -> bool:
        return self._is_wsl_fn()

    def get_mouse_backend_name(self) -> str:
        if self.is_wsl():
            bridge = self._get_wsl_host_bridge()
            if bridge is not None and self._last_action_ok is not False:
                return "WSLHostDesktopBridge"
            if self._get_mouse_mode() != "host" and self._has_x11_display() and self._last_action_ok is not False:
                return "Xlib XTest (WSLg X11)"
            return "Unavailable"
        if self.is_wayland():
            return "Wayland (Restricted)"
        if self._mouse_con is not None and self._last_action_ok is not False:
            return "Xlib XTest"
        return "Unavailable"

    def is_mouse_control_available(self) -> bool:
        if self._last_action_ok is False:
            return False
        if self.is_wsl():
            mode = self._get_mouse_mode()
            bridge = self._get_wsl_host_bridge()
            if mode == "host":
                return bridge is not None
            if mode == "x11":
                return self._has_x11_display()
            return (bridge is not None) or self._has_x11_display()
        if self.is_wayland():
            return False
        return self._mouse_con is not None

    def get_last_mouse_error(self) -> Optional[str]:
        return self._mouse_error

    def open_camera(self, preferred_index: int = 0, width: int = 640, height: int = 480):
        return self._camera_adapter.open_camera(preferred_index=preferred_index, width=width, height=height)

    def check_environment(self) -> List[str]:
        warnings = []
        if self.is_wsl():
            mode = self._get_mouse_mode()
            bridge = self._get_wsl_host_bridge()
            if mode == "host" and bridge is None:
                warnings.append(
                    "WSL2 Host Desktop Bridge is unavailable (cannot launch Windows host Python interpreter via WSL Interop). "
                    "Native Windows desktop cursor control is inactive."
                )
            elif mode == "auto" and bridge is None:
                if self._has_x11_display():
                    warnings.append(
                        "WSL2 Host Desktop Bridge is unavailable; falling back to WSLg X11 mouse injection "
                        "(controls Linux GUI windows only, not the native Windows desktop cursor)."
                    )
                else:
                    warnings.append(
                        "WSL2 mouse control unavailable: neither the Windows Host Desktop Bridge nor a WSLg X11 DISPLAY server is accessible."
                    )
            elif mode == "x11" and not self._has_x11_display():
                warnings.append(
                    "WSL2 X11 mouse mode requested (VMOUSE_WSL_MOUSE_MODE=x11), but no X11 DISPLAY server is accessible."
                )

            if self._last_action_ok is False and self._mouse_error and self._mouse_error not in warnings:
                warnings.append(self._mouse_error)

            all_devs, accessible_devs = self._camera_adapter.inspect_v4l2_devices()
            from platform_adapter.wsl_bridge import find_windows_python
            has_win_py = bool(find_windows_python())
            if not all_devs and not has_win_py:
                warnings.append(
                    "WSL2 environment detected without any /dev/video* camera devices or host bridge interpreter. "
                    "Attach a USB webcam via usbipd-win and load the uvcvideo kernel module."
                )
            elif all_devs and not accessible_devs:
                warnings.append(
                    f"WSL2 camera device(s) {all_devs} found, but current user lacks read/write permissions. "
                    "Add your user to the 'video' group (sudo usermod -aG video $USER)."
                )
            return warnings

        if self.is_wayland():
            warnings.append("Wayland display server detected.")
            warnings.append("Linux Wayland restricts synthetic input injection and global screenshots.")
            warnings.append("Please log into 'Ubuntu on Xorg' at the display manager for complete mouse control.")
        elif self._last_action_ok is False and self._mouse_error:
            warnings.append(self._mouse_error)
        return warnings

    def get_screen_size(self) -> Tuple[int, int]:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            sz = bridge.get_screen_size()
            if sz:
                return sz
        try:
            w, h = pag.size()
            return (int(w), int(h))
        except Exception:
            return (1920, 1080)

    def get_monitors(self) -> List[Tuple[int, int, int, int]]:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            mons = bridge.get_monitors()
            if mons:
                return mons

        monitors = []
        # 1. Screeninfo
        try:
            import screeninfo
            for m in screeninfo.get_monitors():
                monitors.append((m.x, m.y, m.width, m.height))
            if monitors:
                monitors.sort(key=lambda m: m[0])
                return monitors
        except Exception:
            pass

        # 2. Linux X11 xrandr fallback
        try:
            output = subprocess.check_output(["xrandr"], stderr=subprocess.DEVNULL).decode('utf-8')
            matches = re.findall(r' connected (?:primary )?(\d+)x(\d+)\+(\d+)\+(\d+)', output)
            for m in matches:
                w, h, x, y = map(int, m)
                monitors.append((x, y, w, h))
            if monitors:
                monitors.sort(key=lambda m: m[0])
                return monitors
        except Exception:
            pass

        w, h = self.get_screen_size()
        return [(0, 0, w, h)]

    def _run_x11_action(self, action_name: str, fn) -> bool:
        """Execute an X11 mouse operation or record a clear failure diagnostic."""
        if self.is_wsl():
            mode = self._get_mouse_mode()
            if mode == "host":
                self._last_action_ok = False
                self._mouse_error = (
                    f"WSL2 Host Desktop Bridge failed during '{action_name}' and VMOUSE_WSL_MOUSE_MODE='host' "
                    "disables X11 fallback."
                )
                return False
            if not self._has_x11_display():
                self._last_action_ok = False
                self._mouse_error = (
                    f"WSL2 mouse '{action_name}' failed: neither the Windows Host Desktop Bridge nor a WSLg X11 display is available."
                )
                return False
            if mode == "auto":
                self._mouse_error = (
                    "WSL2 Host Desktop Bridge is unavailable; falling back to WSLg X11 mouse injection "
                    "(controls Linux GUI windows only, not the native Windows desktop cursor)."
                )
        elif self.is_wayland():
            self._last_action_ok = False
            self._mouse_error = "Synthetic mouse input injection is restricted by Linux Wayland security policy."
            return False

        try:
            fn()
            self._last_action_ok = True
            return True
        except Exception as e:
            self._last_action_ok = False
            self._mouse_error = f"Linux X11 mouse '{action_name}' failed: {e}"
            return False

    def move_mouse(self, x: int, y: int) -> None:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            if bridge.move_mouse(int(x), int(y)):
                self._last_action_ok = True
                self._mouse_error = None
                return
        self._run_x11_action("move", lambda: pag.moveTo(int(x), int(y)))

    def left_click(self) -> None:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            if bridge.click("left"):
                self._pressed_buttons.discard(Button.left)
                self._last_action_ok = True
                self._mouse_error = None
                return

        def _do_left():
            if not self._mouse_con:
                raise RuntimeError("X11 mouse controller not available")
            self._mouse_con.press(Button.left)
            time.sleep(0.01)
            self._mouse_con.release(Button.left)
            self._pressed_buttons.discard(Button.left)

        self._run_x11_action("left_click", _do_left)

    def right_click(self) -> None:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            if bridge.click("right"):
                self._pressed_buttons.discard(Button.right)
                self._last_action_ok = True
                self._mouse_error = None
                return

        def _do_right():
            if not self._mouse_con:
                raise RuntimeError("X11 mouse controller not available")
            self._mouse_con.press(Button.right)
            time.sleep(0.01)
            self._mouse_con.release(Button.right)
            self._pressed_buttons.discard(Button.right)

        self._run_x11_action("right_click", _do_right)

    def double_click(self) -> None:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            if bridge.double_click():
                self._pressed_buttons.discard(Button.left)
                self._last_action_ok = True
                self._mouse_error = None
                return
        self.left_click()
        time.sleep(0.05)
        self.left_click()

    def mouse_down(self, button: str = "left") -> None:
        btn = Button.left if button == "left" else Button.right
        if btn not in self._pressed_buttons:
            self._pressed_buttons.add(btn)
            bridge = self._get_wsl_host_bridge()
            if bridge is not None:
                if bridge.mouse_down("left" if button == "left" else "right"):
                    self._last_action_ok = True
                    self._mouse_error = None
                    return

            def _do_down():
                if not self._mouse_con:
                    raise RuntimeError("X11 mouse controller not available")
                self._mouse_con.press(btn)

            if not self._run_x11_action("mouse_down", _do_down):
                self._pressed_buttons.discard(btn)

    def mouse_up(self, button: str = "left") -> None:
        btn = Button.left if button == "left" else Button.right
        if btn in self._pressed_buttons:
            try:
                bridge = self._get_wsl_host_bridge()
                if bridge is not None:
                    if bridge.mouse_up("left" if button == "left" else "right"):
                        self._last_action_ok = True
                        return
                if self._mouse_con:
                    self._mouse_con.release(btn)
            except Exception:
                pass
            finally:
                self._pressed_buttons.discard(btn)

    def is_button_pressed(self, button: str = "left") -> bool:
        btn = Button.left if button == "left" else Button.right
        return btn in self._pressed_buttons

    def release_all(self) -> None:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            try:
                bridge.release_all()
            except Exception:
                pass
        for btn in list(self._pressed_buttons):
            try:
                if self._mouse_con:
                    self._mouse_con.release(btn)
            except Exception:
                pass
        self._pressed_buttons.clear()

    def scroll(self, amount: int) -> None:
        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            if bridge.scroll(int(amount)):
                self._last_action_ok = True
                self._mouse_error = None
                return
        self._run_x11_action("scroll", lambda: pag.scroll(int(amount)))

    def capture_screenshot(self, region: Optional[Tuple[int, int, int, int]], filepath: str) -> Tuple[bool, str]:
        try:
            parent = os.path.dirname(filepath)
            if parent:
                os.makedirs(parent, exist_ok=True)
        except Exception as e:
            return False, f"Screenshot capture failed: {e}"

        bridge = self._get_wsl_host_bridge()
        if bridge is not None:
            ok, msg = bridge.capture_screenshot(region, filepath)
            if ok:
                return ok, msg
            if "DISPLAY" not in os.environ:
                return ok, msg

        if self.is_wayland() and not (self.is_wsl() and "DISPLAY" in os.environ):
            return False, "Screenshot capture unavailable: Wayland security restricts unprivileged screen reading. Please switch to X11 (Ubuntu on Xorg)."

        try:
            img = pag.screenshot(region=region)
            img.save(filepath)
            return True, f"Screenshot saved to {filepath}"
        except Exception as first_err:
            if "DISPLAY" in os.environ:
                try:
                    from PIL import ImageGrab
                    bbox = None
                    if region and len(region) == 4:
                        rx, ry, rw, rh = [int(v) for v in region]
                        bbox = (rx, ry, rx + rw, ry + rh)
                    img = ImageGrab.grab(bbox=bbox, xdisplay=os.environ.get("DISPLAY"))
                    img.save(filepath)
                    return True, f"Screenshot saved to {filepath}"
                except Exception:
                    pass
            return False, f"Screenshot capture failed (requires 'scrot' on Linux): {first_err}"



