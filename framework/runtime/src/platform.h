// What the runtime needs from the host OS. platform_win.cpp and platform_android.cpp implement it.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <string>

namespace nx::plat {

// ---- memory: fixed-address reservations (guest pointers are host pointers) ----
bool reserve(uint64_t addr, uint64_t size);  // exactly at addr, no access
bool commit(uint64_t addr, uint64_t size);   // read/write
void decommit(uint64_t addr, uint64_t size);

// ---- threads and time ----
using ThreadFn = void (*)(void*);
void start_thread(ThreadFn fn, void* arg, size_t stack_size);
[[noreturn]] void exit_thread();
[[noreturn]] void exit_process(int code);
void sleep_ns(int64_t ns);
void yield();
void set_thread_name(const char* name);
int64_t current_thread_id();  // the host OS thread id
// Samples the given threads (thread CPU time, 1 kHz) for `seconds`: host pc, a few host frames and the guest lr
// (read through guest_lr[k], the thread's x30). Writes one line per sample to `path`:
//   <tid> <guest lr> <module>:<offset> [<module>:<offset> ...]   (host pc first, then callers)
// False where not implemented.
bool profile(const int64_t* tids, const uint64_t* const* guest_lr, size_t count, int seconds, const std::string& path);  // the host thread's name (debuggers, profilers, top)
uint64_t monotonic_ns();

// ---- files ----
FILE* fopen_utf8(const std::string& path, const char* mode);
int64_t ftell64(FILE* f);
int fseek64(FILE* f, int64_t off, int origin);
// Positional read, safe with other threads reading the same FILE (no shared file position). Bytes read.
uint64_t read_at(FILE* f, int64_t off, void* buf, uint64_t size);
bool make_dirs(const std::string& path);

// ---- output ----
void log_line(const char* line);  // stderr / logcat
std::string data_root();
std::string setting(const std::string& key);  // a player setting: config.txt (Android), NX_<KEY> (PC); "" if unset          // where private/ lives ("private" on PC, the app's external files dir on Android)

// ---- display, input, audio ----
void* create_window();       // native window handle for the Vulkan surface (HWND / ANativeWindow*), kept alive
void release_window(void* w);  // done with a handle from create_window
uint64_t window_generation();  // changes when the OS replaced the window (Android: app back from the background)
bool window_minimized();     // no surface to draw to (minimized / app in background)
void window_size(uint32_t& w, uint32_t& h);  // client size in pixels
void screen_size(uint32_t& w, uint32_t& h);  // the display's own size, landscape (Android; the window on PC)
// AP_ASPECT (apply_aspect.py, nvn_vk.cpp): where the presented picture sits in a client area of cw x ch pixels,
// the same rectangle the blit (or the present pass) draws it into. NX_FIXED_ASPECT (games/<juego>/game.cmake): the
// picture keeps its aspect, centred with black bars; without it the blit stretches it over the whole client area.
struct PictureRect {
    int32_t x = 0, y = 0;
    uint32_t w = 0, h = 0;
};
PictureRect picture_rect(uint32_t cw, uint32_t ch);
// The render scale to use when the player sets none: 1 on fast GPUs, less on slower ones (Android).
float default_render_scale();

// NpadButton bits (Nintendo layout: A is the right face button, B the bottom one).
enum : uint64_t {
    kA = 1ull << 0, kB = 1ull << 1, kX = 1ull << 2, kY = 1ull << 3, kStickL = 1ull << 4, kStickR = 1ull << 5,
    kL = 1ull << 6, kR = 1ull << 7, kZL = 1ull << 8, kZR = 1ull << 9, kPlus = 1ull << 10, kMinus = 1ull << 11,
    kLeft = 1ull << 12, kUp = 1ull << 13, kRight = 1ull << 14, kDown = 1ull << 15,
    kStickLLeft = 1ull << 16, kStickLUp = 1ull << 17, kStickLRight = 1ull << 18, kStickLDown = 1ull << 19,
    kStickRLeft = 1ull << 20, kStickRUp = 1ull << 21, kStickRRight = 1ull << 22, kStickRDown = 1ull << 23,
};
constexpr int32_t kStickMax = 0x7FFF;

struct PadState {
    uint64_t buttons = 0;  // NpadButton bits
    int32_t lx = 0, ly = 0, rx = 0, ry = 0;
};
void read_pad(PadState& p);  // player 1
// Touch controls to draw over the picture (touch_layout.cpp, platform_android_input.cpp): circles at x, y (0..1
// across the landscape screen), radius r (a fraction of its height), opacity alpha. 0 where nothing is drawn.
struct OverlayShape {
    float x, y, r, alpha;
};
size_t touch_overlay(OverlayShape* out, size_t max);
// Performance hints (perf_hint.cpp; Android ADPF, nothing elsewhere): the calling thread takes part in making frames;
// a frame's work took `ns`.
void perf_hint_thread();
void perf_hint_frame(int64_t ns);
void gpu_turbo();  // NX_GPU_TURBO=1: the Adreno GPU at its highest clock (perf_hint.cpp; Android)
// Frame threads and present intervals (frame_stats.cpp): the cores they run on, their CPU time, NX_AFFINITY.
// role 0: the thread that replays and presents (frame_presented ticks it); 1: the game's main thread.
void frame_thread_tick(int role);
void frame_presented();  // after each present to the display
// Linux: asks power-profiles-daemon for its performance profile for as long as this process lives (frame_stats.cpp).
void request_performance_profile();
// Write watches (write_watch.cpp; page protection, POSIX): add fails when unsupported or full; take re-arms and
// says whether the range was written since the last take; the crash handler calls fault first (true: handled).
bool write_watch_add(uint64_t addr, uint64_t size);
void write_watch_remove(uint64_t addr);
// lo/hi (optional): the written bytes as [lo, hi) from addr, page-rounded; [0, UINT64_MAX) when unknown, empty when none.
bool write_watch_take(uint64_t addr, uint64_t* lo = nullptr, uint64_t* hi = nullptr);
bool write_watch_fault(void* at);
// NX_HEADLESS=1: no visible window (it is created hidden) and nothing presented; frames still render and
// NX_DUMP_FRAMES still writes them. For unattended test runs.
bool headless();
// Ends the process when its memory footprint passes NX_MEM_LIMIT_GB (default 8); logs it every 30 s (macOS).
void start_memory_guard();
// How much of [from, to) (monotonic ns) the memory guard spent reading (memguard_android.cpp; 0 elsewhere).
uint64_t memguard_overlap_ns(uint64_t from, uint64_t to);
// The calling thread's CPU time, page faults (major, minor) and context switches (voluntary, involuntary)
// (frame_stats.cpp; Linux and Android, zeros elsewhere).
void thread_counters(uint64_t& cpu_ns, long faults[2], long switches[2]);
void input_script(PadState& p);  // NX_INPUT_SCRIPT presses (input_script.cpp), for unattended runs
// Mouse (AP_MOUSE, apply_mouse.py): the pointer over the window's client area, for a game that turns it into
// touches or buttons. x, y in client pixels (may fall outside while a button is held: the window captures the
// mouse); w, h the client size; buttons bit 0 left, 1 right, 2 middle; downs[k] counts presses of button k (a
// click shorter than a frame still shows); wheel adds WHEEL_DELTA (120) per notch away from the user.
struct PointerState {
    int32_t x = 0, y = 0;
    uint32_t w = 0, h = 0;
    uint32_t buttons = 0;
    uint32_t downs[3] = {};
    int32_t wheel = 0;
};
#if defined(_WIN32)
void read_pointer(PointerState& p);  // platform_win.cpp
#endif
#if defined(__ANDROID__)  // AP_ANDROID_INPUT (apply_android_input.py): the first finger as a left-button mouse
void read_pointer(PointerState& p);  // platform_android_input.cpp (pointer mode, Tsukihime)
// Two-finger gestures of pointer mode (platform_android_input.cpp): counters that only grow (the reader keeps the last
// values it saw), whether two fingers are being held still now, and how many fingers are down.
struct TouchGestures {
    uint32_t taps = 0;           // two-finger taps
    uint32_t swipes[4] = {};     // two-finger swipes: up, down, left, right
    bool hold = false;           // two fingers held still (NX_TWO_HOLD_MS, 400 ms) and still down
    int32_t fingers = 0;
};
void read_gestures(TouchGestures& g);
// AP_TOUCH_MENU (apply_touch_menu.py): a game's own touch buttons over the picture (Tsukihime: touch_menu_tsuki.cpp).
// touch_claim sees each finger of pointer mode go down, move and go up (x, y in window pixels; w, h the window): a
// finger whose down it claims (true) belongs to those buttons to the end, and neither read_pointer nor the two-finger
// gestures see it. Null (the default): every finger is the game's. Called on the input thread with the input lock held.
enum class TouchPhase { kDown, kMove, kUp, kCancel };
using TouchClaim = bool (*)(TouchPhase phase, int32_t id, float x, float y, float w, float h);
extern TouchClaim touch_claim;
// The system Back (the button or the edge gesture) in pointer mode: held now, and presses so far (one shorter than a
// frame still shows). It is no longer a pad button there: the game decides what it presses (hle_hid_tsuki.cpp).
struct SystemBack {
    bool held = false;
    uint32_t downs = 0;
};
void read_system_back(SystemBack& b);
bool controller_in_use();  // the last input came from a controller, not a finger (drawn buttons hide)
// A screenshot of the game's picture (the camera button): its place as a fraction of the window (upright uv). The Java
// class Screenshot (android/java) copies the window with PixelCopy, cuts the picture out, saves a PNG in
// Pictures/Tsukihime and shows a toast. platform_android.cpp; any thread.
void screenshot(float fx, float fy, float fw, float fh);
#endif
// AP_TOUCH_MENU: icons the present pass draws over the picture (nvn_present.cpp), from a game's hook: x, y in upright uv
// (0..1 across the screen), r a fraction of its height, alpha 0..1, icon one the present shader knows (1 three lines,
// 2 cross, 3 gear, 4 arrow left, 5 top bar, 6 fast forward, 7 rewind, 8 clock, 9 play, 10 camera), lit 0..1 (pressed). picture: where the game's
// picture sits (x0, y0, w, h in uv); aspect: the screen's width / height. Null (the default, touch_layout.cpp): none.
struct OverlayIcon {
    float x, y, r, alpha;
    uint32_t icon;
    float lit;
};
using OverlayIcons = size_t (*)(OverlayIcon* out, size_t max, const float picture[4], float aspect);
extern OverlayIcons overlay_icons;
// A game's own pad input on top of read_pad (hle_hid.cpp calls it for player 1); null (the default): none.
using PadHook = void (*)(PadState& p);
extern PadHook pad_hook;
// AP_PAD_SOURCE (apply_pad_source.py): a game's own reading of the controller and keyboard in place of read_pad's
// fixed one (XInput pad 0 + keys); read_pad still adds input_script after it. Null (the default): as always.
extern PadHook pad_source;

#if defined(__ANDROID__)  // AP_ANDROID_HUD (apply_android_hud.py)
// The kind of device the last real input came from, for a game's own HUD (Tsukihime: the button icons): 0 finger,
// 1 Xbox (or a generic controller), 2 PlayStation, 3 Switch. Called on the game thread from read_pad; the first call
// says 0 unless a controller already spoke. Null (the default): nothing.
using InputNote = void (*)(int kind);
extern InputNote input_note;  // platform_android_input.cpp
#endif

// Audio: s16 stereo 48 kHz. `done` is called (on any thread) when a submitted buffer has been played.
using AudioDone = void (*)(void* ctx);
bool audio_open(AudioDone done);
bool audio_submit(const void* data, size_t bytes, void* ctx);  // false: no device (caller paces itself)
uint32_t audio_queued();
void audio_pause(bool paused);  // app in the background

#if defined(__ANDROID__)  // AP_ANDROID_KEYBOARD (apply_android_keyboard.py)
// A physical keyboard (USB or Bluetooth) for a game that reads it itself (Tsukihime: input.ini), by Windows virtual-key
// code (VK_*: 'A'-'Z', '0'-'9', 0x20 Space, 0x0D Enter...). held: down now; downs: presses so far (it wraps; a press
// shorter than a frame still changes it). 0x10/0x11/0x12 (Shift/Ctrl/Alt) are either side. Only while the game sets
// keys_wanted (and NX_KEYBOARD is not 0); otherwise a keyboard works as before (arrows = d-pad, the rest to the system).
struct KeyState {
    uint8_t held[256];
    uint8_t downs[256];
};
void read_keys(KeyState& k);    // platform_android_input.cpp; any thread
extern bool keys_wanted;        // false by default
#endif

// Vulkan: the loader's vkGetInstanceProcAddr and the surface extension of this platform.
void* vulkan_get_instance_proc_addr();
const char* vulkan_surface_extension();
// Creates the platform surface for `native_window` (VkInstance, VkSurfaceKHR*), returns a VkResult.
int vulkan_create_surface(void* instance, void* native_window, uint64_t* surface, void* gipa);

#if defined(__linux__) && !defined(__ANDROID__)  // AP_LINUX_PLATFORM (apply_linux_platform.py)
// A blocking error box (SDL, on the main thread) with UTF-8 text, for a message that ends the game; also on stderr.
void message_box(const char* title, const char* text);
#endif

#if defined(__linux__) && !defined(__ANDROID__)  // AP_LINUX_INPUT (apply_linux_input.py)
// The keyboard by Windows virtual-key code ('A'-'Z', '0'-'9', 0x20 Space, 0x0D Enter...; 0x10/0x11/0x12 Shift/Ctrl/Alt
// are either side), for a game that reads it itself (Tsukihime: input.ini). held: down now; downs: presses so far (it
// wraps). Released when the window loses focus. platform_linux.cpp, any thread.
struct KeyState {
    uint8_t held[256];
    uint8_t downs[256];
};
void read_keys(KeyState& k);
void read_pointer(PointerState& p);  // the mouse over the window (PointerState above), client pixels
// Every SDL event the main thread takes (const SDL_Event*), and a null one after each round of events: for a game that
// reads SDL itself (Tsukihime: the controllers of pad_sdl.cpp). Main thread only. Null (the default): nothing.
using SdlEventHook = void (*)(const void* event);
extern SdlEventHook sdl_event_hook;
#endif

}  // namespace nx::plat
