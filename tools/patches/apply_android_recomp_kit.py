"""apply_android_recomp_kit.py - the recompilation kit inside the APK, and the check of it (AP_ANDROID_RECOMP_KIT).

Stage 1 of recompiling on the phone (no PC): tools\\android\\build_apk.ps1 -Kit puts in the APK the tools the phone needs
to recompile the game by itself (clang + lld, Python with capstone/pycryptodome/lz4 and the shader harness, built for
Android by tools/dev/build_android_kit.ps1), the Android pack without debug information, the recompilation's scripts and
the files of a check; the home screen gets a button "Comprobar recompilacion en el telefono" (only when the APK has the
kit) that opens RecompProbe: it unpacks the kit and proves, step by step, that the phone can run every tool (Python,
clang, lld, loading what it built, the shader translator) and how fast. Without -Kit the APK is the same as before.

Touches only files outside the framework:
  ../tools/android/build_apk.ps1       -Kit / -KitDir; tsuki_run, the kit's executables and assets/kit into the APK
  ../android/AndroidManifest.xml.in    the RecompProbe activity
  ../android/java/io/github/tsukire/launcher/Home.java   the button (shown only with the kit in the APK)
  ../.gitignore                        lets in android/recomp/ (tsuki_run.c and the check's files)
Idempotent (marker AP_ANDROID_RECOMP_KIT), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte
as they were. Independent of the other patchers (anchors no other one uses). No row in $Markers of recomp_tsukihime.ps1:
nothing of the framework changes.
New files (copy them before applying): android/recomp/tsuki_run.c, android/recomp/probe/*, tools/android/android_kit.ps1,
android/java/io/github/tsukire/launcher/RecompKit.java and RecompProbe.java, tools/dev/build_android_kit.ps1 and .sh,
tools/dev/android_kit/*.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_recomp_kit.py
"""
from _patch import run

MARK = "AP_ANDROID_RECOMP_KIT"
CONSOLIDATED = ("part of the tree for good: apply_android_home_tidy.py (AP_ANDROID_HOME_TIDY) removes the "
                "check's button and activity on top of its text")
APK = "../tools/android/build_apk.ps1"
MANIFEST = "../android/AndroidManifest.xml.in"
HOME = "../android/java/io/github/tsukire/launcher/Home.java"
GITIGNORE = "../.gitignore"

