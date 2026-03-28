/**
 * editor.js — drag-and-drop canvas overlay editor
 *
 * Coordinate system: all positions and sizes are stored as 0–100 percentages
 * relative to the 3840×2160 canvas, matching what preset_store.py expects
 * (it stores 0.0–1.0 fractions, so we divide by 100 when saving).
 */

let _elements = [];     // {id, type, x, y, w, h, content, styles}
let _selected = null;   // element id
let _nextId   = 1;

const canvas = document.getElementById("editorCanvas");

// ── Mobile drawer helpers ─────────────────────────────────────────────────────
function togglePropsDrawer() {
  const panel    = document.getElementById("propsPanel");
  const backdrop = document.getElementById("propsBackdrop");
  if (panel.classList.contains("drawer-open")) {
    closePropsDrawer();
  } else {
    panel.classList.add("drawer-open");
    backdrop.classList.add("open");
  }
}
function closePropsDrawer() {
  document.getElementById("propsPanel").classList.remove("drawer-open");
  document.getElementById("propsBackdrop").classList.remove("open");
}
function _showPropsToggle(visible) {
  const btn = document.getElementById("propsToggle");
  if (!btn) return;
  btn.classList.toggle("hidden", !visible);
}

// ── Toolbox drag-start (desktop) + tap-to-add (mobile) ───────────────────────
document.querySelectorAll(".tool-item").forEach(item => {
  // Desktop: HTML5 drag
  item.addEventListener("dragstart", e => {
    e.dataTransfer.setData("tool-type", item.dataset.type);
  });

  // Mobile / touch: tap to add element at canvas center
  item.addEventListener("click", () => {
    if (window.matchMedia("(pointer: coarse)").matches ||
        window.innerWidth <= 900) {
      _addElementAt(item.dataset.type, 35, 35);
    }
  });
});

// ── Canvas drop (desktop drag-and-drop) ──────────────────────────────────────
function editorDrop(e) {
  e.preventDefault();
  const type = e.dataTransfer.getData("tool-type");
  if (!type) return;

  const rect = canvas.getBoundingClientRect();
  const xPct = ((e.clientX - rect.left) / rect.width)  * 100;
  const yPct = ((e.clientY - rect.top)  / rect.height) * 100;

  _addElementAt(type, xPct, yPct);
}

// ── Add element at canvas % position (used by both drop and tap) ──────────────
function _addElementAt(type, xPct, yPct) {
  const defaults = _elementDefaults(type);
  const el = {
    id:      `el_${_nextId++}`,
    type,
    x:       Math.min(90, Math.max(0, xPct - defaults.w / 2)),
    y:       Math.min(90, Math.max(0, yPct - defaults.h / 2)),
    w:       defaults.w,
    h:       defaults.h,
    content: defaults.content,
    styles:  { ...defaults.styles },
  };
  _elements.push(el);
  _renderCanvasEl(el);
  _selectEl(el.id);
}

function _elementDefaults(type) {
  switch (type) {
    case "text":
      return { w: 30, h: 8, content: "Text", styles: { color: "#ffffff", fontSize: "64px", fontWeight: "bold", fontFamily: "sans-serif" } };
    case "rectangle":
      return { w: 20, h: 10, content: "", styles: { background: "rgba(0,80,200,0.80)", borderRadius: "6px" } };
    case "ellipse":
      return { w: 15, h: 10, content: "", styles: { background: "rgba(0,180,80,0.75)", borderRadius: "50%" } };
    case "clock":
      return { w: 22, h: 7, content: "", styles: { color: "#ffffff", fontSize: "64px", fontFamily: "monospace", fontWeight: "bold" } };
    case "image":
      return { w: 20, h: 12, content: "", styles: { objectFit: "contain" } };
    default:
      return { w: 20, h: 10, content: "", styles: {} };
  }
}

