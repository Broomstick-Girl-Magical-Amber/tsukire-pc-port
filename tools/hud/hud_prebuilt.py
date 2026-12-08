#!/usr/bin/env python3
"""hud_prebuilt.py - MAINTAINER (tools/android/android_kit.ps1 runs it when an APK gets the recompilation kit): the HUD
files that do not depend on the game, for the phone.

The phone's Python has no numpy or Pillow. What build_hud_assets.py makes from the repo's own images (utils/) is the
same for every player, so it is made here once, with this PC's venv, and goes into the kit (scripts/hud_prebuilt):
  help_key_xbox.bc7, help_key_ps.bc7   the pad atlases                    (build_hud_assets.build_pad_atlas)
  keyboard_tiles.bin                   the keyboard tiles                 (build_hud_assets.build_keyboard)
  touch_icons.bin                      the touch menu's buttons           (build_hud_assets.build_touch)
  manual_icons.bin                     the icons stamped on the controls table (build_manual.icons_section)
  manual.json                          the controls table's layout the phone needs (rows, column, icon sizes)
What comes from the player's RomFS (manifest.txt, the controls table itself) is made on the phone by phone_hud.py.
Nothing from the game is read or written here.

Usage:  python tools/hud/hud_prebuilt.py --root <repo root> --out <folder>
Exit code 0 when every file was made; 1 otherwise (the files that could be made are kept).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, help="the repo root (utils/, resources/fonts)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError as e:
        print(f"ERROR: {e.name} is missing in this python (tools\\install_requirements.ps1)")
        return 1
    import build_hud_assets as A
    import build_manual as M
    root = os.path.abspath(a.root)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    for dev in ("xbox", "ps"):
        A.build_pad_atlas(root, dev, os.path.join(out, f"help_key_{dev}.bc7"), True)
    A.build_keyboard(root, os.path.join(out, "keyboard_tiles.bin"), True)
    A.build_touch(root, os.path.join(out, "touch_icons.bin"), True)
    icons = M.icons_section(root)
    with open(os.path.join(out, "manual_icons.bin"), "wb") as f:
        f.write(icons)
    print(f"  manual_icons.bin: {len(icons)} bytes")
    meta = {"format": 1, "buttons": M.BUTTONS, "column": list(M.COLUMN), "icon": M.ICON, "key_w": M.KEY_W,
            "keys": len(M.VK), "version": 1}
    with open(os.path.join(out, "manual.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=1)
        f.write("\n")
    want = ["help_key_xbox.bc7", "help_key_ps.bc7", "keyboard_tiles.bin", "touch_icons.bin", "manual_icons.bin", "manual.json"]
    missing = [w for w in want if not os.path.isfile(os.path.join(out, w))]
    if missing:
        print(f"WARNING: not made: {', '.join(missing)}")
        return 1
    print(f"HUD prebuilt: {len(want)} files in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
