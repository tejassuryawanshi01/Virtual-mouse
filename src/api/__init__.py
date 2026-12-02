"""
API Package for Virtual Mouse.
Exports FastAPI routers for Authentication, Gesture History, and Engine Telemetry.
"""

from api.auth_routes import router as auth_router, get_current_user, get_optional_user
from api.history_routes import router as history_router
from api.engine_routes import router as engine_router

__all__ = [
    "auth_router",
    "history_router",
    "engine_router",
    "get_current_user",
    "get_optional_user"
]

