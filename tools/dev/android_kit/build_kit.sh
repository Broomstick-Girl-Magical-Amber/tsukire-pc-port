#!/usr/bin/env bash
# build_kit.sh - MAINTAINER: builds the recompilation kit of the Android app: the tools the phone runs to recompile the
# game by itself, from the player's own dump. Nothing of the game goes into it:
#   clang + lld        LLVM built FOR Android (aarch64, API 30) as ONE executable (LLVM's multicall "llvm" driver:
#                      `llvm clang ...`, `llvm ld.lld ...`; ~93 MB instead of 136 MB for two): compiles and links the
#                      recompiled code on the phone
#   Python             CPython for Android + capstone, pycryptodome and lz4 (the versions of tools/requirements.txt):
#                      runs framework/recomp, nso2bin.py and tools/internal/*.py on the phone
#   spirv_harness      the shader translator (framework/tools/maxwell/spirv_harness, Ryujinx's translator, MIT) built
#                      with .NET NativeAOT for Android (linux-bionic-arm64)
# tools/android/build_apk.ps1 -Kit puts it in the APK (the executables as lib*.so in lib/arm64-v8a, the only place
# Android lets an app execute files from; the rest as assets the app unpacks the first time it is needed).
#
# Runs inside the container of tools/dev/android_kit/Dockerfile: start it with tools/dev/build_android_kit.ps1
# (Windows, Docker Desktop) or tools/dev/build_android_kit.sh (Linux). It can also run on any Linux x86_64 with the
# Android SDK + NDK, the .NET 10 SDK, cmake, ninja, git, curl and a C/C++ compiler.
#
#   bash build_kit.sh --repo <port root> --work <work dir> --out <kit dir> [--version V] [--jobs N]
#                     [--only llvm|python|harness|assemble ...] [--clean] [--owner UID:GID]
#
# Each part is skipped when its result is there and was made from the same inputs (stamps in <work>/stamps).
# The first run downloads ~2 GB and needs ~15 GB in <work> (LLVM's build is most of it); later runs only redo what
# changed. Time: LLVM is the long part (see the doc of the kit for the measured times).
# The result (<out>, by default <root>/_prepare/android-kit):
#   kit.json                                     what is inside, the versions and an id (the app re-unpacks on change)
#   lib/arm64-v8a/libtsuki_llvm.so               clang + lld (the executable, named so Android installs it)
#   lib/arm64-v8a/libtsuki_python.so             python3
#   lib/arm64-v8a/libtsuki_harness.so            spirv_harness
#   assets/python/                               Python's home: lib/libpython3.x.so, lib/python3.x (stdlib, site-packages)
#   assets/clang/                                clang's resource headers (lib/clang/<major>/include; AArch64 only)
#   licenses/                                    the licenses of everything above
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ---------------------------------------------------------------------------------------------------------- pins
LLVM_VERSION=23.1.3   # the clang of the PC install (tools/install_requirements.ps1)
LLVM_SHA256=c44186a7762ed28954be72e5ff6df9808e0779d4f1bf014ecc4e7e211d31ee34
PY_VERSION=3.13.18    # first CPython line with Android support (PEP 738); framework/recomp runs on it unchanged
PY_TAG_COMMIT=0d4bd512fc429e3d4eacdd113c975e161f21644d
API=30                # the app's minSdkVersion
SETUPTOOLS_PIN="setuptools==80.9.0 setuptools_scm==8.3.1 wheel==0.45.1"
RYUBING_URL=https://codeberg.org/Software_arch/Ryubing/archive/a82350bb77.tar.gz   # = tools/install_requirements.ps1
NDK_VERSION="${ANDROID_NDK_VERSION:-30.0.16248370}"   # the NDK of the Android pack (pack.json "ndk")
ANDROID_HOME="${ANDROID_HOME:-/opt/android-sdk}"
DOTNET="${DOTNET_ROOT:-/opt/dotnet}/dotnet"

# ---------------------------------------------------------------------------------------------------------- options
REPO="$(cd "$HERE/../../.." && pwd)"
WORK=""
OUT=""
KIT_VERSION="dev"
JOBS="$(nproc)"
ONLY=()
CLEAN=0
OWNER=""
while [ $# -gt 0 ]; do
    case "$1" in
        --repo) REPO="$(cd "$2" && pwd)"; shift 2 ;;
        --work) WORK="$2"; shift 2 ;;
        --out) OUT="$2"; shift 2 ;;
        --version) KIT_VERSION="$2"; shift 2 ;;
        --jobs) JOBS="$2"; shift 2 ;;
        --only) ONLY+=("$2"); shift 2 ;;
        --clean) CLEAN=1; shift ;;
        --owner) OWNER="$2"; shift 2 ;;
        -h|--help) sed -n '2,32p' "${BASH_SOURCE[0]}"; exit 0 ;;
        *) echo "ERROR: unknown option $1 (--help)"; exit 2 ;;
    esac
