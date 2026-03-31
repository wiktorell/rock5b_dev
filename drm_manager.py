#!/usr/bin/env python3
"""
DRM/KMS Manager for Rock 5B VOP2
Manages overlay plane: allocates ARGB8888 framebuffer, writes pixel data,
and issues DRM atomic commit so VOP2 hardware composites it over the video plane.
All per-frame blending is done by VOP2 in hardware — zero CPU/GPU per frame.
"""

import os
import sys
import ctypes
import mmap
import struct
import fcntl
import logging
import subprocess
from ctypes import c_int, c_uint, c_uint32, c_uint64, c_int32, c_char_p, POINTER, byref
from typing import Optional

log = logging.getLogger(__name__)

# ── DRM connector type names (linux/drm_mode.h) ──────────────────────────────
_CONNECTOR_TYPE_NAMES: dict[str, int] = {
    "VGA": 1, "DVI-I": 2, "DVI-D": 3, "DVI-A": 4,
    "Composite": 5, "SVIDEO": 6, "LVDS": 7, "Component": 8,
    "DIN": 9, "DP": 10, "HDMI-A": 11, "HDMI-B": 12,
    "TV": 13, "eDP": 14, "Virtual": 15, "DSI": 16,
    "DPI": 17, "Writeback": 18,
}

def _parse_connector_name(name: str):
    """Parse 'HDMI-A-2' → (type_int, type_id_int), or None if unrecognised."""
    parts = name.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isdigit():
        type_name, type_id = parts[0], int(parts[1])
        type_int = _CONNECTOR_TYPE_NAMES.get(type_name)
        if type_int is not None:
            return type_int, type_id
    return None

# ── ioctl numbers (linux/drm.h) ─────────────────────────────────────────────
DRM_IOCTL_BASE = ord('d')

def _IOC(dir_, type_, nr, size):
    return (dir_ << 30) | (type_ << 8) | nr | (size << 16)

def _IOWR(type_, nr, size):  return _IOC(3, type_, nr, size)
def _IOW(type_, nr, size):   return _IOC(1, type_, nr, size)
def _IOR(type_, nr, size):   return _IOC(2, type_, nr, size)

DRM_IOCTL_MODE_GETRESOURCES   = _IOWR(DRM_IOCTL_BASE, 0xA0, 64)  # struct drm_mode_card_res = 64
DRM_IOCTL_MODE_GETCONNECTOR   = _IOWR(DRM_IOCTL_BASE, 0xA7, 80)  # struct drm_mode_get_connector = 80
DRM_IOCTL_MODE_GETENCODER     = _IOWR(DRM_IOCTL_BASE, 0xA6, 20)  # struct drm_mode_get_encoder = 20
DRM_IOCTL_MODE_GETCRTC        = _IOWR(DRM_IOCTL_BASE, 0xA1, 120)
DRM_IOCTL_MODE_GETPLANE_RES   = _IOWR(DRM_IOCTL_BASE, 0xB5, 16)  # struct drm_mode_get_plane_res = 16 (u64+u32+pad)
DRM_IOCTL_MODE_GETPLANE       = _IOWR(DRM_IOCTL_BASE, 0xB6, 32)  # struct drm_mode_get_plane = 32
DRM_IOCTL_MODE_CREATE_DUMB    = _IOWR(DRM_IOCTL_BASE, 0xB2, 32)  # struct drm_mode_create_dumb = 32
DRM_IOCTL_MODE_MAP_DUMB       = _IOWR(DRM_IOCTL_BASE, 0xB3, 16)  # struct drm_mode_map_dumb = 16
DRM_IOCTL_MODE_DESTROY_DUMB   = _IOWR(DRM_IOCTL_BASE, 0xB4, 4)   # u32 = 4
DRM_IOCTL_MODE_ADDFB2         = _IOWR(DRM_IOCTL_BASE, 0xB8, 104) # struct drm_mode_fb_cmd2 = 104 (u64[4] needs align pad)
DRM_IOCTL_MODE_RMFB           = _IOWR(DRM_IOCTL_BASE, 0xA8, 4)   # u32 = 4
DRM_IOCTL_MODE_SETPLANE       = _IOWR(DRM_IOCTL_BASE, 0xB7, 48)  # struct drm_mode_set_plane = 48
DRM_IOCTL_SET_CLIENT_CAP      = _IOW(DRM_IOCTL_BASE, 0x0D, 16)   # struct drm_set_client_cap = 16

