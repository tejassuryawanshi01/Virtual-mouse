import os

# Camera settings
CAM_ID = int(os.environ.get("VMOUSE_CAM_ID", os.environ.get("VMOUSE_CAM_INDEX", "0")))
CAM_FALLBACK_INDICES = [0, 1, 2]
CAM_WARMUP_READS = 3
CAM_BACKEND = os.environ.get("VMOUSE_CAM_BACKEND", "auto")      # 'auto', 'dshow', 'msmf', 'v4l2', 'wsl_bridge', 'any'
MOUSE_BACKEND = os.environ.get("VMOUSE_MOUSE_BACKEND", "auto")  # 'auto', 'windows', 'linux', 'host', 'x11'
WSL_CAMERA_BRIDGE = os.environ.get("VMOUSE_WSL_CAMERA_BRIDGE", "auto")  # 'auto', 'enabled'/'true', 'disabled'/'false'
WSL_MOUSE_MODE = os.environ.get("VMOUSE_WSL_MOUSE_MODE", "auto")        # 'auto' ('host' in WSL2), 'host', 'x11'
PREF_WIN_W = 640
PREF_WIN_H = 480
CAM_MAX_RETRIES = 10

# Monitor Configuration
# Set to True to restrict the virtual mouse to a single monitor
SINGLE_MONITOR = True
# Display number to use (1 for first monitor, 2 for second, etc.)
MONITOR_NUMBER = 1

# Mouse movement and smoothing settings
SMOOTH_FACTOR = 0.5   # Exponential smoothing (0.1 = maximum smoothness, 1.0 = raw input)
DEAD_ZONE = 2         # Minimum pixel delta to send pointer movement (suppresses stationary jitter)
BOUND_R = 100         # Camera margin (px) mapped to screen edges

# Gesture Distance Thresholds (pixels)
MOVE_THRESHOLD = 30           # Thumb-tip (4) to Index-PIP (6) max distance for Move Pointer mode
DRAG_THRESHOLD = 27           # Index-tip (8) to Middle-tip (12) max distance to start Drag
DRAG_RELEASE_THRESHOLD = 35   # Index-tip (8) to Middle-tip (12) min distance to release Drag

# Click and Action Timing (seconds)
CLICK_DEBOUNCE_TIME = 0.08    # Debounce filter for finger transitions
DOUBLE_CLICK_TIME = 0.40      # Max time between two taps to trigger Double Click
ACTION_DURATION = 0.30        # Duration to persist action label on display

# Scroll settings
SCROLL_INTERVAL = 0.12        # Cooldown between consecutive scroll actions (prevents runaway scrolling)
SCROLL_LINES = 1              # Scroll steps per action

# Visual Marker settings
MARKER_RADIUS = 5

# Hand tracking confidence and performance
DETECT_CONF = 0.7
TRACK_CONF = 0.7
MODEL_COMPLEXITY = 0          # 0 = Lite (high FPS, optimized for CPU), 1 = Full
