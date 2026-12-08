# recipe.ps1 - Reads tools\internal\recipe.json, the recipe of the port: the editions (program ID, build ID, data folder,
# ...), the recompiler's options of each edition (NX_RECOMP_*), the bases of the modules, the font, and the options and
# libraries of the Android build. The PC scripts dot-source this file (AP_RECIPE, apply_recipe.py:
# tools\recomp_tsukihime.ps1, tools\internal\regen_tsuki*.ps1, tools\android\build_game.ps1) and the phone reads the
# same recipe.json (it goes into the APK with the recompilation kit), so a new version of the port changes it in one
# place.
#
#   . (Join-Path <tools\internal> 'recipe.ps1'); $r = RecipeRead
#   powershell -ExecutionPolicy Bypass -File tools\internal\recipe.ps1 -Check   # validates it and shows what it says
#
# -Check also compares the recompiler options with the NX_RECOMP_* lines still written in regen_tsuki*.ps1 (other
# patchers own those lines; the recipe is applied after them and wins): a difference is shown, not an error.

$RecipeFile = Join-Path $PSScriptRoot 'recipe.json'

function RecipeFail([string]$msg) { throw "recipe ($RecipeFile): $msg" }

function RecipeHas($o, [string]$name) { return ($null -ne $o) -and ($o.PSObject.Properties.Name -contains $name) }

# The recipe, checked: every field the scripts use is there and has the right form.
function RecipeRead {
    if (-not (Test-Path -LiteralPath $RecipeFile)) { RecipeFail 'missing (it comes with the repo)' }
    try { $r = [IO.File]::ReadAllText($RecipeFile) | ConvertFrom-Json } catch { RecipeFail "not valid JSON: $($_.Exception.Message)" }
    if (-not (RecipeHas $r 'format') -or $r.format -ne 1) { RecipeFail 'format must be 1' }
    foreach ($k in @('font_sha256', 'bases', 'editions', 'android')) { if (-not (RecipeHas $r $k)) { RecipeFail "no '$k'" } }
    if ("$($r.font_sha256)" -notmatch '^[0-9A-Fa-f]{64}$') { RecipeFail 'font_sha256 must be 64 hex digits' }
    foreach ($m in @('main', 'sdk')) {
        if (-not (RecipeHas $r.bases $m) -or "$($r.bases.$m)" -notmatch '^0x[0-9A-Fa-f]+$') { RecipeFail "bases.$m must be 0x<hex>" }
    }
    $names = @($r.editions.PSObject.Properties.Name)
    if ($names.Count -eq 0) { RecipeFail 'no editions' }
    foreach ($n in $names) {
        $e = $r.editions.$n
        foreach ($k in @('program_id', 'build_id', 'romfs_files', 'data', 'game', 'regen', 'other', 'recomp_env')) {
            if (-not (RecipeHas $e $k)) { RecipeFail "editions.$n has no '$k'" }
        }
        if ("$($e.program_id)" -notmatch '^[0-9A-Fa-f]{16}$') { RecipeFail "editions.$n.program_id must be 16 hex digits" }
        if ("$($e.build_id)" -notmatch '^[0-9a-f]{40}$') { RecipeFail "editions.$n.build_id must be 40 lowercase hex digits" }
        if (-not ($e.romfs_files -is [int] -or $e.romfs_files -is [long]) -or $e.romfs_files -le 0) { RecipeFail "editions.$n.romfs_files must be a number" }
        if ("$($e.data)" -notmatch '^data/[A-Za-z0-9_]+$') { RecipeFail "editions.$n.data must be data/<folder>" }
        if ("$($e.game)" -notmatch '^[a-z0-9_]+$') { RecipeFail "editions.$n.game must be lowercase letters, digits and _" }
        if ("$($e.regen)" -notmatch '^regen_[a-z0-9_]+\.ps1$') { RecipeFail "editions.$n.regen must be regen_<name>.ps1" }
        if ($names -notcontains "$($e.other)") { RecipeFail "editions.$n.other is not an edition" }
        foreach ($p in @($e.recomp_env.PSObject.Properties)) {
            if ($p.Name -notmatch '^NX_RECOMP_[A-Z_]+$') { RecipeFail "editions.$n.recomp_env.$($p.Name): only NX_RECOMP_* variables" }
            if ($p.Value -isnot [string]) { RecipeFail "editions.$n.recomp_env.$($p.Name) must be text" }
        }
    }
    foreach ($k in @('compile_flags', 'link_flags', 'deps', 'system_libs')) {
        if (-not (RecipeHas $r.android $k) -or @($r.android.$k).Count -eq 0) { RecipeFail "android.$k must be a list" }
        foreach ($v in @($r.android.$k)) { if ($v -isnot [string] -or -not $v) { RecipeFail "android.$k has an empty or non-text item" } }
    }
    return $r
}

