# android_kit.ps1 - The recompilation kit inside the APK (tools/android/build_apk.ps1 -Kit; dot-sourced after
# android_common.ps1). With it the app can recompile the game on the phone itself, from the player's own dump, without
# a PC. Nothing of the game goes into the APK:
#   lib/arm64-v8a/libtsuki_run.so       android/recomp/tsuki_run.c, built here with the NDK: starts and measures the tools
#   lib/arm64-v8a/libtsuki_llvm.so      \  the kit (tools/dev/build_android_kit.ps1 -> <root>\_prepare\android-kit):
#   lib/arm64-v8a/libtsuki_python.so     > executables (llvm = clang + lld in one), which Android only lets an app run
#   lib/arm64-v8a/libtsuki_harness.so   /  from its native library folder, hence the lib*.so names
#   assets/kit/manifest.json            what follows, with an id per part (the app unpacks a part again when it changes)
#   assets/kit/tools/                   the kit's Python home and clang's resource headers
#   assets/kit/pack/                    the Android pack (<root>\_prepare\android-pack) without debug information
#                                       (libavcodec.a 146 -> 20 MB, libruntime.a 71 -> 7 MB): runtime, libraries, sysroot
#   assets/kit/scripts/                 the recompilation's scripts and the runtime headers of THIS copy of the repo
# (AP_ANDROID_HOME_TIDY: no assets/kit/probe any more; the recompilation check was removed.)
# The staged files are kept in <root>\_android\kit_stage: a part is staged again only when what it comes from changed.

# The pack's files the phone needs: crt objects and the system libraries the game links with (API 30), libc++, and
# everything else of the pack except what only the PC uses.
$KitSysrootLibs = @('crtbegin_so.o', 'crtend_so.o', 'libc.so', 'libm.so', 'libdl.so', 'liblog.so', 'libandroid.so',
                    'libmediandk.so', 'libaaudio.so', 'libz.so')
# The scripts the recompilation runs and the recipe of the port (relative to the root of the repo; folders are taken whole).
$KitScripts = @('framework\recomp', 'framework\tools\nso2bin.py', 'framework\tools\maxwell\containers.py',
                'framework\tools\maxwell\exefs_shaders.py', 'framework\runtime\include', 'tools\internal\romfs_source.py',
                'tools\internal\mods_nsp.py', 'tools\internal\tsuki_shaders_offline.py', 'resources\fonts',
                'media\left_border.png', 'media\right_border.png',
                'tools\internal\recipe.json',
                'android\recomp\phone_recomp.py')   # AP_ANDROID_PHONE_RECOMP: the phone's recompilation (stage 2)
# AP_ANDROID_PHONE_HUD (apply_android_phone_hud.py): the HUD icons on the phone (tools\hud\phone_hud.py)
$KitScripts += @('tools\hud\phone_hud.py', 'tools\hud\build_hud_assets.py', 'tools\hud\ui_archive.py')

