"""
WSL2 Host Companion Bridge for Camera Capture and Native Windows Desktop Control.

When Virtual Mouse Pro runs inside Ubuntu on WSL2:
1. WSLHostCameraCapture streams physical webcam frames from the Windows host
   (via DirectShow / MSMF over an authenticated WSL2 Interop anonymous pipe)
   directly into the Ubuntu WSL2 OpenCV + MediaPipe pipeline when /dev/video*
   is not exposed to the Linux VM.
2. WSLHostDesktopBridge routes pointer movement, clicks, drag-and-drop, scroll,
   monitor enumeration, and screen capture to the native Windows desktop over an
   authenticated WSL2 Interop pipe, with automatic emergency button release on exit.
"""

import os
import sys
import time
import json
import uuid
import struct
import shutil
import threading
import subprocess
from typing import Optional, Tuple, List, Any
import numpy as np


def find_windows_python() -> Optional[str]:
    """
    Locate a usable Windows Python interpreter (python.exe) from inside Ubuntu WSL2
    via WSL Interop (/proc/sys/fs/binfmt_misc/WSLInterop).
    """
    if sys.platform != "linux":
        return None

    # Check if WSL Interop is available
    interop_ok = (
        os.path.exists("/proc/sys/fs/binfmt_misc/WSLInterop")
        or os.path.exists("/proc/sys/fs/binfmt_misc/WSLInterop-late")
        or bool(os.environ.get("WSL_INTEROP"))
    )
    if not interop_ok:
        return None

    # 1. Explicit environment override
    env_py = os.environ.get("VMOUSE_WINDOWS_PYTHON", "").strip()
    if env_py and os.path.isfile(env_py) and os.access(env_py, os.X_OK):
        return env_py

    # 2. Project-local Windows virtual environments
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    candidates = [
        os.path.join(project_root, "venv", "Scripts", "python.exe"),
        os.path.join(project_root, ".venv", "Scripts", "python.exe"),
    ]
    for cand in candidates:
        if os.path.isfile(cand):
            return cand

    # 3. Fallback to python.exe on PATH if present
    which_py = shutil.which("python.exe")
    if which_py:
        return which_py

    return None


def _read_exact(stream, num_bytes: int) -> Optional[bytes]:
    """Read exactly num_bytes from a binary pipe stream, or return None on EOF."""
    chunks = []
    remaining = num_bytes
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


# Embedded Windows-side camera worker script executed by python.exe via WSL Interop
_CAMERA_WORKER_SCRIPT = r"""
import sys
import time
import struct
import cv2

def main():
    if len(sys.argv) < 5:
        sys.exit(2)
    expected_token = sys.argv[1].encode("utf-8")
    cam_idx = int(sys.argv[2])
    pref_w = int(sys.argv[3])
    pref_h = int(sys.argv[4])

    inp = sys.stdin.buffer
    out = sys.stdout.buffer

    # 1. Verify per-session authentication token handshake
    tok_len_raw = inp.read(4)
    if not tok_len_raw or len(tok_len_raw) < 4:
        sys.exit(3)
    (tok_len,) = struct.unpack("<I", tok_len_raw)
    client_token = inp.read(tok_len)
    if client_token != expected_token:
        out.write(struct.pack("<I", 0))
        out.flush()
        sys.exit(4)

    # 2. Try opening physical Windows camera using DSHOW, MSMF, ANY across candidate indices
    indices = [cam_idx] + [i for i in (0, 1, 2) if i != cam_idx]
    backends = [
        ("DSHOW", getattr(cv2, "CAP_DSHOW", 700)),
        ("MSMF", getattr(cv2, "CAP_MSMF", 1400)),
        ("ANY", getattr(cv2, "CAP_ANY", 0)),
    ]

    active_cap = None
    active_idx = cam_idx
    active_backend = "DSHOW"
    first_frame = None

    for idx in indices:
        for b_name, b_id in backends:
            cap = None
            try:
                cap = cv2.VideoCapture(idx, b_id) if b_id != 0 else cv2.VideoCapture(idx)
                if cap is None or not cap.isOpened():
                    if cap is not None:
                        cap.release()
                    continue
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, pref_w)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, pref_h)
                for _ in range(3):
                    ret, frm = cap.read()
                    if ret and frm is not None and hasattr(frm, "shape") and frm.shape[0] > 0 and frm.shape[1] > 0:
                        active_cap = cap
                        active_idx = idx
                        active_backend = f"WSL_HOST_{b_name}"
                        first_frame = frm
                        break
                    time.sleep(0.02)
                if active_cap is not None:
                    break
                cap.release()
            except Exception:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
        if active_cap is not None:
            break

    if active_cap is None or first_frame is None:
        out.write(struct.pack("<I", 0))
        out.flush()
        sys.exit(0)

    # Send success status + backend name + active index + first validated frame
    b_bytes = active_backend.encode("utf-8")
    h, w = first_frame.shape[:2]
    raw_first = first_frame.tobytes()
    out.write(struct.pack("<III", 1, active_idx, len(b_bytes)))
    out.write(b_bytes)
    out.write(struct.pack("<III", h, w, len(raw_first)))
    out.write(raw_first)
    out.flush()

    try:
        while True:
            cmd = inp.read(1)
            if not cmd or cmd == b"q":
                break
            if cmd == b"f":
                ret, frm = active_cap.read()
                if not ret or frm is None or frm.size == 0:
                    out.write(struct.pack("<III", 0, 0, 0))
                    out.flush()
                else:
                    fh, fw = frm.shape[:2]
                    fbytes = frm.tobytes()
                    out.write(struct.pack("<III", fh, fw, len(fbytes)))
                    out.write(fbytes)
                    out.flush()
    finally:
        try:
            active_cap.release()
        except Exception:
            pass

if __name__ == "__main__":
    main()
"""


