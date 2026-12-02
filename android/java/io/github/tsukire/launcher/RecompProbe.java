// The recompilation check: proves, step by step, that this phone can run every tool the recompilation needs, and
// measures them. Nothing of the game is used: only the kit inside the APK (RecompKit.java) and the probe files of
// android/recomp/probe. Opened from the home screen ("Comprobar recompilacion en el telefono") when the APK has the
// kit (tools/android/build_apk.ps1 -Kit).
//   1. unpack the kit's files from the APK (first time / when they changed)
//   2. tsuki_run: an executable of the APK's native library folder starts
//   3. Python: probe_python.py (interpreter, capstone, pycryptodome, lz4, the recompilation's scripts, two speeds)
//   4. clang: compiles probe_jni.cpp with the options of the game's recompiled code (tools/android/build_game.ps1)
//   5. lld: links it the way build_game.ps1 links the game (crt, libc++, libunwind, builtins), and once more through
//      clang's driver
//   6. the phone loads the library it just built (System.load) and runs it: exceptions, a thread, NEON, libc++
//   7. the shader harness translates a tiny shader made from nothing (probe_shader.py)
//   8. speed: compiles bench.cpp (bench_gen.py: code shaped like the recompiled code), to compare with a PC
// The report goes to <port folder>/recomp_probe.txt (or the app's own folder when no port folder was chosen) and can
// be copied. Texts in Spanish or English by the phone's language, as the home screen.
package io.github.tsukire.launcher;

import android.app.Activity;
import android.app.ActivityManager;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.File;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.List;
import java.util.Locale;

public class RecompProbe extends Activity {
    static native String probeResult();  // in libtsuki_probe_*.so, built on the phone from probe_jni.cpp

    boolean es, running;
    RecompKit kit;
    TextView info, logText;
    ScrollView logView;
    Button start, delete, copy, back;
    final StringBuilder report = new StringBuilder();
    final List<String> failed = new ArrayList<>();