done
[ -n "$WORK" ] || WORK="$REPO/_prepare/android-kit-work"
[ -n "$OUT" ] || OUT="$REPO/_prepare/android-kit"
mkdir -p "$WORK" "$OUT"
WORK="$(cd "$WORK" && pwd)"
OUT="$(cd "$OUT" && pwd)"
DL="$WORK/downloads"
STAMPS="$WORK/stamps"
PARTS="$WORK/parts"     # the result of each part, assembled into $OUT at the end
mkdir -p "$DL" "$STAMPS" "$PARTS"
LOG="$WORK/build_kit.log"
: > "$LOG"

T0=$(date +%s)
step() { echo; echo "== $*"; echo "== $*" >> "$LOG"; }
info() { echo "   $*"; echo "   $*" >> "$LOG"; }
fail() { echo; echo "ERROR: $*" >&2; echo "ERROR: $*" >> "$LOG"; exit 1; }
# Runs a command with its output in the log; on failure shows the end of it.
run() {
    local what="$1"; shift
    echo "-- $what: $*" >> "$LOG"
    if ! "$@" >> "$LOG" 2>&1; then
        echo "---- last lines of $LOG ----" >&2
        tail -n 40 "$LOG" >&2
        fail "$what failed (full log: $LOG)"
    fi
}
want() {   # is this part selected (--only)?
    [ ${#ONLY[@]} -eq 0 ] && return 0
    local p; for p in "${ONLY[@]}"; do [ "$p" = "$1" ] && return 0; done
    return 1
}
# A stamp is the text of every input that decides a part's result; the part is redone when it changes.
stamp_ok() { [ -f "$STAMPS/$1" ] && [ "$(cat "$STAMPS/$1")" = "$2" ] && [ -d "$PARTS/$1" ]; }
stamp_set() { printf '%s' "$2" > "$STAMPS/$1"; }
download() {   # url file [sha256]
    local url="$1" file="$2" sum="${3:-}"
    if [ ! -f "$file" ] || { [ -n "$sum" ] && ! echo "$sum  $file" | sha256sum -c --status; }; then
        info "downloading $url"
        rm -f "$file.partial"
        curl -fL --retry 5 --retry-all-errors --connect-timeout 30 -o "$file.partial" "$url" || fail "download failed: $url"
        mv "$file.partial" "$file"
    fi
    if [ -n "$sum" ]; then
        echo "$sum  $file" | sha256sum -c --status || fail "$file: SHA-256 $(sha256sum "$file" | cut -d' ' -f1), expected $sum"
    fi
}

# ---------------------------------------------------------------------------------------------------------- checks
NDK="$ANDROID_HOME/ndk/$NDK_VERSION"
NDKBIN="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
[ -x "$NDKBIN/clang" ] || fail "no NDK $NDK_VERSION in $ANDROID_HOME/ndk (the container installs it; else set ANDROID_HOME / ANDROID_NDK_VERSION)"
for t in cmake ninja git curl python3 patch; do command -v "$t" >/dev/null || fail "$t not found"; done
REQ="$REPO/tools/requirements.txt"
[ -f "$REQ" ] || fail "no tools/requirements.txt in $REPO (--repo <root of the port>)"
pin() { grep -E "^$1==" "$REQ" | head -n1 | cut -d= -f3 | tr -d '\r '; }
CAPSTONE_V="$(pin capstone)"; PYCRYPTODOME_V="$(pin pycryptodome)"; LZ4_V="$(pin lz4)"
[ -n "$CAPSTONE_V" ] && [ -n "$PYCRYPTODOME_V" ] && [ -n "$LZ4_V" ] || fail "capstone, pycryptodome and lz4 must be pinned (==) in $REQ"
STRIP="$NDKBIN/llvm-strip"
READELF="$NDKBIN/llvm-readelf"
TOOLCHAIN="$NDK/build/cmake/android.toolchain.cmake"
ANDROID_CMAKE=(-DCMAKE_TOOLCHAIN_FILE="$TOOLCHAIN" -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM="android-$API"
               -DANDROID_STL=c++_static "-DCMAKE_EXE_LINKER_FLAGS=-Wl,-z,max-page-size=16384"
               "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,-z,max-page-size=16384")
if [ $CLEAN -eq 1 ]; then
    step "clean"
    rm -rf "$STAMPS" "$PARTS" "$WORK/llvm-host" "$WORK/llvm-android" "$WORK/src" "$WORK/buildpy" "$WORK/harness" "$WORK/thirdparty"
    mkdir -p "$STAMPS" "$PARTS"
fi
info "repo $REPO"
info "work $WORK ($(df -h "$WORK" | awk 'NR==2 {print $4}') free)"
info "NDK $NDK_VERSION, API $API, $JOBS jobs"

# ---------------------------------------------------------------------------------------------------------- LLVM
# Removes clang's resource headers of other targets (x86, 32-bit Arm M-profile, PowerPC, RISC-V, GPUs, ...): the phone
# only compiles for aarch64-linux-android (16 MB -> 6 MB). The generic ones (stddef.h, stdarg.h, ...) and arm_*.h stay.
prune_headers() {
    local d="$1" f b
    rm -rf "$d"/cuda_wrappers "$d"/hlsl "$d"/llvm_libc_wrappers "$d"/llvm_offload_wrappers "$d"/openmp_wrappers \
           "$d"/ppc_wrappers "$d"/zos_wrappers
    for f in "$d"/*.h; do
        b="$(basename "$f")"
        case "$b" in
            arm_mve.h|arm_cde.h|arm_cmse.h) rm -f "$f" ;;
            arm*|intrin.h|intrin0.h) ;;
            __clang_cuda_*|__clang_hip_*|__clang_spirv_*|__clang_gpu_*|opencl-c*|hlsl*|hexagon_*|hvx_*|altivec.h|htm*.h|\
            s390intrin.h|vecintrin.h|velintrin*|wasm_simd128.h|msa.h|larchintrin.h|lasxintrin.h|lsxintrin.h|riscv_*|\
            sifive_vector.h|andes_vector.h|amdgpuintrin.h|amdhsa_abi.h|nvptxintrin.h|spirvintrin.h|gpuintrin.h|\
            mm3dnow.h|cpuid.h|ia32intrin.h|x86*.h|__wmmintrin_*|cet.h|*intrin*.h) rm -f "$f" ;;
        esac
    done
}

part_llvm() {
    local key="llvm $LLVM_VERSION $LLVM_SHA256 ndk $NDK_VERSION api $API driver v3"
    if stamp_ok llvm "$key"; then info "clang + lld $LLVM_VERSION: already built"; return; fi
    step "clang + lld $LLVM_VERSION for Android (the long part)"
    local tar="$DL/llvm-project-$LLVM_VERSION.src.tar.xz" src="$WORK/src/llvm-project-$LLVM_VERSION.src"
    download "https://github.com/llvm/llvm-project/releases/download/llvmorg-$LLVM_VERSION/llvm-project-$LLVM_VERSION.src.tar.xz" "$tar" "$LLVM_SHA256"
    if [ ! -f "$src/llvm/CMakeLists.txt" ]; then
        info "unpacking"
        mkdir -p "$WORK/src"
        rm -rf "$src"
        run "tar (llvm)" tar -xJf "$tar" -C "$WORK/src"
    fi
    # 1. the table generators for THIS machine (the Android build runs them while it builds)
    info "table generators (host)"
    run "cmake (llvm host)" cmake -S "$src/llvm" -B "$WORK/llvm-host" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DLLVM_ENABLE_PROJECTS=clang -DLLVM_TARGETS_TO_BUILD=AArch64 -DLLVM_INCLUDE_TESTS=OFF \
        -DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF
    local gens
    gens=$(ninja -C "$WORK/llvm-host" -t targets all | grep -oE '^(llvm-tblgen|clang-tblgen|llvm-min-tblgen):' | tr -d ':' | sort -u | tr '\n' ' ')
    [ -n "$gens" ] || fail "no table generators found in the host build"
    # shellcheck disable=SC2086
    run "ninja (llvm host)" ninja -C "$WORK/llvm-host" -j "$JOBS" $gens
    # 2. clang + lld for Android: one multicall executable (LLVM_TOOL_LLVM_DRIVER_BUILD) with only clang and lld in it
    #    (every other tool of the driver is turned off), only the AArch64 back end, nothing optional (no
    #    zlib/zstd/xml/terminfo/plugins), static libc++ (no libc++_shared.so to ship), 16 KB pages (Android 15+)
    info "clang + lld (Android, $JOBS jobs)"
    local off=() t
    for t in SANCOV LLVM_SYMBOLIZER LLVM_SIZE LLVM_READTAPI LLVM_READOBJ LLVM_RC LLVM_OBJDUMP LLVM_OBJCOPY LLVM_NM LLVM_ML \
             LLVM_LIPO LLVM_LIBTOOL_DARWIN LLVM_IFS LLVM_GSYMUTIL LLVM_DWP LLVM_DEBUGINFOD_FIND LLVM_DEBUGINFOD LLVM_CXXFILT \
             LLVM_CGDATA LLVM_AR DSYMUTIL; do off+=("-DLLVM_TOOL_${t}_BUILD=OFF"); done
    run "cmake (llvm android)" cmake -S "$src/llvm" -B "$WORK/llvm-android" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        "${ANDROID_CMAKE[@]}" -DLLVM_ENABLE_PROJECTS="clang;lld" -DLLVM_TARGETS_TO_BUILD=AArch64 \
        -DLLVM_HOST_TRIPLE=aarch64-linux-android -DLLVM_DEFAULT_TARGET_TRIPLE="aarch64-linux-android$API" \
        -DLLVM_NATIVE_TOOL_DIR="$WORK/llvm-host/bin" \
        -DLLVM_ENABLE_ZLIB=OFF -DLLVM_ENABLE_ZSTD=OFF -DLLVM_ENABLE_LIBXML2=OFF -DLLVM_ENABLE_LIBEDIT=OFF \
        -DLLVM_ENABLE_LIBPFM=OFF -DLLVM_ENABLE_CURL=OFF -DLLVM_ENABLE_HTTPLIB=OFF -DLLVM_ENABLE_PLUGINS=OFF \
        -DCLANG_PLUGIN_SUPPORT=OFF -DLLVM_ENABLE_BINDINGS=OFF -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF \
        -DLLVM_INCLUDE_EXAMPLES=OFF -DLLVM_INCLUDE_DOCS=OFF -DLLVM_BUILD_UTILS=OFF -DLLVM_INCLUDE_UTILS=OFF \
        -DCLANG_INCLUDE_TESTS=OFF -DCLANG_INCLUDE_DOCS=OFF -DCLANG_ENABLE_ARCMT=OFF -DCLANG_ENABLE_STATIC_ANALYZER=OFF \
        -DLLVM_PARALLEL_LINK_JOBS=2 -DLLVM_TOOL_LLVM_DRIVER_BUILD=ON -DLLVM_BUILD_TOOLS=OFF "${off[@]}" \
        -DCLANG_TOOL_CLANG_SCAN_DEPS_BUILD=OFF -DCLANG_TOOL_CLANG_INSTALLAPI_BUILD=OFF
    local def="$WORK/llvm-android/tools/llvm-driver/LLVMDriverTools.def"
    local extra; extra="$(grep -oE 'LLVM_DRIVER_TOOL\("[^"]+", [a-z_]+\)' "$def" | grep -vE ', (clang|lld)\)$' || true)"
    [ -z "$extra" ] || info "WARNING: the llvm driver also has: $(echo "$extra" | tr '\n' ' ') (bigger, still works)"
    grep -q '"clang", clang' "$def" && grep -q '"ld.lld", lld' "$def" || fail "the llvm driver has no clang or ld.lld ($def)"
    run "ninja (llvm driver: clang + lld)" ninja -C "$WORK/llvm-android" -j "$JOBS" llvm-driver clang-resource-headers
    local b="$WORK/llvm-android" o="$PARTS/llvm"
    rm -rf "$o"; mkdir -p "$o/bin" "$o/licenses"
    run "strip (llvm)" "$STRIP" --strip-all -o "$o/bin/llvm" "$(readlink -f "$b/bin/llvm")"
    local res; res="$(ls -d "$b"/lib/clang/*/ | head -n1)"
    [ -f "$res/include/arm_neon.h" ] || fail "clang's resource headers have no arm_neon.h ($res)"
    mkdir -p "$o/clang/lib/clang"
    cp -r "${res%/}" "$o/clang/lib/clang/"
    prune_headers "$(ls -d "$o"/clang/lib/clang/*/include)"
    [ -f "$(ls -d "$o"/clang/lib/clang/*/include)/arm_neon.h" ] || fail "pruning removed arm_neon.h"
    cp "$src/LICENSE.TXT" "$o/licenses/LLVM-LICENSE.txt"
    stamp_set llvm "$key"
    info "clang + lld $(du -h "$o/bin/llvm" | cut -f1), headers $(du -sh "$o/clang" | cut -f1)"
}

# ---------------------------------------------------------------------------------------------------------- Python
part_python() {
    local helper key
    helper="$(sha256sum "$REPO/tools/dev/android_kit/kit_python.py" | cut -c1-16)"
    key="python $PY_VERSION $PY_TAG_COMMIT capstone $CAPSTONE_V pycryptodome $PYCRYPTODOME_V lz4 $LZ4_V api $API $SETUPTOOLS_PIN $helper v2"
    if stamp_ok python "$key"; then info "Python $PY_VERSION: already built"; return; fi
    step "Python $PY_VERSION for Android + capstone $CAPSTONE_V, pycryptodome $PYCRYPTODOME_V, lz4 $LZ4_V"
    local src="$WORK/src/cpython-$PY_VERSION"
    if [ ! -f "$src/Android/android.py" ] || [ "$(git -C "$src" rev-parse HEAD 2>/dev/null)" != "$PY_TAG_COMMIT" ]; then
        rm -rf "$src"; mkdir -p "$WORK/src"
        run "git clone (cpython)" git clone -q --depth 1 -b "v$PY_VERSION" https://github.com/python/cpython "$src"
        [ "$(git -C "$src" rev-parse HEAD)" = "$PY_TAG_COMMIT" ] || fail "cpython v$PY_VERSION is commit $(git -C "$src" rev-parse HEAD), expected $PY_TAG_COMMIT"
    fi
    # CPython's own Android build (Android/android.py): a Python for this machine, then the one for Android with its
    # libraries (libffi, xz, bzip2, ...: prebuilt by the BeeWare project, which the script downloads). It installs the
    # NDK it was tested with if it is missing (the container already has it).
    local prefix="$src/cross-build/aarch64-linux-android/prefix"
    local pyver="${PY_VERSION%.*}"
    local bpy="$WORK/buildpy/bin/python$pyver"
    local ckey="cpython $PY_VERSION $PY_TAG_COMMIT api $API"
    if [ -f "$STAMPS/cpython" ] && [ "$(cat "$STAMPS/cpython")" = "$ckey" ] && [ -x "$prefix/bin/python$pyver" ] && [ -x "$bpy" ]; then
        info "CPython $PY_VERSION: already built (Android and build machine)"
    else
        info "CPython (build machine, then Android API $API)"
        (cd "$src" && export ANDROID_HOME ANDROID_API_LEVEL=$API && run "android.py build" python3 Android/android.py build build)
        (cd "$src" && export ANDROID_HOME ANDROID_API_LEVEL=$API && run "android.py aarch64" python3 Android/android.py build aarch64-linux-android)
        [ -x "$prefix/bin/python$pyver" ] || fail "the Android build left no $prefix/bin/python$pyver"
        # the build machine's Python installed: it builds the packages' C extensions for Android
        info "build Python"
        rm -rf "$WORK/buildpy"
        (cd "$src/cross-build/build" && run "make install (build python)" make install prefix="$WORK/buildpy")
        printf '%s' "$ckey" > "$STAMPS/cpython"
    fi
    info "setuptools for the build Python"
    "$bpy" -m pip --version >/dev/null 2>&1 || run "ensurepip" "$bpy" -m ensurepip
    # shellcheck disable=SC2086
    run "pip install (setuptools)" "$bpy" -m pip install -q --root-user-action=ignore --disable-pip-version-check $SETUPTOOLS_PIN pkgconfig
    # the three packages: sdists of the versions of tools/requirements.txt
    local sd="$DL/sdist"; mkdir -p "$sd"
    run "pip download (sdists)" "$bpy" -m pip download -q --disable-pip-version-check --no-deps --no-binary :all: -d "$sd" \
        "capstone==$CAPSTONE_V" "pycryptodome==$PYCRYPTODOME_V" "lz4==$LZ4_V"
    local tp="$WORK/thirdparty"; rm -rf "$tp"; mkdir -p "$tp"
    local f; for f in "$sd"/capstone-"$CAPSTONE_V".tar.gz "$sd"/pycryptodome-"$PYCRYPTODOME_V".tar.gz "$sd"/lz4-"$LZ4_V".tar.gz; do
        [ -f "$f" ] || fail "missing sdist $f"
        run "tar ($(basename "$f"))" tar -xzf "$f" -C "$tp"
    done
    # libcapstone with only the AArch64 disassembler (what framework/recomp uses), as the shared library the Python
    # binding loads with ctypes from capstone/lib/
    info "libcapstone (AArch64 only)"
    run "cmake (capstone)" cmake -S "$tp/capstone-$CAPSTONE_V/src" -B "$tp/capstone-build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        "${ANDROID_CMAKE[@]}" -DBUILD_SHARED_LIBS=ON -DBUILD_STATIC_LIBS=OFF -DCAPSTONE_ARCHITECTURE_DEFAULT=OFF \
        -DCAPSTONE_ARM64_SUPPORT=ON -DCAPSTONE_BUILD_TESTS=OFF -DCAPSTONE_BUILD_CSTOOL=OFF -DCAPSTONE_INSTALL=OFF
    run "ninja (capstone)" ninja -C "$tp/capstone-build" -j "$JOBS"
    # the C extensions of pycryptodome and lz4, cross-compiled with the Android Python's build configuration
    info "pycryptodome and lz4 (C extensions for Android)"
    run "kit_python.py" "$bpy" "$REPO/tools/dev/android_kit/kit_python.py" --prefix "$prefix" --build-python "$bpy" \
        --capstone "$tp/capstone-$CAPSTONE_V" --libcapstone "$(readlink -f "$tp/capstone-build/libcapstone.so")" \
        --pycryptodome "$tp/pycryptodome-$PYCRYPTODOME_V" --lz4 "$tp/lz4-$LZ4_V" --strip "$STRIP" \
        --out "$PARTS/python.new" --pyver "$pyver"
    rm -rf "$PARTS/python"; mv "$PARTS/python.new" "$PARTS/python"
    cp "$src/LICENSE" "$PARTS/python/licenses/Python-LICENSE.txt"
    stamp_set python "$key"
    info "Python home $(du -sh "$PARTS/python/home" | cut -f1)"
}

# ---------------------------------------------------------------------------------------------------------- harness
part_harness() {
    local hsrc="$REPO/framework/tools/maxwell/spirv_harness"
    [ -f "$hsrc/SpirvHarness.csproj" ] || fail "no $hsrc/SpirvHarness.csproj"
    local srchash; srchash="$(cd "$REPO/framework/tools/maxwell" && find spirv_harness apply_patch.py -type f -not -path '*/bin/*' -not -path '*/obj/*' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)"
    local key="harness $srchash $RYUBING_URL ndk $NDK_VERSION api $API v2"
    if stamp_ok harness "$key"; then info "spirv_harness: already built"; return; fi
    step "spirv_harness (.NET NativeAOT for Android)"
    [ -x "$DOTNET" ] || fail "no .NET SDK at $DOTNET (the container installs it; else set DOTNET_ROOT)"
    # A scratch copy with the same relative layout the projects expect (framework/tools/maxwell/spirv_harness and
    # framework/private/third_party/ryubing): the repo is not written to (it may be mounted read-only).
    local h="$WORK/harness"; rm -rf "$h"; mkdir -p "$h/framework/tools/maxwell" "$h/framework/private/third_party"
    cp -r "$hsrc" "$h/framework/tools/maxwell/"
    cp "$REPO/framework/tools/maxwell/apply_patch.py" "$h/framework/tools/maxwell/"
    rm -rf "$h/framework/tools/maxwell/spirv_harness/bin" "$h/framework/tools/maxwell/spirv_harness/obj"
    local ry="$REPO/framework/private/third_party/ryubing"
    if [ -d "$ry/src/Ryujinx.Graphics.Shader" ]; then
        info "Ryubing: the copy of this port (framework/private/third_party/ryubing, checked by install_requirements)"
        cp -r "$ry" "$h/framework/private/third_party/ryubing"
    else
        local tgz="$DL/ryubing-a82350bb77.tar.gz"
        download "$RYUBING_URL" "$tgz"
        mkdir -p "$h/framework/private/third_party/ryubing"
        run "tar (ryubing)" tar -xzf "$tgz" -C "$h/framework/private/third_party/ryubing" --strip-components=1
    fi
    [ -d "$h/framework/private/third_party/ryubing/src/Ryujinx.Graphics.Shader" ] || fail "Ryubing has no src/Ryujinx.Graphics.Shader"
    # 16 KB pages for the NativeAOT executable too (the linker of the NDK does the link)
    cat > "$h/aot_android.targets" <<'EOF'
<Project>
  <ItemGroup Condition="'$(RuntimeIdentifier)' == 'linux-bionic-arm64'">
    <LinkerArg Include="-Wl,-z,max-page-size=16384" />
  </ItemGroup>
</Project>
EOF
    local proj="$h/framework/tools/maxwell/spirv_harness/SpirvHarness.csproj"
    export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1
    # the same harness for this machine first: it checks the probe shader the phone will translate
    info "check on this machine (probe shader)"
    run "dotnet build (host)" "$DOTNET" build "$proj" -c Release -v q -p:NuGetAudit=false
    local hostdll; hostdll="$(find "$h/framework/private/build/spirv_harness/bin" -name spirv_harness.dll | head -n1)"
    [ -n "$hostdll" ] || fail "the host build left no spirv_harness.dll"
    python3 "$REPO/android/recomp/probe/probe_shader.py" "$h/probe" >> "$LOG" 2>&1 || fail "probe_shader.py failed"
    local check; check="$("$DOTNET" "$hostdll" "$h/probe/code.bin" "$h/probe/ctrl.bin" -o "$h/probe/out.spv" 2>&1 | head -n1 || true)"
    info "host harness on the probe shader: $check"
    echo "$check" > "$h/selfcheck.txt"
    # NativeAOT for Android (bionic): the NDK's clang links it (found on PATH)
    info "NativeAOT linux-bionic-arm64"
    rm -rf "$h/framework/private/build/spirv_harness/obj"
    (export PATH="$NDKBIN:$PATH" && run "dotnet publish (android)" "$DOTNET" publish "$proj" -c Release -r linux-bionic-arm64 \
        -p:PublishAot=true -p:DisableUnsupportedError=true -p:PublishAotUsingRuntimePack=true -p:StripSymbols=true \
        -p:InvariantGlobalization=true -p:UseSystemResourceKeys=true -p:NuGetAudit=false -p:ObjCopyName=llvm-objcopy \
        -p:CustomAfterMicrosoftCommonTargets="$h/aot_android.targets" -o "$h/publish")
    [ -f "$h/publish/spirv_harness" ] || fail "the NativeAOT publish left no $h/publish/spirv_harness"
    local o="$PARTS/harness"; rm -rf "$o"; mkdir -p "$o/bin" "$o/licenses"
    run "strip (harness)" "$STRIP" --strip-all -o "$o/bin/spirv_harness" "$h/publish/spirv_harness"
    cp "$h/selfcheck.txt" "$o/selfcheck.txt"
    local lic; for lic in LICENSE.txt LICENSE; do
        [ -f "$h/framework/private/third_party/ryubing/$lic" ] && cp "$h/framework/private/third_party/ryubing/$lic" "$o/licenses/Ryujinx-LICENSE.txt"
    done
    [ -f "$o/licenses/Ryujinx-LICENSE.txt" ] || fail "Ryubing has no LICENSE.txt"
    local netlic; netlic="$(find "$(dirname "$DOTNET")" -maxdepth 1 -iname 'LICENSE.txt' | head -n1)"
    [ -n "$netlic" ] && cp "$netlic" "$o/licenses/dotnet-LICENSE.txt"
    local tpn; tpn="$(find "$(dirname "$DOTNET")" -maxdepth 1 -iname 'ThirdPartyNotices.txt' | head -n1)"
    [ -n "$tpn" ] && cp "$tpn" "$o/licenses/dotnet-ThirdPartyNotices.txt"
    stamp_set harness "$key"
    info "spirv_harness $(du -h "$o/bin/spirv_harness" | cut -f1)"
}

# ---------------------------------------------------------------------------------------------------------- assemble
# Checks every executable as Android will see it and writes the kit: AArch64, position independent, the system's
# linker, 16 KB-aligned segments and no library outside the system (+ Python's own).
check_elf() {   # file what [extra allowed NEEDED]
    local f="$1" what="$2" extra="${3:-}"
    local h; h="$("$READELF" -h -l -d "$f" 2>&1)" || fail "$what: not an ELF file"
    echo "$h" | grep -q 'Machine:.*AArch64' || fail "$what: not AArch64"
    echo "$h" | grep -q 'Type:.*DYN' || fail "$what: not position independent"
    echo "$h" | grep -q '/system/bin/linker64' || fail "$what: not an Android executable (no /system/bin/linker64)"
    local a; for a in $(echo "$h" | awk '$1 == "LOAD" {print $NF}'); do
        [ $((a)) -ge 16384 ] || fail "$what: a LOAD segment aligned to $a (16 KB needed)"
    done
    local n; for n in $(echo "$h" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p'); do
        case " libc.so libm.so libdl.so liblog.so libz.so $extra " in *" $n "*) ;; *) fail "$what needs $n (not a system library)" ;; esac
    done
}