DRM_CLIENT_CAP_UNIVERSAL_PLANES = 2
DRM_CLIENT_CAP_ATOMIC           = 3
DRM_PLANE_TYPE_OVERLAY          = 0
DRM_PLANE_TYPE_PRIMARY          = 1
DRM_PLANE_TYPE_CURSOR           = 2

DRM_FORMAT_ARGB8888 = 0x34325241  # 'AR24'


# ── ctypes structs ────────────────────────────────────────────────────────────

class DrmModeResources(ctypes.Structure):
    _fields_ = [
        ("fb_id_ptr",        c_uint64),
        ("crtc_id_ptr",      c_uint64),
        ("connector_id_ptr", c_uint64),
        ("encoder_id_ptr",   c_uint64),
        ("count_fbs",        c_uint32),
        ("count_crtcs",      c_uint32),
        ("count_connectors", c_uint32),
        ("count_encoders",   c_uint32),
        ("min_width",        c_uint32),
        ("max_width",        c_uint32),
        ("min_height",       c_uint32),
        ("max_height",       c_uint32),
    ]

class DrmModePlaneRes(ctypes.Structure):
    _fields_ = [
        ("plane_id_ptr", c_uint64),
        ("count_planes", c_uint32),
    ]

class DrmModePlane(ctypes.Structure):
    # Matches kernel struct drm_mode_get_plane (linux/drm_mode.h)
    _fields_ = [
        ("plane_id",       c_uint32),  # offset  0
        ("crtc_id",        c_uint32),  # offset  4  (0 = plane is free)
        ("fb_id",          c_uint32),  # offset  8
        ("possible_crtcs", c_uint32),  # offset 12  (bitmask of CRTC indices)
        ("gamma_size",     c_uint32),  # offset 16
        ("count_formats",  c_uint32),  # offset 20
        ("formats_ptr",    c_uint64),  # offset 24  (pointer to format array)
    ]

class DrmModeCreateDumb(ctypes.Structure):
    _fields_ = [
        ("height", c_uint32),
        ("width",  c_uint32),
        ("bpp",    c_uint32),
        ("flags",  c_uint32),
        ("handle", c_uint32),
        ("pitch",  c_uint32),
        ("size",   c_uint64),
    ]

class DrmModeMapDumb(ctypes.Structure):
    _fields_ = [
        ("handle", c_uint32),
        ("pad",    c_uint32),
        ("offset", c_uint64),
    ]

class DrmModeFbCmd2(ctypes.Structure):
    _fields_ = [
        ("fb_id",        c_uint32),
        ("width",        c_uint32),
        ("height",       c_uint32),
        ("pixel_format", c_uint32),
        ("flags",        c_uint32),
        ("handles",      c_uint32 * 4),
        ("pitches",      c_uint32 * 4),
        ("offsets",      c_uint32 * 4),
        ("modifier",     c_uint64 * 4),
    ]

class DrmModeSetPlane(ctypes.Structure):
    _fields_ = [
        ("plane_id", c_uint32),
        ("crtc_id",  c_uint32),
        ("fb_id",    c_uint32),
        ("flags",    c_uint32),
        ("crtc_x",   c_int32),
        ("crtc_y",   c_int32),
        ("crtc_w",   c_uint32),
        ("crtc_h",   c_uint32),
        ("src_x",    c_uint32),
        ("src_y",    c_uint32),
        ("src_h",    c_uint32),
        ("src_w",    c_uint32),
    ]

class DrmModeGetConnector(ctypes.Structure):
    # linux/drm_mode.h — struct drm_mode_get_connector (80 bytes)
    _fields_ = [
        ("encoders_ptr",       c_uint64),
        ("modes_ptr",          c_uint64),
        ("props_ptr",          c_uint64),
        ("prop_values_ptr",    c_uint64),
        ("count_modes",        c_uint32),
        ("count_props",        c_uint32),
        ("count_encoders",     c_uint32),
        ("encoder_id",         c_uint32),  # currently bound encoder (0 if none)
        ("connector_id",       c_uint32),
        ("connector_type",     c_uint32),
        ("connector_type_id",  c_uint32),
        ("connection",         c_uint32),  # 1=connected 2=disconnected 3=unknown
        ("mm_width",           c_uint32),
        ("mm_height",          c_uint32),
        ("subpixel",           c_uint32),
        ("pad",                c_uint32),
    ]