    String t(String spanish, String english) { return es ? spanish : english; }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        es = Locale.getDefault().getLanguage().equals("es");
        kit = new RecompKit(this);
        buildViews();
        showInfo();
    }

    @Override
    public void onBackPressed() {
        if (running) return;  // the check finishes first (its tools are running)
        super.onBackPressed();
    }

    // ---- views ------------------------------------------------------------------------------------------------------

    void buildViews() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(Color.rgb(16, 20, 34));
        page.setPadding(dp(20), dp(28), dp(20), dp(16));
        TextView title = text(t("Comprobar recompilaci\u00f3n en el tel\u00e9fono", "Check recompiling on the phone"), 20, Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setPadding(0, 0, 0, dp(8));
        page.addView(title);
        info = text("", 13, Color.rgb(200, 206, 220));
        info.setPadding(0, 0, 0, dp(8));
        page.addView(info);
        start = button(t("Iniciar comprobaci\u00f3n", "Start check"), new View.OnClickListener() { public void onClick(View v) { begin(); } });
        delete = button("", new View.OnClickListener() { public void onClick(View v) { kit.delete(); showInfo(); } });
        copy = button(t("Copiar informe", "Copy report"), new View.OnClickListener() { public void onClick(View v) { copyReport(); } });
        back = button(t("Volver", "Back"), new View.OnClickListener() { public void onClick(View v) { finish(); } });
        copy.setEnabled(false);
        for (Button b : new Button[] {start, delete, copy, back}) page.addView(b);
        logView = new ScrollView(this);
        logText = text("", 12, Color.WHITE);
        logText.setTypeface(Typeface.MONOSPACE);
        logText.setTextIsSelectable(true);
        logView.addView(logText);
        page.addView(logView, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(page);
    }

    void showInfo() {
        StringBuilder s = new StringBuilder();
        try {
            JSONObject k = kit.kitInfo();
            s.append(t("Kit ", "Kit ")).append(k.optString("kit_version")).append(" (").append(k.optString("id")).append("): clang ")
             .append(k.optString("llvm")).append(", Python ").append(k.optString("python")).append("\n");
            long need = kit.bytesToUnpack();
            s.append(need == 0 ? t("Archivos del kit listos", "Kit files ready")
                               : t("Se desempacar\u00e1n ", "Will unpack ") + (need >> 20) + " MB")
             .append(t(" (libres: ", " (free: ")).append(RecompKit.freeBytes(getFilesDir()) >> 20).append(" MB)");
        } catch (Exception e) {
            s.append(t("El kit del APK no se puede leer: ", "The APK's kit cannot be read: ")).append(e);
            start.setEnabled(false);
        }
        info.setText(s.toString());
        long used = kit.installedBytes();
        delete.setText(t("Borrar archivos desempacados (", "Delete unpacked files (") + (used >> 20) + " MB)");
        delete.setEnabled(used > 0 && !running);
    }

    void line(final String text) {
        report.append(text).append('\n');
        runOnUiThread(new Runnable() { public void run() {
            logText.append(text + "\n");
            logView.post(new Runnable() { public void run() { logView.fullScroll(View.FOCUS_DOWN); } });
        } });
    }

    void ok(String step, String detail) { line("ok    " + step + (detail.isEmpty() ? "" : ": " + detail)); }

    void bad(String step, String detail) {
        failed.add(step);
        line((es ? "FALLA " : "FAIL  ") + step + ": " + detail);
    }

    // The end of a tool's output, indented, for a failed step.
    void output(RecompKit.Result r) {
        String o = r.output.trim();
        if (o.isEmpty()) return;
        String[] lines = o.split("\n");
        for (int i = Math.max(0, lines.length - 12); i < lines.length; i++) line("      | " + lines[i]);
    }

    // ---- the check --------------------------------------------------------------------------------------------------

    void begin() {
        if (running) return;
        running = true;
        report.setLength(0);
        failed.clear();
        logText.setText("");
        for (Button b : new Button[] {start, delete, copy, back}) b.setEnabled(false);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        new Thread(new Runnable() { public void run() {
            try {
                check();
            } catch (Throwable e) {
                bad(t("comprobaci\u00f3n", "check"), e.toString());
            }
            done(failed.isEmpty());
        } }).start();
    }

    void done(final boolean allOk) {
        line("");
        line(allOk ? t("RESULTADO: todo funciona en este tel\u00e9fono.", "RESULT: everything works on this phone.")
                   : t("RESULTADO: fall\u00f3 ", "RESULT: failed ") + failed.size() + ": " + failed);
        String where = saveReport();
        line(where);
        runOnUiThread(new Runnable() { public void run() {
            running = false;
            for (Button b : new Button[] {start, copy, back}) b.setEnabled(true);
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            showInfo();
        } });
    }

    void check() throws Exception {
        SimpleDateFormat df = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.ROOT);
        JSONObject k = kit.kitInfo();
        line(t("Comprobaci\u00f3n de recompilaci\u00f3n en el tel\u00e9fono", "Recompilation check on the phone") + " - " + df.format(new Date()));
        line("app " + appVersion() + ", kit " + k.optString("kit_version") + " (" + k.optString("id") + "), clang "
             + k.optString("llvm") + ", Python " + k.optString("python") + ", NDK " + k.optString("ndk"));
        ActivityManager.MemoryInfo mi = new ActivityManager.MemoryInfo();
        ((ActivityManager) getSystemService(Context.ACTIVITY_SERVICE)).getMemoryInfo(mi);
        line(String.format(Locale.ROOT, "Android %s (API %d), %s, %d CPUs, RAM %d MB (%d MB available), %s",
                Build.VERSION.RELEASE, Build.VERSION.SDK_INT, Arrays.toString(Build.SUPPORTED_ABIS),
                Runtime.getRuntime().availableProcessors(), mi.totalMem >> 20, mi.availMem >> 20, Build.MANUFACTURER + " " + Build.MODEL));
        line("");

        // 1. unpack
        long t0 = System.currentTimeMillis();
        try {
            int n = kit.unpack(new RecompKit.Progress() {
                long last;
                public void unpacking(final String part, final int files, final int total) {
                    long now = System.currentTimeMillis();
                    if (now - last < 500 && files != total) return;
                    last = now;
                    runOnUiThread(new Runnable() { public void run() {
                        info.setText(t("Desempacando ", "Unpacking ") + part + ": " + files + " / " + total);
                    } });
                }
            });
            ok(t("desempacar kit", "unpack kit"), n == 0 ? t("ya estaba", "already there")
               : String.format(Locale.ROOT, "%d %s, %.1f s, %d MB", n, t("archivos", "files"),
                               (System.currentTimeMillis() - t0) / 1000.0, kit.installedBytes() >> 20));
        } catch (Exception e) {
            bad(t("desempacar kit", "unpack kit"), e.toString());
            return;  // nothing else can run
        }
        File work = kit.work();
        RecompKit.deleteTree(work);
        work.mkdirs();
        File probe = kit.part("probe");

        // 2. an executable of the native library folder starts
        RecompKit.Result r = kit.run(Arrays.asList(kit.exe("run").getPath(), "--version"), work, new File(work, "run.txt"), 30, null);
        if (r.ok()) ok("tsuki_run", r.output.trim());
        else {
            bad("tsuki_run", r.status + " " + r.error);
            output(r);
            return;  // every other tool starts through it
        }

        // 3. Python
        r = kit.run(Arrays.asList(kit.exe("python").getPath(), new File(probe, "probe_python.py").getPath(),
                                  "--scripts", kit.scripts().getPath()), work, new File(work, "python.txt"), 600, null);
        if (r.ok()) {
            ok("Python", r.measures());
            for (String l : r.output.trim().split("\n"))
                if (l.startsWith("ok   speed") || l.startsWith("ok   python") || l.startsWith("ok   capstone")
                    || l.startsWith("ok   pycryptodome") || l.startsWith("ok   lz4")) line("      " + l.substring(5));
        } else {
            bad("Python", r.status + " " + r.exit + " " + r.error);
            output(r);
        }

        // 4. clang: compile with the options of the recompiled code
        List<String> v = kit.llvm("clang");
        v.add("--version");
        r = kit.run(v, work, new File(work, "clang_version.txt"), 60, null);
        if (r.ok()) ok("clang --version", r.output.trim().split("\n")[0]);
        else {
            bad("clang --version", r.status + " " + r.exit + " " + r.error);
            output(r);
            return;
        }
        File obj = new File(work, "probe.o");
        List<String> cc = compileCommand(new File(probe, "probe_jni.cpp"), obj);
        r = kit.run(cc, work, new File(work, "compile.txt"), 300, null);
        if (r.ok() && obj.isFile()) ok(t("clang compila probe_jni.cpp", "clang compiles probe_jni.cpp"), r.measures());
        else {
            bad(t("clang compila probe_jni.cpp", "clang compiles probe_jni.cpp"), r.status + " " + r.exit + " " + r.error);
            output(r);
            return;
        }

        // 5. lld: the way build_game.ps1 links the game (directly), then through clang's driver
        String stamp = Long.toString(System.currentTimeMillis());
        File lib = new File(work, "libtsuki_probe_" + stamp + ".so");
        r = kit.run(linkCommand(obj, lib), work, new File(work, "link.txt"), 300, null);
        boolean linked = r.ok() && lib.isFile();
        if (linked) ok(t("lld enlaza la librer\u00eda", "lld links the library"), r.measures() + ", " + (lib.length() >> 10) + " KB");
        else {
            bad(t("lld enlaza la librer\u00eda", "lld links the library"), r.status + " " + r.exit + " " + r.error);
            output(r);
        }
        File lib2 = new File(work, "libtsuki_probe_driver_" + stamp + ".so");
        r = kit.run(driverLinkCommand(obj, lib2), work, new File(work, "link_driver.txt"), 300, null);
        if (r.ok() && lib2.isFile()) ok(t("clang enlaza con ld.lld (driver)", "clang links through ld.lld (driver)"), r.measures());
        else {
            bad(t("clang enlaza con ld.lld (driver)", "clang links through ld.lld (driver)"), r.status + " " + r.exit + " " + r.error);
            output(r);
        }

        // 6. the phone loads and runs what it built
        File toLoad = linked ? lib : (lib2.isFile() ? lib2 : null);
        if (toLoad != null) {
            try {
                System.load(toLoad.getPath());
                String got = probeResult();
                boolean good = got.contains("unwind ok") && got.contains("thread: 1000") && got.contains("neon: 42");
                if (good) ok(t("cargar y ejecutar la librer\u00eda", "load and run the library"), got);
                else bad(t("cargar y ejecutar la librer\u00eda", "load and run the library"), got);
            } catch (Throwable e) {
                bad(t("cargar y ejecutar la librer\u00eda", "load and run the library"), e.toString());
            }
        }

        // 7. the shader harness
        File sh = new File(work, "shader");
        r = kit.run(Arrays.asList(kit.exe("python").getPath(), new File(probe, "probe_shader.py").getPath(), sh.getPath()),
                    work, new File(work, "shader_make.txt"), 120, null);
        if (!r.ok()) {
            bad(t("crear shader de prueba", "make probe shader"), r.status + " " + r.exit);
            output(r);
        } else {
            r = kit.run(Arrays.asList(kit.exe("harness").getPath(), new File(sh, "code.bin").getPath(),
                                      new File(sh, "ctrl.bin").getPath(), "-o", new File(sh, "out.spv").getPath()),
                        work, new File(work, "harness.txt"), 300, null);
            String first = r.output.trim().isEmpty() ? "" : r.output.trim().split("\n")[0];
            if (r.status.equals("exited") && (r.exit == 0 || r.exit == 1)) {
                // 0: SPIR-V written; 1: the translator ran but gave no SPIR-V for this tiny shader (still: .NET runs)
                ok(t("traductor de shaders", "shader translator"), first + " (" + r.measures() + ")"
                   + (r.exit == 0 ? "" : t(" [sin SPIR-V para el shader de prueba]", " [no SPIR-V for the probe shader]")));
                // the kit's build ran the same shader through the same harness on a PC: same stage, status and size?
                String host = kit.kitInfo().optString("harness_host_check");
                if (!host.isEmpty())
                    line("      " + (words(host, 4).equals(words(first, 4)) ? t("igual que en el PC del kit", "same as on the kit's PC")
                                                                            : t("en el PC del kit: ", "on the kit's PC: ") + host));
            } else {
                bad(t("traductor de shaders", "shader translator"), r.status + " " + r.exit + " " + r.error);
                output(r);
            }
        }

        // 8. speed: code shaped like the recompiled code
        File bench = new File(work, "bench.cpp");
        r = kit.run(Arrays.asList(kit.exe("python").getPath(), new File(probe, "bench_gen.py").getPath(), "-o", bench.getPath()),
                    work, new File(work, "bench_gen.txt"), 120, null);
        if (r.ok()) {
            File bo = new File(work, "bench.o");
            r = kit.run(compileCommand(bench, bo), work, new File(work, "bench.txt"), 900, null);
            if (r.ok()) ok(t("velocidad: compilar bench.cpp (200 funciones)", "speed: compile bench.cpp (200 functions)"),
                           r.measures() + String.format(Locale.ROOT, ", %d KB", bench.length() >> 10));
            else {
                bad(t("velocidad: compilar bench.cpp", "speed: compile bench.cpp"), r.status + " " + r.exit + " " + r.error);
                output(r);
            }
        } else {
            bad("bench_gen.py", r.status + " " + r.exit);
            output(r);
        }
    }

    // clang -c with the options tools/android/build_game.ps1 gives the recompiled code (keep them together).
    List<String> compileCommand(File src, File out) throws Exception {
        List<String> a = kit.llvm("clang");
        a.addAll(Arrays.asList("--driver-mode=g++", "-fintegrated-cc1",
            "-resource-dir", kit.clangResourceDir().getPath(), "--target=aarch64-linux-android30",
            "--sysroot=" + kit.sysroot().getPath(), "-std=gnu++20", "-O2", "-DNDEBUG", "-DANDROID", "-fPIC",
            "-fvisibility=hidden", "-fno-semantic-interposition", "-march=armv8.2-a+crypto", "-fdata-sections",
            "-ffunction-sections", "-funwind-tables", "-fstack-protector-strong", "-Wno-unused-label", "-Wno-unused-value",
            "-Wno-parentheses-equality", "-Wno-unused-variable", "-Wno-unused-but-set-variable",
            "-Wno-constant-logical-operand", "-Wno-unused-function",
            "-I" + new File(kit.scripts(), "framework/runtime/include").getPath(),
            "-c", src.getPath(), "-o", out.getPath()));
        return a;
    }

    String[] linkInputs(File obj) {
        File api = new File(kit.sysroot(), "usr/lib/aarch64-linux-android/30");
        File arch = new File(kit.sysroot(), "usr/lib/aarch64-linux-android");
        File rt = new File(kit.part("pack"), "clangrt");
        String builtins = new File(rt, "libclang_rt.builtins-aarch64-android.a").getPath();
        return new String[] {"-L" + api.getPath(), "-L" + arch.getPath(), new File(api, "crtbegin_so.o").getPath(), obj.getPath(),
            new File(arch, "libc++_static.a").getPath(), new File(arch, "libc++abi.a").getPath(),
            new File(rt, "libunwind.a").getPath(), builtins, "-llog", "-ldl", "-lm", "-lc", builtins,
            new File(api, "crtend_so.o").getPath()};
    }

    // ld.lld called directly with what clang's driver passes it for Android + build_game.ps1's own options.
    List<String> linkCommand(File obj, File out) {
        List<String> a = kit.llvm("ld.lld");
        a.addAll(Arrays.asList("--sysroot=" + kit.sysroot().getPath(),
            "-EL", "--fix-cortex-a53-843419", "-z", "now", "-z", "relro", "-z", "max-page-size=16384", "-z", "noexecstack",
            "--use-android-relr-tags", "--pack-dyn-relocs=relr", "--hash-style=gnu", "--eh-frame-hdr", "-m", "aarch64linux",
            "-shared", "-soname", out.getName(), "--build-id=sha1", "--no-undefined", "--strip-all",
            "--exclude-libs", "libunwind.a", "-o", out.getPath()));
        a.addAll(Arrays.asList(linkInputs(obj)));
        return a;
    }

    // The same link through clang's driver, which starts ld.lld itself (a link of <kit>/bin to the llvm executable).
    List<String> driverLinkCommand(File obj, File out) {
        List<String> a = kit.llvm("clang");
        a.addAll(Arrays.asList("--driver-mode=g++", "--target=aarch64-linux-android30", "--sysroot=" + kit.sysroot().getPath(),
            "--ld-path=" + kit.bin("ld.lld").getPath(), "-nostdlib", "-shared", "-Wl,-soname," + out.getName(),
            "-Wl,--build-id=sha1", "-Wl,-z,max-page-size=16384", "-Wl,-z,noexecstack", "-Wl,-z,relro", "-Wl,-z,now",
            "-Wl,--no-undefined", "-Wl,--strip-all", "-Wl,--exclude-libs,libunwind.a", "-o", out.getPath()));
        a.addAll(Arrays.asList(linkInputs(obj)));
        return a;
    }

    // The first n words of a line ("compute ok 1234 bytes" of the harness's "compute ok 1234 bytes 3.1 ms -> out.spv").
    static String words(String line, int n) {
        String[] w = line.trim().split("\\s+");
        return String.join(" ", Arrays.copyOf(w, Math.min(n, w.length)));
    }

    // ---- report -----------------------------------------------------------------------------------------------------

    String appVersion() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "?";
        }
    }

    // <port folder>/recomp_probe.txt when a port folder was chosen and can be written, else the app's own folder.
    String saveReport() {
        List<File> places = new ArrayList<>();
        SharedPreferences p = getSharedPreferences("launcher", MODE_PRIVATE);
        String folder = p.getString("folder", null);
        if (folder != null) places.add(new File(folder, "recomp_probe.txt"));
        File own = getExternalFilesDir(null);
        if (own != null) places.add(new File(own, "recomp_probe.txt"));
        for (File f : places) {
            try {
                RecompKit.writeText(f, report.toString());
                return t("Informe: ", "Report: ") + f.getPath();
            } catch (Exception e) {
                // next place
            }
        }
        return t("No se pudo guardar el informe (usa \"Copiar informe\").", "The report could not be saved (use \"Copy report\").");
    }

    void copyReport() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        cm.setPrimaryClip(ClipData.newPlainText("recomp_probe.txt", report.toString()));
        copy.setText(t("Informe copiado", "Report copied"));
    }

    // ---- small view helpers (as Home) -------------------------------------------------------------------------------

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
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, dp(6));
        b.setLayoutParams(lp);
        b.setGravity(Gravity.CENTER);
        return b;
    }
}