# The parts of the HUD icons that do not depend on the game (tools\hud\hud_prebuilt.py, with the venv of this PC: numpy,
# Pillow), made again only when their inputs change (cached in <root>\_android\hud_prebuilt). '' when they could not be
# made (the APK is still built: the phone then makes only what needs no prebuilt file).
function KitHudPrebuilt([string]$root) {
    $py = @((Under $root 'framework\private\venv\Scripts\python.exe'), (Under $root 'framework/private/venv/bin/python')) |
          Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $py) { Warn 'no venv python (framework\private\venv): the HUD icons that do not depend on the game are not in the kit'; return '' }
    $cache = Under $root '_android\hud_prebuilt'
    $inputs = @((Under $root 'utils\hud_sliced'), (Under $root 'utils\KeyboardButtons'), (Under $root 'resources\fonts'))
    $ids = @($inputs | ForEach-Object { if (Test-Path -LiteralPath $_) { TreeId $_ } else { 'none' } }) -join ' '
    $ids += ' ' + ((Get-ChildItem -LiteralPath (Under $root 'tools\hud') -Filter '*.py' -File | Sort-Object Name |   # the scripts, not their caches
                    ForEach-Object { $_.Name + ':' + (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash }) -join ',')
    $stampFile = Join-Path $cache '.inputs'
    if ((Test-Path -LiteralPath $stampFile) -and ([IO.File]::ReadAllText($stampFile).Trim() -eq $ids)) { return $cache }
    Info 'HUD icons that do not depend on the game (tools\hud\hud_prebuilt.py; about a minute)'
    if (Test-Path -LiteralPath $cache) { Remove-Item -LiteralPath $cache -Recurse -Force }
    $prevBytecode = $env:PYTHONDONTWRITEBYTECODE
    $env:PYTHONDONTWRITEBYTECODE = '1'   # no __pycache__ left in tools\hud
    try { & $py (Under $root 'tools\hud\hud_prebuilt.py') --root $root --out $cache | Out-Host }   # shown, not returned
    finally { if ($null -eq $prevBytecode) { Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue } else { $env:PYTHONDONTWRITEBYTECODE = $prevBytecode } }
    if ($LASTEXITCODE -ne 0) { Warn "hud_prebuilt.py failed (code $LASTEXITCODE): the HUD icons that do not depend on the game are not in the kit"; return '' }
    [IO.File]::WriteAllText($stampFile, $ids)
    return $cache
}

# SHA-256 (16 hex digits) of every file under $dir: relative path (with /) + content, in ordinal order of the paths.
function TreeId([string]$dir) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $base = [IO.Path]::GetFullPath($dir).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    $files = @(Get-ChildItem -LiteralPath $dir -Recurse -File | Where-Object { $_.Name -ne '.stage_stamp' } |
               ForEach-Object { $_.FullName.Substring($base.Length).Replace('\', '/') })
    [Array]::Sort($files, [StringComparer]::Ordinal)
    $buf = New-Object byte[] (1MB)
    foreach ($rel in $files) {
        $name = [Text.Encoding]::UTF8.GetBytes($rel + "`n")
        [void]$sha.TransformBlock($name, 0, $name.Length, $null, 0)
        $fs = [IO.File]::OpenRead((Join-Path $base $rel))
        try { while (($n = $fs.Read($buf, 0, $buf.Length)) -gt 0) { [void]$sha.TransformBlock($buf, 0, $n, $null, 0) } } finally { $fs.Dispose() }
    }
    [void]$sha.TransformFinalBlock((New-Object byte[] 0), 0, 0)
    return (-join ($sha.Hash | ForEach-Object { $_.ToString('x2') })).Substring(0, 16)
}

function TreeStats([string]$dir) {
    $files = @(Get-ChildItem -LiteralPath $dir -Recurse -File | Where-Object { $_.Name -ne '.stage_stamp' })
    $bytes = [int64]0
    foreach ($f in $files) { $bytes += $f.Length }
    return @{ Files = $files.Count; Bytes = $bytes }
}

function CopyInto([string]$src, [string]$dst) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $dst) -Force | Out-Null
    Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
}

# A stamp file: the text of what a staged part was made from. Equal -> the part is kept.
function StampOk([string]$dir, [string]$text) {
    $f = Join-Path $dir '.stage_stamp'
    return (Test-Path -LiteralPath $f) -and ([IO.File]::ReadAllText($f) -eq $text)
}
function StampSet([string]$dir, [string]$text) { [IO.File]::WriteAllText((Join-Path $dir '.stage_stamp'), $text) }

