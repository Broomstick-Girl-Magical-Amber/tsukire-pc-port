// touch_menu_tsuki.cpp - a touch menu over the picture on Android (AP_TOUCH_MENU, apply_touch_menu.py).
//
// A round button with three lines sits at the top left of the screen. A tap opens the menu (the button shows a cross,
// a second tap closes it):
//   left column (from the top): [the button], mini menu at the top (Up), system menu (Y), back (B in a submenu, Y
//                               elsewhere, as the system Back: hle_hid_tsuki.cpp)
//   right column (from the top, around mid height): dialogue log (X), auto mode on / off (L), screenshot, fast
//                               forward while held (ZR), rewind while held (ZL)
// With bars at the sides of the picture (a phone wider than 16:9) the columns go in the middle of each bar; without them,
// at the edge of the screen, over the picture. The game's own touch screen keeps working: only a finger that goes down
// on a drawn button is the menu's (platform_android_input.cpp, plat::touch_claim); every other finger is the game's.
// The buttons hide while a controller is in use and come back with the next touch (a touch on a hidden button is the
// game's).
//
// The screenshot button: the buttons hide for a few frames, plat::screenshot (platform_android.cpp: the Java class
// Screenshot copies the window with PixelCopy, cuts the picture out of it, saves a PNG in Pictures/Tsukihime and shows
// a toast) is asked for the picture's rectangle, and the buttons come back a moment later.
//
// config.txt: NX_TOUCH_MENU=0 (off: nothing drawn, every finger is the game's), NX_TOUCH_MENU_SIZE=50..160 (percent),
// NX_TOUCH_MENU_OPACITY=10..100 (percent), NX_TOUCH_MENU_MIRROR=1 (the columns swap sides), NX_TOUCH_MENU_Y=0..40
// (height of the three-line button, percent of the screen from the top; default 0: as high as it fits; the left column
// hangs from it). NX_INPUT_TRACE=1 logs each press.
#if defined(__ANDROID__)

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <mutex>
#include <vector>

#include <nx/runtime.h>

#include "platform.h"
#include "touch_menu_tsuki.h"

