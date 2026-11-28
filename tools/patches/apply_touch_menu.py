"""apply_touch_menu.py - a touch menu over the picture and a Back that goes back as on PC, on Android (AP_TOUCH_MENU).

What it does:
  - A round button with three lines at the top left of the screen; a tap opens the menu (a second one closes it):
    left column (under the button, at the top) mini menu at the top (Up), system menu (Y), back; right column dialogue log (X), auto mode (L), fast
    forward while held (ZR) and rewind while held (ZL). In the bars at the sides of the picture when the phone is wider than 16:9, at the edge of the
    screen otherwise. The game's touch screen keeps working: only a finger that goes down on a drawn button is the
    menu's. The logic and the layout are games/tsukihime_common/touch_menu_tsuki.cpp (copied by hand, not by this
    patcher; NX_TOUCH_MENU=0 turns it off).
  - The system Back (button or edge gesture) and the menu's back button go back the way the right mouse button does on
    PC (apply_mouse_back.py): B while the help bar is on screen (a submenu: Save, Load, Config, flowchart, backlog), Y elsewhere
    (opens the system menu in the text, closes it inside). Without the help bar's tag (NX_HUD_GLYPHS=off, a help_key the
    HUD does not know) or with NX_BACK_SMART=0: always B, as before. A press is held at least 100 ms: before, a Back
    gesture (down and up in the same instant) could fall between two reads of the pad and the game never saw it.

Files:
  - runtime/src/platform.h: plat::TouchPhase, touch_claim, SystemBack, read_system_back, controller_in_use (Android)
    and plat::OverlayIcon, overlay_icons (every platform; null by default);
  - runtime/src/touch_layout.cpp: the definition of overlay_icons;
  - runtime/src/platform_android_input.cpp: pointer mode asks touch_claim about each finger first (a claimed finger
    reaches neither read_pointer nor the two-finger gestures); Back is no longer a pad button in pointer mode (from a
    controller it still is B); read_system_back, controller_in_use;
  - runtime/src/nvn/nvn_present.cpp: the icons' shader (round button, ring and icon; premultiplied alpha), its pipeline
    (made on first use, again with a new render pass) and one small draw per icon (scissor) after the picture;
  - games/tsukihime_common/hud_glyphs.h/.cpp: hud::help_bar_tagged() (the HUD knows the help bar's atlas);
  - games/tsukihime_common/hle_hid_tsuki.cpp: back_pad (the system Back), touch_menu_pad (the menu's buttons);
  - ../tools/recomp_tsukihime.ps1: rows in $Markers after the one of nvn_upload.cpp for AP_HUD_GLYPHS (nobody anchors
    on it), touch_menu_tsuki.cpp included;
  - ../.gitignore: the two new files of games/tsukihime_common in the allowlist.

Idempotent (marker AP_TOUCH_MENU), all or nothing, keeps CRLF and BOM, refuses if an anchor is not found; --remove
leaves the files byte for byte as they were. Its anchors are not inside the blocks of apply_android_keyboard.py,
apply_linux_input.py, apply_android_double_tap.py or apply_mouse_back.py: those can still be removed with it applied.
After: the Android build of the runtime (tools/android/build_apk.ps1 or the Android pack), not only build_game.
Shader: glslangValidator -V --target-env vulkan1.0 + spirv-opt -O --strip-debug (spirv-val clean).
"""
from _patch import run

MARK = "AP_TOUCH_MENU"

# ---------------------------------------------------------------------------------------------------- platform.h
H_OLD = """void read_gestures(TouchGestures& g);
#endif
"""
H_NEW = """void read_gestures(TouchGestures& g);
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
#endif
// AP_TOUCH_MENU: icons the present pass draws over the picture (nvn_present.cpp), from a game's hook: x, y in upright uv
// (0..1 across the screen), r a fraction of its height, alpha 0..1, icon one the present shader knows (1 three lines,
// 2 cross, 3 gear, 4 arrow left, 5 top bar, 6 fast forward, 7 rewind, 8 clock, 9 chevron), lit 0..1 (pressed). picture: where the game's
// picture sits (x0, y0, w, h in uv); aspect: the screen's width / height. Null (the default, touch_layout.cpp): none.
struct OverlayIcon {
    float x, y, r, alpha;
    uint32_t icon;
    float lit;
};
using OverlayIcons = size_t (*)(OverlayIcon* out, size_t max, const float picture[4], float aspect);
extern OverlayIcons overlay_icons;
"""

# ------------------------------------------------------------------------------------------------ touch_layout.cpp
TL_OLD = """uint64_t touch_hit(float x, float y, float aspect) {
"""
TL_NEW = """OverlayIcons overlay_icons = nullptr;  // AP_TOUCH_MENU (platform.h): set by a game

uint64_t touch_hit(float x, float y, float aspect) {
"""

# --------------------------------------------------------------------------------------- platform_android_input.cpp
IN = "runtime/src/platform_android_input.cpp"
IN_STATE_OLD = """bool pointer_mode() {
    static const bool on = std::strncmp(game::kInfo.id, "tsukihime", 9) == 0;
    return on;
}
"""
IN_STATE_NEW = IN_STATE_OLD + """// AP_TOUCH_MENU (apply_touch_menu.py): the fingers the game's touch buttons claimed (touch_claim) and the system Back.
std::vector<int32_t> g_claimed;
bool claimed(int32_t id) { return std::find(g_claimed.begin(), g_claimed.end(), id) != g_claimed.end(); }
SystemBack g_back;
"""

IN_BACK_OLD = """        if (pointer_mode() && AKeyEvent_getKeyCode(e) == AKEYCODE_BACK) b = kB;  // AP_ANDROID_INPUT: Back = B (Tsukihime)
"""
IN_BACK_NEW = """        if (pointer_mode() && AKeyEvent_getKeyCode(e) == AKEYCODE_BACK && (src & AINPUT_SOURCE_GAMEPAD) != AINPUT_SOURCE_GAMEPAD &&
            (src & AINPUT_SOURCE_JOYSTICK) != AINPUT_SOURCE_JOYSTICK) {  // AP_TOUCH_MENU: the system Back is the game's
            const int32_t act = AKeyEvent_getAction(e);
            if (act == AKEY_EVENT_ACTION_DOWN && AKeyEvent_getRepeatCount(e) == 0) {
                if (!g_back.held) g_back.downs++;
                g_back.held = true;
            } else if (act == AKEY_EVENT_ACTION_UP) {
                g_back.held = false;
            }
            return 1;
        }
""" + IN_BACK_OLD

IN_PTR_OLD = """        if (ANativeWindow* w = android_window()) g_w = float(ANativeWindow_getWidth(w)), g_h = float(ANativeWindow_getHeight(w));
        if (pkind == AMOTION_EVENT_ACTION_DOWN || (pkind == AMOTION_EVENT_ACTION_POINTER_DOWN && !g_ptr.down)) {
"""
IN_PTR_NEW = """        if (ANativeWindow* w = android_window()) g_w = float(ANativeWindow_getWidth(w)), g_h = float(ANativeWindow_getHeight(w));
        // AP_TOUCH_MENU: the game's touch buttons see every finger first; one they claim stays theirs until it goes up
        bool claim_now = false;
        if (touch_claim) {
            const int32_t cid = AMotionEvent_getPointerId(e, pidx);
            if (pkind == AMOTION_EVENT_ACTION_DOWN || pkind == AMOTION_EVENT_ACTION_POINTER_DOWN) {
                if (touch_claim(TouchPhase::kDown, cid, AMotionEvent_getX(e, pidx), AMotionEvent_getY(e, pidx), g_w, g_h)) {
                    g_claimed.push_back(cid);
                    claim_now = true;
                    if (input_note) g_hud_kind = 0;  // the HUD's icons: a finger
                }
            } else if (pkind == AMOTION_EVENT_ACTION_MOVE) {
                for (size_t k = 0; k < AMotionEvent_getPointerCount(e); k++)
                    if (claimed(AMotionEvent_getPointerId(e, k)))
                        touch_claim(TouchPhase::kMove, AMotionEvent_getPointerId(e, k), AMotionEvent_getX(e, k),
                                    AMotionEvent_getY(e, k), g_w, g_h);
            } else if (pkind == AMOTION_EVENT_ACTION_UP || pkind == AMOTION_EVENT_ACTION_POINTER_UP) {
                if (claimed(cid)) {
                    touch_claim(TouchPhase::kUp, cid, AMotionEvent_getX(e, pidx), AMotionEvent_getY(e, pidx), g_w, g_h);
                    g_claimed.erase(std::remove(g_claimed.begin(), g_claimed.end(), cid), g_claimed.end());
                }
            } else if (pkind == AMOTION_EVENT_ACTION_CANCEL) {
                for (int32_t id : g_claimed) touch_claim(TouchPhase::kCancel, id, 0, 0, g_w, g_h);
                g_claimed.clear();
            }
            if (pkind == AMOTION_EVENT_ACTION_UP || pkind == AMOTION_EVENT_ACTION_CANCEL) {  // every finger is up
                for (int32_t id : g_claimed) touch_claim(TouchPhase::kCancel, id, 0, 0, g_w, g_h);
                g_claimed.clear();
            }
        }
        if (pkind == AMOTION_EVENT_ACTION_DOWN || pkind == AMOTION_EVENT_ACTION_POINTER_DOWN) g_gamepad = false;
        if (claim_now) {
            // AP_TOUCH_MENU: not the game's touch screen
        } else if (pkind == AMOTION_EVENT_ACTION_DOWN || (pkind == AMOTION_EVENT_ACTION_POINTER_DOWN && !g_ptr.down)) {
"""

IN_FINGERS_OLD = """                if (pkind == AMOTION_EVENT_ACTION_POINTER_UP && k == pidx) continue;
"""
IN_FINGERS_NEW = IN_FINGERS_OLD + """                if (claimed(AMotionEvent_getPointerId(e, k))) continue;  // AP_TOUCH_MENU: the game's touch buttons'
"""

