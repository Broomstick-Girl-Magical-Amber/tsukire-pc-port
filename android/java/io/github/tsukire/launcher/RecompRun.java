// The screen of the recompilation on the phone (RecompService.java does the work): what it needs, a button to start
// or stop it, the step and its progress, and the last lines of phone_recomp.py. Opened from the home screen (only with
// the recompilation kit in the APK) and from the service's notification. The port folder is the one chosen on the
// home screen; the dump is found there by phone_recomp.py (or the one chosen with "Choose dump"). It turns with the
// phone: a turn starts the screen again, which only shows the state of RecompService.
package io.github.tsukire.launcher;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.DialogInterface;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.File;
import java.util.Locale;

public class RecompRun extends Activity {
    // Opened for one edition and dump (Home: "Elegir dump" with a dump of the other edition): asked right away.
    static final String EXTRA_EDITION = "edition", EXTRA_DUMP = "dump";
    String fixedDump;
    boolean es;
    TextView title, status, lines;
    ProgressBar bar;
    Button go, stop, back;
    Button keys;  // AP_ANDROID_KEYS_PICK: picks prod.keys and copies it to <port folder>/data
    static final int PICK_KEYS = 41;
    Button update, unupdate;  // AP_ANDROID_UPDATE_PICK: chooses or forgets an update .nsp, kept by its path
    static final int PICK_UPDATE = 42;
    String keysNote;   // what happened with the picked file, shown for a few seconds
    long keysNoteUntil;
    ScrollView linesView;
    final Handler handler = new Handler(Looper.getMainLooper());
    boolean shownChoice;

    final Runnable tick = new Runnable() { public void run() {
        show();
        handler.postDelayed(this, 500);
    } };

    String t(String spanish, String english) { return es ? spanish : english; }