// ── Render a single canvas element div ────────────────────────────────────────
function _renderCanvasEl(el) {
  const div = document.createElement("div");
  div.className = "canvas-el";
  div.dataset.id = el.id;
  _applyElStyles(div, el);

  // Content / label
  if (el.type === "text")      div.textContent = el.content;
  else if (el.type === "clock") div.textContent = _clockStr();
  else if (el.type === "image") {
    const img = document.createElement("img");
    img.src = el.styles.src || "";
    img.style.cssText = "width:100%;height:100%;object-fit:contain;pointer-events:none;";
    div.appendChild(img);
  }

  // Resize handle
  const rh = document.createElement("div");
  rh.className = "resize-handle";
  rh.addEventListener("mousedown", e => {
    _selectEl(el.id);
    _startResize(e, el.id);
  });
  div.appendChild(rh);

  // Click to select
  div.addEventListener("mousedown", e => {
    if (e.target === rh) return;
    e.stopPropagation();
    _startDrag(e, el.id);
    _selectEl(el.id);
  });

  canvas.appendChild(div);
}

function _applyElStyles(div, el) {
  div.style.left    = `${el.x}%`;
  div.style.top     = `${el.y}%`;
  div.style.width   = `${el.w}%`;
  div.style.height  = `${el.h}%`;

  const s = el.styles;
  if (s.color)        div.style.color        = s.color;
  if (s.background)   div.style.background   = s.background;
  if (s.fontSize)     div.style.fontSize     = s.fontSize;
  if (s.fontWeight)   div.style.fontWeight   = s.fontWeight;
  if (s.fontFamily)   div.style.fontFamily   = s.fontFamily;
  if (s.borderRadius) div.style.borderRadius = s.borderRadius;
  if (s.letterSpacing)div.style.letterSpacing= s.letterSpacing;
}

function _refreshCanvasEl(elId) {
  const el  = _elements.find(e => e.id === elId);
  const div = canvas.querySelector(`[data-id="${elId}"]`);
  if (!el || !div) return;
  _applyElStyles(div, el);
  if (el.type === "text")       div.childNodes[0] && (div.childNodes[0].nodeValue = el.content);
  else if (el.type === "clock") div.childNodes[0] && (div.childNodes[0].nodeValue = _clockStr());
  else if (el.type === "image") {
    const img = div.querySelector("img");
    if (img && el.styles.src) img.src = el.styles.src;
  }
}

function _clockStr() {
  const now = new Date();
  return now.toTimeString().slice(0, 8);
}

// ── Selection ─────────────────────────────────────────────────────────────────
function _selectEl(id) {
  _selected = id;
  document.querySelectorAll(".canvas-el").forEach(d => d.classList.remove("selected"));
  const div = canvas.querySelector(`[data-id="${id}"]`);
  if (div) div.classList.add("selected");
  _updatePropsPanel();
  _showPropsToggle(!!id);   // show "Properties" button on mobile when something is selected
}

function editorDeleteSelected() {
  if (!_selected) return;
  _elements = _elements.filter(e => e.id !== _selected);
  const div = canvas.querySelector(`[data-id="${_selected}"]`);
  if (div) div.remove();
  _selected = null;
  closePropsDrawer();
  _showPropsToggle(false);
  _updatePropsPanel();
}

function editorClearCanvas() {
  _elements = [];
  _selected = null;
  canvas.querySelectorAll(".canvas-el").forEach(d => d.remove());
  closePropsDrawer();
  _showPropsToggle(false);
  _updatePropsPanel();
}

// ── Drag to move ──────────────────────────────────────────────────────────────
let _drag = null;

function _startDrag(e, id) {
  e.preventDefault();
  const el   = _elements.find(el => el.id === id);
  const rect = canvas.getBoundingClientRect();
  _drag = {
    id,
    startMouseX: e.clientX,
    startMouseY: e.clientY,
    startElX:    el.x,
    startElY:    el.y,
    scaleX:      100 / rect.width,
    scaleY:      100 / rect.height,
  };
  document.body.style.cursor = "grabbing";
}

document.addEventListener("mousemove", e => {
  if (!_drag) return;
  const dx = (e.clientX - _drag.startMouseX) * _drag.scaleX;
  const dy = (e.clientY - _drag.startMouseY) * _drag.scaleY;
  const el = _elements.find(el => el.id === _drag.id);
  el.x = Math.min(100, Math.max(0, _drag.startElX + dx));
  el.y = Math.min(100, Math.max(0, _drag.startElY + dy));
  _refreshCanvasEl(el.id);
  _updatePropsPanel();
});