IN_FN_OLD = """bool headless() {  // NX_HEADLESS (platform.h)
"""
IN_FN_NEW = """TouchClaim touch_claim = nullptr;  // AP_TOUCH_MENU (platform.h): set by the game (Tsukihime: touch_menu_tsuki.cpp)

// AP_TOUCH_MENU: the system Back of pointer mode (on_input), for the game (hle_hid_tsuki.cpp)
void read_system_back(SystemBack& b) {
    std::lock_guard lk(g_in);
    b = g_back;
}

bool controller_in_use() {  // AP_TOUCH_MENU
    std::lock_guard lk(g_in);
    return g_gamepad;
}

""" + IN_FN_OLD

# ------------------------------------------------------------------------------------------------- nvn_present.cpp
PR = "runtime/src/nvn/nvn_present.cpp"
PR_DEF_OLD = """}  // namespace

bool present_pass_wanted() {
"""
PR_DEF_NEW = """// AP_TOUCH_MENU (apply_touch_menu.py): a game's touch buttons (plat::overlay_icons, platform.h) drawn over the picture,
// after it, in the same render pass: a pipeline of their own (blended, premultiplied alpha) and one small draw per icon
// (scissor around it). The shader draws a dark round button, a white ring and the icon (lighter blue while pressed).
constexpr size_t kIconMax = 16;  // Icons.v[32] in the shader: two vec4 per icon
// glslangValidator -V --target-env vulkan1.0 + spirv-opt -O --strip-debug of:
//   #version 450
//   // AP_TOUCH_MENU: round touch buttons with an icon, drawn over the picture and blended (premultiplied alpha). Each icon
//   // is two vec4: (x, y, r, alpha) in upright uv (r in target heights) and (icon, lit, 0, 0).
//   layout(set = 0, binding = 1) uniform Icons {
//       vec4 v[32];
//   } ic;
//   layout(push_constant) uniform P {
//       vec4 rot;   // mat2 columns (x, y) (z, w)
//       vec4 off;   // xy: rot offset; z: number of icons; w: target width / height (upright)
//       vec4 box;
//       vec4 crop;  // x: target height in pixels
//   } p;
//   layout(location = 0) in vec2 uv;
//   layout(location = 0) out vec4 color;
//
//   float seg(vec2 q, vec2 a, vec2 b) {
//       vec2 pa = q - a, ba = b - a;
//       float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
//       return length(pa - ba * h);
//   }
//
//   float tri(vec2 q, vec2 a, vec2 b, vec2 c) {  // signed distance to a triangle
//       vec2 e0 = b - a, e1 = c - b, e2 = a - c;
//       vec2 v0 = q - a, v1 = q - b, v2 = q - c;
//       vec2 pq0 = v0 - e0 * clamp(dot(v0, e0) / dot(e0, e0), 0.0, 1.0);
//       vec2 pq1 = v1 - e1 * clamp(dot(v1, e1) / dot(e1, e1), 0.0, 1.0);
//       vec2 pq2 = v2 - e2 * clamp(dot(v2, e2) / dot(e2, e2), 0.0, 1.0);
//       float s = sign(e0.x * e2.y - e0.y * e2.x);
//       vec2 d = min(min(vec2(dot(pq0, pq0), s * (v0.x * e0.y - v0.y * e0.x)),
//                        vec2(dot(pq1, pq1), s * (v1.x * e1.y - v1.y * e1.x))),
//                    vec2(dot(pq2, pq2), s * (v2.x * e2.y - v2.y * e2.x)));
//       return -sqrt(d.x) * sign(d.y);
//   }
//
//   // The icon's shape (q in button radii, y down): < 0 inside.
//   float glyph(int id, vec2 q) {
//       const float w = 0.075;
//       if (id == 1) {  // three lines (the menu, closed)
//           float d = seg(q, vec2(-0.40, -0.26), vec2(0.40, -0.26));
//           d = min(d, seg(q, vec2(-0.40, 0.0), vec2(0.40, 0.0)));
//           d = min(d, seg(q, vec2(-0.40, 0.26), vec2(0.40, 0.26)));
//           return d - w;
//       }
//       if (id == 2)  // a cross (the menu, open)
//           return min(seg(q, vec2(-0.32, -0.32), vec2(0.32, 0.32)), seg(q, vec2(-0.32, 0.32), vec2(0.32, -0.32))) - w;
//       if (id == 3) {  // a gear (the system menu)
//           float r = length(q), a = atan(q.y, q.x);
//           float outer = 0.36 + 0.12 * smoothstep(-0.3, 0.3, cos(8.0 * a));
//           return max(r - outer, 0.16 - r);
//       }
//       if (id == 4) {  // an arrow to the left (back)
//           float d = seg(q, vec2(-0.40, 0.0), vec2(0.40, 0.0));
//           d = min(d, seg(q, vec2(-0.40, 0.0), vec2(-0.10, -0.30)));
//           d = min(d, seg(q, vec2(-0.40, 0.0), vec2(-0.10, 0.30)));
//           return d - w;
//       }
//       if (id == 5) {  // a bar at the top and an arrow down (the mini menu at the top)
//           float d = seg(q, vec2(-0.42, -0.32), vec2(0.42, -0.32));
//           d = min(d, seg(q, vec2(0.0, -0.08), vec2(0.0, 0.36)));
//           d = min(d, seg(q, vec2(-0.20, 0.16), vec2(0.0, 0.36)));
//           d = min(d, seg(q, vec2(0.20, 0.16), vec2(0.0, 0.36)));
//           return d - w;
//       }
//       if (id == 6 || id == 7) {  // fast forward / rewind: two triangles
//           vec2 m = id == 7 ? vec2(-q.x, q.y) : q;
//           return min(tri(m, vec2(-0.44, -0.30), vec2(-0.44, 0.30), vec2(0.0, 0.0)),
//                      tri(m, vec2(0.0, -0.30), vec2(0.0, 0.30), vec2(0.44, 0.0))) - 0.02;
//       }
//       if (id == 8) {  // a clock (the dialogue log)
//           float d = abs(length(q) - 0.36) - 0.06;
//           d = min(d, seg(q, vec2(0.0, 0.0), vec2(0.0, -0.22)) - 0.06);
//           d = min(d, seg(q, vec2(0.0, 0.0), vec2(0.15, 0.09)) - 0.06);
//           return d;
//       }
//       if (id == 9)  // a chevron ">" (auto mode)
//           return min(seg(q, vec2(-0.14, -0.32), vec2(0.18, 0.0)), seg(q, vec2(0.18, 0.0), vec2(-0.14, 0.32))) - 0.08;
//       return 1.0;
//   }
//
//   void main() {
//       vec2 up = mat2(p.rot.xy, p.rot.zw) * uv + p.off.xy;
//       vec4 acc = vec4(0.0);
//       int n = int(p.off.z);
//       for (int i = 0; i < n; i++) {
//           vec4 s = ic.v[2 * i];
//           vec4 t = ic.v[2 * i + 1];
//           vec2 q = vec2((up.x - s.x) * p.off.w, up.y - s.y) / s.z;
//           float d = length(q);
//           if (d > 1.05)
//               continue;
//           float aa = 1.5 / max(1.0, s.z * p.crop.x);  // about 1.5 pixels, in radii
//           float disc = 1.0 - smoothstep(1.0 - aa, 1.0, d);
//           float ring = disc * smoothstep(0.90 - aa, 0.90, d);
//           float g = disc * (1.0 - smoothstep(-aa, aa, glyph(int(t.x + 0.5), q)));
//           float af = s.w * mix(0.45, 0.80, t.y) * disc;
//           vec4 c = vec4(mix(vec3(0.0), vec3(0.20, 0.38, 0.75), t.y) * af, af);
//           float ar = s.w * 0.85 * ring;
//           c = vec4(vec3(ar), ar) + c * (1.0 - ar);
//           float ag = s.w * g;
//           c = vec4(vec3(ag), ag) + c * (1.0 - ag);
//           acc = c + acc * (1.0 - c.a);
//       }
//       if (acc.a <= 0.0)
//           discard;
//       color = acc;
//   }
const uint32_t kFragmentIcons[] = {
    0x07230203, 0x00010000, 0x0008000b, 0x000006a9, 0x00000000, 0x00020011, 0x00000001, 0x0006000b, 0x00000001,
    0x4c534c47, 0x6474732e, 0x3035342e, 0x00000000, 0x0003000e, 0x00000000, 0x00000001, 0x0007000f, 0x00000004,
    0x00000004, 0x6e69616d, 0x00000000, 0x000001fa, 0x000002b9, 0x00030010, 0x00000004, 0x00000007, 0x00030047,
    0x000001e6, 0x00000002, 0x00050048, 0x000001e6, 0x00000000, 0x00000023, 0x00000000, 0x00050048, 0x000001e6,
    0x00000001, 0x00000023, 0x00000010, 0x00050048, 0x000001e6, 0x00000002, 0x00000023, 0x00000020, 0x00050048,
    0x000001e6, 0x00000003, 0x00000023, 0x00000030, 0x00040047, 0x000001fa, 0x0000001e, 0x00000000, 0x00040047,
    0x00000215, 0x00000006, 0x00000010, 0x00030047, 0x00000216, 0x00000002, 0x00050048, 0x00000216, 0x00000000,
    0x00000023, 0x00000000, 0x00040047, 0x00000218, 0x00000021, 0x00000001, 0x00040047, 0x00000218, 0x00000022,
    0x00000000, 0x00040047, 0x000002b9, 0x0000001e, 0x00000000, 0x00020013, 0x00000002, 0x00030021, 0x00000003,
    0x00000002, 0x00030016, 0x00000006, 0x00000020, 0x00040017, 0x00000007, 0x00000006, 0x00000002, 0x00040015,
    0x00000016, 0x00000020, 0x00000001, 0x0004002b, 0x00000006, 0x0000002e, 0x00000000, 0x0004002b, 0x00000006,
    0x0000002f, 0x3f800000, 0x00040015, 0x00000079, 0x00000020, 0x00000000, 0x0004002b, 0x00000079, 0x0000007a,
    0x00000000, 0x0004002b, 0x00000016, 0x000000c9, 0x00000001, 0x00020014, 0x000000ca, 0x0004002b, 0x00000006,
    0x000000cf, 0xbecccccd, 0x0004002b, 0x00000006, 0x000000d0, 0xbe851eb8, 0x0005002c, 0x00000007, 0x000000d1,
    0x000000cf, 0x000000d0, 0x0005002c, 0x00000007, 0x000000da, 0x000000cf, 0x0000002e, 0x0004002b, 0x00000006,
    0x000000e3, 0x3e851eb8, 0x0005002c, 0x00000007, 0x000000e4, 0x000000cf, 0x000000e3, 0x0004002b, 0x00000006,
    0x000000ed, 0x3d99999a, 0x0004002b, 0x00000016, 0x000000f1, 0x00000002, 0x0004002b, 0x00000006, 0x000000f5,
    0xbea3d70a, 0x0005002c, 0x00000007, 0x000000f6, 0x000000f5, 0x000000f5, 0x0004002b, 0x00000006, 0x000000f7,
    0x3ea3d70a, 0x0005002c, 0x00000007, 0x000000f8, 0x000000f7, 0x000000f7, 0x0005002c, 0x00000007, 0x000000fe,
    0x000000f5, 0x000000f7, 0x0004002b, 0x00000016, 0x00000109, 0x00000003, 0x0004002b, 0x00000006, 0x00000117,
    0x3eb851ec, 0x0004002b, 0x00000006, 0x00000118, 0x3df5c28f, 0x0004002b, 0x00000006, 0x00000119, 0xbe99999a,
    0x0004002b, 0x00000006, 0x0000011a, 0x3e99999a, 0x0004002b, 0x00000006, 0x0000011b, 0x41000000, 0x0004002b,
    0x00000006, 0x00000125, 0x3e23d70a, 0x0004002b, 0x00000016, 0x0000012b, 0x00000004, 0x0004002b, 0x00000016,
    0x0000014a, 0x00000005, 0x0004002b, 0x00000006, 0x0000014f, 0xbed70a3d, 0x0005002c, 0x00000007, 0x00000150,
    0x0000014f, 0x000000f5, 0x0004002b, 0x00000006, 0x00000159, 0xbda3d70a, 0x0005002c, 0x00000007, 0x0000015a,
    0x0000002e, 0x00000159, 0x0004002b, 0x00000006, 0x00000163, 0xbe4ccccd, 0x0005002c, 0x00000007, 0x00000164,
    0x00000163, 0x00000125, 0x0004002b, 0x00000006, 0x0000016c, 0x3e4ccccd, 0x0005002c, 0x00000007, 0x0000016d,
    0x0000016c, 0x00000125, 0x0004002b, 0x00000016, 0x00000178, 0x00000006, 0x0004002b, 0x00000016, 0x0000017b,
    0x00000007, 0x0004002b, 0x00000006, 0x0000018f, 0xbee147ae, 0x0005002c, 0x00000007, 0x00000190, 0x0000018f,
    0x00000119, 0x0005002c, 0x00000007, 0x00000191, 0x0000018f, 0x0000011a, 0x0005002c, 0x00000007, 0x00000199,
    0x0000002e, 0x00000119, 0x0005002c, 0x00000007, 0x0000019a, 0x0000002e, 0x0000011a, 0x0004002b, 0x00000006,
    0x0000019b, 0x3ee147ae, 0x0005002c, 0x00000007, 0x0000019c, 0x0000019b, 0x0000002e, 0x0004002b, 0x00000006,
    0x000001a4, 0x3ca3d70a, 0x0004002b, 0x00000016, 0x000001a8, 0x00000008, 0x0004002b, 0x00000006, 0x000001b1,
    0x3d75c28f, 0x0004002b, 0x00000006, 0x000001b4, 0xbe6147ae, 0x0005002c, 0x00000007, 0x000001b5, 0x0000002e,
    0x000001b4, 0x0004002b, 0x00000006, 0x000001be, 0x3e19999a, 0x0004002b, 0x00000006, 0x000001bf, 0x3db851ec,
    0x0005002c, 0x00000007, 0x000001c0, 0x000001be, 0x000001bf, 0x0004002b, 0x00000016, 0x000001cb, 0x00000009,
    0x0004002b, 0x00000006, 0x000001cf, 0xbe0f5c29, 0x0005002c, 0x00000007, 0x000001d0, 0x000001cf, 0x000000f5,
    0x0004002b, 0x00000006, 0x000001d1, 0x3e3851ec, 0x0005002c, 0x00000007, 0x000001d2, 0x000001d1, 0x0000002e,
    0x0004002b, 0x00000006, 0x000001df, 0x3da3d70a, 0x00040017, 0x000001e5, 0x00000006, 0x00000004, 0x0006001e,
    0x000001e6, 0x000001e5, 0x000001e5, 0x000001e5, 0x000001e5, 0x00040020, 0x000001e7, 0x00000009, 0x000001e6,
    0x0004003b, 0x000001e7, 0x000001e8, 0x00000009, 0x0004002b, 0x00000016, 0x000001e9, 0x00000000, 0x00040020,
    0x000001ea, 0x00000009, 0x000001e5, 0x00040018, 0x000001f1, 0x00000007, 0x00000002, 0x00040020, 0x000001f9,
    0x00000001, 0x00000007, 0x0004003b, 0x000001f9, 0x000001fa, 0x00000001, 0x0007002c, 0x000001e5, 0x00000203,
    0x0000002e, 0x0000002e, 0x0000002e, 0x0000002e, 0x0004002b, 0x00000079, 0x00000205, 0x00000002, 0x00040020,
    0x00000206, 0x00000009, 0x00000006, 0x0004002b, 0x00000079, 0x00000214, 0x00000020, 0x0004001c, 0x00000215,
    0x000001e5, 0x00000214, 0x0003001e, 0x00000216, 0x00000215, 0x00040020, 0x00000217, 0x00000002, 0x00000216,
    0x0004003b, 0x00000217, 0x00000218, 0x00000002, 0x00040020, 0x0000021b, 0x00000002, 0x000001e5, 0x0004002b,
    0x00000079, 0x0000022a, 0x00000003, 0x0004002b, 0x00000006, 0x0000023c, 0x3f866666, 0x0004002b, 0x00000006,
    0x00000242, 0x3fc00000, 0x0004002b, 0x00000006, 0x00000252, 0x3f666666, 0x0004002b, 0x00000006, 0x0000025f,
    0x3f000000, 0x0004002b, 0x00000006, 0x0000026c, 0x3ee66666, 0x0004002b, 0x00000006, 0x0000026d, 0x3f4ccccd,
    0x00040017, 0x00000275, 0x00000006, 0x00000003, 0x0006002c, 0x00000275, 0x00000276, 0x0000002e, 0x0000002e,
    0x0000002e, 0x0004002b, 0x00000006, 0x00000277, 0x3ec28f5c, 0x0004002b, 0x00000006, 0x00000278, 0x3f400000,
    0x0006002c, 0x00000275, 0x00000279, 0x0000016c, 0x00000277, 0x00000278, 0x0004002b, 0x00000006, 0x00000288,
    0x3f59999a, 0x00040020, 0x000002b8, 0x00000003, 0x000001e5, 0x0004003b, 0x000002b8, 0x000002b9, 0x00000003,
    0x0005002c, 0x00000007, 0x00000681, 0x0000026d, 0x0000002e, 0x0004002b, 0x00000006, 0x00000683, 0x3f23d70a,
    0x0005002c, 0x00000007, 0x00000684, 0x00000683, 0x00000683, 0x0004002b, 0x00000006, 0x00000686, 0xbf23d70a,
    0x0005002c, 0x00000007, 0x00000687, 0x00000683, 0x00000686, 0x0005002c, 0x00000007, 0x00000688, 0x0000011a,
    0x00000119, 0x0005002c, 0x00000007, 0x00000689, 0x0000011a, 0x0000011a, 0x0004002b, 0x00000006, 0x0000068a,
    0x3f570a3d, 0x0005002c, 0x00000007, 0x0000068b, 0x0000068a, 0x0000002e, 0x0005002c, 0x00000007, 0x0000068d,
    0x0000002e, 0x0000019b, 0x0004002b, 0x00000006, 0x0000068f, 0x3e4cccce, 0x0005002c, 0x00000007, 0x00000690,
    0x0000016c, 0x0000068f, 0x0005002c, 0x00000007, 0x00000692, 0x00000163, 0x0000068f, 0x0004002b, 0x00000006,
    0x00000695, 0x3f19999a, 0x0005002c, 0x00000007, 0x00000696, 0x0000002e, 0x00000695, 0x0005002c, 0x00000007,
    0x00000697, 0x0000019b, 0x00000119, 0x0004002b, 0x00000006, 0x0000069b, 0x3e872b02, 0x0004002b, 0x00000006,
    0x0000069d, 0xbfc00000, 0x0004002b, 0x00000006, 0x0000069e, 0x409c4000, 0x0004002b, 0x00000006, 0x0000069f,
    0x41a54a0d, 0x0004002b, 0x00000006, 0x000006a0, 0x4202b80d, 0x0004002b, 0x00000006, 0x000006a1, 0x4031c71c,
    0x0004002b, 0x00000006, 0x000006a2, 0x4061ab82, 0x0004002b, 0x00000006, 0x000006a3, 0x3fb567e9, 0x0004002b,
    0x00000006, 0x000006a4, 0x40a54a0d, 0x0004002b, 0x00000006, 0x000006a5, 0x4147fffe, 0x0004002b, 0x00000006,
    0x000006a6, 0x3fc7ffff, 0x0004002b, 0x00000006, 0x000006a7, 0x40b1c71c, 0x0004002b, 0x00000006, 0x000006a8,
    0x3f9c4000, 0x00050036, 0x00000002, 0x00000004, 0x00000000, 0x00000003, 0x000200f8, 0x00000005, 0x00050041,
    0x000001ea, 0x000001eb, 0x000001e8, 0x000001e9, 0x0004003d, 0x000001e5, 0x000001ec, 0x000001eb, 0x00050051,
    0x00000006, 0x000001f2, 0x000001ec, 0x00000000, 0x00050051, 0x00000006, 0x000001f3, 0x000001ec, 0x00000001,
    0x00050051, 0x00000006, 0x000001f4, 0x000001ec, 0x00000002, 0x00050051, 0x00000006, 0x000001f5, 0x000001ec,
    0x00000003, 0x00050050, 0x00000007, 0x000001f6, 0x000001f2, 0x000001f3, 0x00050050, 0x00000007, 0x000001f7,
    0x000001f4, 0x000001f5, 0x00050050, 0x000001f1, 0x000001f8, 0x000001f6, 0x000001f7, 0x0004003d, 0x00000007,
    0x000001fb, 0x000001fa, 0x00050091, 0x00000007, 0x000001fc, 0x000001f8, 0x000001fb, 0x00050041, 0x000001ea,
    0x000001fd, 0x000001e8, 0x000000c9, 0x0004003d, 0x000001e5, 0x000001fe, 0x000001fd, 0x0007004f, 0x00000007,
    0x000001ff, 0x000001fe, 0x000001fe, 0x00000000, 0x00000001, 0x00050081, 0x00000007, 0x00000200, 0x000001fc,
    0x000001ff, 0x00060041, 0x00000206, 0x00000207, 0x000001e8, 0x000000c9, 0x00000205, 0x0004003d, 0x00000006,
    0x00000208, 0x00000207, 0x0004006e, 0x00000016, 0x00000209, 0x00000208, 0x000200f9, 0x0000020b, 0x000200f8,
    0x0000020b, 0x000700f5, 0x000001e5, 0x00000677, 0x00000203, 0x00000005, 0x0000067f, 0x0000020e, 0x000700f5,
    0x00000016, 0x00000676, 0x000001e9, 0x00000005, 0x000002b1, 0x0000020e, 0x000500b1, 0x000000ca, 0x00000212,
    0x00000676, 0x00000209, 0x000400f6, 0x0000020d, 0x0000020e, 0x00000000, 0x000400fa, 0x00000212, 0x0000020c,
    0x0000020d, 0x000200f8, 0x0000020c, 0x00050084, 0x00000016, 0x0000021a, 0x000000f1, 0x00000676, 0x00060041,
    0x0000021b, 0x0000021c, 0x00000218, 0x000001e9, 0x0000021a, 0x0004003d, 0x000001e5, 0x0000021d, 0x0000021c,
    0x00050080, 0x00000016, 0x00000221, 0x0000021a, 0x000000c9, 0x00060041, 0x0000021b, 0x00000222, 0x00000218,
    0x000001e9, 0x00000221, 0x0004003d, 0x000001e5, 0x00000223, 0x00000222, 0x00050051, 0x00000006, 0x00000226,
    0x00000200, 0x00000000, 0x00050051, 0x00000006, 0x00000228, 0x0000021d, 0x00000000, 0x00050083, 0x00000006,
    0x00000229, 0x00000226, 0x00000228, 0x00060041, 0x00000206, 0x0000022b, 0x000001e8, 0x000000c9, 0x0000022a,
    0x0004003d, 0x00000006, 0x0000022c, 0x0000022b, 0x00050085, 0x00000006, 0x0000022d, 0x00000229, 0x0000022c,
    0x00050051, 0x00000006, 0x0000022f, 0x00000200, 0x00000001, 0x00050051, 0x00000006, 0x00000231, 0x0000021d,
    0x00000001, 0x00050083, 0x00000006, 0x00000232, 0x0000022f, 0x00000231, 0x00050050, 0x00000007, 0x00000233,
    0x0000022d, 0x00000232, 0x00050051, 0x00000006, 0x00000235, 0x0000021d, 0x00000002, 0x00050050, 0x00000007,
    0x00000236, 0x00000235, 0x00000235, 0x00050088, 0x00000007, 0x00000237, 0x00000233, 0x00000236, 0x0006000c,
    0x00000006, 0x0000023a, 0x00000001, 0x00000042, 0x00000237, 0x000500ba, 0x000000ca, 0x0000023d, 0x0000023a,
    0x0000023c, 0x000300f7, 0x0000023f, 0x00000000, 0x000400fa, 0x0000023d, 0x0000023e, 0x0000023f, 0x000200f8,
    0x0000023e, 0x000200f9, 0x0000020e, 0x000200f8, 0x0000023f, 0x00060041, 0x00000206, 0x00000245, 0x000001e8,
    0x00000109, 0x0000007a, 0x0004003d, 0x00000006, 0x00000246, 0x00000245, 0x00050085, 0x00000006, 0x00000247,
    0x00000235, 0x00000246, 0x0007000c, 0x00000006, 0x00000248, 0x00000001, 0x00000028, 0x0000002f, 0x00000247,
    0x00050088, 0x00000006, 0x00000249, 0x00000242, 0x00000248, 0x00050083, 0x00000006, 0x0000024c, 0x0000002f,
    0x00000249, 0x0008000c, 0x00000006, 0x0000024e, 0x00000001, 0x00000031, 0x0000024c, 0x0000002f, 0x0000023a,
    0x00050083, 0x00000006, 0x0000024f, 0x0000002f, 0x0000024e, 0x00050083, 0x00000006, 0x00000254, 0x00000252,
    0x00000249, 0x0008000c, 0x00000006, 0x00000256, 0x00000001, 0x00000031, 0x00000254, 0x00000252, 0x0000023a,
    0x00050085, 0x00000006, 0x00000257, 0x0000024f, 0x00000256, 0x00050088, 0x00000006, 0x0000025b, 0x0000069d,
    0x00000248, 0x00050051, 0x00000006, 0x0000025e, 0x00000223, 0x00000000, 0x00050081, 0x00000006, 0x00000260,
    0x0000025e, 0x0000025f, 0x0004006e, 0x00000016, 0x00000261, 0x00000260, 0x000300f7, 0x00000396, 0x00000000,
    0x000300fb, 0x0000007a, 0x00000308, 0x000200f8, 0x00000308, 0x000500aa, 0x000000ca, 0x0000030a, 0x00000261,
    0x000000c9, 0x000300f7, 0x00000318, 0x00000000, 0x000400fa, 0x0000030a, 0x0000030b, 0x00000318, 0x000200f8,
    0x0000030b, 0x00050083, 0x00000007, 0x0000039f, 0x00000237, 0x000000d1, 0x00050094, 0x00000006, 0x000003a5,
    0x0000039f, 0x00000681, 0x00050085, 0x00000006, 0x000003a9, 0x000003a5, 0x000006a6, 0x0008000c, 0x00000006,
    0x000003aa, 0x00000001, 0x0000002b, 0x000003a9, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x000003ae,
    0x00000681, 0x000003aa, 0x00050083, 0x00000007, 0x000003af, 0x0000039f, 0x000003ae, 0x0006000c, 0x00000006,
    0x000003b0, 0x00000001, 0x00000042, 0x000003af, 0x00050083, 0x00000007, 0x000003b8, 0x00000237, 0x000000da,
    0x00050094, 0x00000006, 0x000003be, 0x000003b8, 0x00000681, 0x00050085, 0x00000006, 0x000003c2, 0x000003be,
    0x000006a6, 0x0008000c, 0x00000006, 0x000003c3, 0x00000001, 0x0000002b, 0x000003c2, 0x0000002e, 0x0000002f,
    0x0005008e, 0x00000007, 0x000003c7, 0x00000681, 0x000003c3, 0x00050083, 0x00000007, 0x000003c8, 0x000003b8,
    0x000003c7, 0x0006000c, 0x00000006, 0x000003c9, 0x00000001, 0x00000042, 0x000003c8, 0x0007000c, 0x00000006,
    0x00000311, 0x00000001, 0x00000025, 0x000003b0, 0x000003c9, 0x00050083, 0x00000007, 0x000003d1, 0x00000237,
    0x000000e4, 0x00050094, 0x00000006, 0x000003d7, 0x000003d1, 0x00000681, 0x00050085, 0x00000006, 0x000003db,
    0x000003d7, 0x000006a6, 0x0008000c, 0x00000006, 0x000003dc, 0x00000001, 0x0000002b, 0x000003db, 0x0000002e,
    0x0000002f, 0x0005008e, 0x00000007, 0x000003e0, 0x00000681, 0x000003dc, 0x00050083, 0x00000007, 0x000003e1,
    0x000003d1, 0x000003e0, 0x0006000c, 0x00000006, 0x000003e2, 0x00000001, 0x00000042, 0x000003e1, 0x0007000c,
    0x00000006, 0x00000315, 0x00000001, 0x00000025, 0x00000311, 0x000003e2, 0x00050083, 0x00000006, 0x00000317,
    0x00000315, 0x000000ed, 0x000200f9, 0x00000396, 0x000200f8, 0x00000318, 0x000500aa, 0x000000ca, 0x0000031a,
    0x00000261, 0x000000f1, 0x000300f7, 0x00000322, 0x00000000, 0x000400fa, 0x0000031a, 0x0000031b, 0x00000322,
    0x000200f8, 0x0000031b, 0x00050083, 0x00000007, 0x000003ea, 0x00000237, 0x000000f6, 0x00050094, 0x00000006,
    0x000003f0, 0x000003ea, 0x00000684, 0x00050085, 0x00000006, 0x000003f4, 0x000003f0, 0x000006a8, 0x0008000c,
    0x00000006, 0x000003f5, 0x00000001, 0x0000002b, 0x000003f4, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007,
    0x000003f9, 0x00000684, 0x000003f5, 0x00050083, 0x00000007, 0x000003fa, 0x000003ea, 0x000003f9, 0x0006000c,
    0x00000006, 0x000003fb, 0x00000001, 0x00000042, 0x000003fa, 0x00050083, 0x00000007, 0x00000403, 0x00000237,
    0x000000fe, 0x00050094, 0x00000006, 0x00000409, 0x00000403, 0x00000687, 0x00050085, 0x00000006, 0x0000040d,
    0x00000409, 0x000006a8, 0x0008000c, 0x00000006, 0x0000040e, 0x00000001, 0x0000002b, 0x0000040d, 0x0000002e,
    0x0000002f, 0x0005008e, 0x00000007, 0x00000412, 0x00000687, 0x0000040e, 0x00050083, 0x00000007, 0x00000413,
    0x00000403, 0x00000412, 0x0006000c, 0x00000006, 0x00000414, 0x00000001, 0x00000042, 0x00000413, 0x0007000c,
    0x00000006, 0x00000320, 0x00000001, 0x00000025, 0x000003fb, 0x00000414, 0x00050083, 0x00000006, 0x00000321,
    0x00000320, 0x000000ed, 0x000200f9, 0x00000396, 0x000200f8, 0x00000322, 0x000500aa, 0x000000ca, 0x00000324,
    0x00000261, 0x00000109, 0x000300f7, 0x00000339, 0x00000000, 0x000400fa, 0x00000324, 0x00000325, 0x00000339,
    0x000200f8, 0x00000325, 0x00050051, 0x00000006, 0x00000329, 0x00000237, 0x00000001, 0x00050051, 0x00000006,
    0x0000032b, 0x00000237, 0x00000000, 0x0007000c, 0x00000006, 0x0000032c, 0x00000001, 0x00000019, 0x00000329,
    0x0000032b, 0x00050085, 0x00000006, 0x0000032e, 0x0000011b, 0x0000032c, 0x0006000c, 0x00000006, 0x0000032f,
    0x00000001, 0x0000000e, 0x0000032e, 0x0008000c, 0x00000006, 0x00000330, 0x00000001, 0x00000031, 0x00000119,
    0x0000011a, 0x0000032f, 0x00050085, 0x00000006, 0x00000331, 0x00000118, 0x00000330, 0x00050081, 0x00000006,
    0x00000332, 0x00000117, 0x00000331, 0x00050083, 0x00000006, 0x00000335, 0x0000023a, 0x00000332, 0x00050083,
    0x00000006, 0x00000337, 0x00000125, 0x0000023a, 0x0007000c, 0x00000006, 0x00000338, 0x00000001, 0x00000028,
    0x00000335, 0x00000337, 0x000200f9, 0x00000396, 0x000200f8, 0x00000339, 0x000500aa, 0x000000ca, 0x0000033b,
    0x00000261, 0x0000012b, 0x000300f7, 0x00000349, 0x00000000, 0x000400fa, 0x0000033b, 0x0000033c, 0x00000349,
    0x000200f8, 0x0000033c, 0x00050083, 0x00000007, 0x0000041c, 0x00000237, 0x000000da, 0x00050094, 0x00000006,
    0x00000422, 0x0000041c, 0x00000681, 0x00050085, 0x00000006, 0x00000426, 0x00000422, 0x000006a6, 0x0008000c,
    0x00000006, 0x00000427, 0x00000001, 0x0000002b, 0x00000426, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007,
    0x0000042b, 0x00000681, 0x00000427, 0x00050083, 0x00000007, 0x0000042c, 0x0000041c, 0x0000042b, 0x0006000c,
    0x00000006, 0x0000042d, 0x00000001, 0x00000042, 0x0000042c, 0x00050094, 0x00000006, 0x0000043b, 0x0000041c,
    0x00000688, 0x00050085, 0x00000006, 0x0000043f, 0x0000043b, 0x000006a7, 0x0008000c, 0x00000006, 0x00000440,
    0x00000001, 0x0000002b, 0x0000043f, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x00000444, 0x00000688,
    0x00000440, 0x00050083, 0x00000007, 0x00000445, 0x0000041c, 0x00000444, 0x0006000c, 0x00000006, 0x00000446,
    0x00000001, 0x00000042, 0x00000445, 0x0007000c, 0x00000006, 0x00000342, 0x00000001, 0x00000025, 0x0000042d,
    0x00000446, 0x00050094, 0x00000006, 0x00000454, 0x0000041c, 0x00000689, 0x00050085, 0x00000006, 0x00000458,
    0x00000454, 0x000006a7, 0x0008000c, 0x00000006, 0x00000459, 0x00000001, 0x0000002b, 0x00000458, 0x0000002e,
    0x0000002f, 0x0005008e, 0x00000007, 0x0000045d, 0x00000689, 0x00000459, 0x00050083, 0x00000007, 0x0000045e,
    0x0000041c, 0x0000045d, 0x0006000c, 0x00000006, 0x0000045f, 0x00000001, 0x00000042, 0x0000045e, 0x0007000c,
    0x00000006, 0x00000346, 0x00000001, 0x00000025, 0x00000342, 0x0000045f, 0x00050083, 0x00000006, 0x00000348,
    0x00000346, 0x000000ed, 0x000200f9, 0x00000396, 0x000200f8, 0x00000349, 0x000500aa, 0x000000ca, 0x0000034b,
    0x00000261, 0x0000014a, 0x000300f7, 0x0000035d, 0x00000000, 0x000400fa, 0x0000034b, 0x0000034c, 0x0000035d,
    0x000200f8, 0x0000034c, 0x00050083, 0x00000007, 0x00000467, 0x00000237, 0x00000150, 0x00050094, 0x00000006,
    0x0000046d, 0x00000467, 0x0000068b, 0x00050085, 0x00000006, 0x00000471, 0x0000046d, 0x000006a3, 0x0008000c,
    0x00000006, 0x00000472, 0x00000001, 0x0000002b, 0x00000471, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007,
    0x00000476, 0x0000068b, 0x00000472, 0x00050083, 0x00000007, 0x00000477, 0x00000467, 0x00000476, 0x0006000c,
    0x00000006, 0x00000478, 0x00000001, 0x00000042, 0x00000477, 0x00050083, 0x00000007, 0x00000480, 0x00000237,
    0x0000015a, 0x00050094, 0x00000006, 0x00000486, 0x00000480, 0x0000068d, 0x00050085, 0x00000006, 0x0000048a,
    0x00000486, 0x000006a4, 0x0008000c, 0x00000006, 0x0000048b, 0x00000001, 0x0000002b, 0x0000048a, 0x0000002e,
    0x0000002f, 0x0005008e, 0x00000007, 0x0000048f, 0x0000068d, 0x0000048b, 0x00050083, 0x00000007, 0x00000490,
    0x00000480, 0x0000048f, 0x0006000c, 0x00000006, 0x00000491, 0x00000001, 0x00000042, 0x00000490, 0x0007000c,
    0x00000006, 0x00000352, 0x00000001, 0x00000025, 0x00000478, 0x00000491, 0x00050083, 0x00000007, 0x00000499,
    0x00000237, 0x00000164, 0x00050094, 0x00000006, 0x0000049f, 0x00000499, 0x00000690, 0x00050085, 0x00000006,
    0x000004a3, 0x0000049f, 0x000006a5, 0x0008000c, 0x00000006, 0x000004a4, 0x00000001, 0x0000002b, 0x000004a3,
    0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x000004a8, 0x00000690, 0x000004a4, 0x00050083, 0x00000007,
    0x000004a9, 0x00000499, 0x000004a8, 0x0006000c, 0x00000006, 0x000004aa, 0x00000001, 0x00000042, 0x000004a9,
    0x0007000c, 0x00000006, 0x00000356, 0x00000001, 0x00000025, 0x00000352, 0x000004aa, 0x00050083, 0x00000007,
    0x000004b2, 0x00000237, 0x0000016d, 0x00050094, 0x00000006, 0x000004b8, 0x000004b2, 0x00000692, 0x00050085,
    0x00000006, 0x000004bc, 0x000004b8, 0x000006a5, 0x0008000c, 0x00000006, 0x000004bd, 0x00000001, 0x0000002b,
    0x000004bc, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x000004c1, 0x00000692, 0x000004bd, 0x00050083,
    0x00000007, 0x000004c2, 0x000004b2, 0x000004c1, 0x0006000c, 0x00000006, 0x000004c3, 0x00000001, 0x00000042,
    0x000004c2, 0x0007000c, 0x00000006, 0x0000035a, 0x00000001, 0x00000025, 0x00000356, 0x000004c3, 0x00050083,
    0x00000006, 0x0000035c, 0x0000035a, 0x000000ed, 0x000200f9, 0x00000396, 0x000200f8, 0x0000035d, 0x000500aa,
    0x000000ca, 0x0000035f, 0x00000261, 0x00000178, 0x000500aa, 0x000000ca, 0x00000361, 0x00000261, 0x0000017b,
    0x000500a6, 0x000000ca, 0x00000362, 0x0000035f, 0x00000361, 0x000300f7, 0x00000377, 0x00000000, 0x000400fa,
    0x00000362, 0x00000363, 0x00000377, 0x000200f8, 0x00000363, 0x000300f7, 0x0000036f, 0x00000000, 0x000400fa,
    0x00000361, 0x00000366, 0x0000036d, 0x000200f8, 0x00000366, 0x00050051, 0x00000006, 0x00000368, 0x00000237,
    0x00000000, 0x0004007f, 0x00000006, 0x00000369, 0x00000368, 0x00050051, 0x00000006, 0x0000036b, 0x00000237,
    0x00000001, 0x00050050, 0x00000007, 0x0000036c, 0x00000369, 0x0000036b, 0x000200f9, 0x0000036f, 0x000200f8,
    0x0000036d, 0x000200f9, 0x0000036f, 0x000200f8, 0x0000036f, 0x000700f5, 0x00000007, 0x00000678, 0x0000036c,
    0x00000366, 0x00000237, 0x0000036d, 0x00050083, 0x00000007, 0x000004dc, 0x00000678, 0x00000190, 0x00050083,
    0x00000007, 0x000004df, 0x00000678, 0x00000191, 0x00050094, 0x00000006, 0x000004e7, 0x000004dc, 0x00000696,
    0x00050085, 0x00000006, 0x000004eb, 0x000004e7, 0x000006a1, 0x0008000c, 0x00000006, 0x000004ec, 0x00000001,
    0x0000002b, 0x000004eb, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x000004ed, 0x00000696, 0x000004ec,
    0x00050083, 0x00000007, 0x000004ee, 0x000004dc, 0x000004ed, 0x00050094, 0x00000006, 0x000004f3, 0x000004df,
    0x00000697, 0x00050085, 0x00000006, 0x000004f7, 0x000004f3, 0x000006a2, 0x0008000c, 0x00000006, 0x000004f8,
    0x00000001, 0x0000002b, 0x000004f7, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x000004f9, 0x00000697,
    0x000004f8, 0x00050083, 0x00000007, 0x000004fa, 0x000004df, 0x000004f9, 0x00050094, 0x00000006, 0x000004ff,
    0x00000678, 0x00000190, 0x00050085, 0x00000006, 0x00000503, 0x000004ff, 0x000006a2, 0x0008000c, 0x00000006,
    0x00000504, 0x00000001, 0x0000002b, 0x00000503, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x00000505,
    0x00000190, 0x00000504, 0x00050083, 0x00000007, 0x00000506, 0x00000678, 0x00000505, 0x0006000c, 0x00000006,
    0x00000512, 0x00000001, 0x00000006, 0x0000069b, 0x00050094, 0x00000006, 0x00000515, 0x000004ee, 0x000004ee,
    0x00050051, 0x00000006, 0x00000518, 0x000004dc, 0x00000000, 0x00050085, 0x00000006, 0x0000051b, 0x00000518,
    0x00000695, 0x00050085, 0x00000006, 0x00000522, 0x00000512, 0x0000051b, 0x00050050, 0x00000007, 0x00000523,
    0x00000515, 0x00000522, 0x00050094, 0x00000006, 0x00000526, 0x000004fa, 0x000004fa, 0x00050051, 0x00000006,
    0x00000529, 0x000004df, 0x00000000, 0x00050085, 0x00000006, 0x0000052c, 0x00000529, 0x00000119, 0x00050051,
    0x00000006, 0x0000052e, 0x000004df, 0x00000001, 0x00050085, 0x00000006, 0x00000531, 0x0000052e, 0x0000019b,
    0x00050083, 0x00000006, 0x00000532, 0x0000052c, 0x00000531, 0x00050085, 0x00000006, 0x00000533, 0x00000512,
    0x00000532, 0x00050050, 0x00000007, 0x00000534, 0x00000526, 0x00000533, 0x0007000c, 0x00000007, 0x00000535,
    0x00000001, 0x00000025, 0x00000523, 0x00000534, 0x00050094, 0x00000006, 0x00000538, 0x00000506, 0x00000506,
    0x00050051, 0x00000006, 0x0000053b, 0x00000678, 0x00000000, 0x00050085, 0x00000006, 0x0000053e, 0x0000053b,
    0x00000119, 0x00050051, 0x00000006, 0x00000540, 0x00000678, 0x00000001, 0x00050085, 0x00000006, 0x00000543,
    0x00000540, 0x0000018f, 0x00050083, 0x00000006, 0x00000544, 0x0000053e, 0x00000543, 0x00050085, 0x00000006,
    0x00000545, 0x00000512, 0x00000544, 0x00050050, 0x00000007, 0x00000546, 0x00000538, 0x00000545, 0x0007000c,
    0x00000007, 0x00000547, 0x00000001, 0x00000025, 0x00000535, 0x00000546, 0x00050051, 0x00000006, 0x00000549,
    0x00000547, 0x00000000, 0x0006000c, 0x00000006, 0x0000054a, 0x00000001, 0x0000001f, 0x00000549, 0x0004007f,
    0x00000006, 0x0000054b, 0x0000054a, 0x00050051, 0x00000006, 0x0000054d, 0x00000547, 0x00000001, 0x0006000c,
    0x00000006, 0x0000054e, 0x00000001, 0x00000006, 0x0000054d, 0x00050085, 0x00000006, 0x0000054f, 0x0000054b,
    0x0000054e, 0x00050083, 0x00000007, 0x00000568, 0x00000678, 0x00000199, 0x00050083, 0x00000007, 0x0000056b,
    0x00000678, 0x0000019a, 0x00050083, 0x00000007, 0x0000056e, 0x00000678, 0x0000019c, 0x00050094, 0x00000006,
    0x00000573, 0x00000568, 0x00000696, 0x00050085, 0x00000006, 0x00000577, 0x00000573, 0x000006a1, 0x0008000c,
    0x00000006, 0x00000578, 0x00000001, 0x0000002b, 0x00000577, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007,
    0x00000579, 0x00000696, 0x00000578, 0x00050083, 0x00000007, 0x0000057a, 0x00000568, 0x00000579, 0x00050094,
    0x00000006, 0x0000057f, 0x0000056b, 0x00000697, 0x00050085, 0x00000006, 0x00000583, 0x0000057f, 0x000006a2,
    0x0008000c, 0x00000006, 0x00000584, 0x00000001, 0x0000002b, 0x00000583, 0x0000002e, 0x0000002f, 0x0005008e,
    0x00000007, 0x00000585, 0x00000697, 0x00000584, 0x00050083, 0x00000007, 0x00000586, 0x0000056b, 0x00000585,
    0x00050094, 0x00000006, 0x0000058b, 0x0000056e, 0x00000190, 0x00050085, 0x00000006, 0x0000058f, 0x0000058b,
    0x000006a2, 0x0008000c, 0x00000006, 0x00000590, 0x00000001, 0x0000002b, 0x0000058f, 0x0000002e, 0x0000002f,
    0x0005008e, 0x00000007, 0x00000591, 0x00000190, 0x00000590, 0x00050083, 0x00000007, 0x00000592, 0x0000056e,
    0x00000591, 0x00050094, 0x00000006, 0x000005a1, 0x0000057a, 0x0000057a, 0x00050051, 0x00000006, 0x000005a4,
    0x00000568, 0x00000000, 0x00050085, 0x00000006, 0x000005a7, 0x000005a4, 0x00000695, 0x00050085, 0x00000006,
    0x000005ae, 0x00000512, 0x000005a7, 0x00050050, 0x00000007, 0x000005af, 0x000005a1, 0x000005ae, 0x00050094,
    0x00000006, 0x000005b2, 0x00000586, 0x00000586, 0x00050051, 0x00000006, 0x000005b5, 0x0000056b, 0x00000000,
    0x00050085, 0x00000006, 0x000005b8, 0x000005b5, 0x00000119, 0x00050051, 0x00000006, 0x000005ba, 0x0000056b,
    0x00000001, 0x00050085, 0x00000006, 0x000005bd, 0x000005ba, 0x0000019b, 0x00050083, 0x00000006, 0x000005be,
    0x000005b8, 0x000005bd, 0x00050085, 0x00000006, 0x000005bf, 0x00000512, 0x000005be, 0x00050050, 0x00000007,
    0x000005c0, 0x000005b2, 0x000005bf, 0x0007000c, 0x00000007, 0x000005c1, 0x00000001, 0x00000025, 0x000005af,
    0x000005c0, 0x00050094, 0x00000006, 0x000005c4, 0x00000592, 0x00000592, 0x00050051, 0x00000006, 0x000005c7,
    0x0000056e, 0x00000000, 0x00050085, 0x00000006, 0x000005ca, 0x000005c7, 0x00000119, 0x00050051, 0x00000006,
    0x000005cc, 0x0000056e, 0x00000001, 0x00050085, 0x00000006, 0x000005cf, 0x000005cc, 0x0000018f, 0x00050083,
    0x00000006, 0x000005d0, 0x000005ca, 0x000005cf, 0x00050085, 0x00000006, 0x000005d1, 0x00000512, 0x000005d0,
    0x00050050, 0x00000007, 0x000005d2, 0x000005c4, 0x000005d1, 0x0007000c, 0x00000007, 0x000005d3, 0x00000001,
    0x00000025, 0x000005c1, 0x000005d2, 0x00050051, 0x00000006, 0x000005d5, 0x000005d3, 0x00000000, 0x0006000c,
    0x00000006, 0x000005d6, 0x00000001, 0x0000001f, 0x000005d5, 0x0004007f, 0x00000006, 0x000005d7, 0x000005d6,
    0x00050051, 0x00000006, 0x000005d9, 0x000005d3, 0x00000001, 0x0006000c, 0x00000006, 0x000005da, 0x00000001,
    0x00000006, 0x000005d9, 0x00050085, 0x00000006, 0x000005db, 0x000005d7, 0x000005da, 0x0007000c, 0x00000006,
    0x00000375, 0x00000001, 0x00000025, 0x0000054f, 0x000005db, 0x00050083, 0x00000006, 0x00000376, 0x00000375,
    0x000001a4, 0x000200f9, 0x00000396, 0x000200f8, 0x00000377, 0x000500aa, 0x000000ca, 0x00000379, 0x00000261,
    0x000001a8, 0x000300f7, 0x0000038b, 0x00000000, 0x000400fa, 0x00000379, 0x0000037a, 0x0000038b, 0x000200f8,
    0x0000037a, 0x00050083, 0x00000006, 0x0000037d, 0x0000023a, 0x00000117, 0x0006000c, 0x00000006, 0x0000037e,
    0x00000001, 0x00000004, 0x0000037d, 0x00050083, 0x00000006, 0x0000037f, 0x0000037e, 0x000001b1, 0x00050094,
    0x00000006, 0x000005e9, 0x00000237, 0x000001b5, 0x00050085, 0x00000006, 0x000005ed, 0x000005e9, 0x0000069f,
    0x0008000c, 0x00000006, 0x000005ee, 0x00000001, 0x0000002b, 0x000005ed, 0x0000002e, 0x0000002f, 0x0005008e,
    0x00000007, 0x000005f2, 0x000001b5, 0x000005ee, 0x00050083, 0x00000007, 0x000005f3, 0x00000237, 0x000005f2,
    0x0006000c, 0x00000006, 0x000005f4, 0x00000001, 0x00000042, 0x000005f3, 0x00050083, 0x00000006, 0x00000383,
    0x000005f4, 0x000001b1, 0x0007000c, 0x00000006, 0x00000384, 0x00000001, 0x00000025, 0x0000037f, 0x00000383,
    0x00050094, 0x00000006, 0x00000602, 0x00000237, 0x000001c0, 0x00050085, 0x00000006, 0x00000606, 0x00000602,
    0x000006a0, 0x0008000c, 0x00000006, 0x00000607, 0x00000001, 0x0000002b, 0x00000606, 0x0000002e, 0x0000002f,
    0x0005008e, 0x00000007, 0x0000060b, 0x000001c0, 0x00000607, 0x00050083, 0x00000007, 0x0000060c, 0x00000237,
    0x0000060b, 0x0006000c, 0x00000006, 0x0000060d, 0x00000001, 0x00000042, 0x0000060c, 0x00050083, 0x00000006,
    0x00000388, 0x0000060d, 0x000001b1, 0x0007000c, 0x00000006, 0x00000389, 0x00000001, 0x00000025, 0x00000384,
    0x00000388, 0x000200f9, 0x00000396, 0x000200f8, 0x0000038b, 0x000500aa, 0x000000ca, 0x0000038d, 0x00000261,
    0x000001cb, 0x000300f7, 0x00000395, 0x00000000, 0x000400fa, 0x0000038d, 0x0000038e, 0x00000395, 0x000200f8,
    0x0000038e, 0x00050083, 0x00000007, 0x00000615, 0x00000237, 0x000001d0, 0x00050094, 0x00000006, 0x0000061b,
    0x00000615, 0x000000f8, 0x00050085, 0x00000006, 0x0000061f, 0x0000061b, 0x0000069e, 0x0008000c, 0x00000006,
    0x00000620, 0x00000001, 0x0000002b, 0x0000061f, 0x0000002e, 0x0000002f, 0x0005008e, 0x00000007, 0x00000624,
    0x000000f8, 0x00000620, 0x00050083, 0x00000007, 0x00000625, 0x00000615, 0x00000624, 0x0006000c, 0x00000006,
    0x00000626, 0x00000001, 0x00000042, 0x00000625, 0x00050083, 0x00000007, 0x0000062e, 0x00000237, 0x000001d2,
    0x00050094, 0x00000006, 0x00000634, 0x0000062e, 0x000000fe, 0x00050085, 0x00000006, 0x00000638, 0x00000634,
    0x0000069e, 0x0008000c, 0x00000006, 0x00000639, 0x00000001, 0x0000002b, 0x00000638, 0x0000002e, 0x0000002f,
    0x0005008e, 0x00000007, 0x0000063d, 0x000000fe, 0x00000639, 0x00050083, 0x00000007, 0x0000063e, 0x0000062e,
    0x0000063d, 0x0006000c, 0x00000006, 0x0000063f, 0x00000001, 0x00000042, 0x0000063e, 0x0007000c, 0x00000006,
    0x00000393, 0x00000001, 0x00000025, 0x00000626, 0x0000063f, 0x00050083, 0x00000006, 0x00000394, 0x00000393,
    0x000001df, 0x000200f9, 0x00000396, 0x000200f8, 0x00000395, 0x000200f9, 0x00000396, 0x000200f8, 0x00000396,
    0x001500f5, 0x00000006, 0x00000679, 0x00000317, 0x0000030b, 0x00000321, 0x0000031b, 0x00000338, 0x00000325,
    0x00000348, 0x0000033c, 0x0000035c, 0x0000034c, 0x00000376, 0x0000036f, 0x00000389, 0x0000037a, 0x00000394,
    0x0000038e, 0x0000002f, 0x00000395, 0x0008000c, 0x00000006, 0x00000266, 0x00000001, 0x00000031, 0x0000025b,
    0x00000249, 0x00000679, 0x00050083, 0x00000006, 0x00000267, 0x0000002f, 0x00000266, 0x00050085, 0x00000006,
    0x00000268, 0x0000024f, 0x00000267, 0x00050051, 0x00000006, 0x0000026b, 0x0000021d, 0x00000003, 0x00050051,
    0x00000006, 0x0000026f, 0x00000223, 0x00000001, 0x0008000c, 0x00000006, 0x00000270, 0x00000001, 0x0000002e,
    0x0000026c, 0x0000026d, 0x0000026f, 0x00050085, 0x00000006, 0x00000271, 0x0000026b, 0x00000270, 0x00050085,
    0x00000006, 0x00000273, 0x00000271, 0x0000024f, 0x00060050, 0x00000275, 0x0000027c, 0x0000026f, 0x0000026f,
    0x0000026f, 0x0008000c, 0x00000275, 0x0000027d, 0x00000001, 0x0000002e, 0x00000276, 0x00000279, 0x0000027c,
    0x0005008e, 0x00000275, 0x0000027f, 0x0000027d, 0x00000273, 0x00050051, 0x00000006, 0x00000281, 0x0000027f,
    0x00000000, 0x00050051, 0x00000006, 0x00000282, 0x0000027f, 0x00000001, 0x00050051, 0x00000006, 0x00000283,
    0x0000027f, 0x00000002, 0x00070050, 0x000001e5, 0x00000284, 0x00000281, 0x00000282, 0x00000283, 0x00000273,
    0x00050085, 0x00000006, 0x00000289, 0x0000026b, 0x00000288, 0x00050085, 0x00000006, 0x0000028b, 0x00000289,
    0x00000257, 0x00070050, 0x000001e5, 0x00000292, 0x0000028b, 0x0000028b, 0x0000028b, 0x0000028b, 0x00050083,
    0x00000006, 0x00000295, 0x0000002f, 0x0000028b, 0x0005008e, 0x000001e5, 0x00000296, 0x00000284, 0x00000295,
    0x00050081, 0x000001e5, 0x00000297, 0x00000292, 0x00000296, 0x00050085, 0x00000006, 0x0000029c, 0x0000026b,
    0x00000268, 0x00070050, 0x000001e5, 0x000002a3, 0x0000029c, 0x0000029c, 0x0000029c, 0x0000029c, 0x00050083,
    0x00000006, 0x000002a6, 0x0000002f, 0x0000029c, 0x0005008e, 0x000001e5, 0x000002a7, 0x00000297, 0x000002a6,
    0x00050081, 0x000001e5, 0x000002a8, 0x000002a3, 0x000002a7, 0x00050051, 0x00000006, 0x000002ac, 0x000002a8,
    0x00000003, 0x00050083, 0x00000006, 0x000002ad, 0x0000002f, 0x000002ac, 0x0005008e, 0x000001e5, 0x000002ae,
    0x00000677, 0x000002ad, 0x00050081, 0x000001e5, 0x000002af, 0x000002a8, 0x000002ae, 0x000200f9, 0x0000020e,
    0x000200f8, 0x0000020e, 0x000700f5, 0x000001e5, 0x0000067f, 0x00000677, 0x0000023e, 0x000002af, 0x00000396,
    0x00050080, 0x00000016, 0x000002b1, 0x00000676, 0x000000c9, 0x000200f9, 0x0000020b, 0x000200f8, 0x0000020d,
    0x00050051, 0x00000006, 0x000002b3, 0x00000677, 0x00000003, 0x000500bc, 0x000000ca, 0x000002b4, 0x000002b3,
    0x0000002e, 0x000300f7, 0x000002b6, 0x00000000, 0x000400fa, 0x000002b4, 0x000002b5, 0x000002b6, 0x000200f8,
    0x000002b5, 0x000100fc, 0x000200f8, 0x000002b6, 0x0003003e, 0x000002b9, 0x00000677, 0x000100fd, 0x00010038,
};

struct IconPass {
    VkPipeline pipeline = VK_NULL_HANDLE;
    VkRenderPass built_for = VK_NULL_HANDLE;  // the render pass it was made for (a new swapchain format makes another)
    bool failed = false;
} g_icons;

bool icons_pipeline() {
    if (g_icons.failed) return false;
    if (g_icons.pipeline && g_icons.built_for == g.render_pass) return true;
    VkDevice d = vk_device();
    if (g_icons.pipeline) p_vkDestroyPipeline(d, g_icons.pipeline, nullptr), g_icons.pipeline = VK_NULL_HANDLE;
    VkShaderModule vs = module(kVertex, sizeof kVertex), fs = module(kFragmentIcons, sizeof kFragmentIcons);
    VkPipelineShaderStageCreateInfo stages[2] = {{VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO},
                                                 {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO}};
    stages[0].stage = VK_SHADER_STAGE_VERTEX_BIT, stages[0].module = vs, stages[0].pName = "main";
    stages[1].stage = VK_SHADER_STAGE_FRAGMENT_BIT, stages[1].module = fs, stages[1].pName = "main";
    VkPipelineVertexInputStateCreateInfo vin{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
    ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    VkPipelineViewportStateCreateInfo vp{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
    vp.viewportCount = vp.scissorCount = 1;
    VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rs.polygonMode = VK_POLYGON_MODE_FILL, rs.cullMode = VK_CULL_MODE_NONE, rs.lineWidth = 1;
    VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
    ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
    VkPipelineColorBlendAttachmentState blend{};
    blend.blendEnable = VK_TRUE;  // premultiplied colour over the picture; the target's alpha stays 1
    blend.srcColorBlendFactor = VK_BLEND_FACTOR_ONE, blend.dstColorBlendFactor = VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA;
    blend.colorBlendOp = VK_BLEND_OP_ADD;
    blend.srcAlphaBlendFactor = VK_BLEND_FACTOR_ZERO, blend.dstAlphaBlendFactor = VK_BLEND_FACTOR_ONE;
    blend.alphaBlendOp = VK_BLEND_OP_ADD;
    blend.colorWriteMask = 0xF;
    VkPipelineColorBlendStateCreateInfo cb{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    cb.attachmentCount = 1, cb.pAttachments = &blend;
    VkDynamicState dyn[2] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
    VkPipelineDynamicStateCreateInfo ds{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO};
    ds.dynamicStateCount = 2, ds.pDynamicStates = dyn;
    VkGraphicsPipelineCreateInfo gp{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
    gp.stageCount = 2, gp.pStages = stages;
    gp.pVertexInputState = &vin, gp.pInputAssemblyState = &ia, gp.pViewportState = &vp;
    gp.pRasterizationState = &rs, gp.pMultisampleState = &ms, gp.pColorBlendState = &cb, gp.pDynamicState = &ds;
    gp.layout = g.layout, gp.renderPass = g.render_pass;
    VkResult r = vs && fs ? p_vkCreateGraphicsPipelines(d, VK_NULL_HANDLE, 1, &gp, nullptr, &g_icons.pipeline)
                          : VK_ERROR_INITIALIZATION_FAILED;
    if (vs) p_vkDestroyShaderModule(d, vs, nullptr);
    if (fs) p_vkDestroyShaderModule(d, fs, nullptr);
    if (r != VK_SUCCESS) {
        log("nvn/vk: touch buttons: pipeline failed (%d): not drawn", int(r));
        g_icons.pipeline = VK_NULL_HANDLE, g_icons.failed = true;
        return false;
    }
    g_icons.built_for = g.render_pass;
    return true;
}

// Inside the open render pass, after the picture. base: the picture pass's push constants (rot, off, box); tw, th: the
// upright target's size.
void icons_record(VkCommandBuffer cb, GpuImage& src, const Push& base, float tw, float th) {
    if (!plat::overlay_icons || tw < 1 || th < 1) return;
    plat::OverlayIcon icons[kIconMax];
    const size_t n = std::min(plat::overlay_icons(icons, kIconMax, base.box, tw / th), kIconMax);
    if (!n || !icons_pipeline()) return;
    Upload ubo = upload_alloc(sizeof(float) * 8 * kIconMax, 256);
    std::memset(ubo.ptr, 0, sizeof(float) * 8 * kIconMax);
    auto* dst = reinterpret_cast<float*>(ubo.ptr);
    for (size_t k = 0; k < n; k++) {
        float* v = dst + 8 * k;
        v[0] = icons[k].x, v[1] = icons[k].y, v[2] = icons[k].r, v[3] = icons[k].alpha;
        v[4] = float(icons[k].icon), v[5] = icons[k].lit;
    }
    VkDescriptorSet set = descriptor_set(g.set_layout);  // binding 0 unused by the shader, but the layout has it
    VkDescriptorImageInfo ii{g.sampler, src.view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
    VkDescriptorBufferInfo bi{ubo.buffer, ubo.offset, sizeof(float) * 8 * kIconMax};
    VkWriteDescriptorSet w[2] = {{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}, {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}};
    w[0].dstSet = set, w[0].descriptorCount = 1, w[0].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    w[0].pImageInfo = &ii;
    w[1].dstSet = set, w[1].dstBinding = 1, w[1].descriptorCount = 1, w[1].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
    w[1].pBufferInfo = &bi;
    p_vkUpdateDescriptorSets(vk_device(), 2, w, 0, nullptr);
    Push p = base;
    p.off[2] = float(n), p.off[3] = tw / th, p.crop[0] = th;
    p_vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_icons.pipeline);
    p_vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, g.layout, 0, 1, &set, 0, nullptr);
    p_vkCmdPushConstants(cb, g.layout, VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof p, &p);
    // upright uv -> host uv: the rotation of the shader is orthonormal, its inverse is its transpose
    auto host = [&](float ux, float uy, float& hx, float& hy) {
        const float dx = ux - base.off[0], dy = uy - base.off[1];
        hx = base.rot[0] * dx + base.rot[1] * dy, hy = base.rot[2] * dx + base.rot[3] * dy;
    };
    const float ew = float(g.extent.width), eh = float(g.extent.height);
    for (size_t k = 0; k < n; k++) {
        const float ry = icons[k].r * 1.1f, rx = ry * th / tw;
        float ax, ay, bx, by;
        host(icons[k].x - rx, icons[k].y - ry, ax, ay);
        host(icons[k].x + rx, icons[k].y + ry, bx, by);
        const float x0 = std::clamp(std::min(ax, bx) * ew - 1, 0.0f, ew), x1 = std::clamp(std::max(ax, bx) * ew + 1, 0.0f, ew);
        const float y0 = std::clamp(std::min(ay, by) * eh - 1, 0.0f, eh), y1 = std::clamp(std::max(ay, by) * eh + 1, 0.0f, eh);
        if (x1 - x0 < 1 || y1 - y0 < 1) continue;
        VkRect2D sc{{int32_t(x0), int32_t(y0)}, {uint32_t(x1 - x0), uint32_t(y1 - y0)}};
        p_vkCmdSetScissor(cb, 0, 1, &sc);
        p_vkCmdDraw(cb, 3, 1, 0, 0);
    }
}

""" + PR_DEF_OLD

