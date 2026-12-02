// Virtual Mouse Pro — Single-Page Desktop Application Controller
const API = {
  token: sessionStorage.getItem("vm_token") || null,
  user: JSON.parse(sessionStorage.getItem("vm_user") || "null"),

  async request(endpoint, options = {}) {
    const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
    if (this.token) {
      headers["Authorization"] = `Bearer ${this.token}`;
    }
    try {
      const res = await fetch(endpoint, { credentials: "same-origin", ...options, headers });
      if (res.status === 401 && !endpoint.includes("/auth/login") && !endpoint.includes("/auth/register")) {
        this.logout();
        throw new Error("Session expired. Please sign in again.");
      }
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "An unexpected error occurred.");
      }
      return data;
    } catch (err) {
      throw err;
    }
  },

  setAuth(token, user, instanceId = null) {
    this.token = token;
    this.user = user;
    sessionStorage.setItem("vm_token", token);
    sessionStorage.setItem("vm_user", JSON.stringify(user));
    if (instanceId) {
      sessionStorage.setItem("vm_instance_id", instanceId);
    }
    // Purge persistent credentials from previous versions
    localStorage.removeItem("vm_token");
    localStorage.removeItem("vm_user");
  },

  clearSession() {
    this.token = null;
    this.user = null;
    sessionStorage.removeItem("vm_token");
    sessionStorage.removeItem("vm_user");
    sessionStorage.removeItem("vm_instance_id");
    localStorage.removeItem("vm_token");
    localStorage.removeItem("vm_user");
  },

  async logout() {
    try {
      if (this.token) {
        await fetch("/api/auth/logout", {
          method: "POST",
          headers: {
            "Authorization": `Bearer ${this.token}`,
            "Content-Type": "application/json"
          }
        });
      }
    } catch (_) {}
    this.clearSession();
    showAuthScreen();
  }
};

// ====================================================================
// AUTHENTICATION GATEWAY & SESSION MANAGEMENT
// ====================================================================

function showAuthScreen() {
  document.getElementById("auth-screen").style.display = "flex";
  document.getElementById("app-shell").style.display = "none";
  switchAuthMode("login");
  if (telemetryInterval) {
    clearInterval(telemetryInterval);
    telemetryInterval = null;
  }
}

function showAppShell() {
  document.getElementById("auth-screen").style.display = "none";
  document.getElementById("app-shell").style.display = "flex";
  updateUserUI();
  switchView("dashboard");
  if (!telemetryInterval) {
    telemetryInterval = setInterval(pollTelemetry, 500);
  }
  pollTelemetry();
}

function switchAuthMode(mode) {
  const loginBox = document.getElementById("auth-login-box");
  const regBox = document.getElementById("auth-register-box");

  if (loginBox) loginBox.style.display = mode === "login" ? "flex" : "none";
  if (regBox) regBox.style.display = mode === "register" ? "flex" : "none";

  // Clear any existing banners
  const loginBanner = document.getElementById("login-error-banner");
  const regBanner = document.getElementById("register-error-banner");
  if (loginBanner) { loginBanner.className = "alert-banner"; loginBanner.textContent = ""; }
  if (regBanner) { regBanner.className = "alert-banner"; regBanner.textContent = ""; }
}

async function handleLogin(e) {
  e.preventDefault();
  const email = document.getElementById("login-email").value.trim();
  const password = document.getElementById("login-password").value;
  const banner = document.getElementById("login-error-banner");
  const submitBtn = document.getElementById("btn-login-submit");

  banner.className = "alert-banner";
  submitBtn.disabled = true;
  submitBtn.innerHTML = "<span>Signing in...</span>";

  try {
    const data = await API.request("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password })
    });

    if (data.token) {
      let instanceId = null;
      try {
        const sys = await fetch("/api/engine/system_info").then(r => r.json());
        instanceId = sys.instance_id;
      } catch (_) {}
      API.setAuth(data.token, data.user, instanceId);
      showAppShell();
      await API.request("/api/engine/telemetry");
    }
  } catch (err) {
    banner.textContent = err.message;
    banner.className = "alert-banner error";
  } finally {
    submitBtn.disabled = false;
    submitBtn.innerHTML = "<span>Sign In</span>";
  }
}

