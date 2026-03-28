#!/usr/bin/env python3
"""Test if SET_CLIENT_CAP before GETRESOURCES causes the EFAULT."""
import ctypes, fcntl, os, struct

CARD = "/dev/dri/card0"
DRM_IOCTL_BASE = ord('d')
def _IOC(d, t, nr, sz): return (d << 30) | (t << 8) | nr | (sz << 16)
GETRESOURCES   = _IOC(3, DRM_IOCTL_BASE, 0xA0, 64)
SET_CLIENT_CAP = _IOC(1, DRM_IOCTL_BASE, 0x0D, 16)
DRM_CLIENT_CAP_UNIVERSAL_PLANES = 2

def getresources(fd, label):
    buf = bytearray(64)
    try:
        fcntl.ioctl(fd, GETRESOURCES, buf)
        v = struct.unpack_from("<4I", buf, 32)
        print(f"  {label}: OK crtcs={v[1]} connectors={v[2]}")
    except OSError as e:
        print(f"  {label}: FAILED {e}")

# Test 1: plain GETRESOURCES
fd = os.open(CARD, os.O_RDWR)
getresources(fd, "plain bytearray(64)")
os.close(fd)

# Test 2: SET_CLIENT_CAP then GETRESOURCES (same pattern as find_connected_connector)
fd = os.open(CARD, os.O_RDWR)
cap_buf = bytearray(struct.pack("<QQ", DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1))
try:
    fcntl.ioctl(fd, SET_CLIENT_CAP, cap_buf)
    print("  SET_CLIENT_CAP: OK")
except OSError as e:
    print(f"  SET_CLIENT_CAP: FAILED {e}")
getresources(fd, "after SET_CLIENT_CAP")
os.close(fd)

# Test 3: O_CLOEXEC flag
fd = os.open(CARD, os.O_RDWR | os.O_CLOEXEC)
getresources(fd, "O_RDWR|O_CLOEXEC")
os.close(fd)

# Test 4: O_CLOEXEC + SET_CLIENT_CAP
fd = os.open(CARD, os.O_RDWR | os.O_CLOEXEC)
cap_buf2 = bytearray(struct.pack("<QQ", DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1))
try:
    fcntl.ioctl(fd, SET_CLIENT_CAP, cap_buf2)
except OSError:
    pass
getresources(fd, "O_CLOEXEC + SET_CLIENT_CAP")
os.close(fd)

# Test 5: exact ctypes path as ioctl() wrapper
class DrmModeResources(ctypes.Structure):
    _fields_ = [
        ("fb_id_ptr", ctypes.c_uint64), ("crtc_id_ptr", ctypes.c_uint64),
        ("connector_id_ptr", ctypes.c_uint64), ("encoder_id_ptr", ctypes.c_uint64),
        ("count_fbs", ctypes.c_uint32), ("count_crtcs", ctypes.c_uint32),
        ("count_connectors", ctypes.c_uint32), ("count_encoders", ctypes.c_uint32),
        ("min_width", ctypes.c_uint32), ("max_width", ctypes.c_uint32),
        ("min_height", ctypes.c_uint32), ("max_height", ctypes.c_uint32),
    ]

fd = os.open(CARD, os.O_RDWR | os.O_CLOEXEC)
cap_buf3 = bytearray(struct.pack("<QQ", DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1))
try:
    fcntl.ioctl(fd, SET_CLIENT_CAP, cap_buf3)
except OSError:
    pass
res = DrmModeResources()
buf = bytearray(ctypes.string_at(ctypes.addressof(res), ctypes.sizeof(res)))
try:
    fcntl.ioctl(fd, GETRESOURCES, buf)
    ctypes.memmove(ctypes.addressof(res), (ctypes.c_char * 64).from_buffer(buf), 64)
    print(f"  exact wrapper path: OK crtcs={res.count_crtcs} connectors={res.count_connectors}")
except OSError as e:
    print(f"  exact wrapper path: FAILED {e}")
os.close(fd)
