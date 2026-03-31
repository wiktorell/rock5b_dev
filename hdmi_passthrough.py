#!/usr/bin/env python3
"""
HDMI Passthrough for Rock 5B — V4L2 → GStreamer → DRM primary plane (VOP2)
All video data flows directly to the VOP2 primary plane via GStreamer kmssink.
Zero CPU decoding: GStreamer feeds raw frames directly to DRM without software rendering.
"""

import os
import sys
import subprocess
import signal
import time
import logging
from typing import Optional

from drm_manager import find_connected_connector

log = logging.getLogger(__name__)

DEFAULT_WIDTH  = 3840
DEFAULT_HEIGHT = 2160
DEFAULT_FPS    = 30
DEFAULT_DEVICE = "/dev/video0"
LOG_FILE       = "/tmp/hdmi_passthrough.log"


class HDMIPassthrough:
    """
    Manages HDMI input → HDMI Out 1 passthrough.

    GStreamer pipeline (preferred):
        v4l2src → videoconvert → kmssink
        kmssink writes directly to the DRM primary plane — VOP2 handles output.

    FFmpeg fallback:
        ffmpeg -f v4l2 -i /dev/video0 -f fbdev /dev/fb0
    """

    def __init__(
        self,
        input_device: str = DEFAULT_DEVICE,
        drm_device: str = "/dev/dri/card0",
        connector_name: Optional[str] = None,
    ):
        self.input_device     = input_device
        self.drm_device       = drm_device
        self.connector_name   = connector_name
        self.process: Optional[subprocess.Popen] = None
        self.method: Optional[str] = None
        self._log_file = None

    # ── public ────────────────────────────────────────────────────────────────

    def start(
        self,
        width: int  = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        fps: int    = DEFAULT_FPS,
    ) -> bool:
        if not self._gst_available() and not self._ffmpeg_available():
            log.error("Neither GStreamer nor FFmpeg available")
            return False

        no_signal = not os.path.exists(self.input_device)
        if no_signal:
            log.warning("HDMI input device not found (%s) — starting black background so overlay is visible", self.input_device)
            if self._gst_available():
                return self._start_black_background(width, height)
            log.error("GStreamer required for black background fallback")
            return False

        # Auto-detect resolution from source
        detected = self._detect_format()
        if detected:
            width, height, fps = detected
            log.info("Detected input: %dx%d@%dfps", width, height, fps)
        else:
            log.warning("Could not detect input format, using defaults: %dx%d@%d",
                        width, height, fps)

        if self._gst_available():
            log.info("Starting GStreamer passthrough")
            ok = self._start_gstreamer(width, height, fps)
            if not ok:
                log.warning("GStreamer passthrough failed — falling back to black background")
                return self._start_black_background(width, height)
            return ok
        else:
            log.info("Starting FFmpeg passthrough (fallback)")
            return self._start_ffmpeg(width, height, fps)

    def stop(self):
        if not self.process:
            return
        log.info("Stopping %s passthrough", self.method)
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process = None
        self.method  = None
        if self._log_file:
            try:
                self._log_file.close()
            except Exception:
                pass
            self._log_file = None

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def status(self) -> str:
        if not self.process:
            return "stopped"
        return f"running ({self.method})" if self.is_running() else "crashed"

    # ── Black background (no HDMI input) ──────────────────────────────────────

    def _start_black_background(self, width: int, height: int) -> bool:
        """
        Start a GStreamer pipeline that outputs a solid black frame to the DRM
        primary plane via kmssink.  This ensures VOP2 has something on the primary
        plane to composite the overlay on top of, even when there is no HDMI source.
        Uses 5 fps so the pipeline stays alive with minimal CPU.
        """
        w, h = self._detect_display_resolution(width, height)
        log.info("Black background: %dx%d via kmssink", w, h)
        pipeline = [
            "gst-launch-1.0", "-e",
            "videotestsrc", "pattern=black", "is-live=true",
            "!",
            f"video/x-raw,width={w},height={h},framerate=5/1",
            "!",
            "videoconvert",
            "!",
            *self._kmssink_args(),
        ]
        log.info("GStreamer pipeline: %s", " ".join(pipeline))
        return self._launch(pipeline, "gstreamer-bg")

    def _detect_display_resolution(self, fallback_w: int, fallback_h: int):
        """Detect display resolution via modetest, return (w, h)."""
        try:
            r = subprocess.run(
                ["modetest", "-M", "rockchip", "-c"],
                capture_output=True, text=True, timeout=10,
            )
            for line in r.stdout.splitlines():
                # look for lines like  "  1920x1080 60.00 60.00*"
                parts = line.strip().split()
                if parts and "x" in parts[0] and "*" in line:
                    wh = parts[0].split("x")
                    if len(wh) == 2:
                        return int(wh[0]), int(wh[1])
        except Exception as e:
            log.debug("modetest failed: %s", e)

        # /sys/class/drm fallback
        try:
            import glob as _glob
            for modes_file in _glob.glob("/sys/class/drm/*/modes"):
                with open(modes_file) as f:
                    first = f.readline().strip()
                if first and "x" in first:
                    wh = first.split("x")
                    return int(wh[0]), int(wh[1])
        except Exception as e:
            log.debug("/sys/class/drm modes fallback failed: %s", e)

        log.warning("Could not detect display resolution, using %dx%d", fallback_w, fallback_h)
        return fallback_w, fallback_h

    # ── GStreamer ─────────────────────────────────────────────────────────────

    def _kmssink_args(self) -> list:
        """
        Return kmssink element arguments for the GStreamer pipeline.
        Includes connector-id so kmssink targets the same display that has a screen
        physically connected — important on Rock 5B which has two HDMI outputs.
        """
        connector_id, _ = find_connected_connector(self.drm_device,
                                                    connector_name=self.connector_name)
        args = ["kmssink", "driver-name=rockchip", "sync=false"]
        if connector_id is not None:
            args.append(f"connector-id={connector_id}")
            log.info("kmssink will use connector-id=%d", connector_id)
        else:
            log.warning("kmssink connector-id not set — kmssink will pick default")
        return args

    def _start_gstreamer(self, width: int, height: int, fps: int) -> bool:
        """
        GStreamer pipeline that feeds HDMI input to DRM primary plane via kmssink.
        No format caps are specified — GStreamer auto-negotiates with the source,
        so any input (camera, HDMI from PC, etc.) works regardless of resolution or fps.
        videoconvert handles pixel format differences transparently.
        kmssink uses DRM/KMS directly — no X11/Wayland, minimal CPU.
        connector-id targets whichever HDMI output has a display connected.
        """
        pipeline = [
            "gst-launch-1.0", "-e",
            "v4l2src", f"device={self.input_device}",
            "!",
            # No caps filter here — auto-negotiate with whatever the source provides
            "videoconvert",
            "!",
            *self._kmssink_args(),
        ]

        log.info("GStreamer pipeline: %s", " ".join(pipeline))
        return self._launch(pipeline, "gstreamer")

    # ── FFmpeg fallback ───────────────────────────────────────────────────────

    def _start_ffmpeg(self, width: int, height: int, fps: int) -> bool:
        # No -framerate or -video_size — let FFmpeg auto-detect from the V4L2 device
        cmd = [
            "ffmpeg", "-loglevel", "warning",
            "-f", "v4l2",
            "-i", self.input_device,
            "-vf", "format=bgra",
            "-f", "fbdev",
            "/dev/fb0",
        ]
        log.info("FFmpeg command: %s", " ".join(cmd))
        return self._launch(cmd, "ffmpeg")

    # ── helpers ───────────────────────────────────────────────────────────────

    def _launch(self, cmd: list, method: str) -> bool:
        try:
            self._log_file = open(LOG_FILE, "w")
            self.process = subprocess.Popen(
                cmd,
                stdout=self._log_file,
                stderr=subprocess.STDOUT,
            )
            self.method = method
            time.sleep(0.8)
            if self.process.poll() is not None:
                self._log_file.close()
                try:
                    with open(LOG_FILE) as f:
                        tail = f.read()[-800:]
                    log.error("%s failed to start:\n%s", method, tail)
                except Exception:
                    pass
                return False
            log.info("%s passthrough started (PID %d)", method, self.process.pid)
            return True
        except Exception as e:
            log.error("Failed to launch %s: %s", method, e)
            return False

    def _detect_format(self):
        """Query v4l2-ctl for current input format. Returns (w, h, fps) or None."""
        try:
            r = subprocess.run(
                ["v4l2-ctl", "--device", self.input_device, "--get-fmt-video"],
                capture_output=True, text=True, timeout=5,
            )
            if r.returncode != 0:
                return None
            w = h = fps = None
            for line in r.stdout.splitlines():
                if "Width/Height" in line:
                    parts = line.split(":")[1].strip().split("/")
                    w, h = int(parts[0]), int(parts[1])
                elif "Frame rate" in line or "Frames per second" in line:
                    fps = int(float(line.split(":")[1].strip().split(" ")[0]))
            if w and h:
                return w, h, fps or DEFAULT_FPS
        except Exception as e:
            log.debug("v4l2-ctl failed: %s", e)
        return None

    def _gst_available(self) -> bool:
        try:
            r = subprocess.run(["gst-launch-1.0", "--version"],
                               capture_output=True, timeout=5)
            return r.returncode == 0
        except Exception:
            return False

    def _ffmpeg_available(self) -> bool:
        try:
            r = subprocess.run(["ffmpeg", "-version"],
                               capture_output=True, timeout=5)
            return r.returncode == 0
        except Exception:
            return False


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    import argparse
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    parser = argparse.ArgumentParser(description="HDMI Passthrough for Rock 5B")
    parser.add_argument("--device", default=DEFAULT_DEVICE)
    parser.add_argument("--width",  type=int, default=DEFAULT_WIDTH)
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    parser.add_argument("--fps",    type=int, default=DEFAULT_FPS)
    args = parser.parse_args()

    pt = HDMIPassthrough(args.device)

    def _sig(sig, frame):
        print("\nShutting down...")
        pt.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT,  _sig)
    signal.signal(signal.SIGTERM, _sig)

    print(f"Starting HDMI passthrough: {args.device} → HDMI Out 1")
    if not pt.start(args.width, args.height, args.fps):
        sys.exit(1)

    print(f"Status: {pt.status()}")
    print(f"Log:    {LOG_FILE}")
    print("Press Ctrl+C to stop.")

    while pt.is_running():
        time.sleep(1)

    print("Passthrough process exited unexpectedly.")
    sys.exit(1)


if __name__ == "__main__":
    main()