async function handleRegister(e) {
  e.preventDefault();
  const name = document.getElementById("reg-name").value.trim();
  const email = document.getElementById("reg-email").value.trim();
  const password = document.getElementById("reg-password").value;
  const confirm_password = document.getElementById("reg-confirm-password").value;
  const banner = document.getElementById("register-error-banner");
  const submitBtn = document.getElementById("btn-reg-submit");

  banner.className = "alert-banner";
  if (password !== confirm_password) {
    banner.textContent = "Passwords do not match.";
    banner.className = "alert-banner error";
    return;
  }
  if (password.length < 6) {
    banner.textContent = "Password must be at least 6 characters long.";
    banner.className = "alert-banner error";
    return;
  }

  submitBtn.disabled = true;
  submitBtn.innerHTML = "<span>Creating account...</span>";

  try {
    const data = await API.request("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ name, email, password, confirm_password })
    });

    if (data.token) {
      let instanceId = null;
      try {
        const sys = await fetch("/api/engine/system_info").then(r => r.json());
        instanceId = sys.instance_id;
      } catch (_) {}
      API.setAuth(data.token, data.user, instanceId);
      showAppShell();
      await API.request("/api/engine/telemetry");
    } else {
      switchAuthMode("login");
      const loginEmail = document.getElementById("login-email");
      if (loginEmail) loginEmail.value = email;
      const loginBanner = document.getElementById("login-error-banner");
      if (loginBanner) {
        loginBanner.textContent = data.message || "Account created successfully! Please sign in.";
        loginBanner.className = "alert-banner success";
      }
    }
  } catch (err) {
    banner.textContent = err.message;
    banner.className = "alert-banner error";
  } finally {
    submitBtn.disabled = false;
    submitBtn.innerHTML = "<span>Create Account</span>";
  }
}

function updateUserUI() {
  const user = API.user;
  if (user) {
    setElemText("sidebar-user-name", user.name || "User");
    setElemText("sidebar-user-email", user.email || "");
    const avatar = document.getElementById("sidebar-user-avatar");
    if (avatar) avatar.textContent = ((user.name || "U")[0]).toUpperCase();

    const greeting = document.getElementById("dash-greeting");
    if (greeting) greeting.textContent = `Welcome back, ${user.name || "User"}`;
  }
}

function togglePasswordVisibility(inputId) {
  const input = document.getElementById(inputId);
  if (input) {
    input.type = input.type === "password" ? "text" : "password";
  }
}

// ====================================================================
// VIEW NAVIGATION & TOP HEADER SYNCHRONIZATION
// ====================================================================

const VIEW_METADATA = {
  dashboard: {
    title: "Machine Vision & Control Hub",
    sub: "Real-time hand tracking, gesture classification, and input injection"
  },
  controls: {
    title: "Gesture Controls & Calibration Manual",
    sub: "Deterministic geometric thresholds and edge-triggered state machine definitions"
  },
  history: {
    title: "Gesture Action History",
    sub: "Cloud-persisted audit logs stored in Supabase PostgreSQL with Row Level Security"
  },
  settings: {
    title: "System & Engine Settings",
    sub: "Host platform diagnostics and computer vision algorithm configuration"
  },
  profile: {
    title: "User Profile & Security",
    sub: "Supabase account credentials, profile settings, and session identity"
  },
  about: {
    title: "About Virtual Mouse Pro",
    sub: "Touchless Human-Computer Interaction & Accessibility Platform • Version 2.1.0"
  }
};

function switchView(viewName) {
  // Support aliases
  if (viewName === "mouse") viewName = "controls";

  document.querySelectorAll(".view-panel").forEach(el => el.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));

  const targetView = document.getElementById(`view-${viewName}`);
  const targetNav = document.getElementById(`nav-${viewName}`);

  if (targetView) targetView.classList.add("active");
  if (targetNav) targetNav.classList.add("active");

  // Keep nav-mouse highlighted if controls was selected
  const navMouse = document.getElementById("nav-mouse");
  if (viewName === "controls" && navMouse) navMouse.classList.add("active");

  // Update top header title and context
  const meta = VIEW_METADATA[viewName];
  if (meta) {
    setElemText("header-view-title", meta.title);
    setElemText("header-view-sub", meta.sub);
  }

  if (viewName === "dashboard") loadDashboard();
  if (viewName === "history") loadHistory();
  if (viewName === "settings") loadSettings();
  if (viewName === "profile") loadProfile();
}

// Global logout shortcut
function logout() {
  return API.logout();
}

// ====================================================================
// TELEMETRY & RUNTIME STREAMING
// ====================================================================

let telemetryInterval = null;
let lastLoggedGesture = null;
const recentActivities = [];

