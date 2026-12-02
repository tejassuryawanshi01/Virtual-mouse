<div align="center">

# Virtual Mouse Pro

**Touchless AI Hand-Gesture Mouse & Cross-Platform Accessibility Studio**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![OpenCV](https://img.shields.io/badge/OpenCV-4.10-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white)](https://opencv.org/)
[![MediaPipe](https://img.shields.io/badge/MediaPipe-Hands_21--Landmark-0097A7?style=for-the-badge&logo=google&logoColor=white)](https://developers.google.com/mediapipe)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.142-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Supabase](https://img.shields.io/badge/Supabase-Auth_%7C_RLS_%7C_Storage-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](LICENSE)

*Control your desktop cursor smoothly with natural hand gestures using a standard webcam — from one Python codebase across **Windows 10/11**, **Ubuntu/Linux (X11)**, and **Ubuntu 24.04 on WSL2**.*

[Overview](#overview) · [Architecture](#architecture) · [Gesture Controls](#gesture-controls) · [Quick Start](#quick-start) · [Configuration](#configuration) · [API](#api-endpoints) · [Security](#security--privacy)

</div>

---

## Overview

**Virtual Mouse Pro** turns any standard 2D webcam into a responsive, fail-safe desktop pointing device. Built around **OpenCV**, **MediaPipe Hands** (21 3D landmarks), a decoupled **Exponential Moving Average (EMA)** smoothing controller, a **FastAPI** web studio, and **Supabase Cloud** (Auth, PostgreSQL with Row Level Security, and private Storage), it delivers touchless desktop control without specialized sensors or wearable markers.

### Why Virtual Mouse Pro?

| Capability | Implementation |
| :--- | :--- |
| **Single Codebase, Multi-OS HAL** | Auto-detects host OS via [`PlatformFactory`](src/platform_adapter/__init__.py) and loads isolated adapters (`WindowsPlatformAdapter`, `LinuxPlatformAdapter`, or `WSLHostDesktopBridge`) with lazy OS imports. |
| **Seamless WSL2 Bridge** | When running inside Ubuntu WSL2 without `/dev/video*`, [`wsl_bridge.py`](src/platform_adapter/wsl_bridge.py) streams Windows webcam frames (`WSLHostCameraCapture`) and drives the native Windows cursor (`WSLHostDesktopBridge`) over authenticated OS pipes. |
| **Jitter-Free Pointer Smoothing** | Decouples EMA smoothing (`SMOOTH_FACTOR = 0.5`) from dead-zone gating (`DEAD_ZONE = 2` px) so stationary hand tremor is suppressed without freezing slow micro-movements. |
| **Fail-Safe Hardware Release** | Guarantees emergency release of held mouse buttons (`release_all()`) on hand loss, pinky drop, camera disconnect (`CAM_MAX_RETRIES = 10`), or application shutdown. |
| **User-Isolated Cloud History** | Supabase Auth + PostgreSQL RLS + private `screenshots` bucket ensure each user only accesses their own gesture logs and captured screenshots (`GET /api/history/screenshot/{record_id}`). |
| **Fresh-Run Session Boundary** | Each server boot generates a fresh `instance_id`; browser refreshes within the active server session stay signed in via `sessionStorage`, while new runs require explicit login. |

---

## Cross-Platform Support Matrix

| Target Environment | Camera Acquisition | Mouse Control Backend | Display Server |
| :--- | :--- | :--- | :--- |
| **Windows 10 / 11 (Native)** | `WindowsCameraAdapter` (`CAP_DSHOW` / `CAP_MSMF`) | `WindowsPlatformAdapter` (Win32 `SendInput` / PyAutoGUI / Pynput) | Desktop Window Manager (DWM) |
| **Ubuntu / Debian (Native X11)** | `LinuxCameraAdapter` (`CAP_V4L2`, `/dev/video*`) | `LinuxPlatformAdapter` (X11 / `Xlib` / `XTest`) | X11 (`Xorg`) |
| **Ubuntu 24.04 on WSL2** | `CAP_V4L2` (if `usbipd-win`) or `WSLHostCameraCapture` fallback | `WSLHostDesktopBridge` (Windows cursor, default) or `X11` (`VMOUSE_WSL_MOUSE_MODE=x11`) | WSLg + Host Desktop Bridge |

> **Native Linux Note:** Synthetic mouse injection on bare-metal Ubuntu requires an **X11** session (`Ubuntu on Xorg`). Wayland sessions disable synthetic pointer injection by policy and display a diagnostic advisory.

---

## Architecture

```mermaid
flowchart LR
    CAM["Webcam / WSL2 Pipe"] --> CA["Camera Adapter\n(DSHOW / V4L2 / WSL Bridge)"]
    CA --> HT["HandOperations\n(MediaPipe 21 Landmarks)"]
    HT --> GE["GestureEngine\n(State Machine + Debounce)"]
    GE --> SMC["SafeMouseController\n(EMA + Dead-Zone + Auto-Release)"]
    SMC --> HAL["PlatformAdapter\n(Win32 / X11 / WSLHostDesktopBridge)"]
    GE --> API["FastAPI Server\n(MJPEG Feed + Telemetry + REST)"]
    API --> UI["Single-Page Web UI\n(src/ui/)"]
    GE --> SB["Supabase Cloud\n(Auth + RLS History + Storage)"]
    API <--> SB
```

### Core Stack

| Layer | Technologies |
| :--- | :--- |
| **Vision & Tracking** | Python `3.12`, OpenCV (`opencv-contrib-python==4.10.0.84`), MediaPipe (`0.10.14`, Lite CPU model), NumPy (`2.5.3`) |
| **Input & Display** | PyAutoGUI (`0.9.54`), Pynput (`1.8.2`), Screeninfo (`0.8.1`), Win32 `SendInput` (Windows), `Xlib` / `XTest` (Linux) |
| **API & Streaming** | FastAPI (`0.142.2`), Uvicorn (`0.54.0`), Pydantic (`2.13.5`), MJPEG multipart stream |
| **Cloud & Persistence** | Supabase (`2.32.0`), PostgreSQL (RLS), Private Storage (`screenshots`), HTTPX (`0.28.1`), `python-dotenv` (`1.2.4`) |
| **Frontend Studio** | Vanilla ES6 JavaScript, CSS3 dark desktop theme, HTML5 (`src/ui/`) |

---

## Gesture Controls

<p align="center">
  <img src="assets/images/hand_landmarks.png" alt="MediaPipe 21 Hand Landmarks" width="540" />
</p>

All thresholds are configurable in [`src/config.py`](src/config.py) and live-tunable from the Web UI workspace:

| Gesture | Hand / Finger Condition | Action | Threshold / Timing |
| :--- | :--- | :--- | :--- |
| **Move Pointer** | Bring `THUMB_TIP` (4) & `INDEX_PIP` (6) together | Smooth cursor movement | `< 30 px` (`SMOOTH_FACTOR = 0.5`, `DEAD_ZONE = 2 px`) |
| **Left Click** | Curl `INDEX_TIP` (8) down & up (`Middle`, `Ring`, `Pinky` UP) | Single left click | Edge-triggered (`0.08s` debounce) |
| **Double Click** | Tap `INDEX_TIP` (8) down twice rapidly | Double click | Within `0.40s` window |
| **Right Click** | Curl `MIDDLE_TIP` (12) down & up (`Index`, `Ring`, `Pinky` UP) | Right click | Edge-triggered (`0.08s` debounce) |
| **Drag & Drop** | Pinch `INDEX_TIP` (8) & `MIDDLE_TIP` (12) (`Pinky` UP) | Left hold & drag; release on spread or pinky drop | Start `< 27 px` / Release `>= 35 px` |
| **Scroll Down** | `RING_TIP` (16) DOWN + `INDEX_TIP` (8) DOWN (`Middle`, `Pinky` UP) | Scroll down | `0.12s` cooldown (`SCROLL_LINES = 1`) |
| **Scroll Up** | `RING_TIP` (16) DOWN + `MIDDLE_TIP` (12) DOWN (`Index`, `Pinky` UP) | Scroll up | `0.12s` cooldown (`SCROLL_LINES = 1`) |
| **Screenshot** | Close hand into a fist (`[0, 0, 0, 0, 0]`), then reopen | Save PNG & upload to user history | Resets on open hand |

---

## Quick Start

### Prerequisites
- **Python 3.12**
- **Webcam** (built-in or USB)
- **Supabase Project** (required for authentication, profile management, and cloud history/screenshots)

### 1. Clone & Set Up Virtual Environment

```bash
git clone <your-repository-url>
cd <your-project-folder>
```

<details>
<summary><strong>Windows 10 / 11 (PowerShell)</strong></summary>

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
```

</details>

<details>
<summary><strong>Native Ubuntu / Debian Linux (X11)</strong></summary>

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip python3-tk scrot libgl1 libglib2.0-0 v4l-utils

python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

</details>

<details>
<summary><strong>Ubuntu 24.04 on WSL2 (Windows Host Camera + Cursor Bridge)</strong></summary>

1. Create the Windows companion `./venv` in **PowerShell** (see the Windows tab above) so `WSLHostCameraCapture` and `WSLHostDesktopBridge` can invoke `venv/Scripts/python.exe`.
2. Create `./venv_linux` inside **Ubuntu WSL2**:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip python3-tk scrot libgl1 libglib2.0-0 v4l-utils

python3 -m venv venv_linux
source venv_linux/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

</details>

### 2. Configure Supabase Cloud & `.env`

1. Create a free project on [Supabase](https://supabase.com).
2. Run [`database/schema.sql`](database/schema.sql) inside the **Supabase SQL Editor** to provision:
   - `public.profiles` and `public.gesture_history` (with `screenshot_path` & indexes)
   - `on_auth_user_created` profile trigger
   - Private `screenshots` Storage bucket
   - Row Level Security (RLS) policies on all tables and storage objects
3. In **Authentication -> Providers -> Email**, disable **Confirm email** if you want instant sign-in after registration.
4. Copy `.env.example` to `.env` and populate **your own** credentials (never commit `.env`):

```bash
cp .env.example .env
```

```env
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_ANON_KEY=your-anon-public-key

HOST=127.0.0.1
PORT=8000
```

### 3. Run Hardware Diagnostics & Launch

```bash
# Verify OS detection, camera backend, MediaPipe 21 landmarks, and fail-safe mouse release:
python src/main.py --diagnose

# Launch server and web dashboard (Windows / Native Linux):
python src/main.py

# Launch server and web dashboard (Ubuntu on WSL2):
./venv_linux/bin/python src/main.py
```

The FastAPI server starts on `http://127.0.0.1:8000` and opens the Virtual Mouse Pro dashboard automatically.

---

## Configuration

Optional environment overrides (can be placed in `.env` or exported in your shell):

| Variable | Default | Options / Description |
| :--- | :--- | :--- |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Web dashboard host and port |
| `VMOUSE_CAM_ID` | `0` | Preferred camera index (`0`, `1`, `2`, ...; alias: `VMOUSE_CAM_INDEX`) |
| `VMOUSE_CAM_BACKEND` | `auto` | `auto` \| `dshow` \| `msmf` \| `v4l2` \| `wsl_bridge` \| `any` |
| `VMOUSE_WSL_CAMERA_BRIDGE` | `auto` | `auto` \| `enabled` \| `disabled` |
| `VMOUSE_WSL_MOUSE_MODE` | `auto` | `auto` / `host` (native Windows cursor) \| `x11` (WSLg Linux apps) |
| `VMOUSE_MOUSE_BACKEND` | `auto` | `auto` \| `windows` \| `linux` \| `host` \| `x11` |
| `VMOUSE_WINDOWS_PYTHON` | *(auto)* | Explicit path to Windows `python.exe` for the WSL2 bridge |

---

## API Endpoints

| Group | Prefix | Endpoints |
| :--- | :--- | :--- |
| **Authentication** | `/api/auth` | `POST /register`, `POST /login`, `GET /me`, `PUT /profile`, `POST /change-password`, `POST /logout` |
| **Gesture History** | `/api/history` | `GET /`, `POST /log`, `DELETE /clear`, `GET /screenshot/{record_id}` |
| **Gesture Engine** | `/api/engine` | `GET /telemetry`, `POST /start`, `POST /pause`, `POST /resume`, `POST /stop`, `POST /settings`, `GET /system_info`, `GET /video_feed` |

---

## Project Structure

```text
virtual-mouse-pro/
├── src/
│   ├── main.py                      # Entry point, --diagnose CLI, FastAPI app & browser launch
│   ├── config.py                    # Thresholds, timings, smoothing & env overrides
│   ├── core/
│   │   ├── gesture_engine.py        # Vision loop, state machine, EMA & screenshot capture
│   │   ├── hand_tracker.py          # MediaPipe Hands wrapper (21 landmarks & finger states)
│   │   └── mouse_controller.py      # Safe mouse controller with emergency button release
│   ├── platform_adapter/
│   │   ├── __init__.py              # PlatformFactory (OS & camera adapter discovery)
│   │   ├── base.py                  # Abstract BasePlatformAdapter contract
│   │   ├── camera.py                # Cross-platform camera adapters & WSL2 fallback
│   │   ├── wsl_bridge.py            # WSL2 companion bridge (camera & Windows desktop cursor)
│   │   ├── windows.py               # Windows adapter (Win32 SendInput & DWM)
│   │   └── linux.py                 # Linux adapter (X11/XTest, WSL2 bridge & Wayland detection)
│   ├── services/
│   │   ├── supabase_service.py      # Supabase Auth, PostgreSQL RLS & Storage client
│   │   └── platform_service.py      # Runtime diagnostics & monitor enumeration
│   ├── api/
│   │   ├── auth_routes.py           # /api/auth routes
│   │   ├── history_routes.py        # /api/history routes & isolated screenshot endpoint
│   │   └── engine_routes.py         # /api/engine routes & MJPEG video feed
│   └── ui/
│       ├── index.html               # Single-page UI layout
│       ├── app.css                  # Dark tactical desktop theme
│       └── app.js                   # SPA controller, sessionStorage auth & live telemetry
├── database/
│   └── schema.sql                   # PostgreSQL tables, trigger, storage bucket & RLS policies
├── assets/
│   └── images/hand_landmarks.png    # MediaPipe 21-landmark reference graphic
├── .env.example                     # Safe environment variable template
├── .gitignore                       # Ignores .env, venvs, docs, tests, caches & screenshots
├── requirements.txt                 # Python 3.12 dependencies
├── LICENSE                          # MIT License
└── README.md
```

---

## Security & Privacy

- **Secrets excluded from Git:** `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, and `*.secret` are excluded via [`.gitignore`](.gitignore). Never commit real API keys or tokens.
- **User media excluded:** Local captured screenshots in `src/Screenshots/` and `Screenshots/` are ignored by Git.
- **Database & storage isolation:** [`database/schema.sql`](database/schema.sql) enforces PostgreSQL RLS (`auth.uid() = user_id`) and user-scoped private Storage rules (`screenshots/<user_id>/...`).

---

## License

Licensed under the **MIT License** — see [`LICENSE`](LICENSE) for details.