# Checks the kit and the pack, builds tsuki_run, stages the four parts and writes the manifest. Returns
# @{ Libs = @(@{ File; Name }), Stage = <folder whose kit\ goes to assets/kit>, Summary = text }.
function KitPrepare([string]$root, [string]$kitDir, [string]$llvm, [string]$apkVersion) {
    if (-not $kitDir) { $kitDir = Under $root '_prepare\android-kit' }
    $kitJson = Join-Path $kitDir 'kit.json'
    if (-not (Test-Path -LiteralPath $kitJson)) {
        Fail "no recompilation kit in $kitDir (kit.json): make it with tools\dev\build_android_kit.ps1, or pass -KitDir <folder>"
    }
    $kit = Get-Content -LiteralPath $kitJson -Raw | ConvertFrom-Json
    $libs = @()
    foreach ($t in @('llvm', 'python', 'harness')) {
        $f = Under $kitDir "lib\arm64-v8a\libtsuki_$t.so"
        if (-not (Test-Path -LiteralPath $f)) { Fail "the kit in $kitDir is incomplete: $f is missing" }
        $libs += @{ File = $f; Name = "libtsuki_$t.so" }
    }
    foreach ($d in @('assets\python', 'assets\clang')) {
        if (-not (Test-Path -LiteralPath (Under $kitDir $d))) { Fail "the kit in $kitDir is incomplete: $d is missing" }
    }
    Info "kit $($kit.kit_version) (id $($kit.id)): clang $($kit.llvm), Python $($kit.python), NDK $($kit.ndk)"

    # the pack: the one build_game.ps1 uses (downloaded there, or made with tools\dev\build_android_pack.ps1)
    $packDir = Under $root '_prepare\android-pack'
    $pjFile = Join-Path $packDir 'pack.json'
    if (-not (Test-Path -LiteralPath $pjFile)) {
        Fail "no Android pack in ${packDir}: tools\android\build_game.ps1 -Edition global downloads it (or make it with tools\dev\build_android_pack.ps1)"
    }
    $pj = Get-Content -LiteralPath $pjFile -Raw | ConvertFrom-Json
    if ("$($pj.headers)" -ne (HeadersFingerprint $root)) {
        Fail ('the Android pack in ' + $packDir + ' was made for other runtime headers (framework\runtime\include\nx) than this ' +
              'copy of the repo: the phone could not build the game with it (delete it and run tools\android\build_game.ps1 to get the published one)')
    }
    Info "Android pack v$($pj.version) (NDK $($pj.ndk); editions $(@($pj.editions) -join ', '))"

    $stage = Under $root '_android\kit_stage'
    $kitStage = Join-Path $stage 'kit'
    New-Item -ItemType Directory -Path $kitStage -Force | Out-Null

    # tsuki_run: plain C with the NDK's clang, an executable (PIE) with 16 KB pages
    $run = Join-Path $stage 'libtsuki_run.so'
    RunNative (Under $llvm "clang$Exe") @('--target=aarch64-linux-android30', '-O2', '-Wall', '-Wextra', '-fPIE', '-pie',
        '-Wl,-z,max-page-size=16384', '-o', $run, (Under $root 'android\recomp\tsuki_run.c')) 'clang (libtsuki_run.so)'
    RunNative (Under $llvm "llvm-strip$Exe") @('--strip-all', $run) 'llvm-strip (tsuki_run)'
    $libs = @(@{ File = $run; Name = 'libtsuki_run.so' }) + $libs
    # AP_ANDROID_PHONE_HUD: libtsuki_hud.so (android\recomp\hud_ops.c), loaded by tools\hud\phone_hud.py with ctypes.
    # No fused multiply-add: the same float roundings as the numpy code of tools\hud.
    $hud = Join-Path $stage 'libtsuki_hud.so'
    RunNative (Under $llvm "clang$Exe") @('--target=aarch64-linux-android30', '-O2', '-Wall', '-Wextra', '-ffp-contract=off', '-fPIC',
        '-shared', '-Wl,-z,max-page-size=16384', '-Wl,--build-id=sha1', '-o', $hud, (Under $root 'android\recomp\hud_ops.c'), '-lm') 'clang (libtsuki_hud.so)'
    RunNative (Under $llvm "llvm-strip$Exe") @('--strip-unneeded', $hud) 'llvm-strip (libtsuki_hud.so)'
    $libs += @{ File = $hud; Name = 'libtsuki_hud.so' }

    # ---- tools: the kit's assets as they are
    $p = Join-Path $kitStage 'tools'
    $stampText = "kit $($kit.id)"
    if (-not (StampOk $p $stampText)) {
        Info 'staging the kit (Python, clang headers)'
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
        New-Item -ItemType Directory -Path $p -Force | Out-Null
        CopyInto (Under $kitDir 'assets\python') (Join-Path $p 'python')
        CopyInto (Under $kitDir 'assets\clang') (Join-Path $p 'clang')
        CopyInto (Under $kitDir 'licenses') (Join-Path $p 'licenses')
        StampSet $p $stampText
    }

    # ---- pack: without debug information (llvm-strip --strip-debug keeps every symbol: links the same)
    $p = Join-Path $kitStage 'pack'
    $listing = (@(Get-ChildItem -LiteralPath $packDir -Recurse -File | Sort-Object FullName |
                  ForEach-Object { "$($_.FullName.Substring($packDir.Length))|$($_.Length)|$($_.LastWriteTimeUtc.Ticks)" })) -join ';'
    $sha = [Security.Cryptography.SHA256]::Create()
    $stampText = "pack $(FileSha256 $pjFile) " + (-join ($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($listing)) | ForEach-Object { $_.ToString('x2') }))
    if (-not (StampOk $p $stampText)) {
        Info 'staging the Android pack without debug information'
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
        New-Item -ItemType Directory -Path $p -Force | Out-Null
        Copy-Item -LiteralPath $pjFile -Destination (Join-Path $p 'pack.json')
        CopyInto (Under $packDir 'sysroot\usr\include') (Under $p 'sysroot\usr\include')
        $api = Under $packDir 'sysroot\usr\lib\aarch64-linux-android\30'
        $apiOut = Under $p 'sysroot\usr\lib\aarch64-linux-android\30'
        New-Item -ItemType Directory -Path $apiOut -Force | Out-Null
        foreach ($f in $KitSysrootLibs) {
            if (-not (Test-Path -LiteralPath (Join-Path $api $f))) { Fail "the pack has no $f in $api" }
            Copy-Item -LiteralPath (Join-Path $api $f) -Destination (Join-Path $apiOut $f)
        }
        $strip = Under $llvm "llvm-strip$Exe"
        $archives = @()
        foreach ($a in @('sysroot\usr\lib\aarch64-linux-android\libc++_static.a', 'sysroot\usr\lib\aarch64-linux-android\libc++abi.a')) { $archives += $a }
        foreach ($d in @('clangrt', 'deps\lib', 'runtime')) {
            foreach ($f in @(Get-ChildItem -LiteralPath (Under $packDir $d) -Recurse -File -Filter '*.a')) {
                $archives += $f.FullName.Substring($packDir.Length + 1)
            }
        }
        foreach ($a in $archives) {
            $out = Under $p $a
            New-Item -ItemType Directory -Path (Split-Path -Parent $out) -Force | Out-Null
            RunNative $strip @('--strip-debug', '-o', $out, (Under $packDir $a)) "llvm-strip ($a)"
        }
        foreach ($d in @('deps\licenses', 'licenses')) {
            if (Test-Path -LiteralPath (Under $packDir $d)) { CopyInto (Under $packDir $d) (Under $p $d) }
        }
        StampSet $p $stampText
    }

    # ---- scripts and probe: always from this copy of the repo (small)
    $p = Join-Path $kitStage 'scripts'
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
    foreach ($s in $KitScripts) {
        $src = Under $root $s
        if (-not (Test-Path -LiteralPath $src)) { Fail "missing $src (the recompilation on the phone needs it)" }
        CopyInto $src (Under $p $s)
    }
    $hudPre = KitHudPrebuilt $root   # AP_ANDROID_PHONE_HUD: scripts\hud_prebuilt
    if ($hudPre) {
        New-Item -ItemType Directory -Path (Under $p 'hud_prebuilt') -Force | Out-Null
        foreach ($f in @(Get-ChildItem -LiteralPath $hudPre -File | Where-Object { $_.Name -ne '.inputs' })) {
            Copy-Item -LiteralPath $f.FullName -Destination (Under $p "hud_prebuilt\$($f.Name)")
        }
    }
    Get-ChildItem -LiteralPath $p -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
    $p = Join-Path $kitStage 'probe'   # AP_ANDROID_HOME_TIDY: the check is gone; an old staged copy is removed
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }

    # ---- the manifest (ids, sizes) the app reads to unpack
    $parts = @()
    foreach ($name in @('tools', 'pack', 'scripts')) {   # AP_ANDROID_HOME_TIDY: no 'probe'
        $d = Join-Path $kitStage $name
        $st = TreeStats $d
        $parts += [ordered]@{ name = $name; id = (TreeId $d); files = $st.Files; bytes = $st.Bytes }
    }
    $manifest = [ordered]@{
        format = 1
        apk_version = $apkVersion
        kit = $kit
        pack = [ordered]@{ version = "$($pj.version)"; ndk = "$($pj.ndk)"; headers = "$($pj.headers)"; editions = @($pj.editions) }
        parts = $parts
    }
    [IO.File]::WriteAllText((Join-Path $kitStage 'manifest.json'), ($manifest | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding($false)))
    $total = [int64]0
    foreach ($x in $parts) { $total += $x.bytes }
    $exeBytes = [int64]0
    foreach ($l in $libs) { $exeBytes += (Get-Item -LiteralPath $l.File).Length }
    $summary = ('executables {0} MB, files {1} MB ({2})' -f (MB $exeBytes), (MB $total),
                (($parts | ForEach-Object { '{0} {1} MB' -f $_.name, (MB $_.bytes) }) -join ', '))
    Info "kit for the APK: $summary"
    return @{ Libs = $libs; Stage = $kitStage; Summary = $summary }
}

