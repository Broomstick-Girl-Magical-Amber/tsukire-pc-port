# tsukire-pc-port on Android

The Android version of the port. The game's code is always built from your own dump, in one of two ways:<!-- AP_ANDROID_README -->

| | Recompile on the phone | Recompile on the PC |
|---|---|---|
| App to install (from [Releases](https://github.com/Broomstick-Girl-Magical-Amber/tsukire-pc-port/releases)) | `tsukihime_recomp.apk` (about 80 MB) | `tsukihime.apk` (small) |
| What you need | Only the phone: the dump and `prod.keys` in a folder of the phone | The port recompiled on a PC (Windows or Linux) |
| Space on the phone | About 300 MB for the app, about 100 MB per edition in the port folder, and about 3 GB free while it recompiles | About 85 MB for the port folder |
| How | [Recompile on the phone](#recompile-on-the-phone) | [Install with the launcher](#install-with-the-launcher) or [with scripts](#install-with-scripts) |

Both are the same app (one can be installed over the other) and neither contains anything of the game. The dump stays in the phone's port folder in both cases, because the game reads it.

It works on Snapdragon and Mali phones. Some phones with other GPUs **may show a known graphical bug** (small black squares flickering on screen), and a fix is being worked on.

## Requirements

- Your own dump (base version v0, `.xci` or `.nsp`) and `prod.keys`, as on PC (see [Dump and keys](readme.md#dump-and-keys)).<!-- AP_ANDROID_README -->
- To recompile on the PC: the edition you want, **already recompiled on your PC** (see [Rebuild on Windows](readme.md#rebuild-on-windows) or [Rebuild on Linux](readme.md#rebuild-on-linux-and-play-with-proton)). Android uses that same recompilation.
- A phone with **Android 11 or newer**, and a GPU with **Vulkan 1.1** or newer.
- The space required on the phone is the dump (about 21–23 GB), plus what the table above says for each way.<!-- AP_ANDROID_README -->
- To send by USB (optional): **Enable USB debugging** on the phone (Settings > About phone > Software information > tap *Build number* 7 times; then Developer options > USB debugging). If the PC has no `adb`, Google's Platform-Tools are downloaded to `%LOCALAPPDATA%\tsuki-tools`.

## Recompile on the phone
<!-- AP_ANDROID_README -->
With `tsukihime_recomp.apk` the phone recompiles the game by itself, from your dump. No PC and nothing else to download.

1. **Install** `tsukihime_recomp.apk` from Releases.
2. **Make a folder** on the phone (for example `Internal storage\Tsukihime`) and copy into it your `.xci` / `.nsp` and your `prod.keys`. Updates and patches (`.nsp`) go in an `updates` folder inside it (see below).
3. **Open *Tsukihime***: *Grant access* (all files access; the game reads the folder and the dump by path), then *Choose port folder* and pick that folder.
4. Press **Recompile on the phone**, then **Recompile**. It takes about **10 to 20 minutes**, depending on the phone, and warms it up: better with the charger connected. You can leave the app; it goes on in the background, with its progress in a notification. If it stops (cancelled, or the phone closed it), the next run goes on from where it stopped.
5. Press **Play**.

What it does is the same as the PC: it reads the dump, recompiles the game's code, translates the shaders, makes the button icons for each controller and keyboard, and builds the game's library. The temporary files (about 3 GB) are deleted at the end. `prod.keys` is moved to `data` and is only used while recompiling.

- **Both editions:** with the dumps of both editions in the folder, *Recompile* asks which one. Each edition is recompiled once, into its own data folder; then *Switch edition* on the home screen changes between them. *Choose dump* with the dump of the other edition also switches to it, or offers to recompile it.
- **Updates and patches:** copy the `.nsp` to `updates` in the port folder and recompile. As on PC, only the files they change are kept, in `mods/<edition>/<name>/`; if the patch brings its own executable, the game is recompiled from it. Afterwards the `.nsp` can be deleted. To turn one off, rename its folder in `mods/<edition>/` to `_<name>` and recompile; delete the folder to remove it. Two active updates with different executables cannot be combined.
- **A new version of the port:** install the new `tsukihime_recomp.apk` over the old one (saves are kept). If the game's code has to be recompiled for it, the home screen says so; until then the old one keeps working.
- **Logs:** the recompilation writes `recomp_phone.log` in the port folder. The game's log is in *Show nx.log*, with *Send* to share it.

## Touch controls

Touch works as on the Switch: tap to advance or pick, drag, tap the bottom to hide the text. On top of that:

- **Double tap**: confirm (A). **Long press**: system menu. **Two fingers to the left**: dialogue log.
- **Touch menu**: the round button with three lines at the top left of the screen. Tap it to open (or close) the menu:
  - left side: mini menu at the top, system menu and **back**;
  - right side: **dialogue log**, **auto** (on / off), **screenshot**, then **fast forward** and **rewind**, for as long as you hold them.

  On phones wider than 16:9 the buttons sit in the bars at the sides of the picture. The rest of the screen keeps working as usual. The buttons hide while a controller is in use.
- **Back** (button or gesture of the phone) and the back button of the menu go back in submenus (Save, Load, Config, flowchart, log) and open or close the system menu elsewhere, like the right mouse button on PC.

Options in `config.txt` of the edition: `NX_TOUCH_MENU=0` (no touch menu), `NX_TOUCH_MENU_SIZE=50`..`160` (percent), `NX_TOUCH_MENU_OPACITY=10`..`100`, `NX_TOUCH_MENU_MIRROR=1` (columns swapped), `NX_TOUCH_MENU_Y=0`..`40` (height of the button, percent from the top; 0 = as high as it fits), `NX_BACK_SMART=0` (Back is always B).

## Install with the launcher

For the PC route, with `tsukihime.apk`.<!-- AP_ANDROID_README -->

1. **Recompile the edition** in Install and recompile > *Windows*, as usual.

2. **Connect the phone** by USB with USB debugging on, and accept the prompt on the phone. Skip this step if you prefer to copy the files by hand.
3. **Prepare it for Android** in Install and recompile > *Android*:

   - Tick the edition (it must say "ready to prepare" or "library built ...").
   - In *Send*, choose **By USB to the phone's internal storage**, **By USB to the phone's SD card**, or **Do not send (copy the folder by hand)**.
   - Press **Prepare for Android**.

   It downloads the Android pack and `adb` if they are missing, builds the game's library, sends the port folder to `Tsukihime` on the phone (only what changed) and installs or updates the app.

4. **Without sending**, *Phone folder* opens `_android\<edition>\phone`. Copy its **contents** to a folder of the phone (for example `Internal storage\Tsukihime`), put the `.xci` / `.nsp` in that folder and install `tsukihime.apk` from Releases by hand.

5. **On the phone**, open *Tsukihime*:

   - *Grant access* (all files access; the game reads the folder and the dump by path).
   - *Choose port folder* and pick the folder from step 3 or 4. If the dump is somewhere else, *Choose dump (.xci / .nsp)*.
   - Press **Play**.

Later updates only need step 3 again: it sends only what changed and updates the app.

## Install with scripts

The launcher runs `tools\android\android_port.ps1`. The same can be done from a console, from the repository root.

The script `android_port` sends the port folder to the phone with `-InternalStorage` or `-ExternalStorage`. With neither, nothing is sent. 

The folder is left in `_android/<edition>/phone`. Copy its **contents** to a folder of the phone, put the dump in it and install `tsukihime.apk` from Releases.


**Windows**

```powershell
# Recompile first, if you have not yet.
powershell -ExecutionPolicy Bypass -File .\tools\recomp_tsukihime.ps1 -Edition global

# Build the game's library, send the folder by USB and install the app.
powershell -ExecutionPolicy Bypass -File .\tools\android\android_port.ps1 -Edition global -Mods -InternalStorage -InstallApp -GetAdb
```

**Linux**

The `.sh` next to each script takes the same options. Call them with `bash`.

```bash
bash tools/linux/recomp_linux.sh -Edition global
bash tools/android/android_port.sh -Edition global -Mods -InternalStorage -InstallApp -GetAdb
```

After completing these steps, then follow step 5 of [the launcher](#install-with-the-launcher-windows).
