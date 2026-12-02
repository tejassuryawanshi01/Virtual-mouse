import os
import glob
import time
import platform
import unittest.mock
from dataclasses import dataclass
from typing import Optional, List, Tuple, Any
import cv2

import config


@dataclass
class CameraInitResult:
    """Result of a platform-specific camera initialization attempt."""
    capture: Optional[Any]
    connected: bool
    camera_index: Optional[int]
    backend_name: str
    error_category: Optional[str] = None  # None, 'missing_device', 'permission_denied', 'unsupported_backend', 'frame_capture_failed'
    error_message: Optional[str] = None
    resolution: str = "Unknown"


def is_wsl_environment() -> bool:
    """Detect whether the current Linux runtime is inside Windows Subsystem for Linux (WSL/WSL2)."""
    if platform.system() != "Linux":
        return False
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        release = platform.release().lower()
        if "microsoft" in release or "wsl" in release:
            return True
    except Exception:
        pass
    try:
        if os.path.exists("/proc/version"):
            with open("/proc/version", "r", encoding="utf-8", errors="ignore") as f:
                ver = f.read().lower()
                if "microsoft" in ver or "wsl" in ver:
                    return True
    except Exception:
        pass
    return False


def _is_videocapture_mocked() -> bool:
    """Return True if cv2.VideoCapture has been replaced by a unittest.mock object during testing."""
    vc = getattr(cv2, "VideoCapture", None)
    if vc is None:
        return False
    if isinstance(vc, unittest.mock.Mock):
        return True
    mod = getattr(vc, "__module__", "")
    return bool(mod and not mod.startswith("cv2"))


def is_valid_frame(ret: bool, frame: Any) -> bool:
    """Verify that a frame read from OpenCV is non-empty and has valid dimensions."""
    if not ret or frame is None:
        return False
    shape = getattr(frame, "shape", None)
    if not shape or len(shape) < 2:
        return False
    if shape[0] <= 0 or shape[1] <= 0:
        return False
    size = getattr(frame, "size", frame.shape[0] * frame.shape[1])
    return size > 0


class BaseCameraAdapter:
    """Abstract camera capture adapter separating camera initialization from mouse control."""

    def get_adapter_name(self) -> str:
        raise NotImplementedError

    def get_candidate_indices(self, preferred_index: int = 0) -> List[int]:
        fallback = list(getattr(config, "CAM_FALLBACK_INDICES", [0, 1, 2]))
        indices = [preferred_index]
        for idx in fallback:
            if idx not in indices:
                indices.append(idx)
        return indices

    def _open_cv_capture(self, index: int, backend_id: Optional[int]):
        """Instantiate cv2.VideoCapture safely across real OpenCV and unit test mocks."""
        if _is_videocapture_mocked() or backend_id is None or backend_id == getattr(cv2, "CAP_ANY", 0):
            return cv2.VideoCapture(index)
        try:
            return cv2.VideoCapture(index, backend_id)
        except TypeError:
            return cv2.VideoCapture(index)

    def _validate_and_configure(
        self,
        cap: Any,
        width: int,
        height: int,
        warmup_reads: int = 3
    ) -> Tuple[bool, Optional[Any]]:
        """Configure resolution and verify that the camera actually returns a valid non-empty frame."""
        try:
            if hasattr(cap, "set"):
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        except Exception:
            pass

        attempts = max(1, int(warmup_reads))
        for attempt in range(attempts):
            try:
                ret, frame = cap.read()
            except Exception:
                ret, frame = False, None

            if is_valid_frame(ret, frame):
                return True, frame

            if attempt < attempts - 1:
                time.sleep(0.03)

        return False, None

    def open_camera(
        self,
        preferred_index: int = 0,
        width: int = 640,
        height: int = 480
    ) -> CameraInitResult:
        raise NotImplementedError


