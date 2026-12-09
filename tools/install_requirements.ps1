# install_requirements.ps1 - Gets a Windows PC ready to recompile Tsukihime (both editions) with recomp_tsukihime.ps1.
# On Linux it is launched by tools/linux/install_requirements_linux.sh (PowerShell 7): same steps, with the Linux tools
# defined in tools/linux/install_requirements_linux.ps1 (tarballs with a fixed SHA-256, xwin) and the Windows exe
# cross-compiled.
#
# Before: clone the port repo into <root> (it includes framework\). This script does not clone.
#   powershell -ExecutionPolicy Bypass -File <root>\tools\install_requirements.ps1    # the root is the folder above tools\
#   .\install_requirements.ps1 -Root <clone-dir>           # only if the script is somewhere else
#   .\install_requirements.ps1 -Check                  # only checks: installs nothing, clones nothing, creates nothing
#   .\install_requirements.ps1 -From 5                 # resume (each step checks its own part again)
#   .\install_requirements.ps1 -CrossRecomp            # at the end, recomp_tsukihime.ps1 -From 0 -To 0 of the chosen editions
#   .\install_requirements.ps1 -Recomp -Edition global # AP_INSTALL_FLOW: tools + recompile that edition in ONE run
#       checks keys + dump first (read only), extracts and translates shaders BEFORE vcpkg, builds after it;
#       needs -Edition global|japan|both (one dump per edition in the root, or -InputFile / -Keys as in recomp_tsukihime.ps1)
#   Every run prints the time of each step and appends it to <root>\_prepare\step_times.log
#   .\install_requirements.ps1 -Edition global         # only one edition (global | japan | both): space, cross check and summary
#   .\install_requirements.ps1 -VcpkgCache D:\vcpkgbin # vcpkg binary cache (another copy of %LOCALAPPDATA%\vcpkg\archives)
#   .\install_requirements.ps1 -Toolchain xwin         # AP_TOOLCHAIN_XWIN: no VS Build Tools (tools\internal\install_requirements_xwin.ps1):
#       clang-cl + xwin + the prebuilt pack of tools\internal\prebuilt.json, per user, no administrator. -Toolchain auto (the
#       default) uses it when prebuilt.json has the pack; -Toolchain vs = VS Build Tools, .NET, Vulkan SDK and vcpkg as before
#
# Steps (if what the step does is already there and meets the rule, it is skipped):
#   0 precheck       Windows, PowerShell, winget, network, space; status of each tool
#                    (if winget is missing, step 1 or 2 installs it: App Installer per user, no Store or administrator)
#   1 system         VS Build Tools (C++), LLVM, CMake, Git, .NET SDK 10, Vulkan SDK  -> ONE single UAC for everything
#   2 user           Python 3.12 and Ninja (no administrator)
#   3 repo           checks the already cloned port repo (origin, branch, uncommitted changes) and that framework\ is inside
#   4 vcpkg          clone at the reference commit + bootstrap
#   5 libraries      prebuilt FFmpeg 9.0 LGPL from BtbN (fixed SHA-256, to _prepare\ffmpeg; AP_FFMPEG_PREBUILT) and
#                    vcpkg install opus libjpeg-turbo libpng zlib sdl3 (x64-windows Release only)
#   6 venv           framework\private\venv with tools\requirements.txt (exact versions)
#   7 nsextract      dotnet build tools\nsextract (C#, LibHac from NuGet): the extractor recomp_tsukihime.ps1 uses (AP_DROP_UNUSED)
#   8 ryubing        private\third_party\ryubing (Codeberg tarball, verified tree) + spirv_harness
#   9 gpu            Vulkan 1.1 or newer (warning only; without 1.3's dynamicRendering the game uses render pass objects)
#  10 cross check    recomp_tsukihime.ps1 -From 0 -To 0 (only with -CrossRecomp)
#  11 summary        what is ready, what is left to do by hand and the recomp_tsukihime.ps1 command
#
# After: keys in <root>\data\prod.keys and the .xci/.nsp of each edition in <root>\ (which one is which does not matter).
# Rules: does not read, copy or print prod.keys (it only checks whether the file exists); does not download dumps or
# anything of the game; does not modify the framework or Wonder (it creates the venv, extracts ryubing into private\ and
# builds the harness, which leaves its output in private\build). What is installed with a version that does not meet
# the rule is reported and not replaced without asking (-NonInteractive: does not ask and fails).
# Log in <root>\_prepare\install_requirements_<date>.log.
param(
    [string]$Root = '',
    [ValidateRange(0, 11)][int]$From = 0,
    [ValidateRange(0, 11)][int]$To = 11,
    [switch]$Check,
    [switch]$NonInteractive,
    [switch]$AssumeYes,   # AP_INSTALL_YES: answer yes to every question (replace/move what does not match), except the Microsoft license
    [switch]$CrossRecomp,
    [switch]$Recomp,
    [string]$InputFile = '',
    [string]$Keys = '',
    [switch]$Extract,   # AP_ROMFS_DIRECT: passed to recomp_tsukihime.ps1 (-Recomp): full extraction of the RomFS
    [switch]$TrimXci,   # AP_ROMFS_DIRECT: passed to recomp_tsukihime.ps1 (-Recomp): trim the 0xFF padding of the .xci
    [switch]$AcceptLicense,   # AP_ASK_FIRST: accept the Microsoft license of the Windows CRT/SDK (xwin) without asking
    [string]$Vcpkg = 'C:\dev\vcpkg',
    # AP_DROP_UNUSED: -NstoolFrom removed
    [ValidateSet('global', 'japan', 'both')][string]$Edition = 'both',
    [switch]$VcpkgWithDebug,
    [string]$VcpkgCache = '',
    # Linux: versions of the MSVC CRT/STL and of the Windows SDK that xwin downloads (those of the reference PC:
    # VCToolsVersion 14.51.36231 -> 14.51, WindowsSDKVersion 10.0.26100.0 -> 10.0.26100). Not used on Windows.
    [string]$XwinCrt = '14.51',
    [string]$XwinSdk = '10.0.26100',
    # internal: the elevated instance that does step 1, and the tests
    [switch]$AdminOnly,
    [string]$List = '',
    [string]$ResultFile = '',
    [switch]$FunctionsOnly,
    # AP_INSTALL_PARALLEL (internal): -AdminChild = one tool installed in parallel by the elevated instance;
    # -Worker = step 5 in the background (StartVcpkgWorker)
    [switch]$AdminChild,
    [switch]$Worker,
    # AP_TOOLCHAIN_XWIN: auto | xwin | vs (see above); -Chain is internal (one chain of step 1 in the xwin flow)
    [ValidateSet('auto', 'xwin', 'vs')][string]$Toolchain = 'auto',
    [string]$Chain = '',
    # AP_LINUX_TARGET (apply_linux_target.py), Linux only: what step 9 of recomp builds. windows (the default) = the exe,
    # cross-compiled with clang-cl + xwin and played with Proton; linux = a native x86_64 binary (no xwin, no Microsoft license)
    [ValidateSet('windows', 'linux')][string]$Target = 'windows'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2
$ProgressPreference = 'SilentlyContinue'   # the Invoke-WebRequest progress bar of PowerShell 5.1 makes downloads very slow
$EditionGiven = $PSBoundParameters.ContainsKey('Edition')   # AP_INSTALL_FLOW

# ---------------------------------------------------------------------------------------------- references
# Versions of the reference PC (2026-10-19). Pin = the one installed; Meets = what is accepted if already present.
$ToolSpecs = [ordered]@{
    vs     = @{ Name = 'VS Build Tools (C++)'; Admin = $true; Winget = 'Microsoft.VisualStudio.BuildTools'; Pin = ''
                Rule = '17.x or 18.x with VC.Tools x64 (reference 18.9)'; Detect = 'DetectVS'; Meets = { param($v) $v.Major -ge 17 }
                Override = '--quiet --wait --norestart --nocache --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --add Microsoft.VisualStudio.Component.VC.CMake.Project --remove Microsoft.VisualStudio.Component.VC.ASAN --remove Microsoft.VisualStudio.Component.TestTools.BuildTools --remove Microsoft.VisualStudio.Component.Vcpkg' }   # AP_INSTALL_IO: --remove of 3 recommended components nothing here uses   # AP_CMAKE_FROM_VS: its CMake is used
    llvm   = @{ Name = 'LLVM (clang-cl)'; Admin = $true; Winget = 'LLVM.LLVM'; Pin = '23.1.3'
                Rule = '23.x'; Detect = 'DetectLLVM'; Meets = { param($v) $v.Major -eq 23 } }
    cmake  = @{ Name = 'CMake'; Admin = $true; Winget = 'Kitware.CMake'; Pin = '4.4.4'
                Rule = '4.x'; Detect = 'DetectCMake'; Meets = { param($v) $v.Major -eq 4 } }
    git    = @{ Name = 'Git'; Admin = $true; Winget = 'Git.Git'; Pin = '2.55.0.3'
                Rule = '>= 2.40'; Detect = 'DetectGit'; Meets = { param($v) $v -ge [version]'2.40' } }
    dotnet = @{ Name = '.NET SDK'; Admin = $true; Winget = 'Microsoft.DotNet.SDK.10'; Pin = '10.0.401'
                Rule = '10.0.x'; Detect = 'DetectDotnet'; Meets = { param($v) $v.Major -eq 10 -and $v.Minor -eq 0 } }
    vulkan = @{ Name = 'Vulkan SDK (spirv-val)'; Admin = $true; Winget = ''; Pin = '1.4.363.0'
                Rule = '>= 1.3.250 with Bin\spirv-val.exe'; Detect = 'DetectVulkan'; Meets = { param($v) $v -ge [version]'1.3.250' } }
    python = @{ Name = 'Python'; Admin = $false; Winget = 'Python.Python.3.12'; Pin = '3.12.10'; Scope = 'user'
                Rule = '3.12.x (the venv one)'; Detect = 'DetectPython'; Meets = { param($v) $v.Major -eq 3 -and $v.Minor -eq 12 } }
    ninja  = @{ Name = 'Ninja'; Admin = $false; Winget = 'Ninja-build.Ninja'; Pin = '1.13.2'
                Rule = '>= 1.11'; Detect = 'DetectNinja'; Meets = { param($v) $v -ge [version]'1.11' } }
}
$VcpkgCommit = 'bf19794383e8fb95eba5aa553235bc8ec2271688'
$VcpkgPorts = @('opus', 'libjpeg-turbo', 'libpng', 'zlib', 'sdl3')
# AP_FFMPEG_PREBUILT (apply_ffmpeg_prebuilt.py): FFmpeg is not built by vcpkg any more. FFmpeg 9.0 LGPL "shared" build of BtbN
# (include, lib\*.lib, bin\*.dll), month-end autobuild 2026-09-30 (BtbN keeps those for two years), n9.0.2 like the vcpkg
# reference commit. SHA-256 of the winget manifest BtbN.FFmpeg.LGPL.Shared.9.0 9.0.2-20260930 (also measured on the zip).
$FfmpegUrl = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-09-30-13-08/ffmpeg-n9.0.2-17-g2a571b6068-win64-lgpl-shared-9.0.zip'
$FfmpegSha256 = '7157177B8A6CB2174C1650BA8C71B363F2C78CBA5330F88C4C02CF5B2B880646'
$FfmpegDirName = 'ffmpeg-n9.0.2-17-g2a571b6068-win64-lgpl-shared-9.0'
$FfmpegLibs = @('avcodec', 'avformat', 'avutil', 'swscale', 'swresample')
$FfmpegDlls = @('avcodec-63.dll', 'avformat-63.dll', 'avutil-61.dll', 'swscale-10.dll', 'swresample-7.dll')
$VcpkgRepo = 'https://github.com/microsoft/vcpkg.git'
# AP_DROP_UNUSED: $NstoolTag / $NstoolSha256 removed
$RyubingUrl = 'https://codeberg.org/Software_arch/Ryubing/archive/a82350bb77.tar.gz'
# Ryubing tree of the reference PC: "path  SHA256" per file (without the bin\ and obj\ the build leaves), ordinal order,
# separated by LF, final LF; SHA-256 of that text in UTF-8.
$RyubingFiles = 4310
$RyubingHash = '20D9B5394F6B24316980BE1870ED22375CF684C88ADBB1D8782083F2905D8D8F'
# Space in the root per edition (romfs + exefs + gen + analysis + build; recomp first extracts the dump). Estimate:
# calibrate with what data\tsuki_global and data\tsuki + framework\build\<edition> take on the reference PC.
# Root drive (measured 2026-10-22): what stays per edition (extract\romfs + exefs, gen, analysis, build) plus, once,
# what step 2 of recomp uses while it extracts one edition (encrypted container/NCA, deleted at the end). The dumps are not
# counted: they can be elsewhere (-InputFile); in the root, add their size (recomp never deletes them).
$SpacePerEdition = @{ global = 24GB; japan = 22GB }
# AP_ROMFS_DIRECT: without -Extract the RomFS is not extracted (the game reads it from the dump): exefs, gen, analysis,
# build and the RomFS files of the build (romfs_build) only
if (-not $Extract) { $SpacePerEdition = @{ global = 3GB; japan = 3GB } }
$SpaceExtract = 2GB   # AP_DROP_UNUSED: was 24 GB, the intermediate NCA of nstool; nsextract writes only exefs + romfs (counted above)
$SpaceC = @{ WithDebug = 25GB; ReleaseOnly = 18GB }   # VS Build Tools, SDKs, vcpkg with ffmpeg (buildtrees during the build)
$WingetStore = 'https://apps.microsoft.com/detail/9NBLGGH4NNS1'   # App Installer (winget), Microsoft Store

# ---------------------------------------------------------------------------------------------- utilities
$Sep = [IO.Path]::DirectorySeparatorChar
$OnWindows = ($env:OS -eq 'Windows_NT')
$OnLinux = [bool]((Test-Path variable:IsLinux) -and $IsLinux)   # PowerShell 7 on Linux (in 5.1 the variable does not exist)
# AP_LINUX_TARGET: -Target linux = native Linux build: FFmpeg of BtbN for linux64 and vcpkg x64-linux (static, Release
# only), no xwin. The FFmpeg folder has another name than the Windows one: both can be in _prepare/ffmpeg.
$NativeLinux = $OnLinux -and $Target -eq 'linux'
if ($Target -eq 'linux' -and -not $OnLinux) { Write-Host 'ERROR: -Target linux is for Linux (tools/linux/install_requirements_linux.sh)' -ForegroundColor Red; exit 1 }
if ($NativeLinux) {
    # same BtbN autobuild and FFmpeg version as Windows; SHA-256 of its checksums.sha256 (also measured on the file)
    $FfmpegUrl = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-09-30-13-08/ffmpeg-n9.0.2-17-g2a571b6068-linux64-lgpl-shared-9.0.tar.xz'
    $FfmpegSha256 = '7A1BA2AF36E5BEEB98151E766A903B1D115F2206A86571F17F873CD7292C424F'
    $FfmpegDirName = 'ffmpeg-n9.0.2-17-g2a571b6068-linux64-lgpl-shared-9.0'
    # SDL3 with its Vulkan surface (SDL_Vulkan_*), X11 and Wayland; without the default ibus feature (it builds dbus)
    $VcpkgPorts = @('opus', 'libjpeg-turbo', 'libpng', 'zlib', 'sdl3[core,vulkan,x11,wayland]')
}
function VcpkgTriplet { if ($NativeLinux) { 'x64-linux' } else { 'x64-windows' } }
# The overlay triplet of -Target linux (_prepare/triplets-linux/x64-linux.cmake): the stock x64-linux (static) with Release
# only and, for sdl3, back on what its port turns off on purpose ("prevent host-installed Unix libraries from changing
# SDL's capabilities"): without PipeWire/PulseAudio SDL has no audio device at all (ALSA is not built either), without
# udev no controller hotplug, without libdecor no window frame on GNOME Wayland, without the X11 extensions no
# fullscreen modes, raw mouse or screensaver control. All of them are loaded at run time (SDL_DEPS_SHARED). The triplet
# options come after the port's ones: they win.
function NativeTripletText {
    $base = PathOf $Vcpkg 'triplets/x64-linux.cmake'
    if (-not (Test-Path -LiteralPath $base)) { Fail "$base does not exist" }
    $sdl = @('SDL_PIPEWIRE', 'SDL_PULSEAUDIO', 'SDL_LIBUDEV', 'SDL_WAYLAND_LIBDECOR', 'SDL_X11_XCURSOR', 'SDL_X11_XDBE', 'SDL_X11_XFIXES',
             'SDL_X11_XINPUT', 'SDL_X11_XRANDR', 'SDL_X11_XSHAPE', 'SDL_X11_XSCRNSAVER', 'SDL_X11_XSYNC', 'SDL_X11_XTEST') | ForEach-Object { "-D$_=ON" }
    return [IO.File]::ReadAllText($base).TrimEnd() + "`n`n# tsukihime (install_requirements.ps1 -Target linux): Release only`nset(VCPKG_BUILD_TYPE release)`n" +
           "# sdl3: audio (PipeWire, PulseAudio), udev, libdecor and the X11 extensions, which the port turns off`n" +
           "if(PORT STREQUAL `"sdl3`")`n    list(APPEND VCPKG_CMAKE_CONFIGURE_OPTIONS $($sdl -join ' '))`nendif()`n"
}
function PathOf([string]$base, [string]$rel) { Join-Path $base ($rel -replace '[\\/]', $Sep) }

$script:Problems = New-Object System.Collections.Generic.List[string]
$script:Done = New-Object System.Collections.Generic.List[string]
$script:CurrentStep = 0
$script:GpuOk = $null
function Step([int]$n, [string]$name) { Write-Host ''; Write-Host "== step $n`: $name" -ForegroundColor Cyan }
function Info([string]$t) { Write-Host "   $t" }
function Warn([string]$t) { Write-Host "   WARNING: $t" -ForegroundColor Yellow }
function Fail([string]$t) { throw $t }
# With -Check a problem is noted and the run goes on; otherwise the step fails.
function Problem([string]$t) {
    if ($Check) { $script:Problems.Add("step $($script:CurrentStep): $t"); Write-Host "   MISSING: $t" -ForegroundColor Yellow }
    else { Fail $t }
}
function Ask([string]$t) {
    # AP_INSTALL_YES: -AssumeYes says yes to everything but the Microsoft license (only -AcceptLicense or a typed y accept that)
    if ($AssumeYes -and $t -notmatch '^Do you accept the Microsoft license') { Info "$t -> yes (-AssumeYes)"; return $true }
    if ($NonInteractive) { Info "$t -> no (-NonInteractive)"; return $false }
    $r = Read-Host "   $t [y/N]"
    return ($r -match '^\s*(y|yes)\s*$')
}
function Quote([string]$a) { if ($a -match '[\s"]' -or $a -eq '') { '"' + $a.Replace('"', '\"') + '"' } else { $a } }
function Stamp { Get-Date -Format 'yyyyMMdd-HHmmss' }

# External program with the output captured (not shown).
function RunCapture([string]$exe, [string[]]$arguments) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $out = @(& $exe @arguments 2>&1 | ForEach-Object { "$_" }); $code = $LASTEXITCODE }
    catch { $out = @("$($_.Exception.Message)"); $code = -1 }
    finally { $ErrorActionPreference = $prev }
    if ($null -eq $code) { $code = 0 }
    return @{ Code = $code; Output = $out }
}
# External program with the output visible (and in the log): git clone, vcpkg, pip, dotnet build.
function Run([string]$exe, [string[]]$arguments, [string]$what) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $exe @arguments 2>&1 | ForEach-Object { Write-Host "     $_" }; $code = $LASTEXITCODE }
    finally { $ErrorActionPreference = $prev }
    if ($code -ne 0) { Fail "$what failed (code $code)" }
}
function ParseVersion([string]$s) {
    $m = [regex]::Match("$s", '\d+(\.\d+){1,3}')
    if (-not $m.Success) { return $null }
    return [version]$m.Value
}
function Sha256([string]$p) { (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash }
function Download([string]$url, [string]$dst, [int]$Retries = 0, [int]$TimeoutSec = 0) {   # AP_LINUX_POLISH: optional retries and timeout
    if ($OnWindows) { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 }
    Info "downloading $url"
    $tmp = "$dst.partial"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force }
    for ($attempt = 0; ; $attempt++) {
        try {
            if ($TimeoutSec -gt 0) { Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tmp -TimeoutSec $TimeoutSec }
            else { Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tmp }
            break
        } catch {
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
            if ($attempt -ge $Retries) { throw }
            Warn "download failed: $($_.Exception.Message). Attempt $($attempt + 2) of $($Retries + 1) in 5 s"
            Start-Sleep -Seconds 5
        }
    }
    Move-Item -LiteralPath $tmp -Destination $dst -Force
}
# AP_CLEAN_DOWNLOADS (apply_clean_downloads.py): an installer or archive kept in <root>\_prepare only to be reused is deleted once its
# step succeeded. Only inside $WorkDir; never fails the step; NX_KEEP_DOWNLOADS=1 keeps everything.
function CleanDownload([string]$p) {
    try {
        if ($env:NX_KEEP_DOWNLOADS -or -not $p -or -not (Test-Path -LiteralPath $p)) { return }
        $full = [IO.Path]::GetFullPath($p)
        $base = [IO.Path]::GetFullPath($WorkDir).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
        if (-not $full.StartsWith($base, [StringComparison]::OrdinalIgnoreCase)) { return }
        $mb = [double](@(Get-ChildItem -LiteralPath $full -Recurse -File -Force -ErrorAction SilentlyContinue) | Measure-Object Length -Sum).Sum / 1MB
        Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction Stop
        Info ('removed {0} ({1:N0} MB)' -f (Split-Path $full -Leaf), $mb)
    } catch { }
}
# AP_INSTALL_IO: tar.exe (bsdtar, System32 since Windows 10 1803) unpacks a zip much faster than Expand-Archive of
# Windows PowerShell 5.1; if it is missing or fails, Expand-Archive as before (and always on Linux).
function Unzip([string]$zip, [string]$dst) {
    $tar = if ($OnWindows) { "$env:SystemRoot\System32\tar.exe" } else { '' }
    if ($tar -and (Test-Path -LiteralPath $tar)) {
        New-Item -ItemType Directory -Path $dst -Force | Out-Null
        $r = RunCapture $tar @('-xf', $zip, '-C', $dst)
        if ($r.Code -eq 0) { return }
        Warn "tar.exe could not unpack $(Split-Path -Leaf $zip) ($($r.Output | Select-Object -Last 1)): .NET ZipFile"
        Remove-Item -LiteralPath $dst -Recurse -Force -ErrorAction SilentlyContinue
    }
    # AP_UNZIP_DOTNET: .NET directly instead of Expand-Archive (a background pwsh on Linux could not load the
    # Microsoft.PowerShell.Archive module, 2026-11-03). Overwrites like Expand-Archive -Force.
    Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Path $dst -Force | Out-Null
    $full = [IO.Path]::GetFullPath($dst)
    if ($PSVersionTable.PSVersion.Major -ge 6) { [IO.Compression.ZipFile]::ExtractToDirectory([IO.Path]::GetFullPath($zip), $full, $true); return }
    $za = [IO.Compression.ZipFile]::OpenRead([IO.Path]::GetFullPath($zip))   # Windows PowerShell 5.1: no overwrite overload
    try {
        foreach ($e in $za.Entries) {
            $out = [IO.Path]::GetFullPath((Join-Path $full $e.FullName))
            if (-not $out.StartsWith($full, [StringComparison]::OrdinalIgnoreCase)) { Fail "$(Split-Path -Leaf $zip): entry outside the folder ($($e.FullName))" }
            if ($e.FullName.EndsWith('/') -or $e.FullName.EndsWith('\')) { New-Item -ItemType Directory -Path $out -Force | Out-Null; continue }
            New-Item -ItemType Directory -Path (Split-Path -Parent $out) -Force | Out-Null
            [IO.Compression.ZipFileExtensions]::ExtractToFile($e, $out, $true)
        }
    } finally { $za.Dispose() }
}

function IsAdmin {
    if (-not $OnWindows) { return $false }
    try { return ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) }
    catch { return $false }
}
function Editions { if ($Edition -eq 'both') { @('global', 'japan') } else { @($Edition) } }
function NormalizeUrl([string]$u) { $u.Trim().TrimEnd('/').ToLower() -replace '\.git$', '' }

# PATH of this session: the Machine + User one from the registry (what the installers just left), plus the
# known folders of each tool, plus what the session already had. This way no new console is needed.
function RefreshEnv {
    if (-not $OnWindows) { return }
    $parts = New-Object System.Collections.Generic.List[string]
    foreach ($a in 'Machine', 'User') {
        $p = [Environment]::GetEnvironmentVariable('Path', $a)
        if ($p) { foreach ($x in $p -split ';') { if ($x) { $parts.Add([Environment]::ExpandEnvironmentVariables($x)) } } }
    }
    foreach ($x in @("$env:ProgramFiles\LLVM\bin", "$env:LOCALAPPDATA\Microsoft\WinGet\Links", "$env:ProgramFiles\CMake\bin",
                     "$env:ProgramFiles\Git\cmd", "$env:ProgramFiles\dotnet", "$env:LOCALAPPDATA\Microsoft\WindowsApps")) { if (Test-Path -LiteralPath $x) { $parts.Add($x) } }
    $vk = [Environment]::GetEnvironmentVariable('VULKAN_SDK', 'Machine')
    if ($vk) { $env:VULKAN_SDK = $vk; $parts.Add("$vk\Bin") }
    foreach ($x in $env:Path -split ';') { if ($x) { $parts.Add($x) } }
    $seen = @{}; $final = @()
    foreach ($x in $parts) { $k = $x.TrimEnd('\').ToLower(); if (-not $seen.ContainsKey($k)) { $seen[$k] = 1; $final += $x } }
    $env:Path = $final -join ';'
}

# ---------------------------------------------------------------------------------------------- detection
# Each Detect* returns @{ Version = [version]; Path; Text } or $null if it is not there.
function FirstThatRuns([string[]]$candidates, [string[]]$arguments, [string]$regex) {
    foreach ($c in $candidates) {
        if (-not $c) { continue }
        if (-not (Test-Path -LiteralPath $c)) { continue }
        $r = RunCapture $c $arguments
        if ($r.Code -ne 0) { continue }
        $m = [regex]::Match(($r.Output -join "`n"), $regex)
        if ($m.Success) { return @{ Version = (ParseVersion $m.Groups[1].Value); Path = $c; Text = $m.Groups[1].Value } }
    }
    return $null
}
function InPath([string]$name) {
    $c = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { return $c.Source } else { return $null }
}
function DetectVS {
    $vw = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    if (-not (Test-Path -LiteralPath $vw)) { return $null }
    $req = @('-products', '*', '-latest', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64')
    $p = (RunCapture $vw ($req + @('-property', 'installationPath'))).Output | Select-Object -First 1
    if ($p) {
        $v = (RunCapture $vw ($req + @('-property', 'installationVersion'))).Output | Select-Object -First 1
        return @{ Version = (ParseVersion $v); Path = $p; Text = $v }
    }
    # Without C++: only a Build Tools counts (the component gets added to it). Other products of the VS installer
    # (SSMS, for example) are not VS: if there is no Build Tools, VS 'is not there'.
    $bt = 'Microsoft.VisualStudio.Product.BuildTools'
    $p = (RunCapture $vw @('-products', $bt, '-latest', '-property', 'installationPath')).Output | Select-Object -First 1
    if (-not $p) { return $null }
    $prod = $bt
    return @{ Version = [version]'0.0'; Path = $p; Text = 'without the C++ component (VC.Tools x64)'; NoVC = $true; Product = $prod }
}
function DetectLLVM { FirstThatRuns @("$env:ProgramFiles\LLVM\bin\clang-cl.exe", (InPath 'clang-cl')) @('--version') 'clang version (\d+\.\d+\.\d+)' }
# AP_CMAKE_FROM_VS (apply_cmake_from_vs.py): the CMake of the "C++ CMake tools for Windows" component of VS Build Tools.
function VsCmakeExe {
    if (-not $OnWindows) { return $null }
    $d = DetectVS
    if (-not $d -or -not $d.Path) { return $null }
    $e = PathOf $d.Path 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
    if (Test-Path -LiteralPath $e -PathType Leaf) { return $e } else { return $null }
}
function DetectCMake {
    FirstThatRuns @("$env:ProgramFiles\CMake\bin\cmake.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\cmake.exe", (InPath 'cmake'), (VsCmakeExe)) @('--version') 'cmake version (\d+\.\d+\.\d+)'
}
function DetectGit { FirstThatRuns @("$env:ProgramFiles\Git\cmd\git.exe", (InPath 'git')) @('--version') 'git version (\d+\.\d+\.\d+(\.windows\.\d+)?)' }
function DetectNinja { FirstThatRuns @("$env:LOCALAPPDATA\Microsoft\WinGet\Links\ninja.exe", (InPath 'ninja')) @('--version') '(\d+\.\d+\.\d+)' }
function DetectDotnet {
    $best = $null
    foreach ($c in @("$env:ProgramFiles\dotnet\dotnet.exe", (InPath 'dotnet'))) {
        if (-not $c -or -not (Test-Path -LiteralPath $c)) { continue }
        $r = RunCapture $c @('--list-sdks')
        if ($r.Code -ne 0) { continue }
        foreach ($l in $r.Output) {
            $v = ParseVersion (($l -split ' ')[0])
            if (-not $v) { continue }
            $ok = & $ToolSpecs.dotnet.Meets $v
            if (-not $best -or ($ok -and -not $best.Ok) -or ($ok -eq $best.Ok -and $v -gt $best.Version)) {
                $best = @{ Version = $v; Path = $c; Text = "$v"; Ok = $ok }
            }
        }
        if ($best) { break }
    }
    return $best
}
function DetectVulkan {
    $cands = @()
    if ($OnWindows) { $cands += [Environment]::GetEnvironmentVariable('VULKAN_SDK', 'Machine') }
    $cands += $env:VULKAN_SDK
    if (Test-Path -LiteralPath 'C:\VulkanSDK') { $cands += @(Get-ChildItem -LiteralPath 'C:\VulkanSDK' -Directory | ForEach-Object { $_.FullName }) }
    $best = $null
    foreach ($d in $cands) {
        if (-not $d -or -not (Test-Path -LiteralPath (PathOf $d 'Bin\spirv-val.exe'))) { continue }
        $v = ParseVersion (Split-Path $d -Leaf)
        if ($v -and (-not $best -or $v -gt $best.Version)) { $best = @{ Version = $v; Path = $d; Text = "$v" } }
    }
    return $best
}
function DetectPython {
    $cands = @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", "$env:ProgramFiles\Python312\python.exe")
    $py = InPath 'py'
    if ($py) {
        $r = RunCapture $py @('-3.12', '-c', 'import sys;print(sys.executable)')
        if ($r.Code -eq 0 -and $r.Output.Count) { $cands += $r.Output[-1].Trim() }
    }
    return (FirstThatRuns $cands @('-c', 'import sys;print(sys.version.split()[0])') '^(\d+\.\d+\.\d+)')
}
# Status of a tool: ok | version (present but does not meet the rule) | missing.
function Status([string]$key) {
    $h = $ToolSpecs[$key]
    $d = & $h.Detect
    if (-not $d) { return @{ State = 'missing'; Det = $null } }
    if ($d.Version -and (& $h.Meets $d.Version)) { return @{ State = 'ok'; Det = $d } }
    return @{ State = 'version'; Det = $d }
}

# ---------------------------------------------------------------------------------------------- installation
# winget: the reference version if the winget repository still has it; otherwise the highest one that meets the rule.
function PickVersion([string]$key, [string[]]$showOutput) {
    $h = $ToolSpecs[$key]
    $vs = @($showOutput | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^\d+(\.\d+)+$' })
    if ($vs -contains $h.Pin) { return $h.Pin }
    $ok = @($vs | Where-Object { $v = ParseVersion $_; $v -and (& $h.Meets $v) } | Sort-Object { ParseVersion $_ } -Descending)
    if ($ok.Count) { return $ok[0] }
    return $null
}
function WingetAvailable { [bool](InPath 'winget') }
# If there is no winget it installs it for the current user (no administrator or Store): App Installer and its
# dependencies, from the microsoft/winget-cli releases. Add-AppxPackage checks the signature; it is also required to be from Microsoft.
function EnsureWinget {
    if (WingetAvailable) { return }
    if (-not $OnWindows) { return }
    Warn 'there is no winget: installing App Installer (winget) for this user, from github.com/microsoft/winget-cli'
    $dir = PathOf $WorkDir 'winget'
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    $base = 'https://github.com/microsoft/winget-cli/releases/latest/download'
    $bundle = PathOf $dir 'Microsoft.DesktopAppInstaller_8wekyb3d8bbwe.msixbundle'
    $depsZip = PathOf $dir 'DesktopAppInstaller_Dependencies.zip'
    $depsDir = PathOf $dir 'dependencies'
    $prevProg = $ProgressPreference; $ProgressPreference = 'SilentlyContinue'
    try {
        if (-not (Test-Path -LiteralPath $bundle)) { Download "$base/Microsoft.DesktopAppInstaller_8wekyb3d8bbwe.msixbundle" $bundle }
        if (-not (Test-Path -LiteralPath $depsZip)) { Download "$base/DesktopAppInstaller_Dependencies.zip" $depsZip }
    } catch { Fail "could not download winget ($($_.Exception.Message)); install it from the Microsoft Store ($WingetStore) and run again" }
    finally { $ProgressPreference = $prevProg }
    $sig = Get-AuthenticodeSignature -LiteralPath $bundle
    if (-not $sig.SignerCertificate -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
        Fail "the downloaded winget package is not signed by Microsoft (signature: $($sig.Status)); not installed"
    }
    if (Test-Path -LiteralPath $depsDir) { Remove-Item -LiteralPath $depsDir -Recurse -Force }
    Unzip $depsZip $depsDir   # AP_INSTALL_IO
    $deps = @(Get-ChildItem -LiteralPath (PathOf $depsDir 'x64') -Filter '*.appx' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    if (-not $deps.Count) { Fail "the winget dependencies zip does not have x64\*.appx (see $depsDir)" }
    Info "installing App Installer with $($deps.Count) dependencies (x64)"
    try {
        if ($PSVersionTable.PSEdition -eq 'Core') { Import-Module Appx -UseWindowsPowerShell -WarningAction SilentlyContinue }
        Add-AppxPackage -Path $bundle -DependencyPath $deps -ErrorAction Stop
    } catch { Fail "Add-AppxPackage could not install winget ($($_.Exception.Message)); install it from the Microsoft Store ($WingetStore) and run again" }
    RefreshEnv
    if (-not (WingetAvailable)) {
        # the WindowsApps alias sometimes does not appear until a new console: the package folder is used
        $pk = Get-AppxPackage -Name 'Microsoft.DesktopAppInstaller' -ErrorAction SilentlyContinue | Sort-Object Version -Descending | Select-Object -First 1
        if ($pk -and (Test-Path -LiteralPath (PathOf $pk.InstallLocation 'winget.exe'))) { $env:Path = "$($pk.InstallLocation);$env:Path" }
    }
    if (-not (WingetAvailable)) { Fail "winget was installed but it does not appear in the PATH: open a new console and run again (or install it from the Store: $WingetStore)" }
    $script:Done.Add("winget $((RunCapture 'winget' @('--version')).Output -join ' ') (installed now)")
    Info "winget $((RunCapture 'winget' @('--version')).Output -join ' ') installed"
    CleanDownload (PathOf $WorkDir 'winget')   # AP_CLEAN_DOWNLOADS: the package is installed, its files are not needed
}
function InstallWinget([string]$key) {
    $h = $ToolSpecs[$key]
    EnsureWinget
    $a = @('install', '--id', $h.Winget, '--exact', '--source', 'winget', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity')
    if ($h.Pin) {
        $show = RunCapture 'winget' @('show', '--id', $h.Winget, '--exact', '--versions', '--source', 'winget', '--accept-source-agreements')
        $ver = PickVersion $key $show.Output
        if (-not $ver) { Fail "winget offers no version of $($h.Winget) that meets '$($h.Rule)'" }
        if ($ver -ne $h.Pin) { Warn "winget no longer has $($h.Winget) $($h.Pin): installing $ver (meets '$($h.Rule)')" }
        $a += @('--version', $ver)
    }
    if ($h.ContainsKey('Scope')) { $a += @('--scope', $h.Scope) }
    if ($h.ContainsKey('Override')) { $a += @('--override', $h.Override) } else { $a += '--silent' }
    Info "winget $($a -join ' ')"
    $r = RunCapture 'winget' $a
    foreach ($l in @($r.Output | Where-Object { $_ -match '\w' } | Select-Object -Last 3)) { Info "  $l" }
    # The winget exit code is not always reliable (already installed, pending reboot): judged by detection afterwards.
    if ($r.Code -ne 0) { Warn "winget finished with code $($r.Code)" }
}
function InstallVS {
    $d = DetectVS
    if ($d -and $d.ContainsKey('NoVC') -and $d.Product -eq 'Microsoft.VisualStudio.Product.BuildTools') {
        # Build Tools already installed without C++: winget would say "already installed"; the component is added with the VS installer.
        $setup = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\setup.exe"
        Info "adding the C++ component to $($d.Path)"
        $p = Start-Process -FilePath $setup -Wait -PassThru -ArgumentList ('modify --installPath ' + (Quote $d.Path) +
             ' --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --add Microsoft.VisualStudio.Component.VC.CMake.Project --quiet --norestart')
        if ($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010) { Fail "the VS installer finished with code $($p.ExitCode)" }
        return
    }
    InstallWinget 'vs'
    # AP_INSTALL_IO: if the C++ compiler is not there after installing without ASAN / TestTools / Vcpkg, once more as before
    $after = DetectVS
    if ((-not $after -or $after.ContainsKey('NoVC')) -and $ToolSpecs.vs.Override -match ' --remove ') {
        Warn 'VS Build Tools without the C++ compiler after the install: trying again with every recommended component'
        $ToolSpecs.vs.Override = $ToolSpecs.vs.Override -replace ' --remove \S+', ''
        InstallVS
    }
}
# Vulkan SDK: official LunarG installer with the SHA-256 its API publishes.
function InstallVulkan {
    $ver = $ToolSpecs.vulkan.Pin
    $dl = PathOf $WorkDir 'downloads'
    New-Item -ItemType Directory -Path $dl -Force | Out-Null
    $exe = PathOf $dl "vulkan_sdk-$ver.exe"
    $sha = (Invoke-RestMethod -UseBasicParsing -Uri "https://sdk.lunarg.com/sdk/sha/$ver/windows/vulkan_sdk.exe.json").sha
    if ($sha -notmatch '^[0-9a-fA-F]{64}$') { Fail "LunarG did not return a SHA-256 for SDK $ver" }
    if (-not (Test-Path -LiteralPath $exe) -or (Sha256 $exe) -ne $sha.ToUpper()) {
        Download "https://sdk.lunarg.com/sdk/download/$ver/windows/vulkan_sdk.exe" $exe
    }
    if ((Sha256 $exe) -ne $sha.ToUpper()) { Remove-Item -LiteralPath $exe -Force; Fail 'the Vulkan SDK installer does not match the LunarG SHA-256' }
    Info "Vulkan SDK ${ver}: SHA-256 OK"
    $dst = "C:\VulkanSDK\$ver"
    $p = Start-Process -FilePath $exe -Wait -PassThru -ArgumentList ('--root ' + (Quote $dst) + ' --accept-licenses --default-answer --confirm-command install')
    if ($p.ExitCode -ne 0) { Fail "the Vulkan SDK installer finished with code $($p.ExitCode)" }
    CleanDownload $exe   # AP_CLEAN_DOWNLOADS
}
function InstallTool([string]$key) {
    switch ($key) {
        'vs' { InstallVS }
        'vulkan' { InstallVulkan }
        'llvm' { if ($AdminChild) { InstallLlvmDirect } else { InstallWinget 'llvm' } }   # AP_INSTALL_PARALLEL
        default { InstallWinget $key }
    }
}

# ---------------------------------------------------------------------------------------------- AP_INSTALL_PARALLEL
# LLVM and the Vulkan SDK use neither winget nor Windows Installer (MSI): the elevated instance installs them in their own
# elevated processes (-AdminChild) while VS Build Tools / Git / .NET (winget, MSI: one at a time) install in it.
# LLVM in a child: the NSIS installer of the winget manifest (URL and SHA-256 read with `winget show` before anything
# else starts, so two winget never run at the same time), checked against that SHA-256 and run with /S like winget does.
function ResolveLlvmInstaller {
    if ($env:NX_LLVM_URL -and $env:NX_LLVM_SHA) { return $true }
    try {
        if (-not (WingetAvailable)) { return $false }
        $h = $ToolSpecs.llvm
        $show = RunCapture 'winget' @('show', '--id', $h.Winget, '--exact', '--versions', '--source', 'winget', '--accept-source-agreements')
        $ver = PickVersion 'llvm' $show.Output
        if (-not $ver) { return $false }
        $m = RunCapture 'winget' @('show', '--id', $h.Winget, '--exact', '--version', $ver, '--source', 'winget', '--accept-source-agreements')
        $txt = $m.Output -join "`n"
        $u = [regex]::Match($txt, 'https://\S+?/LLVM-[0-9.]+-win64\.exe')
        $s = @([regex]::Matches($txt, '(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])') | ForEach-Object { $_.Value.ToUpper() } | Sort-Object -Unique)
        if (-not $u.Success -or $s.Count -ne 1) { return $false }   # the text of winget show is localized: only the URL and the hash are read
        $env:NX_LLVM_URL = $u.Value; $env:NX_LLVM_SHA = $s[0]; $env:NX_LLVM_VER = $ver
        return $true
    } catch { return $false }
}
function InstallLlvmDirect {
    $url = $env:NX_LLVM_URL; $sha = "$env:NX_LLVM_SHA"
    if (-not $url -or $sha -notmatch '^[0-9A-F]{64}$') { Fail 'no LLVM installer URL / SHA-256 from winget' }
    if ($env:NX_LLVM_VER -and $env:NX_LLVM_VER -ne $ToolSpecs.llvm.Pin) { Warn "winget no longer has LLVM $($ToolSpecs.llvm.Pin): installing $($env:NX_LLVM_VER) (meets '$($ToolSpecs.llvm.Rule)')" }
    $dl = PathOf $WorkDir 'downloads'
    New-Item -ItemType Directory -Path $dl -Force | Out-Null
    $exe = PathOf $dl (Split-Path $url -Leaf)
    if (-not (Test-Path -LiteralPath $exe) -or (Sha256 $exe) -ne $sha) { Download $url $exe }
    if ((Sha256 $exe) -ne $sha) { Remove-Item -LiteralPath $exe -Force; Fail 'the LLVM installer does not match the SHA-256 of the winget manifest' }
    Info "LLVM $(Split-Path $url -Leaf): SHA-256 OK (the one of the winget manifest)"
    $p = Start-Process -FilePath $exe -ArgumentList '/S' -Wait -PassThru
    if ($p.ExitCode -ne 0) { Fail "the LLVM installer finished with code $($p.ExitCode)" }
    if (Get-Command CleanDownload -ErrorAction SilentlyContinue) { CleanDownload $exe }
}
function AdminInstallOne([string]$c, $r) {
    Write-Host "== $($ToolSpecs[$c].Name)" -ForegroundColor Cyan
    $sw = [Diagnostics.Stopwatch]::StartNew()   # AP_TOOL_TIMES
    try { InstallTool $c; $r[$c] = 'ok' } catch { $r[$c] = "error: $($_.Exception.Message)"; Write-Host "   ERROR: $($_.Exception.Message)" -ForegroundColor Red }
    $sw.Stop()
    $r["${c}_seconds"] = [Math]::Round($sw.Elapsed.TotalSeconds, 1)
    Write-Host ('   (took {0})' -f $sw.Elapsed.ToString('hh\:mm\:ss\.f'))
}
function StartParallelInstalls([string[]]$all) {
    $kids = @{}
    if ($AdminChild -or $env:NX_SERIAL_INSTALL -or -not $OnWindows) { return $kids }
    $par = @($all | Where-Object { $_ -in 'vulkan' })   # AP_TOOLCHAIN_XWIN: LLVM 23 is an MSI: it waits for the MSIs of VS anyway
    if (-not $par.Count -or $par.Count -eq $all.Count) { return $kids }   # nothing to overlap with
    $host_ = (Get-Process -Id $PID).Path
    foreach ($c in $par) {
        if ($c -eq 'llvm' -and -not (ResolveLlvmInstaller)) { Info 'LLVM: no installer URL / SHA-256 from winget show: installed here, with winget'; continue }
        $tag = "${c}_$(Stamp)"
        $res = PathOf $WorkDir "admin_$tag.json"; $out = PathOf $WorkDir "admin_$tag.out"
        $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-AdminOnly', '-AdminChild', '-List', $c, '-ResultFile', $res, '-Root', $Root)
        try {
            $p = Start-Process -FilePath $host_ -ArgumentList (($a | ForEach-Object { Quote $_ }) -join ' ') -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError "$out.err"
            $null = $p.Handle   # without this ExitCode can stay empty in PowerShell 5.1
            $kids[$c] = @{ P = $p; Res = $res; Out = $out }
            Write-Host "== $($ToolSpecs[$c].Name): installing in parallel (its output is shown when it finishes)" -ForegroundColor Cyan
        } catch { Info "$($ToolSpecs[$c].Name): could not start it in parallel ($($_.Exception.Message)): installed here" }
    }
    return $kids
}
function FinishParallelInstalls($kids, $r) {
    foreach ($c in @($kids.Keys)) {
        $k = $kids[$c]
        $k.P.WaitForExit()
        Write-Host "== $($ToolSpecs[$c].Name) (in parallel)" -ForegroundColor Cyan
        foreach ($f in @($k.Out, "$($k.Out).err")) {
            if (Test-Path -LiteralPath $f) { Get-Content -LiteralPath $f | Where-Object { $_ -match '\S' } | ForEach-Object { Write-Host "   | $_" }; Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
        }
        $ok = $false; $why = 'no result'
        if (Test-Path -LiteralPath $k.Res) {
            try {
                $j = Get-Content -LiteralPath $k.Res -Raw | ConvertFrom-Json
                $pr = $j.PSObject.Properties[$c]; $tp = $j.PSObject.Properties["${c}_seconds"]
                if ($tp) { $r["${c}_seconds"] = $tp.Value }
                if ($pr) { $why = "$($pr.Value)"; $ok = ($why -eq 'ok') }
            } catch { $why = "unreadable result ($($_.Exception.Message))" }
            Remove-Item -LiteralPath $k.Res -Force -ErrorAction SilentlyContinue
        }
        if ($ok) { $r[$c] = 'ok' }
        else { Write-Host "   in parallel: $why; installing it again here, the usual way" -ForegroundColor Yellow; AdminInstallOne $c $r }
    }
}

# While the elevated window installs (step 1), this one prepares what later steps download. Each step checks its own part
# again in its turn: here a failure is only a warning. Nothing here needs administrator or the tools of step 1 (vcpkg is
# cloned only if Git is already installed).
$script:RyubingOnly = $false
function PrefetchOne([string]$what, [scriptblock]$sb) {
    $n = $script:Done.Count
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try { & $sb; Info ('{0}: ready ({1:N1} s)' -f $what, $sw.Elapsed.TotalSeconds) }
    catch { Warn "$what could not be prepared now ($($_.Exception.Message)): its step tries again" }
    finally { $script:RyubingOnly = $false }
    while ($script:Done.Count -gt $n) { $script:Done.RemoveAt($n) }   # the step itself reports it in the summary
}
function Prefetch {
    if ($Check -or $AdminOnly) { return }
    Info 'while that window installs, this one prepares what the next steps download:'
    if ($From -le 5 -and $To -ge 5) { PrefetchOne 'FFmpeg (step 5)' { EnsureFfmpeg } }
    if ($From -le 8 -and $To -ge 8 -and -not (Test-Path -LiteralPath (PathOf $Framework 'private\third_party\ryubing'))) {
        PrefetchOne 'ryubing (step 8, without the harness)' { $script:RyubingOnly = $true; Step8 }
    }
    if ($From -le 4 -and $To -ge 4 -and -not (Test-Path -LiteralPath $Vcpkg) -and (DetectGit)) { PrefetchOne 'vcpkg clone + bootstrap (step 4)' { Step4 } }
    Info 'waiting for the administrator window to finish...'
}

# Elevated instance: this same script is relaunched with -AdminOnly (a single UAC) and leaves the result in a JSON.
function ElevateAndInstall([string[]]$keys) {
    $res = PathOf $WorkDir ("admin_$(Stamp).json")
    $host_ = (Get-Process -Id $PID).Path
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-AdminOnly', '-List', ($keys -join ','),
           '-ResultFile', $res, '-Root', $Root)
    Info "asking for administrator permission (one UAC) to install: $($keys -join ', ')"
    Info 'another window opens with the progress; this one waits until it finishes'
    try { $p = Start-Process -FilePath $host_ -Verb RunAs -PassThru -ArgumentList (($a | ForEach-Object { Quote $_ }) -join ' ') }
    catch { Fail "administrator permission was not granted ($($_.Exception.Message))" }
    try { $null = $p.Handle } catch { }
    Prefetch                                  # AP_INSTALL_PARALLEL: meanwhile, the downloads of later steps
    $p.WaitForExit()
    $ec = '?'; try { $ec = $p.ExitCode } catch { }
    if (-not (Test-Path -LiteralPath $res)) { Fail "the administrator installation left no result (code $ec); see the admin_*.log in $WorkDir" }
    $j = Get-Content -LiteralPath $res -Raw | ConvertFrom-Json
    foreach ($c in $keys) {
        $pr = $j.PSObject.Properties[$c]
        $v = if ($pr) { "$($pr.Value)" } else { 'no result' }
        $tp = $j.PSObject.Properties["${c}_seconds"]   # AP_TOOL_TIMES
        $took = if ($tp) { ' (took ' + ([TimeSpan]::FromSeconds([double]$tp.Value)).ToString('hh\:mm\:ss\.f') + ')' } else { '' }
        if ($v -eq 'ok') { Info "$($ToolSpecs[$c].Name): installed$took" } else { Warn "$($ToolSpecs[$c].Name): $v$took" }
    }
}
function AdminMode {
    $log = PathOf $WorkDir "admin_$(Stamp)_$(($List -split ',' | Where-Object { $_ }) -join '-').log"   # AP_INSTALL_PARALLEL: one log per instance
    try { Start-Transcript -Path $log | Out-Null } catch { }
    RefreshEnv
    $r = [ordered]@{}
    $all = @($List -split ',' | Where-Object { $_ })
    $kids = StartParallelInstalls $all        # AP_INSTALL_PARALLEL: LLVM / Vulkan SDK in their own processes
    foreach ($c in @($all | Where-Object { -not $kids.ContainsKey($_) })) { AdminInstallOne $c $r }
    FinishParallelInstalls $kids $r
    [IO.File]::WriteAllText($ResultFile, ($r | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
    try { Stop-Transcript | Out-Null } catch { }
}

# Steps 1 and 2: checks, decides what to install (asking about what is present in a version that does not meet the
# rule), installs and checks again with the refreshed PATH.
function StepTools([string[]]$keys, [bool]$admin) {
    $install = @()
    foreach ($c in $keys) {
        $h = $ToolSpecs[$c]; $e = Status $c
        switch ($e.State) {
            'ok' { Info ('{0,-24} {1} OK ({2})' -f $h.Name, $e.Det.Text, $e.Det.Path) }
            'missing' { if ($Check) { Problem "$($h.Name): not present" } else { Info ('{0,-24} not present: installing' -f $h.Name); $install += $c } }
            'version' {
                $t = "$($h.Name) $($e.Det.Text) in $($e.Det.Path) does not meet '$($h.Rule)'"
                if ($Check) { Problem $t }
                else {
                    Warn $t
                    $q = if ($c -eq 'vs') { 'Install VS Build Tools with C++ (besides what is already there)?' } else { "Install $($h.Name) $($h.Pin) (it may replace the installed one)?" }
                    if (Ask $q) { $install += $c } else { Fail "$t (not replaced without permission)" }
                }
            }
        }
    }
    # AP_CMAKE_FROM_VS: VS Build Tools brings a CMake (4.x): when it is being installed now, CMake is not installed separately
    $cmakeFromVs = $false
    if ($OnWindows -and ($install -contains 'cmake') -and ($install -contains 'vs')) {
        $install = @($install | Where-Object { $_ -ne 'cmake' })
        $cmakeFromVs = $true
        Info 'CMake                    comes with VS Build Tools (C++ CMake tools for Windows): not installed separately'
    }
    if (-not $install.Count) { return }
    if (@($install | Where-Object { $ToolSpecs[$_].Winget }).Count) { EnsureWinget }   # before the UAC: it is per user
    if ($admin -and -not (IsAdmin)) { ElevateAndInstall $install }
    else {
        foreach ($c in $install) {
            Write-Host "   -- $($ToolSpecs[$c].Name)"
            $sw = [Diagnostics.Stopwatch]::StartNew()   # AP_TOOL_TIMES
            try { InstallTool $c } finally { $sw.Stop(); Info ('(took {0})' -f $sw.Elapsed.ToString('hh\:mm\:ss\.f')) }
        }
    }
    RefreshEnv
    foreach ($c in $install) {
        $e = Status $c
        if ($e.State -ne 'ok') {
            $t = if ($e.Det) { "$($e.Det.Text) does not meet '$($ToolSpecs[$c].Rule)'" } else { 'does not appear after installing' }
            Fail "$($ToolSpecs[$c].Name): $t (if it asks to restart Windows, restart and come back with -From $($script:CurrentStep))"
        }
        Info ('{0,-24} {1} installed ({2})' -f $ToolSpecs[$c].Name, $e.Det.Text, $e.Det.Path)
        $script:Done.Add("$($ToolSpecs[$c].Name) $($e.Det.Text) (installed now)")
    }
    if ($cmakeFromVs) {
        $e = Status 'cmake'
        $how = 'from VS Build Tools'
        if ($e.State -ne 'ok') {
            Warn 'VS Build Tools did not bring a usable CMake 4.x: installing CMake with winget (slow)'
            InstallTool 'cmake'
            RefreshEnv
            $e = Status 'cmake'
            $how = 'installed with winget'
        }
        if ($e.State -ne 'ok') { Fail "CMake: $(if ($e.Det) { "$($e.Det.Text) does not meet '$($ToolSpecs['cmake'].Rule)'" } else { 'does not appear after installing' })" }
        Info ('{0,-24} {1} {2} ({3})' -f $ToolSpecs['cmake'].Name, $e.Det.Text, $how, $e.Det.Path)
        $script:Done.Add("$($ToolSpecs['cmake'].Name) $($e.Det.Text) ($how)")
    }
}

# ---------------------------------------------------------------------------------------------- ryubing tree
# AP_INSTALL_IO: cheap fingerprint of a verified tree (reference hash, number of files, total size, newest date; without
# bin\ and obj\): the full TreeInventory runs again only if it changes.
function TreeStamp([string]$dir) {
    $base = [IO.Path]::GetFullPath($dir).TrimEnd('\', '/')
    $n = 0; $size = [int64]0; $newest = [int64]0
    foreach ($f in Get-ChildItem -LiteralPath $base -Recurse -File -Force) {
        $p = $f.FullName.Substring($base.Length + 1).Replace('\', '/')
        if ($p -match '(^|/)(bin|obj)/') { continue }
        $n++; $size += $f.Length
        if ($f.LastWriteTimeUtc.Ticks -gt $newest) { $newest = $f.LastWriteTimeUtc.Ticks }
    }
    return "$RyubingHash|$n|$size|$newest"
}
function RyubingStampFile { PathOf $WorkDir 'ryubing_verified.txt' }

function TreeInventory([string]$dir) {
    $base = [IO.Path]::GetFullPath($dir).TrimEnd('\', '/')
    $l = New-Object System.Collections.Generic.List[string]
    $hasher = [Security.Cryptography.SHA256]::Create()   # AP_INSTALL_IO: one hasher for every file (Get-FileHash per file is much slower)
    try {
        foreach ($f in Get-ChildItem -LiteralPath $base -Recurse -File -Force) {
            $p = $f.FullName.Substring($base.Length + 1).Replace('\', '/')
            if ($p -match '(^|/)(bin|obj)/') { continue }
            $fs = [IO.File]::OpenRead($f.FullName)
            try { $hb = $hasher.ComputeHash($fs) } finally { $fs.Dispose() }
            $l.Add("$p  " + [BitConverter]::ToString($hb).Replace('-', ''))
        }
    } finally { $hasher.Dispose() }
    $a = $l.ToArray(); [Array]::Sort($a, [StringComparer]::Ordinal)
    $txt = ($a -join "`n") + "`n"
    $sha = [Security.Cryptography.SHA256]::Create()
    $h = (($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($txt)) | ForEach-Object { $_.ToString('X2') }) -join '')
    return @{ Files = $a.Count; Hash = $h; Text = $txt }
}

# ---------------------------------------------------------------------------------------------- vulkaninfo
# Full vulkaninfo text: one block per GPU that starts with a "GPU<n>:" line.
function ParseVulkaninfo([string[]]$lines) {
    $gpus = @(); $cur = $null
    foreach ($l in $lines) {
        if ($l -match '^GPU(\d+):\s*$') { if ($cur) { $gpus += $cur }; $cur = @{ Id = [int]$Matches[1]; Name = '?'; Api = $null; Driver = '?'; Type = '?'; Dyn = $false; Sync2 = $false }; continue }
        if (-not $cur) { continue }
        if (-not $cur.Api -and $l -match '^\s*apiVersion\s*=\s*(\d+\.\d+\.\d+)') { $cur.Api = [version]$Matches[1] }
        elseif ($cur.Name -eq '?' -and $l -match '^\s*deviceName\s*=\s*(.+?)\s*$') { $cur.Name = $Matches[1] }
        elseif ($cur.Type -eq '?' -and $l -match '^\s*deviceType\s*=\s*(\S+)') { $cur.Type = $Matches[1] }
        elseif ($l -match '^\s*driverInfo\s*=\s*(.+?)\s*$') { $cur.Driver = $Matches[1] }
        elseif ($cur.Driver -eq '?' -and $l -match '^\s*driverVersion\s*=\s*(.+?)\s*$') { $cur.Driver = $Matches[1] }
        elseif ($l -match '^\s*dynamicRendering\s*=\s*true') { $cur.Dyn = $true }
        elseif ($l -match '^\s*synchronization2\s*=\s*true') { $cur.Sync2 = $true }
    }
    if ($cur) { $gpus += $cur }
    # vulkaninfo lists the same device once per registered ICD/driver: it is counted once.
    $seen = @{}; $unique = @()
    foreach ($g in $gpus) { $k = "$($g.Name)|$($g.Api)|$($g.Driver)"; if (-not $seen.ContainsKey($k)) { $seen[$k] = 1; $unique += $g } }
    return $unique
}

# ---------------------------------------------------------------------------------------------- steps
function Step0 {
    $os = [Environment]::OSVersion.Version
    Info ("PowerShell {0}; Windows {1}; {2}; administrator: {3}" -f $PSVersionTable.PSVersion, $os, $env:PROCESSOR_ARCHITECTURE, $(if (IsAdmin) { 'yes' } else { 'no' }))
    if ($OnWindows) {
        if ($os.Build -lt 17763) { Fail 'Windows 10 1809 (build 17763) or later is needed (winget, tar.exe)' }
        if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { Fail "the port is x64; this Windows is $env:PROCESSOR_ARCHITECTURE" }
    }
    if (IsAdmin) { Info 'running as administrator: it works, but the user parts (Python, venv, clones) are better done without elevation' }
    RefreshEnv
    $w = InPath 'winget'
    if ($w) { Info "winget $((RunCapture $w @('--version')).Output -join ' ')" }
    else { Warn "there is no winget: step 1/2 installs it (App Installer, no administrator); with -Check it is not installed" }
    if ($To -ge 3 -and -not $Check) {
        try { Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com' -Method Head -TimeoutSec 15 | Out-Null; Info 'network: github.com responds' }
        catch { Warn "github.com does not respond ($($_.Exception.Message)): the steps that download will fail" }
    }
    $eds = Editions
    $nRoot = $SpaceExtract; foreach ($e in $eds) { $nRoot += $SpacePerEdition[$e] }
    $nC = if ($VcpkgWithDebug) { $SpaceC.WithDebug } else { $SpaceC.ReleaseOnly }
    Info "editions: $($eds -join ' + ')$(if ($Edition -eq 'both') { ' (-Edition global|japan for only one)' })"
    $uses = @(@($Root, $nRoot, "data and build of $($eds -join ' + ')"), @('C:\', $nC, 'VS Build Tools, SDKs, vcpkg with ffmpeg'))
    $same = $false
    try { $same = (Split-Path -Qualifier ([IO.Path]::GetFullPath($Root))) -eq 'C:' } catch { }
    if ($same) { $uses = @(, @('C:\', ($nRoot + $nC), "data and build of $($eds -join ' + ') + tools")) }
    foreach ($u in $uses) {
        $q = $null
        try { $q = Split-Path -Qualifier ([IO.Path]::GetFullPath($u[0])) } catch { }
        if (-not $q) { continue }
        $d = Get-PSDrive -Name $q.TrimEnd(':') -ErrorAction SilentlyContinue
        if ($d -and $d.Free -lt $u[1]) { Warn ('{0}: {1:N0} GB free; ~{2:N0} GB recommended ({3}; estimate, does not block)' -f $q, ($d.Free / 1GB), ($u[1] / 1GB), $u[2]) }
        elseif ($d) { Info ('{0} {1:N0} GB free' -f $q, ($d.Free / 1GB)) }
    }
    Info 'status of the tools:'
    foreach ($c in $ToolSpecs.Keys) {
        $e = Status $c
        $t = switch ($e.State) { 'ok' { "OK $($e.Det.Text)" } 'missing' { 'not present' } default { "$($e.Det.Text): does not meet the rule" } }
        Info ('  {0,-24} {1,-28} rule: {2}' -f $ToolSpecs[$c].Name, $t, $ToolSpecs[$c].Rule)
    }
}

function Step1 { StepTools @('vs', 'llvm', 'cmake', 'git', 'dotnet', 'vulkan') $true }
function Step2 { StepTools @('python', 'ninja') $false }

function GitExe {
    $d = DetectGit
    if (-not $d) { Fail 'Git is missing (step 1)' }
    return $d.Path
}
# A single repo (the framework goes inside as framework\): the user clones it beforehand; here it is only checked. No clone or pull.
function Step3 {
    $git = GitExe
    if (-not (Test-Path -LiteralPath $Root)) { Fail "${Root} does not exist: clone the port repo there and run this script from <root>\tools" }
    if (-not (Test-Path -LiteralPath (PathOf $Root '.git'))) { Warn "$Root is not a git repo (downloaded as a ZIP?): going on; git is only needed to update the port with git pull" }
    else {
        $o = (RunCapture $git @('-C', $Root, 'remote', 'get-url', 'origin')).Output | Select-Object -First 1
        $b = (RunCapture $git @('-C', $Root, 'rev-parse', '--abbrev-ref', 'HEAD')).Output | Select-Object -First 1
        $dirty = @((RunCapture $git @('-C', $Root, 'status', '--porcelain')).Output | Where-Object { $_ })
        $c = (RunCapture $git @('-C', $Root, 'log', '-1', '--format=%h %cs %s')).Output | Select-Object -First 1
        Info "repo $Root`: origin $o, branch $b, $c$(if ($dirty.Count) { "; $($dirty.Count) uncommitted changes" })"
        $script:Done.Add("repo $Root ($b)")
    }
    if (-not (Test-Path -LiteralPath (PathOf $Framework 'runtime\src') -PathType Container)) {
        Problem "$Framework\runtime\src is missing: the framework must be inside the repo, in <root>\framework"
    }
    if (Test-Path -LiteralPath (PathOf $Framework '.git')) {
        Warn "$Framework has its own .git (nested repo of the old layout): the port repo already includes it; move that folder aside if git in the root does not see its files"
    }
    foreach ($f in 'tools\recomp_tsukihime.ps1', 'tools\dev_env.ps1', 'tools\requirements.txt') {
        if (-not (Test-Path -LiteralPath (PathOf $Root $f))) { Warn "$f is missing in the repo" }
    }
}

function VcpkgExe { if ($OnLinux) { PathOf $Vcpkg 'vcpkg' } else { PathOf $Vcpkg 'vcpkg.exe' } }
function Step4 {
    $git = GitExe
    if (Test-Path -LiteralPath (PathOf $Vcpkg '.git')) {
        $head = ((RunCapture $git @('-C', $Vcpkg, 'rev-parse', 'HEAD')).Output | Select-Object -First 1)
        if ($head -eq $VcpkgCommit) { Info "vcpkg in $Vcpkg, reference commit" }
        else {
            $t = "vcpkg in $Vcpkg is at $head, not at $VcpkgCommit (the versions of ffmpeg and the rest may differ)"
            if ($Check) { Problem $t }
            elseif (Ask "$t. Move that vcpkg to the reference commit?") {
                Run $git @('-C', $Vcpkg, 'fetch', 'origin', $VcpkgCommit) 'git fetch (vcpkg)'   # AP_INSTALL_IO: that commit only (shallow clones too)
                Run $git @('-C', $Vcpkg, 'checkout', '-q', $VcpkgCommit) 'git checkout (vcpkg)'
            } else { Warn "$t; going on with that one" }
        }
    } elseif (Test-Path -LiteralPath $Vcpkg) {
        Problem "$Vcpkg exists and is not a git clone: check it or use -Vcpkg <another folder>"; return
    } elseif ($Check) {
        Problem "there is no vcpkg in $Vcpkg"; return
    } else {
        $tmp = "$Vcpkg.tmp"
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
        New-Item -ItemType Directory -Path (Split-Path $Vcpkg -Parent) -Force | Out-Null
        try {
            if ($env:NX_VCPKG_FULL_CLONE) {
                Run $git @('clone', $VcpkgRepo, $tmp) 'git clone vcpkg'
                Run $git @('-C', $tmp, 'checkout', '-q', $VcpkgCommit) 'git checkout (vcpkg)'
            } else {
                # AP_INSTALL_IO: only the reference commit, without history (~20 s and ~0.1 GB less; classic mode does not read it)
                Run $git @('init', '-q', $tmp) 'git init (vcpkg)'
                Run $git @('-C', $tmp, 'remote', 'add', 'origin', $VcpkgRepo) 'git remote add (vcpkg)'
                Run $git @('-C', $tmp, 'fetch', '-q', '--depth', '1', 'origin', $VcpkgCommit) 'git fetch (vcpkg)'
                Run $git @('-C', $tmp, 'checkout', '-q', 'FETCH_HEAD') 'git checkout (vcpkg)'
            }
            Move-Item -LiteralPath $tmp -Destination $Vcpkg
        } catch { if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }; throw }
        Info "vcpkg cloned into $Vcpkg ($VcpkgCommit)"
    }
    if (-not (Test-Path -LiteralPath (VcpkgExe))) {
        if ($Check) { Problem "vcpkg without bootstrap ($(VcpkgExe))"; return }
        $boot = if ($OnLinux) { 'bootstrap-vcpkg.sh' } else { 'bootstrap-vcpkg.bat' }
        Run (PathOf $Vcpkg $boot) @('-disableMetrics') 'bootstrap-vcpkg'
    }
    if (-not (Test-Path -LiteralPath (VcpkgExe))) { Fail 'bootstrap-vcpkg did not leave vcpkg.exe' }
    $script:Done.Add("vcpkg $Vcpkg")
}

function MissingPorts {
    if (-not (Test-Path -LiteralPath (VcpkgExe))) { return $VcpkgPorts }
    $r = RunCapture (VcpkgExe) @('list')
    $have = @{}
    # AP_LINUX_TARGET: the triplet of -Target; a port asked with [features] also needs each one (vcpkg list: a line per feature)
    $tri = [regex]::Escape((VcpkgTriplet))
    foreach ($l in $r.Output) { if ($l -match "^([a-z0-9-]+)(\[[^\]]*\])?:$tri\s") { $have[$Matches[1] + $Matches[2]] = 1; $have[$Matches[1]] = 1 } }
    return @($VcpkgPorts | Where-Object {
        $name = $_ -replace '\[.*$', ''
        $feats = @(if ($_ -match '\[(.*)\]') { $Matches[1] -split ',' | Where-Object { $_ -and $_ -ne 'core' } })
        (-not $have.ContainsKey($name)) -or (@($feats | Where-Object { -not $have.ContainsKey("$name[$_]") }).Count -gt 0)
    })
}
# AP_FFMPEG_PREBUILT: the prebuilt FFmpeg is complete if it has the headers, the five import libraries and the five DLLs.
function FfmpegReady([string]$dir) {
    $files = @('include\libavcodec\avcodec.h', 'include\libavformat\avformat.h') + @($FfmpegLibs | ForEach-Object { "lib\$_.lib" }) + @($FfmpegDlls | ForEach-Object { "bin\$_" })
    if ($NativeLinux) { $files = @('include\libavcodec\avcodec.h', 'include\libavformat\avformat.h') + @($FfmpegLibs | ForEach-Object { "lib\lib$_.so" }) }   # AP_LINUX_TARGET
    foreach ($f in $files) { if (-not (Test-Path -LiteralPath (PathOf $dir $f) -PathType Leaf)) { return $false } }
    return $true
}
# Downloads the zip (the bytes are checked against $FfmpegSha256 before anything is unpacked), unpacks it next to the final folder
# and renames it at the end: a folder that exists is a complete one. Nothing is installed or changed outside <root>\_prepare\ffmpeg.
function EnsureFfmpeg {
    $dir = PathOf $WorkDir "ffmpeg\$FfmpegDirName"
    if (FfmpegReady $dir) { Info "prebuilt FFmpeg $FfmpegDirName in $dir"; $script:Done.Add("FFmpeg prebuilt $FfmpegDirName"); return }
    if ($Check) { Problem "prebuilt FFmpeg is missing ($dir): step 5 downloads it from BtbN ($FfmpegUrl)"; return }
    $parent = Split-Path $dir -Parent
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    $zip = PathOf $parent $(if ($NativeLinux) { 'ffmpeg_prebuilt.tar.xz' } else { 'ffmpeg_prebuilt.zip' })   # AP_LINUX_TARGET
    $tmp = "$dir.tmp"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    if (-not ((Test-Path -LiteralPath $zip) -and (Sha256 $zip) -eq $FfmpegSha256)) {
        Download $FfmpegUrl $zip
        $got = Sha256 $zip
        if ($got -ne $FfmpegSha256) { Remove-Item -LiteralPath $zip -Force; Fail "the FFmpeg zip has SHA-256 $got, not the reference $FfmpegSha256 (nothing was unpacked)" }
    }
    Info 'FFmpeg zip: SHA-256 OK; unpacking'
    try {
        if ($NativeLinux) { New-Item -ItemType Directory -Path $tmp -Force | Out-Null; Run 'tar' @('-xJf', $zip, '-C', $tmp) 'tar (FFmpeg)' }   # AP_LINUX_TARGET
        else { Unzip $zip $tmp }   # AP_INSTALL_IO
        $inner = PathOf $tmp $FfmpegDirName
        if (-not (FfmpegReady $inner)) { Fail "the FFmpeg zip does not have the expected files in $FfmpegDirName\ (headers, lib\*.lib, bin\*.dll)" }
        if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
        Move-Item -LiteralPath $inner -Destination $dir
    } finally { if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue } }
    Remove-Item -LiteralPath $zip -Force
    Info "prebuilt FFmpeg in $dir"
    $script:Done.Add("FFmpeg prebuilt $FfmpegDirName (installed now)")
}
function Step5 {
    $env:VCPKG_ROOT = $Vcpkg                 # a VS console points it to its internal copy
    $env:VCPKG_DISABLE_METRICS = '1'
    EnsureFfmpeg
    $missing = @(MissingPorts)
    if (-not $missing.Count) { Info "$(VcpkgTriplet) libraries present: $($VcpkgPorts -join ', ')"; $script:Done.Add('vcpkg libraries'); return }   # AP_LINUX_TARGET
    if ($Check) { Problem "vcpkg libraries missing: $($missing -join ', ')"; return }
    if (-not (Test-Path -LiteralPath (VcpkgExe))) { Fail "vcpkg is missing (step 4)" }
    $a = @('install') + $missing + @('--triplet', (VcpkgTriplet), '--clean-after-build')   # AP_LINUX_TARGET
    if ($OnWindows) {
        try {
            $mp = Get-MpPreference -ErrorAction Stop
            $ex = @($mp.ExclusionPath | Where-Object { $_ })
            if (-not $mp.DisableRealtimeMonitoring -and -not ($ex | Where-Object { $Vcpkg.ToLower().StartsWith($_.TrimEnd('\').ToLower()) })) {
                Warn "Defender scans every file the vcpkg builds create: it can make them slower. If you want, as administrator: Add-MpPreference -ExclusionPath '$Vcpkg'"   # AP_INSTALL_IO
            }
        } catch { }
    }
    if ($NativeLinux) {
        # AP_LINUX_TARGET: native: the stock x64-linux triplet of vcpkg (static libraries) with VCPKG_BUILD_TYPE release, in
        # its own overlay folder (the cross build keeps _prepare/triplets, whose host triplet is the stock x64-linux)
        if ($VcpkgWithDebug) { Warn '-VcpkgWithDebug is ignored with -Target linux (Release only)' }
        $ov = PathOf $WorkDir 'triplets-linux'
        New-Item -ItemType Directory -Path $ov -Force | Out-Null
        [IO.File]::WriteAllText((PathOf $ov 'x64-linux.cmake'), (NativeTripletText), (New-Object Text.UTF8Encoding($false)))
        $a += @("--overlay-triplets=$ov", '--host-triplet', 'x64-linux')
    } elseif ($OnLinux) {
        # Cross build: x64-windows overlay triplet with the clang-cl + xwin toolchain (TripletLinux, in
        # tools/linux/install_requirements_linux.ps1). Always Release only: xwin does not have the Debug CRT.
        if ($VcpkgWithDebug) { Warn '-VcpkgWithDebug does not apply on Linux (xwin does not download the Debug CRT): Release only' }
        $ov = PathOf $WorkDir 'triplets'
        TripletLinux $ov
        $a += @("--overlay-triplets=$ov", '--host-triplet', 'x64-linux')
    } elseif (-not $VcpkgWithDebug) {
        # Overlay triplet with the SAME name (x64-windows) and VCPKG_BUILD_TYPE release: does not build the Debug half
        # (ffmpeg takes almost twice as long with it) and installed\x64-windows stays where the build and dev.local.ps1 look for it.
        $ov = PathOf $WorkDir 'triplets'
        New-Item -ItemType Directory -Path $ov -Force | Out-Null
        $base = PathOf $Vcpkg 'triplets\x64-windows.cmake'
        if (-not (Test-Path -LiteralPath $base)) { Fail "$base does not exist" }
        $txt = [IO.File]::ReadAllText($base).TrimEnd() + "`r`nset(VCPKG_BUILD_TYPE release)`r`n"
        [IO.File]::WriteAllText((PathOf $ov 'x64-windows.cmake'), $txt, (New-Object Text.UTF8Encoding($false)))
        $a += "--overlay-triplets=$ov"
        Info 'Release only (-VcpkgWithDebug to also build Debug)'
    }
    if ($VcpkgCache) {
        if (-not (Test-Path -LiteralPath $VcpkgCache)) { Fail "the cache $VcpkgCache does not exist" }
        # Only useful if the whole ABI matches: vcpkg commit, triplet and exact version of the VS compiler.
        $env:VCPKG_BINARY_SOURCES = "clear;default,readwrite;files,$VcpkgCache,read"
        Info "binary cache: $VcpkgCache (what matches is not built)"
    }
    Info "installing $($missing -join ', ') (vcpkg builds them from source; if it is interrupted, -From 5 continues where it stopped)"
    Run (VcpkgExe) $a 'vcpkg install'
    $missing = @(MissingPorts)
    if ($missing.Count) { Fail "vcpkg finished but these are missing: $($missing -join ', ')" }
    $script:Done.Add('vcpkg libraries (installed now)')
}

function ReadRequirements {
    $req = PathOf $Root 'tools\requirements.txt'
    if (-not (Test-Path -LiteralPath $req)) { Fail "$req is missing (it comes with the repo: check the .gitignore and git add tools/requirements.txt)" }
    $h = [ordered]@{}
    foreach ($l in Get-Content -LiteralPath $req) {
        $l = $l.Trim(); if (-not $l -or $l.StartsWith('#')) { continue }
        if ($l -notmatch '^([A-Za-z0-9_.-]+)==(\S+)$') { Fail "requirements.txt: '$l' is not name==version (exact versions are pinned)" }
        $h[$Matches[1].ToLower().Replace('_', '-')] = $Matches[2]
    }
    return $h
}
# What requirements.txt asks for and is not there (or is in another version) according to pip freeze.
function FreezeDiff($req, [string[]]$freeze) {
    $have = @{}
    foreach ($l in $freeze) { if ($l -match '^([A-Za-z0-9_.-]+)==(\S+)$') { $have[$Matches[1].ToLower().Replace('_', '-')] = $Matches[2] } }
    $d = @()
    foreach ($k in $req.Keys) {
        if (-not $have.ContainsKey($k)) { $d += "$k (missing)" }
        elseif ($have[$k] -ne $req[$k]) { $d += "$k $($have[$k]) ($($req[$k]) requested)" }
    }
    return $d
}
# AP_VENV_HEAL: the venv of framework\private is generated (it only holds the packages of requirements.txt), so a broken one
# is repaired or deleted and created again without asking. A run that crashes in the middle of "python -m venv" leaves
# python.exe without pip (or without pyvenv.cfg): step 6 used to trust python.exe and failed with "No module named pip",
# and the same failure came back on every run until the folder was deleted by hand.
function VenvRemove([string]$venv) {
    $sep = [IO.Path]::DirectorySeparatorChar
    $full = [IO.Path]::GetFullPath($venv).TrimEnd('\', '/') + $sep
    $priv = [IO.Path]::GetFullPath((PathOf $Framework 'private')).TrimEnd('\', '/') + $sep
    if ($full.Length -le $priv.Length -or -not $full.StartsWith($priv, [StringComparison]::OrdinalIgnoreCase)) { Fail "will not delete $venv (it is not inside $priv)" }
    try { Remove-Item -LiteralPath $venv -Recurse -Force -ErrorAction Stop }
    catch { Fail "could not delete the broken venv $venv ($($_.Exception.Message)): close whatever uses it (a Python console, an editor) and run again, or delete that folder by hand" }
}
function VenvPipOk([string]$py) {
    if (-not (Test-Path -LiteralPath $py)) { return $false }
    return ((RunCapture $py @('-m', 'pip', '--version')).Code -eq 0)
}
function VenvCreate([string]$venv) {
    $base = DetectPython
    if (-not $base -or -not (& $ToolSpecs.python.Meets $base.Version)) { Fail 'Python 3.12 is missing (step 2)' }
    try { Run $base.Path @('-m', 'venv', $venv) 'python -m venv' }
    catch { if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force -ErrorAction SilentlyContinue }; throw }
    Info "venv created with $($base.Path) ($($base.Text))"
}
function PipTry([string]$py, [string[]]$a) {
    try { Run $py $a 'pip install'; return $true }
    catch { Warn "$($_.Exception.Message)"; return $false }
}
function Step6 {
    $venv = PathOf $Framework 'private\venv'
    $py = if ($OnLinux) { PathOf $venv 'bin/python' } else { PathOf $venv 'Scripts\python.exe' }
    $reqTxt = PathOf $Root 'tools\requirements.txt'
    if ($Check -and -not (Test-Path -LiteralPath $reqTxt)) { Problem "$reqTxt is missing"; return }
    $req = ReadRequirements
    if (Test-Path -LiteralPath $venv) {
        $cfg = PathOf $venv 'pyvenv.cfg'
        $ver = ''
        if (Test-Path -LiteralPath $cfg) { foreach ($l in Get-Content -LiteralPath $cfg) { if ($l -match '^\s*version(_info)?\s*=\s*(\S+)') { $ver = $Matches[2] } } }
        $v = ParseVersion $ver
        if (-not $ver -or -not (Test-Path -LiteralPath $py)) {
            # no pyvenv.cfg or no python: "python -m venv" was interrupted (a crash, a closed window). Nothing to keep in there.
            $t = "the venv $venv is incomplete (no pyvenv.cfg or no python: an interrupted install?)"
            if ($Check) { Problem $t; return }
            Warn "${t}: deleting it to create it again"
            VenvRemove $venv
        }
        elseif (-not $v -or -not (& $ToolSpecs.python.Meets $v)) {
            $t = "the venv $venv is from Python '$ver' ($($ToolSpecs.python.Rule) requested)"
            if ($Check) { Problem $t; return }
            if (-not (Ask "$t. Set it aside as venv.old and create a new one?")) { Fail $t }
            if (Test-Path -LiteralPath "$venv.old") { Fail "$venv.old already exists: delete it by hand" }
            Move-Item -LiteralPath $venv -Destination "$venv.old"
            Warn "the previous venv was kept in $venv.old"
        }
    }
    $created = $false
    if (-not (Test-Path -LiteralPath $venv)) {
        if ($Check) { Problem "there is no venv in $venv"; return }
        VenvCreate $venv
        $created = $true
    }
    if (-not (VenvPipOk $py)) {
        $t = "the venv $venv has no working pip (an interrupted install, or the Python it was made from was moved or removed)"
        if ($Check) { Problem $t; return }
        Warn "${t}: trying python -m ensurepip"
        $ep = RunCapture $py @('-m', 'ensurepip', '--upgrade', '--default-pip')
        if (VenvPipOk $py) { Info 'pip repaired in the venv' }
        else {
            if ($created) { Fail "pip does not work in the venv that was just created: $($ep.Output -join ' | ')" }
            Warn 'ensurepip did not fix it: deleting the venv and creating it again'
            VenvRemove $venv
            VenvCreate $venv
            $created = $true
            if (-not (VenvPipOk $py)) { Fail "pip does not work in the new venv either (python -m venv does not bring pip?): $py" }
        }
    }
    $d = @(FreezeDiff $req (RunCapture $py @('-m', 'pip', 'freeze')).Output)
    if ($d.Count) {
        if ($Check) { Problem "venv: $($d -join ', ')"; return }
        Info "venv: $($d -join ', ')"
        $pipArgs = @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', $reqTxt)
        $ok = PipTry $py $pipArgs
        if (-not $ok) {
            Warn 'pip install failed: trying again without the pip cache (a corrupt cached download is a usual cause)'
            $ok = PipTry $py ($pipArgs + '--no-cache-dir')
        }
        if (-not $ok -and -not $created) {
            Warn 'it keeps failing: deleting the venv and creating it again'
            VenvRemove $venv
            VenvCreate $venv
            $created = $true
            if (-not (VenvPipOk $py)) { Fail "pip does not work in the new venv either: $py" }
            $ok = PipTry $py $pipArgs
        }
        if (-not $ok) { Fail "pip install failed three ways (no network? a firewall?). By hand: `"$py`" -m pip install -r `"$reqTxt`"" }
        $d = @(FreezeDiff $req (RunCapture $py @('-m', 'pip', 'freeze')).Output)
        if ($d.Count) { Fail "pip finished but the venv is still different: $($d -join ', ')" }
    }
    $lz = RunCapture $py @('-c', 'import lz4.block, capstone; print(capstone.__version__)')
    if ($lz.Code -ne 0) { Problem "the venv cannot import lz4/capstone: $($lz.Output -join ' | ')"; return }
    Info "venv OK: $(($req.Keys | ForEach-Object { "$_ $($req[$_])" }) -join ', ')"
    $script:Done.Add('venv (exact versions of requirements.txt)')
}

# AP_DROP_UNUSED: tools\nsextract is built here (recomp_tsukihime.ps1 uses only it; nstool, its fallback, is gone), so a
# problem with .NET or with NuGet shows up now and not in the middle of a recompile. Same rule as recomp: rebuilt when a
# source is newer than the dll.
function Step7 {
    foreach ($old in @((PathOf $Root 'tools\nstool.exe'), (PathOf $Root 'tools/nstool'))) {
        if (Test-Path -LiteralPath $old -PathType Leaf) { Info "$old is no longer used (nsextract replaces it): you can delete it" }
    }
    $proj = PathOf $Root 'tools\nsextract\nsextract.csproj'
    $dll = PathOf $Root 'tools\nsextract\bin\Release\net10.0\nsextract.dll'
    if (-not (Test-Path -LiteralPath $proj)) { Problem "$proj is missing (it comes with the repo)"; return }
    $src = @(Get-ChildItem -LiteralPath (Split-Path -Parent $proj) -File | Where-Object { $_.Extension -in '.cs', '.csproj' })
    $newest = ($src | Measure-Object LastWriteTimeUtc -Maximum).Maximum
    if ((Test-Path -LiteralPath $dll) -and (Get-Item -LiteralPath $dll).LastWriteTimeUtc -ge $newest) { Info "nsextract built ($dll)"; $script:Done.Add('nsextract'); return }
    if ($Check) { Problem "nsextract is not built ($dll)"; return }
    $dn = DetectDotnet
    if (-not $dn -or -not $dn.Ok) { Fail '.NET SDK 10 is missing (step 1)' }
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'; $env:DOTNET_NOLOGO = '1'
    Run $dn.Path @('build', $proj, '-c', 'Release', '--nologo', '-v', 'q', '-p:NuGetAudit=false') 'dotnet build (nsextract)'
    if (-not (Test-Path -LiteralPath $dll)) { Fail "the build finished but $dll does not appear" }
    Info 'nsextract built'
    $script:Done.Add('nsextract (built now)')
}

function Step8 {
    $ry = PathOf $Framework 'private\third_party\ryubing'
    if (Test-Path -LiteralPath $ry) {
        # AP_INSTALL_IO: verified before and unchanged since (stamp): the 4310 hashes are not computed again
        $sf = RyubingStampFile
        $quick = $null
        if (Test-Path -LiteralPath $sf) { $quick = TreeStamp $ry; if ((Get-Content -LiteralPath $sf -Raw).Trim() -ne $quick) { $quick = $null } }
        $inv = if ($quick) { @{ Hash = $RyubingHash; Files = $RyubingFiles } } else { TreeInventory $ry }
        if ($inv.Hash -eq $RyubingHash -and -not $quick -and -not $Check) { try { [IO.File]::WriteAllText($sf, (TreeStamp $ry)) } catch { } }
        if ($inv.Hash -eq $RyubingHash) { Info "ryubing a82350bb77: tree identical to the reference one ($($inv.Files) files$(if ($quick) { ', unchanged since it was verified' }))" }
        else {
            $f = PathOf $WorkDir "ryubing_inv_$(Stamp).txt"
            if (-not $Check) { [IO.File]::WriteAllText($f, $inv.Text, (New-Object Text.UTF8Encoding($false))) }
            $t = "ryubing in $ry is not the reference tree ($($inv.Files) files, $RyubingFiles expected)"
            if ($Check) { Problem $t; return }
            Warn "$t; inventory in $f"
            if (-not (Ask 'Set it aside as ryubing.old and download the Codeberg one?')) { Fail $t }
            if (Test-Path -LiteralPath "$ry.old") { Fail "$ry.old already exists: delete it by hand" }
            Move-Item -LiteralPath $ry -Destination "$ry.old"
        }
    }
    if (-not (Test-Path -LiteralPath $ry)) {
        if ($Check) { Problem "$ry is missing" }
        else {
            $dl = PathOf $WorkDir 'downloads'; New-Item -ItemType Directory -Path $dl -Force | Out-Null
            $tgz = PathOf $dl 'ryubing-a82350bb77.tar.gz'
            if (-not (Test-Path -LiteralPath $tgz)) { Download $RyubingUrl $tgz -Retries 3 -TimeoutSec 60 }   # AP_LINUX_POLISH
            $tmp = PathOf $WorkDir 'ryubing.tmp'
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
            New-Item -ItemType Directory -Path $tmp | Out-Null
            try {
                $tar = if ($OnWindows) { "$env:SystemRoot\System32\tar.exe" } else { 'tar' }
                Run $tar @('-xzf', $tgz, '-C', $tmp, '--strip-components=1') 'tar (ryubing)'
                $inv = TreeInventory $tmp
                if ($inv.Hash -ne $RyubingHash) {
                    $f = PathOf $WorkDir "ryubing_inv_$(Stamp).txt"
                    [IO.File]::WriteAllText($f, $inv.Text, (New-Object Text.UTF8Encoding($false)))
                    Remove-Item -LiteralPath $tgz -Force
                    Fail "the Codeberg tarball does not give the reference tree ($($inv.Files) files, $RyubingFiles expected); inventory in $f"
                }
                New-Item -ItemType Directory -Path (Split-Path $ry -Parent) -Force | Out-Null
                Move-Item -LiteralPath $tmp -Destination $ry
            } catch { if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }; throw }
            Info "ryubing extracted into $ry ($RyubingFiles files, verified tree)"
            try { [IO.File]::WriteAllText((RyubingStampFile), (TreeStamp $ry)) } catch { }   # AP_INSTALL_IO
            CleanDownload $tgz   # AP_CLEAN_DOWNLOADS
        }
    }
    if ($script:RyubingOnly) { return }   # AP_INSTALL_PARALLEL: prefetch (the harness needs .NET and the venv: step 8 itself)
    $dll = PathOf $Framework 'private\build\spirv_harness\bin\Release\net10.0\spirv_harness.dll'
    if (Test-Path -LiteralPath $dll) { Info "spirv_harness.dll present ($((Get-Item -LiteralPath $dll).LastWriteTime))"; $script:Done.Add('ryubing + spirv_harness'); return }
    if ($Check) { Problem "$dll is missing"; return }
    $dn = DetectDotnet
    if (-not $dn -or -not $dn.Ok) { Fail '.NET SDK 10 is missing (step 1)' }
    $py = if ($OnLinux) { PathOf $Framework 'private/venv/bin/python' } else { PathOf $Framework 'private\venv\Scripts\python.exe' }
    if (-not (Test-Path -LiteralPath $py)) { Fail 'the venv is missing (step 6): the harness build applies its patches with apply_patch.py' }
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'; $env:DOTNET_NOLOGO = '1'
    Push-Location $Framework
    try { Run $dn.Path @('build', 'tools/maxwell/spirv_harness/SpirvHarness.csproj', '-c', 'Release', '-m:2', "-p:PatchPython=$py", '-p:NuGetAudit=false') 'dotnet build (spirv_harness)' }
    finally { Pop-Location }
    if (-not (Test-Path -LiteralPath $dll)) { Fail "the build finished but $dll does not appear" }
    Info 'spirv_harness built'
    $script:Done.Add('ryubing + spirv_harness (built now)')
}

function Step9 {
    $vi = $null
    $vk = DetectVulkan
    $viNames = if ($OnLinux) { @('bin/vulkaninfo') } else { @('Bin\vulkaninfoSDK.exe', 'Bin\vulkaninfo.exe') }
    if ($vk) { foreach ($n in $viNames) { $p = PathOf $vk.Path $n; if (Test-Path -LiteralPath $p) { $vi = $p; break } } }
    if (-not $vi -and $OnWindows -and (Test-Path -LiteralPath "$env:SystemRoot\System32\vulkaninfo.exe")) { $vi = "$env:SystemRoot\System32\vulkaninfo.exe" }
    if (-not $vi) { $vi = InPath 'vulkaninfo' }
    if (-not $vi) { Warn 'cannot find vulkaninfo (it comes with the Vulkan SDK): the GPU could not be checked'; $script:GpuOk = $null; return }
    $r = RunCapture $vi @()
    $gpus = @(ParseVulkaninfo $r.Output)
    if (-not $gpus.Count) { Warn "vulkaninfo lists no GPU (code $($r.Code)): driver without Vulkan?"; $script:GpuOk = $false; return }
    $any = $false
    foreach ($g in $gpus) {
        $ok = $g.Api -and $g.Api -ge [version]'1.1'
        $t = "GPU $($g.Id): $($g.Name) ($($g.Type)), Vulkan $($g.Api), driver $($g.Driver)"
        $note = if ($ok -and -not $g.Dyn) { ' (no dynamicRendering: render pass objects)' } else { '' }
        if ($ok) { Info "$t -> OK$note"; if ($g.Type -notmatch 'CPU') { $any = $true } } else { Warn "$t -> not usable to play: Vulkan $($g.Api) (1.1 or newer needed)" }
    }
    $script:GpuOk = $any
    if ($any) { $script:Done.Add('GPU with Vulkan 1.1 to play') }
    elseif ($OnLinux) { Warn 'no GPU is usable to play (building is possible): in a VM it is normal (llvmpipe); on a PC, Mesa or NVIDIA Vulkan driver' }
    else { Warn 'no GPU is usable to play (building is possible): update the driver from the manufacturer (Intel Driver & Support Assistant, NVIDIA, AMD)' }
}

function Step10 {
    if (-not $CrossRecomp) { Info 'skipped (no -CrossRecomp)'; return }
    $m = PathOf $Root 'tools\recomp_tsukihime.ps1'
    if (-not (Test-Path -LiteralPath $m)) { Problem "$m is missing"; return }
    $host_ = (Get-Process -Id $PID).Path
    foreach ($ed in (Editions)) {
        Info "recomp_tsukihime.ps1 -Edition $ed -From 0 -To 0"
        $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $m, '-Edition', $ed, '-From', '0', '-To', '0', '-Root', $Root)
        $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        try { & $host_ @a 2>&1 | ForEach-Object { Write-Host "     $_" }; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $prev }
        if ($code -ne 0) { Problem "recomp_tsukihime.ps1 -Edition $ed (step 0) failed" } else { $script:Done.Add("recomp_tsukihime.ps1 step 0 ($ed) OK") }
    }
}

function Step11 {
    $data = PathOf $Root 'data'
    Write-Host ''
    Write-Host '   Status:' -ForegroundColor Green
    foreach ($c in $ToolSpecs.Keys) {
        $e = Status $c
        $t = switch ($e.State) { 'ok' { "OK $($e.Det.Text)" } 'missing' { 'MISSING' } default { "$($e.Det.Text) (does not meet $($ToolSpecs[$c].Rule))" } }
        Write-Host ('     {0,-24} {1}' -f $ToolSpecs[$c].Name, $t)
    }
    foreach ($l in $script:Done) { if ($l -notmatch '^(VS |LLVM|CMake|Git |\.NET|Vulkan|Python|Ninja)') { Write-Host "     $l" } }
    if ($null -ne $script:GpuOk) { Write-Host ('     GPU to play: {0}' -f $(if ($script:GpuOk) { 'OK' } else { 'NO (see the warning of step 9)' })) }

    Write-Host ''
    Write-Host '   By hand (the script does not touch it):' -ForegroundColor Yellow
    $keys = PathOf $data 'prod.keys'
    Write-Host ("     prod.keys   {0}" -f $(if (Test-Path -LiteralPath $keys) { "present in $keys (not read)" } else { "copy your keys to $keys (or to the root: they are moved to data\, AP_ROMFS_DIRECT)" }))
    # The dumps go in the ROOT (an .xci or an .nsp, whichever and of whichever edition: recomp_tsukihime.ps1 looks at the program ID).
    $dumps = @()
    if (Test-Path -LiteralPath $Root) {
        $dumps = @(Get-ChildItem -LiteralPath $Root -File | Where-Object { $_.Extension -in '.xci', '.nsp' } | ForEach-Object { $_.Name })
    }
    $eds = @(Editions)   # AP_INSTALL_FLOW: with ONE edition Editions gives a string, and in Windows PowerShell 5.1 (StrictMode 2) a string has no .Count
    $needed = if ($eds.Count -gt 1) { 'one dump per edition' } else { 'the dump' }
    Write-Host ("     dumps       {0}" -f $(if ($dumps.Count) { "in $Root\: " + ($dumps -join ', ') } else { "copy $needed (.xci or .nsp) to $Root\ (the root, not data\)" }))
    $font = @((PathOf $data 'tsuki_global\fonts\shared_0.ttf'), (PathOf $data 'tsuki\fonts\shared_0.ttf')) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    Write-Host ("     font        {0}" -f $(if ($font) { "present ($font)" } else { 'shared_0.ttf in any folder; passed with -Fonts the first time' }))

    $m = PathOf $Root 'tools\recomp_tsukihime.ps1'
    # recomp_tsukihime.ps1 works out the root from its own location (<root>\tools); -Root only if another one was asked here.
    $extra = ''
    $hereTools = Split-Path -Parent $PSCommandPath
    if ((Split-Path -Parent $hereTools).TrimEnd('\', '/') -ne [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')) { $extra = " -Root `"$Root`"" }
    $fo = if ($font) { '' } else { ' -Fonts <folder with shared_0.ttf>' }
    Write-Host ''
    Write-Host '   Next (in this same console):' -ForegroundColor Cyan
    $dev = @((PathOf $Root 'tools\dev.local.ps1'), (PathOf $Root 'tools\dev_env.ps1')) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $dev) { $dev = PathOf $Root 'tools\dev_env.ps1' }
    Write-Host "     . `"$dev`"    (optional: recomp loads it by itself)"
    # -Fonts goes with the first edition recompiled; the second one takes the font from the first.
    if ($eds -contains 'global') { Write-Host "     & `"$m`" -Edition global$fo$extra"; $fo = '' }
    if ($eds -contains 'japan') { Write-Host "     & `"$m`" -Edition japan$fo$extra" }
    if ($script:Problems.Count) {
        Write-Host ''
        Write-Host '   Problems:' -ForegroundColor Yellow
        foreach ($p in $script:Problems) { Write-Host "     $p" }
    }
}

# ---------------------------------------------------------------------------------------------- main
# ---------------------------------------------------------------------------------------------- AP_INSTALL_FLOW
# Step timing and the -Recomp flow (see tools/patches/apply_install_flow.py).
$script:Times = New-Object System.Collections.ArrayList
$script:InRecomp = ''
$script:RecompBuilt = @()

function FormatSpan([TimeSpan]$t) { '{0:00}:{1:00}:{2:00}.{3}' -f [int][Math]::Floor($t.TotalHours), $t.Minutes, $t.Seconds, [int][Math]::Floor($t.Milliseconds / 100) }

# Runs the function named $fn as step $n (a number, or R1/R2 for the recomp phases) and records how long it took.
function TimedStep([string]$n, [string]$name, [string]$fn) {
    Write-Host ''; Write-Host "== step ${n}: $name" -ForegroundColor Cyan
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try { & $fn }
    finally {
        $sw.Stop()
        [void]$script:Times.Add(@($n, $name, $sw.Elapsed))
        Info ('(took {0})' -f (FormatSpan $sw.Elapsed))
    }
}

function ShowTimes {
    if ($Worker -or -not $script:Times.Count) { return }   # AP_INSTALL_PARALLEL: the background step 5 is shown and recorded by the main run
    Write-Host ''
    Write-Host '   Step times:' -ForegroundColor Green
    $total = [TimeSpan]::Zero
    foreach ($t in $script:Times) { $total += $t[2]; Write-Host ('     {0,-3} {1,-46} {2}' -f $t[0], $t[1], (FormatSpan $t[2])) }
    Write-Host ('     {0,-50} {1}' -f 'total', (FormatSpan $total))
    if ($Check) { return }
    try {
        $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        $lines = @(foreach ($t in $script:Times) { "$stamp`tinstall_requirements`t$Edition`t$($t[0])`t$($t[1])`t$(FormatSpan $t[2])" })
        [IO.File]::AppendAllText((PathOf $script:WorkDir 'step_times.log'), (($lines -join "`r`n") + "`r`n"), (New-Object Text.UTF8Encoding($false)))
    } catch { }
}

# NSP (PFS0 at 0) or XCI (HEAD at 0x100) by the header only: no keys, nothing else of the file is read.
function InputKind([string]$p) {
    $n = 0
    try {
        $fs = [IO.File]::OpenRead($p)
        try { $b = New-Object byte[] 0x104; $n = $fs.Read($b, 0, $b.Length) } finally { $fs.Dispose() }
    } catch { return $null }
    if ($n -ge 4 -and [Text.Encoding]::ASCII.GetString($b, 0, 4) -eq 'PFS0') { return 'nsp' }
    if ($n -ge 0x104 -and [Text.Encoding]::ASCII.GetString($b, 0x100, 4) -eq 'HEAD') { return 'xci' }
    return $null
}

function Early([string]$t) { if ($Recomp) { Problem $t } else { Warn $t } }

# Read-only check of what the user has to provide (prod.keys is only looked for, never read). With -Recomp a problem
# stops the run now; without it, it is a warning. Program ID, base version v0 and edition are checked by recomp (step 1).
function CheckInputs {
    $script:CurrentStep = 0
    $eds = @(Editions)
    if ($Recomp) {
        if (-not $EditionGiven) { Fail '-Recomp needs -Edition global|japan|both (it says how many dumps to expect)' }
        if ($InputFile -and $eds.Count -gt 1) { Fail '-InputFile is a single dump: use it with -Edition global or -Edition japan' }
    }
    $keysPath = if ($Keys) { [IO.Path]::GetFullPath($Keys) } else { PathOf $Root 'data/prod.keys' }
    $rootKeys = PathOf $Root 'prod.keys'   # AP_ROMFS_DIRECT: keys left in the root are moved to data\ (recomp does the same)
    if (-not $Keys -and -not (Test-Path -LiteralPath $keysPath -PathType Leaf) -and (Test-Path -LiteralPath $rootKeys -PathType Leaf)) {
        if ($Check) { Info "prod.keys in the root: it will be moved to $keysPath (not read)" }
        else {
            New-Item -ItemType Directory -Path (Split-Path -Parent $keysPath) -Force | Out-Null
            Move-Item -LiteralPath $rootKeys -Destination $keysPath
            Info "prod.keys moved from the root to $keysPath (not read)"
        }
    } elseif (Test-Path -LiteralPath $keysPath -PathType Leaf) { Info "prod.keys present: $keysPath (not read)" }
    else { Early "prod.keys not found: copy your keys to $keysPath (or to $Root`: it is moved to data\)" }
    $found = @()
    if ($InputFile) {
        $f = [IO.Path]::GetFullPath($InputFile)
        if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { Early "-InputFile $f does not exist" }
        elseif (-not (InputKind $f)) { Early "$f is neither an NSP nor an XCI (header check)" }
        else { $found += $f }
    } elseif (Test-Path -LiteralPath $Root) {
        foreach ($f in @(Get-ChildItem -LiteralPath $Root -File | Where-Object { $_.Extension -in '.xci', '.nsp' })) {
            if (InputKind $f.FullName) { $found += $f.FullName } else { Warn "$($f.Name): neither an NSP nor an XCI (header check): ignored" }
        }
    }
    if ($found.Count) { Info ('dump(s): ' + (($found | ForEach-Object { Split-Path -Leaf $_ }) -join ', ')) }
    if ($found.Count -lt $eds.Count) {
        Early "$($eds.Count) dump(s) (.xci or .nsp) needed for -Edition $Edition in $Root (or -InputFile); found $($found.Count)"
    }
}

# recomp_tsukihime.ps1 in a process of its own: it sees the PATH this run refreshed, so no new console is needed.
function RunRecomp([string]$ed, [int]$from, [int]$to) {
    $m = PathOf $Root 'tools/recomp_tsukihime.ps1'
    if (-not (Test-Path -LiteralPath $m)) { Fail "$m is missing" }
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $m, '-Edition', $ed, '-From', "$from", '-To', "$to", '-Root', $Root)
    if ($InputFile) { $a += @('-InputFile', $InputFile) }
    if ($Keys) { $a += @('-Keys', $Keys) }
    if ($Extract) { $a += '-Extract' }   # AP_ROMFS_DIRECT
    if ($TrimXci) { $a += '-TrimXci' }   # AP_ROMFS_DIRECT
    if ($OnLinux) { $a += @('-Target', $Target) }   # AP_LINUX_TARGET
    $script:InRecomp = "recomp_tsukihime.ps1 -Edition $ed -From $from -To $to"
    Info $script:InRecomp
    $env:NX_VCPKG = $Vcpkg                  # dev_env.ps1 reads it (the recomp process must use the same vcpkg)
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & (Get-Process -Id $PID).Path @a | Out-Host; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $prev }   # Out-Host: shown live, not returned to the caller
    if ($code -ne 0) { Fail "$script:InRecomp failed (code $code)" }
    $script:InRecomp = ''
}
function PhaseR1 { foreach ($ed in (Editions)) { RunRecomp $ed 0 8 } }
function PhaseR2 {
    foreach ($ed in (Editions)) {
        RunRecomp $ed 9 10
        $g = if ($ed -eq 'global') { 'tsukihime_global' } else { 'tsukihime' }
        $exe = PathOf $Framework "build/$g/$g$(if ($NativeLinux) { '' } else { '.exe' })"   # AP_LINUX_TARGET
        if (Test-Path -LiteralPath $exe) { $script:RecompBuilt += $exe }
    }
}

# AP_INSTALL_PARALLEL: step 5 (vcpkg builds its ports, minutes of CPU) in a background process while the next steps run.
# It is this same script with -Worker -From 5 -To 5 -NonInteractive; its output goes to _prepare\vcpkg_background_<date>.log.
$script:VcpkgWorker = $null
function StartVcpkgWorker {
    if ($Check -or $Worker -or $From -gt 5 -or $To -lt 5 -or $env:NX_SERIAL_INSTALL) { return }
    if (-not (Test-Path -LiteralPath (VcpkgExe))) { return }   # step 4 did not leave vcpkg: step 5 in line says why
    if (-not @(MissingPorts).Count -and (FfmpegReady (PathOf $WorkDir "ffmpeg\$FfmpegDirName"))) { return }   # nothing to build
    $out = PathOf $WorkDir "vcpkg_background_$(Stamp).log"
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Worker', '-From', '5', '-To', '5', '-NonInteractive',
           '-Root', $Root, '-Vcpkg', $Vcpkg, '-Edition', $Edition)
    if ($VcpkgWithDebug) { $a += '-VcpkgWithDebug' }
    if ($VcpkgCache) { $a += @('-VcpkgCache', $VcpkgCache) }
    if ($OnLinux) { $a += @('-XwinCrt', $XwinCrt, '-XwinSdk', $XwinSdk) }
    if ($OnLinux) { $a += @('-Target', $Target) }   # AP_LINUX_TARGET
    $p = Start-Process -FilePath (Get-Process -Id $PID).Path -ArgumentList (($a | ForEach-Object { Quote $_ }) -join ' ') -NoNewWindow -PassThru `
         -RedirectStandardOutput $out -RedirectStandardError "$out.err"
    $null = $p.Handle   # without this ExitCode can stay empty in PowerShell 5.1
    $script:VcpkgWorker = @{ P = $p; Out = $out; Sw = [Diagnostics.Stopwatch]::StartNew() }
    Write-Host ''
    Write-Host '== step 5: vcpkg libraries -> in the background while the next steps run' -ForegroundColor Cyan
    Info "output: $out"
}
function JoinVcpkgWorker {
    $w = $script:VcpkgWorker
    if (-not $w) { return }
    $script:VcpkgWorker = $null
    $wait = [Diagnostics.Stopwatch]::StartNew()
    if (-not $w.P.HasExited) { Write-Host ''; Info 'waiting for the vcpkg libraries (step 5, in the background)...' }
    $w.P.WaitForExit()
    $wait.Stop(); $w.Sw.Stop()
    $code = -1
    try { $code = $w.P.ExitCode } catch { }
    if ($null -eq $code) { $code = -1 }
    $lines = @()
    foreach ($f in @($w.Out, "$($w.Out).err")) { if (Test-Path -LiteralPath $f) { $lines += @(Get-Content -LiteralPath $f | Where-Object { $_ -match '\S' }) } }
    $err = "$($w.Out).err"
    if ((Test-Path -LiteralPath $err) -and (Get-Item -LiteralPath $err).Length -eq 0) { Remove-Item -LiteralPath $err -Force -ErrorAction SilentlyContinue }
    # Only the time spent waiting for it counts in the table (the rest overlapped other steps), so the total stays wall time.
    [void]$script:Times.Add(@('5', ('vcpkg libraries (bg {0}; waited)' -f (FormatSpan $w.Sw.Elapsed)), $wait.Elapsed))
    Write-Host ''
    Write-Host ('== step 5: vcpkg libraries (in the background) finished: {0} in total, {1} of them waited for here' -f (FormatSpan $w.Sw.Elapsed), (FormatSpan $wait.Elapsed)) -ForegroundColor Cyan
    foreach ($l in @($lines | Select-Object -Last 8)) { Info "| $l" }
    if ($code -ne 0) { $script:CurrentStep = 5; Fail "step 5 (vcpkg libraries, in the background) failed (code $code); its whole output is in $($w.Out)" }
}

function ResolveRoot {
    if ($Root) { return [IO.Path]::GetFullPath($Root) }
    $here = Split-Path -Parent $PSCommandPath
    $up = Split-Path -Parent $here
    if ((Split-Path -Leaf $here) -eq 'tools' -and ((Test-Path -LiteralPath (PathOf $up '.git')) -or (Test-Path -LiteralPath (PathOf $up 'framework')))) { return $up }
    throw '-Root is missing (the port folder, e.g. -Root C:\src\tsukire-pc-recomp): this script is not in <root>\tools of a clone'
}

# Linux: tools, steps 0-2 and 11 of its own (they redefine the functions above; the rest is shared).
if ($OnLinux) {
    $nxLinux = Join-Path $PSScriptRoot 'linux/install_requirements_linux.ps1'
    if (-not (Test-Path -LiteralPath $nxLinux)) { Write-Host "ERROR: $nxLinux is missing (is it in the repo? check that the .gitignore lets tools/linux/*.ps1 through)" -ForegroundColor Red; exit 1 }
    . $nxLinux
}

$StepNames = @('precheck', 'system (administrator)', 'user', 'repos', 'vcpkg', 'vcpkg libraries', 'venv', 'nsextract',
               'ryubing + harness', 'gpu', 'cross check with recomp_tsukihime', 'summary')

# AP_ASK_FIRST: every question of the install, right after step 0, so the run does not stop later to ask: the
# Microsoft license of the Windows CRT/SDK (xwin; -AcceptLicense accepts it on the command line) and, on Linux, the
# sudo of step 1 (system programs), whose password is cached now with "sudo -v".
$script:SudoAsked = $false
function AskFirst {
    if ($Check -or $To -lt 1) { return }
    $asked = $false
    $crt = ($OnLinux -or $script:UseXwin) -and [bool](Get-Command XwinOk -ErrorAction SilentlyContinue)
    if ($crt -and $env:XWIN_ACCEPT_LICENSE -ne 'true' -and -not (XwinOk)) {
        Write-Host ''
        Info 'xwin downloads the MSVC CRT/STL and the Windows SDK from Microsoft. Their license:'
        Info '  https://go.microsoft.com/fwlink/?LinkId=2086102'
        if ($AcceptLicense) { Info 'accepted with -AcceptLicense'; $env:XWIN_ACCEPT_LICENSE = 'true' }
        elseif (-not $NonInteractive) {
            $asked = $true
            if (-not (Ask 'Do you accept the Microsoft license of the CRT/SDK (the same one Visual Studio asks for)?')) {
                Fail "license not accepted: without the CRT/SDK the game cannot be built (nothing was installed)$(if (-not $OnLinux) { '; -Toolchain vs uses Visual Studio instead' })"
            }
            $env:XWIN_ACCEPT_LICENSE = 'true'   # only for this run and the processes it starts
        }
    }
    if ($OnLinux -and $From -le 1 -and -not $NonInteractive -and [bool](Get-Command MissingSystem -ErrorAction SilentlyContinue)) {
        $f = @(MissingSystem)
        $g = PackageManager
        if ($f.Count -and $g) {
            $pkgs = @($f | ForEach-Object { $SystemPkgs[$_][$g] } | Sort-Object -Unique)
            $asked = $true
            if (-not (Ask "Step 1 installs with sudo: $($pkgs -join ' '). Go ahead?")) { Fail "$($f -join ', ') are missing: install them with: sudo $((SystemCommand $g $pkgs) -join ' ')" }
            & sudo -v
            if ($LASTEXITCODE -ne 0) { Fail 'sudo did not accept the password' }
            $script:SudoAsked = $true
        }
    }
    if ($asked) { Info 'no more questions: the rest runs on its own' }
}

function Main {
    if ($From -gt $To) { throw "-From $From greater than -To $To" }
    $script:Root = ResolveRoot
    $script:Framework = PathOf $script:Root 'framework'
    $script:WorkDir = if ((Test-Path -LiteralPath $script:Root) -or -not $Check) { PathOf $script:Root '_prepare' } else { PathOf ([IO.Path]::GetTempPath()) 'tsuki_prepare' }
    New-Item -ItemType Directory -Path $script:WorkDir -Force | Out-Null
    if ($AdminOnly) { AdminMode; return 0 }
    if ($Chain) { return (RunChain $Chain) }   # AP_TOOLCHAIN_XWIN: one chain of step 1 (xwin); its output is captured by the parent
    $log = PathOf $script:WorkDir "install_requirements_$(Stamp).log"
    try { Start-Transcript -Path $log | Out-Null } catch { $log = '(no log)' }
    Write-Host "install_requirements: root $script:Root, edition $Edition, steps $From..$To$(if ($Check) { ', check only' })$(if ($NonInteractive) { ', no questions' }); log $log"
    $code = 0
    $encPrev = $null
    try { $encPrev = [Console]::OutputEncoding; [Console]::OutputEncoding = New-Object Text.UTF8Encoding($false) } catch { }
    try {
        $script:CurrentStep = 0
        if (-not $Worker) { TimedStep 0 $StepNames[0] 'Step0'; CheckInputs; AskFirst }   # AP_ASK_FIRST
        $order = @(1..11)
        # AP_INSTALL_PARALLEL: V5 starts step 5 in the background (vcpkg), J5 waits for it and checks it in line
        if (-not $Check) { $order = @(1, 2, 3, 4, 'V5', 6, 7, 8, 9, 'J5', 10, 11) }
        if ($Worker) { $order = @(5) }
        elseif ($Recomp -and $Check) { Info '-Recomp is not run with -Check (the inputs above were checked)' }
        elseif ($Recomp) { $order = @(1, 2, 3, 4, 'V5', 6, 7, 8, 'R1', 'J5', 'R2', 9, 10, 11) }   # inputs checked first (CheckInputs); recomp 0-8 does not need vcpkg
        foreach ($n in $order) {
            if ($n -is [string]) {
                if ($n -eq 'V5' -and $From -le 5 -and $To -ge 5) {
                    $script:CurrentStep = 5
                    StartVcpkgWorker
                    if (-not $script:VcpkgWorker) { TimedStep 5 $StepNames[5] 'Step5' }
                }
                if ($n -eq 'J5' -and $script:VcpkgWorker) { JoinVcpkgWorker; $script:CurrentStep = 5; TimedStep 5 "$($StepNames[5]) (check)" 'Step5' }
                if ($n -eq 'R1' -and $To -ge 8) { TimedStep 'R1' 'recomp steps 0-8: identify, extract, shaders' 'PhaseR1' }
                if ($n -eq 'R2' -and $To -ge 5) { TimedStep 'R2' 'recomp steps 9-10: build' 'PhaseR2' }
                continue
            }
            if ($n -lt $From -or $n -gt $To) { continue }
            $script:CurrentStep = $n
            TimedStep $n $StepNames[$n] "Step$n"
        }
        if ($To -lt 11 -and -not $Worker) { Write-Host ''; Write-Host "   (summary: step 11)" }   # AP_INSTALL_PARALLEL
        if ($script:RecompBuilt.Count) {
            Write-Host ''; Write-Host '   Built:' -ForegroundColor Green
            foreach ($x in $script:RecompBuilt) { Write-Host "     $x" }
        }
        if ($script:Problems.Count) { $code = 1 }
    } catch {
        Write-Host ''
        Write-Host "ERROR in $(if ($script:InRecomp) { 'the recompile' } else { "step $($script:CurrentStep)" }): $($_.Exception.Message)" -ForegroundColor Red
        if ($script:InRecomp) { Write-Host "Run the same command again once it is fixed: the steps already done are skipped (log: $log)." -ForegroundColor Red }
        else { Write-Host "Resume with -From $($script:CurrentStep) once it is fixed (log: $log)." -ForegroundColor Red }
        $code = 1
    } finally {
        if ($script:VcpkgWorker) {   # AP_INSTALL_PARALLEL: something else failed while step 5 was building: wait for it
            try { JoinVcpkgWorker } catch { Write-Host "   $($_.Exception.Message)" -ForegroundColor Red; $code = 1 }
        }
        ShowTimes
        if ($encPrev) { try { [Console]::OutputEncoding = $encPrev } catch { } }
        try { Stop-Transcript | Out-Null } catch { }
    }
    if ($code -eq 0) { Write-Host ''; Write-Host 'Done.' -ForegroundColor Green }
    return $code
}

# AP_LINUX_TARGET: -Target linux needs no Windows CRT/SDK, so the questions asked first (AskFirst) leave out its
# Microsoft license: for that call only it is taken as not needed (XWIN_ACCEPT_LICENSE); nothing of xwin is downloaded.
if ($NativeLinux) {
    $script:AskFirstBase = ${function:AskFirst}
    function AskFirst {
        $prev = $env:XWIN_ACCEPT_LICENSE
        $env:XWIN_ACCEPT_LICENSE = 'true'
        try { & $script:AskFirstBase } finally { $env:XWIN_ACCEPT_LICENSE = $prev }
    }
    # vcpkg does not build again a port that is already installed when the triplet changes: if the overlay triplet that
    # was used is not the current one (NativeTripletText; e.g. an sdl3 built without audio before 2026-11-18), sdl3 is
    # removed first so step 5 builds it again with the current options.
    $script:Step5Base = ${function:Step5}
    function Step5 {
        $tri = PathOf $WorkDir 'triplets-linux/x64-linux.cmake'
        $have = @()
        if (Test-Path -LiteralPath (VcpkgExe)) { $have = @((RunCapture (VcpkgExe) @('list', 'sdl3')).Output | Where-Object { $_ -match '^sdl3(\[[^\]]*\])?:x64-linux\s' }) }
        $old = if (Test-Path -LiteralPath $tri) { [IO.File]::ReadAllText($tri) } else { '' }
        if ($have.Count -and $old -ne (NativeTripletText)) {
            if ($Check) { Problem 'sdl3 (x64-linux) was built with other options (no audio, udev, ...): step 5 builds it again' }
            else {
                Info 'sdl3 (x64-linux) was built with other options than the current triplet (no audio, udev, ...): removing it so it is built again'
                Run (VcpkgExe) @('remove', 'sdl3:x64-linux', '--recurse') 'vcpkg remove sdl3'
            }
        }
        & $script:Step5Base
    }
}

# AP_QUICKEDIT (apply_quickedit_off.py): QuickEdit off while the script runs, so a click in the console does not pause it.
# DisableQuickEdit returns the previous console input mode (or $null if there is no console / not Windows).
function DisableQuickEdit {
    if (-not $OnWindows) { return $null }
    try {
        if (-not ('NxConsoleMode' -as [type])) {
            Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class NxConsoleMode {
    [DllImport("kernel32.dll")] static extern IntPtr GetStdHandle(int n);
    [DllImport("kernel32.dll")] static extern bool GetConsoleMode(IntPtr h, out uint m);
    [DllImport("kernel32.dll")] static extern bool SetConsoleMode(IntPtr h, uint m);
    public static long Get() { uint m; return GetConsoleMode(GetStdHandle(-10), out m) ? (long)m : -1; }
    public static bool Set(long m) { return m >= 0 && SetConsoleMode(GetStdHandle(-10), (uint)m); }
}
'@
        }
        $old = [NxConsoleMode]::Get()
        if ($old -lt 0) { return $null }
        if (($old -band 0x40) -eq 0) { return $null }   # QuickEdit was already off: nothing to change or restore
        # ENABLE_QUICK_EDIT_MODE = 0x40; the change only applies together with ENABLE_EXTENDED_FLAGS = 0x80
        if (-not [NxConsoleMode]::Set((($old -band (-bnot 0x40)) -bor 0x80))) { return $null }
        Write-Host '   (console QuickEdit is off while this runs: a click no longer pauses the output)'
        return $old
    } catch { return $null }
}
function RestoreConsoleMode($old) {
    if ($null -eq $old) { return }
    try { [void][NxConsoleMode]::Set(([long]$old -bor 0x80)) } catch { }
}

# AP_TOOLCHAIN_XWIN: Windows without VS Build Tools, only when chosen (-Toolchain xwin, or auto with the prebuilt pack
# pinned). Loaded here, after every function of this script, because it redefines some of them (steps, StartVcpkgWorker).
$script:UseXwin = $false
if ($OnWindows) {
    $nxXwin = Join-Path $PSScriptRoot 'internal/install_requirements_xwin.ps1'
    if (Test-Path -LiteralPath $nxXwin) { . $nxXwin }
    elseif ($Toolchain -eq 'xwin') { Write-Host "ERROR: $nxXwin is missing (is it in the repo?)" -ForegroundColor Red; exit 1 }
}
if ($script:UseXwin) {
    $StepNames[1] = 'tools (per user, in parallel; xwin)'; $StepNames[4] = 'vcpkg (not needed)'; $StepNames[5] = 'libraries (prebuilt pack)'
    $StepNames[8] = 'spirv_harness'
}
if ($FunctionsOnly) { return }
$nxConsoleMode = DisableQuickEdit
try { $c = Main } finally { RestoreConsoleMode $nxConsoleMode }
exit $c