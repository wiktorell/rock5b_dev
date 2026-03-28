#!/usr/bin/env bash
# install.sh — Rock 5B HDMI Overlay System setup
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=== Rock 5B HDMI Overlay System — Install ==="
echo ""

# ── System dependencies ────────────────────────────────────────────────────────
echo "[1/5] Installing system packages..."
sudo apt-get update -q
sudo apt-get install -y \
  libdrm-dev libdrm2 \
  v4l-utils \
  gstreamer1.0-tools \
  gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad \
  gstreamer1.0-rockchip \
  python3-dev python3-pip python3-venv \
  curl

echo ""

# ── Python virtual environment ────────────────────────────────────────────────
echo "[2/5] Creating Python virtual environment..."
python3 -m venv venv
source venv/bin/activate

echo ""

# ── Python packages ───────────────────────────────────────────────────────────
echo "[3/5] Installing Python packages..."
pip install --upgrade pip -q
pip install -r requirements.txt

echo ""

# ── Playwright + Chromium ─────────────────────────────────────────────────────
echo "[4/5] Installing Playwright Chromium (used for HTML→RGBA rendering)..."
python -m playwright install chromium
python -m playwright install-deps chromium || true   # may need sudo on first run

echo ""

# ── Permissions & directories ─────────────────────────────────────────────────
echo "[5/5] Configuring permissions and directories..."
sudo usermod -aG video,render "$USER" 2>/dev/null || true
mkdir -p presets uploads

chmod +x install.sh start.sh 2>/dev/null || true

echo ""
echo "=== Installation complete! ==="
echo ""
echo "  Start the system:"
echo "    ./start.sh"
echo ""
echo "  Or with options:"
echo "    source venv/bin/activate"
echo "    python server.py --help"
echo ""
echo "NOTE: If this is your first time adding yourself to 'video' and 'render'"
echo "      groups, you may need to log out and back in for the change to take effect."
