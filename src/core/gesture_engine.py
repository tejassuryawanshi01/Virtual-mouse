import os
import time
import uuid
import threading
from typing import Optional, Tuple
import cv2
import numpy as np

import config
from core.hand_tracker import HandOperations
from core.mouse_controller import SafeMouseController
from platform_adapter.camera import is_valid_frame
from services.supabase_service import supabase_service
from services.platform_service import get_platform_adapter, get_camera_adapter

class GestureEngine:
    """
    Core Gesture Recognition and Mouse Injection Engine.
    Executes in a dedicated background worker thread while providing
    thread-safe telemetry, MJPEG video streaming, and PostgreSQL history logging.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._paused = False

        # Session tracking
        self.session_id = str(uuid.uuid4())[:8]
        self.session_start_time = time.time()
        self.active_user_id: Optional[str] = None

        # Telemetry State
        self.camera_connected = False
        self.camera_backend = "None"
        self.camera_error: Optional[str] = None
        self.camera_error_category: Optional[str] = None
        self.hand_tracking_active = False
        self.mouse_control_active = False
        self.current_gesture = "None"
        self.current_action = "None"
        self.fps = 0.0
        self.camera_resolution = "Unknown"
        self.last_action_logged = ""
        self.last_action_log_time = 0.0

        # Runtime Tunable Settings (synced with config.py)
        self.smooth_factor = config.SMOOTH_FACTOR
        self.dead_zone = config.DEAD_ZONE
        self.scroll_lines = config.SCROLL_LINES
        self.cam_id = config.CAM_ID

        # Video Frame Buffer for UI Stream
        self._latest_jpeg: Optional[bytes] = None

        # Lazy initialized components
        self.adapter = get_platform_adapter()
        self.camera_adapter = get_camera_adapter()
        self.mouse_ctrl = SafeMouseController()
        self.hand_op: Optional[HandOperations] = None
        self.cam: Optional[cv2.VideoCapture] = None

        # Mouse state variables
        self.curr_smooth_x: Optional[float] = None
        self.curr_smooth_y: Optional[float] = None
        self.last_sent_x: Optional[float] = None
        self.last_sent_y: Optional[float] = None

        # Click state machine
        self.index_down = False
        self.middle_down = False
        self.last_transition_time = -1.0
        self.last_left_click_time = -10.0
        self.consecutive_taps = 0

        # Drag & Scroll states
        self.dragging = False
        self.last_scroll_time = 0.0

        # Screenshot flags
        self.screenshot_taken = False
        self.fist_open = False

        # Display label
        self.last_action_time = 0.0
        self.action_lbl = "None"
        self.txt_color = (0, 0, 0)

        # Screen dimensions
        monitors = self.adapter.get_monitors()
        if getattr(config, "SINGLE_MONITOR", False) and monitors and 1 <= config.MONITOR_NUMBER <= len(monitors):
            self.screen_x, self.screen_y, self.screen_w, self.screen_h = monitors[config.MONITOR_NUMBER - 1]
        else:
            self.screen_x, self.screen_y = 0, 0
            self.screen_w, self.screen_h = self.adapter.get_screen_size()

    def start(self, user_id: Optional[str] = None):
        """Start the gesture engine thread."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                self._paused = False
                self.mouse_control_active = True
                if user_id is not None:
                    self.active_user_id = user_id
                return

            self._stop_event.clear()
            self._paused = False
            self.mouse_control_active = True
            self.active_user_id = user_id
            self.session_id = str(uuid.uuid4())[:8]
            self.session_start_time = time.time()

            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()
            print(f"[Engine] Gesture Engine thread started for session {self.session_id}")

    def pause(self):
        """Pause mouse input injection while keeping camera stream active."""
        with self._lock:
            self._paused = True
            self.mouse_control_active = False
            self.mouse_ctrl.release_all()
            print("[Engine] Mouse control paused.")

    def resume(self):
        """Resume mouse input injection."""
        with self._lock:
            self._paused = False
            self.mouse_control_active = True
            print("[Engine] Mouse control resumed.")

    def stop(self):
        """Stop gesture engine and release hardware resources."""
        self._stop_event.set()
        with self._lock:
            self.mouse_control_active = False
            self.dragging = False
            self.mouse_ctrl.release_all()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        print("[Engine] Gesture Engine stopped cleanly.")

    def set_active_user(self, user_id: Optional[str]):
        with self._lock:
            self.active_user_id = user_id

    def set_smoothing(self, value: float):
        self.smooth_factor = max(0.05, min(1.0, float(value)))

    def set_sensitivity(self, value: float):
        # Higher sensitivity reduces dead zone and increases responsiveness
        clamped = max(0.1, min(2.0, float(value)))
        self.dead_zone = max(1, int(4 / clamped))

    def set_scroll_speed(self, lines: int):
        self.scroll_lines = max(1, min(10, int(lines)))

    def get_telemetry(self) -> dict:
        """Return real-time diagnostic telemetry for UI status panel."""
        duration = int(time.time() - self.session_start_time) if self.camera_connected else 0
        mouse_available = self.adapter.is_mouse_control_available()
        return {
            "camera_connected": self.camera_connected,
            "camera_backend": self.camera_backend,
            "camera_error": self.camera_error,
            "camera_error_category": self.camera_error_category,
            "hand_tracking_active": self.hand_tracking_active,
            "mouse_control_active": bool(self.mouse_control_active and not self._paused and mouse_available),
            "mouse_backend": self.adapter.get_mouse_backend_name(),
            "mouse_error": self.adapter.get_last_mouse_error(),
            "environment_warnings": self.adapter.check_environment(),
            "current_gesture": self.current_gesture,
            "current_action": self.current_action,
            "fps": round(self.fps, 1),
            "platform": self.adapter.get_platform_name(),
            "display_server": self.adapter.get_display_server(),
            "is_wayland": self.adapter.is_wayland(),
            "is_wsl": self.adapter.is_wsl(),
            "camera_resolution": self.camera_resolution,
            "session_duration": duration,
            "session_id": self.session_id,
            "smooth_factor": round(self.smooth_factor, 2),
            "dead_zone": self.dead_zone,
            "scroll_lines": self.scroll_lines
        }

    def get_latest_jpeg(self) -> Optional[bytes]:
        """Return latest encoded JPEG frame for MJPEG stream."""
        return self._latest_jpeg

    def _render_error_frame(self, category: str, message: str):
        """Render a diagnostic status frame for the MJPEG feed when camera capture is unavailable."""
        try:
            canvas = np.zeros((config.PREF_WIN_H, config.PREF_WIN_W, 3), dtype=np.uint8)
            cv2.putText(canvas, "CAMERA UNAVAILABLE", (30, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (0, 0, 255), 2)
            cv2.putText(canvas, f"Reason: {category}", (30, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 255), 1)
            words = (message or "").split()
            lines = []
            curr = ""
            for w in words:
                if len(curr) + len(w) + 1 <= 58:
                    curr = f"{curr} {w}".strip()
                else:
                    lines.append(curr)
                    curr = w
            if curr:
                lines.append(curr)
            y = 145
            for line in lines[:7]:
                cv2.putText(canvas, line, (30, y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)
                y += 26
            ok, buf = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                self._latest_jpeg = buf.tobytes()
        except Exception:
            pass

    def _log_action(self, gesture: str, action: str, screenshot_file: Optional[str] = None):
        """Record action in Supabase database asynchronously, attaching screenshot if present."""
        now = time.time()
        # Debounce duplicate action logs within 0.25 seconds
        if action == self.last_action_logged and now - self.last_action_log_time < 0.25:
            return
        self.last_action_logged = action
        self.last_action_log_time = now

        user_id = self.active_user_id
        if not user_id:
            return

        def _db_worker():
            try:
                screenshot_path = None
                if screenshot_file and os.path.exists(screenshot_file):
                    try:
                        filename = os.path.basename(screenshot_file)
                        storage_path = f"{user_id}/{filename}"
                        with open(screenshot_file, "rb") as f:
                            img_bytes = f.read()

                        # Attempt Supabase Storage upload
                        supabase_service.upload_screenshot(user_id, storage_path, img_bytes)
                        # Canonical screenshot reference is storage_path
                        screenshot_path = storage_path
                    except Exception as err:
                        print(f"[Screenshot Storage Warning] Local read/upload error: {err}")

                supabase_service.log_gesture(
                    user_id=str(user_id),
                    gesture=gesture,
                    action=action,
                    session_id=self.session_id,
                    screenshot_path=screenshot_path
                )
            except Exception:
                # Do not interrupt realtime CV loop on database network blips
                pass

        threading.Thread(target=_db_worker, daemon=True).start()

    def _run_loop(self):
        """Main real-time computer vision and mouse control loop."""
        try:
            self.camera_error = None
            self.camera_error_category = None
            self.camera_adapter = get_camera_adapter()

            init_res = self.camera_adapter.open_camera(
                preferred_index=self.cam_id,
                width=config.PREF_WIN_W,
                height=config.PREF_WIN_H
            )
            if not init_res.connected or init_res.capture is None:
                self.camera_connected = False
                self.camera_backend = "None"
                self.camera_error_category = init_res.error_category or "missing_device"
                self.camera_error = init_res.error_message or f"Could not open camera {self.cam_id}"
                print(f"[Engine Error] ({self.camera_error_category}) {self.camera_error}")
                self._render_error_frame(self.camera_error_category, self.camera_error)
                return

            self.cam = init_res.capture
            self.camera_connected = True
            self.camera_backend = init_res.backend_name
            self.camera_resolution = init_res.resolution

            self.hand_op = HandOperations(
                max_hands=1,
                detectConf=config.DETECT_CONF,
                trackConf=config.TRACK_CONF,
                modelComplexity=config.MODEL_COMPLEXITY
            )

            prev_time = 0.0
            fps_smoothed = 0.0
            actual_w, actual_h = config.PREF_WIN_W, config.PREF_WIN_H
            bg_frame = None
            consecutive_failures = 0
            max_retries = max(1, int(getattr(config, "CAM_MAX_RETRIES", 10)))

            while not self._stop_event.is_set():
                try:
                    ret, frame = self.cam.read()
                except Exception:
                    ret, frame = False, None

                if not is_valid_frame(ret, frame):
                    # Immediately release any held mouse buttons on frame failure
                    if self.dragging:
                        self.mouse_ctrl.release("left")
                        self.dragging = False
                    self.mouse_ctrl.release_all()
                    self.hand_tracking_active = False

                    consecutive_failures += 1
                    if consecutive_failures >= max_retries:
                        self.camera_error_category = "frame_capture_failed"
                        self.camera_error = (
                            f"Camera stream lost after {consecutive_failures} consecutive invalid/empty frames."
                        )
                        print(f"[Engine Error] {self.camera_error}")
                        self._render_error_frame(self.camera_error_category, self.camera_error)
                        break

                    time.sleep(0.05)
                    continue

                consecutive_failures = 0

                actual_h, actual_w = frame.shape[:2]
                self.camera_resolution = f"{actual_w}x{actual_h}"

                # Calculate real-time FPS
                now = time.time()
                if prev_time > 0:
                    inst_fps = 1.0 / max(1e-6, (now - prev_time))
                    fps_smoothed = 0.85 * fps_smoothed + 0.15 * inst_fps if fps_smoothed > 0 else inst_fps
                prev_time = now
                self.fps = fps_smoothed

                # Mirror frame horizontally for natural selfie perspective
                frame = cv2.flip(frame, 1)

                # Prepare reusable black background for clean skeleton rendering
                if bg_frame is None or bg_frame.shape != frame.shape:
                    bg_frame = np.zeros_like(frame)
                else:
                    bg_frame.fill(0)

                # Process hand tracking
                out_frame = self.hand_op.findHands(frame, draw=True, bgImage=bg_frame)
                lm_list, bbox = self.hand_op.findPosition(out_frame, draw=False)

                if lm_list and len(lm_list) >= 21:
                    self.hand_tracking_active = True
                    # Draw color-coded reference markers
                    r = config.MARKER_RADIUS
                    cv2.circle(out_frame, (lm_list[4][1], lm_list[4][2]), r, (0, 255, 0), cv2.FILLED)    # Thumb
                    cv2.circle(out_frame, (lm_list[6][1], lm_list[6][2]), r, (0, 255, 0), cv2.FILLED)    # Index PIP
                    cv2.circle(out_frame, (lm_list[8][1], lm_list[8][2]), r, (0, 0, 255), cv2.FILLED)    # Index Tip
                    cv2.circle(out_frame, (lm_list[12][1], lm_list[12][2]), r, (0, 0, 255), cv2.FILLED)  # Middle Tip
                    cv2.circle(out_frame, (lm_list[16][1], lm_list[16][2]), r, (255, 0, 0), cv2.FILLED)  # Ring Tip
                    cv2.circle(out_frame, (lm_list[20][1], lm_list[20][2]), r, (255, 0, 255), cv2.FILLED)# Pinky Tip

                    # Execute gesture mapping if mouse control is active
                    if self.mouse_control_active and not self._paused:
                        self._process_gesture_action(lm_list, out_frame, actual_w, actual_h)
                else:
                    self.hand_tracking_active = False
                    self.current_gesture = "None"
                    self.current_action = "None"
                    # Safe release if tracking dropped while dragging
                    if self.dragging:
                        self.mouse_ctrl.release("left")
                        self.dragging = False
                    self.index_down = False
                    self.middle_down = False
                    self.curr_smooth_x = None
                    self.curr_smooth_y = None

                # Render on-screen HUD (FPS, Action, Gesture)
                cv2.putText(out_frame, f"FPS: {int(self.fps)}", (actual_w - 110, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                if self.action_lbl != "None":
                    cv2.putText(out_frame, self.action_lbl, (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, self.txt_color, 2)

                # Reset action label after duration
                if now - self.last_action_time > config.ACTION_DURATION and not self.dragging:
                    self.action_lbl = "None"
                    self.txt_color = (0, 0, 0)
                    self.current_action = "None"

                # Encode frame to JPEG for web stream
                success, buffer = cv2.imencode(".jpg", out_frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if success:
                    self._latest_jpeg = buffer.tobytes()

                # Yield brief time slice for OS and worker threads
                time.sleep(0.005)

        finally:
            self.camera_connected = False
            self.hand_tracking_active = False
            self.mouse_control_active = False
            self.dragging = False
            self.mouse_ctrl.release_all()
            if self.hand_op:
                try:
                    self.hand_op.close()
                except Exception:
                    pass
                self.hand_op = None
            if self.cam is not None:
                try:
                    self.cam.release()
                except Exception:
                    pass
                self.cam = None
            print("[Engine Loop] Hardware resources released.")

    def _process_gesture_action(self, lm_list, frame, win_w, win_h):
        """Classify gesture from landmark positions and execute OS action."""
        now = time.time()

        if not lm_list or len(lm_list) < 21:
            if self.dragging:
                self.mouse_ctrl.release("left")
                self.dragging = False
            self.index_down = False
            self.middle_down = False
            self.curr_smooth_x = None
            self.curr_smooth_y = None
            self.consecutive_taps = 0
            return

        up_list = self.hand_op.fingersUp()
        if not up_list or len(up_list) < 5:
            return

        d_thumb_pip, _, _ = self.hand_op.findDistance(4, 6, frame, draw=False)
        d_index_mid, _, _ = self.hand_op.findDistance(8, 12, frame, draw=False)

        if d_thumb_pip is None or d_index_mid is None:
            return

        # ==========================================
        # 1. DRAG AND DROP (Pinch Index & Middle)
        # ==========================================
        if up_list[4] != 0:  # Pinky must be up
            if d_index_mid < config.DRAG_THRESHOLD and not self.dragging:
                self.mouse_ctrl.press("left")
                self.dragging = True
                self.consecutive_taps = 0
                self.current_gesture = "Pinch Tips"
                self.current_action = "Drag and Drop"
                self._log_action("Pinch Tips", "Drag and Drop")

            if self.dragging:
                if d_index_mid >= config.DRAG_RELEASE_THRESHOLD:
                    self.mouse_ctrl.release("left")
                    self.dragging = False
                    self.current_action = "None"
                else:
                    self._move_pointer(lm_list, win_w, win_h, up_list)
                    self.action_lbl = "Drag and Drop"
                    self.txt_color = (0, 0, 255)
                    self.last_action_time = now
                    return
        else:
            if self.dragging:
                self.mouse_ctrl.release("left")
                self.dragging = False

        if self.dragging:
            return

        # ==========================================
        # 2. MOVE POINTER (Thumb & Index PIP close)
        # ==========================================
        if d_thumb_pip < config.MOVE_THRESHOLD:
            self.current_gesture = "Thumb-Index Touch"
            self.current_action = "Move Pointer"
            self.action_lbl = "Move Pointer"
            self.txt_color = (0, 255, 0)
            self._move_pointer(lm_list, win_w, win_h, up_list)
            self.last_action_time = now
            self.index_down = False
            self.middle_down = False

        # ==========================================
        # 3. CLICK & SCROLL & SCREENSHOT
        # ==========================================
        else:
            # --- SCROLL MODE (Ring DOWN, Pinky UP) ---
            if up_list[3] == 0 and up_list[4] != 0:
                self.index_down = False
                self.middle_down = False
                self.consecutive_taps = 0
                self.current_gesture = "Ring Fold"

                if now - self.last_scroll_time >= config.SCROLL_INTERVAL:
                    if up_list[1] == 1 and up_list[2] == 0:
                        self.mouse_ctrl.scroll(self.scroll_lines)
                        self.action_lbl = "Scroll Up"
                        self.current_action = "Scroll Up"
                        self.txt_color = (255, 0, 0)
                        self.last_scroll_time = now
                        self.last_action_time = now
                        self._log_action("Ring Fold + Middle Down", "Scroll Up")
                    elif up_list[1] == 0 and up_list[2] == 1:
                        self.mouse_ctrl.scroll(-self.scroll_lines)
                        self.action_lbl = "Scroll Down"
                        self.current_action = "Scroll Down"
                        self.txt_color = (255, 0, 0)
                        self.last_scroll_time = now
                        self.last_action_time = now
                        self._log_action("Ring Fold + Index Down", "Scroll Down")

            # --- CLICK MODE (Ring UP, Pinky UP) ---
            elif up_list[3] == 1 and up_list[4] != 0:
                is_index_curl = (up_list[1] == 0 and up_list[2] == 1)
                is_middle_curl = (up_list[2] == 0 and up_list[1] == 1)

                # Left Click / Double Click
                if is_index_curl and not self.index_down:
                    if now - self.last_transition_time >= config.CLICK_DEBOUNCE_TIME:
                        # Double click detection with explicit consecutive tap counter
                        if now - self.last_left_click_time <= config.DOUBLE_CLICK_TIME:
                            self.consecutive_taps += 1
                        else:
                            self.consecutive_taps = 1

                        if self.consecutive_taps == 2:
                            self.mouse_ctrl.double_click()
                            self.action_lbl = "Double Click"
                            self.current_action = "Double Click"
                            self.current_gesture = "Double Index Tap"
                            self.txt_color = (0, 0, 255)
                            self.last_left_click_time = -10.0
                            self.consecutive_taps = 0
                            self._log_action("Double Index Tap", "Double Click")
                        else:
                            self.mouse_ctrl.click("left")
                            self.action_lbl = "Left Click"
                            self.current_action = "Left Click"
                            self.current_gesture = "Index Curl"
                            self.txt_color = (0, 0, 255)
                            self.last_left_click_time = now
                            self._log_action("Index Curl", "Left Click")

                        self.index_down = True
                        self.last_transition_time = now
                        self.last_action_time = now
                elif not is_index_curl and self.index_down:
                    self.index_down = False
                    self.last_transition_time = now

                # Right Click
                if is_middle_curl and not self.middle_down:
                    if now - self.last_transition_time >= config.CLICK_DEBOUNCE_TIME:
                        self.mouse_ctrl.click("right")
                        self.action_lbl = "Right Click"
                        self.current_action = "Right Click"
                        self.current_gesture = "Middle Curl"
                        self.txt_color = (0, 0, 255)
                        self.middle_down = True
                        self.last_transition_time = now
                        self.last_action_time = now
                        self.consecutive_taps = 0
                        self.last_left_click_time = -10.0
                        self._log_action("Middle Curl", "Right Click")
                elif not is_middle_curl and self.middle_down:
                    self.middle_down = False
                    self.last_transition_time = now

            # --- SCREENSHOT MODE (Fist) ---
            elif up_list == [0, 0, 0, 0, 0]:
                self.current_gesture = "Fist"
                if not self.screenshot_taken:
                    tStamp = time.strftime("%Y%m%d_%H%M%S")
                    unique_suffix = uuid.uuid4().hex[:6]
                    filename = f"screenshot_{tStamp}_{unique_suffix}.png"

                    # Canonical directory: src/Screenshots
                    src_dir = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
                    base_dir = os.path.join(src_dir, "Screenshots")
                    user_sub = str(self.active_user_id) if self.active_user_id else "general"
                    user_dir = os.path.join(base_dir, user_sub)
                    os.makedirs(user_dir, exist_ok=True)

                    save_path = os.path.join(user_dir, filename)
                    region = (self.screen_x, self.screen_y, self.screen_w, self.screen_h)
                    success, msg = self.mouse_ctrl.save_screenshot(region, save_path)
                    if success:
                        self.action_lbl = "Screenshot"
                        self.current_action = "Screenshot"
                        self.txt_color = (255, 0, 255)
                        self._log_action("Fist", "Screenshot", screenshot_file=save_path)
                    else:
                        self.action_lbl = "Screenshot Failed"
                        self.current_action = "Screenshot Failed"
                        self.txt_color = (0, 0, 255)
                        print(f"[Screenshot Warning] Capture failed: {msg}")
                    self.screenshot_taken = True
                    self.fist_open = False
                    self.last_action_time = now
            elif up_list != [0, 0, 0, 0, 0]:
                self.fist_open = True
                if self.screenshot_taken:
                    self.screenshot_taken = False

    def _move_pointer(self, lm_list, win_w, win_h, up_list):
        """Map camera coordinates to screen and apply decoupled smoothing filter."""
        if not lm_list or len(lm_list) < 9:
            return

        bound_r = config.BOUND_R
        x1, y1 = lm_list[8][1:]  # Index tip

        if up_list and len(up_list) > 1 and up_list[1] == 1:
            x_target = np.interp(x1, (bound_r, win_w - bound_r), (0, self.screen_w))
            y_target = np.interp(y1, (bound_r, win_h - bound_r), (0, self.screen_h))

            x_target = min(max(x_target, 0), self.screen_w - 1)
            y_target = min(max(y_target, 0), self.screen_h - 1)

            if self.curr_smooth_x is None:
                self.curr_smooth_x = float(x_target)
                self.curr_smooth_y = float(y_target)
                self.last_sent_x = self.curr_smooth_x
                self.last_sent_y = self.curr_smooth_y
                self.mouse_ctrl.move_to(self.screen_x + int(self.curr_smooth_x), self.screen_y + int(self.curr_smooth_y))
                return

            self.curr_smooth_x += (x_target - self.curr_smooth_x) * self.smooth_factor
            self.curr_smooth_y += (y_target - self.curr_smooth_y) * self.smooth_factor

            dist = np.hypot(self.curr_smooth_x - self.last_sent_x, self.curr_smooth_y - self.last_sent_y)
            if dist >= self.dead_zone:
                self.mouse_ctrl.move_to(self.screen_x + int(self.curr_smooth_x), self.screen_y + int(self.curr_smooth_y))
                self.last_sent_x = self.curr_smooth_x
                self.last_sent_y = self.curr_smooth_y

# Global singleton engine instance
engine_instance = GestureEngine()

class VirtualMouse(GestureEngine):
    """Backwards-compatible wrapper matching legacy VirtualMouse interface."""
    def __init__(self, win_w=640, win_h=480, screen_w=1920, screen_h=1080, screen_x=0, screen_y=0):
        super().__init__()
        self.win_w = win_w
        self.win_h = win_h
        self.screen_w = screen_w
        self.screen_h = screen_h
        self.screen_x = screen_x
        self.screen_y = screen_y
        self.lmList = []
        self.upList = []
        self.hand_op = HandOperations(
            max_hands=1,
            detectConf=config.DETECT_CONF,
            trackConf=config.TRACK_CONF,
            modelComplexity=config.MODEL_COMPLEXITY
        )

    @property
    def handOp(self):
        return self.hand_op

    @handOp.setter
    def handOp(self, val):
        self.hand_op = val

    def MovePointer(self, lmList, frame, upList):
        self._move_pointer(lmList, self.win_w, self.win_h, upList)

    def action(self, frame):
        self._process_gesture_action(self.lmList, frame, self.win_w, self.win_h)

    def drawMarks(self, frame, bgImage=None):
        out_frame = self.handOp.findHands(frame, draw=True, bgImage=bgImage)
        self.lmList, bbox = self.handOp.findPosition(out_frame, draw=False)
        return out_frame

    def screenShot(self):
        tStamp = time.strftime("%d%m%Y_%H%M%S")
        project_root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        save_path = os.path.join(project_root, "Screenshots", f"screenshot_{tStamp}.png")
        region = (self.screen_x, self.screen_y, self.screen_w, self.screen_h)
        self.mouse_ctrl.save_screenshot(region, save_path)

    def cleanup(self):
        self.mouse_ctrl.release_all()
        if self.handOp:
            self.handOp.close()
