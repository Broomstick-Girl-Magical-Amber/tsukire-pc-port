// Recompiling the game on the phone itself (the APK's recompilation kit, RecompKit.java): a foreground service that
// unpacks the kit if needed and runs android/recomp/phone_recomp.py (the kit's Python) on the port folder chosen on the
// home screen. phone_recomp.py does the work (the same steps and recipe as the PC) and prints "@@ " lines that this
// service turns into its state (read by RecompRun.java every half second) and its notification. Its whole output goes
// to <port folder>/recomp_phone.log.
// A foreground service with a partial wake lock, so the recompilation goes on with the screen off or the app in the
// background; Android 15 limits a dataSync service to 6 hours a day (onTimeout: it stops as a cancel, and the next
// run resumes from the steps already done).
package io.github.tsukire.launcher;

import android.app.ActivityManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.os.IBinder;
import android.os.PowerManager;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

public class RecompService extends Service {
    static final String CHANNEL = "recomp";
    static final int NOTE_ID = 7;
    static final String EXTRA_FOLDER = "folder", EXTRA_EDITION = "edition", EXTRA_DUMP = "dump";

    // ---- the state the screen shows (one recompilation at a time, in this process) ----------------------------------

    static final class State {
        boolean running;
        int step, steps = 10;         // 0: unpacking the kit (phone_recomp.py says how many)
        String stepText = "";
        long done, total;
        String unit = "";
        String result = "";            // "" running | ok | fail | cancelled
        String message = "";           // the failure, or the library made
        String edition = "";
        String[] choose;               // dumps of both editions: the two to choose from
        long startedMs, endedMs;
        final ArrayDeque<String> lines = new ArrayDeque<>();
        final List<String> warnings = new ArrayList<>();
        String log = "";

        synchronized void line(String l) {
            lines.addLast(l);
            while (lines.size() > 60) lines.removeFirst();
        }
        synchronized boolean hasLines() { return !lines.isEmpty(); }
        synchronized String tail() {
            StringBuilder sb = new StringBuilder();
            for (String l : lines) sb.append(l).append('\n');
            return sb.toString();
        }
    }

    static volatile State state = new State();
    static volatile Process process;
    static volatile File workDir;
    static volatile boolean cancelAsked;

    static boolean running() { return state.running; }

    static void start(Context ctx, String folder, String edition, String dump) {
        Intent i = new Intent(ctx, RecompService.class);
        i.putExtra(EXTRA_FOLDER, folder);
        if (edition != null) i.putExtra(EXTRA_EDITION, edition);
        if (dump != null) i.putExtra(EXTRA_DUMP, dump);
        ctx.startForegroundService(i);
    }

    // Asks phone_recomp.py to stop (it stops its tools and keeps what is finished for the next run).
    static void cancel() {
        cancelAsked = true;
        File w = workDir;
        try {
            if (w != null) {
                w.mkdirs();
                new File(w, "cancel").createNewFile();
            }
        } catch (Exception e) {
            // the signal below is enough
        }
        Process p = process;
        if (p != null) p.destroy();  // SIGTERM: phone_recomp.py stops its tools and says "cancelled"
    }

    PowerManager.WakeLock wake;
    boolean es;

    String t(String spanish, String english) { return es ? spanish : english; }

