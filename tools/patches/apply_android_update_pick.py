"""apply_android_update_pick.py - choosing an update .nsp on the phone's recompilation screen (AP_ANDROID_UPDATE_PICK).

RecompRun.java gets "Elegir actualizacion/parche": Android's file picker for an update or patch .nsp anywhere on the phone or
its SD card. Its path is kept (one per edition), not the file: nothing is copied or moved. The edition is found from the
.nsp's own file list (the ticket's name carries the title ID; the base title is that ID without the update bits), so no
keys are needed; a .nsp of the base game or of another title is refused, and one without a ticket asks for the edition.
"Quitar actualizacion/parche" forgets it. RecompService.java passes the chosen paths to phone_recomp.py (--update
<edition>=<path>), which processes them like the .nsp of <port>/updates, read where they are. A layer made from a
chosen .nsp is removed by the next recompilation once it is no longer chosen, so what the screen shows is what is
active. The .nsp of <port>/updates work as before.

Touches only files outside the framework:
  ../android/recomp/phone_recomp.py                              --update, the chosen .nsp in step 4
  ../android/java/io/github/tsukire/launcher/RecompService.java  passes --update; the step name says updates/patches
  ../android/java/io/github/tsukire/launcher/RecompRun.java      the buttons, the picker, the edition check
Idempotent (marker AP_ANDROID_UPDATE_PICK), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte
as they were. Builds on AP_ANDROID_KEYS_PICK (consolidated). No row in $Markers of recomp_tsukihime.ps1.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_update_pick.py
"""
from _patch import run

MARK = "AP_ANDROID_UPDATE_PICK"
PY = "../android/recomp/phone_recomp.py"
SVC = "../android/java/io/github/tsukire/launcher/RecompService.java"
RUN = "../android/java/io/github/tsukire/launcher/RecompRun.java"