# The APK with the kit: a copy of $base with the kit's entries added in Update mode, which keeps every entry already in
# $base exactly as it was. That matters for resources.arsc: Android (targetSdk 30+) only installs an APK whose
# resources.arsc is STORED (aapt2 writes it so); rewriting it with .NET's 'NoCompression' would not do, because .NET
# Framework (Windows PowerShell 5.1) still writes such an entry as Deflate. Update mode keeps the new entries in memory
# until the end (a few hundred MB on the PC).
function KitApk([string]$base, [string]$out, $prep) {
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    Copy-Item -LiteralPath $base -Destination $out -Force
    $zip = [IO.Compression.ZipFile]::Open($out, 'Update')
    try {
        foreach ($l in $prep.Libs) {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $l.File, "lib/arm64-v8a/$($l.Name)", 'Optimal')
        }
        $base2 = [IO.Path]::GetFullPath($prep.Stage).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
        foreach ($f in @(Get-ChildItem -LiteralPath $prep.Stage -Recurse -File)) {
            if ($f.Name -eq '.stage_stamp') { continue }
            $rel = $f.FullName.Substring($base2.Length).Replace('\', '/')
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $f.FullName, "assets/kit/$rel", 'Optimal')
        }
    } finally { $zip.Dispose() }
    # resources.arsc must still be stored: an APK Android refuses to install is better caught here
    $check = [IO.Compression.ZipFile]::OpenRead($out)
    try {
        $arsc = $check.GetEntry('resources.arsc')
        if ($arsc -and $arsc.CompressedLength -ne $arsc.Length) {
            Fail 'resources.arsc ended up compressed in the APK with the kit (Android would refuse to install it)'
        }
    } finally { $check.Dispose() }
}