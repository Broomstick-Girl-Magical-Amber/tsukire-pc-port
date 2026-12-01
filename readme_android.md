# tsukire-pc-port on Android

The Android version of the port. The game's code is built on your PC from your own dump, and the phone gets a small app plus a folder with the data.

It works on Snapdragon and Mali phones. Some phones with other GPUs **may show a known graphical bug** (small black squares flickering on screen), and a fix is being worked on.

## Requirements

- The edition you want, **already recompiled on your PC** (see [Rebuild on Windows](readme.md#rebuild-on-windows) or [Rebuild on Linux](readme.md#rebuild-on-linux-and-play-with-proton)). Android uses that same recompilation.
- A phone with **Android 11 or newer**, and a GPU with **Vulkan 1.1** or newer.
- The space required on the phone is the dump (about 21–23 GB), plus about **85 MB** for the port folder.
- To send by USB (optional): **Enable USB debugging** on the phone (Settings > About phone > Software information > tap *Build number* 7 times; then Developer options > USB debugging). If the PC has no `adb`, Google's Platform-Tools are downloaded to `%LOCALAPPDATA%\tsuki-tools`.

## Touch controls

Touch works as on the Switch: tap to advance or pick, drag, tap the bottom to hide the text. On top of that:

- **Double tap**: confirm (A). **Long press**: system menu. **Two fingers to the left**: dialogue log.
- **Touch menu**: the round button with three lines at the top left of the screen. Tap it to open (or close) the menu:
  - left: mini menu at the top, system menu and **back**;
  - right: **dialogue log**, **auto** (on / off), **screenshot**, then **fast forward** and **rewind**, for as long as you hold them.

  On phones wider than 16:9 the buttons sit in the bars at the sides of the picture. The rest of the screen keeps working as usual. The buttons hide while a controller is in use.
- **Back** (button or gesture of the phone) and the back button of the menu go back in submenus (Save, Load, Config, flowchart, log) and open or close the system menu elsewhere, like the right mouse button on PC.

The **screenshot** button hides the buttons for a moment, saves a PNG of the game's picture only (no bars at the sides, no buttons) in `Pictures/Tsukihime` (it shows in the gallery) and says so with a message. The copy is made by Android itself, so it is what the screen shows.

The buttons are images: `utils/hud_sliced/touch/<name>.png` and `<name>_lit.png` (pressed). Edit them and recompile the HUD icons (`python tools\hud\build_hud_assets.py --edition global`) to change how they look.

Options in `config.txt` of the edition: `NX_TOUCH_MENU=0` (no touch menu), `NX_TOUCH_MENU_SIZE=50`..`160` (percent), `NX_TOUCH_MENU_OPACITY=10`..`100`, `NX_TOUCH_MENU_MIRROR=1` (columns swapped), `NX_TOUCH_MENU_Y=0`..`40` (height of the button, percent from the top; 0 = as high as it fits), `NX_BACK_SMART=0` (Back is always B).

## Install with the launcher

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