class WSLHostCameraCapture:
    """
    cv2.VideoCapture-compatible capture object that streams physical camera frames
    from the Windows host into Ubuntu WSL2 over an authenticated anonymous pipe.
    """

    def __init__(self, win_python: str, preferred_index: int = 0, width: int = 640, height: int = 480):
        self._win_python = win_python
        self._preferred_index = preferred_index
        self._width = width
        self._height = height
        self._token = uuid.uuid4().hex
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._opened = False
        self._backend_name = "WSL_HOST_DSHOW"
        self._active_index = preferred_index
        self._buffered_frame: Optional[np.ndarray] = None

        self._start_worker()

    def _start_worker(self):
        try:
            self._proc = subprocess.Popen(
                [
                    self._win_python,
                    "-B",
                    "-u",
                    "-c",
                    _CAMERA_WORKER_SCRIPT,
                    self._token,
                    str(self._preferred_index),
                    str(self._width),
                    str(self._height),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            tok_bytes = self._token.encode("utf-8")
            self._proc.stdin.write(struct.pack("<I", len(tok_bytes)) + tok_bytes)
            self._proc.stdin.flush()

            hdr = _read_exact(self._proc.stdout, 4)
            if not hdr:
                self.release()
                return
            (status,) = struct.unpack("<I", hdr)
            if status != 1:
                self.release()
                return

            meta = _read_exact(self._proc.stdout, 8)
            if not meta:
                self.release()
                return
            active_idx, b_len = struct.unpack("<II", meta)
            b_name_bytes = _read_exact(self._proc.stdout, b_len)
            f_hdr = _read_exact(self._proc.stdout, 12)
            if not b_name_bytes or not f_hdr:
                self.release()
                return
            h, w, f_len = struct.unpack("<III", f_hdr)
            f_raw = _read_exact(self._proc.stdout, f_len)
            if not f_raw or h <= 0 or w <= 0:
                self.release()
                return

            self._active_index = active_idx
            self._backend_name = b_name_bytes.decode("utf-8", errors="replace")
            self._buffered_frame = np.frombuffer(f_raw, dtype=np.uint8).reshape((h, w, 3)).copy()
            self._opened = True
        except Exception:
            self.release()

    @property
    def active_index(self) -> int:
        return self._active_index

    def isOpened(self) -> bool:
        return self._opened and self._proc is not None and self._proc.poll() is None

    def set(self, prop_id: int, value: float) -> bool:
        return True

    def getBackendName(self) -> str:
        return self._backend_name

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        with self._lock:
            if not self.isOpened():
                return False, None

            # Return initial warmup frame on the very first read
            if self._buffered_frame is not None:
                frm = self._buffered_frame
                self._buffered_frame = None
                return True, frm

            try:
                self._proc.stdin.write(b"f")
                self._proc.stdin.flush()
                hdr = _read_exact(self._proc.stdout, 12)
                if not hdr:
                    self._opened = False
                    return False, None
                h, w, size = struct.unpack("<III", hdr)
                if h == 0 or w == 0 or size == 0:
                    return False, None
                raw = _read_exact(self._proc.stdout, size)
                if not raw:
                    self._opened = False
                    return False, None
                frame = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 3)).copy()
                return True, frame
            except Exception:
                self._opened = False
                return False, None

    def release(self) -> None:
        with self._lock:
            self._opened = False
            self._buffered_frame = None
            if self._proc is not None:
                try:
                    if self._proc.stdin:
                        try:
                            self._proc.stdin.write(b"q")
                            self._proc.stdin.flush()
                        except Exception:
                            pass
                        try:
                            self._proc.stdin.close()
                        except Exception:
                            pass
                except Exception:
                    pass
                try:
                    self._proc.wait(timeout=2.5)
                except Exception:
                    try:
                        self._proc.kill()
                        self._proc.wait(timeout=1.0)
                    except Exception:
                        pass
                try:
                    if self._proc.stdout:
                        self._proc.stdout.close()
                except Exception:
                    pass
                self._proc = None


