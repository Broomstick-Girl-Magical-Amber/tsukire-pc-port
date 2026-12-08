"""apply_android_readme.py - readme_android.md and readme.md: recompiling on the phone, and the two APKs (AP_ANDROID_README).

The Android readme described only the PC route (the game recompiled on the PC, the folder copied to the phone). It now
starts with the two ways and their APK: tsukihime_recomp.apk (the recompilation kit inside: the phone recompiles the
game from the dump, no PC) and tsukihime.apk (small: the game recompiled on the PC, as before), and gets a section for
the phone route (steps, editions, updates and patches, a new version of the port, logs). readme.md says so in its list.

Touches only documentation: ../readme_android.md, ../readme.md. Idempotent (marker AP_ANDROID_README, as an HTML
comment that does not show), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte as they were.
No row in $Markers of recomp_tsukihime.ps1.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_readme.py
"""
from _patch import run

MARK = "AP_ANDROID_README"
ANDROID = "../readme_android.md"
MAIN = "../readme.md"

EDITS = [
    (ANDROID,
     '''The Android version of the port. The game's code is built on your PC from your own dump, and the phone gets a small app plus a folder with the data.
''',
     '''The Android version of the port. The game's code is always built from your own dump, in one of two ways:<!-- AP_ANDROID_README -->

| | Recompile on the phone | Recompile on the PC |
|---|---|---|
| App to install (from [Releases](https://github.com/Broomstick-Girl-Magical-Amber/tsukire-pc-port/releases)) | `tsukihime_recomp.apk` (about 80 MB) | `tsukihime.apk` (small) |
| What you need | Only the phone: the dump and `prod.keys` in a folder of the phone | The port recompiled on a PC (Windows or Linux) |
| Space on the phone | About 300 MB for the app, about 100 MB per edition in the port folder, and about 3 GB free while it recompiles | About 85 MB for the port folder |
| How | [Recompile on the phone](#recompile-on-the-phone) | [Install with the launcher](#install-with-the-launcher) or [with scripts](#install-with-scripts) |

Both are the same app (one can be installed over the other) and neither contains anything of the game. The dump stays in the phone's port folder in both cases, because the game reads it.
'''),
    (ANDROID,
     '''- The edition you want, **already recompiled on your PC** (see [Rebuild on Windows](readme.md#rebuild-on-windows) or [Rebuild on Linux](readme.md#rebuild-on-linux-and-play-with-proton)). Android uses that same recompilation.
''',
     '''- Your own dump (base version v0, `.xci` or `.nsp`) and `prod.keys`, as on PC (see [Dump and keys](readme.md#dump-and-keys)).<!-- AP_ANDROID_README -->
- To recompile on the PC: the edition you want, **already recompiled on your PC** (see [Rebuild on Windows](readme.md#rebuild-on-windows) or [Rebuild on Linux](readme.md#rebuild-on-linux-and-play-with-proton)). Android uses that same recompilation.
'''),
    (ANDROID,
     '''- The space required on the phone is the dump (about 21–23 GB), plus about **85 MB** for the port folder.
''',
     '''- The space required on the phone is the dump (about 21–23 GB), plus what the table above says for each way.<!-- AP_ANDROID_README -->
'''),
    (ANDROID,
     '''## Touch controls
''',
     '''## Recompile on the phone
<!-- AP_ANDROID_README -->
With `tsukihime_recomp.apk` the phone recompiles the game by itself, from your dump. No PC and nothing else to download.

1. **Install** `tsukihime_recomp.apk` from Releases.
2. **Make a folder** on the phone (for example `Internal storage\\Tsukihime`) and copy into it your `.xci` / `.nsp` and your `prod.keys`. Updates and patches (`.nsp`) go in an `updates` folder inside it (see below).
3. **Open *Tsukihime***: *Grant access* (all files access; the game reads the folder and the dump by path), then *Choose port folder* and pick that folder.
4. Press **Recompile on the phone**, then **Recompile**. It takes about **10 to 20 minutes**, depending on the phone, and warms it up: better with the charger connected. You can leave the app; it goes on in the background, with its progress in a notification. If it stops (cancelled, or the phone closed it), the next run goes on from where it stopped.
5. Press **Play**.

What it does is the same as the PC: it reads the dump, recompiles the game's code, translates the shaders, makes the button icons for each controller and keyboard, and builds the game's library. The temporary files (about 3 GB) are deleted at the end. `prod.keys` is moved to `data` and is only used while recompiling.

- **Both editions:** with the dumps of both editions in the folder, *Recompile* asks which one. Each edition is recompiled once, into its own data folder; then *Switch edition* on the home screen changes between them. *Choose dump* with the dump of the other edition also switches to it, or offers to recompile it.
- **Updates and patches:** copy the `.nsp` to `updates` in the port folder and recompile. As on PC, only the files they change are kept, in `mods/<edition>/<name>/`; if the patch brings its own executable, the game is recompiled from it. Afterwards the `.nsp` can be deleted. To turn one off, rename its folder in `mods/<edition>/` to `_<name>` and recompile; delete the folder to remove it. Two active updates with different executables cannot be combined.
- **A new version of the port:** install the new `tsukihime_recomp.apk` over the old one (saves are kept). If the game's code has to be recompiled for it, the home screen says so; until then the old one keeps working.
- **Logs:** the recompilation writes `recomp_phone.log` in the port folder. The game's log is in *Show nx.log*, with *Send* to share it.

## Touch controls
'''),
    (ANDROID,
     '''## Install with the launcher
''',
     '''## Install with the launcher

For the PC route, with `tsukihime.apk`.<!-- AP_ANDROID_README -->
'''),
    (MAIN,
     '''- Android port is supported on phones. See the [Android readme](./readme_android.md) for the installation steps.
''',
     '''- Android port is supported on phones. The game can be recompiled **on the phone itself** from your dump (no PC needed), or on the PC as before. See the [Android readme](./readme_android.md) for the installation steps.<!-- AP_ANDROID_README -->
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
