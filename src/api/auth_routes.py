from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from services.supabase_service import supabase_service
from core.gesture_engine import engine_instance

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
security_scheme = HTTPBearer(auto_error=False)


# --- Pydantic Schemas ---

class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str
    confirm_password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class UpdateProfileRequest(BaseModel):
    full_name: str


class ChangePasswordRequest(BaseModel):
    current_password: Optional[str] = None
    new_password: str
    confirm_new_password: str


# --- FastApi Dependencies ---

def get_current_user(
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    token: Optional[str] = None
) -> dict:
    """Validate Bearer token (or query token for media streaming) and return authenticated Supabase user."""
    raw_token = auth.credentials if (auth and auth.credentials) else token
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in."
        )
    user = supabase_service.get_user_from_token(raw_token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired or is invalid. Please log in again."
        )
    user["token"] = raw_token
    return user


def get_optional_user(auth: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)) -> Optional[dict]:
    """Extract authenticated user if token present, otherwise None."""
    if not auth or not auth.credentials:
        return None
    user = supabase_service.get_user_from_token(auth.credentials)
    if user:
        user["token"] = auth.credentials
    return user


# --- Endpoints ---

@router.post("/register")
def register(req: RegisterRequest):
    """Register a new user account with Supabase Auth."""
    if req.password != req.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match."
        )
    if len(req.password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 6 characters long."
        )

    try:
        result = supabase_service.sign_up(
            email=req.email,
            password=req.password,
            full_name=req.name
        )
        user_info = result.get("user")
        if user_info and user_info.get("id"):
            engine_instance.set_active_user(user_info["id"])
        return {
            "message": result.get("message", "Registration successful."),
            "token": result.get("token"),
            "user": result.get("user")
        }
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


@router.post("/login")
def login(req: LoginRequest):
    """Authenticate existing user via Supabase."""
    try:
        result = supabase_service.sign_in(
            email=req.email,
            password=req.password
        )
        user_info = result.get("user")
        if user_info and user_info.get("id"):
            engine_instance.set_active_user(user_info["id"])
        return {
            "message": "Login successful",
            "token": result.get("token"),
            "user": result.get("user")
        }
    except ConnectionError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase connection unavailable. Please try again."
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e)
        )


@router.get("/me")
def get_current_user_profile(user: dict = Depends(get_current_user)):
    """Fetch profile metadata and historical action counts."""
    stats = supabase_service.get_user_stats(user["id"])
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user["name"],
        "created_at": user.get("created_at"),
        "total_actions": stats["total_actions"],
        "total_sessions": stats["total_sessions"]
    }


@router.put("/profile")
def update_profile(req: UpdateProfileRequest, user: dict = Depends(get_current_user)):
    """Update user full name in Supabase profiles."""
    if not req.full_name.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full name cannot be blank."
        )
    success = supabase_service.update_profile(user["id"], req.full_name)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update profile."
        )
    return {"message": "Profile updated successfully", "name": req.full_name.strip()}


@router.post("/change-password")
def change_password(req: ChangePasswordRequest, user: dict = Depends(get_current_user)):
    """Update user password via Supabase Auth."""
    if req.new_password != req.confirm_new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New passwords do not match."
        )
    if len(req.new_password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 6 characters long."
        )

    try:
        supabase_service.update_password(user["token"], req.new_password)
        return {"message": "Password changed successfully."}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.post("/logout")
def logout(user: Optional[dict] = Depends(get_optional_user)):
    """Log out user session and clear active engine user state."""
    engine_instance.set_active_user(None)
    return {"message": "Successfully logged out."}