part_assemble() {
    step "kit"
    local p
    for p in llvm python harness; do [ -d "$PARTS/$p" ] || fail "part $p not built yet (run without --only, or --only $p)"; done
    local pyver="${PY_VERSION%.*}"
    local tmp="$OUT.tmp"; rm -rf "$tmp"; mkdir -p "$tmp/lib/arm64-v8a" "$tmp/assets" "$tmp/licenses"
    cp "$PARTS/llvm/bin/llvm" "$tmp/lib/arm64-v8a/libtsuki_llvm.so"
    cp "$PARTS/python/python" "$tmp/lib/arm64-v8a/libtsuki_python.so"
    cp "$PARTS/harness/bin/spirv_harness" "$tmp/lib/arm64-v8a/libtsuki_harness.so"
    check_elf "$tmp/lib/arm64-v8a/libtsuki_llvm.so" "clang + lld"
    check_elf "$tmp/lib/arm64-v8a/libtsuki_python.so" python "libpython$pyver.so"
    check_elf "$tmp/lib/arm64-v8a/libtsuki_harness.so" spirv_harness
    cp -r "$PARTS/python/home" "$tmp/assets/python"
    cp -r "$PARTS/llvm/clang" "$tmp/assets/clang"
    cp "$PARTS"/llvm/licenses/* "$PARTS"/python/licenses/* "$PARTS"/harness/licenses/* "$tmp/licenses/"
    local clang_major; clang_major="$(ls "$tmp/assets/clang/lib/clang")"
    local selfcheck; selfcheck="$(cat "$PARTS/harness/selfcheck.txt")"
    # id: a hash of every file of the kit (path + content): the app unpacks the assets again when it changes
    local id; id="$(cd "$tmp" && find lib assets licenses -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)"
    local files bytes
    files="$(find "$tmp" -type f | wc -l)"
    bytes="$(du -sb "$tmp" | cut -f1)"
    KIT_SELFCHECK="$selfcheck" python3 - "$tmp/kit.json" <<EOF
import json, os, sys, time
json.dump({
    "kit_version": "$KIT_VERSION",
    "id": "$id",
    "built": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
    "api": $API,
    "ndk": "$NDK_VERSION",
    "llvm": "$LLVM_VERSION",
    "clang_major": "$clang_major",
    "python": "$PY_VERSION",
    "python_lib": "libpython$pyver.so",
    "capstone": "$CAPSTONE_V",
    "pycryptodome": "$PYCRYPTODOME_V",
    "lz4": "$LZ4_V",
    "ryubing": "$RYUBING_URL",
    "harness_host_check": os.environ["KIT_SELFCHECK"].strip(),
    "executables": {"llvm": "libtsuki_llvm.so", "python": "libtsuki_python.so", "harness": "libtsuki_harness.so"},
    "llvm_tools": ["clang", "ld.lld"],
    "files": $files,
    "bytes": $bytes,
}, open(sys.argv[1], "w"), indent=2)
EOF
    rm -rf "$OUT.old"
    if [ -d "$OUT" ]; then mv "$OUT" "$OUT.old"; fi
    mv "$tmp" "$OUT"
    rm -rf "$OUT.old"
    [ -n "$OWNER" ] && chown -R "$OWNER" "$OUT"
    # sizes: as installed (what the phone keeps) and roughly as compressed in the APK
    local z="$WORK/size_estimate.zip"; rm -f "$z"
    (cd "$OUT" && zip -q -r -9 "$z" lib assets) || true
    echo
    echo "Kit $KIT_VERSION (id $id) in $OUT"
    printf '   %-34s %8s\n' "executable / folder" "size"
    local f2; for f2 in "$OUT"/lib/arm64-v8a/*.so "$OUT"/assets/*; do printf '   %-34s %8s\n' "${f2#"$OUT"/}" "$(du -sh "$f2" | cut -f1)"; done
    printf '   %-34s %8s\n' "total (installed)" "$(du -sh "$OUT" | cut -f1)"
    [ -f "$z" ] && printf '   %-34s %8s\n' "total (compressed, APK estimate)" "$(du -h "$z" | cut -f1)"
    echo "   harness on this machine, probe shader: $selfcheck"
}

# ---------------------------------------------------------------------------------------------------------- run
want llvm && part_llvm
want python && part_python
want harness && part_harness
want assemble && part_assemble
echo
echo "Done in $(( ($(date +%s) - T0) / 60 )) min. Next: tools/android/build_apk.ps1 -Kit (it takes $OUT)."