class DrmModeGetEncoder(ctypes.Structure):
    # linux/drm_mode.h — struct drm_mode_get_encoder (20 bytes)
    _fields_ = [
        ("encoder_id",      c_uint32),
        ("encoder_type",    c_uint32),
        ("crtc_id",         c_uint32),
        ("possible_crtcs",  c_uint32),
        ("possible_clones", c_uint32),
    ]

class DrmClientCap(ctypes.Structure):
    _fields_ = [
        ("capability", c_uint64),
        ("value",      c_uint64),
    ]


def ioctl(fd, request, arg):
    """Call ioctl using a bytearray buffer (proven to work on this kernel/arch).
    1. ctypes.string_at reads the struct's raw bytes into a bytearray.
    2. fcntl.ioctl mutates the bytearray in-place (bytearray is the only buffer
       type that works with fcntl.ioctl on this ARM64 Rockchip kernel).
    3. from_buffer wraps the bytearray as a ctypes array (zero-copy) and
       memmove writes the result back into the struct's memory.
    """
    size = ctypes.sizeof(arg)
    buf = bytearray(ctypes.string_at(ctypes.addressof(arg), size))  # struct → bytes → bytearray
    fcntl.ioctl(fd, request, buf)                                     # ioctl mutates bytearray
    ctypes.memmove(ctypes.addressof(arg),
                   (ctypes.c_char * size).from_buffer(buf), size)    # bytearray → struct


def find_connected_connector(device: str = "/dev/dri/card0",
                             connector_name: Optional[str] = None):
    """
    Scan DRM connectors on `device` and return (connector_id, crtc_id).

    If `connector_name` is given (e.g. "HDMI-A-2") only that specific connector
    is considered.  Otherwise the first physically-connected connector is returned.
    Returns (None, None) if no matching connected display is found.
    """
    name_filter = _parse_connector_name(connector_name) if connector_name else None
    if connector_name and name_filter is None:
        log.warning("find_connected_connector: unrecognised connector name %r", connector_name)
    try:
        fd = os.open(device, os.O_RDWR | os.O_CLOEXEC)
    except OSError as e:
        log.warning("find_connected_connector: cannot open %s: %s", device, e)
        return None, None

    try:
        # Enable universal planes so resource counts are accurate
        cc = DrmClientCap(capability=DRM_CLIENT_CAP_UNIVERSAL_PLANES, value=1)
        try:
            ioctl(fd, DRM_IOCTL_SET_CLIENT_CAP, cc)
        except Exception:
            pass

        # Get connector list
        res = DrmModeResources()
        ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, res)
        if res.count_connectors == 0:
            log.warning("find_connected_connector: no connectors on %s", device)
            return None, None

        conn_ids = (c_uint32 * res.count_connectors)()
        res.connector_id_ptr = ctypes.addressof(conn_ids)
        # Zero out counts for resources we're not fetching — if count > 0 but
        # the corresponding ptr is NULL, the kernel tries to write to NULL → EFAULT.
        res.count_fbs      = 0
        res.count_crtcs    = 0
        res.count_encoders = 0
        ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, res)

        for i in range(res.count_connectors):
            conn = DrmModeGetConnector()
            conn.connector_id = conn_ids[i]
            try:
                ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, conn)
            except Exception:
                continue

            log.debug("Connector %d: type=%d type_id=%d connection=%d encoder_id=%d",
                      conn.connector_id, conn.connector_type,
                      conn.connector_type_id, conn.connection, conn.encoder_id)

            # Filter by name if requested
            if name_filter is not None:
                want_type, want_id = name_filter
                if conn.connector_type != want_type or conn.connector_type_id != want_id:
                    continue

            if conn.connection != 1:  # 1 = DRM_MODE_CONNECTED
                log.debug("Connector %d (%s) not connected — skipping",
                          conn.connector_id, connector_name or "?")
                continue

            # Follow encoder → CRTC
            if conn.encoder_id == 0:
                log.warning("Connector %d connected but no encoder assigned", conn.connector_id)
                continue

            enc = DrmModeGetEncoder()
            enc.encoder_id = conn.encoder_id
            try:
                ioctl(fd, DRM_IOCTL_MODE_GETENCODER, enc)
            except Exception:
                continue

            if enc.crtc_id == 0:
                log.warning("Encoder %d has no CRTC assigned", enc.encoder_id)
                continue

            log.info("Connected display: connector %d → encoder %d → CRTC %d",
                     conn.connector_id, enc.encoder_id, enc.crtc_id)
            return int(conn.connector_id), int(enc.crtc_id)

        log.warning("find_connected_connector: no connected display found on %s", device)
        return None, None

    finally:
        os.close(fd)