PR_DRAW_OLD = """    p_vkCmdDraw(cb, 3, 1, 0, 0);
    p_vkCmdEndRenderPass(cb);
    return true;
}
"""
PR_DRAW_NEW = """    p_vkCmdDraw(cb, 3, 1, 0, 0);
    icons_record(cb, src, p, tw, th);  // AP_TOUCH_MENU: a game's touch buttons over the picture
    p_vkCmdEndRenderPass(cb);
    return true;
}
"""

# ------------------------------------------------------------------------------------------------ hud_glyphs.h/.cpp
HG_H_OLD = """void note_input(Device d);
"""
HG_H_NEW = HG_H_OLD + """
// AP_TOUCH_MENU (apply_touch_menu.py): the HUD knows the help bar's atlas (it tags it; nx_help_bar_visible, nvn_draw.cpp,
// can tell a submenu): false with NX_HUD_GLYPHS=off or without the help_key of the manifest.
bool help_bar_tagged();
"""
HG_C_OLD = """void note_input(Device d) {
"""
HG_C_NEW = """bool help_bar_tagged() {  // AP_TOUCH_MENU (hud_glyphs.h)
    return config().modo != Modo::kOff && !recursos().hashes.empty();
}

""" + HG_C_OLD

# -------------------------------------------------------------------------------------------------- hle_hid_tsuki.cpp
HID = "games/tsukihime_common/hle_hid_tsuki.cpp"
HID_INC_OLD = """#include "hud_glyphs.h"  // AP_HUD_GLYPHS
"""
HID_INC_NEW = HID_INC_OLD + """#include "touch_menu_tsuki.h"  // AP_TOUCH_MENU
"""
HID_FN_OLD = """// Traza: cada boton del mando que cambia (teclado, mando y mouse juntos), para ver que hace el juego con cada uno.
"""
HID_FN_NEW = """#if defined(__ANDROID__)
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

""" + HID_FN_OLD
HID_HOOK_OLD = """as on Windows
#endif
#if defined(__ANDROID__)
    tsuki::keyboard_pad(p);"""
