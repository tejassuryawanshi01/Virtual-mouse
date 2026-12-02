"""
Services package for Virtual Mouse.
Exports Supabase Cloud service and Host Platform service.
"""

from services.supabase_service import SupabaseService, supabase_service
from services.platform_service import (
    get_platform_adapter,
    get_os,
    check_environment,
    get_monitors,
    get_display_server,
    is_wayland
)

__all__ = [
    "SupabaseService",
    "supabase_service",
    "get_platform_adapter",
    "get_os",
    "check_environment",
    "get_monitors",
    "get_display_server",
    "is_wayland"
]

