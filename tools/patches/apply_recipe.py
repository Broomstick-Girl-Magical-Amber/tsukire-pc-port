"""apply_recipe.py - the recipe of the port in one shared file: tools/internal/recipe.json (AP_RECIPE).

What recompiling and building the game needs to know, which was written in three scripts, is read from
tools/internal/recipe.json (through tools/internal/recipe.ps1), the same file the phone reads (it goes into the APK with
the recompilation kit). A new version of the port changes it there, once:
  - tools/recomp_tsukihime.ps1: the editions ($Editions: program ID, build ID, data folder, game, regen script, RomFS
    files, other edition) and the font's SHA-256 ($FontSha256), in the same form as before;
  - tools/internal/regen_tsuki.ps1, regen_tsuki_global.ps1: the bases of main/sdk and the recompiler options
    (NX_RECOMP_*), set right before each module. The NX_RECOMP_* lines of those scripts belong to other patchers
    (apply_jt_lsr, apply_jt_mov, apply_jt_outside, apply_recomp_hooks, apply_hook_name_table...) and stay: the recipe is
    applied after them and wins; every variable it set is given back as it was at the end;
  - tools/android/build_game.ps1: the compile and link options, the pack's libraries and the system libraries of the
    Android build (the paths are still made there).
With the recipe of this patch the values are the same as before, so the PC builds the same (build.ninja of
build_game.ps1 does not change: nothing is rebuilt). Check it: powershell -ExecutionPolicy Bypass -File
tools\\internal\\recipe.ps1 -Check.
Idempotent (marker AP_RECIPE), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte. Anchors no
other patcher uses. No row in $Markers of recomp_tsukihime.ps1: nothing of the framework changes.
New files (copy them before applying): tools/internal/recipe.json, tools/internal/recipe.ps1.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_recipe.py
"""
import json
import os
import sys

from _patch import run

MARK = "AP_RECIPE"
RECO = "../tools/recomp_tsukihime.ps1"
REGEN_J = "../tools/internal/regen_tsuki.ps1"
REGEN_G = "../tools/internal/regen_tsuki_global.ps1"
GAME = "../tools/android/build_game.ps1"

# ---- recomp_tsukihime.ps1
EDITIONS_OLD = '''$Editions = @{
    japan  = @{ ProgramId = [Convert]::ToUInt64('01001DC01486A000', 16); BuildId = '94a8cbee6e48575ec8c90e3079608082a9a29b61'
                Data = 'data\\tsuki'; Game = 'tsukihime'; Regen = 'regen_tsuki.ps1'; RomfsFiles = 16729
                Other = 'global' }
    global = @{ ProgramId = [Convert]::ToUInt64('010057A01E4D4000', 16); BuildId = 'b825b1746fa69a0ab8fab386321de8d02d10a3ac'
                Data = 'data\\tsuki_global'; Game = 'tsukihime_global'; Regen = 'regen_tsuki_global.ps1'
                RomfsFiles = 16835; Other = 'japan' }
}
$FontSha256 = '8EA2D3ECEECB43A55F2567F7A8ABF85A5BB1F4FCA9A53E4786B7773F2C6F9D56'  # fonts\\shared_0.ttf of today
'''
EDITIONS_NEW = '''# AP_RECIPE (apply_recipe.py): the editions and the font's SHA-256 come from tools\\internal\\recipe.json, the recipe the
# phone's recompilation reads too (tools\\internal\\recipe.ps1 -Check shows it). $Editions keeps its form:
# @{ japan = @{ ProgramId; BuildId; Data; Game; Regen; RomfsFiles; Other }; global = @{ ... } }
. (Join-Path $PSScriptRoot 'internal\\recipe.ps1')
$Recipe = RecipeRead
$Editions = RecipeEditions $Recipe
$FontSha256 = "$($Recipe.font_sha256)".ToUpperInvariant()
'''

# ---- regen_tsuki*.ps1
BASES_OLD = "$Bases = @{ main = '0x4000000000'; sdk = '0x4010000000' }\n"


def bases_new(edition):
    return ('''# AP_RECIPE (apply_recipe.py): the bases and the recompiler options (NX_RECOMP_*) of the %s edition come from
# tools\\internal\\recipe.json. They are set right before each module, after the NX_RECOMP_* lines of this script (other
# patchers own them), so the recipe wins; every variable they set is given back as it was at the end.
. (Join-Path $PSScriptRoot 'recipe.ps1')
$Recipe = RecipeRead
$Bases = RecipeBases $Recipe
$RecipeSaved = $null
''' % edition)


def banner_old(text):
    return '        Write-Host "== recomp $m (base $($Bases[$m]), %s)"\n' % text


def banner_new(edition):
    return ("        RecipeEnvApply $Recipe '%s' ([ref]$RecipeSaved)  # AP_RECIPE\n"
            '        Write-Host "== recomp $m (base $($Bases[$m]), $(RecipeEnvText $Recipe \'%s\'))"\n' % (edition, edition))