EDITS = [
    (SVC,
     '''            case "updates": return "Actualizaciones y mods";
''',
     '''            case "updates": return "Actualizaciones/parches y mods";  // AP_ANDROID_UPDATE_PICK
'''),
    # ---- phone_recomp.py
    (PY,
     '''    ap.add_argument("--hud-lib", help="libtsuki_hud.so (the phone); without it the HUD uses numpy (a PC)")
''',
     '''    ap.add_argument("--hud-lib", help="libtsuki_hud.so (the phone); without it the HUD uses numpy (a PC)")
    ap.add_argument("--update", action="append", default=[], metavar="[EDITION=]NSP",   # AP_ANDROID_UPDATE_PICK
                    help="an update .nsp chosen in the app, read where it is (repeatable; EDITION=japan|global)")
'''),
    (PY,
     '''    c.hud_lib = absp(a.hud_lib)
''',
     '''    c.hud_lib = absp(a.hud_lib)
    c.picked = []   # AP_ANDROID_UPDATE_PICK: (edition or None, path) of the .nsp chosen in the app
    for u in a.update:
        ed, _, p = u.partition("=") if u.split("=", 1)[0] in ("japan", "global") else ("", "", u)
        c.picked.append((ed or None, os.path.abspath(p)))
'''),
    (PY,
     '''    nsps = update_nsps(c)
''',
     '''    nsps = update_nsps(c)
    nsps += [p for p in picked_nsps(c) if layer_name(p) not in {layer_name(n) for n in nsps}]   # AP_ANDROID_UPDATE_PICK
    drop_unpicked(c)
'''),
    (PY,
     '''        write_crlf(os.path.join(tmp, "source.txt"), stamp)
''',
     '''        write_crlf(os.path.join(tmp, "source.txt"), stamp)
        if f in picked_nsps(c):   # AP_ANDROID_UPDATE_PICK: chosen in the app; its layer goes when it is no longer chosen
            write_crlf(os.path.join(tmp, "picked.txt"), f)
'''),
    (PY,
     '''    return [nsps, hand]
''',
     '''    return [nsps, hand, picked_key(c)]   # AP_ANDROID_UPDATE_PICK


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
'''),
    # ---- RecompService.java: the chosen paths
    (SVC,
     '''            if (dump != null) add(cmd, "--dump", dump);
''',
     '''            if (dump != null) add(cmd, "--dump", dump);
            for (String ed : new String[] {"global", "japan"}) {   // AP_ANDROID_UPDATE_PICK: the .nsp chosen in RecompRun
                String u = getSharedPreferences("launcher", MODE_PRIVATE).getString("update_" + ed, null);
                if (u != null) add(cmd, "--update", ed + "=" + u);
            }
'''),
    # ---- RecompRun.java
    (RUN,
     '''    static final int PICK_KEYS = 41;
''',
     '''    static final int PICK_KEYS = 41;
    Button update, unupdate;  // AP_ANDROID_UPDATE_PICK: chooses or forgets an update .nsp, kept by its path
    static final int PICK_UPDATE = 42;
'''),
    (RUN,
     '''        keys.setVisibility(running ? View.GONE : View.VISIBLE);  // AP_ANDROID_KEYS_PICK
''',
     '''        keys.setVisibility(running ? View.GONE : View.VISIBLE);  // AP_ANDROID_KEYS_PICK
        update.setVisibility(running ? View.GONE : View.VISIBLE);  // AP_ANDROID_UPDATE_PICK
        unupdate.setVisibility(!running && !chosenUpdates().isEmpty() ? View.VISIBLE : View.GONE);
'''),
    (RUN,
     '''        if (keysNote != null && System.currentTimeMillis() < keysNoteUntil) sb.insert(0, keysNote + "\\n\\n");  // AP_ANDROID_KEYS_PICK
''',
     '''        if (keysNote != null && System.currentTimeMillis() < keysNoteUntil) sb.insert(0, keysNote + "\\n\\n");  // AP_ANDROID_KEYS_PICK
        sb.append(updatesText());  // AP_ANDROID_UPDATE_PICK
'''),
    (RUN,
     '''        super.onActivityResult(request, result, data);
''',
     '''        super.onActivityResult(request, result, data);
        if (request == PICK_UPDATE) {  // AP_ANDROID_UPDATE_PICK
            if (result == RESULT_OK && data != null && data.getData() != null) updatePicked(data.getData());
            return;
        }
'''),
    (RUN,
     '''        for (Button b : new Button[] {go, keys, stop, back}) page.addView(b);
''',
     '''        update = button(t("Elegir actualizaci\\u00f3n/parche", "Choose update/patch"), new View.OnClickListener() { public void onClick(View v) { pickUpdate(); } });  // AP_ANDROID_UPDATE_PICK
        unupdate = button(t("Quitar actualizaci\\u00f3n/parche", "Remove update/patch"), new View.OnClickListener() { public void onClick(View v) { forgetUpdate(); } });
        for (Button b : new Button[] {go, keys, update, unupdate, stop, back}) page.addView(b);
'''),
    (RUN,
     '''    int dp(int v) { return (int) (v * getResources().getDisplayMetrics().density + 0.5f); }
''',
     '''    // AP_ANDROID_UPDATE_PICK (apply_android_update_pick.py): an update or patch .nsp chosen with Android's file picker,
    // kept by its path (one per edition, preference update_<edition>); phone_recomp.py reads it where it is.

    static final long BASE_GLOBAL = 0x010057A01E4D4000L, BASE_JAPAN = 0x01001DC01486A000L;

    // The edition of an update .nsp from its file list (no keys needed): the ticket "<title id><key gen>.tik" names
    // the title; an update is the base title with 0x800. "global" / "japan", "base" (the game itself), "other" (another
    // title), or null (no ticket: cannot be told).
    static String nspEdition(File f) throws java.io.IOException {
        try (java.io.RandomAccessFile r = new java.io.RandomAccessFile(f, "r")) {
            byte[] h = new byte[16];
            r.readFully(h);
            if (h[0] != 'P' || h[1] != 'F' || h[2] != 'S' || h[3] != '0') return "notnsp";
            int n = (h[4] & 0xff) | (h[5] & 0xff) << 8 | (h[6] & 0xff) << 16 | (h[7] & 0xff) << 24;
            int strs = (h[8] & 0xff) | (h[9] & 0xff) << 8 | (h[10] & 0xff) << 16 | (h[11] & 0xff) << 24;
            if (n < 0 || n > 4096 || strs < 0 || strs > (1 << 20)) return "notnsp";
            r.seek(16 + 24L * n);
            byte[] names = new byte[strs];
            r.readFully(names);
            for (String name : new String(names, java.nio.charset.StandardCharsets.US_ASCII).split("\\0")) {
                if (!name.toLowerCase(Locale.ROOT).endsWith(".tik") || name.length() < 20) continue;
                long id;
                try {
                    id = Long.parseUnsignedLong(name.substring(0, 16), 16);
                } catch (NumberFormatException e) {
                    continue;
                }
                long base = id & ~0xFFFL;
                if (base != BASE_GLOBAL && base != BASE_JAPAN) return "other";
                if ((id & 0xFFFL) == 0) return "base";
                return base == BASE_GLOBAL ? "global" : "japan";
            }
            return null;
        }
    }

    String edName(String ed) { return ed.equals("global") ? t("global", "global") : t("japonesa", "Japanese"); }

    java.util.List<String> chosenUpdates() {
        java.util.List<String> out = new java.util.ArrayList<>();
        for (String ed : new String[] {"global", "japan"})
            if (prefs().getString("update_" + ed, null) != null) out.add(ed);
        return out;
    }

    String updatesText() {
        StringBuilder sb = new StringBuilder();
        for (String ed : chosenUpdates()) {
            String p = prefs().getString("update_" + ed, "");
            sb.append("\\n\\n").append(t("Actualizaci\\u00f3n/parche para la edici\\u00f3n ", "Update/patch for the "))
              .append(edName(ed)).append(t("", " edition")).append("\\n  ").append(p);
            if (!new File(p).isFile()) sb.append("\\n  ").append(t("No se encuentra el archivo, se usa la \\u00faltima ya procesada",
                                                                    "The file is not there, the last one processed is used"));
        }
        return sb.toString();
    }

    void note(String text, boolean ok) {
        keysNote = (ok ? "" : "! ") + text;
        keysNoteUntil = System.currentTimeMillis() + 8000;
        show();
    }

    void pickUpdate() {
        android.content.Intent i = new android.content.Intent(android.content.Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(android.content.Intent.CATEGORY_OPENABLE);
        i.setType("*/*");   // .nsp has no MIME type of its own
        try {
            startActivityForResult(i, PICK_UPDATE);
        } catch (Exception e) {
            note(t("No se encontr\\u00f3 un selector de archivos. ", "No file picker was found. ") + e, false);
        }
    }

    void updatePicked(android.net.Uri uri) {
        final String path = Home.uriToPath(uri, false);
        if (path == null) {
            note(t("Ese archivo no est\\u00e1 en el almacenamiento del tel\\u00e9fono ni en la tarjeta SD. En el selector, entra por "
                 + "Almacenamiento interno o por la tarjeta.",
                   "That file is not on the phone's storage or the SD card. In the picker, go in through Internal storage or "
                 + "the card."), false);
            return;
        }
        String ed;
        try {
            ed = nspEdition(new File(path));
        } catch (Exception e) {
            note(t("No se puede leer ", "Cannot read ") + path + ". " + e.getMessage(), false);
            return;
        }
        if ("notnsp".equals(ed)) {
            note(t("Ese archivo no es un .nsp. Las actualizaciones y los parches van en .nsp.",
                   "That file is not an .nsp. Updates and patches come as .nsp."), false);
        } else if ("base".equals(ed)) {
            note(t("Ese .nsp es el juego base, no una actualizaci\\u00f3n/parche. Ponlo en la carpeta del port como dump.",
                   "That .nsp is the base game, not an update/patch. Put it in the port folder as the dump."), false);
        } else if ("other".equals(ed)) {
            note(t("Ese .nsp no es de Tsukihime.", "That .nsp is not of Tsukihime."), false);
        } else if (ed != null) {
            keepUpdate(ed, path);
        } else {
            final String[] eds = {"global", "japan"};
            new AlertDialog.Builder(this)
                .setTitle(t("\\u00bfDe qu\\u00e9 edici\\u00f3n es esta actualizaci\\u00f3n/parche?", "Which edition is this update/patch for?"))
                .setItems(new String[] {t("Edici\\u00f3n global", "Global edition"), t("Edici\\u00f3n japonesa", "Japanese edition")},
                          new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int which) { keepUpdate(eds[which], path); }
                })
                .setNegativeButton(t("Volver", "Back"), null)
                .show();
        }
    }

    void keepUpdate(String ed, String path) {
        prefs().edit().putString("update_" + ed, path).apply();
        note(t("Actualizaci\\u00f3n/parche listo para la edici\\u00f3n " + edName(ed) + ". Se aplica al recompilar esa edici\\u00f3n.",
               "Update/patch ready for the " + edName(ed) + " edition. It is applied when that edition is recompiled."), true);
    }

    void forgetUpdate() {
        final java.util.List<String> eds = chosenUpdates();
        if (eds.isEmpty()) return;
        if (eds.size() == 1) {
            dropUpdate(eds.get(0));
            return;
        }
        String[] names = new String[eds.size()];
        for (int i = 0; i < names.length; i++) names[i] = t("Edici\\u00f3n ", "") + edName(eds.get(i)) + t("", " edition");
        new AlertDialog.Builder(this)
            .setTitle(t("\\u00bfQu\\u00e9 actualizaci\\u00f3n/parche quitar?", "Which update/patch to remove?"))
            .setItems(names, new DialogInterface.OnClickListener() {
                public void onClick(DialogInterface d, int which) { dropUpdate(eds.get(which)); }
            })
            .setNegativeButton(t("Volver", "Back"), null)
            .show();
    }

    void dropUpdate(String ed) {
        prefs().edit().remove("update_" + ed).apply();
        note(t("Se quit\\u00f3 la actualizaci\\u00f3n/parche. La pr\\u00f3xima recompilaci\\u00f3n de la edici\\u00f3n " + edName(ed) + " deja el juego sin ella.",
               "Update/patch removed. The next recompilation of the " + edName(ed) + " edition leaves the game without it."), true);
    }

    int dp(int v) { return (int) (v * getResources().getDisplayMetrics().density + 0.5f); }
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