    @Override
    public IBinder onBind(Intent intent) { return null; }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        es = Locale.getDefault().getLanguage().equals("es");
        channel();
        // FOREGROUND_SERVICE_TYPE_DATA_SYNC (1): as a number, for any android.jar the APK is built with
        startForeground(NOTE_ID, note(t("Preparando la recompilaci\u00f3n", "Preparing the recompilation"), "", 0, 0, true), 1);
        if (state.running || intent == null) return START_NOT_STICKY;
        final String folder = intent.getStringExtra(EXTRA_FOLDER);
        final String edition = intent.getStringExtra(EXTRA_EDITION);
        final String dump = intent.getStringExtra(EXTRA_DUMP);
        State s = new State();
        s.running = true;
        s.startedMs = System.currentTimeMillis();
        state = s;
        cancelAsked = false;
        workDir = new File(getFilesDir(), "recomp");
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "tsukire:recomp");
        wake.acquire(7L * 3600 * 1000);
        new Thread(new Runnable() { public void run() { work(folder, edition, dump); } }, "recomp").start();
        return START_NOT_STICKY;
    }

    // Android 15+: the 6 hours of a dataSync service are over. Stopped as a cancel (resumed by the next run).
    public void onTimeout(int startId, int fgsType) {
        state.line(t("Android detuvo la recompilaci\u00f3n por el l\u00edmite de tiempo de un servicio.", "Android stopped the recompilation, a service's time limit."));  // AP_ANDROID_TEXTS
        cancel();
    }

    @Override
    public void onDestroy() {
        if (wake != null && wake.isHeld()) wake.release();
        super.onDestroy();
    }

    // How many files clang compiles at a time: the CPUs, but not more than the memory allows (~1.5 GB each,
    // keeping 2 GB for the system). phone_recomp.py compiles again, one at a time, any file Android stops.
    int jobs() {
        int cpus = Math.max(1, Runtime.getRuntime().availableProcessors());
        ActivityManager.MemoryInfo mi = new ActivityManager.MemoryInfo();
        ((ActivityManager) getSystemService(ACTIVITY_SERVICE)).getMemoryInfo(mi);
        long gb = mi.totalMem >> 20;   // MB
        int byMem = (int) Math.max(1, (gb - 2048) / 1536);
        return Math.max(1, Math.min(cpus, byMem));
    }

    void work(String folder, String edition, String dump) {
        final State s = state;
        File logFile = new File(folder, "recomp_phone.log");
        s.log = logFile.getPath();
        OutputStream log = null;
        try {
            log = new FileOutputStream(logFile);
            final OutputStream lg = log;
            RecompKit kit = new RecompKit(this);
            // 0. the kit's files (only the first time, or after an update of the app)
            s.step = 0;
            s.stepText = t("Preparando el kit de recompilaci\u00f3n", "Preparing the recompilation kit");
            update();
            kit.unpack(new RecompKit.Progress() { public void unpacking(String part, int files, int total) {
                s.done = files;
                s.total = total;
                s.unit = part;
                update();
            } });
            kit.links();
            if (cancelAsked) throw new InterruptedException();

            List<String> cmd = new ArrayList<>();
            String py = kit.exe("python").getPath();
            cmd.add(py);
            cmd.add(new File(kit.scripts(), "android/recomp/phone_recomp.py").getPath());
            add(cmd, "--root", folder);
            add(cmd, "--scripts", kit.scripts().getPath());
            add(cmd, "--pack", kit.part("pack").getPath());
            add(cmd, "--work", workDir.getPath());
            add(cmd, "--llvm", kit.exe("llvm").getPath());
            add(cmd, "--ld-path", kit.bin("ld.lld").getPath());
            add(cmd, "--resource-dir", kit.clangResourceDir().getPath());
            add(cmd, "--python", py);
            add(cmd, "--jobs", Integer.toString(jobs()));
            File hudLib = kit.exe("hud");   // libtsuki_hud.so: the HUD icons made on the phone (android/recomp/hud_ops.c)
            if (hudLib.isFile()) add(cmd, "--hud-lib", hudLib.getPath());
            if (edition != null) add(cmd, "--edition", edition);
            if (dump != null) add(cmd, "--dump", dump);
            for (String ed : new String[] {"global", "japan"}) {   // AP_ANDROID_UPDATE_PICK: the .nsp chosen in RecompRun
                String u = getSharedPreferences("launcher", MODE_PRIVATE).getString("update_" + ed, null);
                if (u != null) add(cmd, "--update", ed + "=" + u);
            }
            cmd.add("--harness");   // the last option: it takes the rest
            cmd.add(kit.exe("harness").getPath());
            ProcessBuilder pb = new ProcessBuilder(cmd);
            kit.environment(pb.environment());
            pb.directory(getFilesDir());
            pb.redirectErrorStream(true);
            Process p = pb.start();
            process = p;
            p.getOutputStream().close();
            if (cancelAsked) p.destroy();
            try (BufferedReader r = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
                for (String l; (l = r.readLine()) != null; ) {
                    if (!l.startsWith("@@ PROGRESS ")) lg.write((l + "\n").getBytes(StandardCharsets.UTF_8));   // progress: on screen only
                    parse(s, l);
                }
            }
            int code = p.waitFor();
            process = null;
            if (s.result.isEmpty()) {
                s.result = cancelAsked ? "cancelled" : "fail";
                s.message = cancelAsked ? "" : t("el proceso termin\u00f3 sin resultado, c\u00f3digo ", "the process ended without a result, code ") + code;
            }
        } catch (InterruptedException e) {
            s.result = "cancelled";
        } catch (Throwable e) {
            s.result = "fail";
            s.message = e.toString();
            s.line(e.toString());
        } finally {
            process = null;
            if (log != null) {
                try {
                    log.close();
                } catch (Exception e) {
                    // nothing else to do
                }
            }
        }
        s.endedMs = System.currentTimeMillis();
        if (s.result.equals("ok") && !s.edition.isEmpty())
            getSharedPreferences("launcher", MODE_PRIVATE).edit().putString("edition", s.edition).apply();
        if (s.result.equals("ok") && !s.message.isEmpty()) {
            try {
                writeStamp(this, new File(s.message));
            } catch (Exception e) {
                s.line(t("No se pudo anotar la versi\u00f3n. ", "Could not note the version. ") + e);
            }
        }
        s.running = false;
        finish();
    }

    // ---- which version of the port the game's library was recompiled with ------------------------------------------
    // <lib>.version, next to lib<game>.so: the ids of the kit's "pack" (the runtime and libraries) and "scripts" (the
    // recompiler, the recipe, the runtime headers) parts it was made with, and the library's size and date. Another APK
    // with other parts means the library is from an older version of the port; a library that changed since (copied
    // from the PC) is not judged.

    static File stampFile(File lib) { return new File(lib.getPath() + ".version"); }

    static String kitIds(Context ctx) throws Exception {
        RecompKit kit = new RecompKit(ctx);
        return "pack=" + kit.partInfo("pack").getString("id") + " scripts=" + kit.partInfo("scripts").getString("id");
    }

    static String libId(File lib) { return lib.length() + ":" + lib.lastModified(); }

    static void writeStamp(Context ctx, File lib) throws Exception {
        RecompKit.writeText(stampFile(lib), kitIds(ctx) + " lib=" + libId(lib) + "\n");
    }

    // True when the library was recompiled on the phone with another version of the port than this APK's.
    static boolean outdated(Context ctx, File lib) {
        try {
            if (!RecompKit.inApk(ctx) || !lib.isFile() || !stampFile(lib).isFile()) return false;
            String st = RecompKit.readText(stampFile(lib)).trim();
            int at = st.lastIndexOf(" lib=");
            if (at < 0 || !st.substring(at + 5).equals(libId(lib))) return false;   // the library changed since: not ours
            return !st.substring(0, at).equals(kitIds(ctx));
        } catch (Exception e) {
            return false;
        }
    }

    static void add(List<String> cmd, String k, String v) {
        cmd.add(k);
        cmd.add(v);
    }

    // The "@@ " lines of phone_recomp.py; the rest is shown as it comes.
    void parse(State s, String l) {
        if (!l.startsWith("@@ ")) {
            s.line(l);
            return;
        }
        String[] w = l.substring(3).split(" ", 2);
        String rest = w.length > 1 ? w[1] : "";
        switch (w[0]) {
            case "STEP": {
                String[] a = rest.split(" ", 4);   // n total name text
                try {
                    s.step = Integer.parseInt(a[0]);
                    s.steps = Integer.parseInt(a[1]);
                } catch (NumberFormatException e) {
                    // keep the old numbers
                }
                s.stepText = stepText(a.length > 2 ? a[2] : "", a.length > 3 ? a[3] : "");
                s.done = s.total = 0;
                s.unit = "";
                s.line("== " + s.step + "/" + s.steps + " " + s.stepText);
                update();
                break;
            }
            case "PROGRESS": {
                String[] a = rest.split(" ", 3);
                try {
                    s.done = Long.parseLong(a[0]);
                    s.total = Long.parseLong(a[1]);
                } catch (NumberFormatException e) {
                    // keep the old numbers
                }
                s.unit = a.length > 2 ? a[2] : "";
                update();
                break;
            }
            case "WARN":
                synchronized (s) { s.warnings.add(rest); }
                s.line("! " + rest);
                break;
            case "CHOOSE":
                s.choose = rest.split(" ");
                break;
            case "RESULT": {
                String[] a = rest.split(" ", 2);
                s.result = a[0];
                String more = a.length > 1 ? a[1] : "";
                if (s.result.equals("ok")) {
                    for (String kv : more.split(" ")) {
                        if (kv.startsWith("edition=")) s.edition = kv.substring(8);
                        if (kv.startsWith("lib=")) s.message = kv.substring(4);
                    }
                } else {
                    s.message = more;
                }
                s.line(l.substring(3));
                break;
            }
            default:
                s.line(l);
                break;
        }
    }

    String stepText(String name, String english) {
        if (!es) return english.isEmpty() ? name : Character.toUpperCase(english.charAt(0)) + english.substring(1);
        switch (name) {
            case "dump": return "Buscando el dump y su edici\u00f3n";
            case "prepare": return "Leyendo el dump, la tabla del RomFS, exefs y shaders";
            case "verify": return "Comprobando main";
            case "updates": return "Actualizaciones/parches y mods";  // AP_ANDROID_UPDATE_PICK
            case "analysis": return "Analizando main y sdk";
            case "recompile": return "Recompilando main y sdk";
            case "fonts": return "Fuente y barras laterales";
            case "hud": return "Iconos del HUD por dispositivo";
            case "shaders": return "Traduciendo los shaders";
            case "build": return "Compilando y enlazando el juego";
            default: return english;
        }
    }

    // ---- notification --------------------------------------------------------------------------------------------

    long lastNote;

    void update() {
        long now = System.currentTimeMillis();
        if (now - lastNote < 1000) return;   // at most once a second
        lastNote = now;
        State s = state;
        String title = t("Recompilando, paso ", "Recompiling, step ") + s.step + t(" de ", " of ") + s.steps;  // AP_ANDROID_TEXTS
        String text = s.stepText + (s.total > 0 ? String.format(Locale.ROOT, t(", %d de %d", ", %d of %d"), s.done, s.total) : "");
        nm().notify(NOTE_ID, note(title, text, (int) Math.min(s.done, Integer.MAX_VALUE), (int) Math.min(s.total, Integer.MAX_VALUE), true));
    }

    void finish() {
        State s = state;
        String title, text;
        if (s.result.equals("ok")) {
            title = t("Recompilaci\u00f3n terminada", "Recompilation finished");
            text = t("Ya puedes jugar desde el inicio.", "You can play from the home screen.");
        } else if (s.result.equals("cancelled")) {
            title = t("Recompilaci\u00f3n detenida", "Recompilation stopped");
            text = t("La pr\u00f3xima sigue desde donde qued\u00f3.", "The next one goes on from where it stopped.");
        } else {
            title = t("La recompilaci\u00f3n fall\u00f3", "The recompilation failed");
            text = s.message;
        }
        stopForeground(2);   // STOP_FOREGROUND_DETACH: the last notification stays
        nm().notify(NOTE_ID, note(title, text, 0, 0, false));
        if (wake != null && wake.isHeld()) wake.release();
        stopSelf();
    }

    NotificationManager nm() { return (NotificationManager) getSystemService(NOTIFICATION_SERVICE); }

    void channel() {
        NotificationChannel c = new NotificationChannel(CHANNEL, t("Recompilaci\u00f3n", "Recompilation"), NotificationManager.IMPORTANCE_LOW);
        nm().createNotificationChannel(c);
    }

    Notification note(String title, String text, int done, int total, boolean ongoing) {
        Intent open = new Intent(this, RecompRun.class);
        open.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b = new Notification.Builder(this, CHANNEL)
            .setSmallIcon(ongoing ? android.R.drawable.stat_notify_sync : android.R.drawable.stat_sys_download_done)
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(pi)
            .setOngoing(ongoing)
            .setOnlyAlertOnce(true)
            .setAutoCancel(!ongoing);
        if (ongoing) b.setProgress(total, done, total <= 0);
        return b.build();
    }
}
