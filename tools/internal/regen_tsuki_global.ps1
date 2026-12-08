# regen_tsuki_global.ps1 - Regenerates the recompiled code of Tsukihime global edition (python -m recomp) with the game options.
#
#   .\regen_tsuki_global.ps1        # main
#   .\regen_tsuki_global.ps1 main, sdk  # several modules
#
# Recompiler options specific to Tsukihime (environment variables, only during this run):
#   NX_RECOMP_JT_LSR=1  jump tables with an "lsr + cmp" check (apply_jt_lsr.py; crash main+9eba4)
#   NX_RECOMP_JT_MOV=1  jump tables with the bound in a register (apply_jt_mov.py; crash main+9708c)
# After: cmake --build build\tsukihime_global
# Paths relative to the script: <root>\tools\internal\regen_tsuki_global.ps1 -> the root is two folders up (or -Root <folder>).
# -MainNso <file>: recompiles main from that NSO instead of <data>\exefs\main (the main of a patch in mods\, recomp_tsukihime.ps1).
param([string[]]$Modules = @('main'), [string]$Root = '', [string]$MainNso = '')

$ErrorActionPreference = 'Stop'
if (-not $Root) { $Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }   # <root>\tools\internal\ -> <root>
$Root = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')
$Framework = Join-Path $Root 'framework'
$ExeFS = Join-Path $Root 'data\tsuki_global\exefs'
$Gen = Join-Path $Root 'data\tsuki_global\gen'
# AP_RECIPE (apply_recipe.py): the bases and the recompiler options (NX_RECOMP_*) of the global edition come from
# tools\internal\recipe.json. They are set right before each module, after the NX_RECOMP_* lines of this script (other
# patchers own them), so the recipe wins; every variable they set is given back as it was at the end.
. (Join-Path $PSScriptRoot 'recipe.ps1')
$Recipe = RecipeRead
$Bases = RecipeBases $Recipe
$RecipeSaved = $null
$OnLinux = [bool]((Test-Path variable:IsLinux) -and $IsLinux)   # PowerShell 7 on Linux (in 5.1 the variable does not exist)
$Python = if ($OnLinux) { Join-Path $Framework 'private/venv/bin/python' } else { Join-Path $Framework 'private\venv\Scripts\python.exe' }

# The build has to read from the same folder that is regenerated.
$cache = Join-Path $Framework 'build\tsukihime_global\CMakeCache.txt'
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
        throw "build\tsukihime_global uses another folder of generated code: $($line.Line)"
    }
}
if (-not (Select-String -Path (Join-Path $Framework 'recomp\analysis.py') -Pattern '_JT_LSR = ' -Quiet)) {
    throw 'recomp\analysis.py without apply_jt_lsr.py version 2: apply it first'
}
# AP_JT_FUERA: jump table cases outside the function (sdk+0x5c5164 of SDK 17.5.4)
if (-not (Select-String -Path (Join-Path $Framework 'recomp\emit.py') -Pattern '_JT_FUERA = ' -Quiet)) {
    throw 'recomp\emit.py without apply_jt_outside.py: apply it first'
}

# AP_RELR: RELR relocations of SDK 17.5.4
if (-not (Select-String -Path (Join-Path $Framework 'recomp\nso.py') -Pattern '_RELR = ' -Quiet)) {
    throw 'recomp\nso.py without apply_relr.py: apply it first'
}
# AP_JT_MOV: jump tables with the bound in a register (main+97000 of the global)
if (-not (Select-String -Path (Join-Path $Framework 'recomp\analysis.py') -Pattern '_JT_MOV = ' -Quiet)) {
    throw 'recomp\analysis.py without apply_jt_mov.py: apply it first'
}
$prev = $env:NX_RECOMP_JT_LSR
$env:NX_RECOMP_JT_LSR = '1'
$prevFuera = $env:NX_RECOMP_JT_FUERA  # AP_JT_FUERA
$env:NX_RECOMP_JT_FUERA = '1'
$prevRelr = $env:NX_RECOMP_RELR  # AP_RELR
$env:NX_RECOMP_RELR = '1'
$prevMov = $env:NX_RECOMP_JT_MOV  # AP_JT_MOV
$env:NX_RECOMP_JT_MOV = '1'
Push-Location $Framework
try {
    foreach ($m in $Modules) {
        if (-not $Bases.ContainsKey($m)) { throw "unknown module: $m (known: $($Bases.Keys -join ', '))" }
        RecipeEnvApply $Recipe 'global' ([ref]$RecipeSaved)  # AP_RECIPE
        Write-Host "== recomp $m (base $($Bases[$m]), $(RecipeEnvText $Recipe 'global'))"
        $src = if ($m -eq 'main' -and $MainNso) { [IO.Path]::GetFullPath($MainNso) } else { Join-Path $ExeFS $m }
        if ($src -ne (Join-Path $ExeFS $m)) { Write-Host "   main from $src" }
        & $Python -m recomp $src (Join-Path $Gen $m) --name $m --base $Bases[$m]
        if ($LASTEXITCODE -ne 0) { throw "recomp $m failed ($LASTEXITCODE)" }
    }
} finally {
    Pop-Location
    RecipeEnvRestore $RecipeSaved  # AP_RECIPE: before the lines below give back their own
    if ($null -eq $prevRelr) { Remove-Item Env:NX_RECOMP_RELR -ErrorAction SilentlyContinue } else { $env:NX_RECOMP_RELR = $prevRelr }  # AP_RELR
    if ($null -eq $prev) { Remove-Item Env:NX_RECOMP_JT_LSR -ErrorAction SilentlyContinue } else { $env:NX_RECOMP_JT_LSR = $prev }
    if ($null -eq $prevFuera) { Remove-Item Env:NX_RECOMP_JT_FUERA -ErrorAction SilentlyContinue } else { $env:NX_RECOMP_JT_FUERA = $prevFuera }  # AP_JT_FUERA
    if ($null -eq $prevMov) { Remove-Item Env:NX_RECOMP_JT_MOV -ErrorAction SilentlyContinue } else { $env:NX_RECOMP_JT_MOV = $prevMov }  # AP_JT_MOV
}
Write-Host 'Done. Now: cmake --build build\tsukihime_global'