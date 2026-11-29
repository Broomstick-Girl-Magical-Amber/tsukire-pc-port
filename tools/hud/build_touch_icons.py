#!/usr/bin/env python3
"""build_touch_icons.py - the touch menu's button images packed for the runtime (touch_icons.bin).

Reads utils/hud_sliced/touch/<name>.png (normal) and <name>_lit.png (pressed) for the ten buttons below and writes
one atlas, RGBA8 with premultiplied alpha, 10 columns (one per button, in the order of NAMES) x 2 rows (normal, pressed):

  "TIC1"  u32 cell (pixels)  u32 columns  u32 rows  then columns*cell x rows*cell pixels, row-major

Any size of image works (a square one; it is scaled to CELL). Each image is the whole round button, as drawn: the disc
touches the four sides, and what is outside the circle must be transparent. The runtime multiplies the image by the
opacity of NX_TOUCH_MENU_OPACITY. Without the file (or if an image is missing) the runtime draws the buttons itself.

Usage (build_hud_assets.py runs it; also by hand):  python tools/hud/build_touch_icons.py <out file> [<root>]
"""
import os
import struct
import sys

import numpy as np
from PIL import Image

CELL = 192
# the ten buttons, in the order of the runtime's icon numbers (1..10)
NAMES = ["toggle_closed", "toggle_open", "system_menu", "back", "mini_menu", "forward", "rewind", "history", "autoplay", "screenshot"]
FOLDER = os.path.join("utils", "hud_sliced", "touch")


def sources(root):
    d = os.path.join(root, FOLDER)
    return [os.path.join(d, n + s + ".png") for n in NAMES for s in ("", "_lit")]


def build(root, out):
    """Writes `out`. True if written; False (with a warning) if an image is missing or unusable."""
    files = sources(root)
    missing = [os.path.relpath(f, root) for f in files if not os.path.isfile(f)]
    if missing:
        print(f"WARNING: touch button images missing ({len(missing)}, e.g. {missing[0]}): the runtime draws its own buttons")
        return False
    atlas = np.zeros((2 * CELL, len(NAMES) * CELL, 4), np.uint8)
    for k, n in enumerate(NAMES):
        for row, suffix in enumerate(("", "_lit")):
            path = os.path.join(root, FOLDER, n + suffix + ".png")
            im = Image.open(path).convert("RGBA")
            if im.width != im.height:
                print(f"WARNING: {os.path.relpath(path, root)} is {im.width}x{im.height}, not square: the runtime draws its own buttons")
                return False
            if im.width != CELL:
                im = im.resize((CELL, CELL), Image.LANCZOS)
            px = np.asarray(im, np.float32)
            a = px[..., 3:4] / 255.0
            px[..., :3] = np.floor(px[..., :3] * a + 0.5)  # premultiplied: the pass blends with ONE, ONE_MINUS_SRC_ALPHA
            atlas[row * CELL:(row + 1) * CELL, k * CELL:(k + 1) * CELL] = np.clip(px, 0, 255).astype(np.uint8)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tmp = out + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b"TIC1" + struct.pack("<III", CELL, len(NAMES), 2))
        f.write(atlas.tobytes())
    os.replace(tmp, out)
    return True


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    root = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir))
    ok = build(root, sys.argv[1])
    print(f"{sys.argv[1]}: {os.path.getsize(sys.argv[1])} bytes" if ok else "not written")
    sys.exit(0)
