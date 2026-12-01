#!/usr/bin/env python3
"""Test of AP_TOUCH_MENU (apply_touch_menu.py): the touch menu and the system Back on Android.

Builds for the host, with __ANDROID__ defined and the NDK and JNI stubbed (the headers of test_android_keyboard.py),
three files of the tree as they are:
  runtime/src/platform_android_input.cpp        fake touch and key events go in through on_input
  games/tsukihime_common/touch_menu_tsuki.cpp   the menu (claims fingers, gives the icons)
  games/tsukihime_common/hle_hid_tsuki.cpp      what the game gets: touch samples and pad buttons
with a fake clock, a fake window (a 19.5:9 phone, 2340x1080, or a 16:9 one) and the help bar's state set by hand.
Each "frame" draws (overlay_icons, as the present pass), asks for a touch sample (GetTouchScreenStates) and runs the
pad hook. Checks:
  - closed: only the three-line button (top left) is drawn; a tap on it opens the menu and the game gets no touch
  - system menu = Y, mini menu = Up, dialogue log = X, auto = L, each once; the game gets no touch
  - back: B with the help bar on screen, Y without it, B when the HUD does not tag the bar or NX_BACK_SMART=0
  - fast forward / rewind: ZR / ZL for as long as the finger is down, also when it slides off the button
  - a finger on the game while fast forward is held: the game gets its touch, no two-finger gesture
  - where a button would be while the menu is closed: the game's touch
  - after a controller: nothing drawn, and a touch on the hidden button is the game's (then the buttons come back)
  - the system Back (down and up in the same instant): B / Y for at least 100 ms; from a controller: B, as before
  - NX_TOUCH_MENU=0: nothing drawn, every finger is the game's
  - the screenshot button: the buttons hide, one request for the picture's rectangle (without the bars), the buttons
    come back, and nothing of that reaches the game
  - the columns: in the middle of the bars on a 19.5:9 phone, at the edge of the screen on a 16:9 one
Needs g++ or clang++ on a POSIX host (Linux, WSL, MSYS2). On Windows it runs itself in WSL if there is one (with
python3 and g++ inside: sudo apt install python3 g++), otherwise it skips.
Run from anywhere: python tools/tests/test_touch_menu.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_android_keyboard import POSIX_FALLBACK, STUBS, write_tree  # noqa: E402  (the same NDK and JNI stubs)

ROOT = HERE.parents[1]
FW = ROOT / "framework"
SRC = FW / "runtime" / "src"
GAME = FW / "games" / "tsukihime_common"

PLATFORM_TU = r'''
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#if defined(_WIN32) && !defined(__MINGW32__)
#include <time.h>
#define CLOCK_MONOTONIC 1
static int clock_gettime(int, timespec* ts) { return timespec_get(ts, TIME_UTC) ? 0 : -1; }
#endif
#include "platform_android_input.cpp"

struct AInputEvent {
    int32_t type, source, device, code, action, repeat;
    int64_t time;
    int32_t n;
    int32_t ids[4];
    float xs[4], ys[4];
};
int32_t AInputEvent_getType(const AInputEvent* e) { return e->type; }
int32_t AInputEvent_getSource(const AInputEvent* e) { return e->source; }
int32_t AInputEvent_getDeviceId(const AInputEvent* e) { return e->device; }
int32_t AKeyEvent_getKeyCode(const AInputEvent* e) { return e->code; }
int32_t AKeyEvent_getAction(const AInputEvent* e) { return e->action; }
int32_t AKeyEvent_getScanCode(const AInputEvent*) { return 0; }
int32_t AKeyEvent_getRepeatCount(const AInputEvent* e) { return e->repeat; }
int32_t AKeyEvent_getFlags(const AInputEvent*) { return 8; }
int32_t AKeyEvent_getMetaState(const AInputEvent*) { return 0; }
int32_t AMotionEvent_getAction(const AInputEvent* e) { return e->action; }
int32_t AMotionEvent_getPointerId(const AInputEvent* e, size_t k) { return e->ids[k]; }
float AMotionEvent_getX(const AInputEvent* e, size_t k) { return e->xs[k]; }
float AMotionEvent_getY(const AInputEvent* e, size_t k) { return e->ys[k]; }
size_t AMotionEvent_getPointerCount(const AInputEvent* e) { return size_t(e->n); }
float AMotionEvent_getAxisValue(const AInputEvent*, int32_t, size_t) { return 0; }
int64_t AMotionEvent_getEventTime(const AInputEvent* e) { return e->time; }

// JNI: no InputDevice here (the HUD's controller kind is not tested; test_android_keyboard.py does it)
jclass JNIEnv::FindClass(const char*) { return nullptr; }
jmethodID JNIEnv::GetStaticMethodID(jclass, const char*, const char*) { return nullptr; }
jmethodID JNIEnv::GetMethodID(jclass, const char*, const char*) { return nullptr; }
jobject JNIEnv::CallStaticObjectMethod(jclass, jmethodID, ...) { return nullptr; }
jobject JNIEnv::CallObjectMethod(jobject, jmethodID, ...) { return nullptr; }
jint JNIEnv::CallIntMethod(jobject, jmethodID, ...) { return 0; }
jboolean JNIEnv::CallBooleanMethod(jobject, jmethodID, ...) { return JNI_FALSE; }
const char* JNIEnv::GetStringUTFChars(jstring, jboolean*) { return ""; }
void JNIEnv::ReleaseStringUTFChars(jstring, const char*) {}
void JNIEnv::DeleteLocalRef(jobject) {}
jboolean JNIEnv::ExceptionCheck() { return JNI_FALSE; }
void JNIEnv::ExceptionClear() {}
jint JavaVM::GetEnv(void**, jint) { return JNI_ERR; }
jint JavaVM::AttachCurrentThread(JNIEnv**, void*) { return JNI_ERR; }
jint JavaVM::DetachCurrentThread() { return JNI_OK; }

int g_win_w = 2340, g_win_h = 1080;
int32_t ANativeWindow_getWidth(ANativeWindow*) { return g_win_w; }   // the macro makes these window_pixel_width/height
int32_t ANativeWindow_getHeight(ANativeWindow*) { return g_win_h; }

namespace nx {
namespace game { const Info kInfo = {"tsukihime_global", "Tsukihime", 0, "", ""}; }
namespace plat {
ANativeWindow* android_window() { return reinterpret_cast<ANativeWindow*>(&g_win_w); }
const TouchButton* touch_buttons(size_t& n) { n = 0; return nullptr; }
bool touch_enabled() { return true; }
bool touch_mirrored() { return false; }
float touch_opacity_scale() { return 1; }
uint64_t touch_hit(float, float, float) { return 0; }
void input_script(PadState&) {}
}  // namespace plat
}  // namespace nx

// ---- for the test: fingers and keys through on_input --------------------------------------------------------------
struct Finger { int id; float x, y; };
static std::vector<Finger> g_down;
static int64_t g_event_ns = 0;
static JavaVM g_fake_vm;
static ANativeActivity g_activity = {&g_fake_vm, nullptr, nullptr, nullptr};
static android_app g_app = {&g_activity};
static AInputEvent motion(int32_t action) {
    AInputEvent e{};
    e.type = AINPUT_EVENT_TYPE_MOTION, e.source = AINPUT_SOURCE_TOUCHSCREEN, e.device = 3, e.action = action;
    e.time = (g_event_ns += 1000000);
    e.n = int32_t(g_down.size());
    for (size_t k = 0; k < g_down.size(); k++) e.ids[k] = g_down[k].id, e.xs[k] = g_down[k].x, e.ys[k] = g_down[k].y;
    return e;
}
void test_finger_down(int id, float x, float y) {
    g_down.push_back({id, x, y});
    AInputEvent e = motion(g_down.size() == 1 ? AMOTION_EVENT_ACTION_DOWN
                                              : AMOTION_EVENT_ACTION_POINTER_DOWN | int32_t((g_down.size() - 1) << 8));
    nx::plat::on_input(&g_app, &e);
}
void test_finger_move(int id, float x, float y) {
    for (auto& f : g_down)
        if (f.id == id) f.x = x, f.y = y;
    AInputEvent e = motion(AMOTION_EVENT_ACTION_MOVE);
    nx::plat::on_input(&g_app, &e);
}
void test_finger_up(int id) {
    size_t k = 0;
    while (k < g_down.size() && g_down[k].id != id) k++;
    if (k == g_down.size()) return;
    AInputEvent e = motion(g_down.size() == 1 ? AMOTION_EVENT_ACTION_UP : AMOTION_EVENT_ACTION_POINTER_UP | int32_t(k << 8));
    nx::plat::on_input(&g_app, &e);
    g_down.erase(g_down.begin() + long(k));
}
int test_key(int device, int source, int code, int action) {
    AInputEvent e{};
    e.type = AINPUT_EVENT_TYPE_KEY, e.source = source, e.device = device, e.code = code, e.action = action;
    return nx::plat::on_input(&g_app, &e);
}
'''

GAME_TU = r'''
#include "hle_hid_tsuki.cpp"
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <string>
#include <vector>

void test_finger_down(int id, float x, float y);
void test_finger_move(int id, float x, float y);
void test_finger_up(int id);
int test_key(int device, int source, int code, int action);
extern int g_win_w, g_win_h;

static std::vector<std::string> g_logs;
static bool g_bar = false, g_tagged = true;
extern "C" bool nx_help_bar_visible() { return g_bar; }
namespace nx {
void log(const char* fmt, ...) {
    char b[512];
    va_list a;
    va_start(a, fmt);
    std::vsnprintf(b, sizeof b, fmt, a);
    va_end(a);
    g_logs.push_back(b);
    if (std::getenv("TEST_LOG")) std::fprintf(stderr, "%s\n", b);
}
[[noreturn]] void fatal(const char* fmt, ...) { va_list a; va_start(a, fmt); std::vfprintf(stderr, fmt, a); va_end(a); std::exit(9); }
HleFn hle_lookup(const char*) { return nullptr; }
HleRegistrar::HleRegistrar(const char*, HleFn) {}
std::string describe(uint64_t) { return {}; }
namespace tsuki { std::string describe_buttons(uint64_t, uint64_t) { return {}; } }
namespace tsuki { void keyboard_pad(plat::PadState&) {} }
namespace tsuki::hud { bool help_bar_tagged() { return g_tagged; } }
namespace plat {
PadHook pad_hook = nullptr;
OverlayIcons overlay_icons = nullptr;
int g_shots = 0;
float g_shot_rect[4] = {};
void screenshot(float fx, float fy, float fw, float fh) {
    g_shots++, g_shot_rect[0] = fx, g_shot_rect[1] = fy, g_shot_rect[2] = fw, g_shot_rect[3] = fh;
}
uint64_t g_now = 1000000000ull;
uint64_t monotonic_ns() { return g_now; }
PictureRect picture_rect(uint32_t cw, uint32_t ch) {  // 16:9 in the middle, as nvn_vk.cpp
    PictureRect r;
    r.w = cw, r.h = ch;
    if (uint64_t(cw) * 9 > uint64_t(ch) * 16) r.w = ch * 16 / 9, r.x = int32_t((cw - r.w) / 2);
    else r.h = cw * 9 / 16, r.y = int32_t((ch - r.h) / 2);
    return r;
}
}  // namespace plat
}  // namespace nx

using namespace nx;
static int fails = 0;
static void check(bool ok, const char* what) {
    fails += !ok;
    std::printf("%s %s\n", ok ? "ok  " : "FAIL", what);
}

// One frame: the present pass draws, the game reads its touch screen and its pad.
struct Frame {
    size_t icons = 0;
    plat::OverlayIcon icon[16];
    uint64_t buttons = 0;
};
static int g_starts = 0, g_ends = 0;
static Frame frame() {
    Frame f;
    plat::g_now += 16666667;
    if (plat::overlay_icons) {
        const plat::PictureRect r = plat::picture_rect(uint32_t(g_win_w), uint32_t(g_win_h));
        const float box[4] = {float(r.x) / float(g_win_w), float(r.y) / float(g_win_h), float(r.w) / float(g_win_w),
                              float(r.h) / float(g_win_h)};
        f.icons = plat::overlay_icons(f.icon, 16, box, float(g_win_w) / float(g_win_h));
    }
    TouchSample s = next_touch_sample();
    if (s.count && (s.attr & kAttrStart)) g_starts++;
    if (s.count && (s.attr & kAttrEnd)) g_ends++;
    plat::PadState p;
    plat::read_pad(p);  // as hle_hid.cpp: the platform's pad, then the game's hook
    plat::pad_hook(p);
    f.buttons = p.buttons;
    return f;
}
// Frames for ms milliseconds: in how many each bit was down, and the icons of the last one.
struct Run {
    int frames = 0, y = 0, b = 0, up = 0, zl = 0, zr = 0, x = 0, a = 0, l = 0;
    Frame last;
};
static Run wait(int ms, Run r = {}) {
    for (int t = 0; t < ms; t += 17) {
        Frame f = frame();
        r.frames++;
        r.y += !!(f.buttons & plat::kY), r.b += !!(f.buttons & plat::kB), r.up += !!(f.buttons & plat::kUp);
        r.zl += !!(f.buttons & plat::kZL), r.zr += !!(f.buttons & plat::kZR), r.x += !!(f.buttons & plat::kX);
        r.a += !!(f.buttons & plat::kA), r.l += !!(f.buttons & plat::kL);
        r.last = f;
    }
    return r;
}
// Where an icon is drawn, in window pixels (the menu must be open for all but the toggle).
static bool find(const Frame& f, uint32_t icon, float& x, float& y) {
    for (size_t k = 0; k < f.icons; k++)
        if (f.icon[k].icon == icon) {
            x = f.icon[k].x * float(g_win_w), y = f.icon[k].y * float(g_win_h);
            return true;
        }
    return false;
}
static Run tap(float x, float y, int hold_ms = 70) {
    test_finger_down(1, x, y);
    Run r = wait(hold_ms);
    test_finger_up(1);
    return wait(300, r);
}
static int touches() { return g_starts; }
enum { kLines = 1, kCross, kGear, kBack, kTopBar, kForward, kRewind, kClock, kPlay, kCamera };
constexpr int kBackKey = 4, kSrcVirtual = 0x301, kSrcGamepad = 0x501;

int main(int argc, char** argv) {
    const std::string sc = argc > 1 ? argv[1] : "";
    if (std::getenv("TEST_NARROW")) g_win_w = 1920;
    wait(100);
    Frame f = frame();
    float tx = 0, ty = 0, x = 0, y = 0;
    if (sc == "off") {  // NX_TOUCH_MENU=0
        check(f.icons == 0, "NX_TOUCH_MENU=0: nothing drawn");
        const int before = touches();
        tap(105, 90);
        check(touches() == before + 1, "NX_TOUCH_MENU=0: a tap where the button would be is the game's");
        return fails ? 1 : 0;
    }
    if (sc == "wide") {
        check(f.icons == 1 && f.icon[0].icon == kLines, "closed: only the three-line button");
        check(find(f, kLines, tx, ty) && tx > 0 && tx < 210 && ty > 0 && ty < 0.15f * 1080, "19.5:9: it is in the left bar, at the top");
        int before = touches();
        Run r = tap(tx, ty);
        check(touches() == before, "a tap on it: the game gets no touch");
        check(r.last.icons == 9, "the menu opens: 9 buttons");
        float fx = 0, fy = 0, rx = 0, ry = 0, gx = 0, gy = 0, mx = 0, my = 0, bx = 0, by = 0, hx = 0, hy = 0, ax = 0, ay = 0,
              cx = 0, cy = 0;
        check(find(r.last, kCross, x, y) && std::fabs(x - tx) < 1, "the three lines turn into a cross");
        check(find(r.last, kForward, fx, fy) && find(r.last, kRewind, rx, ry) && find(r.last, kClock, hx, hy) &&
                  find(r.last, kPlay, ax, ay) && fx > 2340 - 210 && rx > 2340 - 210 && hx > 2340 - 210 &&
                  ax > 2340 - 210 && hy < ay && ay < fy && fy < ry,
              "right bar, top to bottom: dialogue log, auto, (screenshot), fast forward, rewind");
        check(find(r.last, kCamera, cx, cy) && cx > 2340 - 210 && ay < cy && cy < fy, "the screenshot button between auto and fast forward");
        check(find(r.last, kGear, gx, gy) && find(r.last, kTopBar, mx, my) && find(r.last, kBack, bx, by) && ty < my &&
                  my < gy && gy < by && by < 1080 && std::fabs(gx - tx) < 1 && std::fabs(bx - tx) < 1,
              "left column: the button, mini menu, system menu, back (top to bottom)");
        check(std::fabs(cy - 540) < 2 && std::fabs((hy + ry) / 2 - 540) < 2, "the right column around mid height");
        for (size_t k = 0; k < r.last.icons; k++) {
            const float rr = r.last.icon[k].r * 1080;
            const float cx = r.last.icon[k].x * 2340;
            if (cx - rr < 0 || (cx + rr > 210 && cx - rr < 2340 - 210) || cx + rr > 2340) check(false, "a button leaves its bar");
        }

        before = touches();
        r = tap(gx, gy);
        check(r.y >= 1 && r.y <= 9 && r.b == 0 && touches() == before, "system menu: Y (about 120 ms), no touch for the game");
        r = tap(mx, my);
        check(r.up >= 1 && r.up <= 9 && r.y == 0 && touches() == before, "mini menu: Up (about 120 ms), no touch");
        r = tap(hx, hy);
        check(r.x >= 1 && r.x <= 9 && r.y == 0 && r.b == 0 && touches() == before, "dialogue log: X (about 120 ms), no touch");
        r = tap(ax, ay);
        check(r.l >= 1 && r.l <= 9 && r.x == 0 && r.zr == 0 && touches() == before, "auto: L (about 120 ms), no touch");
        g_bar = true;
        r = tap(bx, by);
        check(r.b >= 1 && r.y == 0 && touches() == before, "back with the help bar on screen: B");
        g_bar = false;
        r = tap(bx, by);
        check(r.y >= 1 && r.b == 0, "back without the help bar (text, system menu): Y");
        g_tagged = false;
        r = tap(bx, by);
        check(r.b >= 1 && r.y == 0, "back when the HUD does not tag the help bar: B");
        g_tagged = true;

        test_finger_down(1, fx, fy);
        r = wait(600);
        test_finger_move(1, fx - 400, fy + 300);  // slides off the button: still held
        r = wait(300, r);
        check(r.zr == r.frames && r.zl == 0, "fast forward: ZR every frame while the finger is down, also off the button");
        check(r.last.icons == 9, "the menu stays open");
        before = touches();
        test_finger_down(2, 1170, 540);  // a second finger on the game
        Run g = wait(70);
        test_finger_up(2);
        g = wait(300, g);
        check(touches() == before + 1 && g.zr == g.frames, "a finger on the game while ZR is held: the game's touch, ZR still");
        check(g.x == 0, "and no two-finger gesture (X)");
        test_finger_up(1);
        r = wait(200);
        check(r.zr == 0, "fast forward released: no ZR");
        r = tap(rx, ry, 400);
        check(r.zl >= 20 && r.zr == 0, "rewind: ZL while held");
        check(touches() == before + 1, "none of those were the game's touches");

        r = tap(tx, ty);
        check(r.last.icons == 1 && r.last.icon[0].icon == kLines, "a tap on the cross closes it");
        before = touches();
        tap(gx, gy);
        check(touches() == before + 1, "closed: where the system menu was is the game's touch");

        test_key(5, kSrcGamepad, 96, 0);  // a controller's button (AKEYCODE_BUTTON_A)
        r = wait(50);
        test_key(5, kSrcGamepad, 96, 1);
        r = wait(50, r);
        check(r.last.icons == 0, "after a controller: nothing drawn");
        before = touches();
        r = tap(tx, ty);
        check(touches() == before + 1, "a touch on the hidden button is the game's");
        check(r.last.icons == 1, "and the button comes back");
        return fails ? 1 : 0;
    }
    if (sc == "shot") {  // the screenshot button: hide, ask once for the picture, wait, show again
        check(find(f, kLines, tx, ty), "closed: the button");
        Run r = tap(tx, ty);
        float cx = 0, cy = 0, gx = 0, gy = 0;
        check(find(r.last, kCamera, cx, cy) && find(r.last, kGear, gx, gy), "open: the camera button is there");
        int before = touches();
        test_finger_down(1, cx, cy);
        r = {};
        int hidden = 0, first = -1;
        for (int i = 0; i < 40; i++) {
            Frame fr = frame();
            r.frames++;
            if (plat::g_shots && first < 0) first = i;
            hidden += fr.icons == 0;
            r.y += !!(fr.buttons & plat::kY), r.b += !!(fr.buttons & plat::kB), r.x += !!(fr.buttons & plat::kX),
                r.l += !!(fr.buttons & plat::kL), r.zr += !!(fr.buttons & plat::kZR), r.zl += !!(fr.buttons & plat::kZL);
            if (i == 2) test_finger_up(1);
        }
        check(plat::g_shots == 1, "one screenshot is asked for");
        check(first >= 4 && first <= 14, "not before the buttons were hidden for a few frames");
        check(std::fabs(plat::g_shot_rect[0] - 210.0f / 2340) < 0.002f && std::fabs(plat::g_shot_rect[1]) < 0.002f &&
                  std::fabs(plat::g_shot_rect[2] - 1920.0f / 2340) < 0.002f && std::fabs(plat::g_shot_rect[3] - 1) < 0.002f,
              "it asks for the picture only (the bars left out)");
        check(hidden >= 20 && hidden < 40, "nothing is drawn while it is taken, and the buttons come back");
        check(r.y == 0 && r.b == 0 && r.x == 0 && r.l == 0 && r.zr == 0 && r.zl == 0 && touches() == before,
              "no pad button and no touch for the game from that tap");
        r = wait(100);
        check(r.last.icons == 1 && r.last.icon[0].icon == kLines, "afterwards: the closed menu, only its button");
        // a tap while the buttons are hidden is the game's
        r = tap(tx, ty);
        check(r.last.icons == 9 && plat::g_shots == 1, "the button works again: the menu opens, no new screenshot");
        return fails ? 1 : 0;
    }
    if (sc == "narrow") {  // a 16:9 phone: no bars
        check(find(f, kLines, tx, ty) && tx > 50 && tx < 120 && ty < 0.15f * 1080, "16:9: the button at the top left edge");
        Run r = tap(tx, ty);
        check(r.last.icons == 9, "16:9: the menu opens");
        check(find(r.last, kForward, x, y) && x > 1920 - 120 && x < 1920, "16:9: fast forward at the right edge");
        return fails ? 1 : 0;
    }
    if (sc == "back") {
        const int before = touches();
        g_bar = true;
        test_key(-1, kSrcVirtual, kBackKey, 0), test_key(-1, kSrcVirtual, kBackKey, 1);  // the gesture: down and up at once
        Run r = wait(300);
        check(r.b >= 5 && r.y == 0, "system Back with the help bar: B for at least 100 ms");
        g_bar = false;
        test_key(-1, kSrcVirtual, kBackKey, 0), test_key(-1, kSrcVirtual, kBackKey, 1);
        r = wait(300);
        check(r.y >= 5 && r.b == 0, "system Back without the help bar: Y for at least 100 ms");
        test_key(-1, kSrcVirtual, kBackKey, 0);
        r = wait(500);
        test_key(-1, kSrcVirtual, kBackKey, 1);
        r = wait(200, r);
        check(r.y >= 29 && r.y <= 31, "a Back held 500 ms: Y for as long");
        test_key(5, kSrcGamepad, kBackKey, 0);
        r = wait(100);
        test_key(5, kSrcGamepad, kBackKey, 1);
        r = wait(100, r);
        check(r.b >= 5 && r.y == 0, "Back from a controller: B, as before");
        check(touches() == before && r.last.icons == 0, "no touches; the controller hides the menu");
        return fails ? 1 : 0;
    }
    if (sc == "back_plain") {  // NX_BACK_SMART=0
        test_key(-1, kSrcVirtual, kBackKey, 0), test_key(-1, kSrcVirtual, kBackKey, 1);
        Run r = wait(300);
        check(r.b >= 5 && r.y == 0, "NX_BACK_SMART=0: system Back = B, also without the help bar");
        return fails ? 1 : 0;
    }
    if (sc == "big") {  // NX_TOUCH_MENU_SIZE=160, NX_TOUCH_MENU_MIRROR=1
        float mx0 = 0, my0 = 0;
        check(find(f, kLines, mx0, my0) && mx0 > 2340 - 210, "mirrored: the button in the right bar");
        Run r = tap(mx0, my0);
        check(r.last.icons == 9, "mirrored: the button on the right side");
        bool inside = true;
        for (size_t k = 0; k < r.last.icons; k++)
            inside = inside && r.last.icon[k].y - r.last.icon[k].r >= 0 && r.last.icon[k].y + r.last.icon[k].r <= 1;
        check(inside, "size 160 %: every button on screen");
        check(find(r.last, kForward, x, y) && x < 1170, "mirrored: fast forward on the left");
        return fails ? 1 : 0;
    }
    return 3;
}
'''


def run_in_wsl():
    """Windows: the harness needs a POSIX host (on Windows _WIN32 would pick the PC branches of hle_hid_tsuki.cpp, not
    the Android ones). Runs this same file in WSL when it is there; otherwise it skips."""
    wsl = shutil.which("wsl")
    if not wsl:
        print("skip: this test needs Linux, WSL or MSYS2 (on Windows the PC code would be built, not the Android one)")
        return 0
    path = str(Path(__file__).resolve())
    drive, rest = os.path.splitdrive(path)
    linux = "/mnt/" + drive.rstrip(":").lower() + rest.replace("\\", "/")
    print(f"running in WSL: {linux}")
    r = subprocess.run([wsl, "-e", "python3", linux])
    if r.returncode not in (0, 1):
        print("skip: WSL could not run it (does it have python3 and g++? sudo apt install python3 g++)")
        return 0
    return r.returncode


def main():
    if os.name == "nt":
        return run_in_wsl()
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        print("skip: no g++/clang++")
        return 0
    for f in (SRC / "platform_android_input.cpp", GAME / "hle_hid_tsuki.cpp", GAME / "touch_menu_tsuki.cpp"):
        if not f.exists() or "AP_TOUCH_MENU" not in f.read_text(encoding="utf-8"):
            print(f"FAIL: apply_touch_menu.py is not applied to {f} (or the file is missing)")
            return 1
    fails = 0
    with tempfile.TemporaryDirectory() as t:
        work = Path(t)
        write_tree(work / "stubs", STUBS)
        write_tree(work / "posix", POSIX_FALLBACK)
        (work / "platform_tu.cpp").write_text(PLATFORM_TU)
        (work / "game_tu.cpp").write_text(GAME_TU)
        exe = work / "touch_menu_test"
        base = [cxx, "-std=c++20", "-O1", "-Wall", "-D__ANDROID__", "-DNX_HUD_GLYPHS", f"-I{work / 'stubs'}",
                f"-I{FW / 'runtime' / 'include'}", f"-I{SRC}", f"-I{GAME}", "-idirafter", str(work / "posix")]
        r = subprocess.run(base + [str(work / "platform_tu.cpp"), str(GAME / "touch_menu_tsuki.cpp"),
                                   str(work / "game_tu.cpp"), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode != 0:
            if "clock_gettime" in r.stderr or "CLOCK_MONOTONIC" in r.stderr:
                print("skip: this host has no clock_gettime (run it on Linux, WSL or MSYS2)")
                return 0
            print(r.stderr[-6000:])
            print("FAIL: the harness does not compile")
            return 1
        warn = [l for l in r.stderr.splitlines() if "warning" in l and ("touch_menu_tsuki" in l or "hle_hid_tsuki" in l)]
        for w in warn:
            print("warning: " + w)
        clean = ("NX_TOUCH_MENU", "NX_TOUCH_MENU_SIZE", "NX_TOUCH_MENU_MIRROR", "NX_BACK_SMART", "NX_TOUCH_GESTURES",
                 "NX_INPUT_TRACE", "TEST_LOG")
        for sc, env in [("wide", {}), ("narrow", {}), ("shot", {}), ("back", {}), ("back_plain", {"NX_BACK_SMART": "0"}),
                        ("big", {"NX_TOUCH_MENU_SIZE": "160", "NX_TOUCH_MENU_MIRROR": "1"}),
                        ("off", {"NX_TOUCH_MENU": "0"})]:
            e = {k: v for k, v in os.environ.items() if k not in clean}
            e.update(env)
            args = [str(exe), sc]
            if sc == "narrow":
                e["TEST_NARROW"] = "1"
            p = subprocess.run(args, capture_output=True, text=True, env=e)
            out = p.stdout.rstrip()
            print(f"[{sc}{' ' + str(env) if env else ''}]")
            if out:
                print("  " + out.replace("\n", "\n  "))
            if p.returncode != 0:
                fails += max(1, out.count("FAIL"))
                if p.returncode not in (0, 1):
                    print(f"  FAIL: exit {p.returncode} {p.stderr[-800:]}")
    print("all passed" if not fails else f"{fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
