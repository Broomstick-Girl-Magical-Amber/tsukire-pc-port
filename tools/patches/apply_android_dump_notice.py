"""apply_android_dump_notice.py - choosing a dump never forces a recompilation; it says when one is needed (AP_ANDROID_DUMP_NOTICE).

"Elegir dump" on the home screen with a dump that is not the one of the edition shown:
  - it is the dump of the other edition, already in the folder: the launcher switches to that edition (as before);
  - otherwise the dump is kept as the chosen one (no dialog that sends to the recompilation) and the home screen says
    what is needed: the edition of the dump when it can be told without keys (an .nsp names its title in its ticket; an
    .xci cannot be told), and that it has to be recompiled to be used, on the phone or on the PC. The recompilation on
    the phone takes the chosen dump as a candidate and asks for the edition when there are dumps of both.

"Elegir dump" is also enabled when the folder has no recompiled data yet (a clean install), and the home screen shows
the chosen dump.

Touches only files outside the framework:
  ../android/java/io/github/tsukire/launcher/Home.java        the answer to "Elegir dump"; files picked through Downloads
  ../android/java/io/github/tsukire/launcher/RecompRun.java   shows the chosen dump the recompilation will use
  ../android/recomp/phone_recomp.py                           says in the log which dump was chosen and why it failed
Idempotent (marker AP_ANDROID_DUMP_NOTICE), all or nothing, keeps CRLF and BOM, --remove leaves the file byte for byte
as it was. Builds on AP_ANDROID_EDITION_PICK and AP_ANDROID_HOME_TIDY (consolidated). No row in $Markers.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_dump_notice.py
"""
from _patch import run

MARK = "AP_ANDROID_DUMP_NOTICE"
HOME = "../android/java/io/github/tsukire/launcher/Home.java"
RUN = "../android/java/io/github/tsukire/launcher/RecompRun.java"
PHONE = "../android/recomp/phone_recomp.py"

