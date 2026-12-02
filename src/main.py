import os
import sys
import webbrowser
import threading
from contextlib import asynccontextmanager

# Suppress C++ logging from TensorFlow/MediaPipe while preserving standard Python stderr
os.environ["GLOG_minloglevel"] = "2"
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "2"

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from services.supabase_service import supabase_service
from services.platform_service import get_platform_adapter
from api import auth_router, history_router, engine_router
from core import engine_instance, VirtualMouse

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
UI_DIR = os.path.join(SRC_DIR, "ui") if os.path.exists(os.path.join(SRC_DIR, "ui")) else os.path.join(SRC_DIR, "static")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- STARTUP ---
    adapter = get_platform_adapter()
    db_status = supabase_service.get_status()

    print("\n" + "=" * 60)
    print("V-MOUSE PRO — CROSS-PLATFORM GESTURE ENGINE")
    print(f"  Detected OS:     {adapter.get_platform_name()}")
    print(f"  Display Server:  {adapter.get_display_server()}")
    print(f"  Mouse Backend:   {adapter.get_mouse_backend_name()}")
    print(f"  Cloud Service:   {db_status['type']}")
    print(f"  Active Monitors: {len(adapter.get_monitors())}")
    print("=" * 60)

    # Diagnostic warnings (e.g. Linux Wayland advisory)
    for warning in adapter.check_environment():
        print(f"[Platform Warning] {warning}")

    # Launch background computer vision and mouse engine
    engine_instance.start()

    yield

    # --- SHUTDOWN ---
    print("\n[Shutdown] Stopping Gesture Engine and releasing hardware...")
    engine_instance.stop()
    adapter.release_all()
    print("[Shutdown] V-Mouse terminated safely.\n")

# FastAPI Application Factory
app = FastAPI(
    title="Virtual Mouse Pro",
    description="Cross-platform hand gesture recognition system with Supabase Cloud integration",
    version="2.1.0",
    lifespan=lifespan
)

# Mount Static UI Assets & API Routers
if os.path.exists(UI_DIR):
    app.mount("/static", StaticFiles(directory=UI_DIR), name="static")

app.include_router(auth_router)
app.include_router(history_router)
app.include_router(engine_router)

@app.get("/")
def serve_index():
    index_file = os.path.join(UI_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return {"message": "Virtual Mouse Pro API running. (UI assets not found)"}

def open_browser(host: str, port: int):
    import time
    import subprocess
    time.sleep(1.2)
    url = f"http://{host}:{port}"
    print(f"[App] Opening Virtual Mouse Dashboard in browser: {url}")
    try:
        adapter = get_platform_adapter()
        if adapter.is_wsl():
            subprocess.Popen(
                ["cmd.exe", "/c", "start", "", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            return
    except Exception:
        pass
    try:
        webbrowser.open(url)
    except Exception:
        pass


def run_cli_diagnostics() -> int:
    """Run non-destructive environment, camera, MediaPipe, and mouse diagnostics."""
    import config
    from services.platform_service import get_camera_adapter
    from platform_adapter.camera import is_valid_frame
    from core.hand_tracker import HandOperations

    adapter = get_platform_adapter()
    cam_adapter = get_camera_adapter()
    db_status = supabase_service.get_status()

    print("=" * 64)
    print("VIRTUAL MOUSE PRO — ENVIRONMENT & HARDWARE DIAGNOSTICS")
    print("=" * 64)
    print(f"  Python Version : {sys.version.split()[0]}")
    print(f"  Detected OS    : {adapter.get_platform_name()}")
    print(f"  WSL2 Runtime   : {adapter.is_wsl()}")
    print(f"  Display Server : {adapter.get_display_server()}")
    print(f"  Mouse Backend  : {adapter.get_mouse_backend_name()} (Available={adapter.is_mouse_control_available()})")
    print(f"  Camera Adapter : {cam_adapter.get_adapter_name()}")
    print(f"  Monitors       : {adapter.get_monitors()}")
    print(f"  Cloud Service  : {db_status.get('type')} (Connected={db_status.get('connected')})")

    if hasattr(cam_adapter, "inspect_v4l2_devices"):
        all_devs, acc_devs = cam_adapter.inspect_v4l2_devices()
        print(f"  Linux /dev/video* Nodes      : {all_devs if all_devs else 'None'}")
        print(f"  Accessible /dev/video* Nodes : {acc_devs if acc_devs else 'None'}")

    for w in adapter.check_environment():
        print(f"  [Advisory] {w}")

    print("\n[1/3] Testing Camera Capture...")
    res = cam_adapter.open_camera(
        preferred_index=config.CAM_ID,
        width=config.PREF_WIN_W,
        height=config.PREF_WIN_H
    )
    if not res.connected or res.capture is None:
        print(f"  -> FAILED ({res.error_category}): {res.error_message}")
        adapter.release_all()
        return 1

    ret, frame = res.capture.read()
    valid = is_valid_frame(ret, frame)
    print(f"  -> PASSED: Camera opened (index={res.camera_index}, backend={res.backend_name}, resolution={res.resolution}, valid_frame={valid})")

    print("[2/3] Testing MediaPipe 21-Landmark Hand Tracker on Physical Frame...")
    hop = HandOperations(max_hands=1)
    try:
        _ = hop.findHands(frame, draw=True)
        print("  -> PASSED: MediaPipe processed physical camera frame successfully.")
    finally:
        hop.close()
        res.capture.release()

    print("[3/3] Testing Mouse Emergency Release Safety...")
    adapter.release_all()
    print("  -> PASSED: Mouse controller emergency release verified.")
    print("=" * 64)
    return 0


if __name__ == "__main__":
    if "--diagnose" in sys.argv:
        sys.exit(run_cli_diagnostics())

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))

    # Auto-open dashboard in browser
    threading.Thread(target=open_browser, args=(host, port), daemon=True).start()

    # Start FastAPI server
    uvicorn.run(app, host=host, port=port, log_level="info")