document.addEventListener("mouseup", () => { _drag = null; document.body.style.cursor = ""; });

// ── Resize ────────────────────────────────────────────────────────────────────
let _resize = null;

function _startResize(e, id) {
  e.preventDefault();
  e.stopPropagation();
  const el   = _elements.find(el => el.id === id);
  const rect = canvas.getBoundingClientRect();
  _resize = {
    id,
    startMouseX: e.clientX,
    startMouseY: e.clientY,
    startW:      el.w,
    startH:      el.h,
    scaleX:      100 / rect.width,
    scaleY:      100 / rect.height,
  };
}

document.addEventListener("mousemove", e => {
  if (!_resize) return;
  const dx = (e.clientX - _resize.startMouseX) * _resize.scaleX;
  const dy = (e.clientY - _resize.startMouseY) * _resize.scaleY;
  const el = _elements.find(el => el.id === _resize.id);
  el.w = Math.max(2, _resize.startW + dx);
  el.h = Math.max(2, _resize.startH + dy);
  _refreshCanvasEl(el.id);
  _updatePropsPanel();
});

document.addEventListener("mouseup", () => { _resize = null; });

// ── Touch support for move and resize ─────────────────────────────────────────
function _touchToMouse(touch, canvasRect) {
  return {
    clientX: touch.clientX,
    clientY: touch.clientY,
    _scaleX: 100 / canvasRect.width,
    _scaleY: 100 / canvasRect.height,
  };
}

canvas.addEventListener("touchstart", e => {
  if (e.touches.length !== 1) return;
  const touch = e.touches[0];
  const target = touch.target.closest(".canvas-el");
  if (!target) return;
  const id = target.dataset.id;
  if (!id) return;

  const isResize = touch.target.classList.contains("resize-handle");
  const el   = _elements.find(el => el.id === id);
  const rect = canvas.getBoundingClientRect();

  if (isResize) {
    e.preventDefault();
    _selectEl(id);
    _resize = {
      id,
      startMouseX: touch.clientX,
      startMouseY: touch.clientY,
      startW:      el.w,
      startH:      el.h,
      scaleX:      100 / rect.width,
      scaleY:      100 / rect.height,
    };
  } else {
    e.preventDefault();
    _drag = {
      id,
      startMouseX: touch.clientX,
      startMouseY: touch.clientY,
      startElX:    el.x,
      startElY:    el.y,
      scaleX:      100 / rect.width,
      scaleY:      100 / rect.height,
    };
    _selectEl(id);
  }
}, { passive: false });

canvas.addEventListener("touchmove", e => {
  if (e.touches.length !== 1) return;
  const touch = e.touches[0];

  if (_drag) {
    e.preventDefault();
    const dx = (touch.clientX - _drag.startMouseX) * _drag.scaleX;
    const dy = (touch.clientY - _drag.startMouseY) * _drag.scaleY;
    const el = _elements.find(el => el.id === _drag.id);
    el.x = Math.min(100, Math.max(0, _drag.startElX + dx));
    el.y = Math.min(100, Math.max(0, _drag.startElY + dy));
    _refreshCanvasEl(el.id);
    _updatePropsPanel();
  } else if (_resize) {
    e.preventDefault();
    const dx = (touch.clientX - _resize.startMouseX) * _resize.scaleX;
    const dy = (touch.clientY - _resize.startMouseY) * _resize.scaleY;
    const el = _elements.find(el => el.id === _resize.id);
    el.w = Math.max(2, _resize.startW + dx);
    el.h = Math.max(2, _resize.startH + dy);
    _refreshCanvasEl(el.id);
    _updatePropsPanel();
  }
}, { passive: false });

canvas.addEventListener("touchend", () => { _drag = null; _resize = null; });