EDITS = [
    (HOME,
     """            if (DOWNLOAD_DOCS.equals(auth) && id.startsWith("raw:")) return id.substring(4);  // Downloads, some phones
""",
     """            if (DOWNLOAD_DOCS.equals(auth) && id.startsWith("raw:")) return id.substring(4);  // Downloads, some phones
            if (!tree) {  // AP_ANDROID_DUMP_NOTICE: Downloads (msf:N), Recent (document:N), ...: the path from MediaStore
                String p = mediaPath(uri, id);
                if (p != null) return p;
            }
"""),
    (HOME,
     """        String path = uriToPath(data.getData(), req == REQ_FOLDER);
""",
     """        resolver = getContentResolver();  // AP_ANDROID_DUMP_NOTICE: for mediaPath
        String path = uriToPath(data.getData(), req == REQ_FOLDER);
"""),
    (RUN,
     """        fixedDump = getIntent().getStringExtra(EXTRA_DUMP);
""",
     """        fixedDump = getIntent().getStringExtra(EXTRA_DUMP);
        Home.resolver = getContentResolver();  // AP_ANDROID_DUMP_NOTICE: Home.uriToPath for the files of Downloads
"""),
    (RUN,
     """            sb.append(m != null ? m : t("Listo para recompilar el juego desde el dump de la carpeta del port.",
                                        "Ready to recompile the game from the dump of the port folder."));
""",
     """            sb.append(m != null ? m : t("Listo para recompilar el juego desde el dump de la carpeta del port.",
                                        "Ready to recompile the game from the dump of the port folder."));
            String chosen = prefs().getString("dump", null);  // AP_ANDROID_DUMP_NOTICE: the dump chosen on the home screen
            if (m == null && fixedDump == null && chosen != null)
                sb.append(new File(chosen).isFile()
                    ? t("\\nDump elegido " + chosen, "\\nChosen dump " + chosen)
                    : t("\\nEl dump elegido ya no est\\u00e1 en " + chosen, "\\nThe chosen dump is no longer at " + chosen));
"""),
    (PHONE,
     """    if c.dump:
        cands.append(os.path.abspath(c.dump))
""",
     """    if c.dump:  # AP_ANDROID_DUMP_NOTICE: the dump chosen in the app, wherever it is
        info(f"chosen dump: {c.dump}")
        if os.path.isfile(c.dump):
            cands.append(os.path.abspath(c.dump))
        else:
            warn(f"the chosen dump {c.dump} cannot be read")
"""),
    (PHONE,
     """            fail("there is no dump of the game (.xci/.nsp) in the port folder")
""",
     """            fail("there is no dump of the game (.xci/.nsp) in the port folder"  # AP_ANDROID_DUMP_NOTICE
                 + (f" nor a usable one at {c.dump}" if c.dump else " and none was chosen in the app"))
"""),
    (HOME,
     '''        File saves = new File(root, "user/save");
''',
     '''        if (src == null) {  // AP_ANDROID_DUMP_NOTICE: not recompiled yet, a dump can be chosen anyway
            pickDump.setEnabled(true);
            String chosen = chosenDump();
            if (chosen != null && new File(chosen).isFile())
                s.append("\\n").append(t("Dump elegido ", "Chosen dump ")).append(chosen)
                 .append(String.format(Locale.ROOT, ", %.1f GB\\n", new File(chosen).length() / 1e9));
        }
        File saves = new File(root, "user/save");
'''),
    (HOME,
     '''        if (f != null && isDumpName(path) && !isTheDump(new File(path), src) && otherEditionDump(f, path)) return;  // AP_ANDROID_EDITION_PICK
''',
     '''        if (f != null && isDumpName(path) && !isTheDump(new File(path), src) && keepOtherDump(f, path)) return;  // AP_ANDROID_DUMP_NOTICE
'''),
    (HOME,
     '''    void askAccess() {
''',
     '''    // AP_ANDROID_DUMP_NOTICE (apply_android_dump_notice.py): a dump that is not the one of the edition shown. The dump
    // of the other edition, already in the folder: switch to it. Anything else: keep it as the chosen dump and say that
    // it has to be recompiled, with its edition when the .nsp's ticket tells it. Never sends to the recompilation.
    boolean keepOtherDump(String f, String path) {
        String other = edition.equals("global") ? "japan" : "global";
        Source os = readSource(new File(new File(f, other.equals("global") ? "data/tsuki_global" : "data/tsuki"), "romfs_source.bin"));
        if (os != null && isTheDump(new File(path), os)) {
            edition = other;
            prefs().edit().putString("edition", edition).putString("dump", path).apply();
            refresh();
            return true;
        }
        String ed = dumpEdition(new File(path));
        prefs().edit().putString("dump", path).apply();
        refresh();
        String name = ed == null ? null : ed.equals("global") ? t("global", "global") : t("japonesa", "Japanese");
        String how = RecompKit.inApk(this)
            ? t("Para usarlo, toca \\"Recompilar en el tel\\u00e9fono\\".", "To use it, tap \\"Recompile on the phone\\".")
            : t("Para usarlo, recomp\\u00edlalo en el PC y vuelve a copiar la carpeta.", "To use it, recompile it on the PC and copy the folder again.");
        String msg;
        if (ed != null && ed.equals(edition) && new File(dataRoot(f), "romfs_source.bin").isFile())
            msg = t("Dump elegido. Es de la edici\\u00f3n " + name + ", pero no es el que se us\\u00f3 al recompilarla. ",
                    "Dump chosen. It is of the " + name + " edition, but not the one it was recompiled from. ") + how;
        else if (ed != null)
            msg = t("Dump elegido. Es de la edici\\u00f3n " + name + ", que todav\\u00eda no est\\u00e1 recompilada. ",
                    "Dump chosen. It is of the " + name + " edition, which is not recompiled yet. ") + how;
        else
            msg = t("Dump elegido. No es el de ninguna edici\\u00f3n ya recompilada, as\\u00ed que hay que recompilar. ",
                    "Dump chosen. It is not the one of any edition recompiled yet, so it has to be recompiled. ") + how;
        say(msg + "\\n\\n" + status.getText(), true);
        return true;
    }

    // The edition of a dump without keys: an .nsp names its title in its ticket ("<title id 16 hex>....tik" in the
    // PFS0's file list). null for an .xci, an .nsp without a ticket, or another title.
    static String dumpEdition(File f) {
        try (RandomAccessFile r = new RandomAccessFile(f, "r")) {
            byte[] h = new byte[16];
            r.readFully(h);
            if (h[0] != 'P' || h[1] != 'F' || h[2] != 'S' || h[3] != '0') return null;
            int n = (int) le(h, 4, 4), strs = (int) le(h, 8, 4);
            if (n < 0 || n > 4096 || strs < 0 || strs > (1 << 20)) return null;
            r.seek(16 + 24L * n);
            byte[] names = new byte[strs];
            r.readFully(names);
            for (String name : new String(names, StandardCharsets.US_ASCII).split("\\0")) {
                if (!name.toLowerCase(Locale.ROOT).endsWith(".tik") || name.length() < 20) continue;
                long base;
                try {
                    base = Long.parseUnsignedLong(name.substring(0, 16), 16) & ~0xFFFL;
                } catch (NumberFormatException e) {
                    continue;
                }
                if (base == 0x010057A01E4D4000L) return "global";
                if (base == 0x01001DC01486A000L) return "japan";
            }
        } catch (Exception e) {
            // unreadable: cannot be told
        }
        return null;
    }

    // A file picked through Downloads, Recent or another root whose document id is not a path: MediaStore knows the
    // path (msf:N and document:N are MediaStore ids); else the name in the Download folder. null if neither.
    static android.content.ContentResolver resolver;

    static String mediaPath(Uri uri, String id) {
        if (resolver == null || id == null) return null;
        try {
            long n = Long.parseLong(id.substring(id.indexOf(':') + 1));
            try (android.database.Cursor c = resolver.query(android.provider.MediaStore.Files.getContentUri("external"),
                     new String[] {"_data"}, "_id=?", new String[] {Long.toString(n)}, null)) {
                if (c != null && c.moveToFirst()) {
                    String p = c.getString(0);
                    if (p != null && new File(p).isFile()) return p;
                }
            }
        } catch (Exception e) {
            // not a MediaStore id
        }
        try (android.database.Cursor c = resolver.query(uri, new String[] {android.provider.OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst() && c.getString(0) != null) {
                File f = new File(new File(android.os.Environment.getExternalStorageDirectory(), "Download"), c.getString(0));
                if (f.isFile()) return f.getPath();
            }
        } catch (Exception e) {
            // no name
        }
        return null;
    }

    void askAccess() {
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
