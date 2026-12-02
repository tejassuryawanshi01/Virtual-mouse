"""
Supabase Cloud Service Layer for Virtual Mouse Pro.
Supabase Cloud is the sole source of truth for Authentication, Profiles, and Gesture History.
No in-memory or fake session fallbacks are used in production.
"""

import os
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv

load_dotenv()

try:
    from supabase import create_client, Client
    SUPABASE_AVAILABLE = True
except ImportError:
    SUPABASE_AVAILABLE = False
    Client = Any


class SupabaseService:
    def __init__(self):
        self._url = os.environ.get("SUPABASE_URL", "").strip()
        self._key = os.environ.get("SUPABASE_ANON_KEY", "").strip()
        self._client: Optional[Client] = None
        self._is_configured = False

        self._initialize_client()

    def _initialize_client(self):
        """Instantiate live Supabase client using configured credentials."""
        if (
            SUPABASE_AVAILABLE
            and self._url.startswith("http")
            and len(self._key) > 20
            and "your-project-id" not in self._url
            and "your-anon-public-key" not in self._key
        ):
            try:
                self._client = create_client(self._url, self._key)
                self._is_configured = True
                print(f"[Supabase] Connected to project: {self._sanitize_url(self._url)}")
            except Exception as e:
                print(f"[Supabase Error] Failed to initialize client ({e}).")
                self._is_configured = False
                self._client = None
        else:
            self._is_configured = False
            self._client = None

    @staticmethod
    def _sanitize_url(url: str) -> str:
        if "@" in url:
            prefix = url.split("@")[0]
            host = url.split("@")[1]
            return f"{prefix.split(':')[0]}://***@{host}"
        return url

    def is_configured(self) -> bool:
        return self._is_configured and self._client is not None

    def get_status(self) -> Dict[str, Any]:
        """Diagnostic status for UI telemetry and Settings view."""
        return {
            "type": "Supabase Cloud" if self.is_configured() else "Disconnected",
            "configured": self.is_configured(),
            "connected": self.is_configured(),
            "url": self._sanitize_url(self._url) if self._is_configured else "None",
            "provider": "Supabase PostgreSQL"
        }

    def _ensure_connection(self):
        """Validate that Supabase is connected before attempting operations."""
        if not self.is_configured():
            raise ConnectionError("Supabase connection unavailable. Please check your credentials and network connection.")

    # ------------------------------------------------------------------
    # AUTHENTICATION
    # ------------------------------------------------------------------

    def sign_up(self, email: str, password: str, full_name: str) -> Dict[str, Any]:
        """Register a new user account with Supabase Auth and Profiles."""
        self._ensure_connection()
        email = email.strip().lower()
        full_name = full_name.strip()

        try:
            res = self._client.auth.sign_up({
                "email": email,
                "password": password,
                "options": {
                    "data": {"full_name": full_name}
                }
            })

            if not res or not res.user:
                raise ValueError("Registration failed: User account could not be created on Supabase.")

            user_id = str(res.user.id)

            # Try to save initial profile record in public.profiles
            try:
                self._client.table("profiles").upsert({
                    "id": user_id,
                    "full_name": full_name,
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }).execute()
            except Exception as prof_err:
                print(f"[Supabase Warning] Profile upsert skipped or table missing: {prof_err}")

            token = res.session.access_token if res.session else None
            return {
                "message": "Account created successfully.",
                "token": token,
                "user": {
                    "id": user_id,
                    "email": res.user.email,
                    "name": full_name or email.split("@")[0],
                    "created_at": res.user.created_at or datetime.now(timezone.utc).isoformat()
                }
            }

        except Exception as e:
            err_msg = str(e)
            if "rate limit" in err_msg.lower():
                raise ValueError("Supabase rate limit exceeded. Please wait a few minutes before trying again.")
            if "already registered" in err_msg.lower() or "already exists" in err_msg.lower():
                raise ValueError("An account with this email address already exists. Please sign in.")
            raise ValueError(err_msg)

    def sign_in(self, email: str, password: str) -> Dict[str, Any]:
        """Authenticate user with email and password via Supabase Auth."""
        self._ensure_connection()
        email = email.strip().lower()

        try:
            res = self._client.auth.sign_in_with_password({
                "email": email,
                "password": password
            })

            if not res or not res.user or not res.session:
                raise ValueError("Invalid email or password.")

            user_id = str(res.user.id)

            # Retrieve profile name from profiles table or auth metadata
            full_name = ""
            try:
                prof_res = self._client.table("profiles").select("full_name").eq("id", user_id).execute()
                if prof_res.data:
                    full_name = prof_res.data[0].get("full_name", "")
            except Exception:
                pass

            if not full_name and res.user.user_metadata:
                full_name = res.user.user_metadata.get("full_name", "")

            return {
                "token": res.session.access_token,
                "user": {
                    "id": user_id,
                    "email": res.user.email,
                    "name": full_name or email.split("@")[0],
                    "created_at": res.user.created_at or datetime.now(timezone.utc).isoformat()
                }
            }
        except Exception as e:
            err_msg = str(e)
            if "invalid login credentials" in err_msg.lower():
                raise ValueError("Invalid email or password.")
            raise ValueError(err_msg)

    def get_user_from_token(self, token: str) -> Optional[Dict[str, Any]]:
        """Validate session token directly against Supabase Auth."""
        if not token or not self.is_configured():
            return None

        try:
            res = self._client.auth.get_user(token)
            if not res or not res.user:
                return None

            if hasattr(self._client, "postgrest") and hasattr(self._client.postgrest, "auth"):
                try:
                    self._client.postgrest.auth(token)
                except Exception:
                    pass

            user_id = str(res.user.id)
            full_name = ""
            try:
                prof_res = self._client.table("profiles").select("full_name").eq("id", user_id).execute()
                if prof_res.data:
                    full_name = prof_res.data[0].get("full_name", "")
            except Exception:
                pass

            if not full_name and res.user.user_metadata:
                full_name = res.user.user_metadata.get("full_name", "")

            return {
                "id": user_id,
                "email": res.user.email,
                "name": full_name or (res.user.email.split("@")[0] if res.user.email else "User"),
                "created_at": res.user.created_at
            }
        except Exception:
            return None

    def update_password(self, token: str, new_password: str) -> bool:
        """Update authenticated user password in Supabase Auth."""
        self._ensure_connection()
        try:
            self._client.auth.update_user({"password": new_password})
            return True
        except Exception as e:
            raise ValueError(str(e))

    def update_profile(self, user_id: str, full_name: str) -> bool:
        """Update full name in profiles table."""
        self._ensure_connection()
        full_name = full_name.strip()
        try:
            self._client.table("profiles").upsert({
                "id": user_id,
                "full_name": full_name,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }).execute()
            return True
        except Exception as e:
            print(f"[Supabase Error] Profile update failed: {e}")
            raise ValueError(f"Failed to update profile on Supabase: {e}")

    # ------------------------------------------------------------------
    # GESTURE HISTORY & SCREENSHOT STORAGE (Real Supabase & RLS)
    # ------------------------------------------------------------------

    def upload_screenshot(self, user_id: str, path: str, image_bytes: bytes) -> bool:
        """
        Upload screenshot image to Supabase Storage bucket 'screenshots'.
        Path format: '<user_id>/screenshot_<timestamp>_<uuid>.png'
        """
        if not self.is_configured() or not self._client:
            return False

        try:
            # Ensure bucket exists
            try:
                self._client.storage.from_("screenshots")
            except Exception:
                pass

            res = self._client.storage.from_("screenshots").upload(
                path=path,
                file=image_bytes,
                file_options={"content-type": "image/png", "upsert": "true"}
            )
            return True
        except Exception as e:
            print(f"[Supabase Storage Warning] Screenshot upload failed ({e}).")
            return False

    def download_screenshot(self, path: str) -> Optional[bytes]:
        """Download screenshot binary bytes from Supabase Storage."""
        if not self.is_configured() or not self._client:
            return None

        try:
            data = self._client.storage.from_("screenshots").download(path)
            return data if isinstance(data, bytes) else bytes(data)
        except Exception as e:
            print(f"[Supabase Storage Warning] Screenshot download failed ({e}).")
            return None

    def log_gesture(self, user_id: str, gesture: str, action: str, session_id: str, screenshot_path: Optional[str] = None):
        """Asynchronously insert gesture action log record into Supabase PostgreSQL."""
        if not user_id or not self.is_configured():
            return

        payload = {
            "user_id": str(user_id),
            "gesture": gesture,
            "action": action,
            "session_id": session_id,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        if screenshot_path:
            payload["screenshot_path"] = screenshot_path

        try:
            self._client.table("gesture_history").insert(payload).execute()
        except Exception as e:
            # Backward-compatibility fallback if database lacks screenshot_path column
            if screenshot_path and "screenshot_path" in str(e).lower():
                payload.pop("screenshot_path", None)
                # Store screenshot_path encoded in session_id: <session_id>::ss=<screenshot_path>
                payload["session_id"] = f"{session_id}::ss={screenshot_path}"
                try:
                    self._client.table("gesture_history").insert(payload).execute()
                except Exception as inner_e:
                    print(f"[Supabase Error] Log action retry failed: {inner_e}")
            else:
                print(f"[Supabase Error] Log action failed: {e}")

    def get_history_record(self, record_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        """Fetch single history record strictly isolated to the authenticated user."""
        self._ensure_connection()
        try:
            res = self._client.table("gesture_history").select("*").eq("id", str(record_id)).eq("user_id", str(user_id)).execute()
            if res.data and len(res.data) > 0:
                record = res.data[0]
                # Extract encoded screenshot_path from session_id if column was missing
                if not record.get("screenshot_path") and "::ss=" in record.get("session_id", ""):
                    record["screenshot_path"] = record["session_id"].split("::ss=", 1)[1]
                return record
            return None
        except Exception as e:
            print(f"[Supabase Error] Fetch history record failed: {e}")
            return None

    def get_history(
        self,
        user_id: str,
        search: Optional[str] = None,
        gesture: Optional[str] = None,
        date_str: Optional[str] = None,
        page: int = 1,
        limit: int = 15
    ) -> Dict[str, Any]:
        """Fetch user-isolated gesture history from Supabase with RLS enforcement."""
        self._ensure_connection()
        try:
            q = self._client.table("gesture_history").select("*", count="exact").eq("user_id", str(user_id))

            if gesture and gesture.strip() and gesture.lower() != "all":
                q = q.ilike("gesture", f"%{gesture.strip()}%")

            if search and search.strip():
                term = search.strip()
                q = q.or_(f"gesture.ilike.%{term}%,action.ilike.%{term}%,session_id.ilike.%{term}%")

            if date_str and date_str.strip():
                start_ts = f"{date_str.strip()}T00:00:00Z"
                end_ts = f"{date_str.strip()}T23:59:59Z"
                q = q.gte("created_at", start_ts).lte("created_at", end_ts)

            offset = (page - 1) * limit
            q = q.order("created_at", desc=True).range(offset, offset + limit - 1)
            res = q.execute()

            items = []
            for row in (res.data or []):
                created = row.get("created_at", "")
                d_str, t_str = "", ""
                if created:
                    try:
                        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                        d_str = dt.strftime("%Y-%m-%d")
                        t_str = dt.strftime("%H:%M:%S")
                    except Exception:
                        d_str = created[:10]
                        t_str = created[11:19]

                screenshot_path = row.get("screenshot_path")
                sess_raw = row.get("session_id", "default")
                clean_session = sess_raw
                if sess_raw and "::ss=" in sess_raw:
                    parts = sess_raw.split("::ss=", 1)
                    clean_session = parts[0]
                    if not screenshot_path:
                        screenshot_path = parts[1]

                action_name = row.get("action", "")
                has_screenshot = bool(screenshot_path or action_name == "Screenshot")

                items.append({
                    "id": row.get("id"),
                    "gesture": row.get("gesture"),
                    "action": action_name,
                    "session_id": clean_session,
                    "screenshot_path": screenshot_path,
                    "has_screenshot": has_screenshot,
                    "date": d_str,
                    "time": t_str,
                    "created_at": created
                })

            total = res.count if res.count is not None else len(items)
            total_pages = max(1, (total + limit - 1) // limit)

            return {
                "items": items,
                "total": total,
                "page": page,
                "limit": limit,
                "total_pages": total_pages
            }
        except Exception as e:
            err_msg = str(e)
            if "PGRST205" in err_msg or "schema cache" in err_msg:
                raise ValueError("Supabase table 'public.gesture_history' not found. Please run supabase_schema.sql in your Supabase SQL editor.")
            raise ValueError(f"Supabase query error: {err_msg}")

    def clear_history(self, user_id: str) -> int:
        """Purge all history entries strictly isolated to the calling user."""
        self._ensure_connection()
        try:
            res = self._client.table("gesture_history").delete().eq("user_id", str(user_id)).execute()
            return len(res.data) if res.data else 0
        except Exception as e:
            err_msg = str(e)
            if "PGRST205" in err_msg or "schema cache" in err_msg:
                raise ValueError("Supabase table 'public.gesture_history' not found. Please run supabase_schema.sql in your Supabase SQL editor.")
            raise ValueError(f"Supabase delete error: {err_msg}")

    def get_user_stats(self, user_id: str) -> Dict[str, Any]:
        """Aggregate total actions and distinct sessions for user profile from Supabase."""
        if not self.is_configured():
            return {"total_actions": 0, "total_sessions": 0}
        try:
            res = self._client.table("gesture_history").select("session_id", count="exact").eq("user_id", str(user_id)).execute()
            total_actions = res.count or len(res.data or [])
            sessions = set(r.get("session_id") for r in (res.data or []) if r.get("session_id"))
            return {
                "total_actions": total_actions,
                "total_sessions": len(sessions) or 1
            }
        except Exception:
            return {"total_actions": 0, "total_sessions": 0}


# Singleton Supabase Service Instance
supabase_service = SupabaseService()
