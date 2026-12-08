"""apply_android_edition_pick.py - choosing the dump of the other edition switches to it (AP_ANDROID_EDITION_PICK).

With the dumps of both editions in the port folder, "Elegir dump" only took the dump of the edition shown, so the
Japanese one could not be picked while the global one was in use. Now a dump of the other edition:
  - when that edition is already in the folder (its data/<edition>/romfs_source.bin matches the dump): the launcher
    switches to it, with that dump;
  - otherwise, with the recompilation kit in the APK: it offers to recompile the other edition on the phone from that
    dump (RecompRun with the edition and the dump; phone_recomp.py checks that the dump really is of that edition).
The edition shown is never changed for a file that is not a dump of the game.

Touches only files outside the framework:
  ../android/java/io/github/tsukire/launcher/Home.java   the answer to "Elegir dump"; back from a recompilation, the
                                                         edition it made is shown
Idempotent (marker AP_ANDROID_EDITION_PICK), all or nothing, keeps CRLF and BOM, --remove leaves the file byte for byte
as it was. Needs apply_android_phone_recomp.py (RecompRun.java takes the edition and the dump). No row in $Markers.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_edition_pick.py
"""
from _patch import run

MARK = "AP_ANDROID_EDITION_PICK"
CONSOLIDATED = ("part of the tree for good: apply_android_texts.py rewrites the launcher texts it added")
HOME = "../android/java/io/github/tsukire/launcher/Home.java"

EDITS = [
    # back from a recompilation on the phone: the edition it made is the one to show
    (HOME,
     '''        if (status != null && mode == Mode.HOME) refresh();  // back from the permission page or the file picker
''',
     '''        if (status != null && mode == Mode.HOME) {
            edition = prefs().getString("edition", edition);  // AP_ANDROID_EDITION_PICK: RecompService saves the edition it made
            refresh();  // back from the permission page or the file picker
        }
'''),
    (HOME,
     '''        // a dump: it must be the one of romfs_source.bin
        String f = folder();
        Source src = f == null ? null : readSource(new File(dataRoot(f), "romfs_source.bin"));
''',
     '''        // a dump: it must be the one of romfs_source.bin
        String f = folder();
        Source src = f == null ? null : readSource(new File(dataRoot(f), "romfs_source.bin"));
        if (f != null && isDumpName(path) && !isTheDump(new File(path), src) && otherEditionDump(f, path)) return;  // AP_ANDROID_EDITION_PICK
'''),
    (HOME,
     '''    // ---- views ------------------------------------------------------------------------------------------------------
''',
     '''    // AP_ANDROID_EDITION_PICK (apply_android_edition_pick.py): "Elegir dump" with a dump that is not of the edition
    // shown. True when it was handled: the other edition is in the folder and this is its dump (switch to it), or the
    // recompilation kit can make it (offer that). False: the usual answer (not a dump of the game).
    boolean otherEditionDump(String f, final String path) {
        final String other = edition.equals("global") ? "japan" : "global";
        File otherData = new File(f, other.equals("global") ? "data/tsuki_global" : "data/tsuki");
        Source os = readSource(new File(otherData, "romfs_source.bin"));
        if (os != null) {
            if (!isTheDump(new File(path), os)) return false;
            edition = other;
            prefs().edit().putString("edition", edition).putString("dump", path).apply();
            refresh();
            return true;
        }
        if (!RecompKit.inApk(this)) return false;
        final String name = other.equals("global") ? t("global", "global") : t("japonesa", "Japanese");
        new AlertDialog.Builder(this)
            .setTitle(t("\\u00bfDump de la edici\\u00f3n " + name + "?", "A dump of the " + name + " edition?"))
            .setMessage(t("Ese dump no es de la edici\\u00f3n que est\\u00e1s usando. Si es de la edici\\u00f3n " + name
                        + ", se puede recompilar en el tel\\u00e9fono: despu\\u00e9s podr\\u00e1s cambiar entre las dos "
                        + "ediciones desde el inicio.\\n\\n" + path,
                          "That dump is not of the edition in use. If it is of the " + name + " edition, it can be "
                        + "recompiled on the phone: then you can switch between both editions from the home screen.\\n\\n" + path))
            .setNegativeButton(t("Volver", "Back"), null)
            .setPositiveButton(t("Recompilar esa edici\\u00f3n", "Recompile that edition"), new DialogInterface.OnClickListener() {
                public void onClick(DialogInterface d, int which) {
                    Intent i = new Intent(Home.this, RecompRun.class);
                    i.putExtra(RecompRun.EXTRA_EDITION, other);
                    i.putExtra(RecompRun.EXTRA_DUMP, path);
                    startActivity(i);
                }
            })
            .show();
        return true;
    }

    // ---- views ------------------------------------------------------------------------------------------------------
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
