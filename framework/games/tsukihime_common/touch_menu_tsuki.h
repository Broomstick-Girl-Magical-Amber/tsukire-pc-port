// touch_menu_tsuki.h - the touch menu of Android (AP_TOUCH_MENU, touch_menu_tsuki.cpp).
#pragma once

#include <cstdint>

namespace nx::tsuki::touch_menu {

// What the touch menu asks for: presses so far of its tap buttons (counters that only grow; the reader keeps the last
// values it saw) and whether its hold buttons are held now. hle_hid_tsuki.cpp turns them into pad buttons.
struct State {
    uint32_t menu = 0;  // the system menu (Y)
    uint32_t back = 0;  // back (B in a submenu, Y elsewhere: as the system Back)
    uint32_t mini = 0;  // the mini menu at the top (Up)
    uint32_t history = 0;  // the dialogue log (X)
    uint32_t autoplay = 0;  // auto mode on / off (L)
    bool forward = false;  // fast forward while held (ZR)
    bool rewind = false;   // rewind while held (ZL)
};
void read(State& s);  // Android; elsewhere it is not compiled

}  // namespace nx::tsuki::touch_menu
