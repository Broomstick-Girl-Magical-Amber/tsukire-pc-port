// hle_hid_tsuki.cpp - nn::hid que Tsukihime importa y runtime/src/hle_hid.cpp no cubre (Wonder no las usa).
//
// Va en games/tsukihime/ (el CMake del framework compila games/<juego>/*.cpp).
// Sin esto, nn::hid::InitializeTouchScreen cae al codigo real del sdk, que habla por IPC con un servicio 'hid'
// que no existe, no recibe memoria compartida y lee un puntero nulo (crash en SharedMemoryAccessor::Activate).
//
// Lo que es software puro del sdk (constructores de las clases de vibracion, ControllerSupportArg::SetDefault,
// SixAxisSensorState::GetQuaternion) no se intercepta: se enlaza al sdk recompilado y corre tal cual.
// Solo se reemplazan las funciones que tocarian el servicio hid.
//
// Mouse (Windows, requiere apply_mouse.py y apply_aspect.py en el framework):
//   clic izquierdo = tocar la pantalla en ese punto; mantener y arrastrar = mantener el toque. El punto se convierte
//   con plat::picture_rect(), el mismo rectangulo en que el blit dibuja la imagen (con o sin franjas).
//   clic derecho / medio / rueda = botones del mando: input.ini [mouse] o NX_MOUSE_RIGHT / MIDDLE / WHEEL_UP /
//   WHEEL_DOWN (input_tsuki.cpp). Por defecto derecho = B, rueda = stick derecho arriba/abajo (listas y
//   flowchart, item por item), medio nada.
//   NX_MOUSE=0 lo apaga todo. NX_INPUT_TRACE=1 deja en el log las lecturas del tactil, cada toque y cada boton
//   del mando que cambia (para ver que hace el juego con cada uno).
#include <algorithm>
#include <atomic>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <mutex>
#include <string>

#include <nx/runtime.h>

#include "input_tsuki.h"
#include "hud_glyphs.h"  // AP_HUD_GLYPHS
#include "touch_menu_tsuki.h"  // AP_TOUCH_MENU
#include "platform.h"

#ifdef NX_TITLE_CLICK  // AP_TITLE_CLICK (apply_title_click.py): a click on the title logo (title_bg.cpp)
namespace tsuki_title {
bool logo_click(float u, float v);
}
#endif