// ── Properties panel ──────────────────────────────────────────────────────────
function _updatePropsPanel() {
  const el = _elements.find(e => e.id === _selected);
  const empty = document.getElementById("propsEmpty");
  const form  = document.getElementById("propsForm");

  if (!el) {
    empty.classList.remove("hidden");
    form.classList.add("hidden");
    return;
  }
  empty.classList.add("hidden");
  form.classList.remove("hidden");

  document.getElementById("propType").textContent = el.type;
  document.getElementById("propX").value = el.x.toFixed(1);
  document.getElementById("propY").value = el.y.toFixed(1);
  document.getElementById("propW").value = el.w.toFixed(1);
  document.getElementById("propH").value = el.h.toFixed(1);

  // Content
  const contentGroup = document.getElementById("propContentGroup");
  if (el.type === "text") {
    contentGroup.classList.remove("hidden");
    document.getElementById("propContent").value = el.content || "";
  } else {
    contentGroup.classList.add("hidden");
  }

  // Color (for text/clock)
  const colorGroup = document.getElementById("propColorGroup");
  if (["text", "clock"].includes(el.type)) {
    colorGroup.classList.remove("hidden");
    document.getElementById("propColor").value = _cssColorToHex(el.styles.color || "#ffffff");
  } else {
    colorGroup.classList.add("hidden");
  }

  // Background
  const bgParsed = _parseBgColor(el.styles.background);
  document.getElementById("propBg").value = bgParsed.hex;
  document.getElementById("propBgAlpha").value = Math.round(bgParsed.alpha * 100);
  document.getElementById("propBgAlphaVal").textContent = Math.round(bgParsed.alpha * 100) + "%";

  // Font
  const fontGroup       = document.getElementById("propFontGroup");
  const fontWeightGroup = document.getElementById("propFontWeightGroup");
  if (["text", "clock"].includes(el.type)) {
    fontGroup.classList.remove("hidden");
    fontWeightGroup.classList.remove("hidden");
    document.getElementById("propFontSize").value   = parseInt(el.styles.fontSize || "64") || 64;
    document.getElementById("propFontWeight").value = el.styles.fontWeight || "bold";
  } else {
    fontGroup.classList.add("hidden");
    fontWeightGroup.classList.add("hidden");
  }

  // Border radius
  document.getElementById("propRadius").value = parseInt(el.styles.borderRadius || "0") || 0;

  // Image
  const imageGroup = document.getElementById("propImageGroup");
  if (el.type === "image") {
    imageGroup.classList.remove("hidden");
    document.getElementById("propImageSrc").value = el.styles.src || "";
  } else {
    imageGroup.classList.add("hidden");
  }
}

function propChanged() {
  const el = _elements.find(e => e.id === _selected);
  if (!el) return;

  el.x = parseFloat(document.getElementById("propX").value) || 0;
  el.y = parseFloat(document.getElementById("propY").value) || 0;
  el.w = parseFloat(document.getElementById("propW").value) || 10;
  el.h = parseFloat(document.getElementById("propH").value) || 5;

  if (el.type === "text") {
    el.content = document.getElementById("propContent").value;
  }

  if (["text", "clock"].includes(el.type)) {
    el.styles.color = document.getElementById("propColor").value;
    el.styles.fontSize   = document.getElementById("propFontSize").value + "px";
    el.styles.fontWeight = document.getElementById("propFontWeight").value;
  }

  const bgHex   = document.getElementById("propBg").value;
  const bgAlpha = parseInt(document.getElementById("propBgAlpha").value) / 100;
  document.getElementById("propBgAlphaVal").textContent = Math.round(bgAlpha * 100) + "%";
  const rgb = _hexToRgb(bgHex);
  el.styles.background = `rgba(${rgb.r},${rgb.g},${rgb.b},${bgAlpha.toFixed(2)})`;

  const radius = parseInt(document.getElementById("propRadius").value) || 0;
  el.styles.borderRadius = el.type === "ellipse" ? "50%" : `${radius}px`;

  if (el.type === "image") {
    el.styles.src = document.getElementById("propImageSrc").value;
  }

  _refreshCanvasEl(el.id);
}

// ── Image upload ──────────────────────────────────────────────────────────────
async function editorUploadImage(input) {
  if (!input.files.length) return;
  const fd = new FormData();
  fd.append("file", input.files[0]);
  try {
    const r = await fetch("/api/upload", { method: "POST", body: fd });
    const data = await r.json();
    if (data.url) {
      document.getElementById("propImageSrc").value = data.url;
      propChanged();
    }
  } catch (e) {
    alert("Upload failed: " + e);
  }
}