HID_HOOK_NEW = """as on Windows
#endif
#if defined(__ANDROID__)  // AP_TOUCH_MENU
    back_pad(p);        // the system Back
    touch_menu_pad(p);  // the touch menu's buttons
#endif
#if defined(__ANDROID__)
    tsuki::keyboard_pad(p);"""

# --------------------------------------------------------------------------------------------- recomp_tsukihime.ps1
MARK_OLD = r"""    @('both', 'framework\runtime\src\nvn\nvn_upload.cpp', 'AP_HUD_GLYPHS', 'apply_hud_glyphs.py', $false),
"""
MARK_NEW = MARK_OLD + r"""    @('both', 'framework\runtime\src\platform.h', 'AP_TOUCH_MENU', 'apply_touch_menu.py', $false),
    @('both', 'framework\runtime\src\platform_android_input.cpp', 'AP_TOUCH_MENU', 'apply_touch_menu.py', $false),
    @('both', 'framework\runtime\src\nvn\nvn_present.cpp', 'AP_TOUCH_MENU', 'apply_touch_menu.py', $false),
    @('both', 'framework\games\tsukihime_common\hle_hid_tsuki.cpp', 'AP_TOUCH_MENU', 'apply_touch_menu.py', $false),
    @('both', 'framework\games\tsukihime_common\touch_menu_tsuki.cpp', 'AP_TOUCH_MENU', 'touch_menu_tsuki.cpp and touch_menu_tsuki.h (copy them to games\tsukihime_common)', $false),
"""

