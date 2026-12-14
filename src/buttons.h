// ===================================================================
//  BUTTON CONFIGURATION  -  edit this file to customise your deck
// ===================================================================
//  Grid: 4 columns x 3 rows = 12 buttons per page. Add as many pages as you like.
//
//  Each button:  { "Label", "sub-label", COLOUR, ICON, ACTION }
//
//  ICON: I_<material icon name> (browse https://fonts.google.com/icons),
//        or NO_ICON. After adding NEW icon names run:  python tools/make_icons.py
//
//  ACTION:
//    KEYS(mods, key)   tap a shortcut. mods: M_CTRL | M_SHIFT | M_ALT | M_GUI (GUI = Win key)
//                      key: a character like 'c', or KEY_F1..KEY_F24, KEY_ESC, KEY_TAB, KEY_RETURN ...
//    HOLD(mods, key)   key stays held while your finger is on the button (e.g. Tab scoreboard)
//    MEDIA(k)          media key, e.g. KEY_MEDIA_PLAY_PAUSE, KEY_MEDIA_VOLUME_UP ...
//    TEXT("...")       types text. "\n" presses Enter (e.g. "\n/mute all\n" for game chat)
//    SLEEP()           shows the clock & weather screen (screen saver) now
//    PLAYER()          audio player: song, artist and cover of what plays on the PC (needs the manager)
//    PC()              only reports "BTN p i" over USB serial (companion app: open apps/URLs)
//
//  One tap = one keystroke, exactly like a keyboard. No auto-repeat / automation,
//  so it stays within game rules that forbid macros & bots.
// ===================================================================
#pragma once
#include <BleKeyboard.h>
#include "icons.h"

// ACT_APP: open a program on the PC (set up in the Django manager; the deck sends the
// button id over WiFi to the manager, which opens the program)
// ACT_SLEEP: show the clock & weather screen now
enum ActType : uint8_t { ACT_NONE, ACT_KEYS, ACT_HOLD, ACT_MEDIA, ACT_TEXT, ACT_PC, ACT_APP, ACT_SLEEP, ACT_MACRO, ACT_PLAYER, ACT_CLAUDE, ACT_MARKETS, ACT_PROMPT, ACT_MONITOR };

enum : uint8_t { M_CTRL = 1, M_SHIFT = 2, M_ALT = 4, M_GUI = 8 };

struct DeckButton {
  const char*    label;   // main label
  const char*    sub;     // small second line (key hint), may be ""
  uint16_t       color;   // RGB565 background
  const uint8_t* icon;    // 4-bit alpha map from icons.h, or nullptr
  ActType        type;
  uint8_t        mods;
  uint8_t        key;
  const uint8_t* media;
  const char*    text;
};

struct DeckPage {
  const char* name;
  DeckButton  btn[12];
};

#define NO_ICON    nullptr
#define KEYS(m, k) ACT_KEYS,  (uint8_t)(m), (uint8_t)(k), nullptr, nullptr
#define HOLD(m, k) ACT_HOLD,  (uint8_t)(m), (uint8_t)(k), nullptr, nullptr
#define MEDIA(k)   ACT_MEDIA, 0, 0, k, nullptr
#define TEXT(s)    ACT_TEXT,  0, 0, nullptr, s
#define PC()       ACT_PC,    0, 0, nullptr, nullptr
#define SLEEP()    ACT_SLEEP, 0, 0, nullptr, nullptr
#define PLAYER()   ACT_PLAYER, 0, 0, nullptr, nullptr
#define EMPTY      { "", "", 0x0000, nullptr, ACT_NONE, 0, 0, nullptr, nullptr }

// Colours (RGB565)
#define C_RED     0xD8A7
#define C_DKRED   0x9000
#define C_GREEN   0x2E8B
#define C_BLUE    0x2B9F
#define C_NAVY    0x10D2
#define C_PURPLE  0x8A3F
#define C_ORANGE  0xFC60
#define C_TEAL    0x0596
#define C_GREY    0x52AA
#define C_PINK    0xE8EF
#define C_YELLOW  0xC5A0
#define C_GOLD    0xB4C0
#define C_BROWN   0x8A22
#define C_DARK    0x3186

