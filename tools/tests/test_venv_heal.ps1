# test_venv_heal.ps1 - step 6 of install_requirements.ps1 repairs a broken venv by itself (AP_VENV_HEAL).
# It loads Step6 and its helpers from the script (no step runs, nothing is installed outside a temp folder) and tries it on
# venvs broken in the ways an interrupted "python -m venv" leaves them. Needs network (pip installs tools\requirements.txt).
#   pwsh tools/tests/test_venv_heal.ps1 [-Python <a Python 3 to make venvs with>]
param([string]$Python = '')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path (Split-Path -Parent $here) 'install_requirements.ps1'
$OnLinux = ([IO.Path]::DirectorySeparatorChar -eq '/')
$Sep = [string][IO.Path]::DirectorySeparatorChar
if (-not $Python) { $Python = if ($OnLinux) { 'python3' } else { 'python' } }
$Python = (Get-Command $Python).Source

# Only the functions Step6 needs, taken from the real script.
$ast = [System.Management.Automation.Language.Parser]::ParseFile($script, [ref]$null, [ref]$null)
$want = 'PathOf', 'Info', 'Warn', 'Fail', 'Problem', 'Ask', 'Quote', 'RunCapture', 'Run', 'ParseVersion', 'ReadRequirements', 'FreezeDiff',
        'VenvRemove', 'VenvPipOk', 'VenvCreate', 'PipTry', 'Step6'
foreach ($n in $want) {
    $f = $ast.Find({ param($a) $a -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $a.Name -eq $n }, $true)
    if (-not $f) { throw "function $n is not in $script" }
    . ([scriptblock]::Create($f.Extent.Text))
}
function DetectPython { @{ Path = $Python; Version = [version]'3.12'; Text = 'test' } }
$ToolSpecs = @{ python = @{ Rule = '3.12.x'; Meets = { param($v) $true } } }
$AssumeYes = $true; $NonInteractive = $true

$tmp = Join-Path ([IO.Path]::GetTempPath()) ("venv_heal_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$Root = Join-Path $tmp 'root'
$Framework = Join-Path $Root 'framework'
New-Item -ItemType Directory -Force -Path (Join-Path $Root 'tools'), (Join-Path $Framework 'private') | Out-Null
Copy-Item -LiteralPath (Join-Path (Split-Path -Parent $here) 'requirements.txt') -Destination (Join-Path $Root 'tools')
$venv = Join-Path $Framework "private${Sep}venv"
$py = if ($OnLinux) { Join-Path $venv 'bin/python' } else { Join-Path $venv 'Scripts\python.exe' }

$fails = 0
function Check([string]$what, [bool]$ok) {
    if ($ok) { Write-Host "  ok   $what" -ForegroundColor Green } else { Write-Host "  FAIL $what" -ForegroundColor Red; $script:fails++ }
}
function Healthy { (RunCapture $py @('-c', 'import lz4.block, capstone')).Code -eq 0 -and (RunCapture $py @('-m', 'pip', '--version')).Code -eq 0 }
function Reset { if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force } }
function Case([string]$name, [scriptblock]$setup, [bool]$check = $false) {
    Write-Host "== $name"
    Reset; & $setup
    $script:Check = $check; $script:Problems = New-Object System.Collections.Generic.List[string]
    $script:Done = New-Object System.Collections.Generic.List[string]
    $threw = $null
    try { Step6 } catch { $threw = "$_" }
    if ($threw) { Write-Host "     threw: $threw" -ForegroundColor Yellow }
    return $threw
}

# 1. what the log showed: python in the venv, no pip
$e = Case 'venv with python and without pip' { & $Python -m venv --without-pip $venv | Out-Null }
Check 'step 6 finishes' (-not $e); Check 'venv works afterwards' (Healthy)

# 2. interrupted creation: folder without pyvenv.cfg or python
$e = Case 'venv folder that is empty (creation interrupted at the start)' { New-Item -ItemType Directory -Force -Path $venv | Out-Null }
Check 'step 6 finishes' (-not $e); Check 'venv works afterwards' (Healthy)

# 3. python that cannot run (its base Python is gone) and no pip: ensurepip cannot help, the venv is created again
$e = Case 'venv whose base Python is gone' {
    & $Python -m venv --without-pip $venv | Out-Null
    $cfg = Join-Path $venv 'pyvenv.cfg'
    (Get-Content -LiteralPath $cfg) | ForEach-Object { if ($_ -match '^home\s*=') { 'home = ' + (Join-Path $tmp 'nowhere') } else { $_ } } | Set-Content -LiteralPath $cfg
    if ($OnLinux) { Remove-Item -LiteralPath $py -Force; Set-Content -LiteralPath $py -Value "#!/bin/sh`nexit 127"; & chmod +x $py }
}
Check 'step 6 finishes' (-not $e); Check 'venv works afterwards' (Healthy)

# 4. -Check changes nothing and reports
$e = Case '-Check on a venv without pip' { & $Python -m venv --without-pip $venv | Out-Null } $true
Check 'does not throw' (-not $e); Check 'reports a problem' ($script:Problems.Count -ge 1)
Check 'venv left as it was (still no pip)' (-not (RunCapture $py @('-m', 'pip', '--version')).Code -eq 0)

# 5. a healthy venv is not touched
$e = Case 'healthy venv (second run)' { }
Check 'first run builds it' ((-not $e) -and (Healthy))
$marker = Join-Path $venv 'keep.txt'; Set-Content -LiteralPath $marker -Value 'x'
$script:Check = $false; Step6
Check 'second run keeps the venv (no recreate)' (Test-Path -LiteralPath $marker)

# 6. never deletes outside framework\private
$threw = $false; try { VenvRemove $tmp } catch { $threw = $true }
Check 'VenvRemove refuses a folder outside framework/private' ($threw -and (Test-Path -LiteralPath $tmp))

Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
if ($fails) { Write-Host "$fails check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'all ok' -ForegroundColor Green
