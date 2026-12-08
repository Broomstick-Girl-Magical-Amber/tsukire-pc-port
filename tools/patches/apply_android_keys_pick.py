"""apply_android_keys_pick.py - "Elegir prod.keys" on the phone's recompilation screen (AP_ANDROID_KEYS_PICK).

The screen of the recompilation on the phone (RecompRun.java) gets a button to pick prod.keys with Android's file
picker, from anywhere (Downloads, a USB drive, a cloud folder...). A copy goes to <port folder>/data/prod.keys, where
phone_recomp.py reads it, as it is (its content is not checked); the original is not touched. Android only.

Touches only files outside the framework:
  ../android/java/io/github/tsukire/launcher/RecompRun.java   the button, the copy and the "missing" text
Idempotent (marker AP_ANDROID_KEYS_PICK), all or nothing, keeps CRLF and BOM, --remove leaves the file byte for byte as
it was. No row in $Markers of recomp_tsukihime.ps1.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_keys_pick.py
"""
from _patch import run

MARK = "AP_ANDROID_KEYS_PICK"
CONSOLIDATED = ("part of the tree for good: apply_android_texts.py rewrites the launcher texts it added, and "
                "apply_android_update_pick.py builds on the recompilation screen")
RUN = "../android/java/io/github/tsukire/launcher/RecompRun.java"

EDITS = [
    (RUN,
     '''    Button go, stop, back;
''',
     '''    Button go, stop, back;
    Button keys;  // AP_ANDROID_KEYS_PICK: picks prod.keys and copies it to <port folder>/data
    static final int PICK_KEYS = 41;
    String keysNote;   // what happened with the picked file, shown for a few seconds
    long keysNoteUntil;
'''),
    (RUN,
     '''            return t("Falta prod.keys de tu consola en la carpeta del port o en data/.",
                     "prod.keys from your console is missing in the port folder or in data/.");
''',
     '''            return t("Falta prod.keys de tu consola en la carpeta del port o en data/: usa \\"Elegir prod.keys\\".",  // AP_ANDROID_KEYS_PICK
                     "prod.keys from your console is missing in the port folder or in data/: use \\"Choose prod.keys\\".");
'''),
    (RUN,
     '''        stop.setVisibility(running ? View.VISIBLE : View.GONE);
''',
     '''        stop.setVisibility(running ? View.VISIBLE : View.GONE);
        keys.setVisibility(running ? View.GONE : View.VISIBLE);  // AP_ANDROID_KEYS_PICK
'''),
    (RUN,
     '''        for (Button b : new Button[] {go, stop, back}) page.addView(b);
''',
     '''        keys = button(t("Elegir prod.keys", "Choose prod.keys"), new View.OnClickListener() { public void onClick(View v) { pickKeys(); } });  // AP_ANDROID_KEYS_PICK
        for (Button b : new Button[] {go, keys, stop, back}) page.addView(b);
'''),
    (RUN,
     '''        status.setText(sb.toString());
''',
     '''        if (keysNote != null && System.currentTimeMillis() < keysNoteUntil) sb.insert(0, keysNote + "\\n\\n");  // AP_ANDROID_KEYS_PICK
        status.setText(sb.toString());
'''),
    (RUN,
     '''    void buildViews() {
''',
     '''    // AP_ANDROID_KEYS_PICK (apply_android_keys_pick.py): prod.keys picked with Android's file picker, from anywhere,
    // copied to <port folder>/data/prod.keys (where phone_recomp.py reads it). The original stays where it was.
    void pickKeys() {
        String f = prefs().getString("folder", null);
        if (f == null || !new File(f).isDirectory()) {
            status.setText(t("Elige primero en el inicio la carpeta del port.", "First choose the port folder on the home screen."));
            status.setTextColor(Color.rgb(255, 170, 120));
            return;
        }
        android.content.Intent i = new android.content.Intent(android.content.Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(android.content.Intent.CATEGORY_OPENABLE);
        i.setType("*/*");   // .keys has no MIME type of its own
        try {
            startActivityForResult(i, PICK_KEYS);
        } catch (Exception e) {
            status.setText(t("No hay un selector de archivos: ", "No file picker: ") + e);
        }
    }

    @Override
    protected void onActivityResult(int request, int result, android.content.Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_KEYS || result != RESULT_OK || data == null || data.getData() == null) return;
        String f = prefs().getString("folder", null);
        String msg;
        boolean ok = false;
        try {
            byte[] buf = new byte[1024 * 1024];
            int n = 0;
            try (java.io.InputStream in = getContentResolver().openInputStream(data.getData())) {
                for (int r; n < buf.length && (r = in.read(buf, n, buf.length - n)) > 0; ) n += r;
                if (in.read() >= 0) throw new java.io.IOException(t("archivo de m\\u00e1s de 1 MB", "file over 1 MB"));
            }
            File dir = new File(f, "data");
            dir.mkdirs();
            File dst = new File(dir, "prod.keys"), tmp = new File(dir, "prod.keys.tmp");
            try (java.io.FileOutputStream o = new java.io.FileOutputStream(tmp)) {
                o.write(buf, 0, n);
            }
            if (dst.exists() && !dst.delete()) throw new java.io.IOException("cannot replace " + dst);
            if (!tmp.renameTo(dst)) throw new java.io.IOException("cannot write " + dst);
            msg = t("prod.keys copiado a ", "prod.keys copied to ") + dst.getPath();
            ok = true;
        } catch (Exception e) {
            msg = t("No se pudo usar ese archivo: ", "That file could not be used: ") + e.getMessage();
        }
        keysNote = (ok ? "" : "! ") + msg;
        keysNoteUntil = System.currentTimeMillis() + 8000;
        show();
    }

    void buildViews() {
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
