#!/usr/bin/env python3
"""build_hud_assets.py - HUD button icons by device (NX_HUD_GLYPHS): the files the game reads from <data root>/hud.

  manifest.txt         hash of every help_key (button icon atlas) found in the edition's romfs and in its mod layers
                       (<root>/mods/<edition>/*/romfs, as the exe stacks them): the game only replaces a texture whose
                       untiled contents hash to one of these, so nothing else of the same size is touched
  help_key_xbox.bc7    Xbox atlas, raw BC7 blocks (384x256, row-major)  from utils/hud_sliced/xbox (slice_sheet.py)
  help_key_ps.bc7      PlayStation atlas, same                         from utils/hud_sliced/ps
  keyboard_tiles.bin   keyboard tiles (build_keyboard_tiles.py)         from utils/KeyboardButtons/keyboard-input-icons
  touch_icons.bin      the touch menu's buttons (Android), one atlas         from utils/hud_sliced/touch (build_touch_icons.py)
  manual_<hash>.bin    the controls table (conf_manual*) of each variant found, with its icon column erased, and the
                       icons to stamp on it (build_manual.py). Made from the user's own romfs; it stays in the data root.
The game's own help bar icons (Switch) are not copied anywhere: they stay in the romfs; for them only hashes are written.
Each output is rebuilt only when it is missing or older than its inputs (--force: always).

Usage (recomp_tsukihime.ps1 runs it after the build; also by hand):
  python tools/hud/build_hud_assets.py --edition japan [--root <port root>] [--force]
Exit code 0 unless something is really broken; a missing input only skips that output, with a warning (the game then
keeps the original icons for the device it cannot show).
"""
import argparse
import concurrent.futures
import contextlib
import glob
import io
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DATA_DIRS = {"japan": os.path.join("data", "tsuki"), "global": os.path.join("data", "tsuki_global")}
ATLAS_NAME = "help_key"
MANUAL_PREFIX = "conf_manual"  # conf_manual0_ja (the controls table); other languages keep the prefix


def newer(out, inputs):
    if not os.path.exists(out):
        return False
    t = os.path.getmtime(out)
    return all(os.path.getmtime(p) <= t for p in inputs if os.path.exists(p))


def scripts(*names):
    return [os.path.join(HERE, n) for n in names]


def from_other_edition(root, out, inputs, indent="  "):
    """AP_HUD_FAST: keyboard_tiles.bin, help_key_<pad>.bc7 and manual_<hash>.bin do not depend on the edition: if the
    other edition has an up-to-date copy, it is copied (the date is kept, so `newer` stays true). True if copied."""
    import shutil
    for d in DATA_DIRS.values():
        other = os.path.join(root, d, "hud", os.path.basename(out))
        if os.path.normcase(os.path.abspath(other)) == os.path.normcase(os.path.abspath(out)) or not newer(other, inputs):
            continue
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(other, out + ".tmp")
            os.replace(out + ".tmp", out)
        except OSError as e:
            print(f"{indent}{os.path.basename(out)}: could not copy it from {d} ({e}): building it")
            return False
        print(f"{indent}{os.path.basename(out)}: copied from {d} (same inputs)")
        return True
    return False


def layers(root, edition):
    """Romfs folders, lowest first: the base romfs, then <root>/mods/<edition>/<name>/romfs in name order (a name
    starting with _ is disabled), like the exe."""
    out = [os.path.join(root, DATA_DIRS[edition], "extract", "romfs")]
    if not os.path.isdir(out[0]):  # AP_ROMFS_DIRECT: no full extraction: the RomFS files of the build (romfs_source.py)
        out = [os.path.join(root, DATA_DIRS[edition], "romfs_build")]
    mods = os.path.join(root, "mods", edition)
    if os.path.isdir(mods):
        for name in sorted(os.listdir(mods)):
            r = os.path.join(mods, name, "romfs")
            if not name.startswith("_") and os.path.isdir(r):
                out.append(r)
    return [p for p in out if os.path.isdir(p)]


def resolve(stack, rel):
    """Top-most layer that has `rel` (relative path inside the romfs), or None."""
    for base in reversed(stack):
        p = os.path.join(base, rel)
        if os.path.isfile(p):
            return p
    return None


def wanted(name):
    return name == ATLAS_NAME or name.startswith(MANUAL_PREFIX)


