"""apply_venv_heal.py - install_requirements.ps1 repairs a broken venv by itself (AP_VENV_HEAL).

A crash (or a closed window) in the middle of "python -m venv" leaves framework/private/venv with python.exe but
without pip (or without pyvenv.cfg). Step 6 only looked for python.exe, so every later run failed the same way:
"No module named pip", "ERROR in step 6: pip install failed (code 1)", until the folder was deleted by hand.

Now step 6 heals it, with no questions (the venv is generated and only holds the packages of requirements.txt):
  1. no pyvenv.cfg or no python (interrupted creation): the folder is deleted and the venv is created again;
  2. python without a working pip: "python -m ensurepip --upgrade --default-pip"; if that is not enough (a Python that
     was moved or removed, a half-written site-packages) the venv is deleted and created again;
  3. "pip install -r requirements.txt" fails: once more with --no-cache-dir (a corrupt cached wheel), and if that fails
     too, the venv is created again and installed from scratch; only then does it stop, with the command to run by hand.
The deletion only happens inside framework/private. A venv from another Python version still asks first (venv.old), as
before, and with -Check nothing is changed: the problem is only reported.
Also: the python chain of step 1 (-Toolchain xwin) counts a venv without pip as pending, so it is repaired in parallel
with the downloads, and step 0 of recomp_tsukihime.ps1 (AP_VENV_AUTO) runs ensurepip before "pip install" if pip is missing.

Touches ../tools/install_requirements.ps1 (step 6 and its helpers), ../tools/internal/install_requirements_xwin.ps1
(ChainPending of the python chain) and ../tools/recomp_tsukihime.ps1 (step 0 and one $Markers row, anchored after the row
of apply_no_format_pref.py, which no other patcher uses as an anchor). Idempotent (marker AP_VENV_HEAL), all or nothing,
keeps CRLF and BOM, --remove leaves the files byte for byte as they were.
Needs apply_venv_auto.py and apply_no_format_pref.py applied first (anchors on their text).
Apply: cd <root>\\framework; private\\venv\\Scripts\\python ..\\tools\\patches\\apply_venv_heal.py
"""
from _patch import run

MARK = "AP_VENV_HEAL"
INST = "../tools/install_requirements.ps1"
XWIN = "../tools/internal/install_requirements_xwin.ps1"
RECO = "../tools/recomp_tsukihime.ps1"