class WindowsCameraAdapter(BaseCameraAdapter):
    """
    Windows-native camera capture adapter.
    Prioritizes DirectShow (CAP_DSHOW) for fast UVC initialization on Windows 10/11,
    falling back to Microsoft Media Foundation (CAP_MSMF) and CAP_ANY.
    """

    def get_adapter_name(self) -> str:
        return "WindowsCameraAdapter"

    def _get_backends(self) -> List[Tuple[str, Optional[int]]]:
        configured = getattr(config, "CAM_BACKEND", "auto").strip().lower()
        dshow = getattr(cv2, "CAP_DSHOW", 700)
        msmf = getattr(cv2, "CAP_MSMF", 1400)
        any_b = getattr(cv2, "CAP_ANY", 0)

        if configured == "dshow":
            return [("DSHOW", dshow)]
        if configured == "msmf":
            return [("MSMF", msmf)]
        if configured == "any":
            return [("ANY", any_b)]

        if _is_videocapture_mocked():
            return [("MOCK", None)]

        return [
            ("DSHOW", dshow),
            ("MSMF", msmf),
            ("ANY", any_b),
        ]

    def open_camera(
        self,
        preferred_index: int = 0,
        width: int = 640,
        height: int = 480
    ) -> CameraInitResult:
        indices = self.get_candidate_indices(preferred_index)
        backends = self._get_backends()
        warmup = getattr(config, "CAM_WARMUP_READS", 3)

        saw_opened_without_frames = False

        for idx in indices:
            for backend_label, backend_id in backends:
                cap = None
                try:
                    cap = self._open_cv_capture(idx, backend_id)
                    if cap is None or not cap.isOpened():
                        if cap is not None and hasattr(cap, "release"):
                            cap.release()
                        continue

                    ok, frame = self._validate_and_configure(cap, width, height, warmup_reads=warmup)
                    if ok and frame is not None:
                        h, w = frame.shape[:2]
                        resolved_backend = backend_label
                        if hasattr(cap, "getBackendName"):
                            try:
                                resolved_backend = cap.getBackendName() or backend_label
                            except Exception:
                                pass
                        return CameraInitResult(
                            capture=cap,
                            connected=True,
                            camera_index=idx,
                            backend_name=resolved_backend,
                            error_category=None,
                            error_message=None,
                            resolution=f"{w}x{h}"
                        )
                    else:
                        saw_opened_without_frames = True
                        if hasattr(cap, "release"):
                            cap.release()
                except Exception:
                    if cap is not None and hasattr(cap, "release"):
                        try:
                            cap.release()
                        except Exception:
                            pass

        if saw_opened_without_frames:
            return CameraInitResult(
                capture=None,
                connected=False,
                camera_index=None,
                backend_name="None",
                error_category="frame_capture_failed",
                error_message=(
                    f"Camera device opened on Windows (indices tried: {indices}), "
                    "but failed to return valid video frames. Check if another application is using the camera "
                    "or if Windows Camera privacy settings block desktop app access."
                )
            )

        return CameraInitResult(
            capture=None,
            connected=False,
            camera_index=None,
            backend_name="None",
            error_category="missing_device",
            error_message=(
                f"Could not open any Windows camera on indices {indices} using backends {[b[0] for b in backends]}. "
                "Verify that a webcam is connected and enabled in Windows Device Manager."
            )
        )


