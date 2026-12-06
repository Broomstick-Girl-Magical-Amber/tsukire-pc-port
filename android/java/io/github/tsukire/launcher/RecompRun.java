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
            return t("Falta el permiso de acceso a todos los archivos: en el inicio, \"Dar permiso\".",
                     "All files access is missing: on the home screen, \"Grant access\".");
        String f = prefs().getString("folder", null);
        if (f == null || !new File(f).isDirectory())
            return t("Elige primero en el inicio la carpeta del port, con el dump .xci/.nsp y prod.keys adentro.",
                     "First choose the port folder on the home screen, with the .xci/.nsp dump and prod.keys inside.");
        if (!new File(f, "prod.keys").isFile() && !new File(f, "data/prod.keys").isFile())
            return t("Falta prod.keys de tu consola en la carpeta del port o en data/: usa \"Elegir prod.keys\".",  // AP_ANDROID_KEYS_PICK
                     "prod.keys from your console is missing in the port folder or in data/: use \"Choose prod.keys\".");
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
                        + "tel\u00e9fono, y lo calienta: mejor con el cargador puesto.\n\n"
                        + "Necesita unos 3 GB libres en el tel\u00e9fono mientras trabaja, que se borran al terminar, y unos "
                        + "200 MB en la carpeta del port.\n\n"
                        + "Si tienes actualizaciones o traducciones en .nsp, ponlas antes en la carpeta updates del port: "
                        + "se aplican al recompilar.\n\n"
                        + "Puedes salir de la app: sigue en segundo plano. Si se detiene, la pr\u00f3xima vez contin\u00faa.",
                          "The game is recompiled from your dump, without a PC. It takes 10 to 20 minutes, depending on your "
                        + "phone, and warms it up: better with the charger on.\n\n"
                        + "It needs about 3 GB free on the phone while it works, deleted at the end, and about 200 MB in "
                        + "the port folder.\n\n"
                        + "If you have updates or translations as .nsp, put them in the updates folder of the port first: "
                        + "they are applied when recompiling.\n\n"
                        + "You can leave the app: it goes on in the background. If it stops, the next run goes on."))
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
        StringBuilder sb = new StringBuilder();
        long end = running ? System.currentTimeMillis() : s.endedMs;
        long secs = s.startedMs > 0 ? (end - s.startedMs) / 1000 : 0;
        int color = Color.WHITE;
        if (s.startedMs == 0) {
            String m = missing();
            sb.append(m != null ? m : t("Listo para recompilar el juego desde el dump de la carpeta del port.",
                                        "Ready to recompile the game from the dump of the port folder."));
            if (m != null) color = Color.rgb(255, 170, 120);
            bar.setVisibility(View.GONE);
        } else {
            sb.append(running ? t("Paso ", "Step ") + s.step + "/" + s.steps + ": " + s.stepText
                              : resultText(s));
            if (running && s.total > 0)
                sb.append(String.format(Locale.ROOT, "\n%d / %d %s", s.done, s.total, s.unit));
            sb.append(String.format(Locale.ROOT, "\n%s %d:%02d", t("Tiempo", "Time"), secs / 60, secs % 60));
            if (!running && s.result.equals("fail")) color = Color.rgb(255, 170, 120);
            if (!s.log.isEmpty()) sb.append("\n").append(t("Registro: ", "Log: ")).append(s.log);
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
            return t("Terminado: ya puedes jugar desde el inicio.\n", "Finished: you can play from the home screen.\n") + s.message;
        if (s.result.equals("cancelled"))
            return t("Detenido. La pr\u00f3xima vez sigue desde donde qued\u00f3.", "Stopped. The next run goes on from where it stopped.");
        if (s.result.isEmpty()) return t("Empezando...", "Starting...");
        return t("Fall\u00f3: ", "Failed: ") + s.message;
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
            msg = t("No se pudo usar ese archivo: ", "That file could not be used: ") + e.getMessage();
        }
        keysNote = (ok ? "" : "! ") + msg;
        keysNoteUntil = System.currentTimeMillis() + 8000;
        show();
    }

    void buildViews() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(Color.rgb(16, 20, 34));
        page.setPadding(dp(20), dp(28), dp(20), dp(16));
        title = text(t("Recompilar en el tel\u00e9fono", "Recompile on the phone"), 20, Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setPadding(0, 0, 0, dp(12));
        page.addView(title);
        go = button(t("Recompilar", "Recompile"), new View.OnClickListener() { public void onClick(View v) { ask(null); } });
        stop = button(t("Detener", "Stop"), new View.OnClickListener() { public void onClick(View v) { RecompService.cancel(); } });
        back = button(t("Volver", "Back"), new View.OnClickListener() { public void onClick(View v) { finish(); } });
        keys = button(t("Elegir prod.keys", "Choose prod.keys"), new View.OnClickListener() { public void onClick(View v) { pickKeys(); } });  // AP_ANDROID_KEYS_PICK
        for (Button b : new Button[] {go, keys, stop, back}) page.addView(b);
        status = text("", 14, Color.WHITE);
        status.setTypeface(Typeface.MONOSPACE);
        status.setPadding(0, dp(12), 0, dp(8));
        page.addView(status);
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        page.addView(bar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        linesView = new ScrollView(this);
        lines = text("", 11, Color.rgb(200, 206, 220));
        lines.setTypeface(Typeface.MONOSPACE);
        lines.setTextIsSelectable(true);
        linesView.addView(lines);
        page.addView(linesView, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        AutoRotate.attach(this, page);   // sideways: the buttons on the left, the progress on the right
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
        Button b = new Button(this);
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