function recordRecentGesture(gesture, action) {
  if (!gesture || gesture === "None") return;
  const now = new Date();
  const timeStr = now.toTimeString().split(" ")[0];
  recentActivities.unshift({ time: timeStr, gesture, action: action || "Active" });
  if (recentActivities.length > 5) recentActivities.pop();
  renderRecentActivities();
}

function renderRecentActivities() {
  const container = document.getElementById("recent-activity-list");
  if (!container) return;
  if (recentActivities.length === 0) {
    container.innerHTML = `<div style="color: var(--text-tertiary); font-size: 0.75rem; text-align: center; padding: 0.75rem;">Waiting for hand gestures...</div>`;
    return;
  }
  container.innerHTML = recentActivities.map(item => `
    <div class="activity-item">
      <span class="activity-gesture">${item.gesture}</span>
      <span class="activity-action">${item.action}</span>
      <span style="font-family: var(--font-mono); font-size: 0.7rem; color: var(--text-tertiary);">${item.time}</span>
    </div>
  `).join("");
}

async function pollTelemetry() {
  if (!API.token) return;
  try {
    const data = await API.request("/api/engine/telemetry");
    renderTelemetry(data);
  } catch (err) {
    // Non-fatal telemetry polling blip
  }
}

function renderTelemetry(data) {
  // Dot indicators (Dashboard & Viewfinder)
  const camDot = document.getElementById("dot-camera");
  const trackDot = document.getElementById("dot-tracking");
  const mouseDot = document.getElementById("dot-mouse");
  const dashDot = document.getElementById("dash-kpi-dot");

  if (camDot) camDot.className = `status-dot ${data.camera_connected ? "active" : "inactive"}`;
  if (trackDot) trackDot.className = `status-dot ${data.hand_tracking_active ? "active" : "inactive"}`;
  if (mouseDot) mouseDot.className = `status-dot ${data.mouse_control_active ? "active" : "inactive"}`;
  if (dashDot) dashDot.className = `status-dot ${data.mouse_control_active ? "active" : "inactive"}`;

  // Sidebar Hardware Dots & Values
  const camDotSide = document.getElementById("dot-camera-side");
  const trackDotSide = document.getElementById("dot-tracking-side");
  const mouseDotSide = document.getElementById("dot-mouse-side");

  if (camDotSide) camDotSide.className = `status-dot ${data.camera_connected ? "active" : "inactive"}`;
  if (trackDotSide) trackDotSide.className = `status-dot ${data.hand_tracking_active ? "active" : "inactive"}`;
  if (mouseDotSide) mouseDotSide.className = `status-dot ${data.mouse_control_active ? "active" : "inactive"}`;

  setElemText("hw-val-camera", data.camera_connected ? "Connected" : "Offline");
  setElemText("hw-val-tracking", data.hand_tracking_active ? "Active" : "Searching");
  setElemText("hw-val-mouse", data.mouse_control_active ? "Active" : "Paused");

  // Top Header Engine Chip
  const headDot = document.getElementById("dot-header-engine");
  const headTxt = document.getElementById("txt-header-engine");
  if (headDot) headDot.className = `status-dot ${data.mouse_control_active ? "active" : "warning"}`;
  if (headTxt) headTxt.textContent = data.mouse_control_active ? "ENGINE ACTIVE" : "ENGINE PAUSED";

  // Vision Pipeline Indicators
  const pipeHand = document.getElementById("pipeline-hand-val");
  if (pipeHand) {
    pipeHand.textContent = data.hand_tracking_active ? "21 Points Active" : "Searching for Hand";
    pipeHand.style.color = data.hand_tracking_active ? "var(--status-active)" : "var(--status-warning)";
  }

  // Workspace Metrics
  setElemText("val-camera", data.camera_connected ? "Connected" : "Disconnected");
  setElemText("val-tracking", data.hand_tracking_active ? "Tracking" : "Searching");
  setElemText("val-mouse", data.mouse_control_active ? "Active" : "Paused / Stopped");
  setElemText("val-fps", `${Math.round(data.fps)} FPS`);
  setElemText("val-platform", data.platform);
  setElemText("val-resolution", data.camera_resolution);
  setElemText("val-duration", formatDuration(data.session_duration));
  setElemText("val-gesture", data.current_gesture || "None");
  setElemText("val-action", data.current_action || "Idle");

  // Video HUD badges
  setElemText("hud-fps", `${Math.round(data.fps)} FPS`);
  setElemText("hud-res", data.camera_resolution);

  // Status badge
  const statusBadge = document.getElementById("mouse-status-badge");
  if (statusBadge) {
    if (data.mouse_control_active) {
      statusBadge.textContent = "ACTIVE";
      statusBadge.className = "badge badge-green";
    } else {
      statusBadge.textContent = "PAUSED";
      statusBadge.className = "badge badge-amber";
    }
  }

  // Dashboard Overview KPIs
  setElemText("dash-kpi-fps", `${Math.round(data.fps)} FPS`);
  setElemText("dash-kpi-gesture", data.current_gesture || "None");
  setElemText("dash-kpi-action", `Action: ${data.current_action || "Idle"}`);
  setElemText("dash-kpi-mouse", data.mouse_control_active ? "Active" : "Paused");

  // Live Activity Stream Log
  if (data.current_gesture && data.current_gesture !== "None") {
    if (data.current_gesture !== lastLoggedGesture) {
      lastLoggedGesture = data.current_gesture;
      recordRecentGesture(data.current_gesture, data.current_action);
    }
  } else {
    lastLoggedGesture = null;
  }

  // Brand and OS Pill
  const osPill = document.getElementById("brand-os-pill");
  if (osPill) {
    osPill.textContent = `${data.platform} (${data.display_server})`;
  }
  const dashOs = document.getElementById("dash-os-badge");
  if (dashOs) {
    dashOs.textContent = `Host: ${data.platform}`;
  }

  // Wayland / Environment warning banner (driven by actual backend status)
  const banner = document.getElementById("wayland-warning-banner");
  if (banner) {
    const warnings = Array.isArray(data.environment_warnings) ? data.environment_warnings : [];
    const hasNativeWayland = Boolean(data.is_wayland && !data.is_wsl);
    const hasWarning = hasNativeWayland || Boolean(data.mouse_error) || warnings.length > 0;
    banner.style.display = hasWarning ? "flex" : "none";
    const span = banner.querySelector("span");
    if (span && hasWarning) {
      if (hasNativeWayland) {
        span.innerHTML = "<strong>Linux Wayland Session Detected:</strong> Synthetic mouse input injection is restricted by Wayland security policy. Please select <strong>'Ubuntu on Xorg'</strong> at the login screen for full virtual mouse control.";
      } else {
        span.textContent = data.mouse_error || warnings.join(" ");
      }
    }
  }
}

