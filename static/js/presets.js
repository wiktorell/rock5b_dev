/**
 * presets.js — preset library: list, activate, deactivate, delete, edit
 */

let _presets = [];

// ── Load presets from server ───────────────────────────────────────────────────
async function presetsLoad() {
  try {
    _presets = await apiGet("/api/presets");
    _renderGrid();
  } catch (e) {
    console.error("presetsLoad:", e);
  }
}

// ── Render the preset card grid ───────────────────────────────────────────────
function _renderGrid() {
  const grid = document.getElementById("presetsGrid");
  grid.innerHTML = "";
  const activeId = getActivePresetId();

  for (const preset of _presets) {
    grid.appendChild(_buildCard(preset, activeId));
  }

  _updateActiveLabel(activeId);
}

function _buildCard(preset, activeId) {
  const card = document.createElement("div");
  card.className = "preset-card" + (preset.id === activeId ? " active-preset" : "");
  card.dataset.id = preset.id;

  // Thumbnail
  const thumbDiv = document.createElement("div");
  thumbDiv.className = "preset-thumb";
  if (preset.has_thumbnail) {
    const img = document.createElement("img");
    img.alt = preset.name;
    img.loading = "lazy";
    // Load thumbnail on demand
    _loadThumb(preset.id).then(b64 => { if (b64) img.src = `data:image/png;base64,${b64}`; });
    thumbDiv.appendChild(img);
  } else {
    const ph = document.createElement("div");
    ph.className = "preset-thumb-placeholder";
    ph.textContent = _typeIcon(preset);
    thumbDiv.appendChild(ph);
  }
  card.appendChild(thumbDiv);

  // Info
  const info = document.createElement("div");
  info.className = "preset-info";

  const nameEl = document.createElement("div");
  nameEl.className = "preset-name";
  nameEl.textContent = preset.name;
  info.appendChild(nameEl);

  if (preset.builtin) {
    const tag = document.createElement("div");
    tag.className = "preset-tag";
    tag.textContent = "Built-in";
    info.appendChild(tag);
  }

  // Actions
  const actions = document.createElement("div");
  actions.className = "preset-actions";

  if (preset.id === activeId) {
    const deactBtn = document.createElement("button");
    deactBtn.className = "btn-sm btn-danger";
    deactBtn.textContent = "Deactivate";
    deactBtn.onclick = () => presetsDeactivate();
    actions.appendChild(deactBtn);
  } else {
    const actBtn = document.createElement("button");
    actBtn.className = "btn-sm btn-primary";
    actBtn.textContent = "Activate";
    actBtn.onclick = () => presetsActivate(preset.id);
    actions.appendChild(actBtn);
  }

  if (!preset.builtin) {
    const editBtn = document.createElement("button");
    editBtn.className = "btn-sm btn-secondary";
    editBtn.textContent = "Edit";
    editBtn.onclick = () => presetsEdit(preset.id);
    actions.appendChild(editBtn);

    const delBtn = document.createElement("button");
    delBtn.className = "btn-sm btn-danger";
    delBtn.textContent = "✕";
    delBtn.title = "Delete";
    delBtn.style.cssText = "flex:0;width:32px;";
    delBtn.onclick = () => presetsDelete(preset.id, preset.name);
    actions.appendChild(delBtn);
  }

  info.appendChild(actions);
  card.appendChild(info);
  return card;
}

async function _loadThumb(presetId) {
  try {
    const data = await apiGet(`/api/presets/${presetId}/thumbnail`);
    return data.thumbnail || null;
  } catch { return null; }
}

function _typeIcon(preset) {
  const types = (preset.elements || []).map(e => e.type);
  if (types.includes("clock"))     return "◷";
  if (types.includes("text"))      return "T";
  if (types.includes("image"))     return "🖼";
  if (types.includes("ellipse"))   return "⬭";
  return "▬";
}

// ── Activate ──────────────────────────────────────────────────────────────────
async function presetsActivate(presetId) {
  try {
    await apiPost(`/api/overlay/activate/${presetId}`, {});
    // State update comes via WebSocket overlay_state event
  } catch (e) {
    alert("Activation failed: " + e);
  }
}

// ── Deactivate ────────────────────────────────────────────────────────────────
async function presetsDeactivate() {
  try {
    await apiPost("/api/overlay/deactivate", {});
  } catch (e) {
    alert("Deactivation failed: " + e);
  }
}

// ── Edit (load into editor tab) ───────────────────────────────────────────────
async function presetsEdit(presetId) {
  try {
    const preset = await apiGet(`/api/presets/${presetId}`);
    // Switch to Editor tab
    document.querySelector(".tab[data-tab='editor']").click();
    // Populate editor
    editorLoadPreset(preset);
    document.getElementById("presetName").value = preset.name + " (copy)";
  } catch (e) {
    alert("Could not load preset: " + e);
  }
}

// ── Delete ────────────────────────────────────────────────────────────────────
async function presetsDelete(presetId, name) {
  if (!confirm(`Delete preset "${name}"?`)) return;
  try {
    await apiDelete(`/api/presets/${presetId}`);
    presetsLoad();
  } catch (e) {
    alert("Delete failed: " + e);
  }
}

// ── Update active highlight (called from app.js overlay_state event) ──────────
function presetsUpdateActiveHighlight(activeId) {
  document.querySelectorAll(".preset-card").forEach(card => {
    card.classList.toggle("active-preset", card.dataset.id === activeId);
  });
  _updateActiveLabel(activeId);
}

function _updateActiveLabel(activeId) {
  const label = document.getElementById("activePresetLabel");
  if (!label) return;
  if (activeId) {
    const p = _presets.find(p => p.id === activeId);
    label.textContent = `Active: ${p ? p.name : activeId}`;
    label.classList.add("has-active");
  } else {
    label.textContent = "No overlay active";
    label.classList.remove("has-active");
  }
}
