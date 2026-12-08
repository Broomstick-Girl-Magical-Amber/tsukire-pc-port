"""apply_android_home_tidy.py - the home screen without the recompilation check, and "Send" for nx.log (AP_ANDROID_HOME_TIDY).

- The check of stage 1 ("Comprobar recompilacion en el telefono", RecompProbe) goes away: recompiling on the phone
  works on the phones tried, and "Recompilar en el telefono" (apply_android_phone_recomp.py) is what the player uses.
  Its button, its activity and the "probe" part of the kit (assets/kit/probe) are removed. Delete by hand, when
  committing: android/java/io/github/tsukire/launcher/RecompProbe.java and android/recomp/probe/.
- "Ver nx.log" gets "Enviar": a copy of nx.log goes to the app the player picks (mail, chat, Drive...) through
  LogProvider.java (content://<package>.logs/nx.log, read only, only for the app that receives it).
- When data is missing, the home screen says the game can be recompiled on the phone (with the kit in the APK), not
  only copied from the PC.

Builds on AP_ANDROID_RECOMP_KIT (consolidated). Touches only files outside the framework:
  ../android/AndroidManifest.xml.in    RecompProbe out, LogProvider in
  ../android/java/io/github/tsukire/launcher/Home.java   the buttons and the texts
  ../android/java/io/github/tsukire/launcher/RecompKit.java   no "probe" part
  ../tools/android/android_kit.ps1     no "probe" part
Idempotent (marker AP_ANDROID_HOME_TIDY), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte
as they were (RecompProbe.java and android/recomp/probe/ are needed again then). No row in $Markers of
recomp_tsukihime.ps1: nothing of the framework changes.
New file (copy it before applying): android/java/io/github/tsukire/launcher/LogProvider.java.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_home_tidy.py
"""
from _patch import run

MARK = "AP_ANDROID_HOME_TIDY"
CONSOLIDATED = ("part of the tree for good: apply_android_texts.py rewrites the launcher texts it added")
MANIFEST = "../android/AndroidManifest.xml.in"
HOME = "../android/java/io/github/tsukire/launcher/Home.java"
KITJ = "../android/java/io/github/tsukire/launcher/RecompKit.java"
KITPS = "../tools/android/android_kit.ps1"

