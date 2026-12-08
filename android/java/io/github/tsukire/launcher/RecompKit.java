// The recompilation kit inside the APK: the tools the phone runs to recompile the game by itself (see
// tools/dev/android_kit/build_kit.sh and tools/android/build_apk.ps1 -Kit). Nothing of the game is in it.
//
// Android only lets an app execute files of its own native library folder, so the executables come in the APK as
// lib/arm64-v8a/libtsuki_<tool>.so (installed by Android next to libtsuki_boot.so): tsuki_run (android/recomp/tsuki_run.c,
// which starts the others and measures them), llvm (clang and lld in one executable: `llvm clang ...`,
// `llvm ld.lld ...`), python and harness. Everything else they read is in the APK
// as assets/kit/<part>/..., unpacked here to <files>/kit/<part> the first time it is needed and again only when that
// part changes (assets/kit/manifest.json gives an id per part):
//   tools    Python's home (stdlib, capstone, pycryptodome, lz4) and clang's resource headers   (the kit, build_kit.sh)
//   pack     the Android pack: runtime, libraries, sysroot (without debug information)          (_prepare/android-pack)
//   scripts  the recompilation's scripts and the runtime headers, from the repo the APK was built from
// (AP_ANDROID_HOME_TIDY: no "probe" part any more; the recompilation check was removed.)
// The unpacked files can be deleted at any time (delete()): they come back from the APK when needed.
package io.github.tsukire.launcher;

import android.content.Context;
import android.os.StatFs;
import android.system.Os;
import android.system.OsConstants;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.List;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

final class RecompKit {
    static final String[] TOOLS = {"run", "llvm", "python", "harness"};
    static final String[] PARTS = {"tools", "pack", "scripts"};  // AP_ANDROID_HOME_TIDY: no "probe"

    final Context ctx;
    final File libDir, root;
    JSONObject manifest;

    RecompKit(Context ctx) {
        this.ctx = ctx;
        libDir = new File(ctx.getApplicationInfo().nativeLibraryDir);
        root = new File(ctx.getFilesDir(), "kit");
    }

    // ---- what is in the APK ------------------------------------------------------------------------------------------

    // The APK was built with -Kit: the executables are installed and the assets are there.
    static boolean inApk(Context ctx) {
        File lib = new File(ctx.getApplicationInfo().nativeLibraryDir);
        for (String t : TOOLS)
            if (!new File(lib, "libtsuki_" + t + ".so").isFile()) return false;
        try {
            ctx.getAssets().open("kit/manifest.json").close();
            return true;
        } catch (IOException e) {
            return false;
        }
    }

    File exe(String tool) { return new File(libDir, "libtsuki_" + tool + ".so"); }

    // The start of a command line for clang or ld.lld: the llvm executable and the tool's name (LLVM's multicall
    // driver picks the tool from it; lld also takes its flavor from "ld.lld").
    List<String> llvm(String tool) {
        List<String> a = new ArrayList<>();
        a.add(exe("llvm").getPath());
        a.add(tool);
        return a;
    }
    File part(String name) { return new File(root, name); }
    File work() { return new File(root, "work"); }

    JSONObject manifest() throws Exception {
        if (manifest == null) {
            try (InputStream in = ctx.getAssets().open("kit/manifest.json")) {
                manifest = new JSONObject(readAll(in));
            }
        }
        return manifest;
    }

    JSONObject kitInfo() throws Exception { return manifest().getJSONObject("kit"); }

    // {name, id, files, bytes} of a part
    JSONObject partInfo(String name) throws Exception {
        JSONArray parts = manifest().getJSONArray("parts");
        for (int i = 0; i < parts.length(); i++)
            if (parts.getJSONObject(i).getString("name").equals(name)) return parts.getJSONObject(i);
        throw new IOException("the kit's manifest has no part " + name);
    }

    File pythonHome() { return new File(part("tools"), "python"); }
    File clangResourceDir() throws Exception {
        return new File(part("tools"), "clang/lib/clang/" + kitInfo().getString("clang_major"));
    }
    File sysroot() { return new File(part("pack"), "sysroot"); }
    File scripts() { return part("scripts"); }

    // ---- unpacking ----------------------------------------------------------------------------------------------------

    interface Progress {
        void unpacking(String part, int files, int total);
    }

    static File idFile(File dir) { return new File(dir, ".part_id"); }

    boolean upToDate(String name) throws Exception {
        File id = idFile(part(name));
        return id.isFile() && readText(id).trim().equals(partInfo(name).getString("id"));
    }

    // Bytes the parts that are not unpacked yet (or are outdated) need.
    long bytesToUnpack() throws Exception {
        long n = 0;
        for (String p : PARTS)
            if (!upToDate(p)) n += partInfo(p).getLong("bytes");
        return n;
    }