# ---------------------------------------------------------------------------------------------------------- .gitignore
GI_OLD = """!/framework/games/tsukihime_common/hud_glyphs.h
"""
GI_NEW = GI_OLD + """# AP_TOUCH_MENU: the touch menu of Android (apply_touch_menu.py)
!/framework/games/tsukihime_common/touch_menu_tsuki.cpp
!/framework/games/tsukihime_common/touch_menu_tsuki.h
"""

EDITS = [
    ("runtime/src/platform.h", H_OLD, H_NEW),
    ("runtime/src/touch_layout.cpp", TL_OLD, TL_NEW),
    (IN, IN_STATE_OLD, IN_STATE_NEW),
    (IN, IN_BACK_OLD, IN_BACK_NEW),
    (IN, IN_PTR_OLD, IN_PTR_NEW),
    (IN, IN_FINGERS_OLD, IN_FINGERS_NEW),
    (IN, IN_FN_OLD, IN_FN_NEW),
    (PR, PR_DEF_OLD, PR_DEF_NEW),
    (PR, PR_DRAW_OLD, PR_DRAW_NEW),
    ("games/tsukihime_common/hud_glyphs.h", HG_H_OLD, HG_H_NEW),
    ("games/tsukihime_common/hud_glyphs.cpp", HG_C_OLD, HG_C_NEW),
    (HID, HID_INC_OLD, HID_INC_NEW),
    (HID, HID_FN_OLD, HID_FN_NEW),
    (HID, HID_HOOK_OLD, HID_HOOK_NEW),
    ("../tools/recomp_tsukihime.ps1", MARK_OLD, MARK_NEW),
    ("../.gitignore", GI_OLD, GI_NEW),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
