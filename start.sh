#!/usr/bin/env bash
# start.sh — start the Rock 5B HDMI Overlay System
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -d venv ]; then
  echo "Virtual environment not found. Run ./install.sh first."
  exit 1
fi

source venv/bin/activate

# Switch away from the framebuffer console so GStreamer kmssink can take DRM master.
# VT 7 is unused (no getty) — HDMI goes blank until GStreamer fills it.
sudo chvt 7

# Get local IP for display
IP=$(hostname -I 2>/dev/null | awk '{print $1}' || echo "localhost")

echo "================================================"
echo "  Rock 5B HDMI Overlay System"
echo "================================================"
echo ""
echo "  Web interface: http://${IP}:5000"
echo "  Local access:  http://localhost:5000"
echo ""
echo "  Press Ctrl+C to stop."
echo ""

exec python server.py \
  --host 0.0.0.0 \
  --port 5000 \
  --drm-device /dev/dri/card0 \
  --hdmi-device /dev/video0 \
  --width 1920 \
  --height 1080 \
  --fps 30 \
  "$@"