def build_manifest(root, edition, out, force, defer=None):
    # AP_HUD_PARALLEL: with a list in `defer` the controls tables are not built here: their arguments are appended to it
    import ui_archive
    stack = layers(root, edition)
    if not stack:
        print(f"WARNING: no romfs for {edition} ({os.path.join(root, DATA_DIRS[edition], 'extract', 'romfs')}): "
              "no manifest, the game keeps its icons")
        return False
    rels = set()
    for base in stack:
        for p in glob.glob(os.path.join(base, "**", "*.hed"), recursive=True):
            stem = os.path.splitext(os.path.basename(p))[0].lower()
            if stem.endswith("allui"):
                rels.add(os.path.relpath(p, base))
    hashes = []
    inputs = []
    for rel in sorted(rels):
        stem = rel[:-4]
        # every layer view: the base alone and with the mods on top (a layer may replace only some of the 3 files)
        for top in range(1, len(stack) + 1):
            files = [resolve(stack[:top], stem + ext) for ext in (".hed", ".nam", ".mrg")]
            if not all(files):
                continue
            inputs += files
            try:
                found = ui_archive.find_textures(*files, wanted)
            except (OSError, ValueError, KeyError, IndexError) as e:
                print(f"WARNING: {files[2]}: {e}")
                continue
            for name, variants in sorted(found.items()):
                for fmt, w, h, lin, entry in variants:
                    digest = ui_archive.fnv1a64(lin)
                    line = f"{name} {w} {h} {fmt:#06x} {digest:016x}"
                    if line in hashes:
                        continue
                    hashes.append(line)
                    print(f"  {line}  ({os.path.relpath(files[2], root)}, {entry})")
                    if name.startswith(MANUAL_PREFIX):
                        if defer is None:
                            build_manual_variant(root, lin, w, h, digest, os.path.dirname(out), inputs, force)
                        else:
                            defer.append((root, lin, w, h, digest, os.path.dirname(out), list(inputs), force))
    if not hashes:
        print(f"WARNING: no {ATLAS_NAME} texture found in the {edition} romfs: no manifest, the game keeps its icons")
        return False
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="ascii", newline="\n") as f:
        f.write("# build_hud_assets.py: textures the game may replace (name width height format fnv1a64 of level 0)\n")
        f.write("\n".join(hashes) + "\n")
    return True


def build_manual_variant(root, lin, w, h, digest, out_dir, archives, force):
    import build_manual
    out = os.path.join(out_dir, f"manual_{digest:016x}.bin")
    icons = glob.glob(os.path.join(root, "utils", "hud_sliced", "*", "*.png"))
    inputs = archives + icons + scripts("build_manual.py", "build_help_key.py", "key_icons.py", "bc7.py", "imgops.py",
                                        "build_keyboard_tiles.py")
    if not force and newer(out, inputs):
        print(f"    {os.path.basename(out)}: up to date")
        return
    if not force and from_other_edition(root, out, inputs, "    "):  # AP_HUD_FAST
        return
    print(f"    {os.path.basename(out)}: building...")
    if build_manual.build(lin, w, h, root, out):
        print(f"    {os.path.basename(out)}: {os.path.getsize(out)} bytes")


def build_pad_atlas(root, dev, out, force):
    import bc7
    import build_help_key
    import numpy as np
    sliced = os.path.join(root, "utils", "hud_sliced")
    src_dir = os.path.join(sliced, dev)
    inputs = glob.glob(os.path.join(src_dir, "*.png")) + scripts("build_help_key.py", "bc7.py", "imgops.py",
                                                                  "build_hud_assets.py")
    if not os.path.isdir(src_dir):
        print(f"WARNING: {src_dir} is missing (slice_sheet.py output): no {dev} atlas")
        return
    if not force and newer(out, inputs):
        print(f"  {os.path.basename(out)}: up to date")
        return
    if not force and from_other_edition(root, out, inputs):  # AP_HUD_FAST
        return
    table = {"xbox": build_help_key.XBOX, "ps": build_help_key.PS}[dev]
    atlas = build_help_key.build(sliced, dev, table)
    data = bc7.encode_bc7(bc7.bleed_rgb(np.array(atlas)))
    os.makedirs(os.path.dirname(out), exist_ok=True)  # AP_HUD_FAST: the folder may not exist yet (no manifest written)
    with open(out, "wb") as f:
        f.write(data)
    print(f"  {os.path.basename(out)}: {len(data)} bytes")


def build_touch(root, out, force):
    import build_touch_icons
    inputs = build_touch_icons.sources(root) + scripts("build_touch_icons.py")
    if not force and newer(out, inputs):
        print(f"  {os.path.basename(out)}: up to date")
        return
    if not force and from_other_edition(root, out, inputs):  # AP_HUD_FAST
        return
    if build_touch_icons.build(root, out):
        print(f"  {os.path.basename(out)}: {os.path.getsize(out)} bytes")


