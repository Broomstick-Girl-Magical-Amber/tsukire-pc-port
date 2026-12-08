# regen_tsuki.ps1 - Regenerates the recompiled code of Tsukihime (python -m recomp) with the game options.
#
#   .\regen_tsuki.ps1               # main
#   .\regen_tsuki.ps1 main, sdk     # several modules
#
# Recompiler options specific to Tsukihime (environment variables, only during this run):
#   NX_RECOMP_JT_LSR=1  jump tables with an "lsr + cmp" check (apply_jt_lsr.py; crash main+9eba4)
#   NX_RECOMP_JT_MOV=1  jump tables with the bound in a register (apply_jt_mov.py, made for the global): the base main has
#                       none; the main of the updates of updates\ does (main+999e0, crash "call into the middle" main+99a2c)
#   NX_RECOMP_HOOKS     functions emitted as <name>_orig + a stub to a native hook (apply_recomp_hooks.py, AP_RECOMP_HOOKS;
#                       hooks in games\tsukihime_common\hle_hooks_tsuki.cpp): main+0xa90c0 (file name lookup, checked
#                       by size and first word) and the sdk memcmp
# After: cmake --build build\tsukihime
# Paths relative to the script: <root>\tools\internal\regen_tsuki.ps1 -> the root is two folders up (or -Root <folder>).
# -MainNso <file>: recompiles main from that NSO instead of <data>\exefs\main (the main of a patch in mods\, recomp_tsukihime.ps1).
param([string[]]$Modules = @('main'), [string]$Root = '', [string]$MainNso = '')

$ErrorActionPreference = 'Stop'
if (-not $Root) { $Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }   # <root>\tools\internal\ -> <root>
$Root = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')
$Framework = Join-Path $Root 'framework'
$ExeFS = Join-Path $Root 'data\tsuki\exefs'
$Gen = Join-Path $Root 'data\tsuki\gen'
# AP_RECIPE (apply_recipe.py): the bases and the recompiler options (NX_RECOMP_*) of the japan edition come from
# tools\internal\recipe.json. They are set right before each module, after the NX_RECOMP_* lines of this script (other
# patchers own them), so the recipe wins; every variable they set is given back as it was at the end.
. (Join-Path $PSScriptRoot 'recipe.ps1')
$Recipe = RecipeRead
$Bases = RecipeBases $Recipe
$RecipeSaved = $null
$OnLinux = [bool]((Test-Path variable:IsLinux) -and $IsLinux)   # PowerShell 7 on Linux (in 5.1 the variable does not exist)
$Python = if ($OnLinux) { Join-Path $Framework 'private/venv/bin/python' } else { Join-Path $Framework 'private\venv\Scripts\python.exe' }

# The build has to read from the same folder that is regenerated.
$cache = Join-Path $Framework 'build\tsukihime\CMakeCache.txt'
# AP_CACHE_MOVED: a build configured in another folder or PC (the port folder was copied) is configured again by step 9
# of recomp_tsukihime.ps1: no check for it.
$cacheHome = ''
if (Test-Path $cache) {
    $h = Select-String -Path $cache -Pattern '^CMAKE_HOME_DIRECTORY:[A-Z]+=(.*)$' | Select-Object -First 1
    if ($h) { $cacheHome = ($h.Matches[0].Groups[1].Value -replace '\\', '/').TrimEnd('/') }
}
if ((Test-Path $cache) -and (-not $cacheHome -or $cacheHome -eq (($Framework -replace '\\', '/').TrimEnd('/')))) {
    $line = Select-String -Path $cache -Pattern '^NX_GEN_DIR:' | Select-Object -First 1
    if ($line -and ($line.Line -replace '\\', '/') -notmatch [regex]::Escape(($Gen -replace '\\', '/'))) {
        throw "build\tsukihime uses another folder of generated code: $($line.Line)"
    }
}
if (-not (Select-String -Path (Join-Path $Framework 'recomp\analysis.py') -Pattern '_JT_LSR = ' -Quiet)) {
    throw 'recomp\analysis.py without apply_jt_lsr.py version 2: apply it first'
}
if (-not (Select-String -Path (Join-Path $Framework 'recomp\analysis.py') -Pattern '_JT_MOV = ' -Quiet)) {
    throw 'recomp\analysis.py without apply_jt_mov.py: apply it first'
}
# AP_RECOMP_HOOKS: native hooks for hot functions
if (-not (Select-String -Path (Join-Path $Framework 'recomp\__main__.py') -Pattern 'AP_RECOMP_HOOKS' -Quiet)) {
    throw 'recomp\__main__.py without apply_recomp_hooks.py: apply it first'
}

$prev = $env:NX_RECOMP_JT_LSR
$env:NX_RECOMP_JT_LSR = '1'
$prevJtMov = $env:NX_RECOMP_JT_MOV
$env:NX_RECOMP_JT_MOV = '1'
$prevHooks = $env:NX_RECOMP_HOOKS  # AP_RECOMP_HOOKS
$env:NX_RECOMP_HOOKS = 'main:tsuki_lookup:0xa90c0,0x1278,0xd10283ff;sdk:memcmp:memcmp'
Push-Location $Framework
try {
    foreach ($m in $Modules) {
        if (-not $Bases.ContainsKey($m)) { throw "unknown module: $m (known: $($Bases.Keys -join ', '))" }
        if ("$env:NX_RECOMP_HOOKS" -notlike '*:tsuki_name_table:*') { $env:NX_RECOMP_HOOKS = "$env:NX_RECOMP_HOOKS;main:tsuki_name_table:0x56720,0xa88,0xd10143ff" }  # AP_HOOK_NAME_TABLE
        RecipeEnvApply $Recipe 'japan' ([ref]$RecipeSaved)  # AP_RECIPE
        Write-Host "== recomp $m (base $($Bases[$m]), $(RecipeEnvText $Recipe 'japan'))"
        $src = if ($m -eq 'main' -and $MainNso) { [IO.Path]::GetFullPath($MainNso) } else { Join-Path $ExeFS $m }
        if ($src -ne (Join-Path $ExeFS $m)) { Write-Host "   main from $src" }
        & $Python -m recomp $src (Join-Path $Gen $m) --name $m --base $Bases[$m]
        if ($LASTEXITCODE -ne 0) { throw "recomp $m failed ($LASTEXITCODE)" }
    }
} finally {
    Pop-Location
    RecipeEnvRestore $RecipeSaved  # AP_RECIPE: before the lines below give back their own
    if ($null -eq $prev) { Remove-Item Env:NX_RECOMP_JT_LSR -ErrorAction SilentlyContinue } else { $env:NX_RECOMP_JT_LSR = $prev }
    if ($null -eq $prevJtMov) { Remove-Item Env:NX_RECOMP_JT_MOV -ErrorAction SilentlyContinue } else { $env:NX_RECOMP_JT_MOV = $prevJtMov }
    if ($null -eq $prevHooks) { Remove-Item Env:NX_RECOMP_HOOKS -ErrorAction SilentlyContinue } else { $env:NX_RECOMP_HOOKS = $prevHooks }  # AP_RECOMP_HOOKS
}
Write-Host 'Done. Now: cmake --build build\tsukihime'