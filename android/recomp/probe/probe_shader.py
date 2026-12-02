"""probe_shader.py - A tiny Maxwell compute shader made from nothing (no game data), for checking the shader harness.

Writes <out>/code.bin and <out>/ctrl.bin in the layout spirv_harness reads (framework/tools/maxwell/spirv_harness:
Program.Translate and StaticGpuAccessor): the code block starts with the harness's compute marker, the program starts at
0x30 (control +0x708) and is one scheduling word, EXIT and two NOPs; the control section is 0x880 bytes with the
work-group size 1x1x1 (+0x748), no shared memory (+0x754) and no constant data (+0x6fc / +0x700).
The harness should print "compute ok <n> bytes": a SPIR-V module translated by Ryujinx's translator. Any other status
still means the harness started and ran the translator (the phone's check reports the line as it is).

  python probe_shader.py <out dir>
"""
import os
import struct
import sys

COMPUTE_MAGIC = 0x12345679   # spirv_harness Program.ComputeMagic
START = 0x30
SCHED = 0x001FFC00FD4007EF   # scheduling control word (every 4th 64-bit word of Maxwell code)
EXIT = 0xE30000000007000F    # EXIT (always)
NOP = 0x50B0000000070F00     # NOP


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: probe_shader.py <out dir>")
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    code = bytearray(START)
    struct.pack_into("<I", code, 0, COMPUTE_MAGIC)
    code += struct.pack("<4Q", SCHED, EXIT, NOP, NOP)
    code += struct.pack("<4Q", SCHED, NOP, NOP, NOP)  # padding: the decoder may read a little past EXIT
    ctrl = bytearray(0x880)
    struct.pack_into("<I", ctrl, 0x6FC, 0)        # constant data size
    struct.pack_into("<I", ctrl, 0x700, 0)        # constant data offset
    struct.pack_into("<I", ctrl, 0x704, len(code))  # code size (as the NVN control section has it)
    struct.pack_into("<I", ctrl, 0x708, START)    # program start
    struct.pack_into("<3I", ctrl, 0x748, 1, 1, 1)  # work-group size
    struct.pack_into("<I", ctrl, 0x754, 0)        # shared memory
    with open(os.path.join(out, "code.bin"), "wb") as f:
        f.write(code)
    with open(os.path.join(out, "ctrl.bin"), "wb") as f:
        f.write(ctrl)
    print(f"probe shader: {len(code)} + {len(ctrl)} bytes in {out}")


if __name__ == "__main__":
    main()