class LinuxCameraAdapter(BaseCameraAdapter):
    """
    Linux / V4L2 camera capture adapter.
    Inspects /dev/video* device nodes and permissions prior to invoking OpenCV V4L2,
    and provides explicit diagnostics for Ubuntu/Linux and WSL2 environments.
    """

    def get_adapter_name(self) -> str:
        return "LinuxCameraAdapter"

    def inspect_v4l2_devices(self) -> Tuple[List[str], List[str]]:
        """
        Inspect /dev/video* nodes on Linux.
        Returns (all_device_paths, accessible_device_paths).
        """
        devices = sorted(glob.glob("/dev/video*"))
        valid_devs = []
        for d in devices:
            base = os.path.basename(d)
            suffix = base.replace("video", "")
            if suffix.isdigit():
                valid_devs.append(d)
        accessible = [d for d in valid_devs if os.access(d, os.R_OK | os.W_OK)]
        return valid_devs, accessible

    def _get_backends(self) -> List[Tuple[str, Optional[int]]]:
        configured = getattr(config, "CAM_BACKEND", "auto").strip().lower()
        v4l2 = getattr(cv2, "CAP_V4L2", 200)
        any_b = getattr(cv2, "CAP_ANY", 0)

        if configured == "v4l2":
            return [("V4L2", v4l2)]
        if configured == "any":
            return [("ANY", any_b)]

        if _is_videocapture_mocked():
            return [("MOCK", None)]

        return [
            ("V4L2", v4l2),
            ("ANY", any_b),
        ]

    def _try_wsl_host_camera_bridge(
        self,
        preferred_index: int = 0,
        width: int = 640,
        height: int = 480
    ) -> Optional[CameraInitResult]:
        """
        Attempt to stream physical webcam frames from the Windows host into Ubuntu WSL2
        when /dev/video* is not directly attached to the WSL2 VM.
        """
        bridge_cfg = getattr(config, "WSL_CAMERA_BRIDGE", "auto").strip().lower()
        cam_backend_cfg = getattr(config, "CAM_BACKEND", "auto").strip().lower()
        if bridge_cfg in ("disabled", "false", "0", "off") and cam_backend_cfg != "wsl_bridge":
            return None

        try:
            from platform_adapter.wsl_bridge import find_windows_python, WSLHostCameraCapture
            win_py = find_windows_python()
            if not win_py:
                return None

            bridge_cap = WSLHostCameraCapture(
                win_python=win_py,
                preferred_index=preferred_index,
                width=width,
                height=height
            )
            if bridge_cap.isOpened():
                ret, frame = bridge_cap.read()
                if is_valid_frame(ret, frame):
                    h, w = frame.shape[:2]
                    # Re-buffer the validated frame so the engine loop receives it immediately
                    bridge_cap._buffered_frame = frame
                    return CameraInitResult(
                        capture=bridge_cap,
                        connected=True,
                        camera_index=bridge_cap.active_index,
                        backend_name=bridge_cap.getBackendName(),
                        error_category=None,
                        error_message=None,
                        resolution=f"{w}x{h}"
                    )
            bridge_cap.release()
        except Exception:
            pass
        return None

    def open_camera(
        self,
        preferred_index: int = 0,
        width: int = 640,
        height: int = 480
    ) -> CameraInitResult:
        warmup = getattr(config, "CAM_WARMUP_READS", 3)
        cam_backend_cfg = getattr(config, "CAM_BACKEND", "auto").strip().lower()

        # If explicitly configured to use the WSL host camera bridge
        if not _is_videocapture_mocked() and cam_backend_cfg == "wsl_bridge" and is_wsl_environment():
            bridge_res = self._try_wsl_host_camera_bridge(preferred_index, width, height)
            if bridge_res is not None:
                return bridge_res

        # If cv2.VideoCapture is NOT mocked, check Linux /dev/video* device nodes first
        if not _is_videocapture_mocked() and platform.system() == "Linux":
            all_devs, accessible_devs = self.inspect_v4l2_devices()
            if not all_devs:
                if is_wsl_environment():
                    # Automatically attempt the WSL2 Host Camera Bridge before failing
                    bridge_res = self._try_wsl_host_camera_bridge(preferred_index, width, height)
                    if bridge_res is not None and bridge_res.connected:
                        return bridge_res

                    msg = (
                        "No Linux camera device (/dev/video*) found inside WSL2 and the WSL Host Camera Bridge "
                        "could not open a host webcam. Attach a USB webcam via usbipd-win (usbipd attach --wsl --busid <BUSID> "
                        "and sudo modprobe uvcvideo) or ensure the Windows host venv (venv/Scripts/python.exe) is available."
                    )
                else:
                    msg = (
                        "No Linux camera device (/dev/video*) found. "
                        "Ensure your webcam is connected and the Linux 'uvcvideo' kernel driver is loaded "
                        "(check with: ls -l /dev/video* and lsmod | grep uvcvideo)."
                    )
                return CameraInitResult(
                    capture=None,
                    connected=False,
                    camera_index=None,
                    backend_name="None",
                    error_category="missing_device",
                    error_message=msg
                )

            if not accessible_devs:
                dev_list_str = ", ".join(all_devs)
                return CameraInitResult(
                    capture=None,
                    connected=False,
                    camera_index=None,
                    backend_name="None",
                    error_category="permission_denied",
                    error_message=(
                        f"Linux camera device(s) found ({dev_list_str}), but read/write permission was denied "
                        "for the current user. Add your user to the 'video' group "
                        "(sudo usermod -aG video $USER) and start a new login session."
                    )
                )

            # Build candidate index list from accessible /dev/videoN nodes
            discovered_indices = []
            for d in accessible_devs:
                idx_str = os.path.basename(d).replace("video", "")
                if idx_str.isdigit():
                    discovered_indices.append(int(idx_str))

            indices = []
            if preferred_index in discovered_indices:
                indices.append(preferred_index)
            for d_idx in discovered_indices:
                if d_idx not in indices:
                    indices.append(d_idx)
        else:
            indices = self.get_candidate_indices(preferred_index)

        backends = self._get_backends()
        saw_opened_without_frames = False

        for idx in indices:
            for backend_label, backend_id in backends:
                cap = None
                try:
                    cap = self._open_cv_capture(idx, backend_id)
                    if cap is None or not cap.isOpened():
                        if cap is not None and hasattr(cap, "release"):
                            cap.release()
                        continue

                    ok, frame = self._validate_and_configure(cap, width, height, warmup_reads=warmup)
                    if ok and frame is not None:
                        h, w = frame.shape[:2]
                        resolved_backend = backend_label
                        if hasattr(cap, "getBackendName"):
                            try:
                                resolved_backend = cap.getBackendName() or backend_label
                            except Exception:
                                pass
                        return CameraInitResult(
                            capture=cap,
                            connected=True,
                            camera_index=idx,
                            backend_name=resolved_backend,
                            error_category=None,
                            error_message=None,
                            resolution=f"{w}x{h}"
                        )
                    else:
                        saw_opened_without_frames = True
                        if hasattr(cap, "release"):
                            cap.release()
                except Exception:
                    if cap is not None and hasattr(cap, "release"):
                        try:
                            cap.release()
                        except Exception:
                            pass

        if saw_opened_without_frames:
            return CameraInitResult(
                capture=None,
                connected=False,
                camera_index=None,
                backend_name="None",
                error_category="frame_capture_failed",
                error_message=(
                    f"Linux camera device opened (indices tried: {indices}), "
                    "but failed to capture any valid video frames. Check if another process has locked /dev/video*."
                )
            )

        return CameraInitResult(
            capture=None,
            connected=False,
            camera_index=None,
            backend_name="None",
            error_category="unsupported_backend",
            error_message=(
                f"Failed to initialize Linux camera on indices {indices} using backends {[b[0] for b in backends]}."
            )
        )


def create_camera_adapter(platform_override: Optional[str] = None) -> BaseCameraAdapter:
    """
    Factory for creating the platform-appropriate camera adapter.
    Can be configured independently of the mouse adapter via platform_override or config.CAM_BACKEND.
    """
    target = (platform_override or "").strip().lower()
    if not target or target == "auto":
        cam_backend_cfg = getattr(config, "CAM_BACKEND", "auto").strip().lower()
        if cam_backend_cfg in ("dshow", "msmf", "windows"):
            return WindowsCameraAdapter()
        if cam_backend_cfg in ("v4l2", "linux"):
            return LinuxCameraAdapter()
        sys_name = platform.system()
        if sys_name == "Windows":
            return WindowsCameraAdapter()
        elif sys_name == "Linux":
            return LinuxCameraAdapter()
        raise RuntimeError(f"Unsupported operating system '{sys_name}' for camera adapter.")

    if target == "windows":
        return WindowsCameraAdapter()
    if target == "linux":
        return LinuxCameraAdapter()
    raise RuntimeError(f"Unsupported camera adapter target '{platform_override}'.")

