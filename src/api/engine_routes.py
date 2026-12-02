import time
from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from core.gesture_engine import engine_instance
from api.auth_routes import get_current_user, get_optional_user
from services.supabase_service import supabase_service
import services.platform_service as platform_service

router = APIRouter(prefix="/api/engine", tags=["Gesture Engine"])


class EngineSettingsRequest(BaseModel):
    sensitivity: Optional[float] = None
    smoothing: Optional[float] = None
    scroll_speed: Optional[int] = None


@router.get("/telemetry")
def get_engine_telemetry(user: Optional[dict] = Depends(get_optional_user)):
    """Return live runtime telemetry for HUD cards and status widgets."""
    if user and user.get("id"):
        if engine_instance.active_user_id != user["id"]:
            engine_instance.set_active_user(user["id"])
    return engine_instance.get_telemetry()


@router.post("/start")
def start_engine(user: dict = Depends(get_current_user)):
    user_id = user["id"]
    engine_instance.set_active_user(user_id)
    engine_instance.start(user_id=user_id)
    return {"message": "Virtual mouse started", "status": engine_instance.get_telemetry()}


@router.post("/pause")
def pause_engine():
    engine_instance.pause()
    return {"message": "Virtual mouse paused", "status": engine_instance.get_telemetry()}


@router.post("/resume")
def resume_engine():
    engine_instance.resume()
    return {"message": "Virtual mouse resumed", "status": engine_instance.get_telemetry()}


@router.post("/stop")
def stop_engine(user: dict = Depends(get_current_user)):
    engine_instance.stop()
    return {"message": "Virtual mouse stopped", "status": engine_instance.get_telemetry()}


@router.post("/settings")
def update_engine_settings(req: EngineSettingsRequest):
    if req.smoothing is not None:
        engine_instance.set_smoothing(req.smoothing)
    if req.sensitivity is not None:
        engine_instance.set_sensitivity(req.sensitivity)
    if req.scroll_speed is not None:
        engine_instance.set_scroll_speed(req.scroll_speed)
    return {"message": "Settings updated", "telemetry": engine_instance.get_telemetry()}


@router.get("/system_info")
def get_system_diagnostics():
    """Return read-only system, environment, and Supabase diagnostics."""
    adapter = platform_service.get_platform_adapter()
    return {
        "platform": platform_service.get_os(),
        "display_server": platform_service.get_display_server(),
        "mouse_backend": adapter.get_mouse_backend_name(),
        "mouse_control_available": adapter.is_mouse_control_available(),
        "mouse_error": adapter.get_last_mouse_error(),
        "is_wayland": platform_service.is_wayland(),
        "is_wsl": platform_service.is_wsl(),
        "camera_adapter": platform_service.get_camera_adapter().get_adapter_name(),
        "camera_error": engine_instance.camera_error,
        "camera_error_category": engine_instance.camera_error_category,
        "environment_warnings": platform_service.check_environment(),
        "monitors": platform_service.get_monitors(),
        "database": supabase_service.get_status(),
        "instance_id": engine_instance.session_id
    }


def _frame_generator():
    """Generator yielding MJPEG multipart frames from gesture engine."""
    while True:
        frame_bytes = engine_instance.get_latest_jpeg()
        if frame_bytes:
            yield (b"--frame\r\n"
                   b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n")
        else:
            time.sleep(0.04)
        time.sleep(0.02)


@router.get("/video_feed")
def get_video_feed():
    """MJPEG stream endpoint for live camera feed with HUD overlays."""
    return StreamingResponse(
        _frame_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame"
    )
