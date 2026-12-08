"""apply_android_recomp_apk.py - the APK with the recompilation kit gets its own name (AP_ANDROID_RECOMP_APK).

Two APKs are published: tsukihime.apk (small: the game recompiled on the PC) and tsukihime_recomp.apk (the
recompilation kit inside: the phone recompiles the game from the dump). They are the same app (same package and
signature: one installs over the other). build_apk.ps1 -Kit now writes _android\\tsukihime_recomp.apk, so both can be
built for one release without one replacing the other; pin_android_release.ps1 lists it with the release's files
(android_pack.json still pins only tsukihime.apk: android_port.ps1 -InstallApp is the PC route).

Touches only scripts outside the framework:
  ../tools/android/build_apk.ps1         the APK's name with -Kit
  ../tools/dev/pin_android_release.ps1   the order of a release and its list of files
Idempotent (marker AP_ANDROID_RECOMP_APK), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte
as they were. No row in $Markers of recomp_tsukihime.ps1.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_recomp_apk.py
"""
from _patch import run

MARK = "AP_ANDROID_RECOMP_APK"
APK = "../tools/android/build_apk.ps1"
PIN = "../tools/dev/pin_android_release.ps1"

EDITS = [
    (APK,
     '''    $apkFinal = Under $Root '_android\\tsukihime.apk'
''',
     '''    $apkFinal = Under $Root '_android\\tsukihime.apk'
    # AP_ANDROID_RECOMP_APK: with the kit, its own name (both APKs are published; the same app, one over the other)
    if ($Kit) { $apkFinal = Under $Root '_android\\tsukihime_recomp.apk' }
'''),
    (PIN,
     '''    1. tools\\android\\build_apk.ps1 -Edition global -Version <app version>     (and japan if it is published)
''',
     '''    1. tools\\android\\build_apk.ps1 -Edition global -Version <app version>     (and japan if it is published)
       tools\\android\\build_apk.ps1 -Kit -Version <app version>   (tsukihime_recomp.apk: recompiles on the phone; AP_ANDROID_RECOMP_APK)
'''),
    (PIN,
     '''Write-Host '   _android\\tsukihime.apk'
''',
     '''Write-Host '   _android\\tsukihime.apk'
# AP_ANDROID_RECOMP_APK: the APK with the recompilation kit (not pinned: android_port.ps1 installs tsukihime.apk)
$recompApk = Join-Path $dir 'tsukihime_recomp.apk'
if (Test-Path -LiteralPath $recompApk) {
    if ((Get-Item -LiteralPath $recompApk).LastWriteTimeUtc -lt (Get-Item -LiteralPath $apk).LastWriteTimeUtc.AddHours(-12)) {
        Write-Host '   _android\\tsukihime_recomp.apk   (WARNING: much older than tsukihime.apk: build it again with -Kit -Version' $ApkVersion ')'
    } else {
        Write-Host ('   _android\\tsukihime_recomp.apk   ({0:n1} MB, sha256 {1})' -f ((Get-Item -LiteralPath $recompApk).Length / 1MB),
                    (Get-FileHash -LiteralPath $recompApk -Algorithm SHA256).Hash.ToLower())
    }
} else {
    Write-Host '   (no _android\\tsukihime_recomp.apk: tools\\android\\build_apk.ps1 -Kit -Version' $ApkVersion 'makes the APK that recompiles on the phone)'
}
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
