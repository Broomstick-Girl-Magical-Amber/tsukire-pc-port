#!/usr/bin/env python3
"""Test of tools/hud/build_touch_icons.py: the touch menu's buttons packed into touch_icons.bin.

Packs utils/hud_sliced/touch/*.png of the tree into a temporary file and checks: the header, the size, the atlas layout
(10 columns in the runtime's icon order x 2 rows: normal, pressed), premultiplied alpha, round buttons (transparent
corners, a drawn disc), a pressed button bluer than a normal one, and that a missing image or a non-square one writes
nothing. Needs numpy and Pillow (tools/requirements.txt). Run from anywhere: python tools/tests/test_touch_icons.py
"""
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, os.pardir, os.pardir))
sys.path.insert(0, os.path.join(ROOT, "tools", "hud"))

try:
    import numpy as np
    from PIL import Image
except ImportError as e:
    print(f"SKIP: {e.name} is missing")
    sys.exit(0)
import build_touch_icons as bti

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


with tempfile.TemporaryDirectory() as tmp:
    out = os.path.join(tmp, "touch_icons.bin")
    check(bti.build(ROOT, out), "the tree's images are packed")
    data = open(out, "rb").read()
    cell, cols, rows = struct.unpack("<III", data[4:16])
    check(data[:4] == b"TIC1" and (cell, cols, rows) == (192, 10, 2), "header: TIC1, 192, 10 columns, 2 rows")
    check(len(data) == 16 + cell * cols * cell * rows * 4, "size matches the header")
    atlas = np.frombuffer(data[16:], np.uint8).reshape(rows * cell, cols * cell, 4)
    check(bool((atlas[..., :3] <= atlas[..., 3:4]).all()), "premultiplied: no channel above alpha")
    for r in range(rows):
        for k, name in enumerate(bti.NAMES):
            c = atlas[r * cell:(r + 1) * cell, k * cell:(k + 1) * cell]
            tag = f"{name}{'_lit' if r else ''}"
            corners = [c[0, 0, 3], c[0, -1, 3], c[-1, 0, 3], c[-1, -1, 3]]
            check(not any(corners), f"{tag}: corners transparent")
            check(c[cell // 2, cell // 2 - 80, 3] > 100, f"{tag}: disc drawn")
    n = atlas[0:cell, 0:cell]
    lit = atlas[cell:2 * cell, 0:cell]
    spot = (cell // 2, cell // 2 - 80)  # on the disc, outside the icon
    check(int(lit[spot][2]) > int(n[spot][2]) + 40, "pressed button is bluer than the normal one")
    im = np.asarray(Image.open(os.path.join(ROOT, bti.FOLDER, "autoplay_lit.png")).convert("RGBA"))
    got = atlas[cell:2 * cell, 8 * cell:9 * cell, 3].astype(int)
    check(im.shape[0] != cell or int(abs(im[..., 3].astype(int) - got).max()) <= 1, "autoplay_lit is at column 9, row 2")

    fake = os.path.join(tmp, "root")
    os.makedirs(os.path.join(fake, bti.FOLDER))
    for f in bti.sources(ROOT)[1:]:  # all but the first
        Image.open(f).save(os.path.join(fake, bti.FOLDER, os.path.basename(f)))
    out2 = os.path.join(tmp, "none.bin")
    check(bti.build(fake, out2) is False and not os.path.exists(out2), "a missing image: nothing written")
    Image.new("RGBA", (64, 32)).save(os.path.join(fake, bti.FOLDER, "toggle_closed.png"))
    check(bti.build(fake, out2) is False and not os.path.exists(out2), "a non-square image: nothing written")
    for f in bti.sources(ROOT):
        Image.open(f).resize((96, 96)).save(os.path.join(fake, bti.FOLDER, os.path.basename(f)))
    check(bti.build(fake, out2) and os.path.getsize(out2) == len(data), "images of another size are scaled to 192")

print("PASS" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