static const DeckPage PAGES[] = {
  // ------------------------------------------------------------------
  //  TIBIA  - bind these keys in Options > Hotkeys / Action Bar
  // ------------------------------------------------------------------
  { "Tibia", {
    { "Heal",    "F1",     C_GREEN,  I_healing,              KEYS(0, KEY_F1) },
    { "Big Heal","F2",     C_GREEN,  I_favorite,             KEYS(0, KEY_F2) },
    { "HP Pot",  "F3",     C_RED,    I_science,              KEYS(0, KEY_F3) },
    { "MP Pot",  "F4",     C_BLUE,   I_science,              KEYS(0, KEY_F4) },
    { "Attack",  "F5",     C_ORANGE, I_bolt,                 KEYS(0, KEY_F5) },
    { "Area",    "F6",     C_ORANGE, I_whatshot,             KEYS(0, KEY_F6) },
    { "Rune",    "F7",     C_PURPLE, I_auto_awesome,         KEYS(0, KEY_F7) },
    { "Haste",   "F8",     C_TEAL,   I_directions_run,       KEYS(0, KEY_F8) },
    { "Shield",  "F9",     C_NAVY,   I_shield,               KEYS(0, KEY_F9) },
    { "Food",    "F10",    C_BROWN,  I_restaurant,           KEYS(0, KEY_F10) },
    { "Stop",    "Esc",    C_GREY,   I_pan_tool,             KEYS(0, KEY_ESC) },
    { "Logout",  "Ctrl+L", C_DKRED,  I_exit_to_app,          KEYS(M_CTRL, 'l') },
  }},
  // ------------------------------------------------------------------
  //  MIRACLE 7.4  - set these in the client hotkey window (F1-F12)
  // ------------------------------------------------------------------
  { "Miracle 7.4", {
    { "UH",      "F1",     C_GREEN,  I_add_box,              KEYS(0, KEY_F1) },
    { "Exura",   "F2",     C_GREEN,  I_favorite_border,      KEYS(0, KEY_F2) },
    { "Vita",    "F3",     C_GREEN,  I_favorite,             KEYS(0, KEY_F3) },
    { "Mana",    "F4",     C_BLUE,   I_water_drop,           KEYS(0, KEY_F4) },
    { "SD",      "F5",     C_DARK,   I_dangerous,            KEYS(0, KEY_F5) },
    { "GFB",     "F6",     C_ORANGE, I_local_fire_department,KEYS(0, KEY_F6) },
    { "Explo",   "F7",     C_ORANGE, I_flare,                KEYS(0, KEY_F7) },
    { "Haste",   "F8",     C_TEAL,   I_directions_run,       KEYS(0, KEY_F8) },
    { "M.Shield","F9",     C_NAVY,   I_shield,               KEYS(0, KEY_F9) },
    { "Food",    "F10",    C_BROWN,  I_restaurant,           KEYS(0, KEY_F10) },
    { "Stop",    "Esc",    C_GREY,   I_pan_tool,             KEYS(0, KEY_ESC) },
    { "Logout",  "Ctrl+L", C_DKRED,  I_exit_to_app,          KEYS(M_CTRL, 'l') },
  }},
  // ------------------------------------------------------------------
  //  LEAGUE OF LEGENDS  - default key bindings
  // ------------------------------------------------------------------
  { "League", {
    { "Recall",  "B",      C_BLUE,   I_home,                 KEYS(0, 'b') },
    { "Shop",    "P",      C_GOLD,   I_shopping_cart,        KEYS(0, 'p') },
    { "Score",   "Tab hold",C_GREY,  I_leaderboard,          HOLD(0, KEY_TAB) },
    { "Cam Lock","Y",      C_TEAL,   I_center_focus_strong,  KEYS(0, 'y') },
    { "Ward",    "4",      C_YELLOW, I_visibility,           KEYS(0, '4') },
    { "Center",  "Space hold",C_TEAL,I_my_location,          HOLD(0, ' ') },
    { "Lvl Ult", "Ctrl+R", C_PURPLE, I_upgrade,              KEYS(M_CTRL, 'r') },
    { "Mute All","chat",   C_DKRED,  I_speaker_notes_off,    TEXT("\n/mute all\n") },
    { "Joke",    "Ctrl+1", C_PINK,   I_sentiment_very_satisfied, KEYS(M_CTRL, '1') },
    { "Taunt",   "Ctrl+2", C_PINK,   I_mood_bad,             KEYS(M_CTRL, '2') },
    { "Dance",   "Ctrl+3", C_PINK,   I_nightlife,            KEYS(M_CTRL, '3') },
    { "Mastery", "Ctrl+6", C_GOLD,   I_military_tech,        KEYS(M_CTRL, '6') },
  }},
  // ------------------------------------------------------------------
  { "Media", {
    { "Play",    "Pause",  C_GREEN,  I_play_arrow,           MEDIA(KEY_MEDIA_PLAY_PAUSE) },
    { "Prev",    "",       C_BLUE,   I_skip_previous,        MEDIA(KEY_MEDIA_PREVIOUS_TRACK) },
    { "Next",    "",       C_BLUE,   I_skip_next,            MEDIA(KEY_MEDIA_NEXT_TRACK) },
    { "Stop",    "",       C_RED,    I_stop,                 MEDIA(KEY_MEDIA_STOP) },
    { "Vol -",   "",       C_TEAL,   I_volume_down,          MEDIA(KEY_MEDIA_VOLUME_DOWN) },
    { "Vol +",   "",       C_TEAL,   I_volume_up,            MEDIA(KEY_MEDIA_VOLUME_UP) },
    { "Mute",    "",       C_ORANGE, I_volume_off,           MEDIA(KEY_MEDIA_MUTE) },
    { "Calc",    "",       C_GREY,   I_calculate,            MEDIA(KEY_MEDIA_CALCULATOR) },
    { "Web",     "",       C_PURPLE, I_public,               MEDIA(KEY_MEDIA_WWW_HOME) },
    { "Mail",    "",       C_PURPLE, I_mail,                 MEDIA(KEY_MEDIA_EMAIL_READER) },
    { "Files",   "Win+E",  C_GREY,   I_folder,               KEYS(M_GUI, 'e') },
    { "Lock",    "Win+L",  C_RED,    I_lock,                 KEYS(M_GUI, 'l') },
  }},
  { "Windows", {
    { "Copy",    "Ctrl+C", C_BLUE,   I_content_copy,         KEYS(M_CTRL, 'c') },
    { "Paste",   "Ctrl+V", C_BLUE,   I_content_paste,        KEYS(M_CTRL, 'v') },
    { "Undo",    "Ctrl+Z", C_GREY,   I_undo,                 KEYS(M_CTRL, 'z') },
    { "Redo",    "Ctrl+Y", C_GREY,   I_redo,                 KEYS(M_CTRL, 'y') },
    { "Snip",    "Win+Shift+S", C_PURPLE, I_crop,            KEYS(M_GUI | M_SHIFT, 's') },
    { "TaskMgr", "",       C_RED,    I_memory,               KEYS(M_CTRL | M_SHIFT, KEY_ESC) },
    { "Desktop", "Win+D",  C_TEAL,   I_desktop_windows,      KEYS(M_GUI, 'd') },
    { "Tasks",   "Win+Tab",C_TEAL,   I_layers,               KEYS(M_GUI, KEY_TAB) },
    { "Mic",     "Teams",  C_ORANGE, I_mic_off,              KEYS(M_CTRL | M_SHIFT, 'm') },
    { "Cam",     "Teams",  C_ORANGE, I_videocam_off,         KEYS(M_CTRL | M_SHIFT, 'o') },
    { "Mute",    "Discord",C_PINK,   I_headset_off,          KEYS(M_CTRL | M_SHIFT, 'm') },
    { "Settings","Win+I",  C_GREY,   I_settings,             KEYS(M_GUI, 'i') },
  }},
  { "OBS / Macros", {
    { "Scene 1", "F13",    C_PURPLE, I_filter_1,             KEYS(0, KEY_F13) },
    { "Scene 2", "F14",    C_PURPLE, I_filter_2,             KEYS(0, KEY_F14) },
    { "Scene 3", "F15",    C_PURPLE, I_filter_3,             KEYS(0, KEY_F15) },
    { "REC",     "F16",    C_RED,    I_fiber_manual_record,  KEYS(0, KEY_F16) },
    { "Stream",  "F17",    C_RED,    I_cast,                 KEYS(0, KEY_F17) },
    { "Mic",     "F18",    C_ORANGE, I_mic,                  KEYS(0, KEY_F18) },
    { "F19",     "",       C_DARK,   I_keyboard,             KEYS(0, KEY_F19) },
    { "F20",     "",       C_DARK,   I_keyboard,             KEYS(0, KEY_F20) },
    { "Email",   "type",   C_GREEN,  I_alternate_email,      TEXT("me@example.com") },
    { "Browser", "PC app", C_YELLOW, I_language,             PC() },
    { "Code",    "PC app", C_YELLOW, I_code,                 PC() },
    { "Music",   "PC app", C_YELLOW, I_music_note,           PC() },
  }},
};

static const int NUM_PAGES = sizeof(PAGES) / sizeof(PAGES[0]);
