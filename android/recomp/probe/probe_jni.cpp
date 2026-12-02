// probe_jni.cpp - Compiled ON THE PHONE by the recompilation check of the launcher (RecompProbe.java), with the same
// options as the game's recompiled code (tools/android/build_game.ps1), linked the same way (crt, libc++ static,
// libunwind, compiler builtins) and then loaded by the launcher with System.load. If the launcher gets the text of
// probeResult(), the phone's compiler, linker, headers and libraries made a library Android can load and run.
// It uses what the recompiled code uses: the runtime headers (nx/module.h -> nx/cpu.h -> arm_neon.h), C++20, exceptions
// across functions, a thread and libc++.
#include <jni.h>

#include <arm_neon.h>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include <nx/module.h>

namespace {

[[gnu::noinline]] void thrower(int v) {
    if (v > 0) throw std::runtime_error("unwind ok");
}

std::string run_checks() {
    std::string out;
    // exceptions: thrown in one function, caught in another (libunwind + libc++abi)
    try {
        thrower(1);
        out += "exceptions: NOT THROWN; ";
    } catch (const std::exception &e) {
        out += std::string("exceptions: ") + e.what() + "; ";
    }
    // a thread (bionic pthreads) and an atomic
    std::atomic<int> counter{0};
    std::thread t([&counter] {
        for (int i = 0; i < 1000; i++) counter.fetch_add(1, std::memory_order_relaxed);
    });
    t.join();
    out += "thread: " + std::to_string(counter.load()) + "; ";
    // NEON (the runtime's cpu.h uses it for the vector registers)
    uint32x4_t a = vdupq_n_u32(20), b = vdupq_n_u32(22);
    uint32x4_t c = vaddq_u32(a, b);
    out += "neon: " + std::to_string(vgetq_lane_u32(c, 3)) + "; ";
    // libc++ containers and C++20
    std::vector<uint64_t> v{1, 2, 3};
    uint64_t sum = 0;
    for (uint64_t x : v) sum += x;
    out += "c++: " + std::to_string(__cplusplus) + " sum " + std::to_string(sum);
    return out;
}

}  // namespace

extern "C" JNIEXPORT jstring JNICALL Java_io_github_tsukire_launcher_RecompProbe_probeResult(JNIEnv *env, jclass) {
    std::string s = run_checks();
    return env->NewStringUTF(s.c_str());
}
