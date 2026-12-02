from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, Query, HTTPException, status

from services.supabase_service import supabase_service
from api.auth_routes import get_current_user

router = APIRouter(prefix="/api/history", tags=["Gesture History"])


class LogGestureRequest(BaseModel):
    gesture: str
    action: str
    session_id: Optional[str] = "default"


@router.get("")
def get_user_history(
    search: Optional[str] = Query(None, description="Search term for gesture or action"),
    gesture: Optional[str] = Query(None, description="Filter by gesture name"),
    date: Optional[str] = Query(None, description="Filter by date (YYYY-MM-DD)"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(15, ge=1, le=100, description="Items per page"),
    user: dict = Depends(get_current_user)
):
    """
    Retrieve paginated gesture history strictly isolated to the authenticated user.
    User A can NEVER access User B's history records.
    """
    try:
        return supabase_service.get_history(
            user_id=user["id"],
            search=search,
            gesture=gesture,
            date_str=date,
            page=page,
            limit=limit
        )
    except ConnectionError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase connection unavailable. Please try again."
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.post("/log")
def log_gesture_action(req: LogGestureRequest, user: dict = Depends(get_current_user)):
    """Record a gesture action event for the authenticated user in Supabase."""
    supabase_service.log_gesture(
        user_id=user["id"],
        gesture=req.gesture,
        action=req.action,
        session_id=req.session_id or "default"
    )
    return {"message": "Gesture logged to Supabase successfully"}


@router.delete("/clear")
def clear_user_history(user: dict = Depends(get_current_user)):
    """Clear all gesture history entries for the authenticated user only."""
    try:
        deleted_count = supabase_service.clear_history(user["id"])
        return {"message": f"Successfully deleted {deleted_count} history records."}
    except ConnectionError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase connection unavailable. Please try again."
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/screenshot/{record_id}")
def get_history_screenshot(record_id: str, user: dict = Depends(get_current_user)):
    """
    Retrieve user-isolated screenshot image for a gesture history record.
    User A can NEVER view or retrieve User B's screenshot.
    """
    import os
    from fastapi import Response

    record = supabase_service.get_history_record(record_id, user["id"])
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Screenshot not found or access denied."
        )

    user_id = str(user["id"])
    screenshot_path = record.get("screenshot_path")
    if not screenshot_path and "::ss=" in record.get("session_id", ""):
        screenshot_path = record["session_id"].split("::ss=", 1)[1]

    img_bytes = None

    # 1. Retrieve from Supabase Storage (if bucket exists)
    if screenshot_path:
        if screenshot_path.startswith(f"{user_id}/") or "/" not in screenshot_path:
            img_bytes = supabase_service.download_screenshot(screenshot_path)

    # 2. Local filesystem retrieval fallback
    if not img_bytes:
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
        search_dirs = [
            os.path.join(project_root, "src", "Screenshots"),
            os.path.join(project_root, "Screenshots"),
        ]

        # Case A: If screenshot_path is available (e.g. "<user_id>/<filename>.png")
        if screenshot_path:
            filename = os.path.basename(screenshot_path)
            for s_dir in search_dirs:
                if not os.path.exists(s_dir):
                    continue
                # Try user-isolated subfolder first: s_dir / user_id / filename
                cand1 = os.path.join(s_dir, user_id, filename)
                if os.path.isfile(cand1):
                    with open(cand1, "rb") as f:
                        img_bytes = f.read()
                    break
                # Try flat candidate: s_dir / filename
                cand2 = os.path.join(s_dir, filename)
                if os.path.isfile(cand2):
                    with open(cand2, "rb") as f:
                        img_bytes = f.read()
                    break

        # Case B: If screenshot_path was missing (legacy records with None), but action is "Screenshot"
        if not img_bytes and not screenshot_path and record.get("action") == "Screenshot":
            from datetime import datetime
            created_at = record.get("created_at", "")
            target_dts = []
            if created_at:
                try:
                    dt_utc = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                    target_dts.append(dt_utc.replace(tzinfo=None))
                    target_dts.append(dt_utc.astimezone().replace(tzinfo=None))
                except Exception:
                    pass

            for s_dir in search_dirs:
                if not os.path.exists(s_dir):
                    continue
                sub_user = os.path.join(s_dir, user_id)
                check_folders = [sub_user] if os.path.exists(sub_user) else []
                check_folders.append(s_dir)

                for folder in check_folders:
                    files = [f for f in os.listdir(folder) if f.lower().endswith(".png") and os.path.isfile(os.path.join(folder, f))]
                    if not files:
                        continue

                    matched_file = None
                    if target_dts:
                        best_diff = 15.0  # Max 15 seconds difference
                        for fn in files:
                            stem = os.path.splitext(fn)[0]
                            parts = stem.split("_")
                            if len(parts) >= 3 and parts[0].lower() == "screenshot":
                                ds, ts = parts[1], parts[2][:6]
                                for fmt in ("%d%m%Y_%H%M%S", "%Y%m%d_%H%M%S"):
                                    try:
                                        f_dt = datetime.strptime(f"{ds}_{ts}", fmt)
                                        for t_dt in target_dts:
                                            diff = abs((f_dt - t_dt).total_seconds())
                                            if diff <= best_diff:
                                                best_diff = diff
                                                matched_file = os.path.join(folder, fn)
                                        break
                                    except ValueError:
                                        continue

                    # If in user's isolated subfolder and no timestamp match, use newest file in folder
                    if not matched_file and folder == sub_user and files:
                        files.sort(key=lambda x: os.path.getmtime(os.path.join(folder, x)), reverse=True)
                        matched_file = os.path.join(folder, files[0])

                    if matched_file and os.path.isfile(matched_file):
                        with open(matched_file, "rb") as f:
                            img_bytes = f.read()
                        break
                if img_bytes:
                    break

    if not img_bytes:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Screenshot image data not found."
        )

    return Response(content=img_bytes, media_type="image/png")


