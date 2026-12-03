"""apply_android_phone_hud.py - the HUD icons by device made on the phone too (AP_ANDROID_PHONE_HUD).

The recompilation on the phone (android/recomp/phone_recomp.py) now also writes <data root>/hud, like
build_hud_assets.py does on the PC, from the player's own RomFS and mod layers. The phone's Python has no numpy, Pillow
or texture2ddecoder, so:
  - what does not depend on the game (the Xbox and PlayStation atlases, the keyboard tiles, the touch buttons and the
    icons stamped on the controls table) is made here when the APK is built (tools/hud/hud_prebuilt.py, with the PC's
    venv) and goes into the kit (scripts/hud_prebuilt);
  - what comes from the player's RomFS (manifest.txt and the controls table manual_<hash>.bin) is made on the phone by
    tools/hud/phone_hud.py, with the image work in android/recomp/hud_ops.c (libtsuki_hud.so in the APK, the same steps
    as the numpy code: checked equal byte for byte).

Touches only files outside the framework:
  ../tools/hud/ui_archive.py        numpy imported only by deswizzle (phone_hud.py gives its own)
  ../tools/hud/build_manual.py      icons_section(root): the icon part of manual_<hash>.bin on its own (same bytes)
  ../tools/android/android_kit.ps1  libtsuki_hud.so, the HUD scripts and hud_prebuilt into the kit
Idempotent (marker AP_ANDROID_PHONE_HUD), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte as
they were. No row in $Markers of recomp_tsukihime.ps1: nothing of the framework changes.
New files (copy them before applying): android/recomp/hud_ops.c, tools/hud/phone_hud.py, tools/hud/hud_prebuilt.py.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_phone_hud.py
"""
from _patch import run

MARK = "AP_ANDROID_PHONE_HUD"
UIA = "../tools/hud/ui_archive.py"
MANUAL = "../tools/hud/build_manual.py"
KIT = "../tools/android/android_kit.ps1"