EDITS = [
    (INST,
     '''function Step6 {
    $venv = PathOf $Framework 'private\\venv'
    $py = if ($OnLinux) { PathOf $venv 'bin/python' } else { PathOf $venv 'Scripts\\python.exe' }
    if ($Check -and -not (Test-Path -LiteralPath (PathOf $Root 'tools\\requirements.txt'))) { Problem "$(PathOf $Root 'tools\\requirements.txt') is missing"; return }
    $req = ReadRequirements
    if (Test-Path -LiteralPath $venv) {
        $cfg = PathOf $venv 'pyvenv.cfg'
        $ver = ''
        if (Test-Path -LiteralPath $cfg) { foreach ($l in Get-Content -LiteralPath $cfg) { if ($l -match '^\\s*version(_info)?\\s*=\\s*(\\S+)') { $ver = $Matches[2] } } }
        $v = ParseVersion $ver
        if (-not $v -or -not (& $ToolSpecs.python.Meets $v) -or -not (Test-Path -LiteralPath $py)) {
            $t = "the venv $venv is from Python '$ver' ($($ToolSpecs.python.Rule) requested)"
            if ($Check) { Problem $t; return }
            if (-not (Ask "$t. Set it aside as venv.old and create a new one?")) { Fail $t }
            if (Test-Path -LiteralPath "$venv.old") { Fail "$venv.old already exists: delete it by hand" }
            Move-Item -LiteralPath $venv -Destination "$venv.old"
            Warn "the previous venv was kept in $venv.old"
        }
    }
    if (-not (Test-Path -LiteralPath $venv)) {
        if ($Check) { Problem "there is no venv in $venv"; return }
        $base = DetectPython
        if (-not $base -or -not (& $ToolSpecs.python.Meets $base.Version)) { Fail 'Python 3.12 is missing (step 2)' }
        try { Run $base.Path @('-m', 'venv', $venv) 'python -m venv' }
        catch { if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force -ErrorAction SilentlyContinue }; throw }
        Info "venv created with $($base.Path) ($($base.Text))"
    }
    $d = @(FreezeDiff $req (RunCapture $py @('-m', 'pip', 'freeze')).Output)
    if ($d.Count) {
        if ($Check) { Problem "venv: $($d -join ', ')"; return }
        Info "venv: $($d -join ', ')"
        Run $py @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', (PathOf $Root 'tools\\requirements.txt')) 'pip install'
        $d = @(FreezeDiff $req (RunCapture $py @('-m', 'pip', 'freeze')).Output)
        if ($d.Count) { Fail "pip finished but the venv is still different: $($d -join ', ')" }
    }
    $lz = RunCapture $py @('-c', 'import lz4.block, capstone; print(capstone.__version__)')
    if ($lz.Code -ne 0) { Problem "the venv cannot import lz4/capstone: $($lz.Output -join ' | ')"; return }
    Info "venv OK: $(($req.Keys | ForEach-Object { "$_ $($req[$_])" }) -join ', ')"
    $script:Done.Add('venv (exact versions of requirements.txt)')
}
''',
     '''# AP_VENV_HEAL: the venv of framework\\private is generated (it only holds the packages of requirements.txt), so a broken one
# is repaired or deleted and created again without asking. A run that crashes in the middle of "python -m venv" leaves
# python.exe without pip (or without pyvenv.cfg): step 6 used to trust python.exe and failed with "No module named pip",
# and the same failure came back on every run until the folder was deleted by hand.
function VenvRemove([string]$venv) {
    $sep = [IO.Path]::DirectorySeparatorChar
    $full = [IO.Path]::GetFullPath($venv).TrimEnd('\\', '/') + $sep
    $priv = [IO.Path]::GetFullPath((PathOf $Framework 'private')).TrimEnd('\\', '/') + $sep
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
    $venv = PathOf $Framework 'private\\venv'
    $py = if ($OnLinux) { PathOf $venv 'bin/python' } else { PathOf $venv 'Scripts\\python.exe' }
    $reqTxt = PathOf $Root 'tools\\requirements.txt'
    if ($Check -and -not (Test-Path -LiteralPath $reqTxt)) { Problem "$reqTxt is missing"; return }
    $req = ReadRequirements
    if (Test-Path -LiteralPath $venv) {
        $cfg = PathOf $venv 'pyvenv.cfg'
        $ver = ''
        if (Test-Path -LiteralPath $cfg) { foreach ($l in Get-Content -LiteralPath $cfg) { if ($l -match '^\\s*version(_info)?\\s*=\\s*(\\S+)') { $ver = $Matches[2] } } }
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
'''),
    (XWIN,
     '''            return ($From -le 6 -and $To -ge 6 -and -not (Test-Path -LiteralPath $venvPy))
''',
     '''            # AP_VENV_HEAL: a venv without pip (interrupted "python -m venv") is also pending: step 6 repairs it
            $venvPip = PathOf $Framework 'private\\venv\\Lib\\site-packages\\pip'
            return ($From -le 6 -and $To -ge 6 -and (-not (Test-Path -LiteralPath $venvPy) -or -not (Test-Path -LiteralPath $venvPip)))
'''),
    (RECO,
     '''        $pip = RunCapture $Python @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', $reqTxt)
''',
     '''        if ((RunCapture $Python @('-m', 'pip', '--version')).Code -ne 0) {   # AP_VENV_HEAL: venv without pip (interrupted creation)
            Warn 'the venv has no pip (an interrupted install?): python -m ensurepip'
            [void](RunCapture $Python @('-m', 'ensurepip', '--upgrade', '--default-pip'))
        }
        $pip = RunCapture $Python @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', $reqTxt)
'''),
    (RECO,
     '(code $($pip.Code); network?). By hand:',
     '(code $($pip.Code); network?). If it keeps failing, delete framework\\private\\venv and run tools\\install_requirements.ps1 -From 6. By hand:'),
    (RECO,
     '''    @('both', 'tools\\recomp_tsukihime.ps1', 'AP_NO_FORMAT_PREF', 'apply_no_format_pref.py', $false),
''',
     '''    @('both', 'tools\\recomp_tsukihime.ps1', 'AP_NO_FORMAT_PREF', 'apply_no_format_pref.py', $false),
    @('both', 'tools\\recomp_tsukihime.ps1', 'AP_VENV_HEAL', 'apply_venv_heal.py', $false),
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