class DRMOverlayManager:
    """
    Manages a DRM overlay plane on the Rock 5B VOP2.

    Usage:
        mgr = DRMOverlayManager()
        mgr.open()
        mgr.write_overlay(rgba_bytes, 3840, 2160)   # push once per preset change
        # VOP2 composites continuously in hardware from here on
        mgr.clear_overlay()
        mgr.close()
    """

    def __init__(self, device: str = "/dev/dri/card0",
                 connector_name: Optional[str] = None):
        self.device = device
        self.connector_name = connector_name
        self.fd: Optional[int] = None
        self.width = 1920   # fallback until open() detects real resolution
        self.height = 1080
        self.available = False   # True only when DRM hw is accessible
        self._dumb_handle: Optional[int] = None
        self._dumb_size: int = 0
        self._dumb_pitch: int = 0
        self._fb_id: Optional[int] = None
        self._mmap: Optional[mmap.mmap] = None
        self._overlay_plane_id: Optional[int] = None
        self._crtc_id: Optional[int] = None
        self.connector_id: Optional[int] = None  # exposed for GStreamer kmssink

    # ── public ────────────────────────────────────────────────────────────────

    def open(self, width: int = 0, height: int = 0) -> bool:
        """
        Open DRM device, discover overlay plane, allocate framebuffer.
        If width/height are 0 (default), the active display resolution is
        auto-detected so the overlay matches whatever the connected display uses,
        regardless of input source resolution.
        """
        try:
            self.fd = os.open(self.device, os.O_RDWR | os.O_CLOEXEC)
        except OSError as e:
            log.error("Cannot open %s: %s", self.device, e)
            return False

        # Enable universal planes so we can see overlay planes
        self._set_client_cap(DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1)

        # Find the CRTC for the target connector
        connector_id, crtc_id = find_connected_connector(
            self.device, connector_name=self.connector_name)
        if crtc_id is None:
            # Fall back to first CRTC (dev machine without display, or unknown state)
            log.warning("No connected display detected — falling back to first CRTC")
            crtc_id = self._find_first_crtc()
        if crtc_id is None:
            log.error("No CRTC found on %s", self.device)
            return False
        self._crtc_id = crtc_id
        self.connector_id = connector_id
        log.info("Using CRTC %d (connector %s)", self._crtc_id,
                 connector_id if connector_id else "unknown")

        # Auto-detect display resolution if not specified
        if width == 0 or height == 0:
            detected = self._get_crtc_resolution(self._crtc_id)
            if detected:
                width, height = detected
                log.info("Auto-detected display resolution: %dx%d", width, height)
            else:
                width, height = 1920, 1080
                log.warning("Could not detect display resolution, defaulting to %dx%d", width, height)

        self.width  = width
        self.height = height

        # Find an overlay plane associated with that CRTC
        self._overlay_plane_id = self._find_overlay_plane(self._crtc_id)
        if self._overlay_plane_id is None:
            log.error("No overlay plane found for CRTC %d", self._crtc_id)
            return False
        log.info("Using overlay plane %d", self._overlay_plane_id)

        # Allocate dumb buffer + framebuffer at the detected resolution
        if not self._alloc_framebuffer(width, height):
            return False

        self.available = True
        log.info("DRMOverlayManager ready: %dx%d on plane %d",
                 width, height, self._overlay_plane_id)
        return True

    def write_overlay(self, rgba_bytes: bytes) -> bool:
        """
        Write RGBA pixel data into the DRM overlay framebuffer and commit.
        VOP2 hardware will read this buffer every frame at no CPU cost.
        rgba_bytes must be exactly width*height*4 bytes (R,G,B,A order).
        DRM expects ARGB8888 (B,G,R,A in memory on little-endian).
        Returns True even when hardware is unavailable (no-op mode).
        """
        if not self.available:
            return True   # no-op — system runs without output hardware

        if self._mmap is None or self._fb_id is None:
            log.error("write_overlay called before open()")
            return False

        expected = self.width * self.height * 4
        if len(rgba_bytes) != expected:
            log.error("write_overlay: expected %d bytes, got %d", expected, len(rgba_bytes))
            return False

        # Convert RGBA → ARGB8888 (swap R and B channels)
        argb = _rgba_to_argb8888(rgba_bytes)

        self._mmap.seek(0)
        self._mmap.write(argb)

        return self._set_plane(self._fb_id)

    def clear_overlay(self) -> bool:
        """Fill overlay plane with transparent pixels and commit."""
        if not self.available:
            return True   # no-op

        if self._mmap is None:
            return False
        self._mmap.seek(0)
        self._mmap.write(b'\x00' * self._dumb_size)
        return self._set_plane(self._fb_id)

    def close(self):
        """Release all DRM resources."""
        # Disable the overlay plane first
        if self.fd is not None and self._overlay_plane_id is not None:
            try:
                sp = DrmModeSetPlane()
                sp.plane_id = self._overlay_plane_id
                sp.crtc_id = 0
                sp.fb_id = 0
                sp.flags = 0
                ioctl(self.fd, DRM_IOCTL_MODE_SETPLANE, sp)
            except Exception:
                pass

        if self._mmap:
            self._mmap.close()
            self._mmap = None

        if self.fd is not None and self._fb_id is not None:
            try:
                fb_id = ctypes.c_uint32(self._fb_id)
                ioctl(self.fd, DRM_IOCTL_MODE_RMFB, fb_id)
            except Exception:
                pass

        if self.fd is not None and self._dumb_handle is not None:
            try:
                handle = ctypes.c_uint32(self._dumb_handle)
                ioctl(self.fd, DRM_IOCTL_MODE_DESTROY_DUMB, handle)
            except Exception:
                pass

        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

        log.info("DRMOverlayManager closed")

    # ── private ───────────────────────────────────────────────────────────────

    def _get_crtc_resolution(self, crtc_id: int) -> Optional[tuple]:
        """
        Query the active mode of a CRTC to find the current display resolution.
        Returns (width, height) or None if not available.
        Uses modeinfo embedded in the CRTC struct (DRM_IOCTL_MODE_GETCRTC).
        The mode is set by kmssink/GStreamer when it starts the video pipeline.
        Falls back to parsing `modetest` output if the ioctl returns zeros.
        """
        # DrmModeCrtc: 120 bytes — hdisplay at offset 72, vdisplay at offset 74
        # Layout: set_connectors_ptr(8) count_connectors(4) crtc_id(4) fb_id(4)
        #         x(4) y(4) gamma_size(4) mode_valid(4) mode[32*4=128? no]
        # Simpler: use modetest which is always available
        try:
            result = subprocess.run(
                ["modetest", "-M", "rockchip", "-c"],
                capture_output=True, text=True, timeout=5
            )
            # Parse modetest output: look for "current mode" or active connector
            for line in result.stdout.splitlines():
                if "current" in line.lower() or "@" in line:
                    # Lines like: "  1920x1080@60" or "mode: 3840x2160"
                    import re
                    m = re.search(r'(\d{3,4})x(\d{3,4})', line)
                    if m:
                        w, h = int(m.group(1)), int(m.group(2))
                        if w >= 640 and h >= 480:
                            return w, h
        except Exception:
            pass

        # Fallback: try drm_info or xrandr equivalent via /sys
        try:
            import re, glob as _glob
            for path in _glob.glob("/sys/class/drm/*/modes"):
                with open(path) as f:
                    first = f.readline().strip()
                m = re.match(r'(\d+)x(\d+)', first)
                if m:
                    return int(m.group(1)), int(m.group(2))
        except Exception:
            pass

        return None

    def _set_client_cap(self, cap: int, value: int):
        cc = DrmClientCap(capability=cap, value=value)
        try:
            ioctl(self.fd, DRM_IOCTL_SET_CLIENT_CAP, cc)
        except Exception:
            pass

    def _find_first_crtc(self) -> Optional[int]:
        """Fallback: return the first CRTC id when connector scan finds nothing."""
        res = DrmModeResources()
        ioctl(self.fd, DRM_IOCTL_MODE_GETRESOURCES, res)
        if res.count_crtcs == 0:
            return None
        crtc_ids = (c_uint32 * res.count_crtcs)()
        res.crtc_id_ptr = ctypes.addressof(crtc_ids)
        res.count_fbs        = 0
        res.count_connectors = 0
        res.count_encoders   = 0
        ioctl(self.fd, DRM_IOCTL_MODE_GETRESOURCES, res)
        return int(crtc_ids[0])

    def _find_overlay_plane(self, crtc_id: int) -> Optional[int]:
        plane_res = DrmModePlaneRes()
        ioctl(self.fd, DRM_IOCTL_MODE_GETPLANE_RES, plane_res)
        if plane_res.count_planes == 0:
            return None

        plane_ids = (c_uint32 * plane_res.count_planes)()
        plane_res.plane_id_ptr = ctypes.addressof(plane_ids)
        ioctl(self.fd, DRM_IOCTL_MODE_GETPLANE_RES, plane_res)

        # Find an overlay plane whose possible_crtcs mask includes our CRTC index
        # The CRTC index is its position in the resources list
        crtc_idx = self._crtc_index(crtc_id)

        for i in range(plane_res.count_planes):
            plane = DrmModePlane()
            plane.plane_id = plane_ids[i]
            formats = (c_uint32 * 32)()
            plane.formats_ptr = ctypes.addressof(formats)
            plane.count_formats = 32
            try:
                ioctl(self.fd, DRM_IOCTL_MODE_GETPLANE, plane)
            except Exception:
                continue

            # Check CRTC mask
            if not (plane.possible_crtcs & (1 << crtc_idx)):
                continue

            # Skip primary plane (already in use by GStreamer kmssink)
            # We want an overlay plane — one that is NOT currently assigned to any CRTC
            # (plane.crtc_id == 0 means free/available overlay)
            if plane.crtc_id == 0:
                log.debug("Overlay plane candidate: %d (crtc_mask=0x%x)",
                          plane.plane_id, plane.possible_crtcs)
                return int(plane.plane_id)

        # If no free plane found, take the second plane for this CRTC
        log.warning("No free overlay plane found; trying any non-primary plane")
        primary_claimed = False
        for i in range(plane_res.count_planes):
            plane = DrmModePlane()
            plane.plane_id = plane_ids[i]
            formats = (c_uint32 * 32)()
            plane.formats_ptr = ctypes.addressof(formats)
            plane.count_formats = 32
            try:
                ioctl(self.fd, DRM_IOCTL_MODE_GETPLANE, plane)
            except Exception:
                continue
            if not (plane.possible_crtcs & (1 << crtc_idx)):
                continue
            if not primary_claimed:
                primary_claimed = True  # skip first (primary)
                continue
            return int(plane.plane_id)

        return None

    def _crtc_index(self, crtc_id: int) -> int:
        res = DrmModeResources()
        ioctl(self.fd, DRM_IOCTL_MODE_GETRESOURCES, res)
        crtc_ids = (c_uint32 * res.count_crtcs)()
        res.crtc_id_ptr = ctypes.addressof(crtc_ids)
        res.count_fbs        = 0
        res.count_connectors = 0
        res.count_encoders   = 0
        ioctl(self.fd, DRM_IOCTL_MODE_GETRESOURCES, res)
        for i, cid in enumerate(crtc_ids):
            if cid == crtc_id:
                return i
        return 0

    def _alloc_framebuffer(self, width: int, height: int) -> bool:
        # Create dumb buffer
        create = DrmModeCreateDumb()
        create.width = width
        create.height = height
        create.bpp = 32
        try:
            ioctl(self.fd, DRM_IOCTL_MODE_CREATE_DUMB, create)
        except OSError as e:
            log.error("CREATE_DUMB failed: %s", e)
            return False

        self._dumb_handle = create.handle
        self._dumb_pitch = create.pitch
        self._dumb_size = create.size
        log.info("Dumb buffer: handle=%d pitch=%d size=%d",
                 create.handle, create.pitch, create.size)

        # Add framebuffer
        fb = DrmModeFbCmd2()
        fb.width = width
        fb.height = height
        fb.pixel_format = DRM_FORMAT_ARGB8888
        fb.handles[0] = create.handle
        fb.pitches[0] = create.pitch
        fb.offsets[0] = 0
        try:
            ioctl(self.fd, DRM_IOCTL_MODE_ADDFB2, fb)
        except OSError as e:
            log.error("ADDFB2 failed: %s", e)
            return False

        self._fb_id = fb.fb_id
        log.info("Framebuffer id=%d", self._fb_id)

        # Map dumb buffer into process memory
        map_dumb = DrmModeMapDumb()
        map_dumb.handle = create.handle
        try:
            ioctl(self.fd, DRM_IOCTL_MODE_MAP_DUMB, map_dumb)
        except OSError as e:
            log.error("MAP_DUMB failed: %s", e)
            return False

        self._mmap = mmap.mmap(
            self.fd,
            self._dumb_size,
            mmap.MAP_SHARED,
            mmap.PROT_READ | mmap.PROT_WRITE,
            offset=map_dumb.offset,
        )
        log.info("Framebuffer mmap'd at offset 0x%x", map_dumb.offset)

        # Clear to transparent
        self._mmap.seek(0)
        self._mmap.write(b'\x00' * self._dumb_size)
        return True

    def _set_plane(self, fb_id: int) -> bool:
        """Commit overlay plane to VOP2 via SETPLANE ioctl."""
        sp = DrmModeSetPlane()
        sp.plane_id = self._overlay_plane_id
        sp.crtc_id  = self._crtc_id
        sp.fb_id    = fb_id
        sp.flags    = 0
        sp.crtc_x   = 0
        sp.crtc_y   = 0
        sp.crtc_w   = self.width
        sp.crtc_h   = self.height
        # src coordinates are in 16.16 fixed point
        sp.src_x    = 0
        sp.src_y    = 0
        sp.src_w    = self.width  << 16
        sp.src_h    = self.height << 16
        try:
            ioctl(self.fd, DRM_IOCTL_MODE_SETPLANE, sp)
            return True
        except OSError as e:
            log.error("SETPLANE failed: %s", e)
            return False