    static long freeBytes(File dir) {
        dir.mkdirs();
        StatFs s = new StatFs(dir.getPath());
        return s.getAvailableBytes();
    }

    // Unpacks every part that is missing or changed; returns how many files were written. Each part goes to
    // <name>.tmp first and takes the place of the old one only when complete, so an interrupted unpack is redone.
    int unpack(Progress progress) throws Exception {
        long need = bytesToUnpack();
        if (need == 0) return 0;
        long free = freeBytes(ctx.getFilesDir());
        if (free < need + (64L << 20))
            throw new IOException(String.format(java.util.Locale.ROOT, "not enough space for the recompilation kit, %d MB needed, %d MB free",  // AP_ANDROID_TEXTS
                                                (need + (64L << 20)) >> 20, free >> 20));
        int written = 0;
        root.mkdirs();
        try (ZipFile apk = new ZipFile(ctx.getApplicationInfo().sourceDir)) {
            for (String p : PARTS) {
                if (upToDate(p)) continue;
                JSONObject info = partInfo(p);
                String prefix = "assets/kit/" + p + "/";
                File tmp = new File(root, p + ".tmp"), dst = part(p);
                deleteTree(tmp);
                int total = info.getInt("files"), n = 0;
                byte[] buf = new byte[1 << 16];
                for (Enumeration<? extends ZipEntry> e = apk.entries(); e.hasMoreElements(); ) {
                    ZipEntry z = e.nextElement();
                    String name = z.getName();
                    if (!name.startsWith(prefix) || z.isDirectory()) continue;
                    String rel = name.substring(prefix.length());
                    if (rel.contains("..")) throw new IOException("bad entry in the APK: " + name);
                    File out = new File(tmp, rel);
                    out.getParentFile().mkdirs();
                    try (InputStream in = apk.getInputStream(z); OutputStream o = new FileOutputStream(out)) {
                        for (int k; (k = in.read(buf)) > 0; ) o.write(buf, 0, k);
                    }
                    n++;
                    if (progress != null && (n % 200 == 0 || n == total)) progress.unpacking(p, n, total);
                }
                if (n != total) throw new IOException("part " + p + ": " + n + " files in the APK, " + total + " expected");
                writeText(idFile(tmp), info.getString("id"));
                deleteTree(dst);
                if (!tmp.renameTo(dst)) throw new IOException("cannot rename " + tmp + " to " + dst);
                written += n;
            }
        }
        links();
        return written;
    }

    // <kit>/bin: the tools by their own names, as links to the executables (clang's driver starts the linker through
    // <kit>/bin/ld.lld; the llvm executable picks the tool from the name it is started with). A tool started through
    // a link is still the file of the native library folder, which Android lets the app run.
    void links() throws Exception {
        File bin = new File(root, "bin");
        bin.mkdirs();
        String[][] names = {{"ld.lld", "llvm"}, {"clang", "llvm"}, {"clang++", "llvm"}, {"python3", "python"}};
        for (String[] n : names) {
            File l = new File(bin, n[0]);
            String target = exe(n[1]).getPath();
            try {
                if (target.equals(Os.readlink(l.getPath()))) continue;
            } catch (Exception e) {
                // not a link yet
            }
            l.delete();
            Os.symlink(target, l.getPath());
        }
    }

    File bin(String name) { return new File(new File(root, "bin"), name); }

    long installedBytes() { return treeBytes(root); }

    void delete() { deleteTree(root); }

    // ---- running a tool ---------------------------------------------------------------------------------------------

    static final class Result {
        int exit = -1;
        String status = "";     // exited | signal | exec_failed | chdir_failed | not_started
        long wallMs, userMs, sysMs, maxRssKb;
        String error = "";      // tsuki_run's error text (exec_failed) or the Java exception
        String output = "";     // the end of what the tool printed
        File log;
        boolean ok() { return status.equals("exited") && exit == 0; }
        String measures() {
            return String.format(java.util.Locale.ROOT, "%.1f s, CPU %.1f s, %d MB", wallMs / 1000.0, (userMs + sysMs) / 1000.0, maxRssKb >> 10);
        }
    }

    // The environment every tool gets: Python's home, the libraries next to libpython, and the app's own folders.
    void environment(Map<String, String> env) {
        File home = pythonHome();
        env.put("PYTHONHOME", home.getPath());
        env.put("PYTHONNOUSERSITE", "1");
        env.put("PYTHONDONTWRITEBYTECODE", "1");
        env.put("PYTHONUTF8", "1");
        env.put("PYTHONUNBUFFERED", "1");
        env.put("LD_LIBRARY_PATH", new File(home, "lib").getPath());
        env.put("HOME", ctx.getFilesDir().getPath());
        env.put("TMPDIR", ctx.getCacheDir().getPath());
        env.put("DOTNET_SYSTEM_GLOBALIZATION_INVARIANT", "1");
    }