function setElemText(id, text) {
  const el = document.getElementById(id);
  if (el) el.textContent = text;
}

function formatDuration(seconds) {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

// ====================================================================
// VIRTUAL MOUSE ENGINE CONTROLS
// ====================================================================

async function startMouseControl() {
  try {
    await API.request("/api/engine/start", { method: "POST" });
  } catch (err) {
    alert("Could not start mouse: " + err.message);
  }
}

async function pauseMouseControl() {
  try {
    await API.request("/api/engine/pause", { method: "POST" });
  } catch (err) {
    alert("Could not pause mouse: " + err.message);
  }
}

async function stopMouseControl() {
  try {
    await API.request("/api/engine/stop", { method: "POST" });
  } catch (err) {
    alert("Could not stop mouse: " + err.message);
  }
}

async function updateSliderSetting(key, val) {
  try {
    const payload = {};
    payload[key] = parseFloat(val);
    await API.request("/api/engine/settings", {
      method: "POST",
      body: JSON.stringify(payload)
    });
  } catch (err) {
    console.error("Setting update failed", err);
  }
}

// ====================================================================
// DASHBOARD LOGIC
// ====================================================================

async function loadDashboard() {
  try {
    const sys = await API.request("/api/engine/system_info");
    setElemText("dash-sys-os", sys.platform);
    setElemText("dash-sys-display", sys.display_server);
    setElemText("dash-sys-adapter", sys.mouse_backend || (sys.platform === "Windows" ? "Win32 SendInput" : "Xlib XTest"));
    setElemText("dash-sys-cloud", sys.database.type);

    if (API.token) {
      const profile = await API.request("/api/auth/me");
      setElemText("dash-kpi-total", profile.total_actions || 0);
    }
  } catch (err) {
    console.error("Dashboard load failed", err);
  }
}

// ====================================================================
// GESTURE HISTORY (SUPABASE)
// ====================================================================

let historyPage = 1;

async function loadHistory() {
  if (!API.token) return;
  const search = document.getElementById("hist-search")?.value || "";
  const gesture = document.getElementById("hist-gesture")?.value || "";
  const date = document.getElementById("hist-date")?.value || "";

  let url = `/api/history?page=${historyPage}&limit=15`;
  if (search) url += `&search=${encodeURIComponent(search)}`;
  if (gesture && gesture !== "All") url += `&gesture=${encodeURIComponent(gesture)}`;
  if (date) url += `&date=${encodeURIComponent(date)}`;

  try {
    const data = await API.request(url);
    renderHistoryTable(data);
  } catch (err) {
    console.error("Could not load gesture history", err);
  }
}

function renderHistoryTable(data) {
  const tbody = document.getElementById("history-table-body");
  if (!tbody) return;
  tbody.innerHTML = "";

  if (!data.items || data.items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; color: var(--text-tertiary); padding: 2.5rem;">
      No gesture actions recorded for your account yet. Use the Virtual Mouse to start tracking!
    </td></tr>`;
    setElemText("hist-pagination-info", "Showing 0 of 0");
    return;
  }

  data.items.forEach(row => {
    const tr = document.createElement("tr");

    let previewHtml = `<span style="color: var(--text-tertiary); font-family: var(--font-mono); font-size: 0.75rem;">—</span>`;
    if (row.has_screenshot || row.action === "Screenshot" || row.screenshot_path) {
      const tokenParam = API.token ? `?token=${encodeURIComponent(API.token)}` : "";
      previewHtml = `
        <div class="screenshot-thumb-wrap" onclick="openScreenshotModal('${row.id}', '${row.date} ${row.time}')" title="Click to view full-size screenshot">
          <img src="/api/history/screenshot/${row.id}${tokenParam}"
               alt="Screenshot"
               class="screenshot-thumb"
               onerror="this.onerror=null; this.parentElement.onclick=null; this.parentElement.style.cursor='default'; this.parentElement.title='Screenshot file not found'; this.parentElement.innerHTML='<span class=\\'thumb-fallback\\'>📷 Unavailable</span>';">
        </div>
      `;
    }

    const actionBadgeClass = (row.action === "Screenshot") ? "badge badge-cyan" : "badge badge-green";

    tr.innerHTML = `
      <td>${previewHtml}</td>
      <td>${row.date}</td>
      <td style="font-family: var(--font-mono); color: var(--text-tertiary);">${row.time}</td>
      <td style="font-weight: 600;">${row.gesture}</td>
      <td><span class="${actionBadgeClass}">${row.action}</span></td>
      <td style="font-family: var(--font-mono); color: var(--text-tertiary);">${row.session_id}</td>
    `;
    tbody.appendChild(tr);
  });

  setElemText("hist-pagination-info", `Page ${data.page} of ${data.total_pages} (${data.total} total)`);
  const prevBtn = document.getElementById("btn-prev-page");
  const nextBtn = document.getElementById("btn-next-page");
  if (prevBtn) prevBtn.disabled = (data.page <= 1);
  if (nextBtn) nextBtn.disabled = (data.page >= data.total_pages);
}

// ====================================================================
// SCREENSHOT PREVIEW MODAL
// ====================================================================

function openScreenshotModal(recordId, caption) {
  const modal = document.getElementById("screenshot-modal");
  const modalImg = document.getElementById("modal-img");
  const modalCap = document.getElementById("modal-caption");
  if (!modal || !modalImg) return;

  if (modalCap) modalCap.textContent = caption ? `Captured at ${caption}` : "Screenshot Capture";
  const tokenParam = API.token ? `?token=${encodeURIComponent(API.token)}` : "";
  modalImg.src = `/api/history/screenshot/${recordId}${tokenParam}`;
  modal.style.display = "flex";
  document.body.style.overflow = "hidden";

  window.addEventListener("keydown", handleModalEscKey);
}

function closeScreenshotModal() {
  const modal = document.getElementById("screenshot-modal");
  const modalImg = document.getElementById("modal-img");
  if (modal) modal.style.display = "none";
  if (modalImg) modalImg.src = "";
  document.body.style.overflow = "";
  window.removeEventListener("keydown", handleModalEscKey);
}

function handleModalEscKey(e) {
  if (e.key === "Escape") {
    closeScreenshotModal();
  }
}

function handleModalBackdropClick(e) {
  if (e.target && e.target.id === "screenshot-modal") {
    closeScreenshotModal();
  }
}

function prevHistoryPage() {
  if (historyPage > 1) {
    historyPage--;
    loadHistory();
  }
}

function nextHistoryPage() {
  historyPage++;
  loadHistory();
}

async function clearHistory() {
  if (!API.token) return;
  if (!confirm("Are you sure you want to clear your Supabase gesture history?")) return;
  try {
    await API.request("/api/history/clear", { method: "DELETE" });
    historyPage = 1;
    loadHistory();
  } catch (err) {
    alert("Failed to clear history: " + err.message);
  }
}

// ====================================================================
// SETTINGS
// ====================================================================

async function loadSettings() {
  try {
    const sys = await API.request("/api/engine/system_info");
    setElemText("sys-platform", sys.platform);
    setElemText("sys-display", sys.display_server);
    setElemText("sys-db-type", sys.database.type);
    setElemText("sys-db-status", sys.database.connected ? "Connected (Ready)" : "In-Memory Fallback");
    setElemText("sys-cloud-url", sys.database.url);

    const monList = document.getElementById("sys-monitors-list");
    if (monList) {
      monList.innerHTML = sys.monitors.map((m, i) =>
        `<div>Monitor ${i + 1}: ${m[2]}x${m[3]} at offset (${m[0]}, ${m[1]})</div>`
      ).join("");
    }
  } catch (err) {
    console.error("Failed to load settings", err);
  }
}

// ====================================================================
// USER PROFILE & PASSWORD MANAGEMENT
// ====================================================================

async function loadProfile() {
  if (!API.token) return;
  try {
    const profile = await API.request("/api/auth/me");
    setElemText("prof-name", profile.name);
    setElemText("prof-email", profile.email);
    setElemText("prof-created", profile.created_at ? new Date(profile.created_at).toLocaleDateString() : "Active");
    setElemText("prof-actions", profile.total_actions || 0);

    const editName = document.getElementById("edit-full-name");
    if (editName) editName.value = profile.name;
  } catch (err) {
    console.error("Failed to load profile", err);
  }
}

async function handleUpdateProfile(e) {
  e.preventDefault();
  const full_name = document.getElementById("edit-full-name").value.trim();
  const banner = document.getElementById("update-profile-banner");
  banner.className = "alert-banner";

  try {
    const res = await API.request("/api/auth/profile", {
      method: "PUT",
      body: JSON.stringify({ full_name })
    });
    banner.textContent = res.message;
    banner.className = "alert-banner success";
    if (API.user) {
      API.user.name = full_name;
      API.setAuth(API.token, API.user);
      updateUserUI();
    }
    loadProfile();
  } catch (err) {
    banner.textContent = err.message;
    banner.className = "alert-banner error";
  }
}

async function handleChangePassword(e) {
  e.preventDefault();
  const new_password = document.getElementById("new-password").value;
  const confirm_new_password = document.getElementById("conf-new-password").value;
  const banner = document.getElementById("change-pass-banner");

  banner.className = "alert-banner";
  if (new_password !== confirm_new_password) {
    banner.textContent = "New passwords do not match.";
    banner.className = "alert-banner error";
    return;
  }
  if (new_password.length < 6) {
    banner.textContent = "Password must be at least 6 characters long.";
    banner.className = "alert-banner error";
    return;
  }

  try {
    await API.request("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ new_password, confirm_new_password })
    });
    banner.textContent = "Password updated successfully.";
    banner.className = "alert-banner success";
    document.getElementById("change-pass-form").reset();
  } catch (err) {
    banner.textContent = err.message;
    banner.className = "alert-banner error";
  }
}

// ====================================================================
// INITIAL BOOTSTRAP
// ====================================================================

window.addEventListener("DOMContentLoaded", async () => {
  // Purge any legacy persistent tokens from localStorage
  localStorage.removeItem("vm_token");
  localStorage.removeItem("vm_user");

  try {
    const sys = await fetch("/api/engine/system_info").then(r => r.json());
    const storedInstance = sessionStorage.getItem("vm_instance_id");

    // Case 1 (Fresh start) & Case 4 (Server restart): Instance ID mismatch or absent
    if (!storedInstance || storedInstance !== sys.instance_id) {
      API.clearSession();
      showAuthScreen();
      return;
    }

    // Case 2: Browser refresh during the active server session
    if (API.token) {
      try {
        const me = await API.request("/api/auth/me");
        if (me && me.id) {
          API.user = me;
          sessionStorage.setItem("vm_user", JSON.stringify(me));
          showAppShell();
          return;
        }
      } catch (err) {
        console.warn("Stored session validation failed:", err);
      }
    }

    // Fallback if token missing or validation failed
    API.clearSession();
    showAuthScreen();
  } catch (err) {
    console.error("System bootstrap check failed:", err);
    showAuthScreen();
  }
});
