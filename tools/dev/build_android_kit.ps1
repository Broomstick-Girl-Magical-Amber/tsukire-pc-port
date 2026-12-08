# build_android_kit.ps1 - MAINTAINER: builds the recompilation kit of the Android app (the tools the phone runs to
# recompile the game by itself: clang + lld, Python with capstone/pycryptodome/lz4 and the shader harness, all built
# for Android; nothing of the game) in a Docker container, with tools/dev/android_kit/build_kit.sh.
# The player never runs this: the kit goes inside the published APK (tools\android\build_apk.ps1 -Kit).
#
#   .\tools\dev\build_android_kit.ps1                      # everything that is missing or changed
#   .\tools\dev\build_android_kit.ps1 -Version 1.3.0       # the version written in kit.json
#   .\tools\dev\build_android_kit.ps1 -Only python         # one part (llvm | python | harness | assemble)
#   .\tools\dev\build_android_kit.ps1 -Clean               # starts over (keeps the downloads)
#   .\tools\dev\build_android_kit.ps1 -RebuildImage        # rebuilds the container image (new SDK/NDK/.NET)
#   Linux: bash tools/dev/build_android_kit.sh (same options, in the build_kit.sh style: --version, --only, ...)
#
# Needs Docker (on Windows: Docker Desktop with Linux containers and ~40 GB free for its disk). The build happens in a
# Docker volume (tsukire-android-kit-work: fast, and it keeps LLVM's build for the next run); the repo is mounted read
# only; the result goes to <root>\_prepare\android-kit (kit.json, lib\arm64-v8a\*.so, assets\, licenses\).
# The first run builds the image (~6 GB download) and LLVM (the long part); later runs only redo what changed.
param(
    [string]$Version = 'dev',
    [ValidateSet('llvm', 'python', 'harness', 'assemble')][string[]]$Only = @(),
    [int]$Jobs = 0,
    [switch]$Clean,
    [switch]$RebuildImage,
    [string]$Root
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
. (Join-Path (Join-Path (Split-Path -Parent $PSScriptRoot) 'android') 'android_common.ps1')

$Volume = 'tsukire-android-kit-work'

try {
    $Root = FindRoot $Root
    $kitSrc = Under $Root 'tools\dev\android_kit'
    $prepare = Under $Root '_prepare'
    New-Item -ItemType Directory -Path $prepare -Force | Out-Null

    Step 'Android recompilation kit (Docker)'
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Fail 'docker not found: install Docker Desktop (Linux containers) and start it' }
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $os = (& docker version --format '{{.Server.Os}}' 2>&1 | Out-String).Trim(); $code = $LASTEXITCODE } finally { $ErrorActionPreference = $old }
    if ($code -or $os -ne 'linux') { Fail "Docker is not running with Linux containers ($os): start Docker Desktop (and switch to Linux containers)" }

    # the image: named after the Dockerfile's hash, so a changed Dockerfile makes a new one
    $hash = (FileSha256 (Join-Path $kitSrc 'Dockerfile')).Substring(0, 12)
    $image = "tsukire-android-kit:$hash"
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & docker image inspect $image 2>&1 | Out-Null; $have = -not $LASTEXITCODE } finally { $ErrorActionPreference = $old }
    if ($RebuildImage -or -not $have) {
        Info "building the image $image (once: Android SDK tools, NDKs, .NET SDK)"
        $argv = @('build', '-t', $image, '-f', (Join-Path $kitSrc 'Dockerfile'))
        if ($RebuildImage) { $argv += '--no-cache' }
        RunNative 'docker' ($argv + @($kitSrc)) 'docker build'
    } else { Info "image $image" }

    # build_kit.sh is run from a copy with LF line ends (a repo checked out with CRLF would break bash)
    $args2 = @('--repo', '/repo', '--work', '/work', '--out', '/prepare/android-kit', '--version', $Version)
    if ($Jobs -gt 0) { $args2 += @('--jobs', "$Jobs") }
    foreach ($o in $Only) { $args2 += @('--only', $o) }
    if ($Clean) { $args2 += '--clean' }
    $inner = "tr -d '\r' < /repo/tools/dev/android_kit/build_kit.sh > /tmp/build_kit.sh && bash /tmp/build_kit.sh " + ($args2 -join ' ')
    $run = @('run', '--rm', '-t',
             '--mount', "type=bind,source=$Root,target=/repo,readonly",
             '--mount', "type=bind,source=$prepare,target=/prepare",
             '--mount', "type=volume,source=$Volume,target=/work",
             $image, 'bash', '-c', $inner)
    Info "docker volume $Volume (the build: delete it with 'docker volume rm $Volume' to free its space)"
    RunNative 'docker' $run 'build_kit.sh (in the container)'
    $kitJson = Under $prepare 'android-kit\kit.json'
    if (-not (Test-Path -LiteralPath $kitJson)) {
        if ($Only.Count -and -not ($Only -contains 'assemble')) { Write-Host ''; Write-Host 'Done (the kit is assembled when every part is built).'; exit 0 }
        Fail "the container finished without $kitJson"
    }
    Write-Host ''
    Write-Host "Done: $(Split-Path -Parent $kitJson). Next: tools\android\build_apk.ps1 -Kit"
    exit 0
} catch {
    Write-Host ''
    Write-Host "ERROR in build_android_kit: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
