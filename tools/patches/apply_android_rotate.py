"""apply_android_rotate.py - the launcher's home screen turns with the phone (AP_ANDROID_ROTATE).

The home screen (Home.java) was portrait only. Now it follows the phone (fullUser: all four sides, and the phone's own
rotation lock); a turn does not restart it (configChanges), and sideways AutoRotate.java lays it out in two columns
(the title and the buttons on the left, the state or nx.log on the right). The game stays landscape as before (its
activity, android.app.NativeActivity, is sensorLandscape). RecompRun (apply_android_phone_recomp.py) turns too, by
itself.

Touches only files outside the framework:
  ../android/AndroidManifest.xml.in    the Home activity: fullUser + configChanges
  ../android/java/io/github/tsukire/launcher/Home.java   AutoRotate.attach, onConfigurationChanged
Idempotent (marker AP_ANDROID_ROTATE), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte as
they were. Independent of the other patchers (anchors no other one uses). No row in $Markers of recomp_tsukihime.ps1.
New file (copy it before applying): android/java/io/github/tsukire/launcher/AutoRotate.java.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_rotate.py
"""
from _patch import run

MARK = "AP_ANDROID_ROTATE"
MANIFEST = "../android/AndroidManifest.xml.in"
HOME = "../android/java/io/github/tsukire/launcher/Home.java"

EDITS = [
    (MANIFEST,
     '''            android:name="io.github.tsukire.launcher.Home"
            android:exported="true"
            android:theme="@android:style/Theme.Material.NoActionBar"
            android:screenOrientation="portrait">
''',
     '''            android:name="io.github.tsukire.launcher.Home"
            android:exported="true"
            android:theme="@android:style/Theme.Material.NoActionBar"
            android:screenOrientation="fullUser"
            android:configChanges="orientation|screenSize|smallestScreenSize|screenLayout">
            <!-- AP_ANDROID_ROTATE: turns with the phone without restarting (AutoRotate.java); the game stays landscape. -->
'''),
    (HOME,
     '''        setContentView(page);
''',
     '''        AutoRotate.attach(this, page);   // AP_ANDROID_ROTATE: sideways, the buttons on the left and the state on the right
'''),
    (HOME,
     '''    // ---- texts ------------------------------------------------------------------------------------------------------
''',
     '''    // AP_ANDROID_ROTATE (apply_android_rotate.py): the phone turned (the manifest's configChanges: no restart).
    @Override
    public void onConfigurationChanged(android.content.res.Configuration c) {
        super.onConfigurationChanged(c);
        AutoRotate.changed(this);
    }

    // ---- texts ------------------------------------------------------------------------------------------------------
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
