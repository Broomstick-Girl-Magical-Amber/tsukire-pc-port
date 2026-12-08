"""apply_android_lib_check.py - the home screen says when the game was recompiled with an older port (AP_ANDROID_LIB_CHECK).

A game library recompiled on the phone (RecompService.java) carries, next to it, lib<game>.so.version: the ids of the
kit's parts it was made with. After the APK is updated to a new version of the port, those ids differ from the new
APK's, and the home screen says so: "Recompilar en el telefono" makes it again from the dump already in the folder.
Play still works with the library there (the old version of the game code). A library copied from the PC has no such
file, or changed since: it is not judged.

Touches only files outside the framework:
  ../android/java/io/github/tsukire/launcher/Home.java   the notice in the state of the home screen
Idempotent (marker AP_ANDROID_LIB_CHECK), all or nothing, keeps CRLF and BOM, --remove leaves the file byte for byte as
it was. Needs apply_android_phone_recomp.py (RecompService.java). No row in $Markers of recomp_tsukihime.ps1.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_lib_check.py
"""
from _patch import run

MARK = "AP_ANDROID_LIB_CHECK"
CONSOLIDATED = ("part of the tree for good: apply_android_texts.py rewrites the launcher texts it added")
HOME = "../android/java/io/github/tsukire/launcher/Home.java"

EDITS = [
    (HOME,
     '''        s.append(check(new File(root, "hud/manifest.txt").isFile(), t("iconos del HUD (opcional)", "HUD icons (optional)")));
''',
     '''        s.append(check(new File(root, "hud/manifest.txt").isFile(), t("iconos del HUD (opcional)", "HUD icons (optional)")));
        if (RecompService.outdated(this, libSrc))  // AP_ANDROID_LIB_CHECK: recompiled with an older version of the port
            s.append(t("\\nHay una versi\\u00f3n nueva del port: toca \\"Recompilar en el tel\\u00e9fono\\" para actualizar el "
                     + "c\\u00f3digo del juego. Mientras, puedes jugar con el anterior.\\n",
                       "\\nThere is a new version of the port: tap \\"Recompile on the phone\\" to update the game code. "
                     + "Meanwhile, you can play with the old one.\\n"));
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
