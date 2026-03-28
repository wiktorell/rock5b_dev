#!/usr/bin/env python3
"""
Preset Store — CRUD for overlay preset JSON files + HTML generation.
Each preset is a JSON file in the presets/ directory.
"""

import os
import json
import uuid
import base64
import logging
from datetime import datetime, timezone
from typing import Optional

log = logging.getLogger(__name__)

PRESETS_DIR = os.path.join(os.path.dirname(__file__), "presets")
DEFAULT_WIDTH  = 3840
DEFAULT_HEIGHT = 2160

# ── Built-in presets ──────────────────────────────────────────────────────────

BUILTIN_PRESETS = [
    {
        "id": "builtin-live",
        "name": "LIVE Badge",
        "builtin": True,
        "elements": [
            {
                "id": "el_bg",
                "type": "rectangle",
                "x": 0.85, "y": 0.04,
                "width": 0.12, "height": 0.07,
                "styles": {
                    "background": "rgba(220,0,0,0.90)",
                    "borderRadius": "8px",
                }
            },
            {
                "id": "el_text",
                "type": "text",
                "x": 0.864, "y": 0.055,
                "width": 0.09, "height": 0.04,
                "content": "● LIVE",
                "styles": {
                    "color": "#ffffff",
                    "fontSize": "64px",
                    "fontFamily": "sans-serif",
                    "fontWeight": "bold",
                    "letterSpacing": "4px",
                }
            }
        ]
    },
    {
        "id": "builtin-lower-third",
        "name": "Lower Third",
        "builtin": True,
        "elements": [
            {
                "id": "el_bar",
                "type": "rectangle",
                "x": 0.0, "y": 0.82,
                "width": 0.55, "height": 0.10,
                "styles": {
                    "background": "rgba(15,30,80,0.88)",
                }
            },
            {
                "id": "el_accent",
                "type": "rectangle",
                "x": 0.0, "y": 0.82,
                "width": 0.006, "height": 0.10,
                "styles": {
                    "background": "#4f9eff",
                }
            },
            {
                "id": "el_title",
                "type": "text",
                "x": 0.015, "y": 0.84,
                "width": 0.50, "height": 0.05,
                "content": "Name Surname",
                "styles": {
                    "color": "#ffffff",
                    "fontSize": "72px",
                    "fontFamily": "sans-serif",
                    "fontWeight": "bold",
                }
            },
            {
                "id": "el_sub",
                "type": "text",
                "x": 0.015, "y": 0.885,
                "width": 0.50, "height": 0.03,
                "content": "Title / Organization",
                "styles": {
                    "color": "#4f9eff",
                    "fontSize": "48px",
                    "fontFamily": "sans-serif",
                }
            }
        ]
    },
    {
        "id": "builtin-clock",
        "name": "Clock",
        "builtin": True,
        "elements": [
            {
                "id": "el_bg",
                "type": "rectangle",
                "x": 0.01, "y": 0.01,
                "width": 0.20, "height": 0.07,
                "styles": {
                    "background": "rgba(0,0,0,0.65)",
                    "borderRadius": "6px",
                }
            },
            {
                "id": "el_clock",
                "type": "clock",
                "x": 0.02, "y": 0.02,
                "width": 0.18, "height": 0.05,
                "content": "",
                "styles": {
                    "color": "#ffffff",
                    "fontSize": "72px",
                    "fontFamily": "monospace",
                    "fontWeight": "bold",
                }
            }
        ]
    },
    {
        "id": "builtin-watermark",
        "name": "Watermark",
        "builtin": True,
        "elements": [
            {
                "id": "el_text",
                "type": "text",
                "x": 0.80, "y": 0.95,
                "width": 0.19, "height": 0.04,
                "content": "© Your Brand",
                "styles": {
                    "color": "rgba(255,255,255,0.45)",
                    "fontSize": "40px",
                    "fontFamily": "sans-serif",
                }
            }
        ]
    },
]


# ── HTML generation ───────────────────────────────────────────────────────────

def generate_html(preset: dict, now: Optional[datetime] = None,
                  width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT) -> str:
    """
    Convert a preset's element list into a full transparent HTML page
    sized to the actual display resolution (width×height).
    The page background is transparent so VOP2 alpha-blends it over the video.
    Element positions are stored as 0.0–1.0 fractions, so they scale
    correctly to any resolution automatically.
    """
    if now is None:
        now = datetime.now()

    elements_html = []
    for el in preset.get("elements", []):
        elements_html.append(_element_to_html(el, now, width, height))

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  html, body {{
    width: {width}px;
    height: {height}px;
    overflow: hidden;
    background: transparent;
  }}
