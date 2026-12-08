"""kit_python.py - MAINTAINER (called by build_kit.sh): makes the Python of the Android recompilation kit.

From CPython's Android build (Android/android.py: <prefix> with bin/python3.x, lib/libpython3.x.so, lib/python3.x) and
the sdists of capstone, pycryptodome and lz4 (the versions of tools/requirements.txt), it writes <out>:
  python                      the interpreter (an Android executable: the APK installs it as libtsuki_python.so)
  home/lib/libpython3.x.so    PYTHONHOME of the phone: the library, the libraries it needs (libffi, ...)
  home/lib/python3.x/         the standard library (compiled to .pyc) and site-packages with the three packages
  licenses/                   capstone, pycryptodome, lz4 (+ CPython's, copied by build_kit.sh)

The C extensions are built by the build machine's Python of the SAME version, with the Android Python's build
configuration (its _sysconfigdata, found through _PYTHON_SYSCONFIGDATA_NAME): compiler, flags and file suffix are those
of the Android build (the way CPython builds its own modules when cross-compiling).
- pycryptodome: its own build (setup.py build_ext): it detects the compiler's features by compiling small programs with
  that compiler, and its modules are plain libraries loaded with ctypes (no libpython).
- lz4: setup.py build_ext, linked against libpython (Android resolves an extension's Python symbols only through its
  own DT_NEEDED: the Android build passes --no-undefined, so a missing one fails here, not on the phone).
- capstone: the Python binding (pure Python) + libcapstone.so built by build_kit.sh (AArch64 only) in capstone/lib/.
Left out of the standard library (unused by the recompilation, ~20 MB): tests, IDLE, tkinter, turtledemo, ensurepip,
lib2to3, the config-* build folder, ssl/hashlib's OpenSSL and sqlite3 (hashlib falls back to its built-in hashes).
"""
import argparse
import compileall
import glob
import os
import shutil
import subprocess
import sys
import tempfile


def log(msg):
    print(msg, flush=True)


def fail(msg):
    sys.exit(f"ERROR: {msg}")


def run(cmd, cwd=None, env=None):
    log("$ " + " ".join(cmd))
    r = subprocess.run(cmd, cwd=cwd, env=env)
    if r.returncode != 0:
        fail(f"{cmd[0]} exited with {r.returncode} (in {cwd})")


def cross_env(prefix, pyver, extra_ldflags=""):
    """Environment for the build Python to compile extensions with the Android build's configuration."""
    libdir = os.path.join(prefix, "lib", f"python{pyver}")
    found = glob.glob(os.path.join(libdir, "_sysconfigdata__android_*.py"))
    if len(found) != 1:
        fail(f"expected one _sysconfigdata__android_*.py in {libdir}, found {found}")
    name = os.path.splitext(os.path.basename(found[0]))[0]
    # only that module on the path: the Android standard library itself must not shadow the build Python's
    only = tempfile.mkdtemp(prefix="sysconfig_")
    shutil.copy(found[0], only)
    env = dict(os.environ)
    env["_PYTHON_SYSCONFIGDATA_NAME"] = name
    env["_PYTHON_HOST_PLATFORM"] = "android-aarch64"
    env["PYTHONPATH"] = only
    env["LDFLAGS"] = (f"-L{os.path.join(prefix, 'lib')} " + extra_ldflags).strip()
    env.pop("CFLAGS", None)
    env.pop("CPPFLAGS", None)
    return env, name


def ext_suffix(prefix, pyver, env):
    out = subprocess.run([sys.executable, "-c", "import sysconfig; print(sysconfig.get_config_var('EXT_SUFFIX'))"],
                         env=env, capture_output=True, text=True)
    s = out.stdout.strip()
    if out.returncode != 0 or "android" not in s:
        fail(f"the cross configuration does not give an Android extension suffix ({s!r}): {out.stderr.strip()}")
    return s


def copy_package(src, dst, keep_ext=(".py", ".so")):
    """The runtime files of a package (sources and tests left out)."""
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "tests", "test", "SelfTest", "build")]
        for f in files:
            if f.endswith(keep_ext):
                rel = os.path.relpath(os.path.join(root, f), src)
                os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True)
                shutil.copy2(os.path.join(root, f), os.path.join(dst, rel))


