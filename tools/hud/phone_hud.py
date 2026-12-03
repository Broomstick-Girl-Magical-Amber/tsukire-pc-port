#!/usr/bin/env python3
"""phone_hud.py - the HUD icons by device on the phone (android/recomp/phone_recomp.py runs it): <data root>/hud.

The same files build_hud_assets.py writes on the PC, for the game to show the icons of the pad or keyboard in use:
  manifest.txt         the help_key / conf_manual textures of the player's RomFS and mod layers (build_manifest)
  manual_<hash>.bin    the controls table of each variant found, with its icon column erased (from the RomFS)
  help_key_xbox.bc7, help_key_ps.bc7, keyboard_tiles.bin, touch_icons.bin   (do not depend on the game)
The phone's Python has no numpy, Pillow or texture2ddecoder:
  - with --lib (libtsuki_hud.so of the APK, android/recomp/hud_ops.c) the image work is done by that library and the
    parts that do not depend on the game come from --prebuilt (hud_prebuilt.py, made when the APK is built);
  - without --lib (on a PC, to try it) the numpy code of tools/hud does it, with the images of --utils-root.
The folder is written whole (<out>.new, then renamed): what an older run left is not mixed in.

Usage:
  python phone_hud.py --edition global --romfs <romfs_build> [--mods <port>/mods/<edition>] --out <data root>/hud
      [--lib <libtsuki_hud.so> --prebuilt <scripts>/hud_prebuilt] [--utils-root <repo root>]
Exit code 0 with the folder written (even when some file could not be made: the game then keeps the Switch icons for
that part), 1 when nothing could be made. The last line is "HUD files=N manifest=0|1 tables=N".
"""
import argparse
import ctypes
import json
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DEVICE_FILES = ["help_key_xbox.bc7", "help_key_ps.bc7", "keyboard_tiles.bin", "touch_icons.bin"]


