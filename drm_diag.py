#!/usr/bin/env python3
"""Diagnostic: find which ioctl sizes the Rockchip DRM kernel accepts."""
import fcntl, os, struct

CARD = "/dev/dri/card0"

def try_ioctl(fd, nr, sz, bufsize=80):
    req = (3 << 30) | (ord('d') << 8) | nr | (sz << 16)
    buf = bytearray(bufsize)
    try:
        fcntl.ioctl(fd, req, buf)
        return buf, None
    except OSError as e:
        return None, e

fd = os.open(CARD, os.O_RDWR)
print(f"Opened {CARD}\n")

print("=== DRM_IOCTL_MODE_GETRESOURCES (nr=0xA0) ===")
for sz in [32, 40, 48, 56, 64]:
    buf, err = try_ioctl(fd, 0xA0, sz)
    if err:
        print(f"  size={sz:3d}: ERROR {err}")
    else:
        v = struct.unpack_from("<8I", buf, 32)
        print(f"  size={sz:3d}: fbs={v[0]} crtcs={v[1]} connectors={v[2]} encoders={v[3]} min_w={v[4]} max_w={v[5]} min_h={v[6]} max_h={v[7]}")

print()
print("=== DRM_IOCTL_MODE_GETPLANE_RES (nr=0xB5) ===")
for sz in [8, 12, 16]:
    buf, err = try_ioctl(fd, 0xB5, sz)
    if err:
        print(f"  size={sz:3d}: ERROR {err}")
    else:
        count = struct.unpack_from("<I", buf, 8)[0]
        print(f"  size={sz:3d}: count_planes={count}")

print()
print("=== DRM_IOCTL_MODE_GETPLANE (nr=0xB6) — probe size only ===")
for sz in [32, 44, 48, 52, 72]:
    buf, err = try_ioctl(fd, 0xB6, sz, bufsize=sz+8)
    if err:
        print(f"  size={sz:3d}: ERROR {err}")
    else:
        print(f"  size={sz:3d}: OK (plane_id={struct.unpack_from('<I', buf, 0)[0]})")

print()
print("=== DRM_IOCTL_MODE_SETPLANE (nr=0xB7) — probe size only ===")
for sz in [44, 48]:
    buf, err = try_ioctl(fd, 0xB7, sz, bufsize=sz+8)
    if err:
        print(f"  size={sz:3d}: ERROR {err}")
    else:
        print(f"  size={sz:3d}: OK")

print()
print("=== DRM_IOCTL_MODE_ADDFB2 (nr=0xB8) — probe size only ===")
for sz in [96, 100, 104]:
    buf, err = try_ioctl(fd, 0xB8, sz, bufsize=sz+8)
    if err:
        print(f"  size={sz:3d}: ERROR {err}")
    else:
        print(f"  size={sz:3d}: OK")

os.close(fd)