    SharedPreferences prefs() { return getSharedPreferences("launcher", MODE_PRIVATE); }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        es = Locale.getDefault().getLanguage().equals("es");
        setRequestedOrientation(13);   // SCREEN_ORIENTATION_FULL_USER: turns with the phone (its rotation lock)
        buildViews();
        final String ed = getIntent().getStringExtra(EXTRA_EDITION);
        fixedDump = getIntent().getStringExtra(EXTRA_DUMP);
        Home.resolver = getContentResolver();  // AP_ANDROID_DUMP_NOTICE: Home.uriToPath for the files of Downloads
        if (saved == null && ed != null && !RecompService.running())
            handler.post(new Runnable() { public void run() { ask(ed); } });
        if (saved == null && android.os.Build.VERSION.SDK_INT >= 33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != 0)
            requestPermissions(new String[] {"android.permission.POST_NOTIFICATIONS"}, 1);   // the progress outside the app
    }

    @Override
    protected void onResume() {
        super.onResume();
        handler.post(tick);
    }

    @Override
    protected void onPause() {
        super.onPause();
        handler.removeCallbacks(tick);
    }

    // What stops a recompilation from starting (null: nothing).
    String missing() {
        if (!RecompKit.inApk(this)) return t("Este APK no trae el kit de recompilaci\u00f3n.", "This APK has no recompilation kit.");
        if (!Environment.isExternalStorageManager())
            return t("Falta el permiso de acceso a todos los archivos. En el inicio, toca \"Dar permiso\".",  // AP_ANDROID_TEXTS
                     "All files access is missing. On the home screen, tap \"Grant access\".");
        String f = prefs().getString("folder", null);
        if (f == null || !new File(f).isDirectory())
            return t("Elige primero en el inicio la carpeta del port, con el dump .xci/.nsp y prod.keys adentro.",
                     "First choose the port folder on the home screen, with the .xci/.nsp dump and prod.keys inside.");
        if (!new File(f, "prod.keys").isFile() && !new File(f, "data/prod.keys").isFile())
            return t("Falta prod.keys de tu consola en la carpeta del port o en data/. Usa \"Elegir prod.keys\".",  // AP_ANDROID_KEYS_PICK
                     "prod.keys from your console is missing in the port folder or in data/. Use \"Choose prod.keys\".");
        return null;
    }

    void ask(final String edition) {
        String m = missing();
        if (m != null) {
            status.setText(m);
            status.setTextColor(Color.rgb(255, 170, 120));
            return;
        }
        new AlertDialog.Builder(this)
            .setTitle(t("Recompilar en el tel\u00e9fono", "Recompile on the phone"))
            .setMessage(t("Se recompila el juego desde tu dump, sin PC. Tarda entre 10 y 20 minutos, dependiendo de tu "
                        + "tel\u00e9fono, y lo calienta, as\u00ed que mejor con el cargador puesto.\n\n"
                        + "Necesita unos 3 GB libres en el tel\u00e9fono mientras trabaja, que se borran al terminar, y unos "
                        + "200 MB en la carpeta del port.\n\n"
                        + "Si tienes actualizaciones/parches o traducciones en .nsp, ponlos antes en la carpeta updates del port o "
                        + "el\u00edgelos con \"Elegir actualizaci\u00f3n/parche\". Se aplican al recompilar.\n\n"
                        + "Puedes salir de la app, sigue en segundo plano. Si se detiene, la pr\u00f3xima vez contin\u00faa.",
                          "The game is recompiled from your dump, without a PC. It takes 10 to 20 minutes, depending on your "
                        + "phone, and warms it up, so better with the charger on.\n\n"
                        + "It needs about 3 GB free on the phone while it works, deleted at the end, and about 200 MB in "
                        + "the port folder.\n\n"
                        + "If you have updates/patches or translations as .nsp, put them in the updates folder of the port first or "
                        + "choose them with \"Choose update/patch\". They are applied when recompiling.\n\n"
                        + "You can leave the app, it goes on in the background. If it stops, the next run goes on."))
            .setNegativeButton(t("Volver", "Back"), null)
            .setPositiveButton(t("Recompilar", "Recompile"), new DialogInterface.OnClickListener() {
                public void onClick(DialogInterface d, int which) { begin(edition); }
            })
            .show();
    }

    void begin(String edition) {
        shownChoice = false;
        String f = prefs().getString("folder", null);
        // --dump only adds a candidate: phone_recomp.py also looks at the dumps of the folder and takes the one of the
        // edition asked for (or asks which, with both)
        String dump = fixedDump != null ? fixedDump : prefs().getString("dump", null);
        if (dump != null && !new File(dump).isFile()) dump = null;
        RecompService.start(this, f, edition, dump);
        show();
    }

    // Dumps of both editions in the folder: which one.
    void choose(final String[] eds) {
        shownChoice = true;
        final String[] names = new String[eds.length];
        for (int i = 0; i < eds.length; i++)
            names[i] = eds[i].equals("global") ? t("Edici\u00f3n global", "Global edition") : t("Edici\u00f3n japonesa", "Japanese edition");
        new AlertDialog.Builder(this)
            .setTitle(t("Hay dumps de las dos ediciones", "There are dumps of both editions"))
            .setItems(names, new DialogInterface.OnClickListener() {
                public void onClick(DialogInterface d, int which) { begin(eds[which]); }
            })
            .setNegativeButton(t("Volver", "Back"), null)
            .show();
    }

    void show() {
        RecompService.State s = RecompService.state;
        boolean running = s.running;
        go.setVisibility(running ? View.GONE : View.VISIBLE);
        stop.setVisibility(running ? View.VISIBLE : View.GONE);
        keys.setVisibility(running ? View.GONE : View.VISIBLE);  // AP_ANDROID_KEYS_PICK
        update.setVisibility(running ? View.GONE : View.VISIBLE);  // AP_ANDROID_UPDATE_PICK
        unupdate.setVisibility(!running && !chosenUpdates().isEmpty() ? View.VISIBLE : View.GONE);
        StringBuilder sb = new StringBuilder();
        long end = running ? System.currentTimeMillis() : s.endedMs;
        long secs = s.startedMs > 0 ? (end - s.startedMs) / 1000 : 0;
        int color = Style.TEXT;  // AP_ANDROID_STYLE
        if (s.startedMs == 0) {
            String m = missing();
            sb.append(m != null ? m : t("Listo para recompilar el juego desde el dump de la carpeta del port.",
                                        "Ready to recompile the game from the dump of the port folder."));
            String chosen = prefs().getString("dump", null);  // AP_ANDROID_DUMP_NOTICE: the dump chosen on the home screen
            if (m == null && fixedDump == null && chosen != null)
                sb.append(new File(chosen).isFile()
                    ? t("\nDump elegido " + chosen, "\nChosen dump " + chosen)
                    : t("\nEl dump elegido ya no est\u00e1 en " + chosen, "\nThe chosen dump is no longer at " + chosen));
            if (m != null) color = Color.rgb(255, 170, 120);
            bar.setVisibility(View.GONE);
        } else {
            sb.append(running ? t("Paso ", "Step ") + s.step + t(" de ", " of ") + s.steps + "\n" + s.stepText
                              : resultText(s));
            if (running && s.total > 0)
                sb.append(String.format(Locale.ROOT, "\n%d / %d %s", s.done, s.total, s.unit));
            sb.append(String.format(Locale.ROOT, "\n%s %d min %02d s", t("Tiempo", "Time"), secs / 60, secs % 60));  // AP_ANDROID_TEXTS
            if (!running && s.result.equals("fail")) color = Color.rgb(255, 170, 120);
            if (!s.log.isEmpty()) sb.append("\n").append(t("Registro en ", "Log in ")).append(s.log);
            synchronized (s) {
                if (!s.warnings.isEmpty()) sb.append("\n").append(s.warnings.size()).append(t(" avisos, ver el registro", " warnings, see the log"));
            }
            bar.setVisibility(running ? View.VISIBLE : View.GONE);
            bar.setIndeterminate(s.total <= 0);
            if (s.total > 0) {
                bar.setMax(1000);
                bar.setProgress((int) (1000 * s.done / s.total));
            }
        }
        if (keysNote != null && System.currentTimeMillis() < keysNoteUntil) sb.insert(0, keysNote + "\n\n");  // AP_ANDROID_KEYS_PICK
        sb.append(updatesText());  // AP_ANDROID_UPDATE_PICK
        status.setText(sb.toString());
        status.setTextColor(color);
        String tail = s.tail();
        if (!tail.equals(lines.getText().toString())) {
            lines.setText(tail);
            linesView.post(new Runnable() { public void run() { linesView.fullScroll(View.FOCUS_DOWN); } });
        }
        if (!running && s.choose != null && !shownChoice) choose(s.choose);
    }

    String resultText(RecompService.State s) {
        if (s.result.equals("ok"))
            return t("Terminado. Ya puedes jugar desde el inicio.\n", "Finished. You can play from the home screen.\n") + s.message;
        if (s.result.equals("cancelled"))
            return t("Detenido. La pr\u00f3xima vez sigue desde donde qued\u00f3.", "Stopped. The next run goes on from where it stopped.");
        if (s.result.isEmpty()) return t("Empezando...", "Starting...");
        return t("Fall\u00f3.\n", "Failed.\n") + s.message;
    }

    // AP_ANDROID_KEYS_PICK (apply_android_keys_pick.py): prod.keys picked with Android's file picker, from anywhere,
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
            status.setText(t("No hay un selector de archivos. ", "No file picker. ") + e);
        }
    }

    @Override
    protected void onActivityResult(int request, int result, android.content.Intent data) {
        super.onActivityResult(request, result, data);
        if (request == PICK_UPDATE) {  // AP_ANDROID_UPDATE_PICK
            if (result == RESULT_OK && data != null && data.getData() != null) updatePicked(data.getData());
            return;
        }
        if (request != PICK_KEYS || result != RESULT_OK || data == null || data.getData() == null) return;
        String f = prefs().getString("folder", null);
        String msg;
        boolean ok = false;
        try {
            byte[] buf = new byte[1024 * 1024];
            int n = 0;
            try (java.io.InputStream in = getContentResolver().openInputStream(data.getData())) {
                for (int r; n < buf.length && (r = in.read(buf, n, buf.length - n)) > 0; ) n += r;
                if (in.read() >= 0) throw new java.io.IOException(t("archivo de m\u00e1s de 1 MB", "file over 1 MB"));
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
            msg = t("No se pudo usar ese archivo. ", "That file could not be used. ") + e.getMessage();
        }
        keysNote = (ok ? "" : "! ") + msg;
        keysNoteUntil = System.currentTimeMillis() + 8000;
        show();
    }

    void buildViews() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackground(Style.background());  // AP_ANDROID_STYLE
        page.setPadding(dp(20), dp(28), dp(20), dp(16));
        title = text(t("Recompilar en el tel\u00e9fono", "Recompile on the phone"), 20, Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        Style.title(title);  // AP_ANDROID_STYLE
        page.addView(title);
        go = button(t("Recompilar", "Recompile"), new View.OnClickListener() { public void onClick(View v) { ask(null); } });
        stop = button(t("Detener", "Stop"), new View.OnClickListener() { public void onClick(View v) { RecompService.cancel(); } });
        back = button(t("Volver", "Back"), new View.OnClickListener() { public void onClick(View v) { finish(); } });
        keys = button(t("Elegir prod.keys", "Choose prod.keys"), new View.OnClickListener() { public void onClick(View v) { pickKeys(); } });  // AP_ANDROID_KEYS_PICK
        update = button(t("Elegir actualizaci\u00f3n/parche", "Choose update/patch"), new View.OnClickListener() { public void onClick(View v) { pickUpdate(); } });  // AP_ANDROID_UPDATE_PICK
        unupdate = button(t("Quitar actualizaci\u00f3n/parche", "Remove update/patch"), new View.OnClickListener() { public void onClick(View v) { forgetUpdate(); } });
        for (Button b : new Button[] {go, keys, update, unupdate, stop, back}) page.addView(b);
        status = text("", 14, Color.WHITE);
        status.setTypeface(Typeface.MONOSPACE);
        Style.card(status);  // AP_ANDROID_STYLE
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        sp.setMargins(0, dp(6), 0, dp(8));
        status.setLayoutParams(sp);
        page.addView(status);
        Style.primary(go);  // AP_ANDROID_STYLE
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        page.addView(bar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        linesView = new ScrollView(this);
        lines = text("", 11, Color.rgb(200, 206, 220));
        Style.logCard(lines);  // AP_ANDROID_STYLE
        lines.setTextIsSelectable(true);
        linesView.addView(lines);
        page.addView(linesView, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        AutoRotate.attach(this, page);   // sideways: the buttons on the left, the progress on the right
    }

    // AP_ANDROID_UPDATE_PICK (apply_android_update_pick.py): an update or patch .nsp chosen with Android's file picker,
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
            for (String name : new String(names, java.nio.charset.StandardCharsets.US_ASCII).split("\0")) {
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
            sb.append("\n\n").append(t("Actualizaci\u00f3n/parche para la edici\u00f3n ", "Update/patch for the "))
              .append(edName(ed)).append(t("", " edition")).append("\n  ").append(p);
            if (!new File(p).isFile()) sb.append("\n  ").append(t("No se encuentra el archivo, se usa la \u00faltima ya procesada",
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
            note(t("No se encontr\u00f3 un selector de archivos. ", "No file picker was found. ") + e, false);
        }
    }

    void updatePicked(android.net.Uri uri) {
        final String path = Home.uriToPath(uri, false);
        if (path == null) {
            note(t("Ese archivo no est\u00e1 en el almacenamiento del tel\u00e9fono ni en la tarjeta SD. En el selector, entra por "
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
            note(t("Ese .nsp es el juego base, no una actualizaci\u00f3n/parche. Ponlo en la carpeta del port como dump.",
                   "That .nsp is the base game, not an update/patch. Put it in the port folder as the dump."), false);
        } else if ("other".equals(ed)) {
            note(t("Ese .nsp no es de Tsukihime.", "That .nsp is not of Tsukihime."), false);
        } else if (ed != null) {
            keepUpdate(ed, path);
        } else {
            final String[] eds = {"global", "japan"};
            new AlertDialog.Builder(this)
                .setTitle(t("\u00bfDe qu\u00e9 edici\u00f3n es esta actualizaci\u00f3n/parche?", "Which edition is this update/patch for?"))
                .setItems(new String[] {t("Edici\u00f3n global", "Global edition"), t("Edici\u00f3n japonesa", "Japanese edition")},
                          new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int which) { keepUpdate(eds[which], path); }
                })
                .setNegativeButton(t("Volver", "Back"), null)
                .show();
        }
    }

    void keepUpdate(String ed, String path) {
        prefs().edit().putString("update_" + ed, path).apply();
        note(t("Actualizaci\u00f3n/parche listo para la edici\u00f3n " + edName(ed) + ". Se aplica al recompilar esa edici\u00f3n.",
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
        for (int i = 0; i < names.length; i++) names[i] = t("Edici\u00f3n ", "") + edName(eds.get(i)) + t("", " edition");
        new AlertDialog.Builder(this)
            .setTitle(t("\u00bfQu\u00e9 actualizaci\u00f3n/parche quitar?", "Which update/patch to remove?"))
            .setItems(names, new DialogInterface.OnClickListener() {
                public void onClick(DialogInterface d, int which) { dropUpdate(eds.get(which)); }
            })
            .setNegativeButton(t("Volver", "Back"), null)
            .show();
    }

    void dropUpdate(String ed) {
        prefs().edit().remove("update_" + ed).apply();
        note(t("Se quit\u00f3 la actualizaci\u00f3n/parche. La pr\u00f3xima recompilaci\u00f3n de la edici\u00f3n " + edName(ed) + " deja el juego sin ella.",
               "Update/patch removed. The next recompilation of the " + edName(ed) + " edition leaves the game without it."), true);
    }

    int dp(int v) { return (int) (v * getResources().getDisplayMetrics().density + 0.5f); }

    TextView text(String s, int sp, int color) {
        TextView tv = new TextView(this);
        tv.setText(s);
        tv.setTextSize(sp);
        tv.setTextColor(color);
        return tv;
    }

    Button button(String label, View.OnClickListener l) {
        Button b = Style.button(this);  // AP_ANDROID_STYLE
        b.setText(label);
        b.setAllCaps(false);
        b.setOnClickListener(l);
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.setMargins(0, 0, 0, dp(6));
        b.setLayoutParams(p);
        b.setGravity(Gravity.CENTER);
        return b;
    }
}