EDITS = [
    # ---- ui_archive.py: numpy only where it is used
    (UIA,
     '''import struct
import zlib

import numpy as np
''',
     '''import struct
import zlib

# AP_ANDROID_PHONE_HUD: numpy is imported by deswizzle only, so the rest of this module works without it (on the phone,
# tools/hud/phone_hud.py replaces deswizzle and fnv1a64 with libtsuki_hud.so)
'''),
    (UIA,
     '''    """Block-linear (GOB 64x8) -> linear rows of blocks, level 0 of a 2D texture."""
''',
     '''    """Block-linear (GOB 64x8) -> linear rows of blocks, level 0 of a 2D texture."""
    import numpy as np  # AP_ANDROID_PHONE_HUD
'''),
    # ---- build_manual.py: the icon part on its own
    (MANUAL,
     '''    body = struct.pack("<I", len(blocks)) + blocks
    for dev, table in (("xbox", XBOX), ("ps", PS)):
        for b in BUTTONS:
            body += icon_bytes(fit(to_white(compose(sliced, dev, table[b])), ICON, ICON))
    for vk in sorted(VK):
        ic = key_icon(VK[vk], icons_dir, icons_dir)
        bb = ic.getchannel("A").getbbox()
        body += struct.pack("<H", vk) + icon_bytes(fit(ic.crop(bb) if bb else ic, KEY_W, ICON))
    ic = labelled_key(icons_dir, "–")
    bb = ic.getchannel("A").getbbox()
    body += struct.pack("<H", K_UNASSIGNED) + icon_bytes(fit(ic.crop(bb) if bb else ic, KEY_W, ICON))
''',
     '''    body = struct.pack("<I", len(blocks)) + blocks
    body += icons_section(root)  # AP_ANDROID_PHONE_HUD: the same bytes, made by icons_section
'''),
    (MANUAL,
     '''def build(linear, w, h, root, out_path):
''',
     '''def icons_section(root):
    """AP_ANDROID_PHONE_HUD: the icons of manual_<hash>.bin after the table: rows x Xbox, rows x PlayStation, every key
    and the unassigned key. They do not depend on the game: hud_prebuilt.py makes them once for the phone."""
    sliced = os.path.join(root, "utils", "hud_sliced")
    icons_dir = os.path.join(root, "utils", "KeyboardButtons", "keyboard-input-icons")
    body = b""
    for dev, table in (("xbox", XBOX), ("ps", PS)):
        for b in BUTTONS:
            body += icon_bytes(fit(to_white(compose(sliced, dev, table[b])), ICON, ICON))
    for vk in sorted(VK):
        ic = key_icon(VK[vk], icons_dir, icons_dir)
        bb = ic.getchannel("A").getbbox()
        body += struct.pack("<H", vk) + icon_bytes(fit(ic.crop(bb) if bb else ic, KEY_W, ICON))
    ic = labelled_key(icons_dir, "–")
    bb = ic.getchannel("A").getbbox()
    body += struct.pack("<H", K_UNASSIGNED) + icon_bytes(fit(ic.crop(bb) if bb else ic, KEY_W, ICON))
    return body


def build(linear, w, h, root, out_path):
'''),
    # ---- android_kit.ps1: the HUD scripts, libtsuki_hud.so and hud_prebuilt
    (KIT,
     '''
# SHA-256 (16 hex digits) of every file under $dir: relative path (with /) + content, in ordinal order of the paths.
''',
     '''# AP_ANDROID_PHONE_HUD (apply_android_phone_hud.py): the HUD icons on the phone (tools\\hud\\phone_hud.py)
$KitScripts += @('tools\\hud\\phone_hud.py', 'tools\\hud\\build_hud_assets.py', 'tools\\hud\\ui_archive.py')

# The parts of the HUD icons that do not depend on the game (tools\\hud\\hud_prebuilt.py, with the venv of this PC: numpy,
# Pillow), made again only when their inputs change (cached in <root>\\_android\\hud_prebuilt). '' when they could not be
# made (the APK is still built: the phone then makes only what needs no prebuilt file).
function KitHudPrebuilt([string]$root) {
    $py = @((Under $root 'framework\\private\\venv\\Scripts\\python.exe'), (Under $root 'framework/private/venv/bin/python')) |
          Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $py) { Warn 'no venv python (framework\\private\\venv): the HUD icons that do not depend on the game are not in the kit'; return '' }
    $cache = Under $root '_android\\hud_prebuilt'
    $inputs = @((Under $root 'utils\\hud_sliced'), (Under $root 'utils\\KeyboardButtons'), (Under $root 'resources\\fonts'))
    $ids = @($inputs | ForEach-Object { if (Test-Path -LiteralPath $_) { TreeId $_ } else { 'none' } }) -join ' '
    $ids += ' ' + ((Get-ChildItem -LiteralPath (Under $root 'tools\\hud') -Filter '*.py' -File | Sort-Object Name |   # the scripts, not their caches
                    ForEach-Object { $_.Name + ':' + (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash }) -join ',')
    $stampFile = Join-Path $cache '.inputs'
    if ((Test-Path -LiteralPath $stampFile) -and ([IO.File]::ReadAllText($stampFile).Trim() -eq $ids)) { return $cache }
    Info 'HUD icons that do not depend on the game (tools\\hud\\hud_prebuilt.py; about a minute)'
    if (Test-Path -LiteralPath $cache) { Remove-Item -LiteralPath $cache -Recurse -Force }
    $prevBytecode = $env:PYTHONDONTWRITEBYTECODE
    $env:PYTHONDONTWRITEBYTECODE = '1'   # no __pycache__ left in tools\\hud
    try { & $py (Under $root 'tools\\hud\\hud_prebuilt.py') --root $root --out $cache | Out-Host }   # shown, not returned
    finally { if ($null -eq $prevBytecode) { Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue } else { $env:PYTHONDONTWRITEBYTECODE = $prevBytecode } }
    if ($LASTEXITCODE -ne 0) { Warn "hud_prebuilt.py failed (code $LASTEXITCODE): the HUD icons that do not depend on the game are not in the kit"; return '' }
    [IO.File]::WriteAllText($stampFile, $ids)
    return $cache
}

# SHA-256 (16 hex digits) of every file under $dir: relative path (with /) + content, in ordinal order of the paths.
'''),
    (KIT,
     '''    $libs = @(@{ File = $run; Name = 'libtsuki_run.so' }) + $libs
''',
     '''    $libs = @(@{ File = $run; Name = 'libtsuki_run.so' }) + $libs
    # AP_ANDROID_PHONE_HUD: libtsuki_hud.so (android\\recomp\\hud_ops.c), loaded by tools\\hud\\phone_hud.py with ctypes.
    # No fused multiply-add: the same float roundings as the numpy code of tools\\hud.
    $hud = Join-Path $stage 'libtsuki_hud.so'
    RunNative (Under $llvm "clang$Exe") @('--target=aarch64-linux-android30', '-O2', '-Wall', '-Wextra', '-ffp-contract=off', '-fPIC',
        '-shared', '-Wl,-z,max-page-size=16384', '-Wl,--build-id=sha1', '-o', $hud, (Under $root 'android\\recomp\\hud_ops.c'), '-lm') 'clang (libtsuki_hud.so)'
    RunNative (Under $llvm "llvm-strip$Exe") @('--strip-unneeded', $hud) 'llvm-strip (libtsuki_hud.so)'
    $libs += @{ File = $hud; Name = 'libtsuki_hud.so' }
'''),
    (KIT,
     '''        CopyInto $src (Under $p $s)
    }
''',
     '''        CopyInto $src (Under $p $s)
    }
    $hudPre = KitHudPrebuilt $root   # AP_ANDROID_PHONE_HUD: scripts\\hud_prebuilt
    if ($hudPre) {
        New-Item -ItemType Directory -Path (Under $p 'hud_prebuilt') -Force | Out-Null
        foreach ($f in @(Get-ChildItem -LiteralPath $hudPre -File | Where-Object { $_.Name -ne '.inputs' })) {
            Copy-Item -LiteralPath $f.FullName -Destination (Under $p "hud_prebuilt\\$($f.Name)")
        }
    }
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