namespace nx {
namespace {

std::atomic<int64_t> g_touch_sampling{0};

void ok(CPU& c) { c.x[0] = 0; }      // Result 0 / void
void no(CPU& c) { c.x[0] = 0; }      // bool false

// Reusa una HLE del framework por nombre (hle_hid.cpp), para no duplicar la lectura del mando.
void forward(CPU& c, const char* name) {
    HleFn fn = hle_lookup(name);
    if (!fn) fatal("hid: falta la HLE %s", name);
    fn(c);
}

bool env_on(const char* name, bool fallback) {
    const char* e = std::getenv(name);
    return e && *e ? e[0] != '0' : fallback;
}
bool mouse_on() {
    static const bool on = env_on("NX_MOUSE", true);
    return on;
}
bool trace_on() {
    static const bool on = env_on("NX_INPUT_TRACE", false);
    return on;
}

// ---- Npad -------------------------------------------------------------------------------------------------------
// NpadJoyLeftState / NpadJoyRightState tienen el mismo layout que NpadFullKeyState: se usa la misma lectura.
void GetNpadStateJoy(CPU& c) { forward(c, "_ZN2nn3hid12GetNpadStateEPNS0_16NpadFullKeyStateERKj"); }

void GetNpadJoyHoldType(CPU& c) { c.x[0] = 1; }  // NpadJoyHoldType_Horizontal (el valor por defecto del sistema)

// NpadControllerColor: {u32 main; u32 sub} (RGBA). Colores de un Pro Controller generico.
void put_color(uint64_t p) {
    if (!p) return;
    uint32_t col[2] = {0xFF2D2D2Du, 0xFFE6E6E6u};
    std::memcpy(reinterpret_cast<void*>(p), col, sizeof col);
}
void GetNpadControllerColor(CPU& c) {  // (NpadControllerColor*, const u32& id) -> Result
    put_color(c.x[0]);
    c.x[0] = 0;
}
void GetNpadControllerColorLR(CPU& c) {  // (NpadControllerColor* left, NpadControllerColor* right, const u32& id)
    put_color(c.x[0]);
    put_color(c.x[1]);
    c.x[0] = 0;
}

// ---- Mouse -> botones del mando (plat::pad_hook) ----------------------------------------------------------------
#if defined(_WIN32) || (defined(__linux__) && !defined(__ANDROID__))  // AP_LINUX_INPUT: native Linux too
constexpr uint64_t kMs = 1000000;

extern "C" bool nx_help_bar_visible();  // AP_MOUSE_BACK (nvn_draw.cpp)

// AP_MOUSE_BACK: the right button, when input.ini gives it exactly Y (the system menu), goes back (B) while the help bar is
// on screen (a submenu is open); in the text and in the system menu itself it stays Y. NX_MOUSE_BACK=0: always as set.
const tsuki::Target& mouse_back_target() {
    static const tsuki::Target t = [] { tsuki::Target x; tsuki::parse_target("B", x); return x; }();
    return t;
}

bool mouse_back_wanted(const tsuki::Target& right) {
    static const bool on = env_on("NX_MOUSE_BACK", true);
    static const tsuki::Target y = [] { tsuki::Target x; tsuki::parse_target("Y", x); return x; }();
    if (!on || !y.any() || right.bits != y.bits || right.lx != y.lx || right.ly != y.ly || right.rx != y.rx ||
        right.ry != y.ry || !nx_help_bar_visible())
        return false;
    if (trace_on()) log("hid: clic derecho -> B (barra de ayuda visible)");
    return true;
}

void mouse_pad(plat::PadState& p) {
    if (!mouse_on()) return;
    const tsuki::Target* side[3] = {nullptr, &tsuki::mouse_target(tsuki::kMouseRight),
                                    &tsuki::mouse_target(tsuki::kMouseMiddle)};
    const tsuki::Target& wheel_up = tsuki::mouse_target(tsuki::kWheelUp);
    const tsuki::Target& wheel_down = tsuki::mouse_target(tsuki::kWheelDown);
    static std::mutex m;
    std::lock_guard lk(m);
    plat::PointerState ptr;
    plat::read_pointer(ptr);
    const uint64_t now = plat::monotonic_ns();
    static bool init = false;
    static uint32_t seen[3];
    static uint64_t until[3];
    static int32_t wheel_used;
    static int pending = 0;  // muescas de rueda por convertir: > 0 arriba, < 0 abajo
    static uint64_t pulse_end = 0;
    static int pulse_dir = 0;
    if (!init) {
        init = true;
        for (int k = 0; k < 3; k++) seen[k] = ptr.downs[k], until[k] = 0;
        wheel_used = ptr.wheel;
    }
#ifdef NX_HUD_GLYPHS
    {   // AP_HUD_GLYPHS: un clic de cualquier boton (tambien el tactil) o la rueda es entrada del teclado (el mouse
        // muestra los iconos del teclado); moverlo no cuenta.
        static uint32_t hud_downs[3] = {ptr.downs[0], ptr.downs[1], ptr.downs[2]};
        static int32_t hud_wheel = ptr.wheel;
        if (ptr.downs[0] != hud_downs[0] || ptr.downs[1] != hud_downs[1] || ptr.downs[2] != hud_downs[2] ||
            ptr.wheel != hud_wheel)
            tsuki::hud::note_input(tsuki::hud::Device::kKeyboard);
        for (int k = 0; k < 3; k++) hud_downs[k] = ptr.downs[k];
        hud_wheel = ptr.wheel;
    }
#endif
    // Derecho y medio: apretados mientras se mantienen, y al menos 80 ms desde el clic (un clic mas corto que un
    // frame igual se ve).
    static bool back_held = false, back_now = false;  // AP_MOUSE_BACK
    for (int k = 1; k < 3; k++) {
        if (ptr.downs[k] != seen[k]) seen[k] = ptr.downs[k], until[k] = now + 80 * kMs;
        const bool down = (ptr.buttons >> k & 1) || now < until[k];
        if (k == 1) {  // AP_MOUSE_BACK: decided when the right button goes down, kept while it is down
            if (down && !back_held) back_now = mouse_back_wanted(*side[1]);
            back_held = down;
        }
        if (down) tsuki::press(p, k == 1 && back_now ? mouse_back_target() : *side[k]);
    }
    // Rueda: cada muesca (120) es una pulsacion de 60 ms seguida de 40 ms suelto; como mucho 5 en cola.
    while (ptr.wheel - wheel_used >= 120) wheel_used += 120, pending = std::min(pending + 1, 5);
    while (ptr.wheel - wheel_used <= -120) wheel_used -= 120, pending = std::max(pending - 1, -5);
    if (now >= pulse_end + 40 * kMs && pending != 0) {
        pulse_dir = pending > 0 ? 1 : -1;
        pending -= pulse_dir;
        pulse_end = now + 60 * kMs;
    }
    if (now < pulse_end) tsuki::press(p, pulse_dir > 0 ? wheel_up : wheel_down);
}
#endif

#if defined(__ANDROID__)
// AP_ANDROID_INPUT (apply_android_input.py): gestures -> buttons of the pad. A long press (next_touch_sample) = Y;
// two fingers swiped left = X. Each one a 120 ms press. The other two-finger gestures press nothing: the game already
// does those by touch (hiding the text, fast forward while held; rewind, auto and fast forward in its mini menu).
std::atomic<bool> g_long_press{false};
std::atomic<bool> g_double_tap{false};  // AP_ANDROID_DOUBLE_TAP: the second tap of a double tap = A (confirm)
bool gestures_on() {
    static const bool on = env_on("NX_TOUCH_GESTURES", true);
    return on;
}
void touch_pad(plat::PadState& p) {
    if (!mouse_on() || !gestures_on()) return;
    plat::TouchGestures g;
    plat::read_gestures(g);
    static std::mutex m;
    std::lock_guard lk(m);
    constexpr uint64_t kPress = 120000000;
    static bool init = false;
    static plat::TouchGestures seen;
    static uint64_t until[7] = {};  // long press, tap, swipe up, down, left, right, double tap (AP_ANDROID_DOUBLE_TAP)
    constexpr uint64_t kBits[7] = {plat::kY, 0, 0, 0, plat::kX, 0, plat::kA};
    if (!init) init = true, seen = g;
    const uint64_t now = plat::monotonic_ns();
    if (g_long_press.exchange(false, std::memory_order_relaxed)) until[0] = now + kPress;
    if (g_double_tap.exchange(false, std::memory_order_relaxed)) until[6] = now + kPress;  // AP_ANDROID_DOUBLE_TAP
    if (g.taps != seen.taps) until[1] = now + kPress;
    for (int d = 0; d < 4; d++)
        if (g.swipes[d] != seen.swipes[d]) until[2 + d] = now + kPress;
    seen = g;
    for (int k = 0; k < 7; k++)  // AP_ANDROID_DOUBLE_TAP: 7
        if (now < until[k]) p.buttons |= kBits[k];
}
#endif

#if defined(__ANDROID__)
// AP_TOUCH_MENU (apply_touch_menu.py): "back" (the system Back and the touch menu's back button) goes back the way the
// right mouse button does on PC (apply_mouse_back.py): B while the help bar is on screen (a submenu), Y elsewhere (the system
// menu: opens it in the text, closes it inside). Without the help bar's tag (NX_HUD_GLYPHS=off, a help_key the HUD does
// not know), with NX_MOUSE_BACK=0 (no scan) or with NX_BACK_SMART=0: always B. Decided when the press starts.
extern "C" bool nx_help_bar_visible();  // nvn_draw.cpp (apply_mouse_back.py)

uint64_t back_bits(const char* who) {
    static const bool smart = env_on("NX_BACK_SMART", true) && env_on("NX_MOUSE_BACK", true);
#ifdef NX_HUD_GLYPHS
    const bool tagged = tsuki::hud::help_bar_tagged();
#else
    const bool tagged = false;
#endif
    const bool b = !smart || !tagged || nx_help_bar_visible();
    if (trace_on())
        log("hid: %s -> %s", who, b ? (smart && tagged ? "B (barra de ayuda visible)" : "B") : "Y (sin barra de ayuda)");
    return b ? plat::kB : plat::kY;
}

constexpr uint64_t kBackPress = 100000000;  // at least 100 ms: a Back gesture goes down and up in the same instant

void back_pad(plat::PadState& p) {
    plat::SystemBack b;
    plat::read_system_back(b);
    static std::mutex m;
    std::lock_guard lk(m);
    static bool init = false;
    static uint32_t seen = 0;
    static uint64_t until = 0, bits = plat::kB;
    if (!init) init = true, seen = b.downs;
    const uint64_t now = plat::monotonic_ns();
    if (b.downs != seen) seen = b.downs, bits = back_bits("atras de Android"), until = now + kBackPress;
    if (b.held || now < until) p.buttons |= bits;
}

// The touch menu's buttons (touch_menu_tsuki.cpp): system menu = Y, back as above, mini menu = Up, dialogue log = X,
// auto mode = L (each a 120 ms press), rewind = ZL and fast forward = ZR while held.
void touch_menu_pad(plat::PadState& p) {
    tsuki::touch_menu::State s;
    tsuki::touch_menu::read(s);
    static std::mutex m;
    std::lock_guard lk(m);
    constexpr uint64_t kPress = 120000000;
    static bool init = false;
    static tsuki::touch_menu::State seen;
    static uint64_t until[5] = {}, back = plat::kB;
    if (!init) init = true, seen = s;
    const uint64_t now = plat::monotonic_ns();
    if (s.menu != seen.menu) until[0] = now + kPress;
    if (s.back != seen.back) until[1] = now + kPress, back = back_bits("atras del menu tactil");
    if (s.mini != seen.mini) until[2] = now + kPress;
    if (s.history != seen.history) until[3] = now + kPress;
    if (s.autoplay != seen.autoplay) until[4] = now + kPress;
    seen = s;
    if (now < until[0]) p.buttons |= plat::kY;
    if (now < until[1]) p.buttons |= back;
    if (now < until[2]) p.buttons |= plat::kUp;
    if (now < until[3]) p.buttons |= plat::kX;
    if (now < until[4]) p.buttons |= plat::kL;
    if (s.forward) p.buttons |= plat::kZR;
    if (s.rewind) p.buttons |= plat::kZL;
}
#endif

// Traza: cada boton del mando que cambia (teclado, mando y mouse juntos), para ver que hace el juego con cada uno.
void trace_pad(const plat::PadState& p) {
    static uint64_t last = 0;
    static std::mutex m;
    std::lock_guard lk(m);
    uint64_t now = p.buttons & 0xFFFF;  // botones y cruceta (sin las direcciones de stick que agrega hle_hid)
    if (now == last) return;
    log("hid: botones%s (stick %d,%d)", tsuki::describe_buttons(now ^ last, now).c_str(), p.lx, p.ly);
    last = now;
}

void tsuki_pad_hook(plat::PadState& p) {
#if defined(_WIN32)
    mouse_pad(p);
#endif
#if defined(__ANDROID__)
    touch_pad(p);  // AP_ANDROID_INPUT: the touch gestures
#endif
#if defined(__linux__) && !defined(__ANDROID__)
    mouse_pad(p);  // AP_LINUX_INPUT: right / middle buttons and wheel (input.ini [mouse]), as on Windows
#endif
#if defined(__ANDROID__)  // AP_TOUCH_MENU
    back_pad(p);        // the system Back
    touch_menu_pad(p);  // the touch menu's buttons
#endif
#if defined(__ANDROID__)
    tsuki::keyboard_pad(p);  // AP_ANDROID_KEYBOARD: the physical keyboard (input.ini)
#endif
    if (trace_on()) trace_pad(p);
}

const bool g_pad_hook_set = [] {
    plat::pad_hook = tsuki_pad_hook;
    return true;
}();

// ---- Pantalla tactil ----------------------------------------------------------------------------------------
// TouchScreenState<16> (0x290): {s64 samplingNumber; s32 count; u32 reserved; TouchState touches[16]}.
// TouchState (0x28): {s64 deltaTime; u32 attributes (bit 0 Start, bit 1 End); s32 fingerId; s32 x, y;
// s32 diameterX, diameterY; s32 rotationAngle; u32 reserved}. Coordenadas de la pantalla: 1280x720, arriba-izquierda.
constexpr uint64_t kStateSize = 0x290;
constexpr int32_t kTouchW = 1280, kTouchH = 720;
constexpr uint32_t kAttrStart = 1, kAttrEnd = 2;

struct TouchSample {
    int64_t sampling = 0, delta = 0;
    int32_t count = 0;
    uint32_t attr = 0;
    int32_t x = 0, y = 0;
};

#if defined(_WIN32) || defined(__ANDROID__)  // AP_ANDROID_INPUT: on Android a finger is the left button
// Ventana -> pantalla del juego: el rectangulo donde el framework presenta la imagen (plat::picture_rect,
// apply_aspect.py): con NX_FIXED_ASPECT la imagen con franjas, sin ella el area cliente entera (estirada).
struct ScreenPoint {
    bool inside;
    int32_t x, y;
};
ScreenPoint to_screen(const plat::PointerState& p) {
    if (!p.w || !p.h) return {false, 0, 0};
    const plat::PictureRect r = plat::picture_rect(p.w, p.h);
    if (!r.w || !r.h) return {false, 0, 0};
    double u = double(p.x - r.x) / r.w, v = double(p.y - r.y) / r.h;
#if defined(__ANDROID__)
    // AP_ANDROID_INPUT: a touch on the black bars counts too, moved to the nearest edge of the picture (the clamps
    // below). NX_TOUCH_BARS=0: ignored, as on PC.
    static const bool bars = env_on("NX_TOUCH_BARS", true);
#else
    constexpr bool bars = false;
#endif
    return {bars || (u >= 0 && u < 1 && v >= 0 && v < 1), std::clamp(int32_t(u * kTouchW), 0, kTouchW - 1),
            std::clamp(int32_t(v * kTouchH), 0, kTouchH - 1)};
}

// AP_TITLE_CLICK: true if title_bg.cpp took this click (the logo of the title menu): the game does not get it.
bool title_logo_click(const ScreenPoint& pt) {
#ifdef NX_TITLE_CLICK
    return tsuki_title::logo_click((pt.x + 0.5f) / kTouchW, (pt.y + 0.5f) / kTouchH);
#else
    (void)pt;
    return false;
#endif
}
#endif

#if defined(__linux__) && !defined(__ANDROID__)  // AP_LINUX_INPUT: the same as on Windows (picture only, no bars)
struct ScreenPoint {
    bool inside;
    int32_t x, y;
};
ScreenPoint to_screen(const plat::PointerState& p) {
    if (!p.w || !p.h) return {false, 0, 0};
    const plat::PictureRect r = plat::picture_rect(p.w, p.h);
    if (!r.w || !r.h) return {false, 0, 0};
    const double u = double(p.x - r.x) / r.w, v = double(p.y - r.y) / r.h;
    return {u >= 0 && u < 1 && v >= 0 && v < 1, std::clamp(int32_t(u * kTouchW), 0, kTouchW - 1),
            std::clamp(int32_t(v * kTouchH), 0, kTouchH - 1)};
}

// True if title_bg.cpp took this click (the logo of the title menu): the game does not get it.
bool title_logo_click(const ScreenPoint& pt) {
#ifdef NX_TITLE_CLICK
    return tsuki_title::logo_click((pt.x + 0.5f) / kTouchW, (pt.y + 0.5f) / kTouchH);
#else
    (void)pt;
    return false;
#endif
}
#endif

std::mutex g_touch_m;
std::deque<TouchSample> g_touch_history;  // la mas nueva primero, como las devuelve hid
bool g_touching = false;
uint32_t g_touch_seen_downs = 0;
bool g_touch_init = false;
uint64_t g_touch_last_ns = 0;
int32_t g_touch_x = 0, g_touch_y = 0;

// Un toque por clic izquierdo: Start en la primera muestra, sin atributos mientras se mantiene (siguiendo al mouse),
// End en la muestra en que se suelta (con el toque todavia presente) y despues ninguno. Un clic que empieza y
// termina entre dos lecturas igual da una muestra con Start y la siguiente con End.
TouchSample next_touch_sample() {
    TouchSample s;
    s.sampling = ++g_touch_sampling;
    const uint64_t now = plat::monotonic_ns();
    s.delta = g_touch_last_ns ? int64_t(now - g_touch_last_ns) : 0;
    g_touch_last_ns = now;
#if defined(_WIN32) || (defined(__linux__) && !defined(__ANDROID__))  // AP_LINUX_INPUT: native Linux too
    if (!mouse_on()) return s;
    plat::PointerState p;
    plat::read_pointer(p);
    if (!g_touch_init) g_touch_init = true, g_touch_seen_downs = p.downs[0];
    const ScreenPoint pt = to_screen(p);
    const bool held = p.buttons & 1, new_down = p.downs[0] != g_touch_seen_downs;
    if (!g_touching) {
        if (new_down) {
            g_touch_seen_downs = p.downs[0];
            if (pt.inside && title_logo_click(pt)) {  // AP_TITLE_CLICK: the title video changes instead
                if (trace_on()) log("hid: clic en el logo del titulo (%d,%d): no va al juego", pt.x, pt.y);
            } else if (pt.inside) {
                g_touching = true;
                g_touch_x = pt.x, g_touch_y = pt.y;
                s.count = 1, s.attr = kAttrStart;
                if (trace_on()) log("hid: toque en %d,%d (ventana %d,%d de %ux%u)", pt.x, pt.y, p.x, p.y, p.w, p.h);
            } else if (trace_on()) {
                log("hid: clic fuera de la imagen (ventana %d,%d de %ux%u), ignorado", p.x, p.y, p.w, p.h);
            }
        }
    } else if (held && !new_down) {
        g_touch_x = pt.x, g_touch_y = pt.y;  // arrastre: sigue al mouse, limitado a la pantalla
        s.count = 1;
    } else {
        // Se solto (o se solto y se volvio a apretar entre dos lecturas: este termina, la proxima empieza otro).
        g_touching = false;
        s.count = 1, s.attr = kAttrEnd;
        if (trace_on()) log("hid: fin del toque en %d,%d", g_touch_x, g_touch_y);
    }
    s.x = g_touch_x, s.y = g_touch_y;
#elif defined(__ANDROID__)
    // AP_ANDROID_INPUT (apply_android_input.py): a finger. Held back until it is clear what it is: lifted (a tap, the
    // game gets it then, pressed as long as the finger was), moved (a drag, the game gets it from where it went down) or kept still for
    // NX_LONG_PRESS_MS (a long press: the title logo changes the video, anywhere else Y; the game never sees it).
    // A second finger makes it a gesture (platform_android_input.cpp; buttons in touch_pad): a touch already sent ends.
    if (!mouse_on()) return s;
    plat::PointerState p;
    plat::read_pointer(p);
    plat::TouchGestures gs;
    plat::read_gestures(gs);
    if (!g_touch_init) g_touch_init = true, g_touch_seen_downs = p.downs[0];
    const ScreenPoint pt = to_screen(p);
    const bool held = p.buttons & 1, new_down = p.downs[0] != g_touch_seen_downs;
    enum { kIdle, kPending, kTouching, kReplay, kGesture };
    static int state = kIdle;
    static int32_t sx = 0, sy = 0, wx = 0, wy = 0;  // where it went down: game screen, window pixels
    static uint64_t t0 = 0, replay_end = 0;  // kReplay: a tap given to the game as it was pressed, until replay_end
    // AP_ANDROID_DOUBLE_TAP: a finger that goes down within NX_DOUBLE_TAP_MS (300; 0 = off) of the end of the last
    // tap, and near it (5 % of the screen height), is the second tap of a double tap: lifted, it presses A (confirm)
    // and the game gets no touch. Moved it is a drag, kept still the long press, as any other finger.
    static uint64_t tap_end = 0;  // when the game got the End of the last tap (0: no tap to pair with)
    static int32_t tap_x = 0, tap_y = 0;
    static bool second = false;  // the finger in kPending is the second tap of a pair
    static const uint64_t double_ns = [] {
        const char* e = std::getenv("NX_DOUBLE_TAP_MS");
        return uint64_t(e && *e ? std::clamp(std::atoi(e), 0, 1000) : 300) * 1000000;
    }();
    static const bool gestures = env_on("NX_TOUCH_GESTURES", true);
    static const uint64_t long_ns = [] {
        const char* e = std::getenv("NX_LONG_PRESS_MS");
        return uint64_t(e && *e ? std::max(150, std::atoi(e)) : 500) * 1000000;
    }();
    auto start = [&] {
        state = kTouching;
        g_touching = true;
        g_touch_x = sx, g_touch_y = sy;
        s.count = 1, s.attr = kAttrStart;
        if (trace_on()) log("hid: toque en %d,%d", sx, sy);
    };
    if (gestures && gs.fingers >= 2 && (state == kPending || state == kTouching || state == kReplay)) {
        if (state == kTouching || state == kReplay) s.count = 1, s.attr = kAttrEnd;  // a touch already sent ends where it was
        g_touching = false;
        state = kGesture;
        if (trace_on()) log("hid: segundo dedo: gesto, no toque");
    } else if (state == kIdle) {
        if (new_down) {
            g_touch_seen_downs = p.downs[0];
            if (pt.inside) {
                sx = pt.x, sy = pt.y, wx = p.x, wy = p.y, t0 = plat::monotonic_ns();
                state = kPending;
                // AP_ANDROID_DOUBLE_TAP (v2 also logs: once that it is on, and with NX_INPUT_TRACE=1 how far in time
                // and place each finger is from the last tap, to see why a double tap was or was not taken)
                const uint64_t gap = tap_end ? t0 - tap_end : 0;
                const float dist = std::hypot(float(sx - tap_x), float(sy - tap_y));
                second = gestures && double_ns && tap_end && gap <= double_ns && dist <= 0.05f * kTouchH;
                static bool said = false;
                if (!said) {
                    said = true;
                    log("hid: doble toque = A: %s (NX_DOUBLE_TAP_MS %llu, hasta %.0f px)",
                        gestures && double_ns ? "activo" : "apagado", (unsigned long long)(double_ns / 1000000),
                        0.05f * kTouchH);
                }
                if (tap_end && trace_on())
                    log("hid: dedo en %d,%d a %llu ms y %.0f px del toque anterior: %s", sx, sy,
                        (unsigned long long)(gap / 1000000), dist, second ? "segundo toque (doble)" : "no es doble");
                tap_end = 0;
                if (!gestures) start();
            }
        }
    } else if (state == kPending) {
        const float moved = std::hypot(float(p.x - wx), float(p.y - wy)) / float(std::max(1u, p.h));
        if ((!held || new_down) && second) {
            // AP_ANDROID_DOUBLE_TAP: the second tap of a double tap: A (touch_pad), the game gets no touch. A finger
            // already down again (new_down) is seen in kIdle, as a new touch.
            second = false;
            state = kIdle;
            g_double_tap.store(true, std::memory_order_relaxed);
            if (trace_on()) log("hid: doble toque en %d,%d: A", sx, sy);
        } else if (!held || new_down) {
            // A tap: the game gets it as it was, pressed for as long as the finger was (at least 80 ms, at most
            // 300 ms): Start, held samples, then End. Start followed at once by End is seen (the button lights up)
            // but not acted upon.
            const uint64_t now = plat::monotonic_ns();
            replay_end = now + std::clamp<uint64_t>(now - t0, 80000000, 300000000);
            start();
            state = kReplay;
        } else if (moved > 0.03f) {
            start();  // a drag: followed from the next sample
        } else if (plat::monotonic_ns() - t0 >= long_ns) {
            state = kGesture;
            const ScreenPoint at{true, sx, sy};
            if (title_logo_click(at)) {
                if (trace_on()) log("hid: toque largo en el logo del titulo (%d,%d): cambia el video", sx, sy);
            } else {
                g_long_press.store(true, std::memory_order_relaxed);
                if (trace_on()) log("hid: toque largo en %d,%d: Y", sx, sy);
            }
        }
    } else if (state == kReplay) {
        if (plat::monotonic_ns() < replay_end) {
            s.count = 1;  // still pressed, where it went down
        } else {
            g_touching = false;
            state = kIdle;
            tap_end = plat::monotonic_ns(), tap_x = sx, tap_y = sy;  // AP_ANDROID_DOUBLE_TAP: a tap to pair with
            s.count = 1, s.attr = kAttrEnd;
            if (trace_on()) log("hid: fin del toque en %d,%d", g_touch_x, g_touch_y);
        }
    } else if (state == kTouching) {
        if (held && !new_down) {
            g_touch_x = pt.x, g_touch_y = pt.y;  // arrastre: sigue al dedo, limitado a la pantalla
            s.count = 1;
        } else {
            g_touching = false;
            state = kIdle;
            s.count = 1, s.attr = kAttrEnd;
            if (trace_on()) log("hid: fin del toque en %d,%d", g_touch_x, g_touch_y);
        }
    } else if (!held && gs.fingers == 0) {  // kGesture: over once every finger is up
        g_touch_seen_downs = p.downs[0];
        state = kIdle;
    }
    s.x = g_touch_x, s.y = g_touch_y;
#endif
    return s;
}

void write_touch_state(uint64_t at, const TouchSample& s) {
    auto* p = reinterpret_cast<uint8_t*>(at);
    std::memset(p, 0, kStateSize);
    std::memcpy(p, &s.sampling, 8);
    std::memcpy(p + 8, &s.count, 4);
    if (!s.count) return;
    uint8_t* t = p + 0x10;
    const int32_t finger = 0, diameter = 15, angle = 0;
    std::memcpy(t, &s.delta, 8);
    std::memcpy(t + 0x08, &s.attr, 4);
    std::memcpy(t + 0x0C, &finger, 4);
    std::memcpy(t + 0x10, &s.x, 4);
    std::memcpy(t + 0x14, &s.y, 4);
    std::memcpy(t + 0x18, &diameter, 4);
    std::memcpy(t + 0x1C, &diameter, 4);
    std::memcpy(t + 0x20, &angle, 4);
}

// GetTouchScreenStates<16>(TouchScreenState<16>* out, int count) -> int escritos, la mas nueva primero. Como el hid
// real, un historial: cada llamada agrega una muestra y devuelve hasta `count` de las ultimas 16, cada una con su
// samplingNumber, asi un juego que lee varias y se queda con las nuevas no pierde un Start ni un End.
void GetTouchScreenStates16(CPU& c) {
    uint64_t out = c.x[0];
    int n = int32_t(c.x[1]);
    if (trace_on()) {
        static std::atomic<uint64_t> calls{0};
        uint64_t k = ++calls;
        if (k <= 5 || k % 3000 == 0)
            log("hid: GetTouchScreenStates #%llu count %d (lr %s)", (unsigned long long)k, n, describe(c.x[30]).c_str());
    }
    if (!out || n <= 0) {
        c.x[0] = 0;
        return;
    }
    std::lock_guard lk(g_touch_m);
    g_touch_history.push_front(next_touch_sample());
    if (g_touch_history.size() > 16) g_touch_history.pop_back();
    int written = std::min<int>(n, int(g_touch_history.size()));
    for (int k = 0; k < written; k++) write_touch_state(out + kStateSize * uint64_t(k), g_touch_history[k]);
    c.x[0] = uint64_t(written);
}

// ---- Sensores de movimiento -----------------------------------------------------------------------------------
// SixAxisSensorState (0x60): deltaTime, samplingNumber, acceleration[3], angularVelocity[3], angle[3],
// direction[3][3] (en +0x34), attributes. En reposo: todo 0 salvo direction = identidad (cuaterniones validos).
void GetSixAxisSensorState(CPU& c) {  // (SixAxisSensorState*, const SixAxisSensorHandle&)
    auto* p = reinterpret_cast<uint8_t*>(c.x[0]);
    if (!p) return;
    std::memset(p, 0, 0x60);
    const float ident[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    std::memcpy(p + 0x34, ident, sizeof ident);
}

// ---- Vibracion (se descarta, igual que en hle_hid.cpp) ------------------------------------------------------
// VibrationValue: {f32 amplitudeLow, frequencyLow, amplitudeHigh, frequencyHigh}; en reposo 0 / 160 Hz / 0 / 320 Hz.
void GetActualVibrationValue(CPU& c) {  // (VibrationValue*, const VibrationDeviceHandle&)
    if (c.x[0]) {
        const float v[4] = {0.0f, 160.0f, 0.0f, 320.0f};
        std::memcpy(reinterpret_cast<void*>(c.x[0]), v, sizeof v);
    }
    c.x[0] = 0;
}

}  // namespace

NX_HLE("_ZN2nn3hid12GetNpadStateEPNS0_16NpadJoyLeftStateERKj", GetNpadStateJoy);
NX_HLE("_ZN2nn3hid12GetNpadStateEPNS0_17NpadJoyRightStateERKj", GetNpadStateJoy);
NX_HLE("_ZN2nn3hid18GetNpadJoyHoldTypeEv", GetNpadJoyHoldType);
NX_HLE("_ZN2nn3hid22GetNpadControllerColorEPNS0_19NpadControllerColorERKj", GetNpadControllerColor);
NX_HLE("_ZN2nn3hid22GetNpadControllerColorEPNS0_19NpadControllerColorES2_RKj", GetNpadControllerColorLR);

NX_HLE("_ZN2nn3hid21InitializeTouchScreenEv", ok);
NX_HLE("_ZN2nn3hid20GetTouchScreenStatesILm16EEEiPNS0_16TouchScreenStateIXT_EEEi", GetTouchScreenStates16);

NX_HLE("_ZN2nn3hid21GetSixAxisSensorStateEPNS0_18SixAxisSensorStateERKNS0_19SixAxisSensorHandleE", GetSixAxisSensorState);
NX_HLE("_ZN2nn3hid17StopSixAxisSensorERKNS0_19SixAxisSensorHandleE", ok);
NX_HLE("_ZN2nn3hid25EnableSixAxisSensorFusionERKNS0_19SixAxisSensorHandleEb", ok);
NX_HLE("_ZN2nn3hid25SetGyroscopeZeroDriftModeERKNS0_19SixAxisSensorHandleERKNS0_22GyroscopeZeroDriftModeE", ok);
NX_HLE("_ZN2nn3hid34ResetSixAxisSensorFusionParametersERKNS0_19SixAxisSensorHandleE", ok);
NX_HLE("_ZN2nn3hid41IsFirmwareUpdateAvailableForSixAxisSensorERKNS0_19SixAxisSensorHandleE", no);

// Vibracion: lo que llegaria al hardware se descarta; las clases (Player, Mixer, Writer...) corren del sdk.
NX_HLE("_ZN2nn3hid13VibrationNode6UpdateEv", ok);
NX_HLE("_ZN2nn3hid15VibrationTarget24SetVibrationDeviceHandleERKNS0_21VibrationDeviceHandleE", ok);
NX_HLE("_ZN2nn3hid23GetActualVibrationValueEPNS0_14VibrationValueERKNS0_21VibrationDeviceHandleE", GetActualVibrationValue);

}  // namespace nx