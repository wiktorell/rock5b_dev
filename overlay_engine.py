#!/usr/bin/env python3
"""
Overlay Engine — Playwright HTML → RGBA → VOP2 DRM overlay plane.

On preset activation:
  1. generate_html(preset) builds a transparent HTML page at 3840×2160
  2. Playwright (headless Chromium) renders it and returns RGBA bytes
  3. DRMOverlayManager writes ARGB8888 into the mmap'd DRM framebuffer
  4. VOP2 hardware reads the buffer every frame — zero ongoing CPU cost

For presets containing a 'clock' element, a background thread re-renders
every second so the clock stays current. All other presets render once only.
"""

import logging
import threading
import time
from datetime import datetime
from typing import Optional

from drm_manager import DRMOverlayManager
from preset_store import generate_html, has_clock

log = logging.getLogger(__name__)

class OverlayEngine:
    """
    High-level engine: activate/deactivate HTML presets on the VOP2 overlay plane.
    """

    def __init__(self, drm: DRMOverlayManager):
        self._drm     = drm
        self._active  = False
        self._preset: Optional[dict] = None
        self._lock    = threading.Lock()
        self._clock_thread: Optional[threading.Thread] = None
        self._stop_clock = threading.Event()

    # ── public ────────────────────────────────────────────────────────────────

    def activate(self, preset: dict) -> bool:
        """
        Render preset HTML via Playwright and push pixels to VOP2 overlay plane.
        Returns True on success.
        """
        with self._lock:
            self._stop_clock.set()                    # stop previous clock loop
            if self._clock_thread:
                self._clock_thread.join(timeout=3)
            self._stop_clock.clear()

            self._preset = preset
            ok = self._render_and_push(preset)
            if not ok:
                return False
            self._active = True

            # If preset has a clock element, start re-render loop
            if has_clock(preset):
                self._stop_clock.clear()
                self._clock_thread = threading.Thread(
                    target=self._clock_loop,
                    args=(preset,),
                    daemon=True,
                )
                self._clock_thread.start()
                log.info("Clock re-render loop started")

            return True

    def deactivate(self) -> bool:
        """Clear the overlay plane — transparent → VOP2 shows clean video."""
        with self._lock:
            self._stop_clock.set()
            if self._clock_thread:
                self._clock_thread.join(timeout=3)
            self._clock_thread = None
            self._preset = None
            self._active = False
            return self._drm.clear_overlay()

    def is_active(self) -> bool:
        return self._active

    def active_preset_id(self) -> Optional[str]:
        return self._preset.get("id") if self._preset else None

    # ── internal ──────────────────────────────────────────────────────────────

    def _render_and_push(self, preset: dict, now: Optional[datetime] = None) -> bool:
        """
        Render preset HTML with Playwright at the actual display resolution,
        convert to ARGB8888, write into DRM framebuffer.
        Playwright is launched and torn down each time to avoid memory accumulation.
        """
        width  = self._drm.width
        height = self._drm.height
        html = generate_html(preset, now=now, width=width, height=height)
        try:
            rgba = _playwright_render(html, width, height)
        except Exception as e:
            log.error("Playwright render failed: %s", e)
            return False

        ok = self._drm.write_overlay(rgba)
        if ok:
            log.debug("Overlay pushed: preset=%s", preset.get("name"))
        return ok

    def _clock_loop(self, preset: dict):
        """Re-render every second to update clock elements."""
        while not self._stop_clock.is_set():
            self._stop_clock.wait(timeout=1.0)
            if self._stop_clock.is_set():
                break
            with self._lock:
                if self._preset is not preset:
                    break
                self._render_and_push(preset, now=datetime.now())


def _playwright_render(html: str, width: int, height: int) -> bytes:
    """
    Launch headless Chromium, render html at width×height,
    return raw RGBA bytes (width * height * 4).
    """
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",          # GPU rendering not needed; VOP2 handles compositing
            ]
        )
        page = browser.new_page(
            viewport={"width": width, "height": height}
        )
        page.set_content(html, wait_until="domcontentloaded")

        # Screenshot as PNG then decode to raw RGBA
        png_bytes = page.screenshot(
            type="png",
            full_page=False,
            clip={"x": 0, "y": 0, "width": width, "height": height},
        )
        browser.close()

    return _png_to_rgba(png_bytes)


def _png_to_rgba(png_bytes: bytes) -> bytes:
    """Decode PNG bytes → raw RGBA bytes using Pillow."""
    from PIL import Image
    import io
    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    return img.tobytes()  # R,G,B,A interleaved


# ── CLI test ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse, sys
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser()
    parser.add_argument("--test",   action="store_true")
    parser.add_argument("--device", default="/dev/dri/card0")
    args = parser.parse_args()

    if not args.test:
        print("Run with --test")
        sys.exit(0)

    drm = DRMOverlayManager(args.device)
    if not drm.open(WIDTH, HEIGHT):
        sys.exit(1)

    engine = OverlayEngine(drm)

    test_preset = {
        "id": "test",
        "name": "Test overlay",
        "elements": [
            {
                "id": "bg",
                "type": "rectangle",
                "x": 0.0, "y": 0.0,
                "width": 0.35, "height": 0.12,
                "styles": {"background": "rgba(0,80,180,0.80)", "borderRadius": "0"}
            },
            {
                "id": "txt",
                "type": "text",
                "x": 0.01, "y": 0.01,
                "width": 0.33, "height": 0.10,
                "content": "Rock 5B — VOP2 Overlay",
                "styles": {
                    "color": "#ffffff",
                    "fontSize": "80px",
                    "fontWeight": "bold",
                    "fontFamily": "sans-serif",
                }
            },
            {
                "id": "clk",
                "type": "clock",
                "x": 0.01, "y": 0.07,
                "width": 0.20, "height": 0.05,
                "content": "",
                "styles": {
                    "color": "#aaddff",
                    "fontSize": "60px",
                    "fontFamily": "monospace",
                }
            }
        ]
    }

    print("Rendering test overlay (clock updates every second)...")
    if not engine.activate(test_preset):
        print("Failed to activate overlay")
        drm.close()
        sys.exit(1)

    print("Overlay active — VOP2 compositing in hardware. Press Enter to clear.")
    input()
    engine.deactivate()
    print("Overlay cleared.")
    drm.close()
