#!/usr/bin/env python3
"""
Flask + SocketIO web server for the Rock 5B HDMI Overlay System.
Provides REST API for preset management and overlay activation,
plus WebSocket events for real-time UI sync across browser tabs.
"""

import os
import sys
import logging
import threading
from typing import Optional

from flask import Flask, render_template, request, jsonify, send_from_directory
from flask_socketio import SocketIO, emit

from drm_manager    import DRMOverlayManager
from overlay_engine import OverlayEngine
from hdmi_passthrough import HDMIPassthrough
import preset_store as store

# ── setup ─────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger(__name__)

BASE_DIR   = os.path.dirname(__file__)
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(
    __name__,
    static_folder=os.path.join(BASE_DIR, "static"),
    template_folder=os.path.join(BASE_DIR, "templates"),
)
app.config["SECRET_KEY"] = "rock5b-vop2-overlay"
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# Global singletons (initialized in main)
_drm:       Optional[DRMOverlayManager] = None
_engine:    Optional[OverlayEngine]     = None
_passthrough: Optional[HDMIPassthrough] = None
_drm_ok     = False
_pt_ok      = False


# ── web routes ────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)


# ── REST: status ──────────────────────────────────────────────────────────────

@app.route("/api/status")
def api_status():
    pt_status = _passthrough.status() if _passthrough else "not initialized"
    return jsonify({
        "passthrough": pt_status,
        "passthrough_signal": "gstreamer-bg" not in pt_status,
        "drm": "ready" if _drm_ok else "no output — running in preview mode",
        "drm_available": _drm_ok,
        "overlay": {
            "active":    _engine.is_active()        if _engine else False,
            "preset_id": _engine.active_preset_id() if _engine else None,
        },
    })


# ── REST: presets ─────────────────────────────────────────────────────────────

@app.route("/api/presets", methods=["GET"])
def api_list_presets():
    presets = store.list_presets()
    # Strip large thumbnail from list response for speed; UI fetches on demand
    slim = []
    for p in presets:
        s = {k: v for k, v in p.items() if k != "thumbnail"}
        s["has_thumbnail"] = bool(p.get("thumbnail"))
        slim.append(s)
    return jsonify(slim)


@app.route("/api/presets/<preset_id>", methods=["GET"])
def api_get_preset(preset_id):
    p = store.get_preset(preset_id)
    if p is None:
        return jsonify({"error": "not found"}), 404
    return jsonify(p)


@app.route("/api/presets/<preset_id>/thumbnail", methods=["GET"])
def api_get_thumbnail(preset_id):
    p = store.get_preset(preset_id)
    if p is None:
        return jsonify({"error": "not found"}), 404
    thumb = p.get("thumbnail")
    if not thumb:
        # Generate on demand
        thumb = store.generate_thumbnail(p)
        if thumb:
            p["thumbnail"] = thumb
            if not p.get("builtin"):
                store.save_preset(p)
    return jsonify({"thumbnail": thumb})


@app.route("/api/presets", methods=["POST"])
def api_create_preset():
    data = request.get_json(force=True)
    if not data:
        return jsonify({"error": "no data"}), 400
    saved = store.save_preset(data)
    socketio.emit("presets_updated", {})
    return jsonify(saved), 201


@app.route("/api/presets/<preset_id>", methods=["PUT"])
def api_update_preset(preset_id):
    data = request.get_json(force=True)
    if not data:
        return jsonify({"error": "no data"}), 400
    data["id"] = preset_id
    # Regenerate thumbnail since content changed
    data.pop("thumbnail", None)
    saved = store.save_preset(data)
    socketio.emit("presets_updated", {})
    return jsonify(saved)


@app.route("/api/presets/<preset_id>", methods=["DELETE"])
def api_delete_preset(preset_id):
    ok = store.delete_preset(preset_id)
    if not ok:
        return jsonify({"error": "not found"}), 404
    # Deactivate if this was the active preset
    if _engine and _engine.active_preset_id() == preset_id:
        _engine.deactivate()
        _broadcast_overlay_state()
    socketio.emit("presets_updated", {})
    return jsonify({"success": True})


# ── REST: overlay activation ──────────────────────────────────────────────────

@app.route("/api/overlay/activate/<preset_id>", methods=["POST"])
def api_activate(preset_id):
    preset = store.get_preset(preset_id)
    if preset is None:
        return jsonify({"error": "preset not found"}), 404

    def _do_activate():
        ok = _engine.activate(preset)
        if ok:
            _broadcast_overlay_state()
        else:
            log.error("Failed to activate preset %s", preset_id)

    # Run in thread so HTTP response returns immediately
    threading.Thread(target=_do_activate, daemon=True).start()
    return jsonify({"status": "activating", "preset_id": preset_id})


@app.route("/api/overlay/deactivate", methods=["POST"])
def api_deactivate():
    _engine.deactivate()
    _broadcast_overlay_state()
    return jsonify({"status": "deactivated"})


# ── REST: image upload ────────────────────────────────────────────────────────

@app.route("/api/upload", methods=["POST"])
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "no file"}), 400
    f = request.files["file"]
    if f.filename == "":
        return jsonify({"error": "empty filename"}), 400
    # Only allow images
    allowed = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in allowed:
        return jsonify({"error": "file type not allowed"}), 400
    import uuid
    safe_name = f"{uuid.uuid4()}{ext}"
    path = os.path.join(UPLOAD_DIR, safe_name)
    f.save(path)
    return jsonify({"url": f"/uploads/{safe_name}"})