# Embedded Windows-side desktop mouse & screenshot worker executed via WSL Interop
_MOUSE_WORKER_SCRIPT = r"""
import io
import sys
import json
import time
import base64
import ctypes

try:
    ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

import pyautogui as pag
from pynput.mouse import Button, Controller

pag.FAILSAFE = False
pag.PAUSE = 0

def main():
    if len(sys.argv) < 2:
        sys.exit(2)
    expected_token = sys.argv[1]
    mouse = Controller()
    pressed = set()

    def release_all():
        for b in list(pressed):
            try:
                mouse.release(b)
            except Exception:
                pass
        pressed.clear()

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except Exception:
                continue

            if req.get("token") != expected_token:
                sys.stdout.write(json.dumps({"ok": False, "error": "Unauthorized bridge token"}) + "\n")
                sys.stdout.flush()
                continue

            cmd = req.get("cmd")
            if cmd == "quit":
                release_all()
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()
                break

            elif cmd == "move":
                pag.moveTo(int(req["x"]), int(req["y"]))
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()

            elif cmd == "click":
                btn = Button.left if req.get("button", "left") == "left" else Button.right
                mouse.press(btn)
                time.sleep(0.01)
                mouse.release(btn)
                pressed.discard(btn)
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()

            elif cmd == "double_click":
                mouse.press(Button.left)
                time.sleep(0.01)
                mouse.release(Button.left)
                time.sleep(0.05)
                mouse.press(Button.left)
                time.sleep(0.01)
                mouse.release(Button.left)
                pressed.discard(Button.left)
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()

            elif cmd == "mouse_down":
                btn = Button.left if req.get("button", "left") == "left" else Button.right
                if btn not in pressed:
                    mouse.press(btn)
                    pressed.add(btn)
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()

            elif cmd == "mouse_up":
                btn = Button.left if req.get("button", "left") == "left" else Button.right
                if btn in pressed:
                    try:
                        mouse.release(btn)
                    finally:
                        pressed.discard(btn)
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()

            elif cmd == "release_all":
                release_all()
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()

            elif cmd == "scroll":
                pag.scroll(int(req.get("amount", 0)))
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()

            elif cmd == "screen_size":
                w, h = pag.size()
                sys.stdout.write(json.dumps({"ok": True, "width": int(w), "height": int(h)}) + "\n")
                sys.stdout.flush()

            elif cmd == "monitors":
                mons = []
                try:
                    import screeninfo
                    for m in screeninfo.get_monitors():
                        mons.append([int(m.x), int(m.y), int(m.width), int(m.height)])
                    mons.sort(key=lambda item: item[0])
                except Exception:
                    pass
                if not mons:
                    w, h = pag.size()
                    mons = [[0, 0, int(w), int(h)]]
                sys.stdout.write(json.dumps({"ok": True, "monitors": mons}) + "\n")
                sys.stdout.flush()

            elif cmd == "screenshot":
                try:
                    region = req.get("region")
                    reg_tuple = tuple(int(v) for v in region) if region else None
                    img = pag.screenshot(region=reg_tuple)
                    buf = io.BytesIO()
                    img.save(buf, format="PNG")
                    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                    sys.stdout.write(json.dumps({"ok": True, "png_b64": b64}) + "\n")
                    sys.stdout.flush()
                except Exception as e:
                    sys.stdout.write(json.dumps({"ok": False, "error": str(e)}) + "\n")
                    sys.stdout.flush()
            else:
                sys.stdout.write(json.dumps({"ok": False, "error": f"Unknown cmd {cmd}"}) + "\n")
                sys.stdout.flush()
    finally:
        # Guaranteed emergency release if pipe closes or parent process exits
        release_all()

if __name__ == "__main__":
    main()
"""


