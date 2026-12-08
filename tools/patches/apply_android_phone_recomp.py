"""apply_android_phone_recomp.py - recompiling the game on the phone itself, from the player's dump (AP_ANDROID_PHONE_RECOMP).

Stage 2 of recompiling on the phone (no PC), on top of the recompilation kit of stage 1 (apply_android_recomp_kit.py,
build_apk.ps1 -Kit): the home screen gets a button "Recompilar en el telefono" (only when the APK has the kit) that opens
RecompRun; it starts RecompService, a foreground service that runs android/recomp/phone_recomp.py with the kit's Python
on the port folder: the same steps and recipe (tools/internal/recipe.json) as recomp_tsukihime.ps1 + build_game.ps1 +
phone_data.ps1 on the PC, for Android only, leaving data/<edition> ready to play (analysis, romfs_source.bin, spirv,
fonts, side bars, android/lib<game>.so). Intermediate files in the app's own folder, deleted at the end; a run that
stops is resumed by the next one.

Touches only files outside the framework:
  ../android/AndroidManifest.xml.in    RecompRun, RecompService (dataSync) and their permissions
  ../android/java/io/github/tsukire/launcher/Home.java   the button (shown only with the kit in the APK)
  ../tools/android/android_kit.ps1     phone_recomp.py into the kit's scripts
Idempotent (marker AP_ANDROID_PHONE_RECOMP), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte
as they were. Needs apply_android_recomp_kit.py (RecompKit.java, android_kit.ps1). No row in $Markers of
recomp_tsukihime.ps1: nothing of the framework changes.
New files (copy them before applying): android/recomp/phone_recomp.py,
android/java/io/github/tsukire/launcher/RecompRun.java and RecompService.java.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_phone_recomp.py
"""
from _patch import run

MARK = "AP_ANDROID_PHONE_RECOMP"
MANIFEST = "../android/AndroidManifest.xml.in"
HOME = "../android/java/io/github/tsukire/launcher/Home.java"
KIT = "../tools/android/android_kit.ps1"

EDITS = [
    # ---- the manifest: permissions, the screen and the service
    (MANIFEST,
     '''    <uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" android:maxSdkVersion="29" />
''',
     '''    <uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" android:maxSdkVersion="29" />
    <!-- AP_ANDROID_PHONE_RECOMP: the recompilation on the phone goes on in the background (RecompService.java). -->
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_DATA_SYNC" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <uses-permission android:name="android.permission.WAKE_LOCK" />
'''),
    (MANIFEST,
     '''    </application>
''',
     '''        <!-- AP_ANDROID_PHONE_RECOMP: recompiling the game on the phone (RecompRun.java, RecompService.java), only
             with the recompilation kit in the APK. -->
        <activity
            android:name="io.github.tsukire.launcher.RecompRun"
            android:exported="false"
            android:launchMode="singleTop"
            android:theme="@android:style/Theme.Material.NoActionBar"
            android:screenOrientation="portrait" />
        <service
            android:name="io.github.tsukire.launcher.RecompService"
            android:exported="false"
            android:foregroundServiceType="dataSync" />
    </application>
'''),
    # ---- the home screen: the button
    (HOME,
     '''    ScrollView statusView, logView;
''',
     '''    Button recompRun;  // AP_ANDROID_PHONE_RECOMP: opens RecompRun (only with the recompilation kit in the APK)
    ScrollView statusView, logView;
'''),
    (HOME,
     '''        logView.setVisibility(home ? View.GONE : View.VISIBLE);
''',
     '''        logView.setVisibility(home ? View.GONE : View.VISIBLE);
        recompRun.setVisibility(home && RecompKit.inApk(this) ? View.VISIBLE : View.GONE);  // AP_ANDROID_PHONE_RECOMP
'''),
    (HOME,
     '''        status = text("", 14, Color.WHITE);
        status.setTypeface(Typeface.MONOSPACE);
''',
     '''        // AP_ANDROID_PHONE_RECOMP (apply_android_phone_recomp.py): recompiling the game on the phone, from the dump.
        recompRun = button(t("Recompilar en el tel\\u00e9fono", "Recompile on the phone"), new View.OnClickListener() { public void onClick(View v) {
            startActivity(new Intent(Home.this, RecompRun.class));
        } });
        page.addView(recompRun);
        status = text("", 14, Color.WHITE);
        status.setTypeface(Typeface.MONOSPACE);
'''),
    # ---- the kit: the phone's driver with the recompilation's scripts
    (KIT,
     '''                'tools\\internal\\recipe.json')
''',
     '''                'tools\\internal\\recipe.json',
                'android\\recomp\\phone_recomp.py')   # AP_ANDROID_PHONE_RECOMP: the phone's recompilation (stage 2)
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