# ---------------------------------------------------------------------------------------------------- libtsuki_hud
class Lib:
    def __init__(self, path):
        self.L = ctypes.CDLL(path)
        if self.L.hud_version() != 1:
            raise OSError(f"{path}: another version of the library")
        self.L.hud_fnv1a64.restype = ctypes.c_uint64
        self.L.hud_fnv1a64.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        self.L.hud_deswizzle.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]
        self.L.hud_decode_bc7.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]
        self.L.hud_bleed_rgb.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        self.L.hud_encode_bc7.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]

    def deswizzle(self, data, width, height, bh_log2, block=4, bpb=16):
        out = ctypes.create_string_buffer(((width + 3) // 4) * ((height + 3) // 4) * 16)
        data = bytes(data)
        if self.L.hud_deswizzle(data, len(data), width, height, bh_log2, out) != 0:
            raise ValueError("texture data shorter than its layout")
        return out.raw

    def fnv1a64(self, data):
        data = bytes(data)
        return int(self.L.hud_fnv1a64(data, len(data)))

    def decode_bc7(self, blocks, w, h):
        out = ctypes.create_string_buffer(w * h * 4)
        self.L.hud_decode_bc7(bytes(blocks), w, h, out)
        return bytearray(out.raw)

    def bleed_rgb(self, rgba, w, h):
        buf = ctypes.create_string_buffer(bytes(rgba), len(rgba))
        if self.L.hud_bleed_rgb(buf, w, h, 1, 64) != 0:
            raise MemoryError("hud_bleed_rgb")
        return bytearray(buf.raw)

    def encode_bc7(self, rgba, w, h):
        out = ctypes.create_string_buffer(((w + 3) // 4) * ((h + 3) // 4) * 16)
        self.L.hud_encode_bc7(bytes(rgba), w, h, out)
        return out.raw


# ------------------------------------------------------------------------------------------- the controls table
def find_icons(a, w, h, column):
    """build_manual.find_icons on RGBA bytes (row-major), in plain Python (the same float64 arithmetic)."""
    x0, x1 = column
    span = x1 - x0
    rows_hit = []
    cols = [[False] * span for _ in range(h)]
    for y in range(h):
        r = y * w * 4
        e0 = a[r + x0 * 4:r + x0 * 4 + 4]
        e1 = a[r + x1 * 4:r + x1 * 4 + 4]
        hit = False
        line = cols[y]
        for k in range(span):
            t = k / span
            p = r + (x0 + k) * 4
            s = 0.0
            for c in range(4):
                base = e0[c] * (1 - t) + e1[c] * t
                s += abs(a[p + c] - base)
            if s > 40:
                line[k] = True
                hit = True
        if hit:
            rows_hit.append(y)
    boxes = []
    if not rows_hit:
        return boxes
    start = prev = rows_hit[0]
    for y in rows_hit[1:] + [None]:
        if y is None or y > prev + 1:
            if prev - start >= 20:  # an icon, not a stray line
                xs = [k for k in range(span) if any(cols[yy][k] for yy in range(start, prev + 1))]
                boxes.append((x0 + min(xs), start, x0 + max(xs) + 1, prev + 1))
            if y is not None:
                start = y
        if y is not None:
            prev = y
    return boxes


def erase(a, w, h, boxes, pad=3):
    """build_manual.erase on RGBA bytes: each icon replaced, row by row, by the straight line between the colours just
    left and right of it (float64, rounded as numpy's clip(v + 0.5).astype(uint8))."""
    vals = {}  # (y, x) -> [4 floats] of the pixels changed so far (a later box reads them, as numpy does)

    def px(y, x):
        v = vals.get((y, x))
        if v is not None:
            return v
        p = (y * w + x) * 4
        return [float(a[p]), float(a[p + 1]), float(a[p + 2]), float(a[p + 3])]

    for x0, y0, x1, y1 in boxes:
        lft, rgt = x0 - pad - 1, x1 + pad
        for y in range(max(0, y0 - pad), min(h, y1 + pad)):
            cl, cr = px(y, lft), px(y, rgt)
            new = {}
            for x in range(lft + 1, rgt):
                t = (x - lft) / (rgt - lft)
                new[(y, x)] = [cl[c] * (1 - t) + cr[c] * t for c in range(4)]
            vals.update(new)
    out = bytearray(a)
    for (y, x), v in vals.items():
        p = (y * w + x) * 4
        for c in range(4):
            q = v[c] + 0.5
            out[p + c] = 0 if q < 0 else (255 if q > 255 else int(q))
    return out


def manual_with_lib(lib, lin, w, h, meta, icons, out_path):
    """build_manual.build with libtsuki_hud.so and the prebuilt icons (the same file)."""
    a = lib.decode_bc7(lin, w, h)
    buttons, column, icon, key_w = meta["buttons"], tuple(meta["column"]), meta["icon"], meta["key_w"]
    if column[1] >= w:
        print(f"WARNING: {out_path}: the table is {w} wide, narrower than the icon column: not built")
        return False
    boxes = find_icons(a, w, h, column)
    if len(boxes) != len(buttons):
        print(f"WARNING: {out_path}: {len(boxes)} icons found in the table ({len(buttons)} expected): not built")
        return False
    erased = lib.bleed_rgb(erase(a, w, h, boxes), w, h)
    blocks = lib.encode_bc7(erased, w, h)
    head = struct.pack("<4sIHHHH", b"NXHM", 1, w, h, len(buttons), meta["keys"])
    rows = b""
    for (x0, y0, x1, y1), b in zip(boxes, buttons):
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        rows += struct.pack("<HHHH", cx - key_w // 2, cy - icon // 2, key_w, icon) + b.encode().ljust(8, b"\0")
    with open(out_path, "wb") as f:
        f.write(head + rows + struct.pack("<I", len(blocks)) + blocks + icons)
    return True


# ------------------------------------------------------------------------------------------------------- main
def layer_stack(romfs, mods):
    """The romfs folders, lowest first, like build_hud_assets.layers: the base, then mods/<edition>/<name>/romfs in name
    order (a name starting with _ is disabled)."""
    out = [romfs]
    if mods and os.path.isdir(mods):
        for name in sorted(os.listdir(mods)):
            r = os.path.join(mods, name, "romfs")
            if not name.startswith("_") and os.path.isdir(r):
                out.append(r)
    return [p for p in out if os.path.isdir(p)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edition", required=True)
    ap.add_argument("--romfs", required=True, help="the base RomFS files (romfs_build of romfs_source.py prepare)")
    ap.add_argument("--mods", help="<port folder>/mods/<edition>")
    ap.add_argument("--out", required=True, help="<data root>/hud")
    ap.add_argument("--lib", help="libtsuki_hud.so")
    ap.add_argument("--prebuilt", help="the files hud_prebuilt.py made")
    ap.add_argument("--utils-root", help="without --lib: the repo root (utils/) for the numpy code")
    a = ap.parse_args()

    import build_hud_assets as A
    import ui_archive as U
    lib = None
    if a.lib:
        lib = Lib(a.lib)
        U.deswizzle = lib.deswizzle
        U.fnv1a64 = lib.fnv1a64
    else:
        try:
            import numpy  # noqa: F401
        except ImportError:
            print("ERROR: no --lib and no numpy: the HUD icons cannot be made")
            return 1
    pre = a.prebuilt if a.prebuilt and os.path.isdir(a.prebuilt) else None
    meta = icons = None
    if pre and os.path.isfile(os.path.join(pre, "manual.json")) and os.path.isfile(os.path.join(pre, "manual_icons.bin")):
        with open(os.path.join(pre, "manual.json"), encoding="utf-8") as f:
            meta = json.load(f)
        with open(os.path.join(pre, "manual_icons.bin"), "rb") as f:
            icons = f.read()

    stack = layer_stack(os.path.abspath(a.romfs), a.mods and os.path.abspath(a.mods))
    if not stack:
        print(f"ERROR: no RomFS in {a.romfs}")
        return 1
    print(f"HUD icons ({a.edition}): {len(stack)} RomFS layer(s)" + (", libtsuki_hud" if lib else ", numpy"))
    out = os.path.abspath(a.out)
    tmp = out + ".new"
    if os.path.exists(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)

    # manifest.txt (build_hud_assets.build_manifest over this stack); the controls tables are made below
    A.layers = lambda root, edition: stack
    tables = []
    root = os.path.dirname(stack[0])
    manifest = A.build_manifest(root, a.edition, os.path.join(tmp, "manifest.txt"), True, defer=tables)
    made_tables = 0
    for t in tables:
        lin, w, h, digest = t[1], t[2], t[3], t[4]
        path = os.path.join(tmp, f"manual_{digest:016x}.bin")
        try:
            if lib and meta and icons:
                ok = manual_with_lib(lib, lin, w, h, meta, icons, path)
            elif not lib and a.utils_root:
                import build_manual
                ok = build_manual.build(lin, w, h, os.path.abspath(a.utils_root), path)
            else:
                print(f"WARNING: {os.path.basename(path)}: no prebuilt icons for the controls table: not built")
                ok = False
        except Exception as e:  # one table that fails does not stop the rest
            print(f"WARNING: {os.path.basename(path)}: {type(e).__name__}: {e}")
            ok = False
        if ok:
            made_tables += 1
            print(f"    {os.path.basename(path)}: {os.path.getsize(path)} bytes")

    # the files that do not depend on the game
    for name in DEVICE_FILES:
        dst = os.path.join(tmp, name)
        if pre and os.path.isfile(os.path.join(pre, name)):
            shutil.copyfile(os.path.join(pre, name), dst)
            print(f"  {name}: from the APK")
        elif not lib and a.utils_root:
            ur = os.path.abspath(a.utils_root)
            if name.startswith("help_key_"):
                A.build_pad_atlas(ur, name[len("help_key_"):-4], dst, True)
            elif name == "keyboard_tiles.bin":
                A.build_keyboard(ur, dst, True)
            else:
                A.build_touch(ur, dst, True)
        else:
            print(f"WARNING: {name}: not in the APK: the game keeps its own for that part")

    files = [f for f in os.listdir(tmp) if os.path.isfile(os.path.join(tmp, f))]
    if not files:
        shutil.rmtree(tmp)
        print("HUD files=0 manifest=0 tables=0")
        return 1
    old = out + ".old"
    if os.path.exists(old):
        shutil.rmtree(old)
    if os.path.exists(out):
        os.rename(out, old)
    os.rename(tmp, out)
    if os.path.exists(old):
        shutil.rmtree(old)
    print(f"HUD files={len(files)} manifest={1 if manifest else 0} tables={made_tables}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