class WSLHostDesktopBridge:
    """
    Authenticated companion bridge allowing an Ubuntu WSL2 process to control the
    native Windows desktop cursor, enumerate Windows monitors, and capture desktop
    screenshots while guaranteeing emergency button release on exit.
    """

    def __init__(self, win_python: str):
        self._win_python = win_python
        self._token = uuid.uuid4().hex
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._available = False
        self._start_worker()

    def _start_worker(self):
        try:
            self._proc = subprocess.Popen(
                [self._win_python, "-B", "-u", "-c", _MOUSE_WORKER_SCRIPT, self._token],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
            )
            self._available = True
            res = self._send({"cmd": "screen_size"})
            if not res or not res.get("ok"):
                self.close()
        except Exception:
            self.close()

    @property
    def is_available(self) -> bool:
        return self._available and self._proc is not None and self._proc.poll() is None

    def _send(self, payload: dict) -> Optional[dict]:
        with self._lock:
            if not self.is_available:
                return None
            try:
                msg = dict(payload)
                msg["token"] = self._token
                self._proc.stdin.write(json.dumps(msg) + "\n")
                self._proc.stdin.flush()
                line = self._proc.stdout.readline()
                if not line:
                    self._available = False
                    return None
                return json.loads(line)
            except Exception:
                self._available = False
                return None

    def get_screen_size(self) -> Optional[Tuple[int, int]]:
        res = self._send({"cmd": "screen_size"})
        if res and res.get("ok"):
            return (int(res["width"]), int(res["height"]))
        return None

    def get_monitors(self) -> Optional[List[Tuple[int, int, int, int]]]:
        res = self._send({"cmd": "monitors"})
        if res and res.get("ok") and res.get("monitors"):
            return [tuple(int(v) for v in m) for m in res["monitors"]]
        return None

    def move_mouse(self, x: int, y: int) -> bool:
        res = self._send({"cmd": "move", "x": int(x), "y": int(y)})
        return bool(res and res.get("ok"))

    def click(self, button: str = "left") -> bool:
        res = self._send({"cmd": "click", "button": button})
        return bool(res and res.get("ok"))

    def double_click(self) -> bool:
        res = self._send({"cmd": "double_click"})
        return bool(res and res.get("ok"))

    def mouse_down(self, button: str = "left") -> bool:
        res = self._send({"cmd": "mouse_down", "button": button})
        return bool(res and res.get("ok"))

    def mouse_up(self, button: str = "left") -> bool:
        res = self._send({"cmd": "mouse_up", "button": button})
        return bool(res and res.get("ok"))

    def release_all(self) -> bool:
        res = self._send({"cmd": "release_all"})
        return bool(res and res.get("ok"))

    def scroll(self, amount: int) -> bool:
        res = self._send({"cmd": "scroll", "amount": int(amount)})
        return bool(res and res.get("ok"))

    def capture_screenshot(self, region: Optional[Tuple[int, int, int, int]], filepath: str) -> Tuple[bool, str]:
        import base64
        try:
            parent = os.path.dirname(filepath)
            if parent:
                os.makedirs(parent, exist_ok=True)
            res = self._send({"cmd": "screenshot", "region": list(region) if region else None})
            if not res or not res.get("ok") or not res.get("png_b64"):
                err = res.get("error", "Host bridge screenshot failed") if res else "Bridge disconnected"
                return False, f"Screenshot capture failed: {err}"
            png_bytes = base64.b64decode(res["png_b64"])
            with open(filepath, "wb") as f:
                f.write(png_bytes)
            return True, f"Screenshot saved to {filepath}"
        except Exception as e:
            return False, f"Screenshot capture failed: {e}"

    def close(self):
        with self._lock:
            self._available = False
            if self._proc is not None:
                try:
                    if self._proc.stdin:
                        try:
                            self._proc.stdin.write(json.dumps({"token": self._token, "cmd": "quit"}) + "\n")
                            self._proc.stdin.flush()
                        except Exception:
                            pass
                        try:
                            self._proc.stdin.close()
                        except Exception:
                            pass
                except Exception:
                    pass
                try:
                    self._proc.wait(timeout=2.5)
                except Exception:
                    try:
                        self._proc.kill()
                        self._proc.wait(timeout=1.0)
                    except Exception:
                        pass
                try:
                    if self._proc.stdout:
                        self._proc.stdout.close()
                except Exception:
                    pass
                self._proc = None


import atexit

_shared_bridge_lock = threading.Lock()
_shared_desktop_bridge: Optional[WSLHostDesktopBridge] = None


def get_shared_wsl_desktop_bridge() -> Optional[WSLHostDesktopBridge]:
    """Return a process-wide shared WSLHostDesktopBridge instance with automatic atexit cleanup."""
    global _shared_desktop_bridge
    with _shared_bridge_lock:
        if _shared_desktop_bridge is not None and _shared_desktop_bridge.is_available:
            return _shared_desktop_bridge
        win_py = find_windows_python()
        if not win_py:
            return None
        bridge = WSLHostDesktopBridge(win_py)
        if bridge.is_available:
            _shared_desktop_bridge = bridge
            return _shared_desktop_bridge
        return None


def _cleanup_shared_bridge():
    global _shared_desktop_bridge
    if _shared_desktop_bridge is not None:
        try:
            _shared_desktop_bridge.close()
        except Exception:
            pass
        _shared_desktop_bridge = None


atexit.register(_cleanup_shared_bridge)

