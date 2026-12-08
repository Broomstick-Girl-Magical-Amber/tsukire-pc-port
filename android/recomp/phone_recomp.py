"""phone_recomp.py - Recompiles the game on the phone itself, from the player's own dump (the APK's recompilation kit).

The same steps tools/recomp_tsukihime.ps1 + tools/android/build_game.ps1 + tools/android/phone_data.ps1 do on a PC, with
the same scripts and the same recipe (tools/internal/recipe.json), for the Android build only. Nothing of the game comes
with the APK: everything is made here from the dump and prod.keys the player put in the port folder.

  1 dump       find the dump (.xci/.nsp in the port folder, or --dump) and its edition (program ID; romfs_source.py info)
  2 prepare    romfs_source.py prepare: romfs_source.bin, the exefs and the build files (shader/, *allui) (no extraction)
  3 verify     program ID of main.npdm and build ID of main, against the recipe
  4 updates    <port>/updates/*.nsp of this edition (updates, translations...): mods_nsp.py mod against the dump, as
               recomp_tsukihime.ps1 does: the romfs files that differ go to <port>/mods/<ed>/<name>/romfs (a layer the
               game reads), the exefs and mod.json to data/<ed>/updates/<name>; an update with its own main is
               recompiled from that main. Layers copied by hand to mods/<ed> are used as they are.
  5 analysis   nso2bin.py -> data/<ed>/analysis/main.bin, sdk.bin (+ main_source.txt)
  6 recompile  python -m recomp for main and sdk at the same time (bases and NX_RECOMP_* of the recipe) -> <work>/gen
  7 fonts      the shared font and the side-bar images of the repo (never replaces the player's own images)
  8 hud        tools/hud/phone_hud.py: the HUD icons by device -> data/<ed>/hud (never fatal: without them the game
               keeps the Switch icons)
  9 shaders    tsuki_shaders_offline.py (base RomFS + the active layers) + spirv_harness -> data/<ed>/spirv
 10 build      clang compiles <work>/gen (in parallel) and links it with the Android pack -> data/<ed>/android/lib<game>.so
Intermediate files go to --work (gen, objects, ...) and are deleted at the end (--keep-work keeps them). A run that
stops (cancel, a crash, the phone killed it) is resumed by the next one with the same dump and recipe: finished steps
and compiled objects are kept until the end.

Lines for the launcher (RecompService.java) start with "@@ ":
  @@ DUMP edition=<e> program_id=<id> size=<bytes> path=<path>
  @@ CHOOSE <edition> <edition>                                       (dumps of both editions and no --edition)
  @@ STEP <n> <total> <name> <text>
  @@ PROGRESS <done> <total> <text>
  @@ WARN <text>
  @@ RESULT ok edition=<e> lib=<path> seconds=<n>    |    @@ RESULT fail <text>    |    @@ RESULT cancelled
Cancel: create <work>/cancel (the launcher does) or send SIGTERM: the running tools are stopped, finished work is kept.

On the phone (RecompService.java gives the paths):
  python phone_recomp.py --root <port folder> --scripts <kit>/scripts --pack <kit>/pack --work <app files>/recomp
      --llvm <libtsuki_llvm.so> --ld-path <kit>/bin/ld.lld --resource-dir <kit>/tools/clang/lib/clang/<n>
      [--hud-lib <libtsuki_hud.so>] --harness <libtsuki_harness.so> [--edition japan|global] [--dump <path>] [--jobs N]
Updates and mods, as on the PC: an .nsp whose name starts with _ is skipped; once processed the .nsp can be deleted
(the update stays while its folder mods/<ed>/<name> exists: rename it to _<name> to disable it, delete it to remove it,
then recompile). Two active updates with different mains cannot be combined; any other exefs module changed is refused.
On a PC, to try it (the clang of the PC install, the harness of the port; nothing is installed on a phone):
  python android/recomp/phone_recomp.py --root <a test folder with the dump and data/prod.keys> --scripts .
      --pack _prepare/android-pack --work <scratch> --clang <llvm>/bin/clang++ --harness dotnet <...>/spirv_harness.dll
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

VERSION = 2
STEPS = ["dump", "prepare", "verify", "updates", "analysis", "recompile", "fonts", "hud", "shaders", "build"]
UPDATE_SPACE = 1 << 30   # free space wanted on top of the size of an .nsp being processed
WORK_FREE = 3 << 30   # free space wanted for <work>: gen (~0.4 GB), objects, the build files and some margin
DATA_FREE = 200 << 20  # in the port folder: analysis, spirv, the library

_procs = set()
_procs_lock = threading.Lock()
_cancelled = False


class Cancelled(Exception):
    pass


class Failed(Exception):
    pass


def emit(kind, text=""):
    print(f"@@ {kind} {text}".rstrip(), flush=True)


def info(text):
    print(f"   {text}", flush=True)


def warn(text):
    emit("WARN", text)


def fail(text):
    raise Failed(text)


def check_cancel(work):
    if _cancelled or (work and os.path.exists(os.path.join(work, "cancel"))):
        raise Cancelled()


def stop_all():
    with _procs_lock:
        for p in list(_procs):
            try:
                p.kill()
            except OSError:
                pass


def on_sigterm(signum, frame):
    global _cancelled
    _cancelled = True
    stop_all()


def run(cmd, cwd=None, env=None, work=None, on_line=None, quiet=False):
    """Runs a tool, streaming its output (to on_line, or to this output); returns (code, last lines)."""
    check_cancel(work)
    env = dict(env if env is not None else os.environ)
    env["PYTHONUNBUFFERED"] = "1"   # the progress lines of the python sub-steps as they come
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace", bufsize=1)
    with _procs_lock:
        _procs.add(p)
    tail = []
    try:
        for line in p.stdout:
            line = line.rstrip("\n")
            tail = (tail + [line])[-40:]
            if on_line:
                on_line(line)
            elif not quiet:
                info(line)
        code = p.wait()
    finally:
        with _procs_lock:
            _procs.discard(p)
    check_cancel(work)
    return code, tail


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def free_bytes(path):
    os.makedirs(path, exist_ok=True)
    s = os.statvfs(path) if hasattr(os, "statvfs") else None
    if s:
        return s.f_bavail * s.f_frsize
    return shutil.disk_usage(path).free


def replace_file(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def replace_tree(src, dst):
    """dst becomes src (a folder), as close to atomic as two renames get."""
    old = dst + ".old_phone_recomp"
    if os.path.exists(old):
        shutil.rmtree(old)
    if os.path.exists(dst):
        os.rename(dst, old)
    shutil.copytree(src, dst)
    if os.path.exists(old):
        shutil.rmtree(old)


# ---------------------------------------------------------------------------------------------------------- inputs
def container_type(path):
    try:
        with open(path, "rb") as f:
            b = f.read(0x104)
    except OSError:
        return None
    if b[:4] == b"PFS0":
        return "nsp"
    if len(b) >= 0x104 and b[0x100:0x104] == b"HEAD":
        return "xci"
    return None


def find_keys(root):
    """data/prod.keys; one left in the root is moved there (as the PC does)."""
    in_data = os.path.join(root, "data", "prod.keys")
    in_root = os.path.join(root, "prod.keys")
    if os.path.isfile(in_data):
        return in_data
    if os.path.isfile(in_root):
        os.makedirs(os.path.dirname(in_data), exist_ok=True)
        shutil.move(in_root, in_data)
        info("prod.keys moved from the port folder to data/ (not read by the game)")
        return in_data
    fail("there is no prod.keys (put it in the port folder or in data/)")


def program_id_of_npdm(path):
    b = open(path, "rb").read()
    if b[:4] != b"META":
        fail(f"{path} is not an NPDM")
    aci = struct.unpack_from("<I", b, 0x70)[0]
    if b[aci:aci + 4] != b"ACI0":
        fail(f"{path} has no ACI0")
    return struct.unpack_from("<Q", b, aci + 0x10)[0]


def build_id_of_nso(path):
    b = open(path, "rb").read(0x60)
    if b[:4] != b"NSO0":
        fail(f"{path} is not an NSO")
    return b[0x40:0x54].hex()


class Ctx:
    pass


def identify(c, path):
    """Program ID of a dump (romfs_source.py info), or None."""
    code, tail = run([c.python, c.romfs_source, "info", "--keys", c.keys, "--input", path], cwd=c.tools_internal, quiet=True)
    for line in tail:
        if line.startswith("PROGRAMID="):
            return line.split("=", 1)[1].strip().upper()
    if code == 3:   # SKIP: no base program (an update, a DLC)
        return None
    raise Failed(f"cannot read {os.path.basename(path)}: " + " | ".join(tail[-3:]))


def dumps(c):
    """[(edition, program_id, path)] for the dumps of the port folder (+ --dump)."""
    cands = []
    if c.dump:  # AP_ANDROID_DUMP_NOTICE: the dump chosen in the app, wherever it is
        info(f"chosen dump: {c.dump}")
        if os.path.isfile(c.dump):
            cands.append(os.path.abspath(c.dump))
        else:
            warn(f"the chosen dump {c.dump} cannot be read")
    for f in sorted(os.listdir(c.root)):
        p = os.path.join(c.root, f)
        if os.path.isfile(p) and f.lower().endswith((".xci", ".nsp")) and os.path.abspath(p) not in cands:
            cands.append(p)
    by_pid = {e["program_id"].upper(): n for n, e in c.recipe["editions"].items()}
    out = []
    for p in cands:
        if not container_type(p):
            warn(f"{os.path.basename(p)}: neither NSP nor XCI, ignored")
            continue
        pid = identify(c, p)
        if pid is None:
            info(f"{os.path.basename(p)}: no base program (an update or a DLC?), ignored: updates go in the updates folder")
            continue
        if pid not in by_pid:
            warn(f"{os.path.basename(p)}: program ID {pid}, not an edition of the recipe, ignored")
            continue
        out.append((by_pid[pid], pid, p))
    return out


# ---------------------------------------------------------------------------------------------------------- state
class State:
    """<work>/state.json: what the finished steps were made from; another dump or recipe starts over."""

    def __init__(self, work, key):
        self.path = os.path.join(work, "state.json")
        self.key = key
        self.done = []
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("key") == key:
                self.done = list(d.get("done", []))
        except (OSError, ValueError):
            pass

    def finished(self, step):
        return step in self.done

    def mark(self, step):
        if step not in self.done:
            self.done.append(step)
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"key": self.key, "done": self.done}, f)
        os.replace(self.path + ".tmp", self.path)


# ---------------------------------------------------------------------------------------------------------- steps
def step(c, n, name, text):
    check_cancel(c.work)
    emit("STEP", f"{n} {len(STEPS)} {name} {text}")


def do_prepare(c):
    stage = os.path.join(c.work, "prepare")
    if os.path.exists(stage):
        shutil.rmtree(stage)
    os.makedirs(stage)
    cmd = [c.python, c.romfs_source, "prepare", "--keys", c.keys, "--input", c.dump_path, "--program-id", c.ed["program_id"],
           "--source", os.path.join(stage, "romfs_source.bin"), "--build-romfs", os.path.join(stage, "romfs_build"),
           "--exefs", os.path.join(stage, "exefs")]
    kv = {}

    def line(l):
        if l.startswith("PREPARE "):
            for p in l[8:].split(" "):
                if "=" in p:
                    k, v = p.split("=", 1)
                    kv[k] = v
        else:
            info(l.strip())
    code, tail = run(cmd, cwd=c.tools_internal, work=c.work, on_line=line)
    if code != 0:
        fail("romfs_source.py prepare failed: " + " | ".join(tail[-3:]))
    for f in ("exefs/main", "exefs/main.npdm", "exefs/sdk", "romfs_build/shader", "romfs_source.bin"):
        if not os.path.exists(os.path.join(stage, f)):
            fail(f"prepare left no {f}")
    n = int(kv.get("files", "0"))
    if n != int(c.ed["romfs_files"]):
        warn(f"the RomFS has {n} files; the {c.edition} edition of the recipe has {c.ed['romfs_files']}")
    replace_file(os.path.join(stage, "romfs_source.bin"), os.path.join(c.data, "romfs_source.bin"))


def do_verify(c):
    exefs = os.path.join(c.work, "prepare", "exefs")
    pid = program_id_of_npdm(os.path.join(exefs, "main.npdm"))
    if f"{pid:016X}" != c.ed["program_id"].upper():
        fail(f"main.npdm is from program ID {pid:016X}, not {c.ed['program_id']}")
    bid = build_id_of_nso(os.path.join(exefs, "main"))
    if bid != c.ed["build_id"]:
        msg = (f"build ID of main {bid}, not {c.ed['build_id']}: the recompiler's options of the recipe are measured "
               f"for that binary")
        if c.force_build_id:
            warn(msg)
        else:
            fail(msg + " (another version of the game: a base dump without updates is needed)")
    info(f"main.npdm {pid:016X}; build ID {bid} OK")


def do_analysis(c):
    exefs = os.path.join(c.work, "prepare", "exefs")
    an = os.path.join(c.data, "analysis")
    os.makedirs(an, exist_ok=True)
    for m in ("main", "sdk"):
        tmp = os.path.join(c.work, f"{m}.bin")
        nso = c.main_nso if m == "main" else os.path.join(exefs, m)   # main: the base one or the one of the updates
        code, tail = run([c.python, c.nso2bin, nso, tmp], cwd=c.work, work=c.work, quiet=True)
        if code != 0:
            fail(f"nso2bin {m} failed: " + " | ".join(tail[-3:]))
        replace_file(tmp, os.path.join(an, f"{m}.bin"))
        info(f"analysis/{m}.bin ({os.path.getsize(tmp) / (1 << 20):.1f} MB)")
    with open(os.path.join(an, "main_source.txt"), "w", newline="") as f:   # read by the game (mods that need a main)
        f.write(sha256_file(c.main_nso).upper() + "\r\n")


EMITTED = re.compile(r"emitted (\d+)/(\d+) functions")


def do_recompile(c):
    exefs = os.path.join(c.work, "prepare", "exefs")
    gen = os.path.join(c.work, "gen")
    if os.path.exists(gen):
        shutil.rmtree(gen)
    env = dict(os.environ)
    for k in [k for k in env if k.startswith("NX_RECOMP_")]:
        del env[k]
    env.update(c.ed["recomp_env"])
    env["PYTHONPATH"] = c.framework + os.pathsep + env.get("PYTHONPATH", "")
    shown = ", ".join(f"{k}={v}" if k != "NX_RECOMP_HOOKS" else f"{k}={len([h for h in v.split(';') if h])} hooks"
                      for k, v in c.ed["recomp_env"].items())
    info(f"recompiler: {shown}")
    if c.main_from:
        info(f"main of the updates: {c.main_from}")
    progress = {"main": (0, 1), "sdk": (0, 1)}
    results = {}

    def one(m):
        def line(l):
            g = EMITTED.search(l)
            if g:
                progress[m] = (int(g.group(1)), int(g.group(2)))
                done = sum(d for d, _ in progress.values())
                total = sum(t for _, t in progress.values())
                emit("PROGRESS", f"{done} {total} functions")
            if l.strip():
                info(f"[{m}] {l.strip()}")
        nso = c.main_nso if m == "main" else os.path.join(exefs, m)
        results[m] = run([c.python, "-m", "recomp", nso, os.path.join(gen, m), "--name", m,
                          "--base", c.recipe["bases"][m]], cwd=c.framework, env=env, work=c.work, on_line=line)

    threads = [threading.Thread(target=one, args=(m,)) for m in ("main", "sdk")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    check_cancel(c.work)
    for m in ("main", "sdk"):
        code, tail = results.get(m, (1, ["did not run"]))
        if code != 0:
            fail(f"recomp {m} failed: " + " | ".join(tail[-3:]))
        d = os.path.join(gen, m)
        for f in ("funcs.h", "table.cpp", "report.txt"):
            if not os.path.isfile(os.path.join(d, f)):
                fail(f"recomp {m} left no {f}")
        if not glob.glob(os.path.join(d, "code_*.cpp")):
            fail(f"recomp {m} left no code_*.cpp")


def do_fonts(c):
    dst = os.path.join(c.data, "fonts", "shared_0.ttf")
    want = c.recipe["font_sha256"].upper()
    if os.path.isfile(dst) and sha256_file(dst).upper() == want:
        info("fonts/shared_0.ttf present")
    else:
        src = os.path.join(c.scripts, "resources", "fonts", "shared_0.ttf")
        if not os.path.isfile(src):
            fail("the kit has no resources/fonts/shared_0.ttf")
        if sha256_file(src).upper() != want:
            warn("the font of the kit differs from the recipe's SHA-256 (copied anyway)")
        replace_file(src, dst)
        for extra in ("OFL.txt", "README.txt"):
            e = os.path.join(c.scripts, "resources", "fonts", extra)
            if os.path.isfile(e):
                replace_file(e, os.path.join(c.data, "fonts", extra))
        info("fonts/shared_0.ttf copied (Noto Sans JP, OFL)")
    # side-bar images (as recomp_tsukihime.ps1 BarImages): never replaces the player's own, border.* wins
    if glob.glob(os.path.join(c.data, "border.*")):
        info("border.* is in the data folder: side-bar defaults not needed")
        return
    for side in ("left_border", "right_border"):
        if any(os.path.isfile(os.path.join(c.data, f"{side}.{x}")) for x in ("png", "jpg", "jpeg")):
            info(f"{side}: yours is kept")
            continue
        src = os.path.join(c.scripts, "media", f"{side}.png")
        if os.path.isfile(src):
            replace_file(src, os.path.join(c.data, f"{side}.png"))
            info(f"{side}.png copied")


# ------------------------------------------------------------------------------------------- updates and mods
def mods_dir(c):
    return os.path.join(c.root, "mods", c.edition)


def is_update_layer(d):
    """A layer of mods/<ed> made from an update (from_update.txt); the others were copied by hand and are not touched."""
    return os.path.isfile(os.path.join(d, "from_update.txt"))


def update_nsps(c):
    d = os.path.join(c.root, "updates")
    if not os.path.isdir(d):
        return []
    return sorted(os.path.join(d, f) for f in os.listdir(d)
                  if f.lower().endswith(".nsp") and os.path.isfile(os.path.join(d, f)))


def layer_name(path):
    return re.sub(r"[^A-Za-z0-9._()\[\] +-]", "_", os.path.splitext(os.path.basename(path))[0])


def mod_stamp(c, f):
    """Identity of a processed .nsp: name, size, date and the version of mods_nsp.py (a new one processes it again)."""
    st = os.stat(f)
    return f"{os.path.basename(f)}|{st.st_size}|{int(st.st_mtime)}|{sha256_file(c.mods_py)[:16]}"


def read_text(p):
    with open(p, encoding="utf-8", errors="replace") as fh:
        return fh.read().strip()


def write_crlf(p, text):
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(text + "\r\n")


def do_updates(c):
    """recomp_tsukihime.ps1 StepUpdates, against the dump (the base romfs is read from it, no index needed)."""
    base_exefs = os.path.join(c.work, "prepare", "exefs")
    c.main_nso = os.path.join(base_exefs, "main")
    c.main_from = ""
    upd = os.path.join(c.data, "updates")
    mods = mods_dir(c)
    nsps = update_nsps(c)
    nsps += [p for p in picked_nsps(c) if layer_name(p) not in {layer_name(n) for n in nsps}]   # AP_ANDROID_UPDATE_PICK
    drop_unpicked(c)
    for f in [f for f in nsps if os.path.basename(f).startswith("_")]:
        info(f"updates/{os.path.basename(f)}: skipped (starts with _)")
    nsps = [f for f in nsps if not os.path.basename(f).startswith("_")]
    if nsps:
        info(f"updates: {len(nsps)} .nsp in {os.path.join(c.root, 'updates')}")
    for i, f in enumerate(nsps):
        check_cancel(c.work)
        base = os.path.basename(f)
        name = layer_name(f)
        dst, layer = os.path.join(upd, name), os.path.join(mods, name)
        src = os.path.join(dst, "source.txt")
        stamp = mod_stamp(c, f)
        if is_update_layer(os.path.join(mods, "_" + name)):
            info(f"{base}: disabled (mods/{os.path.basename(mods)}/_{name}): not processed")
            continue
        if (os.path.isfile(os.path.join(dst, "mod.json")) and os.path.isfile(src) and read_text(src) == stamp
                and is_update_layer(layer)):
            info(f"{base}: already processed (the .nsp can be deleted)")
            continue
        if os.path.exists(dst) and not os.path.isfile(src):
            fail(f"{dst} exists and was not made by the recompilation: move it away")
        if os.path.exists(layer) and not is_update_layer(layer):
            fail(f"{layer} exists and is not the romfs of an update (a mod copied by hand with the same name): rename one of them")
        os.makedirs(upd, exist_ok=True)
        tmp = os.path.join(upd, "_new_" + name)
        if os.path.exists(tmp):
            shutil.rmtree(tmp)
        need = os.path.getsize(f) + UPDATE_SPACE
        if free_bytes(upd) < need:
            fail(f"{base}: about {need >> 20} MB free are needed in the port folder and there are {free_bytes(upd) >> 20}")
        info(f"{base}: extracting what differs from the base (reads the whole patch)")
        emit("PROGRESS", f"{i} {len(nsps)} updates")
        t0 = time.time()
        code, tail = run([c.python, c.mods_py, "mod", "--keys", c.keys, "--nsp", f, "--program-id", c.ed["program_id"],
                          "--base-dump", c.dump_path, "--base-exefs", base_exefs, "--out", tmp],
                         cwd=c.tools_internal, work=c.work)
        if code != 0 and os.path.exists(tmp):
            shutil.rmtree(tmp)
        if code == 3:
            info(f"{base}: it is not for the {c.edition} edition (skipped)")
            continue
        if code != 0:
            fail(f"mods_nsp.py failed with {base} (code {code}): " + " | ".join(tail[-3:]))
        with open(os.path.join(tmp, "mod.json"), encoding="utf-8") as fh:
            j = json.load(fh)
        # the layer mods/<ed>/<name>: always, even without romfs changes (it is the switch of the update)
        if os.path.exists(layer):
            shutil.rmtree(layer)
        os.makedirs(layer)
        rom = os.path.join(tmp, "romfs")
        if os.path.isdir(rom):
            os.replace(rom, os.path.join(layer, "romfs"))
        else:
            os.makedirs(os.path.join(layer, "romfs"))
        write_crlf(os.path.join(layer, "from_update.txt"),
                   f"romfs of the update {base} ({c.edition} edition), made by the recompilation on the phone. To disable "
                   f"the update rename this folder to _{name}; to remove it delete the folder. Then recompile.")
        if "main" in (j.get("exefs_different") or []):
            write_crlf(os.path.join(layer, "requires_main.txt"), sha256_file(os.path.join(tmp, "exefs", "main")).upper())
        write_crlf(os.path.join(tmp, "source.txt"), stamp)
        if f in picked_nsps(c):   # AP_ANDROID_UPDATE_PICK: chosen in the app; its layer goes when it is no longer chosen
            write_crlf(os.path.join(tmp, "picked.txt"), f)
        if os.path.exists(dst):
            shutil.rmtree(dst)
        os.replace(tmp, dst)
        info(f"{base}: processed in {time.time() - t0:.0f} s (the .nsp can be deleted now)")
    if nsps:
        emit("PROGRESS", f"{len(nsps)} {len(nsps)} updates")
    # active updates: the processed ones whose layer is in mods/<ed>; _<name> = disabled (kept); no layer = removed
    active = []
    if os.path.isdir(upd):
        for d in sorted(os.listdir(upd)):
            full = os.path.join(upd, d)
            if not os.path.isdir(full):
                continue
            if d.startswith("_new_"):   # a run that was cut
                shutil.rmtree(full)
                continue
            if not (os.path.isfile(os.path.join(full, "source.txt")) and os.path.isfile(os.path.join(full, "mod.json"))):
                continue
            if is_update_layer(os.path.join(mods, d)):
                active.append(d)
            elif is_update_layer(os.path.join(mods, "_" + d)):
                info(f"updates: {d} disabled (mods/{os.path.basename(mods)}/_{d})")
            else:
                shutil.rmtree(full)
                info(f"updates: {d} removed (its folder mods/{os.path.basename(mods)}/{d} is gone)")
    mains = []
    for name in active:
        with open(os.path.join(upd, name, "mod.json"), encoding="utf-8") as fh:
            j = json.load(fh)
        diff = list(j.get("exefs_different") or [])
        other = [m for m in diff if m != "main"]
        if other:
            fail(f"{j.get('nsp', name)} changes {', '.join(other)} besides main: not supported (the recompiler's options "
                 f"are measured for the base sdk)")
        if "main" in diff:
            mains.append((str(j.get("main_sha256")), str(j.get("nsp", name)), os.path.join(upd, name, "exefs", "main")))
        info(f"update {j.get('nsp', name)} active: romfs changed {j.get('changed')}, new {j.get('new')}; "
             f"main {'own (recompiled)' if 'main' in diff else 'the base one'}")
    if len({m[0] for m in mains}) > 1:
        fail("these active updates carry different main and cannot be combined (disable all but one: rename its folder "
             f"in mods/{os.path.basename(mods)} to _<name>): " + "; ".join(f"{m[1]}: main {m[0][:16]}" for m in mains))
    if mains:
        c.main_nso = mains[0][2]
        c.main_from = ", ".join(m[1] for m in mains)
    layers = active_layers(c)
    info(f"mods/{os.path.basename(mods)}: " + (", ".join(os.path.basename(x) for x in layers) if layers else "no layers"))


def active_layers(c):
    """The layers of mods/<ed> the game loads with this main (same rule as hle_fs.cpp): not starting with _ or ., and
    without requires_main.txt or with the SHA-256 of this main."""
    mods = mods_dir(c)
    if not os.path.isdir(mods):
        return []
    want = sha256_file(c.main_nso).lower()
    out = []
    for d in sorted(os.listdir(mods)):
        full = os.path.join(mods, d)
        if d.startswith(("_", ".")) or not os.path.isdir(full):
            continue
        req = os.path.join(full, "requires_main.txt")
        if os.path.isfile(req) and read_text(req).lower() != want:
            continue
        out.append(full)
    return out


def active_shader_dirs(c):
    return [os.path.join(d, "romfs", "shader") for d in active_layers(c) if os.path.isdir(os.path.join(d, "romfs", "shader"))]


def inputs_key(c):
    """What of the port folder the run depends on besides the dump: the .nsp of updates/ and the layers copied by hand."""
    nsps = []
    for f in update_nsps(c):
        st = os.stat(f)
        nsps.append([os.path.basename(f), st.st_size, int(st.st_mtime)])
    hand = []
    mods = mods_dir(c)
    if os.path.isdir(mods):
        hand = sorted(d for d in os.listdir(mods) if os.path.isdir(os.path.join(mods, d)) and not is_update_layer(os.path.join(mods, d)))
    return [nsps, hand, picked_key(c)]   # AP_ANDROID_UPDATE_PICK


# ---------------------------------------------------------------------------------- updates chosen in the app
# AP_ANDROID_UPDATE_PICK (apply_android_update_pick.py)
def picked_nsps(c):
    """The .nsp chosen in the app for this edition (or for no edition in particular) that are there now."""
    out = []
    for ed, p in getattr(c, "picked", []):
        if ed not in (None, c.edition):
            continue
        if os.path.isfile(p):
            out.append(p)
    return out


def picked_key(c):
    out = []
    for p in picked_nsps(c):
        st = os.stat(p)
        out.append([p, st.st_size, int(st.st_mtime)])
    return out


def drop_unpicked(c):
    """A layer made from a .nsp chosen in the app goes once that .nsp is no longer chosen (and is not in updates/). A
    chosen .nsp that cannot be read now (a card taken out) keeps its layer."""
    upd = os.path.join(c.data, "updates")
    if not os.path.isdir(upd):
        return
    chosen = {os.path.abspath(p) for ed, p in getattr(c, "picked", []) if ed in (None, c.edition)}
    for ed, p in getattr(c, "picked", []):
        if ed in (None, c.edition) and not os.path.isfile(p):
            warn(f"the update chosen in the app cannot be read now, its last processing is kept: {p}")
    in_folder = {os.path.basename(p) for p in update_nsps(c)}
    for d in sorted(os.listdir(upd)):
        mark = os.path.join(upd, d, "picked.txt")
        if not os.path.isfile(mark):
            continue
        path = read_text(mark)
        if os.path.abspath(path) in chosen or os.path.basename(path) in in_folder:
            continue
        layer = os.path.join(mods_dir(c), d)
        if is_update_layer(layer):
            shutil.rmtree(layer)
        info(f"update {os.path.basename(path)} is no longer chosen in the app: removed")


# --------------------------------------------------------------------------------------------------------- HUD
def do_hud(c):
    """tools/hud/phone_hud.py -> data/<ed>/hud. Never fatal: without it the game keeps the Switch icons."""
    if not os.path.isfile(c.phone_hud):
        warn("tools/hud/phone_hud.py is not in the kit: no HUD icons by device")
        return
    cmd = [c.python, c.phone_hud, "--edition", c.edition, "--romfs", os.path.join(c.work, "prepare", "romfs_build"),
           "--mods", mods_dir(c), "--out", os.path.join(c.data, "hud")]
    if c.hud_lib:
        cmd += ["--lib", c.hud_lib, "--prebuilt", os.path.join(c.scripts, "hud_prebuilt")]
    else:
        cmd += ["--utils-root", c.scripts]
    code, tail = run(cmd, cwd=c.work, work=c.work)
    if code != 0:
        warn(f"HUD icons not made (phone_hud.py code {code}): the game keeps the Switch icons")
        return
    last = [l for l in tail if l.startswith("HUD files=")]
    if last and " manifest=0" in last[-1]:
        warn("no HUD texture found in the RomFS: the game keeps the Switch icons in the help bar")


def shader_count(c, out=None):
    cmd = [c.python, c.shaders_py, "--maxwell", c.maxwell, "--romfs-shader",
           os.path.join(c.work, "prepare", "romfs_build", "shader"), "--main-bin", os.path.join(c.data, "analysis", "main.bin"),
           "--spirv", os.path.join(c.data, "spirv")]
    for d in active_shader_dirs(c):   # shaders that the layers of mods/<ed> add or change
        cmd += ["--romfs-shader", d]
    if out:
        cmd += ["--out", out]
    code, tail = run(cmd, cwd=c.work, work=c.work, quiet=True)
    if code != 0:
        fail("tsuki_shaders_offline.py failed: " + " | ".join(tail[-3:]))
    s = [l for l in tail if l.startswith("SUMMARY ")]
    if len(s) != 1:
        fail("tsuki_shaders_offline.py without its SUMMARY line")
    return {k: int(v) for k, v in (p.split("=") for p in s[0][8:].split())}


def do_shaders(c):
    spirv = os.path.join(c.data, "spirv")
    n = shader_count(c)
    info(f"shaders: {n['total']} (romfs {n['romfs']}, main {n['main']}); with .spv {n['with_spv']}, without {n['without_spv']}")
    if n["without_spv"] == 0:
        return
    base = os.path.join(c.work, "shaders")
    if os.path.exists(base):
        shutil.rmtree(base)
    sin, sout = os.path.join(base, "in"), os.path.join(base, "out")
    n2 = shader_count(c, sin)
    if n2["without_spv"] != n["without_spv"]:
        fail("the shader count changed between two runs")
    jobs = max(1, min(c.jobs, 8))
    done = [0]

    def line(l):
        if "\t" not in l and l.strip():
            info(l.strip())
    # spirv-val only when given (the PC's Vulkan SDK); the phone has none: the harness then does not validate
    val = ["--spirv-val", c.spirv_val] if c.spirv_val else ["--no-val"]
    emit("PROGRESS", f"0 {n['without_spv']} shaders")
    code, tail = run(c.harness + ["--batch", sin, "--out", sout, "--jobs", str(jobs)] + val, cwd=c.work, work=c.work, on_line=line)
    if code != 0:
        fail(f"spirv_harness failed (code {code}): " + " | ".join(tail[-3:]))
    res = os.path.join(sout, "results.tsv")
    if not os.path.isfile(res):
        fail("the harness wrote no results.tsv")
    lines = [l for l in open(res, encoding="utf-8").read().splitlines()]
    head = lines[0] if lines else ""
    if not head.startswith("hash\tgroup\tstage"):
        fail(f"results.tsv of the harness with another header: {head}")
    rows, spvs = [], []
    for l in lines[1:]:
        if not l:
            continue
        f = l.split("\t")
        if len(f) > 4 and f[4].startswith("ok") and os.path.isfile(os.path.join(sout, f[0] + ".spv")):
            rows.append(l)
            spvs.append(f[0])
        else:
            warn(f"shader {f[0]}: {f[4] if len(f) > 4 else '?'} {f[9] if len(f) > 9 else ''}".rstrip())
        done[0] += 1
    os.makedirs(spirv, exist_ok=True)
    dst = os.path.join(spirv, "results.tsv")
    if os.path.isfile(dst):   # keep the rows already there; the new ones at the end (as recomp_tsukihime.ps1)
        text = open(dst, encoding="utf-8", newline="").read()
        nl = "\r\n" if "\r\n" in text else "\n"
        have = {l.split("\t")[0] for l in re.split(r"\r?\n", text) if l}
        add = [r for r in rows if r.split("\t")[0] not in have]
        if text and not text.endswith("\n"):
            text += nl
        new_text = text + "".join(r + nl for r in add)
    else:
        add = rows
        new_text = "".join(r + "\r\n" for r in [head] + rows)
    for h in spvs:
        d = os.path.join(spirv, h + ".spv")
        if not os.path.exists(d):
            shutil.copyfile(os.path.join(sout, h + ".spv"), d)
    with open(dst + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write(new_text)
    os.replace(dst + ".tmp", dst)
    emit("PROGRESS", f"{n['without_spv']} {n['without_spv']} shaders")
    info(f"added {len(spvs)} .spv and {len(add)} rows to spirv/results.tsv")
    left = shader_count(c)["without_spv"]
    if left:
        warn(f"{left} shaders still without a .spv")


def compiler(c):
    if c.llvm:
        return [c.llvm, "clang", "--driver-mode=g++", "-fintegrated-cc1"]
    return [c.clang]


def do_build(c):
    a = c.recipe["android"]
    pj = json.load(open(os.path.join(c.pack, "pack.json"), encoding="utf-8"))
    game = c.ed["game"]
    runtime = os.path.join(c.pack, "runtime", game, "libruntime.a")
    if not os.path.isfile(runtime):
        fail(f"the pack has no runtime for {c.edition} (it has: {', '.join(pj.get('editions', []))})")
    sysroot = os.path.join(c.pack, "sysroot")
    lib_api = os.path.join(sysroot, "usr", "lib", "aarch64-linux-android", "30")
    lib_arch = os.path.join(sysroot, "usr", "lib", "aarch64-linux-android")
    unwind = os.path.join(c.pack, "clangrt", "libunwind.a")
    builtins = os.path.join(c.pack, "clangrt", "libclang_rt.builtins-aarch64-android.a")
    for f in (os.path.join(lib_api, "crtbegin_so.o"), os.path.join(lib_api, "crtend_so.o"),
              os.path.join(lib_arch, "libc++_static.a"), os.path.join(lib_arch, "libc++abi.a"), unwind, builtins):
        if not os.path.isfile(f):
            fail(f"the pack is incomplete: {f} is missing")
    target = f"--target={pj['target']}"
    cc = compiler(c)
    cflags = [target, f"--sysroot={sysroot}"] + list(a["compile_flags"]) + \
             [f"-I{os.path.join(c.framework, 'runtime', 'include')}"]
    if c.resource_dir:
        cflags += ["-resource-dir", c.resource_dir]
    gen = os.path.join(c.work, "gen")
    objdir = os.path.join(c.work, "obj")
    tasks = []
    for m in ("main", "sdk"):
        d = os.path.join(gen, m)
        os.makedirs(os.path.join(objdir, m), exist_ok=True)
        for src in sorted(glob.glob(os.path.join(d, "*.cpp"))):
            obj = os.path.join(objdir, m, os.path.splitext(os.path.basename(src))[0] + ".o")
            tasks.append((src, obj, d))
    # biggest first: the long ones start early and the end is not one file alone
    tasks.sort(key=lambda t: -os.path.getsize(t[0]))
    total = len(tasks)
    todo = [t for t in tasks if not (os.path.isfile(t[1]) and os.path.getmtime(t[1]) >= os.path.getmtime(t[0]))]
    done = [total - len(todo)]
    lock = threading.Lock()
    info(f"compiling {len(todo)} of {total} files with {c.jobs} at a time" + (f" ({done[0]} already done)" if done[0] else ""))
    emit("PROGRESS", f"{done[0]} {total} files")
    errors, killed = [], []

    def one(t, alone=False):
        src, obj, inc = t
        if errors:
            return
        tmp = obj + ".tmp"
        code, tail = run(cc + cflags + [f"-I{inc}", "-c", src, "-o", tmp], cwd=c.work, work=c.work, quiet=True)
        if code != 0:
            what = f"{os.path.basename(inc)}/{os.path.basename(src)}"
            with lock:
                if code < 0 and not alone:   # stopped by a signal: most likely Android's low-memory killer
                    killed.append(t)
                else:
                    errors.append(f"{what} (code {code}): " + " | ".join(tail[-6:]))
            return
        os.replace(tmp, obj)
        with lock:
            done[0] += 1
            emit("PROGRESS", f"{done[0]} {total} files")

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=c.jobs) as ex:
        list(ex.map(one, todo))
    check_cancel(c.work)
    if killed and not errors:
        warn(f"{len(killed)} files were stopped by the system (memory?): compiling them again one at a time")
        for t in killed:
            one(t, alone=True)
            check_cancel(c.work)
    if errors:
        fail("compile failed: " + errors[0] + (" (stopped by the system: not enough memory?)" if "(code -" in errors[0] else ""))
    info(f"compiled in {time.time() - t0:.0f} s")
    lib = os.path.join(c.work, f"lib{game}.so")
    lflags = [target, f"--sysroot={sysroot}", "-fuse-ld=lld", "-nostdlib", "-shared", f"-Wl,-soname,lib{game}.so"] + \
             list(a["link_flags"]) + [f"-L{lib_api}", f"-L{lib_arch}"]
    if c.ld_path:
        lflags.append(f"--ld-path={c.ld_path}")
    before = [os.path.join(lib_api, "crtbegin_so.o"), "-Wl,--whole-archive", runtime, "-Wl,--no-whole-archive"]
    deps = [os.path.join(c.pack, "deps", "lib", f"lib{d}.a") for d in a["deps"]]
    after = deps + [os.path.join(lib_arch, "libc++_static.a"), os.path.join(lib_arch, "libc++abi.a"), unwind, builtins] + \
            [f"-l{s}" for s in a["system_libs"]] + [builtins, os.path.join(lib_api, "crtend_so.o")]
    objs = [t[1] for t in sorted(tasks, key=lambda t: t[1])]   # the order of build_game.ps1: main then sdk, by name
    rsp = os.path.join(c.work, "link.rsp")
    with open(rsp, "w", encoding="utf-8") as f:
        f.write("\n".join(_rsp_quote(x) for x in lflags + ["-o", lib] + before + objs + after))
    emit("PROGRESS", f"{total} {total} linking")
    code, tail = run(cc + [f"@{rsp}"], cwd=c.work, work=c.work, quiet=True)
    if code != 0 or not os.path.isfile(lib):
        fail("link failed: " + " | ".join(tail[-6:]))
    out = os.path.join(c.data, "android", f"lib{game}.so")
    replace_file(lib, out)
    info(f"game library: {out} ({os.path.getsize(out) / (1 << 20):.1f} MB)")
    return out


def _rsp_quote(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"' if (" " in s or '"' in s or "\\" in s) else s


# ---------------------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, help="the port folder (dump, prod.keys, data/)")
    ap.add_argument("--scripts", required=True, help="folder with framework/, tools/, resources/, media/ (the kit's scripts or the repo)")
    ap.add_argument("--pack", required=True, help="the Android pack (the kit's pack or _prepare/android-pack)")
    ap.add_argument("--work", required=True, help="intermediate files (deleted at the end)")
    ap.add_argument("--llvm", help="the kit's llvm executable (clang and lld in one)")
    ap.add_argument("--clang", help="a clang++ driver (the PC's), instead of --llvm")
    ap.add_argument("--ld-path", help="ld.lld for the link (with --llvm: <kit>/bin/ld.lld)")
    ap.add_argument("--resource-dir", help="clang's resource folder (with --llvm)")
    ap.add_argument("--harness", nargs="+", help="spirv_harness (and its arguments before ours, e.g. dotnet <dll>)")
    ap.add_argument("--spirv-val", help="spirv-val to validate the shaders with (default: no validation)")
    ap.add_argument("--hud-lib", help="libtsuki_hud.so (the phone); without it the HUD uses numpy (a PC)")
    ap.add_argument("--update", action="append", default=[], metavar="[EDITION=]NSP",   # AP_ANDROID_UPDATE_PICK
                    help="an update .nsp chosen in the app, read where it is (repeatable; EDITION=japan|global)")
    ap.add_argument("--python", default=sys.executable, help="python for the sub-steps (default: this one)")
    ap.add_argument("--edition", help="japan or global (default: the one dump found)")
    ap.add_argument("--dump", help="a dump outside the port folder")
    ap.add_argument("--jobs", type=int, default=0, help="files compiled at a time (default: the CPUs)")
    ap.add_argument("--list", action="store_true", help="only list the dumps and their editions")
    ap.add_argument("--keep-work", action="store_true", help="keep the intermediate files")
    ap.add_argument("--force-build-id", action="store_true")
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, on_sigterm)

    c = Ctx()
    c.root = os.path.abspath(a.root)
    c.scripts = os.path.abspath(a.scripts)
    c.pack = os.path.abspath(a.pack)
    c.work = os.path.abspath(a.work)
    # paths given relative to where this was started: absolute (the tools run in other folders)
    absp = lambda x: os.path.abspath(x) if x and os.path.exists(x) else x
    c.llvm, c.clang, c.ld_path, c.resource_dir = absp(a.llvm), absp(a.clang), absp(a.ld_path), absp(a.resource_dir)
    c.harness = [absp(x) for x in a.harness] if a.harness else None
    c.python = absp(a.python)
    c.spirv_val = absp(a.spirv_val)
    c.hud_lib = absp(a.hud_lib)
    c.picked = []   # AP_ANDROID_UPDATE_PICK: (edition or None, path) of the .nsp chosen in the app
    for u in a.update:
        ed, _, p = u.partition("=") if u.split("=", 1)[0] in ("japan", "global") else ("", "", u)
        c.picked.append((ed or None, os.path.abspath(p)))
    c.main_nso, c.main_from = None, ""
    c.dump = absp(a.dump)
    c.force_build_id = a.force_build_id
    c.jobs = a.jobs if a.jobs > 0 else (os.cpu_count() or 2)
    c.framework = os.path.join(c.scripts, "framework")
    c.tools_internal = os.path.join(c.scripts, "tools", "internal")
    c.maxwell = os.path.join(c.framework, "tools", "maxwell")
    c.romfs_source = os.path.join(c.tools_internal, "romfs_source.py")
    c.shaders_py = os.path.join(c.tools_internal, "tsuki_shaders_offline.py")
    c.nso2bin = os.path.join(c.framework, "tools", "nso2bin.py")
    c.mods_py = os.path.join(c.tools_internal, "mods_nsp.py")
    c.phone_hud = os.path.join(c.scripts, "tools", "hud", "phone_hud.py")
    t0 = time.time()
    try:
        os.makedirs(c.work, exist_ok=True)
        cancel = os.path.join(c.work, "cancel")
        if os.path.exists(cancel):
            os.remove(cancel)
        recipe_path = os.path.join(c.tools_internal, "recipe.json")
        with open(recipe_path, encoding="utf-8") as f:
            c.recipe = json.load(f)
        if c.recipe.get("format") != 1:
            fail("recipe.json with another format")
        for p in (c.romfs_source, c.shaders_py, c.nso2bin, c.mods_py, os.path.join(c.framework, "recomp", "__main__.py")):
            if not os.path.isfile(p):
                fail(f"missing {p}")
        if not os.path.isdir(c.root):
            fail(f"the port folder {c.root} does not exist")

        # 1 dump
        step(c, 1, "dump", "finding the dump and its edition")
        c.keys = find_keys(c.root)
        found = dumps(c)
        for ed, pid, p in found:
            emit("DUMP", f"edition={ed} program_id={pid} size={os.path.getsize(p)} path={p}")
            info(f"{os.path.basename(p)}: {ed} ({pid})")
        if a.list:
            emit("RESULT", "ok list")
            return 0
        if not found:
            fail("there is no dump of the game (.xci/.nsp) in the port folder"  # AP_ANDROID_DUMP_NOTICE
                 + (f" nor a usable one at {c.dump}" if c.dump else " and none was chosen in the app"))
        if a.edition:
            sel = [f for f in found if f[0] == a.edition]
            if not sel:
                fail(f"there is no dump of the {a.edition} edition")
        else:
            if len({f[0] for f in found}) > 1:
                emit("CHOOSE", " ".join(sorted({f[0] for f in found})))
                fail("there are dumps of both editions: choose one (--edition)")
            sel = found
        c.edition, _, c.dump_path = sel[0]
        if c.edition not in c.recipe["editions"]:
            fail(f"the recipe has no edition {c.edition}")
        c.ed = c.recipe["editions"][c.edition]
        if not c.harness:
            fail("no --harness")
        if not (c.llvm or c.clang):
            fail("no --llvm or --clang")
        c.data = os.path.join(c.root, *c.ed["data"].split("/"))
        os.makedirs(c.data, exist_ok=True)
        st = os.stat(c.dump_path)
        key = json.dumps([VERSION, c.edition, os.path.abspath(c.dump_path), st.st_size, int(st.st_mtime),
                          sha256_file(recipe_path), sha256_file(os.path.join(c.pack, "pack.json")), inputs_key(c)])
        state = State(c.work, key)
        if not state.done:   # another dump, recipe or pack: what was there is not reused
            for d in ("prepare", "gen", "obj", "shaders"):
                if os.path.exists(os.path.join(c.work, d)):
                    shutil.rmtree(os.path.join(c.work, d))
        if free_bytes(c.work) < WORK_FREE and not state.done:
            fail(f"not enough space for the intermediate files: {WORK_FREE >> 30} GB free are needed "
                 f"({free_bytes(c.work) >> 20} MB free)")
        if free_bytes(c.data) < DATA_FREE:
            fail(f"not enough space in the port folder: {DATA_FREE >> 20} MB free are needed")
        info(f"edition {c.edition}: {os.path.basename(c.dump_path)} -> {c.data}; {c.jobs} at a time")
        state.mark("dump")

        plan = [(2, "prepare", "reading the dump, the RomFS table, exefs and shaders", do_prepare),   # AP_ANDROID_TEXTS
                (3, "verify", "checking main", do_verify),
                (4, "updates", "updates and mods", do_updates),
                (5, "analysis", "analysing main and sdk", do_analysis),
                (6, "recompile", "recompiling main and sdk", do_recompile),
                (7, "fonts", "font and side bars", do_fonts),
                (8, "hud", "HUD icons by device", do_hud),
                (9, "shaders", "translating the shaders", do_shaders),
                (10, "build", "compiling and linking the game", do_build)]
        lib = os.path.join(c.data, "android", f"lib{c.ed['game']}.so")
        for n, name, text, fn in plan:
            step(c, n, name, text)
            if state.finished(name) and name not in ("verify", "updates", "build"):   # these always run (quick when done)
                info("already done (resumed)")
                continue
            r = fn(c)
            if name == "build":
                lib = r
            state.mark(name)
        if not a.keep_work:
            shutil.rmtree(c.work, ignore_errors=True)
        emit("RESULT", f"ok edition={c.edition} lib={lib} seconds={int(time.time() - t0)}")
        return 0
    except Cancelled:
        stop_all()
        emit("RESULT", "cancelled")
        return 2
    except Failed as e:
        stop_all()
        emit("RESULT", f"fail {e}")
        return 1
    except Exception as e:   # a bug here: say it as a failure with its place
        stop_all()
        import traceback
        traceback.print_exc()
        emit("RESULT", f"fail {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
