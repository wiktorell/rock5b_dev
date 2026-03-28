/**
 * app.js — global init: tabs, WebSocket, overlay state broadcast
 */

// ── Tab routing ───────────────────────────────────────────────────────────────
document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-content").forEach(c => c.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${target}`).classList.add("active");
    if (target === "presets") presetsLoad();
  });
});

// ── WebSocket ─────────────────────────────────────────────────────────────────
const socket = io({ transports: ["websocket", "polling"] });
const connDot = document.getElementById("connDot");

socket.on("connect", () => {
  connDot.classList.add("connected");
});
socket.on("disconnect", () => {
  connDot.classList.remove("connected");
});

socket.on("overlay_state", state => {
  applyOverlayState(state);
});

socket.on("presets_updated", () => {
  // If presets tab is active, reload
  const presetsTab = document.getElementById("tab-presets");
  if (presetsTab.classList.contains("active")) presetsLoad();
});

// ── Global overlay state ──────────────────────────────────────────────────────
let _activePresetId = null;
const overlayBadge = document.getElementById("overlayBadge");

function applyOverlayState(state) {
  _activePresetId = state.active ? state.preset_id : null;
  if (_activePresetId) {
    overlayBadge.textContent = "Overlay active";
    overlayBadge.classList.add("active");
  } else {
    overlayBadge.textContent = "No overlay";
    overlayBadge.classList.remove("active");
  }
  // Refresh presets card highlights if tab is visible
  presetsUpdateActiveHighlight(_activePresetId);
}

function getActivePresetId() { return _activePresetId; }

// ── API helpers ───────────────────────────────────────────────────────────────
async function apiGet(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`GET ${url} → ${r.status}`);
  return r.json();
}

async function apiPost(url, body) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`POST ${url} → ${r.status}`);
  return r.json();
}

async function apiPut(url, body) {
  const r = await fetch(url, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`PUT ${url} → ${r.status}`);
  return r.json();
}

async function apiDelete(url) {
  const r = await fetch(url, { method: "DELETE" });
  if (!r.ok) throw new Error(`DELETE ${url} → ${r.status}`);
  return r.json();
}
