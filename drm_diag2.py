#!/usr/bin/env python3
"""Test exactly which buffer size/method works with the ioctl wrapper."""
import ctypes, fcntl, os

CARD = "/dev/dri/card0"
req = (3 << 30) | (ord('d') << 8) | 0xA0 | (64 << 16)  # GETRESOURCES, size=64

fd = os.open(CARD, os.O_RDWR)

for n in [64, 65, 72, 80, 128]:
    buf = bytearray(n)
    try:
        fcntl.ioctl(fd, req, buf)
        import struct
        v = struct.unpack_from("<4I", buf, 32)
        print(f"bytearray({n}): OK  fbs={v[0]} crtcs={v[1]} connectors={v[2]} encoders={v[3]}")
    except OSError as e:
        print(f"bytearray({n}): FAILED {e}")

# Also test: bytearray created from ctypes bytes (as our wrapper does)
class Res(ctypes.Structure):
    _fields_ = [
        ("fb_id_ptr", ctypes.c_uint64), ("crtc_id_ptr", ctypes.c_uint64),
        ("connector_id_ptr", ctypes.c_uint64), ("encoder_id_ptr", ctypes.c_uint64),
        ("count_fbs", ctypes.c_uint32), ("count_crtcs", ctypes.c_uint32),
        ("count_connectors", ctypes.c_uint32), ("count_encoders", ctypes.c_uint32),
        ("min_width", ctypes.c_uint32), ("max_width", ctypes.c_uint32),
        ("min_height", ctypes.c_uint32), ("max_height", ctypes.c_uint32),
    ]

res = Res()
buf_from_ctypes = bytearray(ctypes.string_at(ctypes.addressof(res), ctypes.sizeof(res)))
print(f"\nbytearray from ctypes.string_at (len={len(buf_from_ctypes)}):")
try:
    fcntl.ioctl(fd, req, buf_from_ctypes)
    print("  OK")
except OSError as e:
    print(f"  FAILED {e}")

os.close(fd)