# The editions as recomp_tsukihime.ps1 has always had them: @{ japan = @{ ProgramId = [UInt64]; BuildId; Data = 'data\tsuki';
# Game; Regen; RomfsFiles; Other }; ... }
function RecipeEditions($r) {
    $t = @{}
    foreach ($n in @($r.editions.PSObject.Properties.Name)) {
        $e = $r.editions.$n
        $t[$n] = @{ ProgramId = [Convert]::ToUInt64("$($e.program_id)", 16); BuildId = "$($e.build_id)"
                    Data = ("$($e.data)" -replace '/', '\'); Game = "$($e.game)"; Regen = "$($e.regen)"
                    RomfsFiles = [int]$e.romfs_files; Other = "$($e.other)" }
    }
    return $t
}

function RecipeBases($r) { return @{ main = "$($r.bases.main)"; sdk = "$($r.bases.sdk)" } }

# NX_RECOMP_* of an edition, in the order of the recipe.
function RecipeEnv($r, [string]$edition) {
    if (-not (RecipeHas $r.editions $edition)) { RecipeFail "no edition '$edition'" }
    $env_ = [ordered]@{}
    foreach ($p in @($r.editions.$edition.recomp_env.PSObject.Properties)) { $env_[$p.Name] = "$($p.Value)" }
    return $env_
}

# Sets the edition's NX_RECOMP_* in this process. The first call keeps what each variable was before (to give back
# with RecipeEnvRestore): pass the same [ref] every time.
function RecipeEnvApply($r, [string]$edition, [ref]$saved) {
    $env_ = RecipeEnv $r $edition
    if ($null -eq $saved.Value) {
        $s = @{}
        foreach ($k in $env_.Keys) { $s[$k] = [Environment]::GetEnvironmentVariable($k, 'Process') }
        $saved.Value = $s
    }
    foreach ($k in $env_.Keys) { Set-Item -LiteralPath "Env:$k" -Value $env_[$k] }
}

function RecipeEnvRestore($saved) {
    if ($null -eq $saved) { return }
    foreach ($k in $saved.Keys) {
        if ($null -eq $saved[$k]) { Remove-Item -LiteralPath "Env:$k" -ErrorAction SilentlyContinue }   # it was not set
        else { Set-Item -LiteralPath "Env:$k" -Value $saved[$k] }
    }
}

# "NX_RECOMP_JT_LSR=1, NX_RECOMP_JT_MOV=1, NX_RECOMP_HOOKS=3 hooks" for the log.
function RecipeEnvText($r, [string]$edition) {
    $env_ = RecipeEnv $r $edition
    $parts = foreach ($k in $env_.Keys) {
        if ($k -eq 'NX_RECOMP_HOOKS') { "$k=$(@($env_[$k] -split ';' | Where-Object { $_ }).Count) hooks" } else { "$k=$($env_[$k])" }
    }
    return ($parts -join ', ')
}

# What the NX_RECOMP_* lines of a regen script set by themselves (the lines other patchers own), for -Check.
function RecipeRegenLines([string]$file) {
    $text = [IO.File]::ReadAllText($file)
    $env_ = [ordered]@{}
    foreach ($m in [regex]::Matches($text, "(?m)^\s*\`$env:(NX_RECOMP_[A-Z_]+)\s*=\s*'([^']*)'")) { $env_[$m.Groups[1].Value] = $m.Groups[2].Value }
    $add = [regex]::Match($text, "-notlike '\*:([a-z_]+):\*'\) \{ \`$env:NX_RECOMP_HOOKS = `"\`$env:NX_RECOMP_HOOKS;([^`"]+)`"")
    if ($add.Success -and $env_.Contains('NX_RECOMP_HOOKS') -and $env_['NX_RECOMP_HOOKS'] -notlike "*:$($add.Groups[1].Value):*") {
        $env_['NX_RECOMP_HOOKS'] = "$($env_['NX_RECOMP_HOOKS']);$($add.Groups[2].Value)"
    }
    return $env_
}

function RecipeCheck {
    $r = RecipeRead
    Write-Host "recipe: $RecipeFile (format $($r.format))"
    Write-Host "  bases: main $($r.bases.main), sdk $($r.bases.sdk); font $($r.font_sha256.Substring(0, 16))..."
    $same = $true
    foreach ($n in @($r.editions.PSObject.Properties.Name)) {
        $e = $r.editions.$n
        Write-Host "  $n`: program ID $($e.program_id), build ID $($e.build_id.Substring(0, 16))..., $($e.romfs_files) RomFS files, $($e.data), $($e.game)"
        Write-Host "    recompiler: $(RecipeEnvText $r $n)"
        $regen = Join-Path $PSScriptRoot $e.regen
        if (-not (Test-Path -LiteralPath $regen)) { Write-Host "    WARNING: $($e.regen) is not in tools\internal"; $same = $false; continue }
        $old = RecipeRegenLines $regen
        $want = RecipeEnv $r $n
        foreach ($k in @(@($old.Keys) + @($want.Keys) | Select-Object -Unique)) {
            $a = if ($old.Contains($k)) { $old[$k] } else { '(not set)' }
            $b = if ($want.Contains($k)) { $want[$k] } else { '(not set)' }
            if ($a -ne $b) { Write-Host "    differs from the lines of $($e.regen): $k = $a there, $b in the recipe (the recipe wins)"; $same = $false }
        }
    }
    $a = $r.android
    Write-Host "  android: $(@($a.compile_flags).Count) compile options, $(@($a.link_flags).Count) link options, deps $(@($a.deps) -join ' '), system $(@($a.system_libs) -join ' ')"
    if ($same) { Write-Host 'OK: valid, and the recompiler options are the same the regen scripts set by themselves.' }
    else { Write-Host 'OK: valid (with the differences above).' }
}

if ($MyInvocation.InvocationName -ne '.' -and $args -contains '-Check') {
    $ErrorActionPreference = 'Stop'
    try { RecipeCheck; exit 0 } catch { Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 }
}