RESTORE_OLD = "} finally {\n    Pop-Location\n"
RESTORE_NEW = "} finally {\n    Pop-Location\n    RecipeEnvRestore $RecipeSaved  # AP_RECIPE: before the lines below give back their own\n"

# ---- build_game.ps1
GAME_SRC_OLD = ". (Join-Path $PSScriptRoot 'android_common.ps1')\n"
GAME_SRC_NEW = (". (Join-Path $PSScriptRoot 'android_common.ps1')\n"
                ". (Join-Path (Split-Path -Parent $PSScriptRoot) 'internal\\recipe.ps1')   # AP_RECIPE: tools\\internal\\recipe.json\n")

CFLAGS_OLD = '''    # the same options as the framework's CMakeLists for the recompiled code on Android (and the NDK's defaults that matter)
    $cflags = @($target, "--sysroot=$(Quoted $sysroot)", '-std=gnu++20', '-O2', '-DNDEBUG', '-DANDROID', '-fPIC',
                '-fvisibility=hidden', '-fno-semantic-interposition', '-march=armv8.2-a+crypto', '-fdata-sections',
                '-ffunction-sections', '-funwind-tables', '-fstack-protector-strong', '-Wno-unused-label', '-Wno-unused-value',
                '-Wno-parentheses-equality', '-Wno-unused-variable', '-Wno-unused-but-set-variable',
                '-Wno-constant-logical-operand', '-Wno-unused-function', "-I$(Quoted (Under $Root 'framework\\runtime\\include'))")
    $deps = @('avformat', 'avcodec', 'swscale', 'swresample', 'avutil', 'opus', 'jpeg', 'png16', 'z') | ForEach-Object { Quoted (Under $packDir "deps\\lib\\lib$_.a") }
'''
CFLAGS_NEW = '''    # the same options as the framework's CMakeLists for the recompiled code on Android (and the NDK's defaults that matter)
    # AP_RECIPE (apply_recipe.py): the options and the libraries come from tools\\internal\\recipe.json ("android"), the
    # recipe the phone builds the game with too; the paths are made here.
    $recipeAndroid = (RecipeRead).android
    $cflags = @($target, "--sysroot=$(Quoted $sysroot)") + @($recipeAndroid.compile_flags) +
              @("-I$(Quoted (Under $Root 'framework\\runtime\\include'))")
    $deps = @($recipeAndroid.deps) | ForEach-Object { Quoted (Under $packDir "deps\\lib\\lib$_.a") }
'''
LFLAGS_OLD = '''    $lflags = @($target, "--sysroot=$(Quoted $sysroot)", '-fuse-ld=lld', '-nostdlib', '-shared', "-Wl,-soname,lib$game.so",
                '-Wl,--build-id=sha1', '-Wl,-z,max-page-size=16384', '-Wl,-z,noexecstack', '-Wl,-z,relro', '-Wl,-z,now',
                '-Wl,--no-undefined', '-Wl,--strip-all', '-Wl,--exclude-libs,libunwind.a',
                '-u', 'ANativeActivity_onCreate', "-L$(Quoted $libApi)", "-L$(Quoted $libArch)")
'''
LFLAGS_NEW = '''    $lflags = @($target, "--sysroot=$(Quoted $sysroot)", '-fuse-ld=lld', '-nostdlib', '-shared', "-Wl,-soname,lib$game.so") +
              @($recipeAndroid.link_flags) + @("-L$(Quoted $libApi)", "-L$(Quoted $libArch)")   # AP_RECIPE
'''
LIBS_OLD = '''    $libsAfter = @($deps) + @((Quoted (Join-Path $libArch 'libc++_static.a')), (Quoted (Join-Path $libArch 'libc++abi.a')),
                              (Quoted $unwind), $builtins, '-lmediandk', '-landroid', '-llog', '-laaudio', '-lm', '-ldl', '-lc',
                              $builtins, (Quoted (Join-Path $libApi 'crtend_so.o')))
'''
LIBS_NEW = '''    $libsAfter = @($deps) + @((Quoted (Join-Path $libArch 'libc++_static.a')), (Quoted (Join-Path $libArch 'libc++abi.a')),
                              (Quoted $unwind), $builtins) + @(@($recipeAndroid.system_libs) | ForEach-Object { "-l$_" }) +   # AP_RECIPE
                 @($builtins, (Quoted (Join-Path $libApi 'crtend_so.o')))
'''
INPUTS_OLD = ("    $packInputs = @($runtime, (Join-Path $packDir 'pack.json')) + @('avformat', 'avcodec', 'swscale', 'swresample', "
              "'avutil', 'opus', 'jpeg', 'png16', 'z' | ForEach-Object { Under $packDir \"deps\\lib\\lib$_.a\" })\n")
INPUTS_NEW = ("    $packInputs = @($runtime, (Join-Path $packDir 'pack.json')) + @(@($recipeAndroid.deps) | "
              "ForEach-Object { Under $packDir \"deps\\lib\\lib$_.a\" })   # AP_RECIPE\n")

