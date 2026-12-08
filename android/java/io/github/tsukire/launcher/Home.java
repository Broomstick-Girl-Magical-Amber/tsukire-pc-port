// (the same layout as the port on the PC: <folder>/data/<edition>, the .xci/.nsp in <folder>, mods in
// <folder>/mods/<edition>) and, if it is elsewhere, the dump, both with Android's own file picker (the Storage Access
// Framework); the launcher turns the choice into a plain path, checks the data and finds the dump, and Play starts the
// game on it. The game's own library (lib<game>.so: the runtime + the code recompiled from the player's dump, built on
// the PC) is not in the APK: it comes in the port folder (<data root>/android/lib<game>.so) and is copied here to the
// app's own files folder, from where libtsuki_boot.so (android/boot/boot.c, the library of the NativeActivity) loads
// it. One app for both editions: the one whose data is in the folder (a button switches if both are).
// The choice goes to <files>/data_root.txt, which android_main reads (platform_android.cpp). A dump outside the folder goes to NX_ROMFS_DUMP in <data root>/config.txt
// (romfs_direct.cpp). Needs "all files access" (MANAGE_EXTERNAL_STORAGE): the game reads the folder and the dump with
// plain paths, so only folders of the phone's storage or an SD card work (not Drive or other apps).
// Vulkan: the renderer needs 1.1; a phone that declares less gets a warning before Play (the player may still try), and
// when the game stopped at Vulkan (nvn_vk.cpp: "nvn/vk: ..." at the end of nx.log) the next start says why.
// Portrait (the manifest); the game itself is landscape. The interface is built in code (no layouts); texts in
// Spanish or English by the phone's language.
package io.github.tsukire.launcher;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.FeatureInfo;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

public class Home extends Activity {
    static final String STORAGE = "/storage/emulated/0";
    static final String EXTERNAL_DOCS = "com.android.externalstorage.documents";  // the phone's storage and SD cards
    static final String DOWNLOAD_DOCS = "com.android.providers.downloads.documents";
    static final int REQ_FOLDER = 1, REQ_DUMP = 2;
    static final String DUMP_LINE = "NX_ROMFS_DUMP=";
    static final String DUMP_NOTE = "# NX_ROMFS_DUMP: written by the Android launcher (the dump is not in the port folder)";
    // The renderer needs Vulkan 1.1 (without 1.3 it uses render pass objects): nvn_vk.cpp stops the game without it.
    static final int VULKAN_11 = (1 << 22) | (1 << 12);

    // The edition to play (japan | global): the one whose data is in the port folder; the player's choice if both are.
    String edition = "global";
    boolean installing;
    boolean vulkanConfirmed;   // the player chose "Try anyway" once in this session
    boolean es;

    TextView title, status;
    Button play, pickFolder, pickDump, access, log, cancel, switchEdition;
    Button send;  // AP_ANDROID_HOME_TIDY: shares nx.log (with "Show nx.log")
    Button recompRun;  // AP_ANDROID_PHONE_RECOMP: opens RecompRun (only with the recompilation kit in the APK)
    ScrollView statusView, logView;
    TextView logText;

    enum Mode { HOME, LOG }
    Mode mode = Mode.HOME;