def _rgba_to_argb8888(rgba: bytes) -> bytes:
    """
    Convert RGBA bytes (from Playwright) to ARGB8888 little-endian bytes
    expected by the DRM/VOP2 framebuffer.
    Each pixel: R,G,B,A  →  B,G,R,A  (stored as uint32 0xAARRGGBB).
    """
    import array
    n = len(rgba) // 4
    out = bytearray(len(rgba))
    for i in range(n):
        r = rgba[i*4]
        g = rgba[i*4+1]
        b = rgba[i*4+2]
        a = rgba[i*4+3]
        # little-endian ARGB: byte order B G R A
        out[i*4]   = b
        out[i*4+1] = g
        out[i*4+2] = r
        out[i*4+3] = a
    return bytes(out)


# ── CLI test ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse, time
    logging.basicConfig(level=logging.DEBUG)

    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--device", default="/dev/dri/card0")
    parser.add_argument("--width",  type=int, default=3840)
    parser.add_argument("--height", type=int, default=2160)
    args = parser.parse_args()

    if not args.test:
        print("Run with --test to test overlay output")
        sys.exit(0)

    mgr = DRMOverlayManager(args.device)
    if not mgr.open(args.width, args.height):
        sys.exit(1)

    # Draw a red semi-transparent rectangle in top-right corner
    w, h = args.width, args.height
    pixels = bytearray(w * h * 4)  # all transparent
    for y in range(50, 150):
        for x in range(w - 300, w - 50):
            idx = (y * w + x) * 4
            pixels[idx]   = 220  # R
            pixels[idx+1] = 0    # G
            pixels[idx+2] = 0    # B
            pixels[idx+3] = 200  # A

    print("Writing test overlay (red rectangle top-right)...")
    mgr.write_overlay(bytes(pixels))
    print("Overlay active — VOP2 is compositing in hardware. Press Enter to clear.")
    input()
    mgr.clear_overlay()
    print("Overlay cleared.")
    mgr.close()