def check_android_so(path, readelf, allowed):
    out = subprocess.run([readelf, "-h", "-d", path], capture_output=True, text=True).stdout
    if "AArch64" not in out:
        fail(f"{path}: not AArch64")
    for line in out.splitlines():
        if "(NEEDED)" in line:
            lib = line.split("[", 1)[1].rstrip("]")
            if lib not in allowed:
                fail(f"{path} needs {lib}, not a system library nor one of the kit's")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prefix", required=True, help="the Android build's prefix (cross-build/aarch64-linux-android/prefix)")
    ap.add_argument("--build-python", required=True)
    ap.add_argument("--pyver", required=True, help="3.13")
    ap.add_argument("--capstone", required=True, help="capstone sdist folder")
    ap.add_argument("--libcapstone", required=True, help="libcapstone.so built for Android")
    ap.add_argument("--pycryptodome", required=True, help="pycryptodome sdist folder")
    ap.add_argument("--lz4", required=True, help="lz4 sdist folder")
    ap.add_argument("--strip", required=True, help="llvm-strip of the NDK")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    if os.path.realpath(sys.executable) != os.path.realpath(a.build_python):
        fail(f"run me with the build Python ({a.build_python})")
    if f"{sys.version_info.major}.{sys.version_info.minor}" != a.pyver:
        fail(f"the build Python is {sys.version_info.major}.{sys.version_info.minor}, the Android one {a.pyver}")
    prefix = os.path.abspath(a.prefix)
    readelf = os.path.join(os.path.dirname(a.strip), "llvm-readelf")
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        shutil.rmtree(out)
    home = os.path.join(out, "home")
    lib = os.path.join(home, "lib")
    std = os.path.join(lib, f"python{a.pyver}")
    site = os.path.join(std, "site-packages")
    os.makedirs(os.path.join(out, "licenses"))

    # ---- the interpreter, libpython and the libraries it needs
    exe = os.path.join(prefix, "bin", f"python{a.pyver}")
    run([a.strip, "--strip-all", "-o", os.path.join(out, "python"), exe])
    os.makedirs(lib)
    libpy = f"libpython{a.pyver}.so"
    skip_libs = ("libssl", "libcrypto", "libsqlite3")
    for f in sorted(os.listdir(os.path.join(prefix, "lib"))):
        p = os.path.join(prefix, "lib", f)
        if f.endswith(".so") and os.path.isfile(p) and not f.startswith(skip_libs):
            run([a.strip, "--strip-unneeded", "-o", os.path.join(lib, f), os.path.realpath(p)])
    if not os.path.isfile(os.path.join(lib, libpy)):
        fail(f"no {libpy} in {prefix}/lib")

    # ---- the standard library, without what the recompilation never uses
    drop_dirs = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "__pycache__"}
    src_std = os.path.join(prefix, "lib", f"python{a.pyver}")

    def ignore(d, names):
        out_ = set()
        for n in names:
            if n in drop_dirs or n.startswith("config-") or n == "site-packages":
                out_.add(n)
            elif n.startswith(("_ssl.", "_hashlib.", "_sqlite3.", "_tkinter.", "_test", "xxlimited", "_xxtestfuzz")) and n.endswith(".so"):
                out_.add(n)
            elif n == "sqlite3" and os.path.basename(d) == f"python{a.pyver}":
                out_.add(n)
        return out_

    shutil.copytree(src_std, std, ignore=ignore)
    os.makedirs(site)
    for so in glob.glob(os.path.join(std, "lib-dynload", "*.so")):
        run([a.strip, "--strip-unneeded", so])

    # ---- capstone: the binding + libcapstone.so (AArch64 only)
    copy_package(os.path.join(a.capstone, "capstone"), os.path.join(site, "capstone"), keep_ext=(".py",))
    os.makedirs(os.path.join(site, "capstone", "lib"), exist_ok=True)
    run([a.strip, "--strip-unneeded", "-o", os.path.join(site, "capstone", "lib", "libcapstone.so"), a.libcapstone])
    shutil.copy(os.path.join(a.capstone, "LICENSE.TXT"), os.path.join(out, "licenses", "capstone-LICENSE.txt"))

    # ---- pycryptodome (its own build: feature checks with the Android compiler; ctypes modules, no libpython)
    env, _ = cross_env(prefix, a.pyver)
    suffix = ext_suffix(prefix, a.pyver, env)
    log(f"extension suffix {suffix}")
    run([sys.executable, "setup.py", "build_ext", "--inplace"], cwd=a.pycryptodome, env=env)
    copy_package(os.path.join(a.pycryptodome, "lib", "Crypto"), os.path.join(site, "Crypto"))
    shutil.copy(os.path.join(a.pycryptodome, "LICENSE.rst"), os.path.join(out, "licenses", "pycryptodome-LICENSE.rst"))

    # ---- lz4 (Python C API: linked against libpython)
    env, _ = cross_env(prefix, a.pyver, f"-lpython{a.pyver}")
    env["PYLZ4_USE_SYSTEM_LZ4"] = "False"
    run([sys.executable, "setup.py", "build_ext", "--inplace"], cwd=a.lz4, env=env)
    copy_package(os.path.join(a.lz4, "lz4"), os.path.join(site, "lz4"))
    shutil.copy(os.path.join(a.lz4, "LICENSE"), os.path.join(out, "licenses", "python-lz4-LICENSE.txt"))

    # every extension: built for Android, stripped, needing only the system and the kit's libraries
    kit_libs = sorted(f for f in os.listdir(lib) if f.endswith(".so"))
    allowed = {"libc.so", "libm.so", "libdl.so", "liblog.so", "libz.so"} | set(kit_libs)
    sos = [os.path.join(r, f) for r, _, fs in os.walk(site) for f in fs if f.endswith(".so")]
    want = {"Crypto/Cipher/_raw_aes": False, "lz4/block/_block": False, "capstone/lib/libcapstone": False}
    for so in sos:
        run([a.strip, "--strip-unneeded", so])
        check_android_so(so, readelf, allowed)
        rel = os.path.relpath(so, site).replace(os.sep, "/")
        for k in want:
            if rel.startswith(k):
                want[k] = True
    missing = [k for k, v in want.items() if not v]
    if missing:
        fail(f"modules not built: {missing}")
    for so in [os.path.join(lib, f) for f in kit_libs] + glob.glob(os.path.join(std, "lib-dynload", "*.so")):
        check_android_so(so, readelf, allowed)

    # ---- .pyc next to every .py (checked by hash, never by date: the files get new dates when the phone unpacks them)
    ok = compileall.compile_dir(std, quiet=1, workers=0, invalidation_mode=compileall.py_compile.PycInvalidationMode.UNCHECKED_HASH)
    if not ok:
        fail("compileall reported errors")
    n_so = len(sos)
    log(f"Python home: {sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(home) for f in fs) >> 20} MB, "
        f"{n_so} extension modules in site-packages")


if __name__ == "__main__":
    main()