    // ---- lifecycle --------------------------------------------------------------------------------------------------

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        es = Locale.getDefault().getLanguage().equals("es");
        edition = prefs().getString("edition", "global");
        buildViews();
        refresh();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (status != null && mode == Mode.HOME) {
            edition = prefs().getString("edition", edition);  // AP_ANDROID_EDITION_PICK: RecompService saves the edition it made
            refresh();  // back from the permission page or the file picker
        }
    }

    @Override
    public void onBackPressed() {
        if (mode != Mode.HOME) {
            setMode(Mode.HOME);
            refresh();
            return;
        }
        super.onBackPressed();
    }

    // AP_ANDROID_ROTATE (apply_android_rotate.py): the phone turned (the manifest's configChanges: no restart).
    @Override
    public void onConfigurationChanged(android.content.res.Configuration c) {
        super.onConfigurationChanged(c);
        AutoRotate.changed(this);
    }

    // ---- texts ------------------------------------------------------------------------------------------------------

    String t(String spanish, String english) { return es ? spanish : english; }

    String editionName() {
        return edition.equals("global") ? t("Edici\u00f3n global", "Global edition")
                                        : t("Edici\u00f3n japonesa", "Japanese edition");
    }

    // ---- paths ------------------------------------------------------------------------------------------------------

    String dataSub() { return edition.equals("global") ? "data/tsuki_global" : "data/tsuki"; }
    String modsSub() { return edition.equals("global") ? "mods/global" : "mods/japan"; }
    long programId() { return edition.equals("global") ? 0x010057A01E4D4000L : 0x01001DC01486A000L; }
    String libName() { return edition.equals("global") ? "libtsukihime_global.so" : "libtsukihime.so"; }
    File libSource(String f) { return new File(dataRoot(f), "android/" + libName()); }   // as copied from the PC
    File libInstalled() { return new File(new File(getFilesDir(), "game"), libName()); }  // where it can be loaded from
    String libStamp(File src) { return src.length() + ":" + src.lastModified(); }

    static boolean hasEdition(String f, String ed) {
        return new File(f, (ed.equals("global") ? "data/tsuki_global" : "data/tsuki") + "/romfs_source.bin").isFile();
    }

    SharedPreferences prefs() { return getSharedPreferences("launcher", MODE_PRIVATE); }
    String folder() { return prefs().getString("folder", null); }
    String chosenDump() { return prefs().getString("dump", null); }
    File dataRoot(String f) { return new File(f, dataSub()); }

    boolean hasAccess() { return Environment.isExternalStorageManager(); }

    // ---- romfs_source.bin (tools/internal/romfs_source.py; read the same way as romfs_direct.cpp) ----------------------

    static class Source {
        long programId, ncaOff, ncaSize;
        byte[] sig = new byte[0x100];  // the first 0x100 bytes of the NCA in the dump
        String hint = "";              // the name the dump had on the PC
    }

    static Source readSource(File f) {
        try (RandomAccessFile r = new RandomAccessFile(f, "r")) {
            byte[] head = new byte[340];
            r.readFully(head);
            if (!new String(head, 0, 7, StandardCharsets.US_ASCII).equals("NXRSRC1")) return null;
            ByteBuffer b = ByteBuffer.wrap(head).order(ByteOrder.LITTLE_ENDIAN);
            Source s = new Source();
            s.programId = b.getLong(16);
            s.ncaOff = b.getLong(24);
            s.ncaSize = b.getLong(32);
            System.arraycopy(head, 80, s.sig, 0, 0x100);
            int n = b.getInt(336);
            if (n > 0 && n < 4096) {
                byte[] name = new byte[n];
                r.readFully(name);
                s.hint = new String(name, StandardCharsets.UTF_8);
            }
            return s;
        } catch (Exception e) {
            return null;
        }
    }

    // AP_ANY_CONTAINER (apply_any_container.py): an .xci or an .nsp of the same game (the same program NCA, each at its
    // own offset): the offset of the table first, then the file table of the container, as romfs_direct.cpp.
    static boolean isTheDump(File p, Source s) {
        if (s == null || !p.isFile()) return false;
        try (RandomAccessFile r = new RandomAccessFile(p, "r")) {
            long size = r.length();
            if (ncaAt(r, size, s.ncaOff, s)) return true;
            List<long[]> files = entries(r, size, 0, "PFS0", 0x18, null);
            if (files == null) {
                files = new ArrayList<>();
                for (long base : new long[] {0, 0x1000}) {  // XCI; 0x1000: with the key area in front
                    byte[] hd = new byte[0x40];
                    if (base + 0x140 > size) continue;
                    r.seek(base + 0x100);
                    r.readFully(hd);
                    if (!new String(hd, 0, 4, StandardCharsets.US_ASCII).equals("HEAD")) continue;
                    List<String> names = new ArrayList<>();
                    List<long[]> parts = entries(r, size, base + le(hd, 0x30, 8), "HFS0", 0x40, names);
                    if (parts != null)
                        for (int pass = 0; pass < 2; pass++)  // secure first
                            for (int i = 0; i < parts.size(); i++)
                                if (names.get(i).equals("secure") == (pass == 0)) {
                                    List<long[]> sub = entries(r, size, parts.get(i)[0], "HFS0", 0x40, null);
                                    if (sub != null) files.addAll(sub);
                                }
                    break;
                }
            }
            for (long[] e : files)
                if (e[1] == s.ncaSize && ncaAt(r, size, e[0], s)) return true;
            return false;
        } catch (Exception e) {
            return false;
        }
    }

    static long le(byte[] b, int o, int n) {
        long v = 0;
        for (int i = n - 1; i >= 0; i--) v = (v << 8) | (b[o + i] & 0xff);
        return v;
    }

    static boolean ncaAt(RandomAccessFile r, long size, long off, Source s) throws Exception {
        if (off < 0 || s.ncaSize < 0x100 || off > size || s.ncaSize > size - off) return false;
        byte[] buf = new byte[0x100];
        r.seek(off);
        r.readFully(buf);
        return Arrays.equals(buf, s.sig);
    }

    // {offset in the file, size} of every entry of the PFS0 / HFS0 at `at` (names in `names` if given); null if none.
    static List<long[]> entries(RandomAccessFile r, long size, long at, String magic, int esize, List<String> names) throws Exception {
        if (at < 0 || at + 0x10 > size) return null;
        byte[] h = new byte[0x10];
        r.seek(at);
        r.readFully(h);
        if (!new String(h, 0, 4, StandardCharsets.US_ASCII).equals(magic)) return null;
        long count = le(h, 4, 4), strsize = le(h, 8, 4);
        if (count == 0 || count > 4096 || strsize > (1 << 20) || at + 0x10 + count * esize + strsize > size) return null;
        byte[] t = new byte[(int) (count * esize + strsize)];
        r.readFully(t);
        long data = at + 0x10 + t.length;
        int strs = (int) (count * esize);
        List<long[]> out = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            int e = i * esize;
            out.add(new long[] {data + le(t, e, 8), le(t, e + 8, 8)});
            if (names != null) {
                int a = strs + (int) le(t, e + 16, 4), z = a;
                while (z >= 0 && z < t.length && t[z] != 0) z++;
                names.add(a >= strs && a < t.length ? new String(t, a, z - a, StandardCharsets.UTF_8) : "");
            }
        }
        return out;
    }

    static boolean isDumpName(String n) {
        String l = n.toLowerCase(Locale.ROOT);
        return l.endsWith(".xci") || l.endsWith(".nsp");
    }

    // The dump of this table in the port folder (the name it had first, then any .xci/.nsp), or null.
    static File dumpInFolder(File folder, Source s) {
        if (s == null) return null;
        if (!s.hint.isEmpty() && isTheDump(new File(folder, s.hint), s)) return new File(folder, s.hint);
        File[] kids = folder.listFiles();
        if (kids != null)
            for (File k : kids)
                if (isDumpName(k.getName()) && isTheDump(k, s)) return k;
        return null;
    }

    // ---- config.txt: the NX_ROMFS_DUMP line (only that one; every other line is kept) -----------------------------------

    void writeDumpLine(File root, String dumpPath) throws Exception {
        File cfg = new File(root, "config.txt");
        List<String> lines = new ArrayList<>();
        if (cfg.isFile()) {
            try (BufferedReader r = new BufferedReader(new InputStreamReader(new FileInputStream(cfg), StandardCharsets.UTF_8))) {
                String line;
                while ((line = r.readLine()) != null)
                    if (!line.startsWith(DUMP_LINE) && !line.equals(DUMP_NOTE)) lines.add(line);
            }
        }
        if (dumpPath != null) {
            lines.add(DUMP_NOTE);
            lines.add(DUMP_LINE + dumpPath);
        }
        if (!cfg.isFile() && dumpPath == null) return;
        StringBuilder sb = new StringBuilder();
        for (String l : lines) sb.append(l).append('\n');
        byte[] bytes = sb.toString().getBytes(StandardCharsets.UTF_8);
        // Nothing to change: do not touch the file (a config.txt made by another app or copied from a PC can refuse writes)
        if (cfg.isFile() && sameContent(cfg, bytes)) return;
        try {
            writeBytes(cfg, bytes);
        } catch (java.io.IOException first) {
            // Some phones refuse to write over a file they did not create (EPERM on close): write a new file next to it
            // and put it in place of the old one.
            File tmp = new File(cfg.getPath() + ".tmp");
            try {
                writeBytes(tmp, bytes);
                if (cfg.exists() && !cfg.delete()) throw new java.io.IOException("cannot replace " + cfg + " (" + first.getMessage() + ")");
                if (!tmp.renameTo(cfg)) throw new java.io.IOException("cannot rename to " + cfg);
            } catch (java.io.IOException second) {
                tmp.delete();
                throw second;
            }
        }
    }

    static boolean sameContent(File f, byte[] bytes) {
        try (FileInputStream in = new FileInputStream(f)) {
            byte[] cur = new byte[(int) Math.min(f.length(), Integer.MAX_VALUE)];
            int n = 0;
            for (int k; n < cur.length && (k = in.read(cur, n, cur.length - n)) > 0; ) n += k;
            return n == cur.length && java.util.Arrays.equals(cur, bytes);
        } catch (java.io.IOException e) {
            return false;
        }
    }

    static void writeBytes(File f, byte[] bytes) throws java.io.IOException {
        try (FileOutputStream o = new FileOutputStream(f)) {
            o.write(bytes);
        }
    }

    // ---- Vulkan -------------------------------------------------------------------------------------------------------

    // The Vulkan version the phone declares (android.hardware.vulkan.version; 0 = no Vulkan).
    int vulkanVersion() {
        try {
            for (FeatureInfo fi : getPackageManager().getSystemAvailableFeatures())
                if (PackageManager.FEATURE_VULKAN_HARDWARE_VERSION.equals(fi.name)) return fi.version;
        } catch (Exception e) {
            // unknown: treated as "no Vulkan declared"
        }
        return 0;
    }

    static String versionText(int v) { return (v >>> 22) + "." + ((v >>> 12) & 0x3ff); }

    // Why the game stopped at Vulkan last time (the end of nx.log), or null. nx.log is written again on every start,
    // so a line there is from the last run.
    static String vulkanFailure(File nx) {
        try (RandomAccessFile r = new RandomAccessFile(nx, "r")) {
            long len = r.length(), from = Math.max(0, len - 64 * 1024);
            byte[] b = new byte[(int) (len - from)];
            r.seek(from);
            r.readFully(b);
            String text = new String(b, StandardCharsets.UTF_8), found = null;
            for (String line : text.split("\n")) {
                int i = line.indexOf("nvn/vk: ninguna GPU con Vulkan 1.");  // 1.1 now; 1.3 in logs of older builds
                if (i >= 0) {
                    String d = line.substring(i);
                    int a = d.indexOf("): "), z = d.indexOf(". Actualizar");
                    found = a >= 0 && z > a ? d.substring(a + 3, z) : d;
                }
                i = line.indexOf("nvn/vk: Vulkan cannot be used: ");
                if (i >= 0) {
                    String d = line.substring(i + "nvn/vk: Vulkan cannot be used: ".length());
                    int z = d.indexOf(". Install");
                    found = z > 0 ? d.substring(0, z) : d;
                }
            }
            return found;
        } catch (Exception e) {
            return null;
        }
    }

    // ---- state ------------------------------------------------------------------------------------------------------

    String check(boolean ok, String what) { return (ok ? "  ok      " : t("  falta   ", "  missing ")) + what + "\n"; }

    // Checks everything and shows it; returns the dump to use (null: cannot play).
    File refresh() {
        title.setText("Tsukihime -A piece of blue glass moon-\n" + editionName());
        title.setText(Style.heading("Tsukihime", "A piece of blue glass moon", editionName()));  // AP_ANDROID_STYLE
        if (mode == Mode.LOG) return null;
        access.setVisibility(hasAccess() ? View.GONE : View.VISIBLE);
        play.setEnabled(false);
        pickDump.setEnabled(false);
        log.setEnabled(false);
        switchEdition.setVisibility(View.GONE);
        if (!hasAccess()) {
            say(t("El juego necesita \"acceso a todos los archivos\" para leer la carpeta del port y el dump.\n"
                + "Toca \"Dar permiso\" y act\u00edvalo para esta app.",
                  "The game needs \"all files access\" to read the port folder and the dump.\n"
                + "Tap \"Grant access\" and turn it on for this app."), true);
            return null;
        }
        String f = folder();
        if (f == null || !new File(f).isDirectory()) {
            if (RecompKit.inApk(this))  // AP_ANDROID_HOME_TIDY: the game can be made here
                say(t("Elige la carpeta del port, una con tu dump .xci/.nsp y prod.keys adentro, para recompilar el juego "  // AP_ANDROID_TEXTS
                    + "en el tel\u00e9fono, o la que copiaste del PC con data/" + dataSub().substring(5) + ".",
                      "Choose the port folder, one with your .xci/.nsp dump and prod.keys inside, to recompile the game "
                    + "on the phone, or the one copied from the PC with data/" + dataSub().substring(5) + "."), true);
            else
            say(t("Elige la carpeta del port, la que copiaste del PC con data/" + dataSub().substring(5) + " adentro.\n"
                + "La prepara en el PC tools/android/phone_data.ps1.",  // AP_ANDROID_TEXTS
                  "Choose the port folder, the one copied from the PC with data/" + dataSub().substring(5) + " inside.\n"
                + "tools/android/phone_data.ps1 makes it on the PC."), true);
            return null;
        }
        boolean jp = hasEdition(f, "japan"), gl = hasEdition(f, "global");
        if (jp != gl) edition = gl ? "global" : "japan";  // only one in the folder: that one
        switchEdition.setVisibility(jp && gl ? View.VISIBLE : View.GONE);
        title.setText("Tsukihime -A piece of blue glass moon-\n" + editionName());
        File root = dataRoot(f);
        log.setEnabled(new File(root, "nx.log").isFile());
        StringBuilder s = new StringBuilder();
        File bootError = new File(getFilesDir(), "boot_error.txt");
        if (bootError.isFile()) {
            try (BufferedReader br = new BufferedReader(new InputStreamReader(new FileInputStream(bootError), StandardCharsets.UTF_8))) {
                s.append(t("El juego no pudo iniciar la \u00faltima vez.\n", "The game could not start last time.\n")).append(br.readLine()).append("\n\n");
            } catch (Exception e) {
                // unreadable: nothing to show
            }
        }
        boolean vulkanProblem = false;
        String failure = vulkanFailure(new File(root, "nx.log"));
        int vk = vulkanVersion();
        if (failure != null) {
            vulkanProblem = true;
            s.append(t("La \u00faltima vez el juego se cerr\u00f3 porque la GPU no sirve.\n  ", "Last time the game stopped because the GPU cannot be used.\n  "))
             .append(failure).append("\n")
             .append(t("El port necesita Vulkan 1.1. Si el tel\u00e9fono no lo tiene, solo una actualizaci\u00f3n del sistema "
                     + "con un driver de GPU m\u00e1s nuevo lo arregla.\n\n",
                       "The port needs Vulkan 1.1. If the phone does not have it, only a system update with a newer GPU "
                     + "driver can fix it.\n\n"));
        } else if (vk < VULKAN_11) {
            vulkanProblem = true;
            s.append(vk == 0 ? t("Este tel\u00e9fono no declara Vulkan", "This phone declares no Vulkan")
                             : t("Este tel\u00e9fono declara Vulkan ", "This phone declares Vulkan ") + versionText(vk))
             .append(t(" y el juego necesita Vulkan 1.1, as\u00ed que lo m\u00e1s probable es que se cierre al iniciar.\n\n",
                       " and the game needs Vulkan 1.1, so it will most likely stop when it starts.\n\n"));
        }
        s.append(t("Carpeta del port ", "Port folder ")).append(f).append("\n\n");  // AP_ANDROID_TEXTS
        boolean main = new File(root, "analysis/main.bin").isFile(), sdk = new File(root, "analysis/sdk.bin").isFile();
        boolean spirv = new File(root, "spirv/results.tsv").isFile(), font = new File(root, "fonts/shared_0.ttf").isFile();
        File table = new File(root, "romfs_source.bin");
        Source src = readSource(table);
        File libSrc = libSource(f);
        boolean lib = libSrc.isFile() || libInstalled().isFile();
        boolean data = main && sdk && spirv && font && src != null && lib;
        s.append(check(lib, t("c\u00f3digo del juego en android/" + libName(), "game code in android/" + libName())));
        s.append(check(main && sdk, t("m\u00f3dulos del juego en analysis", "game modules in analysis")));
        s.append(check(src != null, t("tabla del RomFS en romfs_source.bin", "RomFS table in romfs_source.bin")));
        s.append(check(spirv, t("shaders en spirv", "shaders in spirv")));
        s.append(check(font, t("fuente en fonts/shared_0.ttf", "font in fonts/shared_0.ttf")));
        s.append(check(new File(root, "hud/manifest.txt").isFile(), t("iconos del HUD, opcional", "HUD icons, optional")));
        if (RecompService.outdated(this, libSrc))  // AP_ANDROID_LIB_CHECK: recompiled with an older version of the port
            s.append(t("\nHay una versi\u00f3n nueva del port. Toca \"Recompilar en el tel\u00e9fono\" para actualizar el "
                     + "c\u00f3digo del juego. Mientras, puedes jugar con el anterior.\n",
                       "\nThere is a new version of the port. Tap \"Recompile on the phone\" to update the game code. "
                     + "Meanwhile, you can play with the old one.\n"));
        if (src != null && src.programId != programId()) {
            s.append(t("\nLa tabla romfs_source.bin es de otra edici\u00f3n, no de la ", "\nThe table romfs_source.bin is from another edition, not the ")
                     + editionName() + ".\n");
            data = false;
        }
        File dump = null;
        if (src != null) {
            pickDump.setEnabled(true);
            String chosen = chosenDump();
            if (chosen != null && isTheDump(new File(chosen), src)) dump = new File(chosen);
            if (dump == null) dump = dumpInFolder(new File(f), src);
            s.append("\n").append(t("Dump ", "Dump "));  // AP_ANDROID_TEXTS
            if (dump != null) s.append(dump.getPath()).append(String.format(Locale.ROOT, ", %.1f GB\n", dump.length() / 1e9));
            else s.append(t("no est\u00e1, era " + src.hint + ". Ponlo en la carpeta o elige uno con \"Elegir dump\".\n",
                            "not found, it was " + src.hint + ". Put it in the folder or choose one with \"Choose dump\".\n"));
        }
        if (src == null) {  // AP_ANDROID_DUMP_NOTICE: not recompiled yet, a dump can be chosen anyway
            pickDump.setEnabled(true);
            String chosen = chosenDump();
            if (chosen != null && new File(chosen).isFile())
                s.append("\n").append(t("Dump elegido ", "Chosen dump ")).append(chosen)
                 .append(String.format(Locale.ROOT, ", %.1f GB\n", new File(chosen).length() / 1e9));
        }
        File saves = new File(root, "user/save");
        String[] savesList = saves.list();
        s.append(savesList == null || savesList.length == 0  // AP_ANDROID_TEXTS
                ? t("Todav\u00eda no hay partidas guardadas", "No saves yet") : t("Partidas guardadas en user/save", "Saves in user/save")).append("\n");
        File mods = new File(f, modsSub());
        int layers = 0;
        File[] kids = mods.listFiles();
        if (kids != null)
            for (File k : kids)
                if (k.isDirectory() && !k.getName().startsWith("_") && !k.getName().startsWith(".")) layers++;
        s.append(layers).append(t(" mods activos en ", " active mods in ")).append(modsSub()).append("\n");  // AP_ANDROID_TEXTS
        boolean ready = data && dump != null;
        if (!data && RecompKit.inApk(this))  // AP_ANDROID_HOME_TIDY
            s.append(t("\nFaltan datos. Toca \"Recompilar en el tel\u00e9fono\" con tu dump y prod.keys en la carpeta, "
                     + "o copia la carpeta desde el PC con tools/android/phone_data.ps1.",
                       "\nData missing. Tap \"Recompile on the phone\" with your dump and prod.keys in the folder, "
                     + "or copy the folder from the PC with tools/android/phone_data.ps1."));
        else if (!data) s.append(t("\nFaltan datos. Vuelve a copiar la carpeta desde el PC con tools/android/phone_data.ps1.",
                              "\nData missing. Copy the folder from the PC again with tools/android/phone_data.ps1."));
        say(shortState(f, bootError.isFile(), vulkanProblem, failure != null, data, src, libSrc, dump, layers, ready),  // AP_ANDROID_STYLE
            !ready || vulkanProblem);
        play.setEnabled(ready && !installing);
        return ready ? dump : null;
    }

    // AP_ANDROID_STYLE (apply_android_style.py): the state in a few lines, only what is needed.
    String shortState(String f, boolean bootFailed, boolean vulkanProblem, boolean gpuFailed, boolean data, Source src,
                      File libSrc, File dump, int layers, boolean ready) {
        StringBuilder s = new StringBuilder();
        if (bootFailed) s.append(t("El juego no pudo iniciar la \u00faltima vez", "The game could not start last time")).append("\n");
        if (vulkanProblem)
            s.append(gpuFailed ? t("La GPU de este tel\u00e9fono no sirve, el juego necesita Vulkan 1.1", "This phone's GPU cannot be used, the game needs Vulkan 1.1")
                               : t("Este tel\u00e9fono no declara Vulkan 1.1, puede cerrarse al iniciar", "This phone declares no Vulkan 1.1, it may stop when it starts"))
             .append("\n");
        if (s.length() > 0) s.append("\n");
        boolean otherEdition = src != null && src.programId != programId();
        if (ready) s.append(t("Listo para jugar", "Ready to play"));
        else if (otherEdition) s.append(t("Los datos son de otra edici\u00f3n, hay que recompilar", "The data is of another edition, it has to be recompiled"));
        else if (!data) s.append(RecompKit.inApk(this) ? t("Falta recompilar el juego", "The game has to be recompiled")
                                                        : t("Faltan datos, c\u00f3pialos desde el PC", "Data missing, copy it from the PC"));
        else s.append(t("Falta el dump, el\u00edgelo", "The dump is missing, choose it"));
        s.append("\n");
        if (data && RecompService.outdated(this, libSrc))
            s.append(t("Hay una versi\u00f3n nueva, recompila para actualizar", "There is a new version, recompile to update")).append("\n");
        File d = dump;
        if (d == null && chosenDump() != null && new File(chosenDump()).isFile()) d = new File(chosenDump());
        s.append("\n").append(t("Dump  ", "Dump  "))
         .append(d != null ? d.getName() + String.format(Locale.ROOT, "  %.1f GB", d.length() / 1e9)
                           : src != null ? src.hint + t("  no encontrado", "  not found") : t("sin elegir", "not chosen"));
        s.append("\n").append(t("Carpeta  ", "Folder  ")).append(new File(f).getName());
        if (layers > 0) s.append("\n").append(t("Mods activos  ", "Active mods  ")).append(layers);
        return s.toString();
    }

    void say(String text, boolean warn) {
        status.setText(text);
        status.setTextColor(warn ? Style.WARN : Style.TEXT);  // AP_ANDROID_STYLE
        title.setText(Style.heading("Tsukihime", "A piece of blue glass moon", editionName()));
    }

    // ---- actions ----------------------------------------------------------------------------------------------------

    void start() {
        final File dump = refresh();
        final String f = folder();
        if (dump == null || f == null || installing) return;
        if (!vulkanConfirmed && vulkanVersion() < VULKAN_11) {
            askVulkan();
            return;
        }
        final File root = dataRoot(f), src = libSource(f), dst = libInstalled();
        final String stamp = src.isFile() ? libStamp(src) : null;
        boolean fresh = dst.isFile() && (stamp == null || stamp.equals(prefs().getString("lib_" + edition, "")));
        if (fresh) {
            launch(root, dump, dst);
            return;
        }
        // The library of the port folder is new or changed: copy it to the app's own folder (Android only loads code
        // from there), off the UI thread. Read-only once copied.
        installing = true;
        play.setEnabled(false);
        say(t("Instalando el c\u00f3digo del juego, ", "Installing the game code, ") + (src.length() >> 20) + " MB...", false);
        new Thread(new Runnable() { public void run() {
            String error = null;
            File tmp = new File(dst.getPath() + ".tmp");
            try {
                dst.getParentFile().mkdirs();
                try (FileInputStream in = new FileInputStream(src); FileOutputStream out = new FileOutputStream(tmp)) {
                    byte[] buf = new byte[1 << 20];
                    for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
                }
                if (dst.exists() && !dst.delete()) throw new java.io.IOException("cannot replace " + dst);
                if (!tmp.renameTo(dst)) throw new java.io.IOException("cannot rename to " + dst);
                dst.setReadOnly();
                prefs().edit().putString("lib_" + edition, stamp).apply();
            } catch (Exception e) {
                error = e.toString();
                tmp.delete();
            }
            final String err = error;
            runOnUiThread(new Runnable() { public void run() {
                installing = false;
                if (err != null) {
                    refresh();
                    say(t("No se pudo instalar el c\u00f3digo del juego. ", "Could not install the game code. ") + err, true);
                } else {
                    launch(root, dump, dst);
                }
            } });
        } }).start();
    }

    // The phone declares no Vulkan 1.1: say so before starting (the declared version can lag behind an updated driver,
    // so the player may still try).
    void askVulkan() {
        int vk = vulkanVersion();
        String has = vk == 0 ? t("no declara Vulkan", "declares no Vulkan") : t("declara Vulkan ", "declares Vulkan ") + versionText(vk);
        new AlertDialog.Builder(this)
            .setTitle(t("Vulkan 1.1 requerido", "Vulkan 1.1 required"))
            .setMessage(t("El juego necesita una GPU con Vulkan 1.1 y este tel\u00e9fono " + has + ".\n\n"
                        + "Lo m\u00e1s probable es que el juego se cierre al iniciar. Solo una actualizaci\u00f3n del "
                        + "sistema con un driver de GPU m\u00e1s nuevo lo arregla.",
                          "The game needs a GPU with Vulkan 1.1 and this phone " + has + ".\n\n"
                        + "The game will most likely stop when it starts. Only a system update with a newer GPU driver "
                        + "can fix it."))
            .setNegativeButton(t("Volver", "Back"), null)
            .setPositiveButton(t("Intentar igual", "Try anyway"), new DialogInterface.OnClickListener() {
                public void onClick(DialogInterface d, int which) {
                    vulkanConfirmed = true;
                    start();
                }
            })
            .show();
    }

    void launch(File root, File dump, File lib) {
        try {
            // NX_ROMFS_DUMP only when the dump is not in the port folder (romfs_direct.cpp finds it there by itself)
            boolean inFolder = dump.getParentFile() != null
                    && dump.getParentFile().getCanonicalPath().equals(new File(folder()).getCanonicalPath());
            writeDumpLine(root, inFolder ? null : dump.getPath());
            writeText(new File(getFilesDir(), "data_root.txt"), root.getPath());
            writeText(new File(getFilesDir(), "game_lib.txt"), lib.getPath());  // read by libtsuki_boot.so
            new File(getFilesDir(), "boot_error.txt").delete();
            prefs().edit().putString("edition", edition).apply();
        } catch (Exception e) {
            say(t("No se pudo guardar la elecci\u00f3n. ", "Could not save the choice. ") + e, true);
            return;
        }
        Intent i = new Intent();
        i.setClassName(this, "android.app.NativeActivity");
        startActivity(i);
        finish();
    }

    static void writeText(File f, String text) throws Exception {
        try (FileOutputStream o = new FileOutputStream(f)) {
            o.write(text.getBytes(StandardCharsets.UTF_8));
        }
    }

    // AP_ANDROID_HOME_TIDY: nx.log to the app the player picks. A copy (the game may still be writing it) in
    // <cache>/share, given through LogProvider.
    void sendLog() {
        String f = folder();
        if (f == null) return;
        File nx = new File(dataRoot(f), "nx.log");
        try {
            File out = new File(LogProvider.dir(this), "nx.log");
            out.getParentFile().mkdirs();
            try (FileInputStream in = new FileInputStream(nx); FileOutputStream o = new FileOutputStream(out)) {
                byte[] buf = new byte[1 << 16];
                for (int n; (n = in.read(buf)) > 0; ) o.write(buf, 0, n);
            }
            Uri u = LogProvider.uri(this, "nx.log");
            Intent i = new Intent(Intent.ACTION_SEND);
            i.setType("text/plain");
            i.putExtra(Intent.EXTRA_STREAM, u);
            i.putExtra(Intent.EXTRA_SUBJECT, "nx.log");
            i.setClipData(android.content.ClipData.newRawUri("nx.log", u));
            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivity(Intent.createChooser(i, t("Enviar nx.log", "Send nx.log")));
        } catch (Exception e) {
            logText.append("\n\n" + t("No se pudo enviar. ", "Could not send. ") + e);
        }
    }

    // AP_ANDROID_DUMP_NOTICE (apply_android_dump_notice.py): a dump that is not the one of the edition shown. The dump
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
            ? t("Para usarlo, toca \"Recompilar en el tel\u00e9fono\".", "To use it, tap \"Recompile on the phone\".")
            : t("Para usarlo, recomp\u00edlalo en el PC y vuelve a copiar la carpeta.", "To use it, recompile it on the PC and copy the folder again.");
        String msg;
        if (ed != null && ed.equals(edition) && new File(dataRoot(f), "romfs_source.bin").isFile())
            msg = t("Dump elegido. Es de la edici\u00f3n " + name + ", pero no es el que se us\u00f3 al recompilarla. ",
                    "Dump chosen. It is of the " + name + " edition, but not the one it was recompiled from. ") + how;
        else if (ed != null)
            msg = t("Dump elegido. Es de la edici\u00f3n " + name + ", que todav\u00eda no est\u00e1 recompilada. ",
                    "Dump chosen. It is of the " + name + " edition, which is not recompiled yet. ") + how;
        else
            msg = t("Dump elegido. No es el de ninguna edici\u00f3n ya recompilada, as\u00ed que hay que recompilar. ",
                    "Dump chosen. It is not the one of any edition recompiled yet, so it has to be recompiled. ") + how;
        say(msg + "\n\n" + status.getText(), true);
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
            for (String name : new String(names, StandardCharsets.US_ASCII).split("\0")) {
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
        try {
            startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:" + getPackageName())));
        } catch (Exception e) {
            startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
        }
    }

    void showLog() {
        String f = folder();
        if (f == null) return;
        File nx = new File(dataRoot(f), "nx.log");
        StringBuilder sb = new StringBuilder();
        try (RandomAccessFile r = new RandomAccessFile(nx, "r")) {
            long len = r.length(), from = Math.max(0, len - 48 * 1024);  // the end of the log
            byte[] b = new byte[(int) (len - from)];
            r.seek(from);
            r.readFully(b);
            sb.append(nx.getPath()).append(from > 0 ? t(", el final\n\n", ", the end\n\n") : "\n\n");
            sb.append(new String(b, StandardCharsets.UTF_8));
        } catch (Exception e) {
            sb.append(e.toString());
        }
        logText.setText(sb.toString());
        setMode(Mode.LOG);
        logView.post(new Runnable() { public void run() { logView.fullScroll(View.FOCUS_DOWN); } });
    }

    // ---- Android's file picker (Storage Access Framework) -> a plain path ------------------------------------------

    // A document id of the phone's storage ("primary:Tsukihime/x.nsp") or of an SD card ("1A2B-3C4D:dir") as a path.
    static String idToPath(String id) {
        int c = id.indexOf(':');
        if (c < 0) return null;
        String vol = id.substring(0, c), rel = id.substring(c + 1);
        String base = vol.equalsIgnoreCase("primary") ? STORAGE : "/storage/" + vol;
        return rel.isEmpty() ? base : base + "/" + rel;
    }

    static String uriToPath(Uri uri, boolean tree) {
        try {
            String auth = uri.getAuthority();
            String id = tree ? DocumentsContract.getTreeDocumentId(uri) : DocumentsContract.getDocumentId(uri);
            if (EXTERNAL_DOCS.equals(auth)) return idToPath(id);
            if (DOWNLOAD_DOCS.equals(auth) && id.startsWith("raw:")) return id.substring(4);  // Downloads, some phones
            if (!tree) {  // AP_ANDROID_DUMP_NOTICE: Downloads (msf:N), Recent (document:N), ...: the path from MediaStore
                String p = mediaPath(uri, id);
                if (p != null) return p;
            }
        } catch (Exception e) {
            // not a document of a storage provider
        }
        return null;
    }

    // Where the picker opens: the folder chosen before (or the internal storage).
    Uri initialUri(String path) {
        String rel = null;
        if (path != null && path.startsWith(STORAGE)) rel = "primary:" + path.substring(Math.min(path.length(), STORAGE.length() + 1));
        return DocumentsContract.buildDocumentUri(EXTERNAL_DOCS, rel != null ? rel : "primary:");
    }

    void pickFolderSaf() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        i.putExtra(DocumentsContract.EXTRA_INITIAL_URI, initialUri(folder()));
        try {
            startActivityForResult(i, REQ_FOLDER);
        } catch (Exception e) {
            say(t("No se pudo abrir el selector de carpetas. ", "Could not open the folder picker. ") + e, true);
        }
    }

    void pickDumpSaf() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");  // .xci / .nsp have no MIME type of their own
        String from = chosenDump() != null ? new File(chosenDump()).getParent() : folder();
        i.putExtra(DocumentsContract.EXTRA_INITIAL_URI, initialUri(from));
        try {
            startActivityForResult(i, REQ_DUMP);
        } catch (Exception e) {
            say(t("No se pudo abrir el selector de archivos. ", "Could not open the file picker. ") + e, true);
        }
    }

    @Override
    protected void onActivityResult(int req, int result, Intent data) {
        super.onActivityResult(req, result, data);
        if (result != RESULT_OK || data == null || data.getData() == null) return;
        resolver = getContentResolver();  // AP_ANDROID_DUMP_NOTICE: for mediaPath
        String path = uriToPath(data.getData(), req == REQ_FOLDER);
        if (path == null) {
            say(t("Eso no es una carpeta del almacenamiento del tel\u00e9fono o de la tarjeta SD. El juego lee rutas normales.\n"
                + "En el selector, entra por \"Almacenamiento interno\" o por la tarjeta.",
                  "That is not a folder of the phone's storage or of the SD card. The game reads plain paths.\n"
                + "In the picker, go in through \"Internal storage\" or the card."), true);
            return;
        }
        if (req == REQ_FOLDER) {
            if (!new File(path).isDirectory()) {
                say(t("No se puede leer " + path + ", falta el permiso de acceso a todos los archivos.",
                      "Cannot read " + path + ", all files access is missing."), true);
                return;
            }
            prefs().edit().putString("folder", path).remove("dump").apply();
            refresh();
            return;
        }
        // a dump: it must be the one of romfs_source.bin
        String f = folder();
        Source src = f == null ? null : readSource(new File(dataRoot(f), "romfs_source.bin"));
        if (f != null && isDumpName(path) && !isTheDump(new File(path), src) && keepOtherDump(f, path)) return;  // AP_ANDROID_DUMP_NOTICE
        if (!isDumpName(path) || !isTheDump(new File(path), src)) {
            refresh();
            say(t("Ese archivo no es un dump .xci o .nsp del juego con el que se recompil\u00f3", "That file is not an .xci or .nsp dump of the game it was recompiled from")  // AP_ANY_CONTAINER
                + (src != null ? ", " + src.hint : "") + ".\n" + path, true);  // AP_ANDROID_TEXTS
            return;
        }
        prefs().edit().putString("dump", path).apply();
        refresh();
    }

    // AP_ANDROID_EDITION_PICK (apply_android_edition_pick.py): "Elegir dump" with a dump that is not of the edition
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
            .setTitle(t("\u00bfDump de la edici\u00f3n " + name + "?", "A dump of the " + name + " edition?"))
            .setMessage(t("Ese dump no es de la edici\u00f3n que est\u00e1s usando. Si es de la edici\u00f3n " + name
                        + ", se puede recompilar en el tel\u00e9fono. Despu\u00e9s podr\u00e1s cambiar entre las dos "
                        + "ediciones desde el inicio.\n\n" + path,
                          "That dump is not of the edition in use. If it is of the " + name + " edition, it can be "
                        + "recompiled on the phone. Then you can switch between both editions from the home screen.\n\n" + path))
            .setNegativeButton(t("Volver", "Back"), null)
            .setPositiveButton(t("Recompilar esa edici\u00f3n", "Recompile that edition"), new DialogInterface.OnClickListener() {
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

    void setMode(Mode m) {
        mode = m;
        boolean home = m == Mode.HOME;
        statusView.setVisibility(home ? View.VISIBLE : View.GONE);
        logView.setVisibility(home ? View.GONE : View.VISIBLE);
        recompRun.setVisibility(home && RecompKit.inApk(this) ? View.VISIBLE : View.GONE);  // AP_ANDROID_PHONE_RECOMP
        cancel.setVisibility(home ? View.GONE : View.VISIBLE);
        for (Button b : new Button[] {play, pickFolder, pickDump, log}) b.setVisibility(home ? View.VISIBLE : View.GONE);
        send.setVisibility(home ? View.GONE : View.VISIBLE);  // AP_ANDROID_HOME_TIDY
        if (!home) {
            access.setVisibility(View.GONE);
            switchEdition.setVisibility(View.GONE);
        }
    }

    // Portrait: the title, the buttons one under the other, and the state (or the log) below.
    void buildViews() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackground(Style.background());  // AP_ANDROID_STYLE
        page.setPadding(dp(20), dp(28), dp(20), dp(16));

        title = text("", 20, Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        Style.title(title);  // AP_ANDROID_STYLE
        page.addView(title);

        play = button(t("Jugar", "Play"), new View.OnClickListener() { public void onClick(View v) { start(); } });
        access = button(t("Dar permiso", "Grant access"), new View.OnClickListener() { public void onClick(View v) { askAccess(); } });
        pickFolder = button(t("Elegir carpeta del port", "Choose port folder"), new View.OnClickListener() { public void onClick(View v) { pickFolderSaf(); } });
        pickDump = button(t("Elegir dump .xci o .nsp", "Choose .xci or .nsp dump"), new View.OnClickListener() { public void onClick(View v) { pickDumpSaf(); } });
        log = button(t("Ver nx.log", "Show nx.log"), new View.OnClickListener() { public void onClick(View v) { showLog(); } });
        cancel = button(t("Volver", "Back"), new View.OnClickListener() { public void onClick(View v) { setMode(Mode.HOME); refresh(); } });
        switchEdition = button(t("Cambiar de edici\u00f3n", "Switch edition"), new View.OnClickListener() { public void onClick(View v) {
            edition = edition.equals("global") ? "japan" : "global";
            prefs().edit().putString("edition", edition).remove("dump").apply();
            refresh();
        } });
        switchEdition.setVisibility(View.GONE);
        // AP_ANDROID_HOME_TIDY (apply_android_home_tidy.py): with the log, a button to send it.
        send = button(t("Enviar", "Send"), new View.OnClickListener() { public void onClick(View v) { sendLog(); } });
        for (Button b : new Button[] {play, access, pickFolder, switchEdition, pickDump, log, send, cancel}) page.addView(b);
        Style.primary(play);  // AP_ANDROID_STYLE

        // AP_ANDROID_PHONE_RECOMP (apply_android_phone_recomp.py): recompiling the game on the phone, from the dump.
        recompRun = button(t("Recompilar en el tel\u00e9fono", "Recompile on the phone"), new View.OnClickListener() { public void onClick(View v) {
            startActivity(new Intent(Home.this, RecompRun.class));
        } });
        page.addView(recompRun);
        status = text("", 14, Color.WHITE);
        status.setTypeface(Typeface.MONOSPACE);
        Style.card(status);  // AP_ANDROID_STYLE
        statusView = new ScrollView(this);
        statusView.addView(status);
        page.addView(statusView, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        logView = new ScrollView(this);
        logText = text("", 11, Color.rgb(200, 206, 220));
        Style.logCard(logText);  // AP_ANDROID_STYLE
        logText.setTextIsSelectable(true);
        logView.addView(logText);
        page.addView(logView, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        AutoRotate.attach(this, page);   // AP_ANDROID_ROTATE: sideways, the buttons on the left and the state on the right
        setMode(Mode.HOME);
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