EDITS = [
    # ---- .gitignore: the new sources of android/recomp
    (GITIGNORE,
     '''# personal (paths of one PC): never in the repo
/tools/dev.local.ps1
''',
     '''# AP_ANDROID_RECOMP_KIT (apply_android_recomp_kit.py): the sources of the recompilation kit for the phone (tsuki_run.c,
# the check's probe files). What the kit makes (_prepare\\android-kit, _android\\kit_stage) stays out with the rest.
!/android/recomp/
# personal (paths of one PC): never in the repo
/tools/dev.local.ps1
'''),
    # ---- build_apk.ps1: documentation, parameters, the kit into the APK
    (APK,
     '''# Needs the Android SDK with an NDK (r27+), build-tools and a platform of API 30+ (Android Studio: SDK Manager) and a JDK
''',
     '''# AP_ANDROID_RECOMP_KIT (apply_android_recomp_kit.py): -Kit also puts in the APK the recompilation kit (tools\\dev\\
# build_android_kit.ps1 -> _prepare\\android-kit, or -KitDir), the Android pack without debug information
# (_prepare\\android-pack), the recompilation's scripts and the phone's check (android\\recomp): the app can then check
# and, later, recompile the game on the phone (tools\\android\\android_kit.ps1). Nothing of the game; a much bigger APK.
#   .\\tools\\android\\build_apk.ps1 -Kit
# Needs the Android SDK with an NDK (r27+), build-tools and a platform of API 30+ (Android Studio: SDK Manager) and a JDK
'''),
    (APK,
     '''    [string]$Version = '0.2.0'
)
''',
     '''    [string]$Version = '0.2.0',
    [switch]$Kit,        # AP_ANDROID_RECOMP_KIT: the recompilation kit inside the APK
    [string]$KitDir      # the kit's folder (default <root>\\_prepare\\android-kit)
)
'''),
    (APK,
     '''. (Join-Path $PSScriptRoot 'android_common.ps1')
''',
     '''. (Join-Path $PSScriptRoot 'android_common.ps1')
. (Join-Path $PSScriptRoot 'android_kit.ps1')   # AP_ANDROID_RECOMP_KIT
'''),
    (APK,
     '''    RunNative (Under $llvm "llvm-strip$Exe") @('--strip-unneeded', $boot) 'llvm-strip (boot)'
''',
     '''    RunNative (Under $llvm "llvm-strip$Exe") @('--strip-unneeded', $boot) 'llvm-strip (boot)'
    $kitPrep = $null
    if ($Kit -or $KitDir) {   # AP_ANDROID_RECOMP_KIT
        Step 'recompilation kit (tools for the phone; nothing of the game)'
        $kitPrep = KitPrepare $Root $KitDir $llvm $Version
    }
'''),
    (APK,
     '''    $aligned = Under $out 'aligned.apk'
    RunNative (Under $bt "zipalign$Exe") @('-f', '-p', '4', $base, $aligned) 'zipalign'
''',
     '''    if ($kitPrep) {   # AP_ANDROID_RECOMP_KIT: the same APK plus the kit (a new archive: hundreds of MB)
        $withKit = Under $out 'base_kit.apk'
        Info 'adding the recompilation kit to the APK (a few minutes)'
        KitApk $base $withKit $kitPrep
        $base = $withKit
    }
    $aligned = Under $out 'aligned.apk'
    RunNative (Under $bt "zipalign$Exe") @('-f', '-p', '4', $base, $aligned) 'zipalign'
'''),
    (APK,
     '''    Info "APK: $apkFinal ($kb KB, package $AndroidPackage)"
''',
     '''    Info "APK: $apkFinal ($kb KB, package $AndroidPackage)"
    if ($kitPrep) { Info "with the recompilation kit: $($kitPrep.Summary)" }   # AP_ANDROID_RECOMP_KIT
'''),

    # ---- the manifest: the check's activity
    (MANIFEST,
     '''        <!-- The game. Exported: test runs can start it directly''',
     '''        <!-- AP_ANDROID_RECOMP_KIT: the check of the phone's own recompilation (RecompProbe.java). The home screen only
             shows its button when the APK has the recompilation kit (tools/android/build_apk.ps1 -Kit). -->
        <activity
            android:name="io.github.tsukire.launcher.RecompProbe"
            android:exported="false"
            android:theme="@android:style/Theme.Material.NoActionBar"
            android:screenOrientation="portrait" />
        <!-- The game. Exported: test runs can start it directly'''),

    # ---- Home.java: the button
    (HOME,
     '''    Button play, pickFolder, pickDump, access, log, cancel, switchEdition;
''',
     '''    Button play, pickFolder, pickDump, access, log, cancel, switchEdition;
    Button recompCheck;  // AP_ANDROID_RECOMP_KIT: opens RecompProbe (only with the recompilation kit in the APK)
'''),
    (HOME,
     '''        for (Button b : new Button[] {play, pickFolder, pickDump, log}) b.setVisibility(home ? View.VISIBLE : View.GONE);
''',
     '''        for (Button b : new Button[] {play, pickFolder, pickDump, log}) b.setVisibility(home ? View.VISIBLE : View.GONE);
        recompCheck.setVisibility(home && RecompKit.inApk(this) ? View.VISIBLE : View.GONE);  // AP_ANDROID_RECOMP_KIT
'''),
    (HOME,
     '''        for (Button b : new Button[] {play, access, pickFolder, switchEdition, pickDump, log, cancel}) page.addView(b);
''',
     '''        // AP_ANDROID_RECOMP_KIT (apply_android_recomp_kit.py): the check of recompiling on the phone itself.
        recompCheck = button(t("Comprobar recompilaci\\u00f3n en el tel\\u00e9fono", "Check recompiling on the phone"), new View.OnClickListener() { public void onClick(View v) {
            startActivity(new Intent(Home.this, RecompProbe.class));
        } });
        for (Button b : new Button[] {play, access, pickFolder, switchEdition, pickDump, log, recompCheck, cancel}) page.addView(b);
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