EDITS = [
    (RECO, EDITIONS_OLD, EDITIONS_NEW),
    (REGEN_J, BASES_OLD, bases_new("japan")),
    (REGEN_J, banner_old("NX_RECOMP_JT_LSR=1, NX_RECOMP_JT_MOV=1"), banner_new("japan")),
    (REGEN_J, RESTORE_OLD, RESTORE_NEW),
    (REGEN_G, BASES_OLD, bases_new("global")),
    (REGEN_G, banner_old("NX_RECOMP_JT_LSR=1"), banner_new("global")),
    (REGEN_G, RESTORE_OLD, RESTORE_NEW),
    (GAME, GAME_SRC_OLD, GAME_SRC_NEW),
    (GAME, CFLAGS_OLD, CFLAGS_NEW),
    (GAME, LFLAGS_OLD, LFLAGS_NEW),
    (GAME, LIBS_OLD, LIBS_NEW),
    (GAME, INPUTS_OLD, INPUTS_NEW),
]

# What these lines said before the recipe (the values the PC used until now). When applying, a recipe that says
# otherwise is reported: from now on the PC uses the recipe.
BEFORE = {
    "font_sha256": "8EA2D3ECEECB43A55F2567F7A8ABF85A5BB1F4FCA9A53E4786B7773F2C6F9D56",
    "bases": {"main": "0x4000000000", "sdk": "0x4010000000"},
    "editions": {
        "japan": {"program_id": "01001DC01486A000", "build_id": "94a8cbee6e48575ec8c90e3079608082a9a29b61",
                  "romfs_files": 16729, "data": "data/tsuki", "game": "tsukihime", "regen": "regen_tsuki.ps1",
                  "other": "global",
                  "recomp_env": {"NX_RECOMP_JT_LSR": "1", "NX_RECOMP_JT_MOV": "1",
                                 "NX_RECOMP_HOOKS": "main:tsuki_lookup:0xa90c0,0x1278,0xd10283ff;sdk:memcmp:memcmp;"
                                                    "main:tsuki_name_table:0x56720,0xa88,0xd10143ff"}},
        "global": {"program_id": "010057A01E4D4000", "build_id": "b825b1746fa69a0ab8fab386321de8d02d10a3ac",
                   "romfs_files": 16835, "data": "data/tsuki_global", "game": "tsukihime_global",
                   "regen": "regen_tsuki_global.ps1", "other": "japan",
                   "recomp_env": {"NX_RECOMP_JT_LSR": "1", "NX_RECOMP_JT_FUERA": "1", "NX_RECOMP_RELR": "1",
                                  "NX_RECOMP_JT_MOV": "1"}},
    },
    "android": {
        "compile_flags": ["-std=gnu++20", "-O2", "-DNDEBUG", "-DANDROID", "-fPIC", "-fvisibility=hidden",
                          "-fno-semantic-interposition", "-march=armv8.2-a+crypto", "-fdata-sections", "-ffunction-sections",
                          "-funwind-tables", "-fstack-protector-strong", "-Wno-unused-label", "-Wno-unused-value",
                          "-Wno-parentheses-equality", "-Wno-unused-variable", "-Wno-unused-but-set-variable",
                          "-Wno-constant-logical-operand", "-Wno-unused-function"],
        "link_flags": ["-Wl,--build-id=sha1", "-Wl,-z,max-page-size=16384", "-Wl,-z,noexecstack", "-Wl,-z,relro",
                       "-Wl,-z,now", "-Wl,--no-undefined", "-Wl,--strip-all", "-Wl,--exclude-libs,libunwind.a", "-u",
                       "ANativeActivity_onCreate"],
        "deps": ["avformat", "avcodec", "swscale", "swresample", "avutil", "opus", "jpeg", "png16", "z"],
        "system_libs": ["mediandk", "android", "log", "aaudio", "m", "dl", "c"],
    },
}


def differences(before, now, path=""):
    out = []
    if isinstance(before, dict) and isinstance(now, dict):
        for k in sorted(set(before) | set(now)):
            if k == "about" or k == "format":
                continue
            out += differences(before.get(k), now.get(k), f"{path}.{k}" if path else k)
    elif before != now:
        out.append(f"  {path}: {before!r} until now -> {now!r} in the recipe")
    return out


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    internal = os.path.join(here, "..", "internal")
    for f in ("recipe.json", "recipe.ps1"):
        if not os.path.isfile(os.path.join(internal, f)):
            sys.exit(f"ERROR: tools/internal/{f} is missing (copy it with this patcher). Nothing touched.")
    if "--remove" not in sys.argv:
        try:
            with open(os.path.join(internal, "recipe.json"), encoding="utf-8") as fh:
                recipe = json.load(fh)
        except ValueError as e:
            sys.exit(f"ERROR: tools/internal/recipe.json is not valid JSON ({e}). Nothing touched.")
        d = differences(BEFORE, recipe)
        if d:
            print("Note: the recipe differs from what these scripts said until now (the PC uses the recipe from now on):")
            print("\n".join(d))
    run(MARK, EDITS, __doc__)
