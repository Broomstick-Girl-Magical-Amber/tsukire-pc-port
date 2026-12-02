"""probe_python.py - Checks the Python of the recompilation kit (run on the phone by RecompProbe.java).

What the recompilation needs from Python, nothing of the game:
  - the interpreter and the standard modules the scripts use (ctypes, zlib, hashlib, struct, concurrent.futures...);
  - capstone (framework/recomp), pycryptodome (tools/internal/mods_nsp.py, romfs_source.py) and lz4 (nso2bin.py,
    recomp/nso.py), with known-answer tests;
  - that every script of the recompilation imports (framework/recomp, nso2bin, maxwell, tools/internal);
  - two small timings (capstone disassembly, AES-CTR) that say how fast this phone is next to a PC: run the same
    script on the PC to compare (python android/recomp/probe/probe_python.py --scripts <root of the port>).

  python probe_python.py --scripts <folder with framework/ and tools/>

Prints one line per check ("ok   ..." / "FAIL ...") and, last, "PROBE_PYTHON OK" or "PROBE_PYTHON FAIL <n>".
Exit code 0 only if everything passed.
"""
import argparse
import importlib
import os
import platform
import struct
import sys
import time
import traceback

failures = []


def check(name, fn):
    try:
        detail = fn()
        print(f"ok   {name}" + (f": {detail}" if detail else ""), flush=True)
    except Exception as e:  # report and go on: one run lists every problem
        failures.append(name)
        print(f"FAIL {name}: {type(e).__name__}: {e}", flush=True)
        for line in traceback.format_exc().strip().splitlines()[-4:]:
            print(f"     {line}", flush=True)


def interpreter():
    return f"{platform.python_implementation()} {platform.python_version()} on {sys.platform} ({platform.machine()}); prefix {sys.prefix}"


def stdlib():
    for m in ("ctypes", "zlib", "hashlib", "struct", "json", "csv", "bisect", "base64", "shutil", "glob",
              "concurrent.futures", "subprocess", "collections", "dataclasses", "functools", "contextlib", "io", "re"):
        importlib.import_module(m)
    import ctypes
    import zlib
    if zlib.decompress(zlib.compress(b"tsuki" * 100)) != b"tsuki" * 100:
        raise RuntimeError("zlib round trip")
    libc = ctypes.CDLL(None)
    if libc.strlen(b"tsuki") != 5:
        raise RuntimeError("ctypes call into libc")
    return "ctypes, zlib, hashlib, concurrent.futures, subprocess ..."


def capstone_check():
    import capstone
    from capstone import arm64_const  # noqa: F401  (what framework/recomp imports)
    md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    md.detail = True
    code = bytes.fromhex("200002 8b".replace(" ", "")) + bytes.fromhex("c0035fd6")  # add x0, x1, x2 ; ret
    got = [f"{i.mnemonic} {i.op_str}".strip() for i in md.disasm(code, 0x1000)]
    if got != ["add x0, x1, x2", "ret"]:
        raise RuntimeError(f"disassembly {got}")
    return f"{capstone.__version__} (core {'.'.join(map(str, capstone.cs_version()))})"


def crypto_check():
    from Crypto.Cipher import AES
    import Crypto
    # FIPS-197 C.1 (ECB) and SP 800-38A F.5.1 (CTR): the two modes mods_nsp.py uses (XTS is built on ECB there)
    k = bytes(range(16))
    if AES.new(k, AES.MODE_ECB).encrypt(bytes.fromhex("00112233445566778899aabbccddeeff")).hex() != "69c4e0d86a7b0430d8cdb78070b4c55a":
        raise RuntimeError("AES-ECB known answer")
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
    ctr = bytes.fromhex("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff")
    pt = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
    ct = AES.new(key, AES.MODE_CTR, nonce=b"", initial_value=ctr).encrypt(pt)
    if ct.hex() != "874d6191b620e3261bef6864990db6ce":
        raise RuntimeError("AES-CTR known answer")
    return f"pycryptodome {Crypto.__version__}"


def lz4_check():
    import lz4
    import lz4.block
    data = bytes(range(256)) * 64 + b"tsukihime" * 500
    packed = lz4.block.compress(data, store_size=False)
    if lz4.block.decompress(packed, uncompressed_size=len(data)) != data:
        raise RuntimeError("lz4 block round trip")
    return f"lz4 {lz4.__version__} ({len(data)} -> {len(packed)} bytes)"


def scripts_check(root):
    if not root:
        return "skipped (no --scripts)"
    fw = os.path.join(root, "framework")
    paths = [fw, os.path.join(fw, "tools"), os.path.join(fw, "tools", "maxwell"), os.path.join(root, "tools", "internal")]
    for p in paths:
        if not os.path.isdir(p):
            raise RuntimeError(f"missing {p}")
        if p not in sys.path:
            sys.path.insert(0, p)
    names = ["recomp", "recomp.__main__", "recomp.analysis", "recomp.emit", "recomp.nso", "nso2bin", "containers",
             "exefs_shaders", "mods_nsp", "romfs_source", "tsuki_shaders_offline"]
    for n in names:
        importlib.import_module(n)
    return f"{len(names)} modules"


def bench_capstone():
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    md.detail = True  # framework/recomp disassembles with details
    words = [0x8B020020, 0xD65F03C0, 0xF9400421, 0x91000421, 0xB4000040, 0x2A0103E0, 0x52800020, 0x94000000]
    code = struct.pack(f"<{len(words)}I", *words) * 4096  # 32768 instructions
    t = time.perf_counter()
    n = 0
    for i in md.disasm(code, 0x4000000000):
        n += len(i.operands)
    dt = time.perf_counter() - t
    return f"{32768 / dt / 1000:.0f} k instructions/s with details ({dt * 1000:.0f} ms)"


def bench_aes():
    from Crypto.Cipher import AES
    data = bytes(32 << 20)
    t = time.perf_counter()
    AES.new(bytes(16), AES.MODE_CTR, nonce=b"", initial_value=bytes(16)).decrypt(data)
    dt = time.perf_counter() - t
    return f"{32 / dt:.0f} MB/s ({dt * 1000:.0f} ms for 32 MB)"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scripts", default="", help="folder with framework/ and tools/ (the kit's scripts/ or the port root)")
    a = ap.parse_args()
    check("python", interpreter)
    check("standard library", stdlib)
    check("capstone", capstone_check)
    check("pycryptodome", crypto_check)
    check("lz4", lz4_check)
    check("recompilation scripts", lambda: scripts_check(a.scripts))
    if not failures:
        check("speed: capstone", bench_capstone)
        check("speed: AES-128-CTR", bench_aes)
    print("PROBE_PYTHON OK" if not failures else f"PROBE_PYTHON FAIL {len(failures)}: {', '.join(failures)}", flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