// ── Save as preset ────────────────────────────────────────────────────────────
async function editorSavePreset() {
  const name = document.getElementById("presetName").value.trim();
  if (!name) { alert("Enter a preset name first."); return; }
  if (_elements.length === 0) { alert("Canvas is empty — add some elements first."); return; }

  const preset = {
    name,
    elements: _elements.map(el => ({
      id:      el.id,
      type:    el.type,
      x:       el.x / 100,    // → 0.0–1.0 fraction
      y:       el.y / 100,
      width:   el.w / 100,
      height:  el.h / 100,
      content: el.content || "",
      styles:  { ...el.styles },
    })),
  };

  try {
    await apiPost("/api/presets", preset);
    document.getElementById("presetName").value = "";
    alert(`Preset "${name}" saved!`);
  } catch (e) {
    alert("Save failed: " + e);
  }
}

// ── Load a preset into the editor ────────────────────────────────────────────
function editorLoadPreset(preset) {
  editorClearCanvas();
  for (const el of preset.elements || []) {
    const edEl = {
      id:      el.id || `el_${_nextId++}`,
      type:    el.type,
      x:       (el.x || 0) * 100,
      y:       (el.y || 0) * 100,
      w:       (el.width  || 0.1) * 100,
      h:       (el.height || 0.05) * 100,
      content: el.content || "",
      styles:  { ...(el.styles || {}) },
    };
    _elements.push(edEl);
    _renderCanvasEl(edEl);
  }
}

// ── Color helpers ─────────────────────────────────────────────────────────────
function _hexToRgb(hex) {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return { r, g, b };
}

function _cssColorToHex(color) {
  if (!color) return "#ffffff";
  if (color.startsWith("#")) return color.length === 7 ? color : "#ffffff";
  const m = color.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
  if (!m) return "#ffffff";
  return "#" + [m[1], m[2], m[3]].map(n => parseInt(n).toString(16).padStart(2, "0")).join("");
}

function _parseBgColor(bg) {
  if (!bg) return { hex: "#000000", alpha: 0 };
  const m = bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
  if (!m) return { hex: "#000000", alpha: 0 };
  const hex = "#" + [m[1], m[2], m[3]].map(n => parseInt(n).toString(16).padStart(2, "0")).join("");
  const alpha = m[4] !== undefined ? parseFloat(m[4]) : 1;
  return { hex, alpha };
}

// ── Snapshot background ───────────────────────────────────────────────────────
async function editorSnapshot() {
  const btn = document.getElementById("snapshotBtn");
  btn.textContent = "⏳ Capturing…";
  btn.disabled = true;
  try {
    // Cache-bust so the browser always fetches a fresh frame
    const url = `/api/snapshot?t=${Date.now()}`;
    canvas.style.backgroundImage = `url('${url}')`;
    canvas.style.backgroundSize  = "100% 100%";
    canvas.style.backgroundRepeat = "no-repeat";
    // Wait for image to load before re-enabling button
    await new Promise((resolve, reject) => {
      const img = new Image();
      img.onload  = resolve;
      img.onerror = reject;
      img.src = url;
    });
    document.getElementById("clearBgBtn").classList.remove("hidden");
  } catch {
    alert("Could not capture snapshot — is the HDMI input connected?");
    canvas.style.backgroundImage = "";
  } finally {
    btn.textContent = "📷 Snapshot";
    btn.disabled = false;
  }
}

function editorClearBackground() {
  canvas.style.backgroundImage = "";
  document.getElementById("clearBgBtn").classList.add("hidden");
}

// ── Clock tick ────────────────────────────────────────────────────────────────
setInterval(() => {
  _elements.filter(e => e.type === "clock").forEach(el => {
    const div = canvas.querySelector(`[data-id="${el.id}"]`);
    if (div) {
      const tn = div.querySelector(".resize-handle");
      // Update text node (first child)
      for (const node of div.childNodes) {
        if (node.nodeType === Node.TEXT_NODE) {
          node.nodeValue = _clockStr();
          break;
        }
      }
    }
  });
}, 1000);