</style>
</head>
<body>
{"".join(elements_html)}
</body>
</html>"""


def _element_to_html(el: dict, now: datetime,
                     width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT) -> str:
    x      = el.get("x", 0)
    y      = el.get("y", 0)
    w      = el.get("width", 0.1)
    h      = el.get("height", 0.05)
    styles = el.get("styles", {})
    etype  = el.get("type", "rectangle")

    # Convert relative (0.0–1.0) → absolute pixels at actual display resolution
    px_x = x * width
    px_y = y * height
    px_w = w * width
    px_h = h * height

    base_style = (
        f"position:absolute;"
        f"left:{px_x:.1f}px;"
        f"top:{px_y:.1f}px;"
        f"width:{px_w:.1f}px;"
        f"height:{px_h:.1f}px;"
        f"overflow:hidden;"
    )

    # Add user-defined styles
    for k, v in styles.items():
        css_key = _camel_to_kebab(k)
        base_style += f"{css_key}:{v};"

    if etype == "text":
        content = el.get("content", "")
        return f'<div style="{base_style}">{content}</div>\n'

    elif etype == "clock":
        time_str = now.strftime("%H:%M:%S")
        return f'<div style="{base_style}">{time_str}</div>\n'

    elif etype == "rectangle":
        return f'<div style="{base_style}"></div>\n'

    elif etype == "ellipse":
        base_style += "border-radius:50%;"
        return f'<div style="{base_style}"></div>\n'

    elif etype == "image":
        src = el.get("src", "")
        return f'<img src="{src}" style="{base_style}object-fit:contain;" />\n'

    return ""


def _camel_to_kebab(name: str) -> str:
    import re
    s = re.sub(r'([A-Z])', r'-\1', name)
    return s.lower().lstrip("-")


def has_clock(preset: dict) -> bool:
    return any(el.get("type") == "clock" for el in preset.get("elements", []))


# ── Thumbnail generation ───────────────────────────────────────────────────────

def generate_thumbnail(preset: dict) -> Optional[str]:
    """
    Render the preset HTML at 960×540 (quarter of 4K) using Playwright
    and return a base64-encoded PNG string. Returns None on failure.
    """
    try:
        from playwright.sync_api import sync_playwright
        html = generate_html(preset)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 960, "height": 540})
            # Scale all pixel values by 0.25 for thumbnail
            scaled_html = html.replace(f"width:{WIDTH}px", "width:960px") \
                              .replace(f"height:{HEIGHT}px", "height:540px")
            # Quick scale: render at 960×540 — elements use absolute px so we
            # inject a CSS transform scale
            wrapped = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8">
<style>
  html,body{{margin:0;padding:0;width:960px;height:540px;overflow:hidden;background:transparent;}}
  #scale-root{{transform:scale(0.25);transform-origin:top left;width:{WIDTH}px;height:{HEIGHT}px;}}
</style></head>
<body><div id="scale-root">{_inner_body(html)}</div></body></html>"""
            page.set_content(wrapped, wait_until="domcontentloaded")
            png_bytes = page.screenshot(type="png")
            browser.close()
        return base64.b64encode(png_bytes).decode()
    except Exception as e:
        log.warning("Thumbnail generation failed: %s", e)
        return None


def _inner_body(html: str) -> str:
    """Extract content between <body> tags."""
    import re
    m = re.search(r'<body>(.*?)</body>', html, re.DOTALL)
    return m.group(1) if m else ""


# ── CRUD ──────────────────────────────────────────────────────────────────────

def _ensure_dir():
    os.makedirs(PRESETS_DIR, exist_ok=True)

def _path(preset_id: str) -> str:
    return os.path.join(PRESETS_DIR, f"{preset_id}.json")


def list_presets() -> list:
    """Return list of all presets (built-in first, then user-saved)."""
    _ensure_dir()
    result = list(BUILTIN_PRESETS)
    for fname in sorted(os.listdir(PRESETS_DIR)):
        if fname.endswith(".json"):
            try:
                with open(os.path.join(PRESETS_DIR, fname)) as f:
                    result.append(json.load(f))
            except Exception as e:
                log.warning("Could not load preset %s: %s", fname, e)
    return result


def get_preset(preset_id: str) -> Optional[dict]:
    # Check builtins first
    for bp in BUILTIN_PRESETS:
        if bp["id"] == preset_id:
            return bp
    path = _path(preset_id)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def save_preset(data: dict) -> dict:
    """Create or update a preset. Returns the saved preset."""
    _ensure_dir()
    preset_id = data.get("id") or str(uuid.uuid4())
    data["id"] = preset_id
    data.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    data["updated_at"] = datetime.now(timezone.utc).isoformat()

    # Generate thumbnail (best-effort)
    if "thumbnail" not in data or not data["thumbnail"]:
        data["thumbnail"] = generate_thumbnail(data)

    with open(_path(preset_id), "w") as f:
        json.dump(data, f, indent=2)

    log.info("Saved preset: %s (%s)", data.get("name"), preset_id)
    return data


def delete_preset(preset_id: str) -> bool:
    path = _path(preset_id)
    if not os.path.exists(path):
        return False
    os.remove(path)
    log.info("Deleted preset: %s", preset_id)
    return True