    // Runs `argv` (argv[0]: an executable of the kit, or a link of <kit>/bin) through tsuki_run, with its output in
    // `log` and a time limit. argv0: the name the tool sees as argv[0] (null: its own path).
    Result run(List<String> argv, File cwd, File log, int timeoutSeconds, String argv0) {
        Result r = new Result();
        r.log = log;
        File stats = new File(log.getPath() + ".stats");
        stats.delete();
        List<String> cmd = new ArrayList<>();
        cmd.add(exe("run").getPath());
        cmd.add("--stats");
        cmd.add(stats.getPath());
        cmd.add("--timeout");
        cmd.add(Integer.toString(timeoutSeconds));
        if (argv0 != null) {
            cmd.add("--argv0");
            cmd.add(argv0);
        }
        cmd.add("--");
        cmd.addAll(argv);
        try {
            log.getParentFile().mkdirs();
            ProcessBuilder pb = new ProcessBuilder(cmd);
            environment(pb.environment());
            if (cwd != null) pb.directory(cwd);
            pb.redirectErrorStream(true);
            pb.redirectOutput(log);
            Process p = pb.start();
            p.getOutputStream().close();
            r.exit = p.waitFor();
            parseStats(r, stats.isFile() ? readText(stats) : "");
        } catch (Exception e) {
            r.status = "not_started";
            r.error = e.toString();
        }
        r.output = tail(log, 4096);
        return r;
    }

    static void parseStats(Result r, String line) {
        if (line.isEmpty()) {
            if (r.status.isEmpty()) r.status = "no_stats";
            return;
        }
        for (String kv : line.trim().replace("tsuki_run: ", "").split(" (?=[a-z_]+=)")) {
            int eq = kv.indexOf('=');
            if (eq <= 0) continue;
            String k = kv.substring(0, eq), v = kv.substring(eq + 1);
            try {
                switch (k) {
                    case "status": r.status = v; break;
                    case "code": r.exit = Integer.parseInt(v); break;
                    case "wall_ms": r.wallMs = Long.parseLong(v); break;
                    case "user_ms": r.userMs = Long.parseLong(v); break;
                    case "sys_ms": r.sysMs = Long.parseLong(v); break;
                    case "maxrss_kb": r.maxRssKb = Long.parseLong(v); break;
                    case "error": r.error = v.replace("\"", ""); break;
                    case "signal": r.error = "signal " + v; break;
                    default: break;
                }
            } catch (NumberFormatException e) {
                // keep what was read
            }
        }
    }

    // ---- small file helpers ------------------------------------------------------------------------------------------

    static String readAll(InputStream in) throws IOException {
        StringBuilder sb = new StringBuilder();
        try (BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
            char[] b = new char[8192];
            for (int n; (n = r.read(b)) > 0; ) sb.append(b, 0, n);
        }
        return sb.toString();
    }

    static String readText(File f) throws IOException {
        try (InputStream in = new FileInputStream(f)) {
            return readAll(in);
        }
    }

    static void writeText(File f, String text) throws IOException {
        f.getParentFile().mkdirs();
        try (OutputStream o = new FileOutputStream(f)) {
            o.write(text.getBytes(StandardCharsets.UTF_8));
        }
    }

    // The end of a file (a tool's output), as text.
    static String tail(File f, int max) {
        try (RandomAccessFile r = new RandomAccessFile(f, "r")) {
            long len = r.length(), from = Math.max(0, len - max);
            byte[] b = new byte[(int) (len - from)];
            r.seek(from);
            r.readFully(b);
            return new String(b, StandardCharsets.UTF_8);
        } catch (Exception e) {
            return "";
        }
    }

    static void deleteTree(File f) {
        if (f == null || !f.exists()) return;
        if (isLink(f)) {  // delete the link, never what it points to
            f.delete();
            return;
        }
        File[] kids = f.listFiles();
        if (kids != null)
            for (File k : kids) deleteTree(k);
        f.delete();
    }

    static boolean isLink(File f) {
        try {
            return OsConstants.S_ISLNK(Os.lstat(f.getPath()).st_mode);
        } catch (Exception e) {
            return false;
        }
    }

    static long treeBytes(File f) {
        if (!f.exists() || isLink(f)) return 0;
        if (f.isFile()) return f.length();
        long n = 0;
        File[] kids = f.listFiles();
        if (kids != null)
            for (File k : kids) n += treeBytes(k);
        return n;
    }
}