EDITS = [
    # ---- manifest: the check's activity out, the provider of "Send" in
    (MANIFEST,
     '''        <!-- AP_ANDROID_RECOMP_KIT: the check of the phone's own recompilation (RecompProbe.java). The home screen only
             shows its button when the APK has the recompilation kit (tools/android/build_apk.ps1 -Kit). -->
        <activity
            android:name="io.github.tsukire.launcher.RecompProbe"
            android:exported="false"
            android:theme="@android:style/Theme.Material.NoActionBar"
            android:screenOrientation="portrait" />
''',
     '''        <!-- AP_ANDROID_HOME_TIDY: the files "Send" shares (nx.log), read only, for the app that receives them. -->
        <provider
            android:name="io.github.tsukire.launcher.LogProvider"
            android:authorities="@PACKAGE@.logs"
            android:exported="false"
            android:grantUriPermissions="true" />
'''),
    # ---- Home.java: the field, the visibility, the button, the texts, sending
    (HOME,
     '''    Button recompCheck;  // AP_ANDROID_RECOMP_KIT: opens RecompProbe (only with the recompilation kit in the APK)
''',
     '''    Button send;  // AP_ANDROID_HOME_TIDY: shares nx.log (with "Show nx.log")
'''),
    (HOME,
     '''        recompCheck.setVisibility(home && RecompKit.inApk(this) ? View.VISIBLE : View.GONE);  // AP_ANDROID_RECOMP_KIT
''',
     '''        send.setVisibility(home ? View.GONE : View.VISIBLE);  // AP_ANDROID_HOME_TIDY
'''),
    (HOME,
     '''        // AP_ANDROID_RECOMP_KIT (apply_android_recomp_kit.py): the check of recompiling on the phone itself.
        recompCheck = button(t("Comprobar recompilaci\\u00f3n en el tel\\u00e9fono", "Check recompiling on the phone"), new View.OnClickListener() { public void onClick(View v) {
            startActivity(new Intent(Home.this, RecompProbe.class));
        } });
        for (Button b : new Button[] {play, access, pickFolder, switchEdition, pickDump, log, recompCheck, cancel}) page.addView(b);
''',
     '''        // AP_ANDROID_HOME_TIDY (apply_android_home_tidy.py): with the log, a button to send it.
        send = button(t("Enviar", "Send"), new View.OnClickListener() { public void onClick(View v) { sendLog(); } });
        for (Button b : new Button[] {play, access, pickFolder, switchEdition, pickDump, log, send, cancel}) page.addView(b);
'''),
    (HOME,
     '''    void askAccess() {
''',
     '''    // AP_ANDROID_HOME_TIDY: nx.log to the app the player picks. A copy (the game may still be writing it) in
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
            logText.append("\\n\\n" + t("No se pudo enviar: ", "Could not send: ") + e);
        }
    }

    void askAccess() {
'''),
    (HOME,
     '''            say(t("Elige la carpeta del port: la que copiaste del PC, con data/" + dataSub().substring(5) + " adentro.\\n"
                + "(tools/android/phone_data.ps1 la prepara en el PC.)",
                  "Choose the port folder: the one copied from the PC, with data/" + dataSub().substring(5) + " inside.\\n"
                + "(tools/android/phone_data.ps1 makes it on the PC.)"), true);
''',
     '''            if (RecompKit.inApk(this))  // AP_ANDROID_HOME_TIDY: the game can be made here
                say(t("Elige la carpeta del port: una con tu dump .xci/.nsp y prod.keys adentro, para recompilar el juego "
                    + "en el tel\\u00e9fono, o la que copiaste del PC con data/" + dataSub().substring(5) + ".",
                      "Choose the port folder: one with your .xci/.nsp dump and prod.keys inside, to recompile the game "
                    + "on the phone, or the one copied from the PC with data/" + dataSub().substring(5) + "."), true);
            else
            say(t("Elige la carpeta del port: la que copiaste del PC, con data/" + dataSub().substring(5) + " adentro.\\n"
                + "(tools/android/phone_data.ps1 la prepara en el PC.)",
                  "Choose the port folder: the one copied from the PC, with data/" + dataSub().substring(5) + " inside.\\n"
                + "(tools/android/phone_data.ps1 makes it on the PC.)"), true);
'''),
    (HOME,
     '''        if (!data) s.append(t("\\nFaltan datos: vuelve a copiar la carpeta desde el PC (tools/android/phone_data.ps1).",
                              "\\nData missing: copy the folder from the PC again (tools/android/phone_data.ps1)."));
''',
     '''        if (!data && RecompKit.inApk(this))  // AP_ANDROID_HOME_TIDY
            s.append(t("\\nFaltan datos: toca \\"Recompilar en el tel\\u00e9fono\\" con tu dump y prod.keys en la carpeta, "
                     + "o copia la carpeta desde el PC con tools/android/phone_data.ps1.",
                       "\\nData missing: tap \\"Recompile on the phone\\" with your dump and prod.keys in the folder, "
                     + "or copy the folder from the PC with tools/android/phone_data.ps1."));
        else if (!data) s.append(t("\\nFaltan datos: vuelve a copiar la carpeta desde el PC (tools/android/phone_data.ps1).",
                              "\\nData missing: copy the folder from the PC again (tools/android/phone_data.ps1)."));
'''),
    # ---- RecompKit.java: no probe part
    (KITJ,
     '''//   probe    the files of the recompilation check (RecompProbe.java)
''',
     '''// (AP_ANDROID_HOME_TIDY: no "probe" part any more; the recompilation check was removed.)
'''),
    (KITJ,
     '''    static final String[] PARTS = {"tools", "pack", "scripts", "probe"};
''',
     '''    static final String[] PARTS = {"tools", "pack", "scripts"};  // AP_ANDROID_HOME_TIDY: no "probe"
'''),
    # ---- android_kit.ps1: no probe part
    (KITPS,
     '''#   assets/kit/probe/                   android/recomp/probe (the check RecompProbe.java runs)
''',
     '''# (AP_ANDROID_HOME_TIDY: no assets/kit/probe any more; the recompilation check was removed.)
'''),
    (KITPS,
     '''    $p = Join-Path $kitStage 'probe'
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
    CopyInto (Under $root 'android\\recomp\\probe') $p
    Get-ChildItem -LiteralPath $p -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
''',
     '''    $p = Join-Path $kitStage 'probe'   # AP_ANDROID_HOME_TIDY: the check is gone; an old staged copy is removed
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
'''),
    (KITPS,
     '''    foreach ($name in @('tools', 'pack', 'scripts', 'probe')) {
''',
     '''    foreach ($name in @('tools', 'pack', 'scripts')) {   # AP_ANDROID_HOME_TIDY: no 'probe'
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