def build_keyboard(root, out, force):
    import build_keyboard_tiles
    icons = os.path.join(root, "utils", "KeyboardButtons", "keyboard-input-icons")
    if not os.path.isdir(icons):
        print(f"WARNING: {icons} is missing: no keyboard tiles")
        return
    inputs = glob.glob(os.path.join(icons, "*.png")) + scripts("build_keyboard_tiles.py", "key_icons.py",
                                                              "build_help_key.py", "bc7.py", "imgops.py")
    if not force and newer(out, inputs):
        print(f"  {os.path.basename(out)}: up to date")
        return
    if not force and from_other_edition(root, out, inputs):  # AP_HUD_FAST
        return
    print("  keyboard_tiles.bin: encoding...")
    slots, _, tiles = build_keyboard_tiles.build_library(icons, out)
    print(f"  keyboard_tiles.bin: {len(slots)} slots, {len(tiles)} tiles, {os.path.getsize(out)} bytes")


# AP_HUD_PARALLEL: the independent builds in a pool of worker processes. A task is (label, function, arguments); the
# functions are the ones above, at module level so that Windows (spawn) can import them in the workers.
def _run_task(fn, args):
    """In the worker: runs one task with its output collected. Returns (output, error text or None, seconds)."""
    buf = io.StringIO()
    err = None
    t0 = time.time()
    with contextlib.redirect_stdout(buf):
        try:
            fn(*args)
        except Exception:  # reported by the caller; the other tasks go on
            err = traceback.format_exc()
    return buf.getvalue(), err, time.time() - t0


def build_parallel(root, edition, out_dir, force, jobs):
    t0 = time.time()
    tables = []
    build_manifest(root, edition, os.path.join(out_dir, "manifest.txt"), force, defer=tables)
    tasks = [("keyboard tiles", build_keyboard, (root, os.path.join(out_dir, "keyboard_tiles.bin"), force))]  # the longest first
    for t in tables:
        tasks.append((f"controls table manual_{t[4]:016x}", build_manual_variant, t))
    tasks.append(("touch buttons", build_touch, (root, os.path.join(out_dir, "touch_icons.bin"), force)))
    for dev in ("xbox", "ps"):
        tasks.append((f"{dev} atlas", build_pad_atlas, (root, dev, os.path.join(out_dir, f"help_key_{dev}.bc7"), force)))
    workers = max(1, min(jobs, len(tasks)))
    print(f"  {len(tasks)} tasks on {workers} worker process(es) (--jobs 1: one after the other)")
    failed = 0
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [(label, pool.submit(_run_task, fn, args)) for label, fn, args in tasks]
        for label, fut in futures:  # printed in the order the tasks were queued
            try:
                out, err, secs = fut.result()
            except Exception:  # the worker itself died
                out, err, secs = "", traceback.format_exc(), 0.0
            print(f"  [{label}] ({secs:.1f} s)")
            for line in out.splitlines():
                print(line)
            if err:
                failed += 1
                print(f"ERROR in {label}:")
                print(err)
    print(f"  HUD icons done in {time.time() - t0:.1f} s" + (f"; {failed} task(s) FAILED" if failed else ""))
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edition", required=True, choices=sorted(DATA_DIRS))
    ap.add_argument("--root", default=os.path.normpath(os.path.join(HERE, os.pardir, os.pardir)),
                    help="port root (default: two folders above this script)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--jobs", type=int, default=0,
                    help="worker processes (default 0 = number of CPUs minus one, at most one per task; 1 = one task after the other)")
    a = ap.parse_args()
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
        import texture2ddecoder  # noqa: F401
    except ImportError as e:
        print(f"WARNING: {e.name} is missing in this python (tools\\install_requirements.ps1 -From 6): HUD icons skipped")
        return 0
    root = os.path.abspath(a.root)
    out_dir = os.path.join(root, DATA_DIRS[a.edition], "hud")
    print(f"HUD icons ({a.edition}) -> {os.path.relpath(out_dir, root)}")
    jobs = a.jobs if a.jobs > 0 else max(1, (os.cpu_count() or 1) - 1)  # AP_HUD_PARALLEL: leave one CPU free
    if jobs == 1:
        build_manifest(root, a.edition, os.path.join(out_dir, "manifest.txt"), a.force)
        for dev in ("xbox", "ps"):
            build_pad_atlas(root, dev, os.path.join(out_dir, f"help_key_{dev}.bc7"), a.force)
        build_keyboard(root, os.path.join(out_dir, "keyboard_tiles.bin"), a.force)
        build_touch(root, os.path.join(out_dir, "touch_icons.bin"), a.force)
        return 0
    return build_parallel(root, a.edition, out_dir, a.force, jobs)


if __name__ == "__main__":
    sys.exit(main())