# ── REST: snapshot ───────────────────────────────────────────────────────────

@app.route("/api/snapshot")
def api_snapshot():
    """
    Capture a single frame from the HDMI input device and return it as JPEG.
    Uses ffmpeg to grab one frame from V4L2 — no streaming, no buffering.
    Falls back to a placeholder if the device is unavailable.
    """
    import subprocess, io
    device = "/dev/video0"

    try:
        result = subprocess.run(
            [
                "ffmpeg", "-loglevel", "error",
                "-f", "v4l2",
                "-i", device,
                "-vframes", "1",
                "-f", "image2",
                "-vcodec", "mjpeg",
                "pipe:1",
            ],
            capture_output=True,
            timeout=8,
        )
        if result.returncode == 0 and len(result.stdout) > 100:
            return app.response_class(
                result.stdout,
                mimetype="image/jpeg",
                headers={"Cache-Control": "no-store"},
            )
    except Exception as e:
        log.warning("Snapshot failed: %s", e)

    # Placeholder — grey image with text (no ffmpeg / no signal)
    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (960, 540), color=(30, 35, 45))
        draw = ImageDraw.Draw(img)
        msg = "No HDMI signal"
        bbox = draw.textbbox((0, 0), msg)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text(((960 - tw) // 2, (540 - th) // 2), msg, fill=(100, 110, 130))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        return app.response_class(
            buf.getvalue(),
            mimetype="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )
    except Exception:
        return jsonify({"error": "snapshot unavailable"}), 503


# ── WebSocket ─────────────────────────────────────────────────────────────────

@socketio.on("connect")
def ws_connect():
    log.debug("WS client connected")
    emit("overlay_state", _overlay_state())


@socketio.on("disconnect")
def ws_disconnect():
    log.debug("WS client disconnected")


def _overlay_state() -> dict:
    return {
        "active":    _engine.is_active()       if _engine else False,
        "preset_id": _engine.active_preset_id() if _engine else None,
    }


def _broadcast_overlay_state():
    socketio.emit("overlay_state", _overlay_state())


# ── startup ───────────────────────────────────────────────────────────────────

def _init_passthrough(device: str, drm_device: str, width: int, height: int, fps: int,
                      connector_name: str = None):
    global _passthrough, _pt_ok
    _passthrough = HDMIPassthrough(device, drm_device=drm_device,
                                   connector_name=connector_name)
    _pt_ok = _passthrough.start(width, height, fps)
    if _pt_ok:
        log.info("HDMI passthrough started: %s", _passthrough.status())
    else:
        log.warning("HDMI passthrough failed — no video input?")


def _init_drm(device: str, width: int, height: int, connector_name: str = None):
    global _drm, _engine, _drm_ok
    _drm = DRMOverlayManager(device, connector_name=connector_name)
    # Pass 0,0 to auto-detect display resolution from active CRTC mode
    _drm_ok = _drm.open(width or 0, height or 0)
    # Always create the engine — it runs in no-op mode if DRM is unavailable
    # so the web UI, preset management and overlay state all work without hardware
    _engine = OverlayEngine(_drm)
    if _drm_ok:
        log.info("DRM overlay manager ready (%dx%d)", _drm.width, _drm.height)
    else:
        log.warning("DRM hardware not available — overlay engine running in no-op mode")


# ── main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Rock 5B HDMI Overlay Server")
    parser.add_argument("--host",        default="0.0.0.0")
    parser.add_argument("--port",        type=int, default=5000)
    parser.add_argument("--drm-device",  default="/dev/dri/card0")
    parser.add_argument("--hdmi-device", default="/dev/video0")
    parser.add_argument("--width",       type=int, default=3840)
    parser.add_argument("--height",      type=int, default=2160)
    parser.add_argument("--fps",         type=int, default=30)
    parser.add_argument("--connector",    default=None,
                        help="DRM connector for app output, e.g. HDMI-A-2")
    parser.add_argument("--no-passthrough", action="store_true",
                        help="Skip HDMI passthrough (useful for testing UI only)")
    parser.add_argument("--no-drm",        action="store_true",
                        help="Skip DRM init (UI preview / demo mode)")
    args = parser.parse_args()

    print("=" * 55)
    print("  Rock 5B HDMI Overlay System")
    print("=" * 55)

    if not args.no_passthrough:
        print(f"  Initializing HDMI passthrough ({args.hdmi_device})...")
        _init_passthrough(args.hdmi_device, args.drm_device, args.width, args.height,
                          args.fps, connector_name=args.connector)

    if not args.no_drm:
        print(f"  Initializing DRM overlay ({args.drm_device})...")
        _init_drm(args.drm_device, args.width, args.height, connector_name=args.connector)

    print(f"\n  Web interface: http://{args.host}:{args.port}")
    print("  Press Ctrl+C to quit.\n")

    try:
        socketio.run(app, host=args.host, port=args.port, debug=False, allow_unsafe_werkzeug=True)
    finally:
        if _engine:
            _engine.deactivate()
        if _passthrough:
            _passthrough.stop()
        if _drm:
            _drm.close()
