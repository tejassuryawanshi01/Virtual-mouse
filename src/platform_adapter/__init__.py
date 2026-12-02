import platform
from typing import Optional
from platform_adapter.base import BasePlatformAdapter
from platform_adapter.camera import (
    BaseCameraAdapter,
    WindowsCameraAdapter,
    LinuxCameraAdapter,
    CameraInitResult,
    create_camera_adapter,
    is_wsl_environment,
    is_valid_frame,
)

class PlatformFactory:
    """
    Factory for automatically detecting the host OS and instantiating
    the appropriate BasePlatformAdapter and BaseCameraAdapter implementations.
    """

    @staticmethod
    def create(platform_override: Optional[str] = None) -> BasePlatformAdapter:
        target = (platform_override or "").strip().lower()
        if not target or target == "auto":
            system_name = platform.system()
        elif target == "windows":
            system_name = "Windows"
        elif target == "linux":
            system_name = "Linux"
        else:
            system_name = platform_override

        if system_name == "Windows":
            from platform_adapter.windows import WindowsPlatformAdapter
            return WindowsPlatformAdapter()
        elif system_name == "Linux":
            from platform_adapter.linux import LinuxPlatformAdapter
            return LinuxPlatformAdapter()
        else:
            raise RuntimeError(
                f"Unsupported operating system '{system_name}'. "
                "This application currently supports Windows and Ubuntu/Linux."
            )

    @staticmethod
    def create_camera(platform_override: Optional[str] = None) -> BaseCameraAdapter:
        return create_camera_adapter(platform_override=platform_override)