namespace nx::tsuki::touch_menu {
namespace {

enum Action { kToggle, kMenu, kMini, kBack, kHistory, kAuto, kShot, kForward, kRewind, kActions };
// The icons of the present shader (nvn_present.cpp, AP_TOUCH_MENU)
enum Icon : uint32_t {
    kIconLines = 1, kIconCross, kIconGear, kIconBack, kIconTopBar, kIconForward, kIconRewind, kIconClock, kIconPlay,
    kIconCamera
};
const char* const kNames[kActions] = {"menu tactil", "menu de sistema", "mini menu", "atras", "historial", "auto",
                                      "captura", "avanzar", "retroceder"};
constexpr uint64_t kShotHideNs = 150000000;  // buttons hidden at least this long (and kShotHideFrames frames) before
constexpr int kShotHideFrames = 4;           // the picture is copied: the compositor must show a frame without them
constexpr uint64_t kShotWaitNs = 450000000;  // and kept hidden this long after the request (PixelCopy is asynchronous)

struct Button {
    Action act;
    float x, y, r;  // centre in uv across the screen; radius as a fraction of its height
};

int env_int(const char* name, int fallback, int lo, int hi) {
    const char* e = std::getenv(name);
    return std::clamp(e && *e ? std::atoi(e) : fallback, lo, hi);
}
bool env_on(const char* name, bool fallback) {
    const char* e = std::getenv(name);
    return e && *e ? e[0] != '0' : fallback;
}
bool trace_on() {
    static const bool on = env_on("NX_INPUT_TRACE", false);
    return on;
}

// aspect: the screen's width / height; bar: the width of the bar at the left of the picture (uv, 0 without bars).
size_t layout(float aspect, float bar, Button* out) {
    static const float scale = float(env_int("NX_TOUCH_MENU_SIZE", 100, 50, 160)) / 100.0f;
    static const bool mirror = env_on("NX_TOUCH_MENU_MIRROR", false);
    static const float want_y = float(env_int("NX_TOUCH_MENU_Y", 0, 0, 40)) / 100.0f;
    const float r = 0.056f * scale, big = 0.064f * scale, small = 0.050f * scale, margin = 0.018f;
    aspect = std::max(aspect, 0.1f);
    const float bar_h = std::max(bar, 0.0f) * aspect;  // the bar's width in screen heights
    const float col = bar_h >= 2 * big + 2 * margin ? bar_h * 0.5f : big + margin;  // from the screen's edge, in heights
    float lx = col / aspect, rx = 1 - lx;
    if (mirror) std::swap(lx, rx);
    const float step = 2 * big + 0.03f;
    // the button at the top, the left column hanging from it (all of it on screen); the right column at mid height
    const float y = std::min(std::max(want_y, margin + big), 1 - margin - r - 3 * step);
    size_t n = 0;
    out[n++] = {kToggle, lx, y, small};
    out[n++] = {kMini, lx, y + step, r};
    out[n++] = {kMenu, lx, y + 2 * step, r};
    out[n++] = {kBack, lx, y + 3 * step, r};
    const float rstep = std::min(step, (0.5f - margin - big) / 2);  // five buttons in the right column: all on screen
    out[n++] = {kHistory, rx, 0.5f - 2 * rstep, r};
    out[n++] = {kAuto, rx, 0.5f - rstep, r};
    out[n++] = {kShot, rx, 0.5f, r};
    out[n++] = {kForward, rx, 0.5f + rstep, big};
    out[n++] = {kRewind, rx, 0.5f + 2 * rstep, big};
    return n;
}

bool enabled();

std::mutex g_m;
bool g_open = false;
bool g_shown = false;  // drawn in the last frame: only what is drawn can be pressed
struct Finger {
    int32_t id;
    Action act;
};
std::vector<Finger> g_fingers;
uint32_t g_taps[kActions] = {};
uint64_t g_lit_until[kActions] = {};
// The screenshot in progress: 0 none, 1 the buttons are hiding, 2 asked for, the buttons still hidden
int g_shot = 0;
uint64_t g_shot_t0 = 0;
int g_shot_frames = 0;

bool down_on(Action a) {
    for (const Finger& f : g_fingers)
        if (f.act == a) return true;
    return false;
}

// plat::touch_claim (input thread, with the platform's input lock held: nothing here takes that lock)
bool claim(plat::TouchPhase phase, int32_t id, float x, float y, float w, float h) {
    std::lock_guard lk(g_m);
    if (phase == plat::TouchPhase::kDown) {
        if (!g_shown || !enabled() || w < 1 || h < 1) return false;
        const plat::PictureRect pr = plat::picture_rect(uint32_t(w), uint32_t(h));
        Button b[kActions];
        const size_t n = layout(w / h, pr.w ? float(pr.x) / w : 0.0f, b);
        const Button* hit = nullptr;
        float best = 1e9f;
        for (size_t k = 0; k < n; k++) {
            if (!g_open && b[k].act != kToggle) continue;
            const float d = std::hypot((x / w - b[k].x) * (w / h), y / h - b[k].y) / b[k].r;
            if (d < 1.3f && d < best) hit = &b[k], best = d;  // a little past the drawn edge still counts
        }
        if (!hit) return false;
        const Action a = hit->act;
        g_fingers.push_back({id, a});
        g_taps[a]++;
        g_lit_until[a] = plat::monotonic_ns() + 160000000;
        if (a == kToggle) g_open = !g_open;
        if (a == kShot) g_shot = 1, g_shot_t0 = plat::monotonic_ns(), g_shot_frames = 0, g_open = false;
        if (trace_on())
            log("touch menu: %s%s", kNames[a], a == kToggle ? (g_open ? " (abierto)" : " (cerrado)") : "");
        return true;
    }
    if (phase == plat::TouchPhase::kUp || phase == plat::TouchPhase::kCancel)
        g_fingers.erase(std::remove_if(g_fingers.begin(), g_fingers.end(), [&](const Finger& f) { return f.id == id; }),
                        g_fingers.end());
    return true;  // a move or an up of a finger it claimed: still its own
}

// plat::overlay_icons (render thread)
size_t overlay(plat::OverlayIcon* out, size_t max, const float picture[4], float aspect) {
    static const float opacity = float(env_int("NX_TOUCH_MENU_OPACITY", 100, 10, 100)) / 100.0f;
    if (!enabled()) return 0;
    const bool shown = !plat::controller_in_use();  // before g_m: claim runs with the platform's lock held
    std::lock_guard lk(g_m);
    g_shown = shown && !g_shot;  // while a screenshot is taken nothing is drawn: nothing can be pressed
    if (!shown) return 0;
    static bool said = false;
    if (!said) {
        said = true;
        log("touch menu: on (NX_TOUCH_MENU=0 turns it off; size %d%%, opacity %d%%)",
            env_int("NX_TOUCH_MENU_SIZE", 100, 50, 160), int(opacity * 100 + 0.5f));
    }
    const uint64_t now = plat::monotonic_ns();
    if (g_shot == 1 && ++g_shot_frames >= kShotHideFrames && now - g_shot_t0 >= kShotHideNs) {
        // The picture, as a fraction of the window (upright uv): the whole screen when there are no bars.
        if (trace_on()) log("touch menu: captura de pantalla");
        plat::screenshot(picture ? picture[0] : 0.0f, picture ? picture[1] : 0.0f, picture ? picture[2] : 1.0f,
                         picture ? picture[3] : 1.0f);
        g_shot = 2, g_shot_t0 = now;
    } else if (g_shot == 2 && now - g_shot_t0 >= kShotWaitNs) {
        g_shot = 0;
        g_shown = shown;
    }
    if (g_shot) return 0;
    Button b[kActions];
    const size_t n = layout(aspect, picture ? picture[0] : 0.0f, b);
    static const uint32_t kIcons[kActions] = {kIconLines, kIconGear, kIconTopBar, kIconBack, kIconClock,
                                              kIconPlay,  kIconCamera, kIconForward, kIconRewind};
    size_t k = 0;
    for (size_t i = 0; i < n && k < max; i++) {
        const Action a = b[i].act;
        if (!g_open && a != kToggle) continue;
        const float lit = down_on(a) || now < g_lit_until[a] ? 1.0f : 0.0f;
        const float alpha = (a == kToggle && !g_open ? 0.5f : 0.8f) * opacity;
        const uint32_t icon = a == kToggle && g_open ? uint32_t(kIconCross) : kIcons[a];
        out[k++] = {b[i].x, b[i].y, b[i].r, alpha, icon, lit};
    }
    return k;
}

// config.txt becomes the environment after the static initializers run: NX_TOUCH_MENU is read at the first call.
bool enabled() {
    static const bool on = env_on("NX_TOUCH_MENU", true);
    return on;
}

// touch_claim and overlay_icons are null pointers the runtime defines: constant-initialized, so setting them here is
// safe whatever the order of the static initializers.
const bool g_set = [] {
    plat::touch_claim = claim;
    plat::overlay_icons = overlay;
    return true;
}();

}  // namespace

void read(State& s) {
    std::lock_guard lk(g_m);
    s.menu = g_taps[kMenu];
    s.back = g_taps[kBack];
    s.mini = g_taps[kMini];
    s.history = g_taps[kHistory];
    s.autoplay = g_taps[kAuto];
    s.forward = down_on(kForward);
    s.rewind = down_on(kRewind);
}

}  // namespace nx::tsuki::touch_menu

#endif  // __ANDROID__
