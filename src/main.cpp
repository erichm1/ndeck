// ESP32-2432S028R (Cheap Yellow Display) Stream Deck
//  - 320x240 ILI9341 display, XPT2046 resistive touch
//  - Acts as a Bluetooth keyboard ("NDeck") -> works with no PC software
//  - WiFi: joins your network (setup via its own "NDeck" access point) and
//    exposes an HTTP API used by the Django manager (server/) to push buttons & icons
//  - Every press is also printed on USB serial ("BTN <page> <index> <label>")
//  - "Program" buttons ask the manager on the PC (over WiFi) to open an app
//  - After a few idle minutes it shows a clock & weather screen (Open-Meteo, no API key)
#include <Arduino.h>
#include <SPI.h>
#include <TFT_eSPI.h>
#include <XPT2046_Touchscreen.h>
#include <BleKeyboard.h>
#include <NimBLEDevice.h>    // NimBLE (USE_NIMBLE): far less RAM than Bluedroid
#include <esp_bt.h>
#include <WiFi.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <LittleFS.h>
#include <SD.h>             // the microSD (TF) card: sd_diskio + FatFs, used directly (see microSD)
#include "sd_diskio.h"
#include "ff.h"
#include <ArduinoJson.h>
#include <Preferences.h>
#include <esp_ota_ops.h>
#include <esp_wifi.h>
#include "photo_fx.h"
#define DWORD JD_DWORD       // ff.h (the SD card) has its own
#include <esp32/rom/tjpgd.h>  // the JPEG decoder in the ROM (photos on the standby screen)
#undef DWORD
// by their own names in the ROM: the linker would take "jd_decomp" from the camera library (5 KB, another version)
extern "C" JRESULT esp_rom_tjpgd_prepare(JDEC*, UINT (*)(JDEC*, BYTE*, UINT), void*, UINT, void*);
extern "C" JRESULT esp_rom_tjpgd_decomp(JDEC*, UINT (*)(JDEC*, void*, JRECT*), BYTE);
#include <Update.h>
#include <time.h>
#include <vector>
#include <deque>
#include <new>
#include "buttons.h"
#include "fonts_hd.h"     // anti-aliased Noto Sans for the HD theme (tools/make_vlw.py)
#include "wifi_config.h"

#define FW_VERSION "10.11.0"  // x-release-please-version (set by the release; see CONTRIBUTING.md)

// ---------------- Pins (CYD) ----------------
#define XPT_IRQ   36
#define XPT_MOSI  32
#define XPT_MISO  39
#define XPT_CLK   25
#define XPT_CS    33
#define PIN_BL    21
#define LED_R     4    // RGB LED is active LOW
#define LED_G     16
#define LED_B     17

// Touch calibration (raw -> screen). Adjust if taps land off-target:
// open the serial monitor, tap the corners and read the "touch x= y=" values printed.
#define TS_MINX 200
#define TS_MAXX 3700
#define TS_MINY 240
#define TS_MAXY 3800

// ---------------- Layout ----------------
static const int SCR_W = 320, SCR_H = 240;
static const int BAR_H = 28;
static const int COLS = 4, ROWS = 3;
static const int CELL_W = SCR_W / COLS;              // 80
static const int CELL_H = (SCR_H - BAR_H) / ROWS;    // 70
static const int PAD = 3;

static const uint32_t DIM_AFTER_MS = 60000;   // dim backlight after 1 min idle (only when the clock screen is off)
static const uint8_t  BL_DIM = 15;

// Colours
static const uint16_t BAR_BG  = 0x18E3;
static const uint16_t CARD_BG = 0x2124;
static const uint16_t TXT_DIM = 0x9CF3;
static const uint16_t GEAR_COL = 0x8C51;   // settings gear: always grey (#8c8c8c, readable on the dark and the E-ink bar)
static const uint16_t OK_COL  = 0x2FE6;   // green
static const uint16_t BAD_COL = 0xF8C3;   // red
static const uint16_t MACRO_ON_COL = 0xE249;   // #e5484d: a macro is running (its key + "M" in the bar)
static const uint16_t MACRO_DEEP_COL = 0x78A3; // #7a1418: the "M" tile's fill at the low point of its pulse

// The panel, with every text in smooth (anti-aliased) Noto Sans. The code asks for the built-in
// bitmap fonts by number (1, 2, 4, 6, 7); here each number gets the smooth font of about the same
// size (src/fonts_hd.h), loaded once and kept until another one is needed. Text with a background
// colour fills its box like the bitmap fonts did (text drawn over old text replaces it), and its
// edges are blended with that colour.
class DeckTFT : public TFT_eSPI {
 public:
  using TFT_eSPI::setTextColor;
  using TFT_eSPI::textWidth;
  // a smooth font from fonts_hd.h (nothing happens when it is the one loaded already)
  void useFont(const uint8_t* f) {
    if (fontLoaded && cur == f) return;
    if (fontLoaded) unloadFont();
    loadFont(f);
    cur = f;
  }
  const uint8_t* cur = nullptr;                       // the smooth font loaded last
  static const uint8_t* smoothFor(uint8_t n) {
    switch (n) {
      case 1: return UI_SMALL;
      case 4: return HD_BIG;
      case 6: case 7: return UI_CLOCK;
      default: return UI_TEXT;
    }
  }
  void setTextFont(uint8_t n) { fontNum = n; useFont(smoothFor(n)); }
  // a background colour: the text box is filled with it (like the bitmap fonts); the callback that
  // gives the colour under each pixel (clockText over a wallpaper) is for one text only
  void setTextColor(uint16_t c, uint16_t bg, bool fill = true) { setCallback(nullptr); TFT_eSPI::setTextColor(c, bg, fill); }
  // no background: only the glyphs are drawn (never a box: the fill of an earlier text doesn't carry over)
  void setTextColor(uint16_t c) { setCallback(nullptr); TFT_eSPI::setTextColor(c, c, false); }
  int16_t textWidth(const String& s, uint8_t n) { uint8_t was = fontNum; setTextFont(n); int16_t w = textWidth(s); setTextFont(was); return w; }
  int16_t textWidth(const char* s, uint8_t n) { return textWidth(String(s), n); }
  uint8_t fontNum = 2;                                // the font number asked for last

  // While off is set, everything drawn goes into that canvas (its top-left is panel offX, offY) and
  // nothing reaches the panel: see offscreen(). The library draws every shape and text with these.
  TFT_eSprite* off = nullptr;
  int offX = 0, offY = 0;
  using TFT_eSPI::drawPixel;
  bool away(int x, int y, int w, int h) {             // nothing of this area is on the canvas
    return off && (x >= offX + off->width() || y >= offY + off->height() || x + w <= offX || y + h <= offY);
  }
  void drawPixel(int32_t x, int32_t y, uint32_t c) override {
    if (off) off->drawPixel(x - offX, y - offY, c); else TFT_eSPI::drawPixel(x, y, c);
  }
  void drawLine(int32_t x0, int32_t y0, int32_t x1, int32_t y1, uint32_t c) override {
    if (off) off->drawLine(x0 - offX, y0 - offY, x1 - offX, y1 - offY, c); else TFT_eSPI::drawLine(x0, y0, x1, y1, c);
  }
  void drawFastVLine(int32_t x, int32_t y, int32_t h, uint32_t c) override {
    if (off) off->drawFastVLine(x - offX, y - offY, h, c); else TFT_eSPI::drawFastVLine(x, y, h, c);
  }
  void drawFastHLine(int32_t x, int32_t y, int32_t w, uint32_t c) override {
    if (off) off->drawFastHLine(x - offX, y - offY, w, c); else TFT_eSPI::drawFastHLine(x, y, w, c);
  }
  void fillRect(int32_t x, int32_t y, int32_t w, int32_t h, uint32_t c) override {
    if (off) off->fillRect(x - offX, y - offY, w, h, c); else TFT_eSPI::fillRect(x, y, w, h, c);
  }
  uint16_t readPixel(int32_t x, int32_t y) override {
    return off ? off->readPixel(x - offX, y - offY) : TFT_eSPI::readPixel(x, y);
  }
  // drawWideLine() sends runs of pixels: one by one into the canvas, which clips them
  void setWindow(int32_t x0, int32_t y0, int32_t x1, int32_t y1) override {
    if (off) { winX = x0; winY = y0; } else TFT_eSPI::setWindow(x0, y0, x1, y1);
  }
  void pushColor(uint16_t c) override {
    if (off) off->drawPixel(winX++ - offX, winY - offY, c); else TFT_eSPI::pushColor(c);
  }
  void pushImage(int32_t x, int32_t y, int32_t w, int32_t h, uint16_t* d) {
    if (off) off->pushImage(x - offX, y - offY, w, h, d); else TFT_eSPI::pushImage(x, y, w, h, d);
  }
 private:
  int32_t winX = 0, winY = 0;
};
DeckTFT tft;
SPIClass touchSPI(VSPI);
XPT2046_Touchscreen ts(XPT_CS, XPT_IRQ);
BleKeyboard ble("NDeck", "DIY", 100);
Preferences prefs;
// The Arduino WebServer, made safe for a deck that is short of RAM. Reading a multipart upload
// (a sync's icons and config) it allocates ~1 KB of form arguments and a 1.4 KB HTTPUpload; when
// the WiFi buffers hold the free RAM right then, operator new threw and the deck aborted.
// Now that request is dropped (the manager asks again) and the deck goes on.
// Logged when an allocation fails: how much was asked for (RAM is tight with BLE + WiFi).
void allocFailed(size_t size, uint32_t caps, const char* fn) {
  ets_printf("RAM: %u bytes asked by %s, free %u, largest %u\n", (unsigned)size, fn ? fn : "?",
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_8BIT), (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_8BIT));
}
class DeckServer : public WebServer {
 public:
  using WebServer::WebServer;
  void serve() {
    // The form arguments of the last request are no longer needed: free them now (a ~1 KB block
    // less at rest, and a failed new[] can't leave a freed pointer behind for the next form).
    if (_postArgs) { delete[] _postArgs; _postArgs = nullptr; _postArgsLen = 0; }
    try {
      handleClient();
    } catch (const std::bad_alloc&) {
      Serial.printf("web: out of RAM in a request (free %u, largest %u): dropped\n", ESP.getFreeHeap(), ESP.getMaxAllocHeap());
      _currentClient.stop();
      _currentClient = WiFiClient();
      _currentUpload.reset();
      _currentStatus = HC_NONE;
    }
  }
};
DeckServer server(80);
DNSServer dns;

// ---------------- Runtime button model ----------------
// Filled either from buttons.h (built-in) or from /config.json pushed by the manager.
struct RtButton {
  String label, sub, text, iconFile;   // iconFile: name in /icons on LittleFS
  int32_t packOff = -1;                // where its icon starts in /icons.pack (-1 = not packed)
  uint16_t color = 0;
  uint8_t type = ACT_NONE, mods = 0, key = 0;
  uint8_t media[2] = {0, 0};
  uint32_t id = 0;                     // manager's button id (program buttons)
  bool hideText = false;               // show only the icon (this button)
  uint8_t rep = 1;                     // macro: play it this many times
  uint8_t mmode = 0;                   // macro play mode: MM_ONCE.. (see the macro player)
  uint16_t seqPos = 0;                 // macro, sequence mode: where the next press continues
  std::vector<uint32_t> macro;         // macro steps: op << 24 | value (see macroTick)
  const uint8_t* romIcon = nullptr;    // built-in icon from icons.h
};
struct RtPage {
  String name;
  RtButton btn[12];
};
// a deque: each page is its own ~1.3 KB block, so a new config never needs one big free block
// for all pages (RAM is fragmented with BLE + WiFi; a failed vector resize aborted the deck)
std::deque<RtPage> pages;
bool customConfig = false;
bool fsOk = false;

// ---------------- State ----------------
int  page = 0;
bool inSettings = false;
bool lastConnected = false;
bool wasTouched = false;
int  pressedIdx = -1;
uint32_t lastActivity = 0;
bool dimmed = false;
int  brightnessPct = 100;    // 10..100, saved in flash
bool screenFlip = false;     // the screen turned 180 degrees (USB on the left), saved in flash
int  wifiLevel = -1;         // -1 no network configured, 0 disconnected, 1..4 signal bars

String staSsid, staPass, apiKey;
bool apActive = false, mdnsStarted = false;
uint32_t staStart = 0;

bool idleMode = false;       // clock & weather screen is showing
uint32_t toastUntil = 0;     // a message covers the top bar until then
#ifndef DECK_TFT_INVERT
#define DECK_TFT_INVERT 1
#endif
bool tftInvert = DECK_TFT_INVERT;   // panel colour inversion (see setup)

// NDeck lock: the deck works only while someone is logged in to NUI.os (see lockTick).
// DECK_LOCK=0 in .env builds a deck without it.
#ifndef DECK_LOCK
#define DECK_LOCK 1
#endif
static const bool LOCK_ON = DECK_LOCK;
bool locked = DECK_LOCK;      // locked until the manager says someone is logged in

// ---------------- Service stats (GET /api/services, listed in the manager's Device tab) ----------------
// Each service counts its runs and keeps when it last ran and how it went (HTTP status, <0 = error).
enum : uint8_t { SV_API, SV_WEB, SV_WEATHER, SV_STOCKS, SV_NOWPLAYING, SV_COVER, SV_LAUNCH, SV_PCMEDIA,
                 SV_NTP, SV_MDNS, SV_BLE_KEYS, SV_BLE_MEDIA, SV_BLE_TEXT, SV_MACRO, SV_TOUCH, SV_SERIAL, SV_CLAUDE,
                 SV_LOCK, SV_COUNT };
static const char* SV_IDS[SV_COUNT] = {"api", "web", "weather", "stocks", "nowplaying", "cover", "launch", "pcmedia",
                                       "ntp", "mdns", "ble_keys", "ble_media", "ble_text", "macro", "touch", "serial",
                                       "claude", "lock"};
struct SvcStat { uint32_t at = 0, count = 0; int16_t code = 0; };
SvcStat svc[SV_COUNT];
void svcHit(uint8_t i, int code = 0) {   // also called from download tasks: a torn read only skews one number
  svc[i].at = millis() | 1;
  svc[i].count++;
  svc[i].code = code;
}

// ---- Settings synced from the manager (config.json) ----
String pcUrl;                // http://<pc>:8000 - where program buttons are sent
String cfgPc;                // ...as the last sync wrote it (NUI.os may have told a newer one since: handleLock)
uint32_t bootInit = 0, bootReady = 0, bootJoin = 0, bootLink = 0, bootWifi = 0, bootNui = 0, bootKeys = 0;   // ms after the start (GET /api/info, "boot")
uint32_t lockLost = 0;       // how often NUI.os stopped answering since the start
int    idleMinutes = 5;      // clock & weather after this many minutes without a touch (0 = off)
bool   hasLocation = false;
float  wLat = 0, wLon = 0;
String wCity;
bool   wFahrenheit = false;
long   tzOffset = 0;         // seconds east of UTC (from the manager, then from the weather service)
bool   weatherDue = true;    // download the forecast at the next chance
bool   stocksOn = false;     // stock charts on the idle screen (prices come through the manager)
String stocksKey;            // symbols + range from the manager: refetch only when they change
bool   stocksDue = true;
bool   musicOnIdle = true;   // clock screen shows what plays on the PC (through the manager)
bool   claudeOn = false;     // clock screen shows Claude Code usage on the PC (through the manager)
bool   claudeDue = true;
volatile bool claudeBusy = false, claudeReady = false;   // a Claude usage download is running
volatile bool lockBusy = false, lockReady = false;       // a lock check (GET /api/board/lock/) is running
struct LockInfo { char os[21] = "";                                       // the system NUI.os runs on
                  bool l = true; char u[17] = ""; char c[8] = ""; char cu[17] = ""; uint16_t ct = 0; char a = 0;
                  bool v = false; char vc[8] = ""; uint16_t vt = 0;      // v: a Vault is open; vc: its 2FA code to show
                  uint16_t vk = 0; char vu[17] = ""; uint32_t vn = 0;
                  bool m = false; uint8_t vp = 0;
                  float la = 0, lo = 0; uint32_t g = 0; };   // g: this PC's position (its map's version), la / lo   // vp: the code/keypad is for 1 Trading, 2 Prompts (0 the Vault)                    // m: music is playing on the PC (purple note)  // vk: open the keypad (s left); vu: who asked;
                                                                          // vn: the request's number
bool vaultOn = false;                                     // the manager's Vault is open (not shown on the deck)
bool musicOn = false;                                     // a player on the PC is playing: purple note (bar)
uint8_t vaultKind = 0;                                   // the code/keypad opens 0 the Vault, 1 Trading, 2 Prompts
const char* vaultName() { return vaultKind == 1 ? "Trading" : vaultKind == 2 ? "Prompts" : "Vault"; }
char vaultCode[8] = "";                                   // the Vault's 2FA code to show ("" = none)
uint32_t vaultCodeUntil = 0;
bool vaultCodeMode = false;                               // the "Vault code" screen is showing
bool vaultPadMode = false;                                // the Vault keypad is showing (a code shown on the PC)
char pwText[16] = "";                                     // a generated password on screen ("" = none; wiped after)
uint32_t pwUntil = 0;
bool pwMode = false;                                      // the "Password" screen is showing (POST /api/password)
char appsOn = 0;                                          // the apps using the deck: 'D' web panel, 'P' phone, 'B' both
void drawAppsIcon();
char pcOs[21] = "";                                       // the badge on the About screen ("": not heard yet)
LockInfo lockNew;                                         // the state a lock check (or a sync) brought
uint32_t otaSlotSize();                                   // firmware update over WiFi (see otaTask)
bool optimizeOn = false;                                   // the manager's Optimize ("opt"): few pages, E-ink only
String cfgHash;                                            // Optimize: the manager's hash of the config ("h"), in GET /api/icons
bool cfgLive = false;                                     // parseConfig is reading a config that a sync just sent
extern String wpWant[2];
extern volatile bool wpBusy;
extern volatile int wpHttp;
extern uint8_t wpFails;
extern uint32_t wpRetryAt;
extern bool wpWantKnown;
extern volatile uint8_t lockFails;
extern volatile uint32_t lockStarts, lockEnds;
extern uint32_t lockLast;
extern uint32_t lockOkAt;
extern volatile int lockHttp;
bool   matrixOn = false;     // clock screen: Matrix screen saver after the last card
uint8_t matrixSlots = 2;     // ... for this many card turns of 10 s (the manager's 30 s, 1 min, 3 min)
enum : uint8_t { SV_NONE, SV_PHOTO, SV_MATRIX };
uint8_t saver = SV_NONE;     // what covers the clock screen now: a photo or the Matrix

// Photos on the standby screen (see "Photos" below): what the last sync asked for
static const int PH_MAX = 12;
enum : uint8_t { PH_MISSING, PH_STORED, PH_SKIP };           // SKIP: no room, or the manager hasn't got it
struct Photo { char id[14]; uint16_t size; uint8_t st; };
Photo ph[PH_MAX];
uint8_t phN = 0, phMode = 0, phSlots = 3, phFx = 0;          // mode 1: in turn with the clock, 2: photos only; phFx: FX_
bool phStale = true;                                         // the list changed: look at what is on flash
int phStored() { int n = 0; for (int i = 0; i < phN; i++) n += ph[i].st == PH_STORED; return n; }
bool   playerMode = false;   // the full-screen audio player is showing
bool   claudeMode = false;
bool   monView = false;     // claudeMode shows the Monitor instead (it shares the Claude view's ways out)
volatile bool monBusy = false;
extern bool prMode;                                     // the Prompt view (keyboard, the local AI's answer)
extern bool posShow;                                    // the clock screen shows this PC's position and a minimap
extern bool mktMode;                                   // the Markets view (a stock and paper trades)   // the full-screen Claude Code usage view is showing
uint8_t autoPlayerMin = 4;   // music playing and no touch for N minutes: show the player (0 = never)
bool   playerAuto = false;   // the player was opened by that timer (it closes when the music stops)
volatile bool trackBusy = false;   // a now-playing download is running (see Audio player)
bool netMode = false;         // Network screen (Settings > WiFi / Bluetooth row)
bool aboutMode = false;       // About NDeck screen (Settings > About)
bool lockMode = false;        // the lock screen shows (nobody is logged in to the manager)
bool lockNet = false;         // still locked: the network list (or a WiFi's password) opened from the lock screen
void enterLock();
bool flashScreenOn = false;   // "Updating firmware" / "Update complete" fills the screen (drawFlashScreen)
bool deckHidden() { return idleMode || playerMode || netMode || aboutMode || claudeMode || mktMode || prMode || lockMode || flashScreenOn || vaultCodeMode || vaultPadMode || pwMode; }   // the deck's top bar is not on screen
bool   iconsOnly = false;    // hide the text of every button that has an icon
uint8_t keyAlpha = 255;      // key faces over the keys wallpaper: 255 solid, less shows the wallpaper through
enum : uint8_t { TH_CLASSIC, TH_NEON, TH_GLOSSY, TH_LIGHT, TH_EINK, TH_HD, TH_COUNT };
static const char* THEME_NAMES[TH_COUNT] = {"Classic", "Neon", "Glossy", "Light", "E-ink", "HD"};
uint8_t theme = TH_CLASSIC;  // button theme (see drawButton)

void resetSyncedSettings() {
  pcUrl = ""; idleMinutes = 5; hasLocation = false; wCity = ""; wFahrenheit = false; iconsOnly = false; theme = 0; keyAlpha = 255; optimizeOn = false;
  weatherDue = true; stocksOn = false; stocksDue = true; musicOnIdle = true; autoPlayerMin = 4; claudeOn = false; matrixOn = false; matrixSlots = 2;
  phN = phMode = 0; phStale = true;
}

// ---------------- Helpers ----------------
void setLed(bool r, bool g, bool b) {
  digitalWrite(LED_R, !r);
  digitalWrite(LED_G, !g);
  digitalWrite(LED_B, !b);
}

void setBacklight(uint8_t v) { ledcWrite(0, v); }
uint8_t fullBacklight() { return (uint8_t)(brightnessPct * 255 / 100); }

uint16_t darken(uint16_t c) {
  uint8_t r = (c >> 11) & 0x1F, g = (c >> 5) & 0x3F, b = c & 0x1F;
  return ((r / 3) << 11) | ((g / 3) << 5) | (b / 3);
}

// mix two RGB565 colours, a = 0..15 (0 = all bg, 15 = all fg)
uint16_t blend(uint16_t fg, uint16_t bg, uint8_t a) {
  if (a == 0) return bg;
  if (a >= 15) return fg;
  uint16_t r = (((fg >> 11) & 0x1F) * a + ((bg >> 11) & 0x1F) * (15 - a)) / 15;
  uint16_t g = (((fg >> 5) & 0x3F) * a + ((bg >> 5) & 0x3F) * (15 - a)) / 15;
  uint16_t b = ((fg & 0x1F) * a + (bg & 0x1F) * (15 - a)) / 15;
  return (r << 11) | (g << 5) | b;
}

// ---- Colour helpers. The CYD panel is RGB565 (5 bits red, 6 green, 5 blue): all maths is done
// in that format so every colour we make is one the panel shows exactly. ----
// mix a and b: t = 0 -> b, 255 -> a
uint16_t mix(uint16_t a, uint16_t b, uint8_t t) {
  uint16_t r = (((a >> 11) & 0x1F) * t + ((b >> 11) & 0x1F) * (255 - t) + 127) / 255;
  uint16_t g = (((a >> 5) & 0x3F) * t + ((b >> 5) & 0x3F) * (255 - t) + 127) / 255;
  uint16_t bl = ((a & 0x1F) * t + (b & 0x1F) * (255 - t) + 127) / 255;
  return (r << 11) | (g << 5) | bl;
}
// perceived brightness 0..255
uint8_t luma(uint16_t c) {
  uint32_t r = ((c >> 11) & 0x1F) * 255 / 31, g = ((c >> 5) & 0x3F) * 255 / 63, b = (c & 0x1F) * 255 / 31;
  return (r * 77 + g * 150 + b * 29) >> 8;
}
// readable text/icon colour on top of c: white on dark/saturated colours, near-black on light ones
uint16_t onColor(uint16_t c) { return luma(c) > 165 ? 0x18E3 : TFT_WHITE; }
// lift dark colours (they crush to black on the TN panel) / deepen light ones (invisible on white)
uint16_t atLeast(uint16_t c, uint8_t y) { for (int i = 0; i < 8 && luma(c) < y; i++) c = mix(TFT_WHITE, c, 48); return c; }
uint16_t atMost(uint16_t c, uint8_t y)  { for (int i = 0; i < 8 && luma(c) > y; i++) c = mix(TFT_BLACK, c, 48); return c; }

// Background behind an icon or text: flat, a 3-stop vertical gradient, and an optional
// coloured strip at the bottom. at(y) gives the colour of screen row y.
struct Face {
  uint16_t top, mid, bot;
  int y0 = 0, h = 1;
  int stripY = 10000;
  uint16_t strip = 0;
  static Face flat(uint16_t c) { Face f; f.top = f.mid = f.bot = c; return f; }
  uint16_t at(int y) const {
    if (y >= stripY) return strip;
    if (top == mid && mid == bot) return mid;
    int t = constrain((y - y0) * 256 / h, 0, 255);
    return t < 128 ? mix(mid, top, t * 2) : mix(bot, mid, (t - 128) * 2);
  }
};

// see-through keys (glass): set while a key is drawn over the keys wallpaper, see glassOn()
bool glassKey = false;
uint16_t glassPx(int x, int y, uint16_t face);
// the key canvas while a key is put together off screen (see drawButtonBody): icons and text go
// into it, at panel x, y minus its top-left kcX, kcY. nullptr: they go straight to the panel.
TFT_eSprite* kc = nullptr;
int kcX = 0, kcY = 0;

// ---------------- Icon engine ----------------
// Sources: built-in icons (icons.h: 28px, 4-bit alpha) or icon files pushed by the manager:
//   byte 0 = type: 1 = mono: 4-bit alpha, 2 pixels per byte, row by row (tinted with fg)
//                  2 = colour, old format (28px only): all RGB565 pixels, then 8-bit alpha
//                  3 = colour, row by row: the row's RGB565 pixels, then its 4-bit alpha
//   byte 1, 2 = width, height (28 or 56, square)
// Drawn at 28px (normal keys) or 56px (icons only). A 56px source is scaled down by averaging
// 2x2 pixels (crisp anti-aliasing); a 28px source is scaled up bilinearly (smooth, not blocky).
// Rows are read from flash on demand (no big RAM buffer) and blended against the Face row by
// row, so icons sit cleanly on gradients and strips.
static const int ICON_MAX = ICON_SIZE * 2;
struct IconSrc {
  const uint8_t* rom = nullptr;
  uint8_t* buf = nullptr;             // whole icon in RAM (one flash read), or
  fs::File own;                       // an icon file of its own
  fs::File* file = nullptr;           // file read from (own or the icon pack), row by row if RAM is short
  uint32_t base = 0;                  // where the icon starts in that file
  uint8_t type = 0;
  int size = 0;                       // 0 = nothing loaded
  int cached[2] = {-1, -1};           // source rows held in a[] / c[]
  uint8_t a[2][ICON_MAX];             // alpha 0..15
  uint16_t c[2][ICON_MAX];            // colour (picture icons)
  bool picture() const { return type == 2 || type == 3; }
};
static IconSrc ico;
bool dmaOk = false;                   // TFT DMA available (set in setup)

fs::File packFile;                    // /icons.pack, kept open (see packBuild)

void iconClose() {
  if (ico.own) ico.own.close();
  ico.file = nullptr;
  free(ico.buf);
  ico.buf = nullptr;
  ico.rom = nullptr;
  ico.size = 0;
  ico.cached[0] = ico.cached[1] = -1;
}

void loadIcon(const uint8_t* icon) {  // built-in 28px icon
  iconClose();
  ico.rom = icon;
  ico.type = 1;
  ico.size = ICON_SIZE;
}

// icon at offset base of file f: check the header, then read it into RAM in one go
bool iconOpenAt(fs::File& f, uint32_t base) {
  uint8_t h[3];
  f.seek(base);
  if (f.read(h, 3) == 3) {
    int n = h[1];
    size_t need = h[0] == 1 ? n * n / 2 : h[0] == 2 ? n * n * 3 : n * n * 5 / 2;
    bool sizeOk = h[1] == h[2] && (n == ICON_SIZE || n == ICON_MAX) && (h[0] != 2 || n == ICON_SIZE);
    if (h[0] >= 1 && h[0] <= 3 && sizeOk && f.size() >= base + 3 + need) {
      ico.file = &f;
      ico.base = base;
      ico.type = h[0];
      ico.size = n;
      ico.buf = (uint8_t*)malloc(need);
      if (ico.buf && f.read(ico.buf, need) != need) { free(ico.buf); ico.buf = nullptr; }
      return true;
    }
  }
  iconClose();
  return false;
}

bool loadIconPacked(uint32_t off) {   // fast: the pack file is already open
  iconClose();
  return packFile && iconOpenAt(packFile, off);
}

bool loadIconFile(const String& name) {   // slow (opening a file takes ~50 ms on LittleFS)
  iconClose();
  if (!fsOk || name.isEmpty()) return false;
  ico.own = LittleFS.open("/icons/" + name, "r");
  return ico.own && iconOpenAt(ico.own, 0);
}

// read len bytes at offset off of the icon data (after the 3-byte header)
void iconRead(uint32_t off, void* dst, size_t len) {
  if (ico.buf) { memcpy(dst, ico.buf + off, len); return; }
  ico.file->seek(ico.base + 3 + off);
  ico.file->read((uint8_t*)dst, len);
}

void iconLoadRow(int k, int r) {
  const int n = ico.size;
  uint8_t* a = ico.a[k];
  uint8_t packed[ICON_MAX / 2];
  if (ico.rom) {
    for (int i = 0; i < n / 2; i++) packed[i] = pgm_read_byte(ico.rom + r * n / 2 + i);
  } else if (ico.type == 1) {
    iconRead(r * n / 2, packed, n / 2);
  } else if (ico.type == 3) {
    iconRead(r * (n * 5 / 2), ico.c[k], n * 2);          // little-endian, like the ESP32
    iconRead(r * (n * 5 / 2) + n * 2, packed, n / 2);
  } else {                                             // type 2 (old colour format)
    uint8_t a8[ICON_SIZE];
    iconRead(r * n * 2, ico.c[k], n * 2);
    iconRead(n * n * 2 + r * n, a8, n);
    for (int i = 0; i < n; i++) a[i] = a8[i] >> 4;
    ico.cached[k] = r;
    return;
  }
  for (int i = 0; i < n / 2; i++) { a[2 * i] = packed[i] >> 4; a[2 * i + 1] = packed[i] & 0x0F; }
  ico.cached[k] = r;
}

// make sure source rows r0 and r1 are cached; s0/s1 = their slots
void iconRows(int r0, int r1, int& s0, int& s1) {
  r0 = constrain(r0, 0, ico.size - 1);
  r1 = constrain(r1, 0, ico.size - 1);
  s0 = ico.cached[0] == r0 ? 0 : ico.cached[1] == r0 ? 1 : -1;
  if (s0 < 0) { s0 = ico.cached[0] == r1 ? 1 : 0; iconLoadRow(s0, r0); }
  s1 = ico.cached[0] == r1 ? 0 : ico.cached[1] == r1 ? 1 : -1;
  if (s1 < 0) { s1 = 1 - s0; iconLoadRow(s1, r1); }
}

// average of up to 4 colours, weighted by alpha (no dark fringes at the edges)
uint16_t avgColor(const uint16_t* c, const uint8_t* w, int n) {
  uint32_t r = 0, g = 0, b = 0, t = 0;
  for (int i = 0; i < n; i++) {
    r += ((c[i] >> 11) & 0x1F) * w[i]; g += ((c[i] >> 5) & 0x3F) * w[i]; b += (c[i] & 0x1F) * w[i]; t += w[i];
  }
  if (!t) return 0;
  return ((r / t) << 11) | ((g / t) << 5) | (b / t);
}

// Draw the loaded icon at D x D pixels (28 or 56). fg tints mono icons. Rows are sent in
// bands of 8 with DMA: the next band is computed while the previous one is transferred.
// Call between tft.startWrite() and tft.endWrite().
static uint16_t iconBand[2][ICON_MAX * 8];
// RGB565 -> the same colour in grey (luma), for the E-ink theme
uint16_t grey565(uint16_t c) {
  int r = (c >> 11) << 3, g = ((c >> 5) & 0x3F) << 2, b = (c & 0x1F) << 3;
  int l = (r * 77 + g * 150 + b * 29) >> 8;
  return ((l >> 3) << 11) | ((l >> 2) << 5) | (l >> 3);
}

void pushIcon(int x, int y, int D, uint16_t fg, const Face& face) {
  const int S = ico.size;
  if (!S) return;
  const bool pic = ico.picture();
  uint8_t A[ICON_MAX];
  uint16_t C[ICON_MAX];
  uint16_t pal[16], palBg = 0;
  bool palOk = false;
  int bi = 0, rows = 0;
  for (int oy = 0; oy < D; oy++) {
    int s0, s1;
    if (S == D) {                                      // 1:1
      iconRows(oy, oy, s0, s1);
      memcpy(A, ico.a[s0], D);
      if (pic) memcpy(C, ico.c[s0], D * 2);
    } else if (S == 2 * D) {                           // 2x2 average
      iconRows(2 * oy, 2 * oy + 1, s0, s1);
      for (int ox = 0; ox < D; ox++) {
        uint8_t w[4] = {ico.a[s0][2 * ox], ico.a[s0][2 * ox + 1], ico.a[s1][2 * ox], ico.a[s1][2 * ox + 1]};
        A[ox] = (w[0] + w[1] + w[2] + w[3] + 2) >> 2;
        if (pic) {
          uint16_t cc[4] = {ico.c[s0][2 * ox], ico.c[s0][2 * ox + 1], ico.c[s1][2 * ox], ico.c[s1][2 * ox + 1]};
          C[ox] = avgColor(cc, w, 4);
        }
      }
    } else {                                           // 2x bilinear (weights 3/4 and 1/4)
      int sy = oy / 2, odd = oy & 1;
      iconRows(odd ? sy : sy - 1, odd ? sy + 1 : sy, s0, s1);
      int wy0 = odd ? 3 : 1, wy1 = 4 - wy0;
      for (int ox = 0; ox < D; ox++) {
        int sx = ox / 2, oddx = ox & 1;
        int c0 = constrain(oddx ? sx : sx - 1, 0, S - 1), c1 = constrain(oddx ? sx + 1 : sx, 0, S - 1);
        int wx0 = oddx ? 3 : 1, wx1 = 4 - wx0;
        A[ox] = (ico.a[s0][c0] * wy0 * wx0 + ico.a[s0][c1] * wy0 * wx1 +
                 ico.a[s1][c0] * wy1 * wx0 + ico.a[s1][c1] * wy1 * wx1 + 8) >> 4;
        if (pic) C[ox] = ico.c[odd ? s0 : s1][sx];
      }
    }
    // blend against this screen row's background (16-entry palette for mono icons)
    uint16_t bg = face.at(y + oy);
    uint16_t* o = iconBand[bi] + rows * D;
    if (kc) {                                          // into the key canvas: blended with what is there
      for (int ox = 0; ox < D; ox++) {
        uint16_t under = kc->readPixel(x + ox - kcX, y + oy - kcY);
        uint16_t col = pic ? (theme == TH_EINK ? grey565(C[ox]) : C[ox]) : fg;
        o[ox] = blend(col, under, A[ox]);
      }
    } else if (glassKey) {                             // see-through key: what is under each pixel differs
      for (int ox = 0; ox < D; ox++) {
        uint16_t under = glassPx(x + ox, y + oy, bg);
        uint16_t col = pic ? (theme == TH_EINK ? grey565(C[ox]) : C[ox]) : fg;
        o[ox] = blend(col, under, A[ox]);
      }
    } else if (pic) {
      if (theme == TH_EINK) for (int ox = 0; ox < D; ox++) C[ox] = grey565(C[ox]);   // paper look
      for (int ox = 0; ox < D; ox++) o[ox] = blend(C[ox], bg, A[ox]);
    } else {
      if (!palOk || bg != palBg) {
        for (int k = 0; k < 16; k++) pal[k] = blend(fg, bg, k);
        palBg = bg;
        palOk = true;
      }
      for (int ox = 0; ox < D; ox++) o[ox] = pal[A[ox]];
    }
    if (++rows == 8 || oy == D - 1) {
      int y0 = y + oy - rows + 1;
      if (kc) {
        kc->pushImage(x - kcX, y0 - kcY, D, rows, iconBand[bi]);
      } else if (dmaOk) {
        tft.dmaWait();                                 // previous band done
        tft.pushImageDMA(x, y0, D, rows, iconBand[bi]);
      } else {
        tft.pushImage(x, y0, D, rows, iconBand[bi]);
      }
      bi ^= 1;
      rows = 0;
    }
  }
  if (dmaOk && !kc) tft.dmaWait();
  iconClose();
}

void drawIcon(const uint8_t* icon, int x, int y, uint16_t fg, uint16_t bg) {
  loadIcon(icon);
  tft.startWrite();
  pushIcon(x, y, ICON_SIZE, fg, Face::flat(bg));
  tft.endWrite();
}

void drawProgress(int x, int y, int w, int h, int pct, uint16_t col) {
  pct = constrain(pct, 0, 100);
  tft.fillRoundRect(x, y, w, h, h / 2, 0x39E7);
  int fw = w * pct / 100;
  if (fw > 0) tft.fillRoundRect(x, y, max(fw, h), h, h / 2, col);
}

String fmtKB(uint32_t bytes) {
  if (bytes >= 1024UL * 1024) return String(bytes / 1048576.0f, 1) + "M";
  return String(bytes / 1024) + "K";
}

// ---------------- Config loading ----------------
// Make pages hold n blank pages. The memory of the old pages is reused when the count is the
// same: RAM is tight and fragmented with BLE + WiFi, so a new ~1.2 KB-per-page block may not exist.
// Returns false when RAM ran out (the pages there are then blank, but none is missing).
bool resetPages(size_t n) {
  if (pages.size() > n) { pages.resize(n); pages.shrink_to_fit(); }
  for (auto& p : pages) {
    p.name = String();
    for (auto& b : p.btn) b = RtButton();
  }
  try {
    pages.resize(n);
  } catch (const std::bad_alloc&) {
    return false;
  }
  return true;
}

void loadBuiltin() {
  if (!resetPages(NUM_PAGES) && pages.empty()) pages.resize(1);
  for (int p = 0; p < NUM_PAGES && p < (int)pages.size(); p++) {
    RtPage& rp = pages[p];
    rp.name = PAGES[p].name;
    for (int i = 0; i < 12; i++) {
      const DeckButton& b = PAGES[p].btn[i];
      RtButton& r = rp.btn[i];
      r.label = b.label; r.sub = b.sub; r.color = b.color; r.romIcon = b.icon;
      r.type = b.type; r.mods = b.mods; r.key = b.key;
      if (b.media) { r.media[0] = b.media[0]; r.media[1] = b.media[1]; }
      r.text = b.text ? b.text : "";
    }
  }
  customConfig = false;
  cfgHash = "";
  resetSyncedSettings();
}

void readPage(JsonObject p, RtPage& rp) {
  rp.name = (const char*)(p["name"] | "Page");
  int i = 0;
  for (JsonObject b : p["buttons"].as<JsonArray>()) {
    if (i >= 12) break;
    RtButton& r = rp.btn[i++];
    r.label    = (const char*)(b["label"] | "");
    r.sub      = (const char*)(b["sub"] | "");
    r.text     = (const char*)(b["text"] | "");
    r.iconFile = (const char*)(b["icon"] | "");
    r.color    = b["color"] | 0x52AA;
    r.type     = b["type"] | 0;
    r.mods     = b["mods"] | 0;
    r.key      = b["key"] | 0;
    r.id       = b["id"] | 0;
    r.hideText = b["hide"] | false;
    JsonArray md = b["media"];
    if (md.size() == 2) { r.media[0] = md[0]; r.media[1] = md[1]; }
    if (r.type == ACT_MACRO) {
      JsonArray ms = b["macro"];
      r.macro.reserve(ms.size());
      for (JsonArray st : ms) r.macro.push_back(((uint32_t)(st[0] | 0) << 24) | ((uint32_t)(st[1] | 0) & 0xFFFFFF));
      r.rep = constrain((int)(b["rep"] | 1), 1, 50);
      r.mmode = constrain((int)(b["mode"] | 0), 0, 4);
      if (r.macro.empty()) r.type = ACT_NONE;
    }
    if (r.type > ACT_MONITOR) r.type = ACT_NONE;
  }
}

// The config is read from a file on flash, a piece at a time. Version 3 (manager 2.2+) is the
// settings object followed by one JSON object per page, so only one page is in RAM at a time.
// Version 2 is a single object holding a "pages" array (it needs the whole JSON in RAM).
bool haveWeather();
bool haveStocks();
bool parseConfigBody(fs::File& input, String& err);
bool parseConfig(fs::File& input, String& err) {
  try {
    return parseConfigBody(input, err);
  } catch (const std::bad_alloc&) {
    err = "NoMemory";
    return false;
  }
}
bool parseConfigBody(fs::File& input, String& err) {
  JsonDocument doc;
  DeserializationError e = deserializeJson(doc, input);
  if (e) { err = String("bad JSON: ") + e.c_str(); return false; }
  int count = (doc["version"] | 2) >= 3 ? (doc["npages"] | 0) : doc["pages"].size();
  if (count <= 0 || count > 50) { err = "no pages"; return false; }
  // Read straight into pages (a failed read is undone by the caller with loadConfig()).
  if (!resetPages(count)) { err = "NoMemory"; return false; }
  if ((doc["version"] | 2) >= 3) {
    for (int k = 0; k < count; k++) {
      JsonDocument pd;
      e = deserializeJson(pd, input);
      if (e) { err = String("page ") + (k + 1) + ": " + e.c_str(); return false; }
      readPage(pd.as<JsonObject>(), pages[k]);
    }
  } else {
    int k = 0;
    for (JsonObject p : doc["pages"].as<JsonArray>()) readPage(p, pages[k++]);
  }
  customConfig = true;
  cfgHash = (const char*)(doc["h"] | "");

  // a sync downloads weather / stocks again only if what they show changed (each download
  // holds ~10 KB of RAM for a few seconds, right when the board is busy with the sync)
  bool oLoc = hasLocation, oF = wFahrenheit, oOn = stocksOn;
  float oLat = wLat, oLon = wLon;
  String oKey = stocksKey, oPc = pcUrl;
  resetSyncedSettings();
  stocksKey = "";
  iconsOnly = doc["icons_only"] | false;
  keyAlpha = constrain((int)(doc["key_opacity"] | 100), 20, 100) * 255 / 100;
  if (doc["wp"].is<JsonObject>()) {                    // wallpapers to download (wpTick)
    wpWant[0] = (const char*)(doc["wp"]["keys"] | "");
    wpWant[1] = (const char*)(doc["wp"]["clock"] | "");
    wpFails = 0;
    wpHttp = 0;
    wpRetryAt = 0;
    wpWantKnown = true;
  }
  phMode = doc["ph"]["m"] | 0;                         // the standby screen's photos (wpTick downloads them)
  phSlots = constrain((int)(doc["ph"]["s"] | 30) / 10, 1, 60);
  phFx = doc["ph"]["x"] | 0;
  for (JsonArray a : doc["ph"]["l"].as<JsonArray>()) {
    if (phN >= PH_MAX) break;
    strlcpy(ph[phN].id, a[0] | "", sizeof(ph[0].id));
    ph[phN].size = a[1] | 0;
    ph[phN++].st = PH_MISSING;
  }
  if (cfgLive && doc["lock"].is<JsonObject>()) {      // the manager's lock state, sent with every sync (never
                                                       // from config.json at boot: that one may be old)
    JsonObject lk = doc["lock"];
    LockInfo in;
    in.l = (lk["l"] | 1) != 0;
    strlcpy(in.u, lk["u"] | "", sizeof(in.u));
    strlcpy(in.c, lk["c"] | "", sizeof(in.c));
    strlcpy(in.cu, lk["cu"] | "", sizeof(in.cu));
    in.ct = lk["ct"] | 0;
    in.a = ((const char*)(lk["a"] | ""))[0];
    in.v = (lk["v"] | 0) != 0;
    strlcpy(in.vc, lk["vc"] | "", sizeof(in.vc));
    in.vt = lk["vt"] | 0;
    in.vk = lk["vk"] | 0;
    strlcpy(in.vu, lk["vu"] | "", sizeof(in.vu));
    in.vn = lk["vn"] | 0;
    in.m = (lk["m"] | 0) != 0;
    in.vp = lk["vp"] | 0;
    strlcpy(in.os, lk["os"] | "", sizeof(in.os));
    lockNew = in;
    lockReady = true;                                  // applied by lockTick (it may redraw the screen)
  }
  theme = doc["theme"] | 0;
  if (theme >= TH_COUNT) theme = 0;
  optimizeOn = doc["opt"] | false;
  if (optimizeOn) theme = TH_EINK;                     // Optimize: one theme only
  pcUrl = (const char*)(doc["pc"] | "");
  while (pcUrl.endsWith("/")) pcUrl.remove(pcUrl.length() - 1);
  cfgPc = pcUrl;
  if (cfgLive) prefs.remove("pcFor");                  // a sync: its address is the newest
  else if (cfgPc.length() && prefs.getString("pcFor", "") == cfgPc) pcUrl = prefs.getString("pc", cfgPc);
  JsonObject idle = doc["idle"];
  if (!idle.isNull()) {
    idleMinutes = idle["minutes"] | 5;
    wFahrenheit = idle["fahrenheit"] | false;
    stocksOn = idle["stocks"] | false;
    musicOnIdle = idle["music"] | true;
    claudeOn = idle["claude"] | false;
    int mx = idle["mx"] | -1;                          // seconds (0 off); an older manager sends only "matrix"
    matrixOn = mx >= 0 ? mx > 0 : (idle["matrix"] | false);
    matrixSlots = mx > 0 ? constrain((mx + 5) / 10, 1, 18) : 2;
    claudeDue = true;
    autoPlayerMin = constrain((int)(idle["player"] | 4), 0, 240);
    posShow = idle["pos"] | true;                        // the position and the minimap on the clock screen
    if (idle["tz"].is<int>()) tzOffset = idle["tz"].as<int>();
    if (idle["lat"].is<float>() && idle["lon"].is<float>()) {
      hasLocation = true;
      wLat = idle["lat"];
      wLon = idle["lon"];
    }
    wCity = (const char*)(idle["city"] | "");
    stocksKey = (const char*)(idle["sk"] | "");
  }
  weatherDue = !haveWeather() || oLoc != hasLocation || oLat != wLat || oLon != wLon || oF != wFahrenheit;
  stocksDue = !haveStocks() || oOn != stocksOn || oKey != stocksKey || oPc != pcUrl || !stocksKey.length();
  return true;
}

// ---------------- Icon pack ----------------
// Opening a LittleFS file takes ~50 ms, so drawing a page of 12 icon files took ~0.6 s.
// After every sync all icons are copied into one file, /icons.pack, which stays open:
//   [icon][icon]...  index: (name length, name, offset) per icon,
//   then index offset (4), count (4), "IPK1"
static const char* PACK = "/icons.pack";
bool iconsChanged = true;             // an icon file was written since the pack was built

bool packAttach() {                   // read the index; returns false if an icon is missing
  bool all = true;
  for (auto& p : pages) for (auto& b : p.btn) b.packOff = -1;
  if (packFile) packFile.close();
  if (!fsOk || !LittleFS.exists(PACK)) all = false;
  else {
    packFile = LittleFS.open(PACK, "r");
    uint32_t tail[3] = {0, 0, 0};
    size_t sz = packFile.size();
    if (sz >= 12) { packFile.seek(sz - 12); packFile.read((uint8_t*)tail, 12); }
    if (memcmp(&tail[2], "IPK1", 4) != 0 || tail[0] > sz) { packFile.close(); all = false; }
    else {
      packFile.seek(tail[0]);
      for (uint32_t i = 0; i < tail[1]; i++) {
        uint8_t len = 0;
        char name[64];
        uint32_t off = 0;
        packFile.read(&len, 1);
        if (len >= sizeof(name)) break;
        packFile.read((uint8_t*)name, len);
        name[len] = 0;
        packFile.read((uint8_t*)&off, 4);
        for (auto& p : pages) for (auto& b : p.btn) if (b.iconFile == name) b.packOff = off;
      }
    }
  }
  for (auto& p : pages) for (auto& b : p.btn) if (b.iconFile.length() && b.packOff < 0) all = false;
  return all;
}

void phYield(uint32_t need);
void packBuild() {
  uint32_t was = packFile ? packFile.size() : 0;
  if (packFile) packFile.close();
  if (!fsOk) return;
  phYield(was + 65536);                // the new pack is written next to the old one
  uint32_t t0 = millis();
  fs::File out = LittleFS.open("/icons.tmp", "w");
  if (!out) return;
  std::vector<String> names;
  std::vector<uint32_t> offs;
  uint8_t buf[256];
  uint32_t pos = 0;
  for (auto& p : pages) for (auto& b : p.btn) {
    if (b.iconFile.isEmpty()) continue;
    bool seen = false;
    for (auto& n : names) if (n == b.iconFile) { seen = true; break; }
    if (seen) continue;
    fs::File in = LittleFS.open("/icons/" + b.iconFile, "r");
    if (!in) continue;
    uint32_t start = pos;
    for (int n; (n = in.read(buf, sizeof(buf))) > 0; pos += n) out.write(buf, n);
    in.close();
    names.push_back(b.iconFile);
    offs.push_back(start);
  }
  uint32_t tail[3] = {pos, (uint32_t)names.size(), 0};
  memcpy(&tail[2], "IPK1", 4);
  for (size_t i = 0; i < names.size(); i++) {
    uint8_t len = names[i].length();
    out.write(&len, 1);
    out.write((const uint8_t*)names[i].c_str(), len);
    out.write((const uint8_t*)&offs[i], 4);
  }
  out.write((const uint8_t*)tail, 12);
  out.close();
  if (LittleFS.exists(PACK)) LittleFS.remove(PACK);
  LittleFS.rename("/icons.tmp", PACK);
  packAttach();
  Serial.printf("Icon pack: %d icons, %u bytes, %lu ms\n", (int)names.size(), pos, millis() - t0);
}

void loadConfig() {
  if (fsOk && LittleFS.exists("/config.json")) {
    String err;
    for (int i = 0; i < 4; i++) {
      if (i) { delay(250 * i); Serial.printf("config.json: out of RAM, again (free %u, largest %u)\n", ESP.getFreeHeap(), ESP.getMaxAllocHeap()); }
      fs::File f = LittleFS.open("/config.json", "r");
      bool ok = parseConfig(f, err);
      f.close();
      if (ok) { Serial.println("Loaded custom config from flash"); return; }
      if (err.indexOf("NoMemory") < 0) break;          // only a lack of RAM is worth another try
    }
    Serial.println("config.json invalid (" + err + "), using built-in buttons");
  }
  loadBuiltin();
}

// ---------------- Deck buttons ----------------
void cellRect(int idx, int& x, int& y, int& w, int& h) {
  int c = idx % COLS, r = idx / COLS;
  x = c * CELL_W + PAD;
  y = BAR_H + r * CELL_H + PAD;
  w = CELL_W - 2 * PAD;
  h = CELL_H - 2 * PAD;
}

// ---------------- Button themes ----------------
//  Classic : solid colour key with a 3D shadow (text black or white, whichever reads better)
//  Neon    : black key, glowing 2px outline and a soft halo; icon and text in the (brightened) button colour
//  Glossy  : light-to-dark vertical gradient with a shine line on top
//  Light   : white card with a coloured bottom strip and coloured icon, on a light grey page
//  E-ink   : black and white only, like a paper screen: white key, black border, icon and text;
//            a touched key turns black. The top bar is white too. Button colours are not used.
//  HD      : the sharpest look the panel can give: anti-aliased rounded keys (radius 10), a
//            vivid version of the colour as a soft gradient with a top sheen, a coloured glow under
//            the key, smooth (anti-aliased) Noto Sans text; a touched key sinks 2px. Slate page
//            and top bar. Same maths as the manager's preview (deck/icons.py).
// Every theme is drawn with the smooth shapes below (anti-aliased corners, rings, shadows) and
// smooth Noto Sans text, each key put together off screen and sent at once (no blink).

static const uint16_t HD_PAGE_BG = 0x0862, HD_BAR_BG = 0x10E4, HD_BAR_LINE = 0x2987;   // #0a0d12 #161c26 #28303e
uint16_t pageBg() { return theme == TH_LIGHT ? 0xD69A : theme == TH_EINK ? TFT_WHITE : theme == TH_HD ? HD_PAGE_BG : TFT_BLACK; }
uint16_t barBg() { return theme == TH_EINK ? TFT_WHITE : theme == TH_HD ? HD_BAR_BG : BAR_BG; }
uint16_t barFg() { return theme == TH_EINK ? TFT_BLACK : TFT_WHITE; }

// ---------------- Wallpapers ----------------
// 320x240 pictures from the manager, RGB565 little-endian row by row (like the colour icons):
// one behind the keys, one on the clock screen. Rows are read from flash as they are drawn,
// so a wallpaper needs no RAM. Without one, the theme's plain colour is used.
enum : uint8_t { WP_KEYS, WP_CLOCK };
static const char* WP_FILE[2] = {"/wp_keys.565", "/wp_clock.565"};
static const char* WP_IDF[2] = {"/wp_keys.id", "/wp_clock.id"};
static const uint32_t WP_BYTES = (uint32_t)SCR_W * SCR_H * 2;
fs::File wpFile[2];
String wpId[2];                       // content id from the manager (an unchanged wallpaper isn't sent again)
volatile bool wpDirty = false;        // a wallpaper changed: redraw the screen it is on

extern int glassY;
void wpLoad() {
  glassY = -1;
  for (int s = 0; s < 2; s++) {
    if (wpFile[s]) wpFile[s].close();
    wpId[s] = "";
    if (!fsOk || !LittleFS.exists(WP_FILE[s])) continue;
    fs::File f = LittleFS.open(WP_FILE[s], "r");
    if (f && f.size() == WP_BYTES) wpFile[s] = f;
    else if (f) f.close();
    if (wpFile[s] && LittleFS.exists(WP_IDF[s])) {
      fs::File i = LittleFS.open(WP_IDF[s], "r");
      wpId[s] = i.readString();
      wpId[s].trim();
      i.close();
    }
  }
}

// ---- Photos: small JPEGs (the manager makes them 320x240 and at most 20 KB), one file each ----
// Icons and wallpapers come first: photos fill what is left of the flash, PH_RESERVE stays free, and
// whatever needs more space takes it from them (phYield). They are downloaded again when there is room.
static const uint32_t PH_RESERVE = 65536;
String phPath(int i) { return String("/ph_") + ph[i].id; }
uint32_t fsFree() { return LittleFS.totalBytes() - LittleFS.usedBytes(); }
void phYield(uint32_t need) {
  for (int i = phN - 1; i >= 0; i--) {
    if (ph[i].st != PH_STORED) continue;
    if (fsFree() >= need) return;
    LittleFS.remove(phPath(i));
    ph[i].st = PH_MISSING;
  }
}
void phScan() {                        // which of the wanted photos are here; the others' files go
  phStale = false;
  std::vector<String> old;
  fs::File root = LittleFS.open("/");
  for (fs::File f = root.openNextFile(); f; f = root.openNextFile()) {
    String n = f.name();
    if (!n.startsWith("ph_")) continue;
    int i = phN - 1;
    while (i >= 0 && n != phPath(i).substring(1)) i--;
    if (i >= 0 && f.size() == ph[i].size) ph[i].st = PH_STORED;
    else old.push_back("/" + n);
  }
  root.close();
  for (auto& n : old) LittleFS.remove(n);
}

bool wpOn(uint8_t s) { return (bool)wpFile[s]; }

// fill a rectangle with the wallpaper, or with the colour when there is none
uint16_t lineBuf[SCR_W];                               // one screen line, shared by the drawing below
void wpRect(uint8_t s, int x, int y, int w, int h, uint16_t fallback) {
  if (x < 0) { w += x; x = 0; }
  if (y < 0) { h += y; y = 0; }
  if (x + w > SCR_W) w = SCR_W - x;
  if (y + h > SCR_H) h = SCR_H - y;
  if (tft.off) {                                       // only the rows and columns of this tile are read
    int x1 = min(x + w, tft.offX + CELL_W), y1 = min(y + h, tft.offY + CELL_H);
    x = max(x, tft.offX); y = max(y, tft.offY);
    w = x1 - x; h = y1 - y;
  }
  if (w <= 0 || h <= 0) return;
  if (!wpFile[s]) { tft.fillRect(x, y, w, h, fallback); return; }
  uint16_t* row = lineBuf;
  for (int r = 0; r < h; r++) {
    wpFile[s].seek(((uint32_t)(y + r) * SCR_W + x) * 2);
    if (wpFile[s].read((uint8_t*)row, w * 2) != (size_t)w * 2) { tft.fillRect(x, y + r, w, h - r, fallback); return; }
    tft.pushImage(x, y + r, w, 1, row);
  }
}
void keysBg(int x, int y, int w, int h) { wpRect(WP_KEYS, x, y, w, h, pageBg()); }

// ---- see-through keys: the face mixed with the wallpaper under it (key_opacity) ----
// The rows of the key being drawn are read from the wallpaper file (only the key's width), so
// it needs no RAM for the picture. A running macro key stays solid, to be seen at once.
bool glassOn() { return keyAlpha < 255 && theme != TH_EINK && wpOn(WP_KEYS); }
int glassX = 0, glassW = SCR_W, glassY = -1;
uint16_t glassBuf[SCR_W];
void glassSpan(int x, int w) {
  x = constrain(x, 0, SCR_W - 1);
  glassX = x;
  glassW = constrain(w, 1, SCR_W - x);
  glassY = -1;
}
uint16_t glassUnder(int x, int y) {                    // the wallpaper pixel at x, y
  if (x < glassX || x >= glassX + glassW) glassSpan(0, SCR_W);
  y = constrain(y, 0, SCR_H - 1);
  if (y != glassY) {
    wpFile[WP_KEYS].seek(((uint32_t)y * SCR_W + glassX) * 2);
    if (wpFile[WP_KEYS].read((uint8_t*)glassBuf, glassW * 2) != (size_t)glassW * 2) memset(glassBuf, 0, glassW * 2);
    glassY = y;
  }
  return glassBuf[x - glassX];
}
uint16_t glassPx(int x, int y, uint16_t face) { return mix(face, glassUnder(x, y), keyAlpha); }
// while it exists, the key being drawn is see-through (when the setting and a wallpaper say so)
struct GlassScope {
  GlassScope(bool on, int x, int w) { glassKey = on && glassOn(); if (glassKey) glassSpan(x, w); }
  ~GlassScope() { glassKey = false; }
};
// clock screen text never has a background box (the area was just redrawn: black or the wallpaper)
// (over a wallpaper the smooth edges are blended with the wallpaper's own pixels, read row by row)
static uint16_t wpClockRow[SCR_W];
static int wpClockY = -1;
uint16_t clockUnder(uint16_t x, uint16_t y) {
  if (x >= SCR_W || y >= SCR_H) return TFT_BLACK;
  if (y != wpClockY) {
    wpFile[WP_CLOCK].seek((uint32_t)y * SCR_W * 2);
    if (wpFile[WP_CLOCK].read((uint8_t*)wpClockRow, sizeof(wpClockRow)) != sizeof(wpClockRow)) memset(wpClockRow, 0, sizeof(wpClockRow));
    wpClockY = y;
  }
  return wpClockRow[x];
}
void clockText(uint16_t col) {
  if (wpOn(WP_CLOCK)) {
    tft.setTextColor(col, TFT_BLACK, false);
    wpClockY = -1;
    tft.setCallback(clockUnder);
  } else {
    tft.setTextColor(col, TFT_BLACK, false);   // no box: the area was just cleared
  }
}

// ---------------- Smooth shapes ----------------
// Keys, bar tiles, glyphs, arrows, dots and the logo are described as shapes, then drawn row by
// row: each pixel's final colour is worked out once (an edge pixel is blended by how much of it
// the shape covers: anti-aliased, from the shape's signed distance) and sent to the panel once.
// Nothing is cleared first and drawn over after, so nothing blinks.
enum : uint8_t { SH_BOX, SH_RING, SH_DISC, SH_LINE, SH_POLY, SH_GLYPH };
struct Shape {
  uint8_t kind, alpha, pts;
  float p[8];               // BOX/RING: x, y, w, h, radius, ring width | DISC: cx, cy, r
                            // LINE: x0, y0, x1, y1, half width | POLY: up to 4 convex points | GLYPH: size
  uint16_t col;
  const Face* face;         // set: each row's colour comes from it (gradients, the Light strip)
  const uint8_t* glyph;     // GLYPH: 4-bit alpha map (two pixels a byte)
  int16_t x0, y0, x1, y1;   // the pixels it can touch (x1, y1 not included)

  static float cov(float d) { return d <= -0.5f ? 1.0f : d >= 0.5f ? 0.0f : 0.5f - d; }
  float sdBox(float px, float py, float in) const {     // in: the box shrunk by in on every side
    float hw = p[2] * 0.5f - in, hh = p[3] * 0.5f - in;
    float r = min(max(p[4] - in, 0.0f), min(hw, hh));
    float qx = fabsf(px - p[0] - p[2] * 0.5f) - (hw - r), qy = fabsf(py - p[1] - p[3] * 0.5f) - (hh - r);
    if (qx > 0 && qy > 0) return sqrtf(qx * qx + qy * qy) - r;
    return (qx > qy ? qx : qy) - r;
  }
  // 0..255: how much of pixel (ix, iy) the shape covers, times its alpha
  uint8_t cover(int ix, int iy) const {
    float px = ix + 0.5f, py = iy + 0.5f, c;
    switch (kind) {
      case SH_BOX: c = cov(sdBox(px, py, 0)); break;
      case SH_RING: {
        float d = sdBox(px, py, 0);
        if (d >= 0.5f) return 0;
        c = cov(d) - cov(sdBox(px, py, p[5]));
        break;
      }
      case SH_DISC: {
        float dx = px - p[0], dy = py - p[1];
        c = cov(sqrtf(dx * dx + dy * dy) - p[2]);
        break;
      }
      case SH_LINE: {
        float ex = p[2] - p[0], ey = p[3] - p[1], l2 = ex * ex + ey * ey;
        float t = l2 > 0 ? constrain(((px - p[0]) * ex + (py - p[1]) * ey) / l2, 0.0f, 1.0f) : 0;
        float dx = px - p[0] - t * ex, dy = py - p[1] - t * ey;
        c = cov(sqrtf(dx * dx + dy * dy) - p[4]);
        break;
      }
      case SH_POLY: {                                    // convex: the farthest edge decides
        float area = 0, d = -1e9f;
        for (int i = 0; i < pts; i++) {
          int j = (i + 1) % pts;
          area += p[2 * i] * p[2 * j + 1] - p[2 * j] * p[2 * i + 1];
        }
        for (int i = 0; i < pts; i++) {
          int j = (i + 1) % pts;
          float ex = p[2 * j] - p[2 * i], ey = p[2 * j + 1] - p[2 * i + 1], l = sqrtf(ex * ex + ey * ey);
          if (l <= 0) continue;
          float nx = area > 0 ? ey : -ey, ny = area > 0 ? -ex : ex;
          float e = ((px - p[2 * i]) * nx + (py - p[2 * i + 1]) * ny) / l;
          if (e > d) d = e;
        }
        c = cov(d);
        break;
      }
      case SH_GLYPH: {
        int s = (int)p[0], i = (iy - y0) * s + (ix - x0);
        uint8_t b = pgm_read_byte(glyph + i / 2), a = (i & 1) ? (b & 0x0F) : (b >> 4);
        return (uint8_t)(a * 17 * alpha / 255);
      }
      default: return 0;
    }
    if (c <= 0) return 0;
    return (uint8_t)(c * alpha + 0.5f);
  }
};

struct Scene {
  static const int MAX = 80;
  Shape s[MAX];
  int n = 0;
  uint16_t bg = 0;
  int8_t wall = -1;                                    // a wallpaper (WP_KEYS / WP_CLOCK) under it all
  void clear(uint16_t c, int8_t w = -1) { n = 0; bg = c; wall = w; }
  Shape* add(uint8_t kind, uint16_t col, uint8_t alpha, float bx0, float by0, float bx1, float by1) {
    if (n >= MAX) return nullptr;
    Shape* sh = &s[n++];
    memset(sh, 0, sizeof(Shape));
    sh->kind = kind; sh->col = col; sh->alpha = alpha;
    sh->x0 = (int16_t)floorf(bx0); sh->y0 = (int16_t)floorf(by0);
    sh->x1 = (int16_t)ceilf(bx1); sh->y1 = (int16_t)ceilf(by1);
    return sh;
  }
  void box(float x, float y, float w, float h, float r, uint16_t col, uint8_t a = 255, const Face* f = nullptr) {
    if (w <= 0 || h <= 0) return;
    Shape* sh = add(SH_BOX, col, a, x, y, x + w, y + h);
    if (!sh) return;
    sh->p[0] = x; sh->p[1] = y; sh->p[2] = w; sh->p[3] = h; sh->p[4] = r; sh->face = f;
  }
  void ring(float x, float y, float w, float h, float r, float t, uint16_t col, uint8_t a = 255) {
    if (w <= 0 || h <= 0) return;
    Shape* sh = add(SH_RING, col, a, x, y, x + w, y + h);
    if (!sh) return;
    sh->p[0] = x; sh->p[1] = y; sh->p[2] = w; sh->p[3] = h; sh->p[4] = r; sh->p[5] = t;
  }
  void disc(float cx, float cy, float r, uint16_t col, uint8_t a = 255) {
    Shape* sh = add(SH_DISC, col, a, cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1);
    if (!sh) return;
    sh->p[0] = cx; sh->p[1] = cy; sh->p[2] = r;
  }
  void line(float x0, float y0, float x1, float y1, float hw, uint16_t col, uint8_t a = 255) {
    Shape* sh = add(SH_LINE, col, a, min(x0, x1) - hw - 1, min(y0, y1) - hw - 1, max(x0, x1) + hw + 1, max(y0, y1) + hw + 1);
    if (!sh) return;
    sh->p[0] = x0; sh->p[1] = y0; sh->p[2] = x1; sh->p[3] = y1; sh->p[4] = hw;
  }
  void poly(const float* xy, int pts, uint16_t col, uint8_t a = 255) {
    float bx0 = 1e9f, by0 = 1e9f, bx1 = -1e9f, by1 = -1e9f;
    for (int i = 0; i < pts; i++) {
      bx0 = min(bx0, xy[2 * i]); bx1 = max(bx1, xy[2 * i]);
      by0 = min(by0, xy[2 * i + 1]); by1 = max(by1, xy[2 * i + 1]);
    }
    Shape* sh = add(SH_POLY, col, a, bx0 - 1, by0 - 1, bx1 + 1, by1 + 1);
    if (!sh) return;
    sh->pts = pts;
    memcpy(sh->p, xy, pts * 2 * sizeof(float));
  }
  void glyph(const uint8_t* a4, int size, int x, int y, uint16_t col, uint8_t a = 255) {
    Shape* sh = add(SH_GLYPH, col, a, x, y, x + size, y + size);
    if (!sh) return;
    sh->glyph = a4; sh->p[0] = size;
  }
  // panel row y, from x, w pixels, into out
  void row(int y, int x, int w, uint16_t* out) {
    bool ok = false;
    if (wall >= 0 && wpFile[wall]) {
      wpFile[wall].seek(((uint32_t)y * SCR_W + x) * 2);
      ok = wpFile[wall].read((uint8_t*)out, w * 2) == (size_t)w * 2;
    }
    if (!ok) for (int i = 0; i < w; i++) out[i] = bg;
    for (int i = 0; i < n; i++) {
      const Shape& sh = s[i];
      if (y < sh.y0 || y >= sh.y1) continue;
      int a0 = max(x, (int)sh.x0), a1 = min(x + w, (int)sh.x1);
      if (a0 >= a1) continue;
      uint16_t col = sh.face ? sh.face->at(y) : sh.col;
      for (int px = a0; px < a1; px++) {
        uint8_t c = sh.cover(px, y);
        if (!c) continue;
        uint16_t* o = out + px - x;
        *o = c == 255 ? col : mix(col, *o, c);
      }
    }
  }
  // straight to the panel, one row at a time
  void draw(int x, int y, int w, int h) {
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > SCR_W) w = SCR_W - x;
    if (y + h > SCR_H) h = SCR_H - y;
    if (w <= 0 || h <= 0 || tft.away(x, y, w, h)) return;
    tft.startWrite();
    for (int r = 0; r < h; r++) {
      row(y + r, x, w, lineBuf);
      tft.pushImage(x, y + r, w, 1, lineBuf);
    }
    tft.endWrite();
  }
  // into a canvas whose top-left is panel x, y
  void paint(TFT_eSprite& c, int x, int y) {
    for (int r = 0; r < c.height(); r++) {
      row(y + r, x, c.width(), lineBuf);
      c.pushImage(0, r, c.width(), 1, lineBuf);
    }
  }
};
Scene scn;                     // one scene at a time: built, drawn, done

void drawButtonBody(int idx, bool pressed);
bool macroKeyActive(int pg, int idx);
bool keyLit(int pg, int idx);
bool macroPlaying();

// ---- HD theme colours ----
// vivid: 25% more saturation, kept between "not too dark" and "not washed out"
uint16_t vivid(uint16_t c) {
  int r = ((c >> 11) & 0x1F) * 255 / 31, g = ((c >> 5) & 0x3F) * 255 / 63, b = (c & 0x1F) * 255 / 31;
  int y = (r * 77 + g * 150 + b * 29) >> 8;
  r = constrain(y + (r - y) * 5 / 4, 0, 255);
  g = constrain(y + (g - y) * 5 / 4, 0, 255);
  b = constrain(y + (b - y) * 5 / 4, 0, 255);
  return atMost(atLeast(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3), 70), 200);
}
static const int HD_R = 10;

// ---- the key canvas ----
// A whole cell (80 x 70) is put together here, face, icon and text, then sent to the panel at
// once: the panel never shows a key half drawn. 11 KB, taken once at boot. Without it (no RAM)
// a key is drawn straight on the panel: still smooth, only not in one go.
TFT_eSprite keyCanvas(&tft);
bool keyCanvasOk = false;
void keyCanvasInit() {
  keyCanvas.setColorDepth(16);
  keyCanvasOk = keyCanvas.createSprite(CELL_W, CELL_H) != nullptr;
  if (keyCanvasOk) keyCanvas.setSwapBytes(true);       // rows are given in the panel's order, like icons
  Serial.printf("key canvas: %s\n", keyCanvasOk ? "ok" : "no RAM, keys drawn on the panel");
}
uint16_t kcRead(uint16_t x, uint16_t y) { return keyCanvas.readPixel(x, y); }

// ---- no blinking: areas are put together off screen ----
// Everything that is drawn again by itself (clock, cards, player, Claude, Markets...) goes through here.
// The area is drawn into the key canvas, one 80 x 70 tile at a time, and each finished tile is sent at once:
// the panel never shows the cleared background. paint() runs once per tile, so it only draws (the same each
// time) and fills its whole area. It takes no RAM of its own. Inside another offscreen() the area is simply
// part of that one, and skipped on the tiles it isn't on.
bool offFirst = true;                                    // not in an area, or on its first tile: note what is shown
uint32_t offMs = 0, offMaxMs = 0;                        // how long the last one took, and the longest (GET /api/info)
void offscreenRun(int x, int y, int w, int h, void (*paint)(const void*), const void* arg) {
  if (tft.off) { if (!tft.away(x, y, w, h)) paint(arg); return; }
  if (!keyCanvasOk || kc) { paint(arg); return; }        // no canvas: straight to the panel
  uint32_t t0 = millis();
  for (int ty = y; ty < y + h; ty += CELL_H)
    for (int tx = x; tx < x + w; tx += CELL_W) {
      keyCanvas.fillSprite(TFT_BLACK);
      kc = tft.off = &keyCanvas;                         // kc: the icons
      kcX = tft.offX = tx;
      kcY = tft.offY = ty;
      paint(arg);
      offFirst = false;
      kc = tft.off = nullptr;
      keyCanvas.pushSprite(tx, ty, 0, 0, min(CELL_W, x + w - tx), min(CELL_H, y + h - ty));
    }
  offFirst = true;
  offMs = millis() - t0;
  offMaxMs = max(offMaxMs, offMs);
}
template <class F> void offscreen(int x, int y, int w, int h, F paint) {
  offscreenRun(x, y, w, h, [](const void* p) { (*(const F*)p)(); }, &paint);
}

// smooth (anti-aliased Noto Sans) key text, centred on cx, cy: blended with the canvas under it,
// or (no canvas) with the face
const Face* textFace = nullptr;
uint16_t faceTextBg(uint16_t x, uint16_t y) {
  if (!textFace) return pageBg();
  return glassKey ? glassPx(x, y, textFace->at(y)) : textFace->at(y);
}
void keyText(const uint8_t* font, const String& s, int cx, int cy, uint16_t col, const Face& f, int maxW = 0) {
  TFT_eSPI& g = kc ? (TFT_eSPI&)*kc : tft;
  int ox = kc ? kcX : 0, oy = kc ? kcY : 0;
  static const uint8_t* kcFont = nullptr;             // kept loaded: the next key's text likely uses it too
  if (!kc) tft.useFont(font);
  else if (!kc->fontLoaded || kcFont != font) {
    if (kc->fontLoaded) kc->unloadFont();
    kc->loadFont(font);
    kcFont = font;
  }
  String txt = s;
  if (maxW > 0) while (txt.length() > 1 && g.textWidth(txt) > maxW) txt.remove(txt.length() - 1);
  textFace = &f;
  g.setCallback(kc ? kcRead : faceTextBg);
  g.setTextColor(col, f.at(cy), false);
  g.setTextDatum(MC_DATUM);
  g.drawString(txt, cx - ox, cy - oy);
  g.setCallback(nullptr);
  textFace = nullptr;
}
int fontWidth(const uint8_t* font, const String& s) {
  tft.useFont(font);
  return tft.textWidth(s);
}

// one SPI transaction for the whole key (much faster than one per drawing call)
void drawButton(int idx, bool pressed) {
  tft.startWrite();
  drawButtonBody(idx, pressed);
  tft.endWrite();
}

// Every theme is drawn with the same smooth shapes: anti-aliased rounded keys, shadows, rings
// and shine; icons blended into the face; Noto Sans text. The whole cell is drawn (the gap
// around the key too), so no clearing is needed first.
void drawButtonBody(int idx, bool pressed) {
  const RtButton& b = pages[page].btn[idx];
  int x, y, w, h;
  cellRect(idx, x, y, w, h);
  const int cx0 = x - PAD, cy0 = y - PAD;            // the cell
  const bool empty = b.type == ACT_NONE && b.label.isEmpty();
  const bool keyOn = !empty && keyLit(page, idx);
  GlassScope glass(!empty && !keyOn, cx0, CELL_W);    // see-through over the wallpaper (key_opacity)
  const uint8_t al = glassKey ? keyAlpha : 255;
  scn.clear(pageBg(), WP_KEYS);

  Face f = Face::flat(pageBg());
  uint16_t icon = 0, txt = 0, sub = 0;
  int fy = y, fw = w, fh = h;                         // the face (it sinks, or leaves room for a shadow)
  if (empty) {
    if (theme == TH_HD) scn.ring(x, y, w, h - 3, HD_R, 1, 0x18E4);
    else scn.ring(x, y, w, h, 8, 1, theme == TH_LIGHT ? 0xB596 : theme == TH_EINK ? 0xC618 : 0x2104);
  } else if (theme == TH_HD) {
    // vivid colour as a soft gradient with a top sheen, a coloured glow under it; a touched key sinks 2 px
    uint16_t cv = vivid(b.color);
    fh = h - 3;
    fy = pressed ? y + 2 : y;
    if (keyOn) f = Face::flat(mix(TFT_WHITE, cv, 175));  // its macro runs: light face tinted with the colour
    else if (pressed) { f.top = mix(TFT_BLACK, cv, 80); f.mid = mix(TFT_BLACK, cv, 40); f.bot = cv; }
    else { f.top = mix(TFT_WHITE, cv, 50); f.mid = cv; f.bot = mix(TFT_BLACK, cv, 70); }
    f.y0 = fy;
    f.h = fh;
    if (!pressed && !glassKey) {
      static const uint8_t A[3] = {90, 45, 18};
      for (int k = 0; k < 3; k++) {
        float in = HD_R - 3 + 2 * k, gy = fy + fh + k + 0.5f;
        scn.line(x + in + 0.5f, gy, x + w - in - 0.5f, gy, 0.5f, cv, A[k]);
      }
    }
    scn.box(x, fy, w, fh, HD_R, 0, al, &f);
    if (keyOn) scn.ring(x, fy, w, fh, HD_R, 2, MACRO_ON_COL);              // red ring: running
    else if (!pressed) scn.line(x + HD_R + 0.5f, fy + 1.5f, x + w - HD_R - 0.5f, fy + 1.5f, 0.5f,
                                mix(TFT_WHITE, f.at(fy + 1), 90), al);     // sheen
    txt = keyOn ? atMost(cv, 110) : onColor(cv);
    icon = txt;
    sub = mix(txt, f.mid, 180);
  } else {
    // Its macro is running: the key is "on". It must look different whatever its own colour
    // (a red key stays recognisable): a light face tinted with its colour, icon and text in that
    // colour, and a red ring. E-ink: drawn inverted (black).
    if (keyOn && theme == TH_EINK) pressed = true;
    const uint16_t c = b.color;
    bool lift = !pressed && !keyOn && !glassKey && theme != TH_NEON && theme != TH_EINK;   // raised, with a shadow
    fw = lift ? w - 2 : w;
    fh = lift ? h - 3 : h;
    f = Face::flat(c);
    if (keyOn && theme != TH_EINK) {
      uint16_t face = mix(TFT_WHITE, c, 175);
      f = Face::flat(face);
      scn.box(x, y, fw, fh, 8, face);
      scn.ring(x, y, fw, fh, 8, 2, MACRO_ON_COL);                         // red ring: running
      scn.ring(x + 2, y + 2, fw - 4, fh - 4, 6, 1, mix(MACRO_ON_COL, face, 110));
      icon = txt = atMost(c, 120);                                        // dark enough on the light face
      sub = mix(txt, face, 190);
    } else
    switch (theme) {
      case TH_NEON: {                                   // dark key, glowing tube, a soft halo around it
        uint16_t glow = atLeast(c, 120);
        f = Face::flat(pressed ? glow : mix(c, TFT_BLACK, 40));
        if (!pressed) scn.ring(x - 2, y - 2, fw + 4, fh + 4, 10, 2, glow, 55);
        scn.box(x, y, fw, fh, 8, 0, al, &f);
        scn.ring(x, y, fw, fh, 8, 2, glow);
        icon = txt = pressed ? onColor(glow) : glow;
        sub = mix(txt, f.mid, 170);
        break;
      }
      case TH_GLOSSY: {                                 // light-to-dark gradient with a shine line
        uint16_t light = mix(TFT_WHITE, c, 110), dark = mix(c, TFT_BLACK, 150);
        f.top = pressed ? dark : light;
        f.bot = pressed ? light : dark;
        f.y0 = y;
        f.h = fh;
        if (lift) scn.box(x + 2, y + 3, w - 2, h - 2, 8, darken(c));
        scn.box(x, y, fw, fh, 8, 0, al, &f);
        if (!pressed) scn.line(x + 7.5f, y + 2.5f, x + fw - 7.5f, y + 2.5f, 0.5f, mix(TFT_WHITE, c, 200), al);
        icon = txt = onColor(c);
        sub = mix(txt, c, 190);
        break;
      }
      case TH_EINK: {                                   // paper: white key, black edge; touched: black
        uint16_t bg = pressed ? TFT_BLACK : TFT_WHITE, fg = pressed ? TFT_WHITE : TFT_BLACK;
        f = Face::flat(bg);
        scn.box(x, y, fw, fh, 8, bg);
        scn.ring(x, y, fw, fh, 8, 2, TFT_BLACK);
        icon = txt = fg;
        sub = pressed ? 0xC618 : 0x4208;
        break;
      }
      case TH_LIGHT: {                                  // white card, coloured strip at the bottom
        if (lift) scn.box(x + 1, y + 2, w - 1, h - 1, 8, 0xAD55);
        if (pressed) {
          f = Face::flat(c);
          icon = txt = onColor(c);
          sub = mix(txt, c, 190);
        } else {
          f = Face::flat(TFT_WHITE);
          f.stripY = y + fh - 5;
          f.strip = c;
          icon = atMost(c, 150);                        // dark enough to read on white
          txt = 0x2945;
          sub = 0x7BEF;
        }
        scn.box(x, y, fw, fh, 8, 0, al, &f);
        break;
      }
      default: {                                        // Classic: solid colour with a 3D shadow
        if (lift) scn.box(x + 2, y + 3, w - 2, h - 2, 8, darken(c));
        f = Face::flat(pressed ? TFT_WHITE : c);
        scn.box(x, y, fw, fh, 8, 0, al, &f);
        icon = txt = pressed ? atMost(c, 150) : onColor(c);
        sub = mix(txt, f.mid, 190);
      }
    }
  }

  if (keyCanvasOk) {
    scn.paint(keyCanvas, cx0, cy0);
    kc = &keyCanvas;
    kcX = cx0;
    kcY = cy0;
  } else {
    scn.draw(cx0, cy0, CELL_W, CELL_H);
  }

  if (!empty) {
    bool hasSub = b.sub.length() > 0;
    int cx = x + fw / 2, cy = fy + fh / 2;
    bool hasIcon = false;
    if (b.romIcon) { loadIcon(b.romIcon); hasIcon = true; }
    else if (b.packOff >= 0) hasIcon = loadIconPacked(b.packOff);
    else if (b.iconFile.length()) hasIcon = loadIconFile(b.iconFile);
    if (hasIcon && (iconsOnly || b.hideText)) {         // icon only: twice as big, no text
      pushIcon(cx - ICON_SIZE, fy + (fh - 2 * ICON_SIZE) / 2, 2 * ICON_SIZE, icon, f);
    } else if (hasIcon) {
      pushIcon(cx - ICON_SIZE / 2, fy + 3, ICON_SIZE, icon, f);
      keyText(HD_LABEL, b.label, cx, fy + 40, txt, f, fw - 6);
      if (hasSub) keyText(HD_SUB, b.sub, cx, fy + 54, sub, f, fw - 6);
    } else {                                            // text only: the big font if the label fits
      bool big = fontWidth(HD_BIG, b.label) <= fw - 8;
      keyText(big ? HD_BIG : HD_LABEL, b.label, cx, hasSub ? cy - 8 : cy, txt, f, fw - 6);
      if (hasSub) keyText(HD_SUB, b.sub, cx, cy + 15, sub, f, fw - 6);
    }
  }

  if (kc) {
    kc = nullptr;
    keyCanvas.pushSprite(cx0, cy0);                     // the finished key, in one go
  }
}

// ---------------- Status bar ----------------
//  [<] [logo][apps][M][sync]   [P][key][moon][gear][wifi][bt] [. o . .] [>]     moon = clock screen now
//  apps = desktop / phone / plug, sync = yellow while a sync arrives, P (pink neon) = Optimize is on,
//  key = a new random password
// Every item is a 20 x 20 tile like the NDeck logo: rounded (radius 4), filled, with a dark glyph
// in it the size of the logo's N. 4 px apart, and 4 px from the top and bottom of the 28 px bar.
// The page dots sit right of the tiles, before the > arrow; the tiles move left to make room.
static const int ICON_Y = BAR_H / 2;
static const int BAR_ICON = 20, BAR_ICON_Y = (BAR_H - BAR_ICON) / 2, BAR_GAP = 4, BAR_R = 4;
static const int BAR_INK = 0x0841;                              // the logo's ink (#0b0b0c)
static const int DOT_GAP = 6;                                   // page dots: 5 px wide, 6 px apart
static const int LOGO_X  = 20 + BAR_GAP;                        // 24: the NDeck logo (< ends at 20)
static const int APPS_X  = LOGO_X + BAR_ICON + BAR_GAP;         // 48: which apps use the deck (desktop / phone / plug)
static const int BAR_RIGHT = SCR_W - 24 - BAR_GAP;              // 292: the > arrow starts at 296
static const int NAV_W  = 44;       // touch zone width of < and >
int barDotsW() { int n = pages.size(); return n > 1 ? (n - 1) * DOT_GAP + 5 : 0; }
int barBtX()   { return BAR_RIGHT - (barDotsW() ? barDotsW() + BAR_GAP : 0) - BAR_ICON; }
int barWifiX() { return barBtX() - BAR_GAP - BAR_ICON; }
int barGearX() { return barWifiX() - BAR_GAP - BAR_ICON; }
int barMoonX() { return barGearX() - BAR_GAP - BAR_ICON; }
int barKeyX()  { return barMoonX() - BAR_GAP - BAR_ICON; }   // the password generator
// the neon badges glow 2 px around their tile: they sit 2 px further out, so the gap you see
// (glow to glow, glow to the key) is the same 4 px as between the other tiles
static const int NEON_GLOW = 2;
extern bool sdTileOn();
int barSdX()   { return barKeyX() - BAR_GAP - BAR_ICON; }   // the orange SD card tile (a card is in)
int barOptX()  { return (sdTileOn() ? barSdX() : barKeyX()) - BAR_GAP - NEON_GLOW - BAR_ICON; }

int rssiToLevel(int rssi) {
  if (rssi > -55) return 4;
  if (rssi > -65) return 3;
  if (rssi > -75) return 2;
  return 1;
}

// The bar is drawn as one scene of smooth shapes (see "Smooth shapes"): rounded tiles with
// anti-aliased corners, glyphs blended into them, soft arrows and dots. A tile that changes (WiFi,
// Bluetooth, apps, sync, the macro's M...) redraws only its columns of that scene, each pixel
// sent once with its final colour: no clearing first, so nothing blinks.

// a bar tile at x: filled with col, like the logo; returns the glyph's colour. E-ink: black with
// a white glyph like its logo, or white with a black edge when off (no colour to say "off" there).
uint16_t tileShapes(int x, uint16_t col, bool on = true) {
  int y = BAR_ICON_Y;
  if (theme == TH_EINK) {
    if (on) { scn.box(x, y, BAR_ICON, BAR_ICON, BAR_R, TFT_BLACK); return TFT_WHITE; }
    scn.box(x, y, BAR_ICON, BAR_ICON, BAR_R, TFT_WHITE);
    scn.ring(x, y, BAR_ICON, BAR_ICON, BAR_R, 1, TFT_BLACK);
    return TFT_BLACK;
  }
  scn.box(x, y, BAR_ICON, BAR_ICON, BAR_R, col);
  return BAR_INK;
}
uint16_t barTileFill(uint16_t col, bool on = true) { return theme == TH_EINK ? (on ? TFT_BLACK : TFT_WHITE) : col; }

// a tile with an IS_<name> glyph (12 x 12, 4-bit alpha) in the middle
// under: a second glyph drawn faded below it (the WiFi fan, with the arcs not received)
void glyphTile(int x, uint16_t col, const uint8_t* glyph, bool on = true, const uint8_t* under = nullptr) {
  uint16_t ink = tileShapes(x, col, on);
  int o = (BAR_ICON - ICON_BAR_SIZE) / 2;
  if (under) scn.glyph(under, ICON_BAR_SIZE, x + o, BAR_ICON_Y + o, mix(ink, barTileFill(col, on), 70));
  scn.glyph(glyph, ICON_BAR_SIZE, x + o, BAR_ICON_Y + o, ink);
}

// The bar's letters (the pink P, the macro's M): bold strokes 8 x 10, centred in the 20 px tile
// (6 px each side, 5 px above and below), like the 12 px glyphs. Smooth curves and diagonals.
void letterShapes(char ch, int x, int y, uint16_t ink) {      // x, y: the tile's top-left
  float ox = x + 6, oy = y + 5;
  scn.box(ox, oy, 2, 10, 0, ink);                               // the left stem
  if (ch == 'P') {
    scn.ring(ox, oy, 8, 7, 3.5f, 2, ink);                       // the bowl
  } else {
    scn.box(ox + 6, oy, 2, 10, 0, ink);                         // the right stem
    scn.line(ox + 1, oy + 1, ox + 4, oy + 5.5f, 1, ink);        // the V between them
    scn.line(ox + 7, oy + 1, ox + 4, oy + 5.5f, 1, ink);
  }
}

// the Bluetooth rune: 12 px tall, like the logo's N, 2 px strokes
void btShapes(int x, uint16_t ink) {
  float cx = x + BAR_ICON / 2.0f, cy = ICON_Y + 0.5f, h = 6, a = 3, hw = 0.9f;
  scn.line(cx, cy - h, cx, cy + h, hw, ink);
  scn.line(cx, cy - h, cx + a, cy - a, hw, ink);
  scn.line(cx + a, cy - a, cx - a, cy + a, hw, ink);
  scn.line(cx, cy + h, cx + a, cy + a, hw, ink);
  scn.line(cx + a, cy + a, cx - a, cy - a, hw, ink);
}

// Exclusive badges in the bar, left of the key: Optimize (pink "P"), then the music note.
int barMusicX() { return optimizeOn ? barOptX() - NEON_GLOW - BAR_GAP - NEON_GLOW - BAR_ICON : barOptX(); }
// the music note goes only where it fits: never over the apps tile or the macro's "M"
// the note needs room left of the other badges; it keeps clear only of the M and the sync tile
// that show now (it used to keep room for one always, so with an SD card it never fit)
extern bool macroPlaying(); extern uint32_t syncUntil;
bool musicFits() {
  int used = APPS_X + BAR_ICON + BAR_GAP;           // right of the apps tile
  if (macroPlaying()) used += BAR_ICON + BAR_GAP + 2;
  if (syncUntil) used += BAR_ICON + BAR_GAP;
  return barMusicX() - NEON_GLOW >= used + NEON_GLOW;
}

// Optimize is on: a pink neon "P" tile left of the key. A dark core with a bold pink P and a
// pink glow around it (two rings, 2 px: it stays inside the gap to the next tile). An exclusive
// feature's badge: its colours are fixed, never the theme's (not even the glow, which doesn't
// blend into the bar), so it looks the same on every theme, E-ink included. It doesn't pulse,
// so it costs nothing after it is drawn.
static const uint16_t OPT_NEON = 0xF95A, OPT_NEON_INK = 0xFC7E, OPT_CORE = 0x18A2;   // #ff2bd6, #ff8cf0
static const uint16_t OPT_GLOW_IN = 0xA0F2, OPT_GLOW_OUT = 0x5869;                   // the pink, dimmed
// Music playing: purple, #b14dff tube, #dcb0ff glyph, the glow dimmed. Fixed on every theme too.
static const uint16_t MUSIC_NEON = 0xB27F, MUSIC_NEON_INK = 0xDD9F, MUSIC_GLOW_IN = 0x6973, MUSIC_GLOW_OUT = 0x30A9;

// a neon badge tile at x, y: glow (2 px around it), dark core, bright edge. Never the theme's colours.
void neonShapes(int x, int y, uint16_t edge, uint16_t glowIn, uint16_t glowOut) {
  scn.box(x - 2, y - 2, BAR_ICON + 4, BAR_ICON + 4, BAR_R + 2, glowOut);   // the glow: fainter outside
  scn.box(x - 1, y - 1, BAR_ICON + 2, BAR_ICON + 2, BAR_R + 1, glowIn);
  scn.box(x, y, BAR_ICON, BAR_ICON, BAR_R, OPT_CORE);
  scn.ring(x, y, BAR_ICON, BAR_ICON, BAR_R, 1, edge);                       // the neon tube's edge
}
void neonGlyphShapes(int x, int y, const uint8_t* glyph, uint16_t edge, uint16_t ink, uint16_t glowIn, uint16_t glowOut) {
  neonShapes(x, y, edge, glowIn, glowOut);
  int o = (BAR_ICON - ICON_BAR_SIZE) / 2;
  scn.glyph(glyph, ICON_BAR_SIZE, x + o, y + o, ink);
}

// deck bar layout: logo 24..44, apps tile 48..68, then the macro "M" tile while a macro plays,
// 72..92 (its glow reaches 70..94 x 2..26), then the sync tile. No page name: the dots on the
// right say which page is on screen.
static const int BADGE_TILE_X = APPS_X + BAR_ICON + BAR_GAP, BADGE_X = BADGE_TILE_X - 2, BADGE_Y = 2,
                 BADGE_W = BAR_ICON + 5, BADGE_H = BAR_ICON + 5;
// the macro's "M": a solid red neon tile pulsing (its fill and glow breathe) with a white "M",
// right of the apps tile. E-ink: black with a white M (no colour there).
void macroShapes() {
  float s = 0.5f - 0.5f * cosf(2 * PI * (millis() % 1200) / 1200.0f);   // 0..1..0, 1.2 s
  int x = BADGE_TILE_X, y = BAR_ICON_Y;
  uint8_t aOut = (uint8_t)(60 * (0.35f + 0.65f * s)), aIn = (uint8_t)(130 * (0.35f + 0.65f * s));
  scn.ring(x - 2, y - 2, BAR_ICON + 4, BAR_ICON + 4, BAR_R + 2, 1, MACRO_ON_COL, aOut);   // glow, brighter inside
  scn.box(x - 1, y - 1, BAR_ICON + 2, BAR_ICON + 2, BAR_R + 1, MACRO_ON_COL, aIn);
  // the fill: deep red (#7a1418) at the low point, the bright macro red at the peak
  uint16_t core = theme == TH_EINK ? TFT_BLACK : mix(MACRO_ON_COL, MACRO_DEEP_COL, (uint8_t)(110 + 145 * s));
  scn.box(x, y, BAR_ICON, BAR_ICON, BAR_R, core);
  letterShapes('M', x, y, TFT_WHITE);
}

// A sync is arriving: the yellow tile right of the apps tile (right of the "M" while a macro plays)
static const uint16_t SYNC_COL = 0xFEA0;      // #ffd400
uint32_t syncUntil = 0;                         // 0: no sync; else when the tile goes by itself
int syncX = -1;                                 // where the tile is drawn (-1: not on screen)

void logoShapes(int x, int y, int s);

// Everything in the deck's bar (or, locked, the lock screen's bar: the logo)
// ---------------- microSD (TF) card ----------------
// The CYD's card slot is wired to the VSPI pins (CS 5, SCK 18, MISO 19, MOSI 23) and the touch panel
// uses the same VSPI peripheral on its own pins. The card borrows the bus only while it is read
// (a probe: is a card there, how big, how full) or formatted, then the touch panel gets it back.
// Nothing stays mounted: the figures below are what the last probe found.
static const int SD_CS = 5, SD_SCK = 18, SD_MISO = 19, SD_MOSI = 23;
struct SdCard {
  bool present = false;      // a card answered
  bool mounted = false;      // it has a FAT file system the deck can read
  bool ndeck = false;        // formatted by the deck (its NDECK folder is there)
  uint8_t type = 0;          // CARD_MMC / CARD_SD / CARD_SDHC
  uint8_t fat = 0;           // FS_FAT12 / 16 / 32
  uint64_t size = 0;         // the card's raw capacity
  uint64_t total = 0, used = 0;   // the file system's space
  uint32_t checked = 0;      // millis() of the last probe
  uint8_t job = 0;           // SDJ_*: a format asked for by the web panel / serial
  char err[40] = "";
} sdCard;
enum : uint8_t { SDJ_IDLE, SDJ_FORMAT, SDJ_FORMATTING, SDJ_DONE, SDJ_FAILED };
uint32_t sdNextProbe = 0;
void showToast(const String& msg, uint16_t col);
void drawBadges();
bool barShown();
static const uint16_t SD_COL = 0xFD20;                 // orange: the SD tile and the card's colour everywhere
static const uint16_t PWKEY_COL = 0x2EB7;              // teal (#2dd4bf): the password generator's key

const char* sdTypeName(uint8_t t) { return t == CARD_SDHC ? "SDHC" : t == CARD_SD ? "SD" : t == CARD_MMC ? "MMC" : "-"; }
const char* sdFatName(uint8_t f) { return f == FS_FAT32 ? "FAT32" : f == FS_FAT16 ? "FAT16" : f == FS_FAT12 ? "FAT12" : "-"; }

// "512 KB", "14.2 MB", "29.72 GB"
String fmtSize(uint64_t b) {
  char t[16];
  if (b >= 1000ULL * 1024 * 1024) snprintf(t, sizeof(t), "%.2f GB", b / 1073741824.0);
  else if (b >= 1024ULL * 1024) snprintf(t, sizeof(t), "%.1f MB", b / 1048576.0);
  else if (b >= 1024) snprintf(t, sizeof(t), "%u KB", (unsigned)(b / 1024));
  else snprintf(t, sizeof(t), "%u B", (unsigned)b);
  return t;
}

void sdBusToCard() { touchSPI.end(); touchSPI.begin(SD_SCK, SD_MISO, SD_MOSI, SD_CS); }
void sdBusToTouch() { touchSPI.end(); touchSPI.begin(XPT_CLK, XPT_MISO, XPT_MOSI, XPT_CS); }

// Reads the card's figures while it is open on drive pdrv (mounted: its FAT is readable).
void sdReadFigures(uint8_t pdrv) {
  char drv[3] = {(char)('0' + pdrv), ':', 0};
  FATFS* fs = nullptr;
  DWORD freeClust = 0;
  sdCard.total = sdCard.used = 0;
  sdCard.fat = 0;
  if (f_getfree(drv, &freeClust, &fs) == FR_OK && fs) {
    uint64_t clust = (uint64_t)fs->csize * 512;
    sdCard.total = (uint64_t)(fs->n_fatent - 2) * clust;
    uint64_t freeB = (uint64_t)freeClust * clust;
    sdCard.used = sdCard.total > freeB ? sdCard.total - freeB : 0;
    sdCard.fat = fs->fs_type;
  }
  char dir[9] = {drv[0], ':', '/', 'N', 'D', 'E', 'C', 'K', 0};
  FILINFO fi;
  sdCard.ndeck = f_stat(dir, &fi) == FR_OK && (fi.fattrib & AM_DIR);
}

// Looks for a card and reads its figures. Returns true when what the deck knows changed
// (a card came or went, or it was formatted).
bool sdProbe() {
  bool wasPresent = sdCard.present, wasMounted = sdCard.mounted;
  sdBusToCard();
  uint8_t pdrv = sdcard_init(SD_CS, &touchSPI, 20000000);
  sdCard.present = sdCard.mounted = false;
  if (pdrv != 0xFF) {
    sdCard.mounted = sdcard_mount(pdrv, "/sd", 1, false);
    sdCard.type = sdcard_type(pdrv);                    // set when the card answered, even without a FAT
    sdCard.present = sdCard.type != CARD_NONE;
    sdCard.size = sdCard.present ? (uint64_t)sdcard_num_sectors(pdrv) * 512 : 0;
    if (sdCard.mounted) sdReadFigures(pdrv);
    else { sdCard.total = sdCard.used = 0; sdCard.fat = 0; sdCard.ndeck = false; }
    sdcard_unmount(pdrv);
    sdcard_uninit(pdrv);
  }
  sdBusToTouch();
  sdCard.checked = millis();
  return sdCard.present != wasPresent || sdCard.mounted != wasMounted;
}

// Formats the card FAT32 (FAT12/16 only on very small cards) and makes its NDECK folder. Every file
// on the card is lost. Runs from the loop (it takes a few seconds on a big card).
bool sdFormat() {
  sdCard.err[0] = 0;
  sdBusToCard();
  uint8_t pdrv = sdcard_init(SD_CS, &touchSPI, 20000000);
  bool ok = false;
  if (pdrv == 0xFF) {
    strlcpy(sdCard.err, "no drive free", sizeof(sdCard.err));
  } else {
    char drv[3] = {(char)('0' + pdrv), ':', 0};
    bool mounted = sdcard_mount(pdrv, "/sd", 1, false);     // wakes the card up (and tells if it is there)
    if (sdcard_type(pdrv) == CARD_NONE) {
      strlcpy(sdCard.err, "no SD card", sizeof(sdCard.err));
    } else {
      if (mounted) f_mount(NULL, drv, 0);                    // the old file system goes
      const UINT WORK = 16384;                               // a bigger buffer writes the FAT faster
      BYTE* work = (BYTE*)malloc(WORK);
      if (!work) strlcpy(sdCard.err, "out of memory", sizeof(sdCard.err));
      else {
        FRESULT r = f_mkfs(drv, FM_ANY, 0, work, WORK);
        free(work);
        if (r != FR_OK) snprintf(sdCard.err, sizeof(sdCard.err), "format failed (%d)", (int)r);
        else ok = true;
      }
    }
    sdcard_unmount(pdrv);
    sdcard_uninit(pdrv);
  }
  if (ok) {                                                  // mount the new FAT and mark it as the deck's
    pdrv = sdcard_init(SD_CS, &touchSPI, 20000000);
    if (pdrv != 0xFF) {
      char dir[9] = {(char)('0' + pdrv), ':', '/', 'N', 'D', 'E', 'C', 'K', 0};
      if (sdcard_mount(pdrv, "/sd", 1, false)) f_mkdir(dir);
      else { ok = false; strlcpy(sdCard.err, "no file system after format", sizeof(sdCard.err)); }
      sdcard_unmount(pdrv);
      sdcard_uninit(pdrv);
    }
  }
  sdBusToTouch();
  sdProbe();
  Serial.printf("SD format: %s %s\n", ok ? "ok" : "FAILED", sdCard.err);
  return ok;
}

// The loop's part: a format asked for, then a probe now and then while nobody touches the deck
// (every 5 s on the Storage screen, else every 30 s). A card that comes or goes is told once.
void drawAbout();
extern bool aboutMode;
extern uint8_t aboutPage;
void sdTick(uint32_t idleMs) {
  if (sdCard.job == SDJ_FORMAT) {
    sdCard.job = SDJ_FORMATTING;
    showToast("Formatting the SD card...", SD_COL);
    bool ok = sdFormat();
    sdCard.job = ok ? SDJ_DONE : SDJ_FAILED;
    showToast(ok ? String("SD card formatted (") + sdFatName(sdCard.fat) + ")" : String("SD card: ") + sdCard.err, ok ? SD_COL : BAD_COL);
    if (barShown()) drawBadges();
    if (aboutMode) drawAbout();
    sdNextProbe = millis() + 30000;
    return;
  }
  if ((int32_t)(millis() - sdNextProbe) < 0 || idleMs < 3000) return;
  bool storageOpen = aboutMode && aboutPage;
  sdNextProbe = millis() + (storageOpen ? 5000 : 30000);
  if (!sdProbe()) return;
  Serial.printf("SD card: %s %s %s\n", sdCard.present ? "in" : "out", sdTypeName(sdCard.type), fmtSize(sdCard.size).c_str());
  if (sdCard.present) showToast(sdCard.mounted ? "SD card " + fmtSize(sdCard.size) : String("SD card not formatted"), SD_COL);
  else showToast("SD card removed", TXT_DIM);
  if (barShown()) drawBadges();
  if (aboutMode) drawAbout();
}

bool sdTileOn() { return sdCard.present; }

void barShapes() {
  uint16_t fg = barFg();
  if (theme == TH_EINK) scn.box(0, BAR_H - 1, SCR_W, 1, 0, TFT_BLACK);
  if (theme == TH_HD && !lockMode) scn.box(0, BAR_H - 1, SCR_W, 1, 0, HD_BAR_LINE);
  if (lockMode) { logoShapes(8, BAR_ICON_Y, BAR_ICON); return; }   // "NDeck" is written next to it
  // Bluetooth (green tile = connected, red = not) and WiFi (the fan, its arcs solid as far as the
  // signal reaches, the rest faded; crossed out with no WiFi)
  bool bt = ble.isConnected();
  btShapes(barBtX(), tileShapes(barBtX(), bt ? OK_COL : BAD_COL, bt));
  if (wifiLevel > 0)
    glyphTile(barWifiX(), OK_COL, wifiLevel == 1 ? IS_wifi_1_bar : wifiLevel == 2 ? IS_wifi_2_bar : IS_wifi, true, IS_wifi);
  else glyphTile(barWifiX(), BAD_COL, IS_wifi_off, false);
  int np = pages.size();
  if (np > 1) {                                     // < and > : the pages around this one
    const float l[6] = {10, ICON_Y + 0.5f, 21, ICON_Y - 7.0f, 21, ICON_Y + 8.0f};
    const float r[6] = {SCR_W - 13.0f, ICON_Y + 0.5f, SCR_W - 24.0f, ICON_Y - 7.0f, SCR_W - 24.0f, ICON_Y + 8.0f};
    scn.poly(l, 3, fg);
    scn.poly(r, 3, fg);
    int x0 = BAR_RIGHT - barDotsW() + 2;            // the page dots: this page is the bright one
    for (int i = 0; i < np; i++)
      scn.disc(x0 + i * DOT_GAP + 0.5f, ICON_Y + 0.5f, 2.5f, i == page ? fg : theme == TH_EINK ? 0xC618 : 0x4208);
  }
  logoShapes(LOGO_X, BAR_ICON_Y, BAR_ICON);          // NDeck logo; right of it the apps tile, the M, the sync tile
  glyphTile(barGearX(), GEAR_COL, IS_settings);
  glyphTile(barMoonX(), 0xBDFF, IS_bedtime);        // clock screen now
  glyphTile(barKeyX(), PWKEY_COL, IS_vpn_key);        // a new random password
  if (sdCard.present) glyphTile(barSdX(), SD_COL, IS_sd_card);   // a microSD card is in (tap: Storage)
  // which apps use the deck (the manager says, with the lock check): a desktop for the web panel
  // on the PC, a phone for the phone remote, a plug for both. Nothing when none is open.
  if (appsOn == 'D' || appsOn == 'P' || appsOn == 'B')
    glyphTile(APPS_X, appsOn == 'D' ? 0x3D9F : appsOn == 'P' ? 0x46A5 : 0xFD20,   // blue, green, amber
              appsOn == 'D' ? IS_desktop_windows : appsOn == 'P' ? IS_smartphone : IS_power);
  if (macroPlaying()) macroShapes();
  syncX = -1;
  if (syncUntil) {
    syncX = macroPlaying() ? BADGE_TILE_X + BAR_ICON + BAR_GAP + 2 : BADGE_TILE_X;
    // with a macro, Optimize and an SD card at once there is no room for it: the P stays readable
    if (optimizeOn && syncX + BAR_ICON > barOptX() - NEON_GLOW) syncX = -1;
    else glyphTile(syncX, SYNC_COL, IS_sync);
  }
  if (optimizeOn) {
    neonShapes(barOptX(), BAR_ICON_Y, OPT_NEON, OPT_GLOW_IN, OPT_GLOW_OUT);
    letterShapes('P', barOptX(), BAR_ICON_Y, OPT_NEON_INK);
  }
  if (musicOn && musicFits())                       // music playing on the PC: a purple note
    neonGlyphShapes(barMusicX(), BAR_ICON_Y, IS_music_note, MUSIC_NEON, MUSIC_NEON_INK, MUSIC_GLOW_IN, MUSIC_GLOW_OUT);
}

// redraw the bar's columns x0..x1 (x1 not included) as they should be now
void barArea(int x0, int x1) {
  scn.clear(barBg());
  barShapes();
  scn.draw(x0, 0, x1 - x0, BAR_H);
}
bool barShown() { return !deckHidden() && !toastUntil && !inSettings; }

void drawBtIcon() {
  if (!barShown()) return;                          // bar is hidden / covered
  barArea(barBtX(), barBtX() + BAR_ICON);
}
void drawWifiIcon() {
  if (!barShown()) return;
  barArea(barWifiX(), barWifiX() + BAR_ICON);
}
void drawAppsIcon() {
  if (!barShown() || lockMode) return;              // locked: no app, and "NDeck" is there
  barArea(APPS_X, APPS_X + BAR_ICON);
}
// the badges left of the key (Optimize, music): they move when one comes or goes
void drawBadges() {
  if (!barShown() || lockMode) return;
  barArea(APPS_X + BAR_ICON, barMoonX());
}
// right of the apps tile: the macro's M and the sync tile (it moves right while a macro plays)
void drawBadgeArea() { drawBadges(); }              // the music note may come or go with them
void drawMusicIcon() { drawBadges(); }
void drawOptIcon() { drawBadges(); }

// short message over the top bar (e.g. "Opening Discord on the PC")
void showToast(const String& msg, uint16_t col) {
  if (deckHidden()) return;
  tft.fillRect(0, 0, SCR_W, BAR_H, col);
  tft.useFont(HD_LABEL);                               // smooth text, like the keys
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, col, false);
  tft.drawString(msg, SCR_W / 2, ICON_Y + 1);
  toastUntil = millis() + 2500;
  if (toastUntil == 0) toastUntil = 1;
}

// ---------------- NDeck logo ----------------
// The logo as a URL-encoded SVG (for the deck's own web page)
#define NDECK_SVG_URI "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%2344d62c'/%3E%3Cg fill='%230b0b0c'%3E%3Crect x='16' y='13' width='9' height='31'/%3E%3Crect x='39' y='13' width='9' height='31'/%3E%3Cpolygon points='16,13 25,13 48,44 39,44'/%3E%3Ccircle cx='24' cy='52' r='2.5'/%3E%3Ccircle cx='32' cy='52' r='2.5'/%3E%3Ccircle cx='40' cy='52' r='2.5'/%3E%3C/g%3E%3C/svg%3E"
// Same shapes as server/deck/static/deck/ndeck.svg, on a 64-unit grid: green rounded square,
// a black "N" (two bars + a diagonal) and three page dots. x, y = top-left, s = size in pixels.
static const uint16_t LOGO_GREEN = 0x46A5;   // #44d62c, the manager's accent colour
static const uint16_t LOGO_INK = 0x0841;     // #0b0b0c
// Smooth shapes at the logo's exact proportions (static/deck/logo/ndeck-180.png): nothing is
// rounded to whole pixels, the edges are anti-aliased instead. (Rounded, the three dots of the
// 20 px logo fell 2 px apart, unevenly, and ran together into a line under the N.)
void logoShapes(int x, int y, int s) {
  const float k = s / 64.0f;
  auto X = [&](float v) { return x + v * k; };
  auto Y = [&](float v) { return y + v * k; };
  scn.box(x, y, s, s, 14 * k, LOGO_GREEN);
  scn.box(X(16), Y(13), 9 * k, 31 * k, 0, LOGO_INK);                   // left bar
  scn.box(X(39), Y(13), 9 * k, 31 * k, 0, LOGO_INK);                   // right bar
  const float d[8] = {X(16), Y(13), X(25), Y(13), X(48), Y(44), X(39), Y(44)};   // diagonal
  scn.poly(d, 4, LOGO_INK);
  // page dots: on pixel centres, a whole number of pixels apart (3 at least: a gap stays between them)
  const float r = k < 0.5f ? 0.65f : 2.6f * k, gap = max(3.0f, roundf(8 * k));   // small: one solid pixel each
  const float dx = floorf(X(32)) + 0.5f, dy = floorf(Y(52)) + 0.5f;
  for (int i = -1; i <= 1; i++) scn.disc(dx + i * gap, dy, r, LOGO_INK);
}
// the logo at x, y, s pixels; around: the colour it sits on (wall: or that wallpaper)
void drawLogo(int x, int y, int s, uint16_t around = TFT_BLACK, int8_t wall = -1) {
  scn.clear(around, wall);
  logoShapes(x, y, s);
  scn.draw(x, y, s, s);
}

// Small logo for the top bars (20 px, vertically centred in a 28 px bar). Always the brand's own
// green and ink, on every theme (E-ink too): like the neon badges, it never takes the theme's colours.
static const int LOGO_S = 20;
void drawBarLogo(int x, int y = 4) { drawLogo(x, y, LOGO_S, barBg()); }

// boot: logo, name and version while the pages, icons and Bluetooth load
void drawSplash() {
  tft.fillScreen(TFT_BLACK);
  drawLogo((SCR_W - 96) / 2, 40, 96);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.setTextFont(4);
  tft.drawString("NDeck", SCR_W / 2, 166);
  tft.setTextFont(2);
  tft.setTextColor(TXT_DIM, TFT_BLACK);
  tft.drawString("v" FW_VERSION "  -  starting...", SCR_W / 2, 194);
}

// ---------------- Firmware update screens ----------------
// While a new firmware is written over USB the ESP32 runs its ROM bootloader (none of this
// code), and the panel's reset is wired to the chip's, so the screen can't be drawn *during*
// the write. Instead: "Updating firmware" is shown right before (the upload script sends
// FLASH over serial), and "Update complete" on the first boot of the new firmware.
static const uint16_t FLASH_COL = 0xFD20;   // amber: busy, don't unplug
static const int FLASH_BAR_X = 50, FLASH_BAR_Y = 206, FLASH_BAR_W = SCR_W - 100, FLASH_BAR_H = 8;

void drawFlashBar(int pct, uint16_t col, int phase = -1) {
  tft.fillRoundRect(FLASH_BAR_X, FLASH_BAR_Y, FLASH_BAR_W, FLASH_BAR_H, 4, 0x2945);
  if (phase >= 0) {                     // busy: a segment sliding along the track
    int seg = FLASH_BAR_W / 4, x = FLASH_BAR_X + phase % (FLASH_BAR_W + seg) - seg;
    int x0 = max(x, FLASH_BAR_X), x1 = min(x + seg, FLASH_BAR_X + FLASH_BAR_W);
    if (x1 > x0) tft.fillRoundRect(x0, FLASH_BAR_Y, x1 - x0, FLASH_BAR_H, 4, col);
  } else if (pct > 0) {
    tft.fillRoundRect(FLASH_BAR_X, FLASH_BAR_Y, FLASH_BAR_W * min(pct, 100) / 100, FLASH_BAR_H, 4, col);
  }
}

void drawFlashScreen(const char* title, const String& sub, uint16_t col) {
  flashScreenOn = true;                                 // no bar icon (WiFi, Bluetooth...) is drawn over it
  tft.fillScreen(TFT_BLACK);
  drawLogo((SCR_W - 80) / 2, 30, 80);
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(4);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.drawString(title, SCR_W / 2, 140);
  tft.setTextFont(2);
  tft.setTextColor(col, TFT_BLACK);
  tft.drawString(sub, SCR_W / 2, 172);
}

// "Updating firmware" with the sliding amber bar, for ms milliseconds
void updatingScreen(uint32_t ms) {
  idleMode = playerMode = inSettings = netMode = aboutMode = claudeMode = mktMode = prMode = false;
  dimmed = false;
  setBacklight(255);
  drawFlashScreen("Updating firmware", "Do not unplug NDeck", FLASH_COL);
  Serial.println("FLASH ready");
  Serial.flush();
  for (uint32_t t0 = millis(), ph = 0; millis() - t0 < ms; ph += 6) {
    drawFlashBar(0, FLASH_COL, ph);
    delay(25);
  }
}

// "Update complete" with the green bar filling up
void updatedScreen() {
  setBacklight(255);
  drawFlashScreen("Update complete", "Now running v" FW_VERSION, OK_COL);
  Serial.println("UPDATED v" FW_VERSION);
  for (int p = 0; p <= 100; p += 2) { drawFlashBar(p, OK_COL); delay(30); }
  delay(2000);
}

// FLASH over serial: the upload is about to start. Shows the screen and waits for the reset
// into the bootloader; if no upload comes, restarts after 30 s.
void flashWaitScreen() {
  updatingScreen(30000);
  ESP.restart();
}

// Test button / FLASHTEST: both screens as during a real update, then back to the deck.
// Nothing is written. Runs from loop() so the web request is answered first.
volatile bool flashTestPending = false;
void redraw();
void flashTestTick() {
  if (!flashTestPending) return;
  flashTestPending = false;
  updatingScreen(5000);
  updatedScreen();
  flashScreenOn = false;
  lastActivity = millis();
  setBacklight(fullBacklight());
  redraw();
}

// First boot of a firmware that wasn't running before (told apart by the build's hash)
void showUpdatedOnce() {
  const esp_app_desc_t* d = esp_ota_get_app_description();
  char id[17];
  for (int i = 0; i < 8; i++) sprintf(id + i * 2, "%02x", d->app_elf_sha256[i]);
  String last = prefs.getString("build", "");
  Serial.printf("Build %s (last %s)\n", id, last.length() ? last.c_str() : "none");
  if (last == id) return;
  prefs.putString("build", id);
  updatedScreen();
}

void drawVersionBadge(int x, int y, uint16_t bg);
void drawSettingsHeader(const char* title);
String fitText(const String& s, int maxW);
void drawBar() {
  if (inSettings) { toastUntil = 0; drawSettingsHeader("Settings"); return; }
  toastUntil = 0;
  barArea(0, SCR_W);                         // the whole bar, each pixel once
}

bool pageOnScreen = false;    // the deck page is showing: page changes need no full clear
void enterLock();
void drawLockScreen();
extern uint8_t unlockPhase;

void drawPage() {
  if (lockMode || locked) {                  // nobody logged in: the lock screen instead of the keys
    if (!lockMode) enterLock();
    else if (!unlockPhase) drawLockScreen();
    return;
  }
  // Nothing is cleared first (that made the screen blink): the bar and every key cell are drawn
  // whole, each pixel once. Only the 2 px under the last row are no cell's.
  if (!pageOnScreen) keysBg(0, BAR_H + ROWS * CELL_H, SCR_W, SCR_H - BAR_H - ROWS * CELL_H);
  pageOnScreen = true;
  drawBar();
  for (int i = 0; i < 12; i++) drawButton(i, false);
}

// ---------------- Settings screen (Android-style list) ----------------
//  <- Settings                                 [logo]
//  (wifi)  Network & internet / Vic AP 201          >
//  (bt)    Bluetooth / Connected - 1 paired PC      >
//  (sun)   =========o----------             80%
//  (layers) Theme / Classic                 o o o o o
//  (Tt)    Button labels / Icons + text         [==o]
//  (chip)  About NDeck / v2.8 - ESP32           >
// Tiles: coloured rounded squares with a white icon. Rows are 35 px, the whole row is the target.
// About NDeck opens the system cards (CPU / memory / storage).
static const int CARD_Y = 32, CARD_H = 118, CARD_W = 102;
static const int NET_Y = 154, NET_H = 38;
static const int BRI_Y = 196, BRI_H = 40;
static const int BTN_W = 48;

uint32_t appUsed = 0, appTotal = 0;

int cardX(int i) { return 4 + i * (CARD_W + 4); }

void drawCardFrame(int i, const uint8_t* icon, const char* title, uint16_t accent) {
  int x = cardX(i);
  tft.fillRoundRect(x, CARD_Y, CARD_W, CARD_H, 8, CARD_BG);
  drawIcon(icon, x + 6, CARD_Y + 5, accent, CARD_BG);
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, CARD_BG);
  tft.drawString(title, x + 38, CARD_Y + 19);
}

// prints one value line inside a card (line 0..3), padded to clear old text. The small font, like the
// Firmware box's details: the smooth fonts are wider than the old bitmap ones and broke out of the cards.
void cardLine(int i, int line, const String& s, uint16_t col = TFT_WHITE, int font = 1) {
  int x = cardX(i) + 7;
  int y = CARD_Y + 46 + line * 17;
  tft.setTextFont(font);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(col, CARD_BG);
  tft.setTextPadding(CARD_W - 12);
  tft.drawString(s, x, y);
  tft.setTextPadding(0);
}

void drawCardValues() {
  // CPU
  uint32_t s = millis() / 1000;
  char up[20];
  if (s >= 86400) snprintf(up, sizeof(up), "up %lud %02luh", s / 86400, (s / 3600) % 24);
  else            snprintf(up, sizeof(up), "up %02lu:%02lu:%02lu", s / 3600, (s / 60) % 60, s % 60);
  cardLine(0, 0, String(ESP.getCpuFreqMHz()) + " MHz");
  cardLine(0, 1, String(ESP.getChipCores()) + " cores");
  cardLine(0, 2, up, TXT_DIM);
  cardLine(0, 3, String(ESP.getChipModel()) + " r" + ESP.getChipRevision(), TXT_DIM, 1);

  // Memory (heap)
  uint32_t heap = ESP.getHeapSize(), freeH = ESP.getFreeHeap();
  int usedPct = (heap - freeH) * 100 / heap;
  cardLine(1, 0, "used " + String(usedPct) + "%");
  cardLine(1, 1, "free " + fmtKB(freeH), TXT_DIM);
  cardLine(1, 2, "of " + fmtKB(heap), TXT_DIM);
  drawProgress(cardX(1) + 7, CARD_Y + 102, CARD_W - 14, 7, usedPct,
               usedPct > 85 ? BAD_COL : 0x0596);

  // Storage: internal flash and the SD card, each a line and a bar (tap the card: the Storage screen)
  {
    uint64_t flash = ESP.getFlashChipSize(), fsT = fsOk ? LittleFS.totalBytes() : 0, fsU = fsOk ? LittleFS.usedBytes() : 0;
    uint64_t usedI = (flash > fsT ? flash - fsT : 0) + fsU;
    int pI = flash ? (int)(usedI * 100 / flash) : 0;
    cardLine(2, 0, "Internal " + String(pI) + "%");
    drawProgress(cardX(2) + 7, CARD_Y + 54, CARD_W - 14, 5, pI, pI > 90 ? BAD_COL : 0x3D9F);
    if (sdCard.present && sdCard.mounted) {
      int pS = sdCard.total ? (int)(sdCard.used * 100 / sdCard.total) : 0;
      cardLine(2, 2, "SD " + fmtSize(sdCard.total), SD_COL);
      drawProgress(cardX(2) + 7, CARD_Y + 86, CARD_W - 14, 5, pS, SD_COL);
    } else {
      cardLine(2, 2, sdCard.present ? "SD: format it" : "no SD card", sdCard.present ? SD_COL : TXT_DIM);
      tft.fillRect(cardX(2) + 7, CARD_Y + 86, CARD_W - 14, 6, CARD_BG);
    }
    cardLine(2, 3, "details", TXT_DIM, 1);
  }
}

// "v2.4" pill, right-aligned at x, centred on y
void drawBadge(int x, int y, const char* v, uint16_t col, uint16_t text, uint16_t bg) {
  tft.setTextFont(1);
  int w = tft.textWidth(v) + 8;
  tft.fillRoundRect(x - w, y - 6, w, 13, 6, col);
  tft.setTextColor(text, col);
  tft.setTextDatum(MC_DATUM);
  tft.drawString(v, x - w / 2, y + 1);
  tft.setTextColor(TFT_WHITE, bg);
  tft.setTextDatum(ML_DATUM);
}
void drawVersionBadge(int x, int y, uint16_t bg) { drawBadge(x, y, "v" FW_VERSION, OK_COL, TFT_BLACK, bg); }

String fitText(const String& s, int maxW);
int bondCount();
void setBrightness(int pct);
static const int ST_Y0 = 30, ST_H = 30;          // list rows: 7 x 30 fill the screen under the header
enum { SR_NET, SR_BT, SR_BRI, SR_THEME, SR_LABELS, SR_OPT, SR_ABOUT, SR_COUNT };
static const int SL_X = 54, SL_W = 206;          // brightness slider track
static const uint16_t ST_BG = TFT_BLACK, ST_PRESSED = 0x2124, ST_DIVIDER = 0x18E3;
int settingsPressed = -1;                        // row drawn highlighted (finger on it)
bool optWaiting = false;                         // the Optimize switch was tapped: the manager is answering
bool optimizeOnPc(bool on);
bool briDrag = false;                            // finger dragging the brightness slider

// Rotate the screen: a circular arrow left of the logo in the Settings header (tap: turn 180 degrees)
static const int ROT_CX = SCR_W - LOGO_S - 8 - 22;
void drawRotateButton() {
  int cy = ICON_Y;
  tft.fillRect(ROT_CX - 12, 1, 24, BAR_H - 2, ST_BG);
  tft.drawArc(ROT_CX, cy, 8, 6, 30, 300, TFT_WHITE, ST_BG, true);          // 0 = down, clockwise: open at the bottom
  tft.fillTriangle(ROT_CX + 3, cy + 2, ROT_CX + 10, cy + 5, ROT_CX + 4, cy + 8, TFT_WHITE);   // its head, turning on
}

// "<- Title" app bar, the logo on the right (Settings, Network, About)
void drawSettingsHeader(const char* title) {
  tft.fillRect(0, 0, SCR_W, BAR_H, ST_BG);
  for (int d = -1; d <= 0; d++) {                // arrow: 2 px thick
    tft.drawFastHLine(10, ICON_Y + d, 14, TFT_WHITE);
    tft.drawLine(10, ICON_Y + d, 16, ICON_Y - 6 + d, TFT_WHITE);
    tft.drawLine(10, ICON_Y + d, 16, ICON_Y + 6 + d, TFT_WHITE);
  }
  tft.setTextDatum(ML_DATUM);
  tft.setTextFont(4);
  tft.setTextColor(TFT_WHITE, ST_BG);
  tft.drawString(title, 36, ICON_Y + 1);
  if (inSettings) drawRotateButton();
  drawLogo(SCR_W - LOGO_S - 8, (BAR_H - LOGO_S) / 2, LOGO_S, ST_BG);
  tft.drawFastHLine(0, BAR_H - 1, SCR_W, ST_DIVIDER);
}

void drawChevron(int x, int cy, uint16_t col) {
  for (int d = 0; d < 2; d++) {
    tft.drawLine(x + d, cy - 5, x + 5 + d, cy, col);
    tft.drawLine(x + 5 + d, cy, x + d, cy + 5, col);
  }
}

// Material switch: track 34x18, thumb on the right when on
void drawSwitch(int x, int cy, bool on, uint16_t bg) {
  uint16_t track = on ? OK_COL : 0x4A69, thumb = on ? TFT_WHITE : 0xBDF7;
  tft.fillRoundRect(x, cy - 9, 34, 18, 9, track);
  tft.fillCircle(on ? x + 25 : x + 9, cy, 6, thumb);
}

void settingsRowText(int y, const String& title, const String& sub, uint16_t subCol, uint16_t bg, int maxW = 230) {
  tft.setTextDatum(ML_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, bg);
  tft.drawString(fitText(title, maxW), 50, y + ST_H / 2 - 5);
  tft.setTextFont(1);
  tft.setTextColor(subCol, bg);
  tft.drawString(fitText(sub, maxW), 50, y + ST_H / 2 + 9);
}

void drawSettingsRow(int i, bool pressed = false) {
  int y = ST_Y0 + i * ST_H, cy = y + ST_H / 2;
  uint16_t bg = pressed ? ST_PRESSED : ST_BG;
  tft.fillRect(0, y, SCR_W, ST_H, bg);
  if (i > 0 && !pressed) tft.drawFastHLine(50, y, SCR_W - 50, ST_DIVIDER);
  static const uint8_t* const ICONS[SR_COUNT] = {I_wifi, I_bluetooth, I_light_mode, I_layers, I_text_fields, I_bolt, I_developer_board};
  static const uint16_t TILES[SR_COUNT] = {0x1C9F, 0x5A9F, 0xFC60, 0xA25F, 0x05F3, 0x04DF, 0x632C};
  tft.fillRoundRect(10, cy - 14, 28, 28, 6, TILES[i]);  // coloured tile, white icon
  drawIcon(ICONS[i], 10, cy - 14, TFT_WHITE, TILES[i]);

  switch (i) {
    case SR_NET: {
      bool wOk = wifiLevel > 0;
      String sub = wOk ? staSsid + "  " + String(WiFi.RSSI()) + " dBm"
                 : apActive ? String("Setup network on: '" AP_SSID "'")
                 : staSsid.length() ? staSsid + "  - connecting..." : String("Not set up");
      settingsRowText(y, "Network & internet", sub, wOk ? TXT_DIM : apActive ? 0xFE60 : BAD_COL, bg);
      drawChevron(300, cy, TXT_DIM);
      break;
    }
    case SR_BT: {
      bool bOk = ble.isConnected();
      int n = bondCount();
      String sub = String(bOk ? "Connected" : "Waiting for a PC") + "  -  " + n + (n == 1 ? " paired PC" : " paired PCs");
      settingsRowText(y, "Bluetooth", sub, bOk ? TXT_DIM : BAD_COL, bg);
      drawChevron(300, cy, TXT_DIM);
      break;
    }
    case SR_BRI: {                                 // slider: tap or drag along it
      int fill = SL_W * (brightnessPct - 10) / 90;
      tft.fillRoundRect(SL_X, cy - 5, SL_W, 10, 5, 0x39E7);
      if (fill > 0) tft.fillRoundRect(SL_X, cy - 5, max(fill, 10), 10, 5, 0xFC60);
      tft.fillCircle(SL_X + fill, cy, 9, TFT_WHITE);
      tft.fillCircle(SL_X + fill, cy, 4, 0xFC60);
      tft.setTextDatum(MR_DATUM);
      tft.setTextFont(2);
      tft.setTextColor(TFT_WHITE, bg);
      tft.setTextPadding(40);
      tft.drawString(String(brightnessPct) + "%", 312, cy);
      tft.setTextPadding(0);
      break;
    }
    case SR_THEME: {
      settingsRowText(y, "Theme", String(THEME_NAMES[theme]) + (optimizeOn ? "  -  Optimize: E-ink only" : "  -  tap for the next one"),
                      TXT_DIM, bg, 170);
      for (int k = 0; k < TH_COUNT; k++) {         // one dot per theme, the current one filled
        int dx = 312 - (TH_COUNT - 1 - k) * 12;
        if (k == theme) tft.fillCircle(dx, cy, 4, OK_COL);
        else tft.drawCircle(dx, cy, 3, TXT_DIM);
      }
      break;
    }
    case SR_LABELS:
      settingsRowText(y, "Button labels", iconsOnly ? "Icons only" : "Icons + text", TXT_DIM, bg);
      drawSwitch(276, cy, !iconsOnly, bg);
      break;
    case SR_OPT:
      settingsRowText(y, "Optimize", optWaiting ? String("asking the manager...")
                      : optimizeOn ? String(pages.size()) + (pages.size() == 1 ? " page" : " pages") + ", E-ink, compact sync"
                      : String("Faster sync: up to 4 pages, E-ink"), TXT_DIM, bg);
      drawSwitch(276, cy, optimizeOn, bg);
      break;
    case SR_ABOUT:
      settingsRowText(y, "About NDeck", "v" FW_VERSION "  -  " + String(ESP.getChipModel()) + "  -  CPU, memory, storage", TXT_DIM, bg);
      drawChevron(300, cy, TXT_DIM);
      break;
  }
}

// the old entry points, still called when the network / brightness change
void drawNetRow() { if (inSettings) { drawSettingsRow(SR_NET); drawSettingsRow(SR_BT); } }
void drawBrightness(int = 0) { if (inSettings) drawSettingsRow(SR_BRI); }

void drawSettings() {
  pageOnScreen = false;
  tft.fillScreen(ST_BG);
  toastUntil = 0;
  drawSettingsHeader("Settings");
  for (int i = 0; i < SR_COUNT; i++) drawSettingsRow(i);
}

// About NDeck: the system cards, then firmware / address
void drawStorage();
void drawAbout() {
  if (aboutPage) { drawStorage(); return; }
  pageOnScreen = false;
  tft.fillScreen(ST_BG);
  drawSettingsHeader("About NDeck");
  drawCardFrame(0, I_memory, "CPU", 0xFC60);
  drawCardFrame(1, I_developer_board, "Memory", 0x0596);
  drawCardFrame(2, I_sd_storage, "Storage", 0x8A3F);
  drawChevron(cardX(2) + CARD_W - 13, CARD_Y + 19, TXT_DIM);
  drawCardValues();
  int y = CARD_Y + CARD_H + 4;
  tft.fillRoundRect(4, y, SCR_W - 8, SCR_H - y - 4, 8, CARD_BG);
  tft.setTextDatum(ML_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, CARD_BG);
  tft.drawString("Firmware", 14, y + 14);
  drawVersionBadge(SCR_W - 14, y + 14, CARD_BG);
  tft.setTextFont(2);
  tft.drawString("NUI.os runs on", 14, y + 34);          // the PC's system, from the lock check
  drawBadge(SCR_W - 14, y + 34, pcOs[0] ? pcOs : "not heard yet", pcOs[0] ? 0x1338 : 0x4208, TFT_WHITE, CARD_BG);
  tft.setTextFont(1);
  tft.setTextColor(TXT_DIM, CARD_BG);
  tft.drawString("http://" DECK_HOSTNAME ".local", 14, y + 53);
  tft.setTextDatum(MR_DATUM);
  tft.drawString(wifiLevel > 0 ? WiFi.localIP().toString() : String("no WiFi"), SCR_W - 14, y + 53);
  tft.setTextDatum(ML_DATUM);
  tft.drawString("Bluetooth name: NDeck", 14, y + 69);
  tft.setTextDatum(MR_DATUM);                          // the firmware's own space (the Storage card shows the files)
  tft.drawString("app " + fmtKB(appUsed) + " of " + fmtKB(appTotal), SCR_W - 14, y + 69);
  tft.setTextDatum(ML_DATUM);
}

// ---------------- Storage (About > Storage card, or the SD tile in the bar) ----------------
//  <- Storage                                   [logo]
//  ( Internal )  ( SD card )                         the two tabs, the chosen one filled
//  1.24 MB used                              31%     how full, in big type
//  of 4.00 MB  -  2.75 MB free
//  [=====|==|=======|---------------------]          one bar, a colour per kind, 2 px apart
//  o Firmware                             1.42 MB    what fills it, largest first
//  o ...
uint8_t aboutPage = 0;                           // 0 About, 1 Storage: internal, 2 Storage: SD card
static const int STO_TAB_Y = 36, STO_TAB_H = 24, STO_SUM_Y = 70, STO_BAR_Y = 104, STO_BAR_H = 12, STO_ROW_Y = 124, STO_ROW_H = 22;
struct StoPart { const char* name; uint64_t bytes; uint16_t col; };

// the deck's flash: firmware, the rest of the partitions (update slot, settings), and LittleFS by kind
int internalParts(StoPart* p, uint64_t& total, uint64_t& used) {
  uint64_t flash = ESP.getFlashChipSize(), fsTotal = fsOk ? LittleFS.totalBytes() : 0, fsUsed = fsOk ? LittleFS.usedBytes() : 0;
  uint64_t icons = 0, walls = 0;
  if (fsOk) {
    fs::File root = LittleFS.open("/");
    std::vector<String> dirs;
    for (fs::File f = root.openNextFile(); f; f = root.openNextFile()) {
      String n = f.name();
      if (f.isDirectory()) { dirs.push_back("/" + n); continue; }
      if (n.startsWith("icons")) icons += f.size();
      else if (n.startsWith("wp") || n.startsWith("ph_") || n.startsWith("art")) walls += f.size();
    }
    for (auto& d : dirs) {
      fs::File dir = LittleFS.open(d);
      for (fs::File f = dir.openNextFile(); f; f = dir.openNextFile())
        if (d == "/icons") icons += f.size();
    }
  }
  uint64_t files = fsUsed > icons + walls ? fsUsed - icons - walls : 0;
  uint64_t sys = flash > fsTotal + appUsed ? flash - fsTotal - appUsed : 0;
  int n = 0;
  p[n++] = {"Firmware", appUsed, 0x3D9F};
  p[n++] = {"System and update space", sys, 0x8410};
  p[n++] = {"Icons", icons, 0x2E8B};
  p[n++] = {"Wallpapers and photos", walls, 0xA25F};
  p[n++] = {"Pages and settings", files, 0xFE60};
  total = flash;
  used = appUsed + sys + fsUsed;
  return n;
}

void stoTab(int x, int w, const char* label, bool on, bool dot) {
  uint16_t bg = on ? 0x2A69 : ST_BG, ink = on ? TFT_WHITE : TXT_DIM;
  tft.fillRoundRect(x, STO_TAB_Y, w, STO_TAB_H, STO_TAB_H / 2, bg);
  if (!on) tft.drawRoundRect(x, STO_TAB_Y, w, STO_TAB_H, STO_TAB_H / 2, 0x39E7);
  tft.setTextFont(2);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(ink, bg);
  tft.drawString(label, x + w / 2 + (dot ? 5 : 0), STO_TAB_Y + STO_TAB_H / 2);
  if (dot) tft.fillCircle(x + w / 2 - tft.textWidth(label) / 2 - 4, STO_TAB_Y + STO_TAB_H / 2, 4, SD_COL);
}

// the big "used" figure and the bar of parts (n parts, then free space as the track)
void stoSummary(uint64_t used, uint64_t total, const StoPart* p, int n, uint16_t pctCol) {
  tft.setTextDatum(BL_DATUM);
  tft.setTextFont(4);
  tft.setTextColor(TFT_WHITE, ST_BG);
  String u = fmtSize(used);
  tft.drawString(u, 12, STO_SUM_Y + 20);
  int w = tft.textWidth(u);
  tft.setTextFont(2);
  tft.setTextColor(TXT_DIM, ST_BG);
  tft.drawString(" used", 12 + w, STO_SUM_Y + 18);
  int pct = total ? (int)(used * 100 / total) : 0;
  tft.setTextDatum(BR_DATUM);
  tft.setTextFont(4);
  tft.setTextColor(pctCol, ST_BG);
  tft.drawString(String(pct) + "%", SCR_W - 12, STO_SUM_Y + 20);
  tft.setTextDatum(ML_DATUM);
  tft.setTextFont(1);
  tft.setTextColor(TXT_DIM, ST_BG);
  tft.drawString("of " + fmtSize(total) + "  -  " + fmtSize(total > used ? total - used : 0) + " free", 12, STO_SUM_Y + 28);
  // the bar: a rounded track, each part a segment, 2 px of background between them
  const int bx = 12, bw = SCR_W - 24;
  tft.fillRoundRect(bx, STO_BAR_Y, bw, STO_BAR_H, STO_BAR_H / 2, 0x2945);
  int x = bx;
  for (int i = 0; i < n; i++) {
    if (!p[i].bytes || !total) continue;
    int sw = max(3, (int)(p[i].bytes * bw / total));
    if (x + sw > bx + bw) sw = bx + bw - x;
    if (sw <= 0) break;
    tft.fillRect(x, STO_BAR_Y, sw, STO_BAR_H, p[i].col);
    x += sw;
    tft.fillRect(x, STO_BAR_Y, 2, STO_BAR_H, ST_BG);
    x += 2;
  }
  // round the two ends again over the segments
  for (int e = 0; e < 2; e++) {
    int cx = e ? bx + bw - 1 : bx, dir = e ? -1 : 1;
    for (int k = 0; k < 3; k++) tft.drawFastVLine(cx + dir * k, STO_BAR_Y, 3 - k, ST_BG), tft.drawFastVLine(cx + dir * k, STO_BAR_Y + STO_BAR_H - 3 + k, 3 - k, ST_BG);
  }
}

void stoRow(int i, uint16_t col, const String& name, const String& value) {
  int y = STO_ROW_Y + i * STO_ROW_H, cy = y + STO_ROW_H / 2;
  tft.fillCircle(18, cy, 5, col);
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, ST_BG);
  tft.drawString(name, 32, cy);
  tft.setTextDatum(MR_DATUM);
  tft.setTextColor(TXT_DIM, ST_BG);
  tft.drawString(value, SCR_W - 12, cy);
  if (i) tft.drawFastHLine(32, y, SCR_W - 44, ST_DIVIDER);
}

void drawStorage() {
  pageOnScreen = false;
  tft.fillScreen(ST_BG);
  drawSettingsHeader("Storage");
  stoTab(12, 140, "Internal", aboutPage == 1, false);
  stoTab(SCR_W - 152, 140, "SD card", aboutPage == 2, sdCard.present);
  if (aboutPage == 1) {
    StoPart p[6];
    uint64_t total, used;
    int n = internalParts(p, total, used);
    stoSummary(used, total, p, n, 0x3D9F);
    for (int i = 0; i < n; i++) stoRow(i, p[i].col, p[i].name, fmtSize(p[i].bytes));
    return;
  }
  // the SD card
  if (!sdCard.present || !sdCard.mounted || sdCard.job == SDJ_FORMATTING) {
    int cy = 150;
    tft.fillRoundRect(SCR_W / 2 - 22, cy - 62, 44, 44, 10, sdCard.present ? SD_COL : 0x4208);
    drawIcon(I_sd_card, SCR_W / 2 - 14, cy - 54, TFT_WHITE, sdCard.present ? SD_COL : 0x4208);
    tft.setTextDatum(MC_DATUM);
    tft.setTextFont(4);
    tft.setTextColor(TFT_WHITE, ST_BG);
    tft.drawString(sdCard.job == SDJ_FORMATTING ? "Formatting..." : sdCard.present ? "Not formatted" : "No SD card", SCR_W / 2, cy);
    tft.setTextFont(2);
    tft.setTextColor(TXT_DIM, ST_BG);
    if (sdCard.job == SDJ_FORMATTING) tft.drawString("Every file on the card is erased", SCR_W / 2, cy + 26);
    else if (sdCard.present) {
      tft.drawString(String(sdTypeName(sdCard.type)) + " card, " + fmtSize(sdCard.size), SCR_W / 2, cy + 26);
      tft.drawString("Format it in the web panel: Device tab", SCR_W / 2, cy + 46);
    } else {
      tft.drawString("Put a microSD card in the slot", SCR_W / 2, cy + 26);
      tft.drawString("The deck finds it in a few seconds", SCR_W / 2, cy + 46);
    }
    return;
  }
  StoPart p[1] = {{"Used", sdCard.used, SD_COL}};
  stoSummary(sdCard.used, sdCard.total, p, 1, SD_COL);
  stoRow(0, SD_COL, "Used", fmtSize(sdCard.used));
  stoRow(1, 0x2945, "Free", fmtSize(sdCard.total > sdCard.used ? sdCard.total - sdCard.used : 0));
  stoRow(2, 0x8410, "Card", String(sdTypeName(sdCard.type)) + "  -  " + fmtSize(sdCard.size));
  stoRow(3, sdCard.ndeck ? OK_COL : 0x8410, "File system", String(sdFatName(sdCard.fat)) + (sdCard.ndeck ? "  -  NDeck" : ""));
}

void storageTouch(int x, int y) {
  if (y < BAR_H) { if (x < 160) { aboutPage = 0; drawAbout(); } return; }
  if (y >= STO_TAB_Y - 4 && y < STO_TAB_Y + STO_TAB_H + 6) {
    uint8_t want = x < SCR_W / 2 ? 1 : 2;
    if (want != aboutPage) {
      aboutPage = want;
      if (want == 2) { sdProbe(); sdNextProbe = millis() + 5000; }
      drawStorage();
    }
  }
}

void enterNet();
void setScreenFlip(bool on);
void enterSettings() {
  aboutMode = netMode = false;
  inSettings = true;
  settingsPressed = -1;
  lastActivity = millis();
  drawSettings();
}
void leaveSettings() {
  inSettings = aboutMode = false;
  briDrag = false;
  lastActivity = millis();
  drawPage();
}

void setBrightnessAt(int x, bool save) {        // slider position -> 10..100 %, steps of 5
  int pct = 10 + (constrain(x, SL_X, SL_X + SL_W) - SL_X) * 90 / SL_W;
  pct = constrain((pct + 2) / 5 * 5, 10, 100);
  if (pct != brightnessPct || save) {
    if (save) setBrightness(pct);                // also stores it
    else { brightnessPct = pct; setBacklight(fullBacklight()); }
    drawSettingsRow(SR_BRI);
  }
}

void settingsTouch(int x, int y) {
  if (y < BAR_H) {
    if (x < 140) leaveSettings();
    else if (x >= ROT_CX - 16 && x < ROT_CX + 16) setScreenFlip(!screenFlip);
    return;
  }
  int i = (y - ST_Y0) / ST_H;
  if (y < ST_Y0 || i < 0 || i >= SR_COUNT) return;
  switch (i) {
    case SR_NET: case SR_BT:
      drawSettingsRow(i, true); delay(70); enterNet(); break;
    case SR_ABOUT:
      drawSettingsRow(i, true); delay(70);
      inSettings = false; aboutMode = true; aboutPage = 0; drawAbout(); break;
    case SR_BRI:
      briDrag = true; setBrightnessAt(x, false); break;
    case SR_OPT:
      drawSettingsRow(i, true);
      settingsPressed = i;
      optimizeOnPc(!optimizeOn);
      break;
    case SR_THEME:
      if (optimizeOn) { showToast("Optimize is on: E-ink only", 0x2B0C); break; }
      theme = (theme + 1) % TH_COUNT;
      prefs.putUChar("theme", theme);
      drawSettingsRow(i, true);
      settingsPressed = i;                         // un-highlighted when the finger lifts
      break;
    case SR_LABELS:
      iconsOnly = !iconsOnly;
      prefs.putBool("iconsOnly", iconsOnly);
      drawSettingsRow(i, true);
      settingsPressed = i;
      break;
  }
}

void settingsRelease() {
  if (briDrag) { briDrag = false; setBrightness(brightnessPct); }   // store the final value
  if (settingsPressed >= 0 && inSettings) drawSettingsRow(settingsPressed);
  settingsPressed = -1;
}

// ---------------- Network screen (Settings > tap the WiFi / Bluetooth row) ----------------
// WiFi: status, and the setup network (to pick another WiFi from a phone).
// Bluetooth: status, paired PCs, re-pair. Reset network: forget WiFi + pairings, restart.
// Re-pair and Reset ask for a second tap (the button turns red for 4 s).
bool apManual = false;                 // setup network opened from this screen (stays on while connected)
uint32_t apManualAt = 0;
static const uint32_t AP_MANUAL_MS = 10 * 60000UL;   // ...for 10 minutes
enum { NB_NONE = -1, NB_SETUP, NB_REPAIR, NB_RESET, NB_BACK, NB_PICK };
uint8_t netView = 0;                   // 0 the Network screen, 1 Choose WiFi (the picker)
void drawWifiPick();
void wifiPickTouch(int x, int y);
void scanTick();
int netArmed = NB_NONE;                // button waiting for its confirming tap
uint32_t netArmedAt = 0;
static const int NW_Y = 34, NW_H = 76, NB_Y = 116, NB_H = 58, NR_Y = 180, NR_H = 54;
static const int NBTN_X = 214, NBTN_W = 96, NBTN_H = 30;
volatile bool netResetPending = false;   // set by POST /api/network/reset, done in loop()

void startAP();
void stopAP();

int bondCount() { return NimBLEDevice::getNumBonds(); }

void forgetPairings() {
  int n = NimBLEDevice::getNumBonds();
  if (n <= 0) return;
  NimBLEServer* srv = NimBLEDevice::getServer();
  if (srv) for (uint16_t h : srv->getPeerDevices()) srv->disconnect(h);   // drop the link too
  NimBLEDevice::deleteAllBonds();
  Serial.printf("Bluetooth: %d pairing(s) forgotten\n", n);
}

void drawNetButton(int id, int x, int y, int w, int h, const char* label, bool enabled = true) {
  bool armed = netArmed == id;
  uint16_t bg = armed ? BAD_COL : enabled ? 0x4A69 : 0x2945;
  tft.fillRoundRect(x, y, w, h, 6, bg);
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(enabled ? TFT_WHITE : TXT_DIM, bg);
  tft.drawString(armed ? "Sure? Tap" : label, x + w / 2, y + h / 2);
}

int netRssi = 0;                              // read once for the whole screen
void paintNetScreen() {
  if (netView == 1) { drawWifiPick(); return; }
  pageOnScreen = false;
  tft.fillScreen(TFT_BLACK);
  drawSettingsHeader("Network");               // tap: back to Settings

  // WiFi
  bool wOk = wifiLevel > 0;
  tft.fillRoundRect(4, NW_Y, SCR_W - 8, NW_H, 8, CARD_BG);
  drawIcon(I_wifi, 10, NW_Y + 6, wOk ? OK_COL : apActive ? 0xFE60 : BAD_COL, CARD_BG);
  tft.setTextDatum(ML_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, CARD_BG);
  String ssid = staSsid.length() ? staSsid : String("No WiFi saved");
  if (ssid.length() > 20) ssid = ssid.substring(0, 19) + ".";
  tft.drawString(ssid, 44, NW_Y + 14);
  tft.setTextFont(1);
  tft.setTextColor(wOk ? OK_COL : BAD_COL, CARD_BG);
  tft.drawString(wOk ? "Connected  " + String(netRssi) + " dBm" : staSsid.length() ? "Not connected" : "Not set up", 44, NW_Y + 32);
  tft.setTextColor(TXT_DIM, CARD_BG);
  if (apActive) {                          // how to change the WiFi from a phone
    tft.setTextColor(0xFE60, CARD_BG);
    tft.drawString("Phone: join WiFi '" AP_SSID "'", 10, NW_Y + 50);
    tft.drawString("pw " AP_PASSWORD " > 192.168.4.1", 10, NW_Y + 64);
  } else if (wOk) {
    tft.drawString("http://" DECK_HOSTNAME ".local", 10, NW_Y + 50);
    tft.drawString(WiFi.localIP().toString(), 10, NW_Y + 64);
  } else {
    tft.drawString("Change it: tap Setup WiFi", 10, NW_Y + 50);
  }
  // Setup network on/off. Off only when the home WiFi works (otherwise it reopens by itself).
  if (apActive) drawNetButton(NB_SETUP, NBTN_X, NW_Y + 8, NBTN_W, NBTN_H, wOk ? "Stop setup" : "Setup on", wOk);
  else          drawNetButton(NB_SETUP, NBTN_X, NW_Y + 8, NBTN_W, NBTN_H, "Setup WiFi");
  drawNetButton(NB_PICK, NBTN_X, NW_Y + 42, NBTN_W, NBTN_H, "Choose WiFi");

  // Bluetooth
  bool bOk = ble.isConnected();
  int bonds = bondCount();
  tft.fillRoundRect(4, NB_Y, SCR_W - 8, NB_H, 8, CARD_BG);
  drawIcon(I_bluetooth, 10, NB_Y + 6, bOk ? OK_COL : BAD_COL, CARD_BG);
  tft.setTextDatum(ML_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, CARD_BG);
  tft.drawString("Bluetooth: NDeck", 44, NB_Y + 14);
  tft.setTextFont(1);
  tft.setTextColor(bOk ? OK_COL : BAD_COL, CARD_BG);
  tft.drawString(bOk ? "Connected to your PC" : "Waiting for a PC", 44, NB_Y + 32);
  tft.setTextColor(TXT_DIM, CARD_BG);
  tft.drawString(String(bonds) + (bonds == 1 ? " paired PC" : " paired PCs"), 44, NB_Y + 46);
  drawNetButton(NB_REPAIR, NBTN_X, NB_Y + 14, NBTN_W, NBTN_H, "Re-pair");

  // Reset network
  bool armed = netArmed == NB_RESET;
  tft.fillRoundRect(4, NR_Y, SCR_W - 8, NR_H, 8, armed ? BAD_COL : CARD_BG);
  tft.drawRoundRect(4, NR_Y, SCR_W - 8, NR_H, 8, BAD_COL);
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(armed ? TFT_WHITE : BAD_COL, armed ? BAD_COL : CARD_BG);
  tft.drawString(armed ? "Tap again to reset the network" : "Reset network", SCR_W / 2, NR_Y + 18);
  tft.setTextFont(1);
  tft.setTextColor(armed ? TFT_WHITE : TXT_DIM, armed ? BAD_COL : CARD_BG);
  tft.drawString("Forgets the WiFi and Bluetooth pairings, then restarts", SCR_W / 2, NR_Y + 38);
}
void drawNetScreen() { netRssi = WiFi.RSSI(); offscreen(0, 0, SCR_W, SCR_H, paintNetScreen); }

void enterNet() {
  netMode = true;
  netView = 0;
  inSettings = false;
  netArmed = NB_NONE;
  toastUntil = 0;
  drawNetScreen();
}

void exitNet() {
  netMode = false;
  enterSettings();
}

// Forget the WiFi and every Bluetooth pairing, then restart: the deck opens its setup network.
void resetNetwork() {
  Serial.println("NETWORK RESET - forgetting WiFi and Bluetooth pairings, rebooting");
  prefs.remove("ssid");
  prefs.remove("pass");
  forgetPairings();
  setBacklight(255);
  tft.fillScreen(TFT_BLACK);
  drawLogo((SCR_W - 64) / 2, 30, 64);
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(4);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.drawString("Network reset", SCR_W / 2, 124);
  tft.setTextFont(2);
  tft.setTextColor(TXT_DIM, TFT_BLACK);
  tft.drawString("Restarting in setup mode...", SCR_W / 2, 152);
  tft.drawString("On the PC: remove NDeck from Bluetooth,", SCR_W / 2, 186);
  tft.drawString("then add it again", SCR_W / 2, 204);
  delay(2500);
  ESP.restart();
}

void scanStart(uint8_t who);
extern int pickN;
void netTouch(int x, int y) {
  if (netView == 1) { wifiPickTouch(x, y); return; }
  if (y < BAR_H && x < 120) { exitNet(); return; }
  int b = NB_NONE;
  bool inBtnX = x >= NBTN_X - 6 && x < NBTN_X + NBTN_W + 4;
  if (inBtnX && y >= NW_Y + 40 && y < NW_Y + NW_H) { netArmed = NB_NONE; netView = 1; pickN = -1; scanStart(2); drawNetScreen(); return; }
  if (inBtnX && y >= NW_Y && y < NW_Y + 40) b = NB_SETUP;
  else if (inBtnX && y >= NB_Y && y < NB_Y + NB_H) b = NB_REPAIR;
  else if (y >= NR_Y - 2) b = NB_RESET;
  if (b == NB_NONE) return;

  if (b == NB_SETUP) {
    netArmed = NB_NONE;
    if (!apActive) {
      apManual = true;
      apManualAt = millis();
      drawNetButton(NB_SETUP, NBTN_X, NW_Y + 8, NBTN_W, NBTN_H, "Opening...", false);
      startAP();
    } else if (wifiLevel > 0) {
      apManual = false;
      stopAP();
    }
    drawNetScreen();
    return;
  }
  if (netArmed != b || millis() - netArmedAt > 4000) {   // first tap: arm it
    netArmed = b;
    netArmedAt = millis();
    drawNetScreen();
    return;
  }
  netArmed = NB_NONE;
  if (b == NB_RESET) { resetNetwork(); return; }
  forgetPairings();                          // re-pair: the PC must add NDeck again
  delay(300);
  NimBLEDevice::startAdvertising();
  drawNetScreen();
}

void netTick() {
  if (netResetPending) { netResetPending = false; delay(400); resetNetwork(); }
  if (apManual && millis() - apManualAt > AP_MANUAL_MS) apManual = false;   // wifiTick closes it
  scanTick();
  if (!netMode || netView == 1) return;
  if (netArmed != NB_NONE && millis() - netArmedAt > 4000) { netArmed = NB_NONE; drawNetScreen(); }
  static uint32_t last = 0;                  // refresh the status (connected, pairings) every 3 s
  static String lastKey;
  if (millis() - last < 3000) return;
  last = millis();
  char k[40];
  snprintf(k, sizeof(k), "%d,%d,%d,%d,%d", wifiLevel > 0, apActive, ble.isConnected(), bondCount(), (int)WiFi.RSSI() / 5);
  String key = k;
  if (key != lastKey) { lastKey = key; drawNetScreen(); }
}

// ---- Saved WiFi networks and Choose WiFi ----
// The manager sends this PC's saved networks (POST /api/networks, its Network panel); a network joined on the
// deck (Choose WiFi) is added too. When the WiFi is lost for 8 s the deck scans and joins the strongest saved
// network in range, so moving the PC to another WiFi needs nothing on the deck. Kept in prefs "nets".
static const int NETS_MAX = 5;
String netS[NETS_MAX], netP[NETS_MAX];
int netN = 0;
void netsLoad() {
  String all = prefs.getString("nets", "");
  netN = 0;
  int a = 0;
  while (a < (int)all.length() && netN < NETS_MAX) {
    int e = all.indexOf('\x1e', a), m = all.indexOf('\x1f', a);
    if (e < 0) e = all.length();
    if (m > a && m < e) { netS[netN] = all.substring(a, m); netP[netN] = all.substring(m + 1, e); netN++; }
    a = e + 1;
  }
}
void netsSave() {
  String all;
  for (int i = 0; i < netN; i++) { all += netS[i]; all += '\x1f'; all += netP[i]; all += '\x1e'; }
  prefs.putString("nets", all);
}
int netsFind(const String& s) {                         // its index, -2: the network now (not in the list), -1: unknown
  for (int i = 0; i < netN; i++) if (netS[i] == s) return i;
  return s == staSsid ? -2 : -1;
}
String netsPass(const String& s) { int i = netsFind(s); return i >= 0 ? netP[i] : i == -2 ? staPass : String(); }
// The radio's transmit power, capped: at full power (19.5 dBm) its current peaks while connecting and scanning
// pulled a weak USB supply under the brownout level, and the deck restarted over and over (the screen blinked).
// 8.5 dBm (13 dBm still dipped when a view opened) is about a seventh of the power, enough for a deck in the same room or next to the router.
static const wifi_power_t WIFI_TX_CAP = WIFI_POWER_8_5dBm;
void wifiTxCap() {
  if (WiFi.getMode() != WIFI_OFF) WiFi.setTxPower(WIFI_TX_CAP);
}
void wifiBegin(const String& ssid, const String& pass) {
  staSsid = ssid; staPass = pass;
  prefs.putString("ssid", ssid); prefs.putString("pass", pass);
  WiFi.disconnect(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(ssid.c_str(), pass.c_str());
  wifiTxCap();
  staStart = millis();
  Serial.printf("Joining WiFi '%s'\n", ssid.c_str());
}
// A new network goes first in the list; the one the deck was on stays in it, to come back to.
void netsAdd(const String& ssid, const String& pass) {
  String S[NETS_MAX], P[NETS_MAX];
  int j = 0;
  S[j] = ssid; P[j++] = pass;
  if (staSsid.length() && staSsid != ssid && netsFind(staSsid) == -2) { S[j] = staSsid; P[j++] = staPass; }
  for (int i = 0; i < netN && j < NETS_MAX; i++) if (netS[i] != ssid) { S[j] = netS[i]; P[j++] = netP[i]; }
  for (int i = 0; i < j; i++) { netS[i] = S[i]; netP[i] = P[i]; }
  netN = j;
  netsSave();
}
void wifiJoin(const String& ssid, const String& pass) {  // chosen on the deck
  netsAdd(ssid, pass);
  wifiBegin(ssid, pass);
  showToast("Joining " + ssid + "...", 0x2B0C);
}

void staPause();
uint8_t scanFor = 0;                                    // a scan running for 1 roaming, 2 Choose WiFi
uint32_t roamAt = 0;
static const int PICK_N = 7, PK_Y = 32, PK_H = 29;
String pickS[PICK_N];
int8_t pickR[PICK_N];
bool pickLock[PICK_N];
int pickN = -1;                                         // -1: looking
void scanStart(uint8_t who) {
  if (scanFor) { if (who == 2) scanFor = 2; return; }   // one running: the picker takes it
  staPause();
  if (WiFi.scanNetworks(true) == WIFI_SCAN_FAILED) { if (who == 2) pickN = 0; return; }
  scanFor = who;
}
void scanTick() {
  if (!scanFor) return;
  int n = WiFi.scanComplete();
  if (n == WIFI_SCAN_RUNNING) return;
  uint8_t who = scanFor;
  scanFor = 0;
  if (who == 1) {                                       // roaming: the strongest saved network in range
    int best = -1;
    for (int i = 0; i < n; i++)
      if (netsFind(WiFi.SSID(i)) != -1 && (best < 0 || WiFi.RSSI(i) > WiFi.RSSI(best))) best = i;
    static uint8_t none = 0;
    if (wifiLevel > 0) none = 0;
    else if (best >= 0) { String s = WiFi.SSID(best); wifiBegin(s, netsPass(s)); none = 0; }
    else if (++none % 4 == 0) WiFi.begin(staSsid.c_str(), staPass.c_str());   // a hidden network is in no scan: one try
  } else {                                              // Choose WiFi: the strongest, each name once
    pickN = 0;
    for (int i = 0; i < n; i++) {
      String s = WiFi.SSID(i);
      int8_t r = WiFi.RSSI(i);
      bool skip = !s.length();
      for (int j = 0; j < pickN && !skip; j++) skip = pickS[j] == s;
      if (skip) continue;
      int at = pickN;
      while (at > 0 && pickR[at - 1] < r) at--;
      if (at >= PICK_N) continue;
      for (int j = min(pickN, PICK_N - 1); j > at; j--) { pickS[j] = pickS[j - 1]; pickR[j] = pickR[j - 1]; pickLock[j] = pickLock[j - 1]; }
      pickS[at] = s; pickR[at] = r; pickLock[at] = WiFi.encryptionType(i) != WIFI_AUTH_OPEN;
      if (pickN < PICK_N) pickN++;
    }
    if (netMode && netView == 1) drawWifiPick();
  }
  if (n >= 0) WiFi.scanDelete();
}

String fitHead(const String& s, int w);
void paintWifiPick() {
  pageOnScreen = false;
  tft.fillScreen(TFT_BLACK);
  drawSettingsHeader("Choose WiFi");
  tft.setTextFont(2);
  tft.setTextDatum(MR_DATUM);
  tft.setTextColor(pickN < 0 ? TXT_DIM : TFT_WHITE);
  tft.drawString("Rescan", SCR_W - 8, BAR_H / 2);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TXT_DIM, TFT_BLACK);
  if (pickN <= 0) { tft.drawString(pickN < 0 ? "Looking for networks..." : "No network found: tap Rescan", SCR_W / 2, 120); return; }
  for (int i = 0; i < pickN; i++) {
    int y = PK_Y + i * PK_H;
    bool cur = pickS[i] == staSsid && wifiLevel > 0;
    tft.fillRoundRect(4, y, SCR_W - 8, PK_H - 3, 6, CARD_BG);
    tft.setTextFont(2);
    tft.setTextDatum(ML_DATUM);
    tft.setTextColor(cur ? OK_COL : TFT_WHITE, CARD_BG);
    tft.drawString(fitHead(pickS[i], 186), 12, y + (PK_H - 3) / 2);
    tft.setTextFont(1);
    tft.setTextDatum(MR_DATUM);
    tft.setTextColor(TXT_DIM, CARD_BG);
    String r = cur ? "connected" : netsFind(pickS[i]) != -1 ? "saved" : pickLock[i] ? "password" : "open";
    tft.drawString(r + "  " + String(pickR[i]) + " dBm", SCR_W - 12, y + (PK_H - 3) / 2);
  }
}
void drawWifiPick() { offscreen(0, 0, SCR_W, SCR_H, paintWifiPick); }

void enterWifiPassword(const String& ssid);
void wifiPickTouch(int x, int y) {
  if (y < BAR_H) {
    if (x < 120) { if (lockNet) { enterLock(); return; } netView = 0; drawNetScreen(); }
    else if (x > 220 && pickN >= 0) { pickN = -1; scanStart(2); drawWifiPick(); }
    return;
  }
  int i = (y - PK_Y) / PK_H;
  if (pickN <= 0 || y < PK_Y || i >= pickN) return;
  String s = pickS[i];
  bool failed = s == staSsid && wifiLevel <= 0;         // the one it can't join: its password again (it may be wrong)
  if (!pickLock[i] || (netsFind(s) != -1 && !failed)) {
    wifiJoin(s, pickLock[i] ? netsPass(s) : String());
    if (lockNet) { enterLock(); return; }
    netView = 0;
    drawNetScreen();
    return;
  }
  enterWifiPassword(s);
}

void drawIdle();
void enterIdle();
void drawPlayer();
void enterPlayer();
void enterClaude();
void drawClaudeView();
void drawMonView();
void enterMonitor();
void drawMktView();
void enterMarkets(int idx);
void drawPrView();
void enterPrompt();
void setMktWatch(bool on);
void redraw() {
  if (idleMode) drawIdle();
  else if (playerMode) drawPlayer();
  else if (claudeMode) drawClaudeView();
  else if (mktMode) drawMktView();
  else if (prMode) drawPrView();
  else if (netMode) drawNetScreen();
  else if (aboutMode) drawAbout();
  else if (inSettings) drawSettings();
  else drawPage();
}

// Turn the screen 180 degrees (the deck stands the other way up): the display and the touch both turn,
// so every screen keeps its layout. Kept in flash; set from Settings, NUI.os (POST /api/rotate) or serial.
void setScreenFlip(bool on) {
  screenFlip = on;
  prefs.putBool("flip", on);
  tft.setRotation(on ? 3 : 1);
  lastActivity = millis();
  pageOnScreen = false;
  tft.fillScreen(TFT_BLACK);
  redraw();
}

void setBrightness(int pct) {
  brightnessPct = constrain(pct, 10, 100);
  dimmed = false;
  lastActivity = millis();
  setBacklight(fullBacklight());
  prefs.putUChar("bright", brightnessPct);
}

// ---------------- Minimal HTTP client ----------------
// Plain HTTP/1.0 (no chunked replies). Used instead of HTTPClient, which links the whole
// TLS stack into the firmware. url: http://host[:port]/path. Sends the request, skips the
// response headers and returns the status code (<0 = no connection); the body can then be
// read from c.
int httpOpen(WiFiClient& c, const char* method, const String& url, uint32_t timeoutMs, bool sendKey, uint32_t connectMs = 0) {
  if (!url.startsWith("http://")) return -1;
  int slash = url.indexOf('/', 7);
  String host = slash < 0 ? url.substring(7) : url.substring(7, slash);
  int colon = host.indexOf(':');
  uint16_t port = colon < 0 ? 80 : host.substring(colon + 1).toInt();
  if (colon >= 0) host.remove(colon);
  if (!c.connect(host.c_str(), port, connectMs ? connectMs : timeoutMs)) return -1;
  c.setTimeout((timeoutMs + 999) / 1000);   // seconds
  c.print(String(method) + " " + (slash < 0 ? "/" : url.c_str() + slash) + " HTTP/1.0\r\nHost: " + host +
          (sendKey ? "\r\nX-Api-Key: " + apiKey : String()) + "\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
  String line = c.readStringUntil('\n');    // "HTTP/1.1 200 OK"
  int code = line.startsWith("HTTP/") ? line.substring(9, 12).toInt() : -2;
  while (line.length() > 1) line = c.readStringUntil('\n');   // headers end with an empty line
  return code;
}

// ---------------- Open a program on the PC ----------------
// The deck POSTs  <pcUrl>/api/launch/<button id>/  (header X-Api-Key) to the Django manager,
// which opens the program. Runs in a background task so the screen stays responsive.
// A wallpaper upload (150 KB) needs the network's RAM for itself: while it runs, the background
// downloads (weather, stocks, now playing, Claude, lock check) don't start. Each takes ~10 KB.
volatile uint32_t netQuietUntil = 0;
bool netQuiet() { return netQuietUntil && (int32_t)(millis() - netQuietUntil) < 0; }
// While the deck is locked, asking NUI.os comes first: weather, stocks and the rest (up to 8 s each,
// one at a time) wait until it answered and somebody is logged in.
bool netHold() { return netQuiet() || (LOCK_ON && locked && pcUrl.length()); }
volatile bool lockDue = false;       // ask NUI.os now: the WiFi is just back
volatile bool launchBusy = false;
volatile int  launchResult = 0;      // set by the task: HTTP status, or -1 = PC not reachable
enum : uint8_t { LK_APP, LK_OPT, LK_VAULT };
void vaultPadResult(int r);
uint8_t launchKind = LK_APP;         // what the task is: a program button, the Optimize switch, the Vault keypad

void launchTask(void* arg) {
  String* url = (String*)arg;
  WiFiClient c;
  int code = httpOpen(c, "POST", *url, 6000, true);
  c.stop();
  Serial.printf("APP %s -> %d\n", url->c_str(), code);
  svcHit(SV_LAUNCH, code);
  delete url;
  launchResult = code == 0 ? -1 : code;
  launchBusy = false;
  vTaskDelete(nullptr);
}

bool launchOnPc(const RtButton& b) {
  if (pcUrl.isEmpty() || b.id == 0) { showToast("Sync from NUI.os first", BAD_COL); return false; }
  if (wifiLevel <= 0)               { showToast("No WiFi - can't reach the PC", BAD_COL); return false; }
  if (launchBusy) return false;
  launchBusy = true;
  String* url = new String(pcUrl + "/api/launch/" + String(b.id) + "/");
  if (xTaskCreate(launchTask, "launch", 6144, url, 1, nullptr) != pdPASS) {
    delete url;
    launchBusy = false;
    return false;
  }
  launchKind = LK_APP;
  showToast("Opening " + b.label + "...", 0x2B0C);
  return true;
}

// Settings > Optimize: the manager owns the setting (and the list of pages it sends). It saves the
// switch and syncs the deck at once, so the new config (fewer pages, E-ink) turns the switch over.
bool optimizeOnPc(bool on) {
  if (pcUrl.isEmpty())  { showToast("Sync from NUI.os first", BAD_COL); return false; }
  if (wifiLevel <= 0)   { showToast("No WiFi - can't reach the PC", BAD_COL); return false; }
  if (launchBusy) return false;
  launchBusy = true;
  launchKind = LK_OPT;
  String* url = new String(pcUrl + "/api/board/optimize/?on=" + (on ? "1" : "0"));
  if (xTaskCreate(launchTask, "optimize", 6144, url, 1, nullptr) != pdPASS) {
    delete url;
    launchBusy = false;
    return false;
  }
  optWaiting = true;
  if (inSettings) drawSettingsRow(SR_OPT, true);
  return true;
}

void launchFeedback() {              // called from loop(): show how the launch went
  int r = launchResult;
  if (r == 0 || launchBusy) return;
  launchResult = 0;
  if (launchKind == LK_VAULT) { launchKind = LK_APP; vaultPadResult(r); return; }
  if (launchKind == LK_OPT) {
    launchKind = LK_APP;
    optWaiting = false;
    if (inSettings) drawSettingsRow(SR_OPT);
    if (r == 200)      showToast("Saved - the manager is syncing the deck", 0x2B0C);
    else if (r == 409) showToast("Choose the pages in the manager first (Keys tab)", BAD_COL);
    else if (r < 0)    showToast("PC not reachable - is NUI.os running?", BAD_COL);
    else if (r == 401) showToast("PC refused: API keys differ", BAD_COL);
    else               showToast("Optimize: the manager said " + String(r), BAD_COL);
    return;
  }
  if (r == 200)      return;          // the toast already says "Opening ..."
  if (r < 0)        showToast("PC not reachable - is NUI.os running?", BAD_COL);
  else if (r == 401) showToast("PC refused: API keys differ", BAD_COL);
  else if (r == 404) showToast("Unknown button - sync again", BAD_COL);
  else               showToast("PC could not open it (" + String(r) + ")", BAD_COL);
}

// ---------------- Actions ----------------
void pressModifiers(uint8_t m) {
  if (m & M_CTRL)  ble.press(KEY_LEFT_CTRL);
  if (m & M_SHIFT) ble.press(KEY_LEFT_SHIFT);
  if (m & M_ALT)   ble.press(KEY_LEFT_ALT);
  if (m & M_GUI)   ble.press(KEY_LEFT_GUI);
}

// holdKeys=false turns HOLD buttons into a short tap (used by the remote API)
// ---------------- Macro player ----------------
// Steps: op << 24 | value.  1 = key down, 2 = key up, 3 = wait (ms), 4 = media key
// (byte0 | byte1 << 8), 5 = type one character, 6 = end of one step (sequence mode).
// The manager already applied the macro's delay mode (recorded / fixed / none) to the waits.
// Played from loop() without blocking, so the screen and WiFi stay responsive.
// Play modes (per key):
//   once     whole macro once; touching the key again stops it
//   repeat   rep times; touching again stops it
//   toggle   loops until the key is touched again (the key stays lit)
//   hold     loops while the key is held, stops when the finger lifts
//   sequence each touch plays the next step only, then waits for the next touch
enum : uint8_t { MOP_DOWN = 1, MOP_UP, MOP_WAIT, MOP_MEDIA, MOP_CHAR, MOP_MARK };
enum : uint8_t { MM_ONCE, MM_REPEAT, MM_TOGGLE, MM_HOLD, MM_SEQUENCE };
std::vector<uint32_t> macroSteps;
size_t   macroPos = 0;
uint8_t  macroLeft = 0;              // repetitions still to play (0 = idle)
bool     macroLoop = false;          // toggle / hold: repeat until stopped
bool     macroSeq = false;           // sequence: stop at the next step mark
uint32_t macroAt = 0;                // next step is due then
int      macroPg = -1, macroIdx = -1;   // the key that started it (-1: the manager's Play button)
uint32_t macroStartedAt = 0;
int      litPg = -1, litIdx = -1;    // a short macro's key stays lit until litUntil
uint32_t litUntil = 0;
static const uint32_t MIN_LIT_MS = 400;

bool macroPlaying() { return macroLeft > 0; }
bool macroKeyActive(int pg, int idx) { return macroLeft > 0 && macroPg == pg && macroIdx == idx; }
bool keyLit(int pg, int idx) {
  return macroKeyActive(pg, idx) || (pg == litPg && idx == litIdx && (int32_t)(litUntil - millis()) > 0);
}
void macroKeyRedraw(int pg, int idx);
void macroStop() {
  bool was = macroLeft > 0;
  int pg = macroPg, idx = macroIdx;
  macroLeft = 0;
  macroLoop = macroSeq = false;
  macroSteps.clear();
  macroSteps.shrink_to_fit();
  ble.releaseAll();
  macroPg = macroIdx = -1;
  if (was && idx >= 0 && millis() - macroStartedAt < MIN_LIT_MS) {   // too short to be seen: stay lit
    litPg = pg; litIdx = idx; litUntil = macroStartedAt + MIN_LIT_MS;
  }
  if (was) macroKeyRedraw(pg, idx);  // key back to its colour (or still lit), logo back in the bar
}
void macroStart(const std::vector<uint32_t>& steps, uint8_t rep, int pg = -1, int idx = -1,
                uint8_t mode = MM_REPEAT, size_t from = 0) {
  macroStop();
  if (steps.empty()) return;
  macroSteps = steps;
  macroPos = from < steps.size() ? from : 0;
  macroLoop = mode == MM_TOGGLE || mode == MM_HOLD;
  macroSeq = mode == MM_SEQUENCE;
  macroLeft = mode == MM_REPEAT && rep ? rep : 1;
  macroAt = millis();
  macroPg = pg;
  macroIdx = idx;
  macroStartedAt = millis();
  svcHit(SV_MACRO);
  macroKeyRedraw(pg, idx);
}
void macroSeqSave(size_t pos) {      // sequence: where the key's next touch continues
  if (macroPg >= 0 && macroPg < (int)pages.size() && macroIdx >= 0 && macroIdx < 12)
    pages[macroPg].btn[macroIdx].seqPos = pos < macroSteps.size() ? pos : 0;
}
void macroTick() {
  if (!macroLeft) return;
  if (!ble.isConnected()) { macroStop(); return; }
  for (int n = 0; n < 8 && macroLeft && (int32_t)(millis() - macroAt) >= 0; n++) {
    if (macroPos >= macroSteps.size()) {            // one round done
      ble.releaseAll();
      macroPos = 0;
      if (macroSeq) { macroSeqSave(0); macroStop(); return; }
      if (!macroLoop && --macroLeft == 0) { macroStop(); return; }
      macroAt = millis() + 30;
      return;
    }
    uint32_t s = macroSteps[macroPos++];
    uint8_t op = s >> 24;
    uint32_t v = s & 0xFFFFFF;
    if (op == MOP_MARK) {
      if (macroSeq) { macroSeqSave(macroPos); macroStop(); return; }
      continue;
    }
    switch (op) {
      case MOP_DOWN:  ble.press((uint8_t)v);   macroAt = millis() + 5; break;
      case MOP_UP:    ble.release((uint8_t)v); macroAt = millis() + 5; break;
      case MOP_WAIT:  macroAt = millis() + v; break;
      case MOP_MEDIA: { MediaKeyReport r = {(uint8_t)(v & 0xFF), (uint8_t)(v >> 8)}; ble.write(r); macroAt = millis() + 10; break; }
      case MOP_CHAR:  ble.write((uint8_t)v); macroAt = millis() + (v == '\n' ? 150 : 15); break;
      default: break;
    }
  }
}

// The key of a running macro is drawn red (drawButtonBody); this redraws it when the macro
// starts or stops, and puts the logo back in the bar when it stops.
void macroKeyRedraw(int pg, int idx) {
  if (deckHidden()) return;
  if (!inSettings && pageOnScreen && pg == page && idx >= 0 && idx < 12) drawButton(idx, false);
  if (!macroPlaying()) drawBadgeArea();
}

// While a macro plays: a solid red neon tile pulsing (its fill and glow breathe) with a white "M",
// where the logo is in the top bar. E-ink: black with a white M (no colour there).
void macroBadgeTick() {
  if (litPg >= 0 && (int32_t)(millis() - litUntil) >= 0) {   // a short macro's key: lit long enough
    int pg = litPg, idx = litIdx;
    litPg = litIdx = -1;
    macroKeyRedraw(pg, idx);
  }
  static uint32_t last = 0;
  if (!macroPlaying() || deckHidden() || inSettings || toastUntil || millis() - last < 40) return;
  last = millis();
  drawBadgeArea();                                     // the M (macroShapes) and the sync tile right of it
}

// A sync is arriving (the manager's GET /api/icons, then the icons and the config): a yellow tile
// with a black sync glyph right of the apps tile (right of the "M" while a macro plays). It goes
// when the new config is in, when the icons are pruned, or 8 s after the last sync request (an
// Optimize sync of an unchanged config sends no config).
static const uint32_t SYNC_IDLE_MS = 8000;
void drawSyncIcon() { drawBadgeArea(); }
void syncShow() {
  bool was = syncUntil != 0;
  syncUntil = millis() + SYNC_IDLE_MS;
  if (!syncUntil) syncUntil = 1;
  if (!was) drawSyncIcon();
}
void syncHide() {
  if (!syncUntil) return;
  syncUntil = 0;
  drawBadgeArea();
}
void syncTick() {
  if (syncUntil && (int32_t)(millis() - syncUntil) >= 0) syncHide();
}

bool runAction(int pg, int idx, bool holdKeys = true) {
  const RtButton& b = pages[pg].btn[idx];
  if (b.type == ACT_NONE) return false;

  // Always report on USB serial for the companion app
  Serial.printf("BTN %d %d %s\n", pg, idx, b.label.c_str());

  if (b.type == ACT_PC) return true;
  if (b.type == ACT_APP) return launchOnPc(b);      // WiFi, no Bluetooth needed
  if (b.type == ACT_SLEEP) { enterIdle(); return true; }
  if (b.type == ACT_PLAYER) { enterPlayer(); return true; }
  if (b.type == ACT_CLAUDE) { enterClaude(); return true; }
  if (b.type == ACT_MARKETS) { enterMarkets(-1); return true; }
  if (b.type == ACT_PROMPT) { enterPrompt(); return true; }
  if (b.type == ACT_MONITOR) { enterMonitor(); return true; }
  if (!ble.isConnected()) {
    setLed(true, false, false);  // red flash = not paired
    delay(80);
    return false;
  }
  switch (b.type) {
    case ACT_KEYS:
      svcHit(SV_BLE_KEYS);
      pressModifiers(b.mods);
      ble.press(b.key);
      delay(30);
      ble.releaseAll();
      break;
    case ACT_HOLD:                 // released when the finger lifts (see loop)
      svcHit(SV_BLE_KEYS);
      pressModifiers(b.mods);
      ble.press(b.key);
      if (!holdKeys) { delay(100); ble.releaseAll(); }
      break;
    case ACT_MEDIA:
      svcHit(SV_BLE_MEDIA);
      ble.write(b.media);
      break;
    case ACT_MACRO: {
      // touching the key that is playing stops it (hold mode: lifting the finger does)
      if (macroKeyActive(pg, idx) && b.mmode != MM_HOLD) { macroStop(); break; }
      uint8_t mode = b.mmode;
      if (mode == MM_HOLD && !holdKeys) mode = MM_ONCE;   // remote press: no finger to lift
      macroStart(b.macro, b.rep, pg, idx, mode, mode == MM_SEQUENCE ? b.seqPos : 0);
      break;
    }
    case ACT_TEXT:
      svcHit(SV_BLE_TEXT);
      for (const char* p = b.text.c_str(); *p; p++) {
        ble.write((uint8_t)*p);
        delay(*p == '\n' ? 150 : 15);   // give games time to open/close chat
      }
      break;
    default: break;
  }
  return true;
}

// ---------------- Weather (Open-Meteo: free, no API key) ----------------
struct Weather {
  bool  ok = false;
  float temp = 0, feels = 0, wind = 0;
  int   hum = 0, code = 0;
  bool  day = true;
  int   dCode[4] = {0, 0, 0, 0};
  float dMax[4] = {0, 0, 0, 0}, dMin[4] = {0, 0, 0, 0};
  int   dWday[4] = {0, 0, 0, 0};    // 0 = Sunday
  long  utcOffset = 0;
};
Weather weather;                    // what the screen shows (main loop only)
Weather weatherNew;                 // written by the download task
volatile bool weatherBusy = false, weatherReady = false;
volatile int  weatherHttp = 0;      // last result: HTTP status, <0 = error, 0 = not tried yet
uint32_t weatherLast = 0;
String weatherUrl;
static const uint32_t WEATHER_EVERY_MS = 15UL * 60 * 1000, WEATHER_RETRY_MS = 60UL * 1000;

int weekdayOf(int y, int m, int d) {          // Sakamoto's method, 0 = Sunday
  static const int t[] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};
  if (m < 3) y--;
  return (y + y / 4 - y / 100 + y / 400 + t[m - 1] + d) % 7;
}

void weatherTask(void*) {
  Weather w;
  WiFiClient http;
  int code = httpOpen(http, "GET", weatherUrl, 8000, false);   // no API key to third parties
  {
    if (code == 200) {
      JsonDocument doc;
      if (!deserializeJson(doc, http)) {      // parsed straight from the connection
        JsonObject c = doc["current"];
        w.temp  = c["temperature_2m"] | 0.0f;
        w.feels = c["apparent_temperature"] | 0.0f;
        w.hum   = c["relative_humidity_2m"] | 0;
        w.wind  = c["wind_speed_10m"] | 0.0f;
        w.code  = c["weather_code"] | 0;
        w.day   = (c["is_day"] | 1) == 1;
        w.utcOffset = doc["utc_offset_seconds"] | 0;
        JsonObject d = doc["daily"];
        for (int i = 0; i < 4; i++) {
          w.dCode[i] = d["weather_code"][i] | 0;
          w.dMax[i]  = d["temperature_2m_max"][i] | 0.0f;
          w.dMin[i]  = d["temperature_2m_min"][i] | 0.0f;
          const char* day = d["time"][i] | "2000-01-01";        // YYYY-MM-DD
          w.dWday[i] = weekdayOf(atoi(day), atoi(day + 5), atoi(day + 8));
        }
        w.ok = !c.isNull();
      }
      if (!w.ok) code = -2;
    }
    http.stop();
  }
  Serial.printf("Weather update: %d\n", code);
  weatherHttp = code;
  svcHit(SV_WEATHER, code);
  if (w.ok) { weatherNew = w; weatherReady = true; }
  weatherBusy = false;
  vTaskDelete(nullptr);
}

void drawIdleWeather();
void drawIdleBottom();
extern volatile bool stocksBusy;
bool haveWeather() { return weather.ok; }
void weatherTick() {
  if (weatherReady && !weatherBusy) {           // a download finished
    weather = weatherNew;
    weatherReady = false;
    tzOffset = weather.utcOffset;
    if (idleMode && !saver) drawIdle();
  }
  if (!hasLocation || wifiLevel <= 0 || weatherBusy || stocksBusy || trackBusy || claudeBusy || lockBusy || netHold()) return;   // one download at a time
  uint32_t every = weather.ok && weatherHttp == 200 ? WEATHER_EVERY_MS : WEATHER_RETRY_MS;
  if (!weatherDue && millis() - weatherLast < every) return;
  char url[320];
  snprintf(url, sizeof(url),
           "http://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f"
           "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,is_day"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min&timezone=auto&forecast_days=4%s",
           wLat, wLon, wFahrenheit ? "&temperature_unit=fahrenheit&wind_speed_unit=mph" : "");
  weatherUrl = url;
  weatherDue = false;
  weatherLast = millis();
  weatherBusy = true;
  if (xTaskCreate(weatherTask, "weather", 6144, nullptr, 1, nullptr) != pdPASS) {
    weatherBusy = false;                         // no RAM for the task right now: try again in 5 s
    weatherLast = millis() - every + 5000;
  }
}

// ---------------- Stocks (through the manager: the deck has no HTTPS) ----------------
// GET <pcUrl>/api/board/stocks/  ->  {"range":"1 day","stocks":[{"s","p","c","b","cur","pts":[...]}]}
static const int STOCK_MAX = 3, STOCK_PTS = 48;
struct Stock {
  char  sym[11];
  char  cur[4];
  float price, change, base;        // change in %, base = previous close / start of the range
  uint8_t n;
  float pts[STOCK_PTS];
};
Stock stocks[STOCK_MAX], stocksNew[STOCK_MAX];
int   stockCount = 0, stocksNewCount = 0;
char  stockRange[12] = "";
volatile bool stocksBusy = false, stocksReady = false;
volatile int  stocksHttp = 0;
uint32_t stocksLast = 0;
uint16_t stocksVer = 0;             // bumped when what the stock cards show changes
String stocksUrl;
char  stocksErr[24] = "";
static const uint32_t STOCKS_EVERY_MS = 5UL * 60 * 1000, STOCKS_RETRY_MS = 60UL * 1000;

void stocksTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "GET", stocksUrl, 8000, true);
  int n = 0;
  if (code == 200) {
    JsonDocument doc;
    DeserializationError err = deserializeJson(doc, c);
    strlcpy(stocksErr, err.c_str(), sizeof(stocksErr));
    if (!err) {
      strlcpy(stockRange, doc["range"] | "", sizeof(stockRange));
      for (JsonObject o : doc["stocks"].as<JsonArray>()) {
        if (n >= STOCK_MAX) break;
        Stock& s = stocksNew[n];
        strlcpy(s.sym, o["s"] | "?", sizeof(s.sym));
        strlcpy(s.cur, o["cur"] | "", sizeof(s.cur));
        s.price = o["p"] | 0.0f;
        s.change = o["c"] | 0.0f;
        s.base = o["b"] | s.price;
        s.n = 0;
        for (float v : o["pts"].as<JsonArray>()) if (s.n < STOCK_PTS) s.pts[s.n++] = v;
        n++;
      }
    } else code = -2;
  }
  c.stop();
  Serial.printf("Stocks update: %d (%d)\n", code, n);
  stocksHttp = code;
  svcHit(SV_STOCKS, code);
  if (code == 200) { stocksNewCount = n; stocksReady = true; }
  stocksBusy = false;
  vTaskDelete(nullptr);
}

bool haveStocks() { return stockCount > 0; }
void stocksTick() {
  if (stocksReady && !stocksBusy) {
    memcpy(stocks, stocksNew, sizeof(stocks));
    stockCount = stocksNewCount;
    stocksReady = false;
    stocksVer++;
  }
  static int shownHttp = 0;
  if (stocksHttp != shownHttp) { shownHttp = stocksHttp; stocksVer++; }
  if (!stocksOn || !pcUrl.length() || wifiLevel <= 0 || stocksBusy || weatherBusy || trackBusy || claudeBusy || lockBusy || netHold()) return;
  uint32_t every = stocksHttp == 200 ? STOCKS_EVERY_MS : STOCKS_RETRY_MS;
  if (!stocksDue && millis() - stocksLast < every) return;
  stocksUrl = pcUrl + "/api/board/stocks/";
  stocksDue = false;
  stocksLast = millis();
  stocksBusy = true;
  if (xTaskCreate(stocksTask, "stocks", 6144, nullptr, 1, nullptr) != pdPASS) {
    stocksBusy = false;                          // no RAM for the task right now: try again in 5 s
    stocksLast = millis() - every + 5000;
  }
}

// ---------------- Audio player: what plays on the PC ----------------
// Windows knows what Spotify, Deezer, Apple Music, a browser... is playing; the manager reads it:
// GET <pcUrl>/api/board/nowplaying/  ->  {"ok":1,"t":title,"a":artist,"al":album,"app":"Spotify",
//                                        "st":1 playing / 0 paused,"pos":s,"dur":s,"art":"<hash>"}
// GET <pcUrl>/api/board/nowplaying/art/  ->  the cover, 96x96 then 56x56 RGB565 (stored in /art.raw),
//                                           already dithered, with rounded corners blended into the
//                                           background each one is drawn on ("bg" / CARD_BG)
static const int ART = 96, ART_S = 56;
static const size_t ART_BYTES = ART * ART * 2 + ART_S * ART_S * 2;
struct Track {
  bool ok = false, playing = false;
  char t[61] = "", a[41] = "", al[41] = "", app[25] = "", art[11] = "";
  char src[12] = "";                   // the source's badge: spotify, youtube, vlc, browser... (server: nowplaying.SOURCES)
  int32_t pos = 0, dur = 0;
  uint16_t bg = 0;                     // a dark shade of the cover's colour: the player's background
};
Track track, trackNew;                 // track: what the screen shows (main loop only)
volatile bool trackReady = false;
volatile int  trackHttp = 0;
uint32_t trackLast = 0, trackAt = 0;   // trackAt: millis() when track.pos was read
bool trackDue = true;
uint16_t trackVer = 0;                 // bumped when the song / cover / play state changes
char artFile[11] = "";                 // cover hash stored in /art.raw (written by the task only)
String trackUrl;

void trackTask(void*) {
  Track tr;
  WiFiClient c;
  int code = httpOpen(c, "GET", trackUrl + "nowplaying/", 4000, true);
  if (code == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, c)) {
      tr.ok = (doc["ok"] | 0) == 1;
      strlcpy(tr.t, doc["t"] | "", sizeof(tr.t));
      strlcpy(tr.a, doc["a"] | "", sizeof(tr.a));
      strlcpy(tr.al, doc["al"] | "", sizeof(tr.al));
      strlcpy(tr.app, doc["app"] | "", sizeof(tr.app));
      strlcpy(tr.src, doc["src"] | "", sizeof(tr.src));
      strlcpy(tr.art, doc["art"] | "", sizeof(tr.art));
      tr.playing = (doc["st"] | 0) == 1;
      tr.pos = doc["pos"] | 0;
      tr.dur = doc["dur"] | 0;
      tr.bg = doc["bg"] | 0;
    } else code = -2;
  }
  c.stop();
  // a new cover: stream it into a file (no 18 KB buffer in RAM)
  if (code == 200 && tr.ok && tr.art[0] && strcmp(tr.art, artFile) != 0 && fsOk) {
    WiFiClient a;
    int artCode = httpOpen(a, "GET", trackUrl + "nowplaying/art/", 5000, true);
    svcHit(SV_COVER, artCode);
    if (artCode == 200) {
      fs::File f = LittleFS.open("/art.tmp", "w");
      uint8_t buf[512];
      size_t total = 0;
      uint32_t t0 = millis();
      while (f && total < ART_BYTES && millis() - t0 < 6000) {
        int n = a.read(buf, min(sizeof(buf), ART_BYTES - total));
        if (n > 0) { f.write(buf, n); total += n; }
        else if (!a.connected() && !a.available()) break;
        else delay(5);
      }
      if (f) f.close();
      if (total == ART_BYTES) {
        artFile[0] = 0;                // nobody draws a half-replaced file
        LittleFS.remove("/art.raw");
        LittleFS.rename("/art.tmp", "/art.raw");
        strlcpy(artFile, tr.art, sizeof(artFile));
      } else LittleFS.remove("/art.tmp");
    }
    a.stop();
  }
  trackHttp = code;
  svcHit(SV_NOWPLAYING, code);
  if (code == 200) { trackNew = tr; trackReady = true; }
  trackBusy = false;
  vTaskDelete(nullptr);
}

void drawPlayerTrack();
void drawPlayerProgress();
void trackTick() {
  if (trackReady && !trackBusy) {      // a download finished
    Track& n = trackNew;
    bool changed = n.ok != track.ok || n.playing != track.playing || strcmp(n.t, track.t) || strcmp(n.a, track.a) ||
                   strcmp(n.al, track.al) || strcmp(n.art, track.art) || strcmp(n.app, track.app) || strcmp(n.src, track.src) || n.bg != track.bg;
    track = trackNew;
    trackAt = millis();
    trackReady = false;
    if (changed) {
      trackVer++;
      if (playerMode) drawPlayerTrack();
    }
  }
  static int shownHttp = 0;
  if (trackHttp != shownHttp) { shownHttp = trackHttp; trackVer++; if (playerMode) drawPlayerTrack(); }
  uint32_t quietFor = millis() - lastActivity;
  bool want = playerMode || (idleMode && (musicOnIdle || autoPlayerMin)) ||
              (autoPlayerMin && quietFor + 15000 > (uint32_t)autoPlayerMin * 60000UL);
  if (!want || !pcUrl.length() || wifiLevel <= 0 || trackBusy || weatherBusy || stocksBusy || claudeBusy || lockBusy || netHold()) return;
  uint32_t every = playerMode ? 2000 : (track.ok && track.playing ? 5000 : 10000);
  if (trackHttp != 0 && trackHttp != 200) every = playerMode ? 5000 : 30000;
  if (!trackDue && millis() - trackLast < every) return;
  trackUrl = pcUrl + "/api/board/";
  trackDue = false;
  trackLast = millis();
  trackBusy = true;
  if (xTaskCreate(trackTask, "track", 6144, nullptr, 1, nullptr) != pdPASS) {
    trackBusy = false;
    trackLast = millis() - every + 1000;     // no RAM for the task right now: try again in 1 s
  }
}
// read again soon (after a play / next / previous press)
void trackRefreshSoon() {
  trackDue = false;
  trackLast = millis() - (playerMode ? 2000 : 5000) + 600;
}
int32_t trackPosNow() {
  int32_t p = track.pos + (track.playing ? (int32_t)((millis() - trackAt) / 1000) : 0);
  return track.dur > 0 ? min(p, track.dur) : p;
}
String mmss(int32_t s) {
  char b[12];
  if (s >= 3600) snprintf(b, sizeof(b), "%d:%02d:%02d", (int)(s / 3600), (int)(s / 60 % 60), (int)(s % 60));
  else snprintf(b, sizeof(b), "%d:%02d", (int)(s / 60), (int)(s % 60));
  return b;
}

// the position on the clock screen (Position, below)
bool geoHave();
String geoText();
void drawMiniMap(int x, int y);
extern bool geoMapOk;
// ---------------- Idle screen: clock & weather ----------------
//  +--------------------------------------+
//  | 14:35                     Sunday     |   time (NTP) + date
//  |                     6 December 2026  |
//  +--------------------------------------+
//  | [sun] 7°C        Partly cloudy       |   now
//  |                  Feels 4° ...        |
//  +---------+---------+---------+--------+
//  | Today   |  Mon    |  Tue    |  Wed   |   4-day forecast
//  +---------+---------+---------+--------+
static const char* WDAY[]  = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
static const char* WDAY3[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
static const char* MONTH[] = {"January", "February", "March", "April", "May", "June", "July",
                              "August", "September", "October", "November", "December"};
static const int WX_Y = 92, WX_H = 72, FC_Y = 170, FC_H = 66;
int idleShownMinute = -1;

bool localTime(struct tm& t) {
  time_t now = time(nullptr);
  if (now < 1700000000) return false;           // not synced with NTP yet
  now += tzOffset;
  gmtime_r(&now, &t);
  return true;
}

struct WxLook { const uint8_t* big; const uint8_t* small; uint16_t color; const char* text; };
WxLook wxLook(int code, bool day) {
  if (code == 0)  return day ? WxLook{IL_wb_sunny, I_wb_sunny, 0xFE60, "Clear"}
                             : WxLook{IL_bedtime, I_bedtime, 0xBDFF, "Clear"};
  if (code <= 2)  return day ? WxLook{IL_wb_cloudy, I_wb_cloudy, 0xFEA0, "Partly cloudy"}
                             : WxLook{IL_nights_stay, I_nights_stay, 0xBDFF, "Partly cloudy"};
  if (code == 3)  return {IL_cloud, I_cloud, 0xC618, "Cloudy"};
  if (code == 45 || code == 48) return {IL_foggy, I_foggy, 0xAD55, "Fog"};
  if (code >= 51 && code <= 57) return {IL_grain, I_grain, 0x7DDF, "Drizzle"};
  if (code >= 61 && code <= 67) return {IL_umbrella, I_umbrella, 0x4C1F, "Rain"};
  if (code >= 80 && code <= 82) return {IL_umbrella, I_umbrella, 0x4C1F, "Showers"};
  if ((code >= 71 && code <= 77) || code == 85 || code == 86) return {IL_ac_unit, I_ac_unit, 0xDF1F, "Snow"};
  if (code >= 95) return {IL_thunderstorm, I_thunderstorm, 0xFD20, "Thunderstorm"};
  return {IL_cloud, I_cloud, 0xC618, "Cloudy"};
}

// large (56px) 4-bit icon, drawn row by row
void drawIconL(const uint8_t* icon, int x, int y, uint16_t fg, uint16_t bg) {
  uint16_t row[ICON_L_SIZE];
  for (int r = 0; r < ICON_L_SIZE; r++) {
    for (int c = 0; c < ICON_L_SIZE; c += 2) {
      uint8_t v = pgm_read_byte(icon + (r * ICON_L_SIZE + c) / 2);
      row[c] = blend(fg, bg, v >> 4);
      row[c + 1] = blend(fg, bg, v & 0x0F);
    }
    tft.pushImage(x, y + r, ICON_L_SIZE, 1, row);
  }
}

String deg(float v) { return String((int)lroundf(v)); }

// text (top-left at x,y) followed by a small degree ring; returns x after it
int drawTemp(const String& s, int x, int y, int font, uint16_t col, uint16_t bg, int ring) {
  tft.setTextFont(font);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(col, bg, false);
  int w = tft.drawString(s, x, y);
  int cx = x + w + ring + 2, cy = y + ring + 2;
  tft.setCallback(nullptr);
  tft.drawArc(cx, cy, ring, ring > 2 ? ring - 2 : ring - 1, 0, 360, col, bg, true);   // smooth ring
  return cx + ring + 3;
}

void paintIdleClock() {
  struct tm t;
  bool ok = localTime(t);
  wpRect(WP_CLOCK, 0, 0, SCR_W, WX_Y - 2, TFT_BLACK);
  char hm[6];
  if (ok) snprintf(hm, sizeof(hm), "%02d:%02d", t.tm_hour, t.tm_min);
  else    strcpy(hm, "--:--");
  tft.setTextFont(7);                       // the big time (smooth 48px digits)
  tft.setTextDatum(TL_DATUM);
  clockText(TFT_WHITE);
  tft.drawString(hm, 12, 16);

  tft.setTextDatum(TR_DATUM);
  if (ok) {
    tft.setTextFont(4);
    tft.drawString(WDAY[t.tm_wday], SCR_W - 10, 16);
    tft.setTextFont(2);
    clockText(TXT_DIM);
    tft.drawString(String(t.tm_mday) + " " + MONTH[t.tm_mon] + " " + String(1900 + t.tm_year), SCR_W - 10, 44);
  } else {
    tft.setTextFont(2);
    clockText(TXT_DIM);
    tft.drawString(wifiLevel > 0 ? "Getting the time..." : "No WiFi: no clock", SCR_W - 10, 30);
  }
  if (geoHave()) {                          // this PC's position (Windows Location) in place of the city
    tft.setTextFont(2);
    clockText(wpOn(WP_CLOCK) ? TXT_DIM : 0x6B4D);
    tft.drawString(geoText(), SCR_W - 10, 62);
  } else if (wCity.length()) {
    tft.setTextFont(2);
    clockText(wpOn(WP_CLOCK) ? TXT_DIM : 0x6B4D);
    tft.drawString(wCity, SCR_W - 10, 62);
  }
  if (offFirst) idleShownMinute = ok ? t.tm_hour * 60 + t.tm_min : -2;
}
void drawIdleClock() { offscreen(0, 0, SCR_W, WX_Y - 2, paintIdleClock); }

static const int MAP_X = SCR_W - 8 - 72, MAP_Y = WX_Y + 4;   // the minimap in the weather card (72 x 64)
bool mapOnCard() { return geoHave() && geoMapOk; }
void idleMessage(const char* l1, const char* l2) {
  int cx = mapOnCard() ? (4 + MAP_X - 4) / 2 : SCR_W / 2;
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString(l1, cx, WX_Y + WX_H / 2 - 9);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(l2, cx, WX_Y + WX_H / 2 + 10);
}

// what the weather area currently says (to redraw it when that changes)
int weatherViewKey() {
  if (hasLocation && weather.ok) return 1;
  return 2 + (hasLocation ? 10 : 0) + (wifiLevel > 0 ? 100 : 0) + (weatherHttp != 0 ? 1000 : 0);
}
int idleShownWeather = 0;

void paintIdleWeather() {
  wpRect(WP_CLOCK, 0, WX_Y, SCR_W, FC_Y - WX_Y, TFT_BLACK);
  tft.fillRoundRect(4, WX_Y, SCR_W - 8, WX_H, 10, CARD_BG);
  if (mapOnCard()) drawMiniMap(MAP_X, MAP_Y);
  if (!hasLocation || !weather.ok) {
    if (!hasLocation)          idleMessage("Set your city in NUI.os", "Clock screen tab, then Sync");
    else if (wifiLevel <= 0)   idleMessage("No WiFi", "The weather needs an internet connection");
    else if (weatherHttp != 0) idleMessage("Weather service not reachable", "Trying again in a minute");
    else                       idleMessage("Loading the weather...", "");
    drawIdleBottom();
    return;
  }
  // now
  WxLook L = wxLook(weather.code, weather.day);
  drawIconL(L.big, 12, WX_Y + 8, L.color, CARD_BG);
  int x = drawTemp(deg(weather.temp), 76, WX_Y + 12, 6, TFT_WHITE, CARD_BG, 4);
  tft.setTextFont(4);
  x += tft.drawString(wFahrenheit ? "F" : "C", x, WX_Y + 12);
  if (mapOnCard()) {                        // the details in small text between the temperature and the map
    int rx = max(x + 8, 150), w = MAP_X - 6 - rx;
    tft.setTextFont(2);
    tft.setTextDatum(TL_DATUM);
    tft.setTextColor(TFT_WHITE, CARD_BG, false);
    String cond = L.text;
    while (cond.length() > 3 && tft.textWidth(cond) > w) cond.remove(cond.length() - 1);
    tft.drawString(cond, rx, WX_Y + 6);
    tft.setTextFont(1);
    tft.setTextColor(TXT_DIM, CARD_BG, false);
    tft.drawString("Feels " + deg(weather.feels) + "\xC2\xB0", rx, WX_Y + 28);
    tft.drawString("Humidity " + String(weather.hum) + "%", rx, WX_Y + 42);
    tft.drawString("Wind " + deg(weather.wind) + (wFahrenheit ? " mph" : " km/h"), rx, WX_Y + 56);
    drawIdleBottom();
    return;
  }

  const int rx = 200;
  tft.setTextFont(2);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString(L.text, rx, WX_Y + 4);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString("Feels", rx, WX_Y + 20);
  drawTemp(deg(weather.feels), rx + 40, WX_Y + 20, 2, TXT_DIM, CARD_BG, 2);
  tft.drawString("Humidity " + String(weather.hum) + "%", rx, WX_Y + 36);
  tft.drawString("Wind " + deg(weather.wind) + (wFahrenheit ? " mph" : " km/h"), rx, WX_Y + 52);

  drawIdleBottom();
}
void drawIdleWeather() { if (offFirst) idleShownWeather = weatherViewKey(); offscreen(0, WX_Y, SCR_W, SCR_H - WX_Y, paintIdleWeather); }

// why the chip last started: a power dip or the reset button shows as "power-on" / "brownout"
const char* resetReasonName() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power-on";
    case ESP_RST_EXT: return "reset pin";
    case ESP_RST_SW: return "restart";
    case ESP_RST_PANIC: return "crash";
    case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "watchdog";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_DEEPSLEEP: return "deep sleep";
    default: return "unknown";
  }
}

// ---------------- Claude Code usage (read on the PC by the manager) ----------------
// GET <pcUrl>/api/board/claude/ -> {"ok":1,"act":1,"bt":tokens in the 5-hour block,"bl":minutes left,
//   "br":"06:00" (block resets),"td":today's tokens,"to":today's output,"tn":replies,"ts":sessions,"m":"Opus 5.5"}
// Fetched every minute while the clock screen shows (the card is only there).
static const int32_t NO_CHANGE = INT32_MIN;   // no earlier data to compare with
struct ClaudeUse {
  bool ok = false, act = false;
  uint64_t bt = 0, td = 0, to = 0;
  uint16_t bl = 0, tn = 0, ts = 0;
  char br[6] = "", m[13] = "";
  // Claude view
  uint64_t pt[3] = {0, 0, 0};                 // today, this week, this month
  int32_t  pc[3] = {NO_CHANGE, NO_CHANGE, NO_CHANGE};   // % change vs the same point of the previous period
  uint64_t gk[3] = {0, 0, 0};                 // gauges: 5-hour block, day, 7-day window: tokens
  uint8_t  gt[3] = {0, 0, 0};                 //   % of the window gone (the ring)
  uint16_t gp[3] = {0, 0, 0};                 //   % of your busiest such window
  uint16_t gl[3] = {0, 0, 0};                 //   minutes to the reset
  char     gr[3][10] = {"", "", ""};          //   reset time ("06:00", "Sat 14:00")
  char cm[13] = "", cf[8] = "", pl[13] = "", pu[8] = "", last[6] = "";
  bool pa = false;
};
ClaudeUse claude, claudeNew;
volatile int  claudeHttp = 0;
uint32_t claudeLast = 0;
uint16_t claudeVer = 0;
String claudeUrl;
static const uint32_t CLAUDE_EVERY_MS = 60000, CLAUDE_RETRY_MS = 30000, CLAUDE_VIEW_MS = 30000;

void claudeTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "GET", claudeUrl, 6000, true);
  if (code == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, c)) {
      claudeNew.ok = (doc["ok"] | 0) != 0;
      claudeNew.act = (doc["act"] | 0) != 0;
      claudeNew.bt = doc["bt"].as<uint64_t>();
      claudeNew.td = doc["td"].as<uint64_t>();
      claudeNew.to = doc["to"].as<uint64_t>();
      static const char* PT[3] = {"dt", "wt", "mt"};
      static const char* PC[3] = {"dc", "wc", "mc"};
      static const char* G[3] = {"gb", "gd", "gw"};
      for (int i = 0; i < 3; i++) {
        claudeNew.pt[i] = doc[PT[i]].as<uint64_t>();
        claudeNew.pc[i] = doc[PC[i]].isNull() ? NO_CHANGE : doc[PC[i]].as<int32_t>();
        String g = G[i];
        claudeNew.gp[i] = min<int32_t>(doc[g].as<int32_t>(), 65535);
        claudeNew.gt[i] = constrain(doc[g + "t"].as<int>(), 0, 100);
        claudeNew.gk[i] = doc[g + "k"].as<uint64_t>();
        claudeNew.gl[i] = min<int32_t>(doc[g + "l"].as<int32_t>(), 65535);
        strlcpy(claudeNew.gr[i], doc[g + "r"] | "", sizeof(claudeNew.gr[i]));
      }
      strlcpy(claudeNew.cm, doc["cm"] | "", sizeof(claudeNew.cm));
      strlcpy(claudeNew.cf, doc["cf"] | "", sizeof(claudeNew.cf));
      strlcpy(claudeNew.pl, doc["pl"] | "", sizeof(claudeNew.pl));
      strlcpy(claudeNew.pu, doc["pu"] | "", sizeof(claudeNew.pu));
      strlcpy(claudeNew.last, doc["last"] | "", sizeof(claudeNew.last));
      claudeNew.pa = (doc["pa"] | 0) != 0;
      claudeNew.bl = doc["bl"] | 0;
      claudeNew.tn = doc["tn"] | 0;
      claudeNew.ts = doc["ts"] | 0;
      strlcpy(claudeNew.br, doc["br"] | "", sizeof(claudeNew.br));
      strlcpy(claudeNew.m, doc["m"] | "", sizeof(claudeNew.m));
      claudeReady = true;
    } else code = -2;
  }
  c.stop();
  claudeHttp = code;
  svcHit(SV_CLAUDE, code);
  claudeBusy = false;
  vTaskDelete(nullptr);
}

// The numbers stay on screen when NUI.os misses a request or restarts; only after 3 minutes without an
// answer does the view say so.
uint32_t claudeGoodAt = 0;
bool claudeFresh() { return claude.ok && (claudeHttp == 200 || millis() - claudeGoodAt < 180000); }
void claudeTick() {
  static bool shownFresh = false;
  bool news = false;
  if (claudeReady && !claudeBusy) { claude = claudeNew; claudeReady = false; claudeVer++; claudeGoodAt = millis(); news = true; }
  static int shownHttp = 0;
  if (claudeHttp != shownHttp) { shownHttp = claudeHttp; claudeVer++; news = true; }
  if (claudeFresh() != shownFresh) { shownFresh = !shownFresh; news = true; }
  if (news && claudeMode && !monView) drawClaudeView();
  if (!((claudeOn && idleMode) || (claudeMode && !monView)) || !pcUrl.length() || wifiLevel <= 0 || claudeBusy || weatherBusy ||
      stocksBusy || trackBusy || lockBusy || netHold()) return;
  uint32_t every = claudeHttp != 200 ? CLAUDE_RETRY_MS : claudeMode ? CLAUDE_VIEW_MS : CLAUDE_EVERY_MS;
  if (!claudeDue && millis() - claudeLast < every) return;
  claudeUrl = pcUrl + "/api/board/claude/";
  claudeDue = false;
  claudeLast = millis();
  claudeBusy = true;
  if (xTaskCreate(claudeTask, "claude", 6144, nullptr, 1, nullptr) != pdPASS) {
    claudeBusy = false;
    claudeLast = millis() - every + 5000;
  }
}

String fmtTokens(uint64_t n) {            // 950, 9.3K, 293K, 67.2M, 1.23B
  if (n < 1000) return String((uint32_t)n);
  if (n < 10000) return String(n / 1000.0f, 1) + "K";
  if (n < 1000000) return String((uint32_t)(n / 1000)) + "K";
  if (n < 1000000000ULL) return String(n / 1000000.0f, n < 100000000ULL ? 1 : 0) + "M";
  return String(n / 1000000000.0, n < 10000000000ULL ? 2 : 1) + "B";
}

static const uint16_t CLAUDE_COL = 0xDBAA;   // #d97757, Claude's orange
void drawClaudeSpark(int cx, int cy, int r, uint16_t col) {   // the asterisk-like spark
  for (int k = 0; k < 6; k++) {
    float a = k * PI / 6;
    int dx = (int)lroundf(cosf(a) * r), dy = (int)lroundf(sinf(a) * r);
    tft.drawLine(cx - dx, cy - dy, cx + dx, cy + dy, col);
    tft.drawLine(cx - dx + 1, cy - dy, cx + dx + 1, cy + dy, col);
  }
}

void claudeColumn(int x, const char* label, const String& value, const String& sub, uint16_t valCol) {
  tft.setTextDatum(TL_DATUM);
  tft.setTextFont(1);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(label, x, FC_Y + 23);
  tft.setTextFont(2);
  tft.setTextColor(valCol, CARD_BG, false);
  tft.drawString(value, x, FC_Y + 32);
  tft.setTextFont(1);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(sub, x, FC_Y + 50);
}

void drawClaudeCard() {
  tft.fillRoundRect(4, FC_Y, SCR_W - 8, FC_H, 8, CARD_BG);
  drawClaudeSpark(16, FC_Y + 11, 6, CLAUDE_COL);
  tft.setTextDatum(ML_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString("Claude Code", 28, FC_Y + 11);
  bool have = claudeHttp == 200 || claude.ok;
  if (!have || !claude.ok) {
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TXT_DIM, CARD_BG, false);
    tft.drawString(claudeHttp == 0 || claudeBusy ? "Loading usage..." :
                   claudeHttp == 200 ? "Claude Code not found on the PC" : "NUI.os not reachable",
                   SCR_W / 2, FC_Y + 42);
    return;
  }
  tft.setTextDatum(MR_DATUM);
  tft.setTextFont(1);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  String right = claude.m;
  if (claude.act) right = String(claude.bl / 60) + "h " + (claude.bl % 60 < 10 ? "0" : "") + String(claude.bl % 60) + "m left  " + right;
  tft.drawString(right, SCR_W - 12, FC_Y + 11);

  const int cx0 = 14, cw = (SCR_W - 28) / 3;
  if (claude.act) {
    claudeColumn(cx0, "5H BLOCK", fmtTokens(claude.bt), String("resets ") + claude.br, CLAUDE_COL);
    int used = 300 - min<int>(claude.bl, 300);              // block time gone, of 5 h
    drawProgress(cx0, FC_Y + 60, cw - 14, 3, used * 100 / 300, CLAUDE_COL);
  } else {
    claudeColumn(cx0, "5H BLOCK", "-", "no block running", TXT_DIM);
  }
  claudeColumn(cx0 + cw, "TODAY", fmtTokens(claude.td), String(claude.tn) + (claude.tn == 1 ? " reply" : " replies"), TFT_WHITE);
  claudeColumn(cx0 + 2 * cw, "OUTPUT", fmtTokens(claude.to),
               String(claude.ts) + (claude.ts == 1 ? " session" : " sessions"), TFT_WHITE);
}

// The bottom row shows the 4-day forecast, the stock charts, the song playing on the PC and
// Claude Code usage, in turn (every 10 s).
static const uint32_t BOTTOM_SWAP_MS = 10000;
enum { BV_MSG, BV_FORECAST, BV_STOCKS, BV_MUSIC, BV_CLAUDE };
bool musicOnBottom() { return musicOnIdle && track.ok && track.playing; }
// The cards take turns (every 10 s): music, forecast, stocks, Claude Code. After the last card a
// photo takes the whole screen for phSlots turns, then the Matrix for matrixSlots turns (when they
// are on), then the clock is back.
int bottomCards(int* v) {
  int n = 0;
  if (musicOnBottom()) v[n++] = BV_MUSIC;
  if (hasLocation && weather.ok) v[n++] = BV_FORECAST;
  if (stocksOn) v[n++] = BV_STOCKS;
  if (claudeOn) v[n++] = BV_CLAUDE;
  return n;
}
uint32_t idleAt = 0;                             // the turns start with the standby screen: the first card first
int photoSlots() { return phMode && phStored() ? phSlots : 0; }
int idleTurn() {                                 // what should cover the clock screen now
  if (!idleMode) return SV_NONE;
  int pn = photoSlots(), v[4], n = max(1, bottomCards(v));          // no cards: the clock alone has one turn
  if (pn && phMode == 2) return SV_PHOTO;
  int s = ((millis() - idleAt) / BOTTOM_SWAP_MS) % (n + pn + (matrixOn ? matrixSlots : 0));
  return s < n ? SV_NONE : s < n + pn ? SV_PHOTO : SV_MATRIX;
}
int bottomView() {
  int v[4], n = bottomCards(v);
  if (!n) return BV_MSG;
  // while something covers the screen, the last card stays underneath
  int slot = ((millis() - idleAt) / BOTTOM_SWAP_MS) % (n + photoSlots() + (matrixOn ? matrixSlots : 0));
  if (slot >= n) slot = n - 1;
  return v[slot];
}
int bottomViewKey() {
  switch (bottomView()) {
    case BV_STOCKS: return 1 + (stocksVer << 2);
    case BV_FORECAST: return 2;
    case BV_MUSIC: return 4 + (trackVer << 2);
    case BV_CLAUDE: return 2 + ((claudeVer + 1) << 2);
    default: return 3;
  }
}
int idleShownBottom = 0;
void drawMusicCard();
void drawMusicCardProgress();

void drawForecast() {
  const int cw = (SCR_W - 8 - 3 * 4) / 4;
  for (int i = 0; i < 4; i++) {
    int cx = 4 + i * (cw + 4);
    tft.fillRoundRect(cx, FC_Y, cw, FC_H, 8, CARD_BG);
    WxLook d = wxLook(weather.dCode[i], true);
    tft.setTextFont(2);
    tft.setTextDatum(TC_DATUM);
    tft.setTextColor(i == 0 ? TFT_WHITE : TXT_DIM, CARD_BG, false);
    tft.drawString(i == 0 ? "Today" : WDAY3[weather.dWday[i]], cx + cw / 2, FC_Y + 3);
    drawIcon(d.small, cx + (cw - ICON_SIZE) / 2, FC_Y + 20, d.color, CARD_BG);
    String mx = deg(weather.dMax[i]), mn = deg(weather.dMin[i]);
    int total = tft.textWidth(mx) + 7 + 4 + tft.textWidth(mn) + 7;
    int tx = drawTemp(mx, cx + (cw - total) / 2, FC_Y + 48, 2, TFT_WHITE, CARD_BG, 2);
    drawTemp(mn, tx + 4, FC_Y + 48, 2, TXT_DIM, CARD_BG, 2);
  }
}

String priceText(float p) {
  float a = fabsf(p);
  return String(p, a >= 1000 ? 0 : a >= 1 ? 2 : 4);
}

// One stock: symbol, change %, price and a line chart of the range.
//  +--------------+
//  | AAPL  +1.24% |
//  | 231.50 USD   |
//  |  /\_/\__/‾‾  |
//  +--------------+
void paintStockCard(const Stock& s, int x, int y, int w, int h) {
  tft.fillRoundRect(x, y, w, h, 8, CARD_BG);
  bool up = s.change >= 0;
  uint16_t col = up ? OK_COL : BAD_COL;
  String sym = s.sym;
  int dot = sym.indexOf('.');                    // PETR4.SA -> PETR4
  if (dot > 0) sym.remove(dot);
  String chg = String(up ? "+" : "") + String(s.change, fabsf(s.change) >= 10 ? 1 : 2) + "%";
  tft.setTextFont(1);
  tft.setTextDatum(TR_DATUM);
  tft.setTextColor(col, CARD_BG, false);
  int room = w - 6 - 5 - tft.drawString(chg, x + w - 5, y + 6) - 4;   // left of the change, a 4 px gap
  // the symbol fits its room: the 16 px font, else the 8 px one, else cut short ("USDC-USD", "EURUSD=X")
  bool big = tft.textWidth(sym, 2) <= room;
  tft.setTextFont(big ? 2 : 1);
  while (sym.length() > 1 && tft.textWidth(sym) > room) sym.remove(sym.length() - 1);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString(sym, x + 6, big ? y + 2 : y + 6);
  tft.setTextFont(2);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  int pw = tft.drawString(priceText(s.price), x + 6, y + 17);
  tft.setTextFont(1);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(s.cur, x + 6 + pw + 3, y + 22);

  // chart
  const int cx = x + 5, cw = w - 10, cy = y + 35, ch = h - 39;
  if (s.n < 2) return;
  float lo = s.base, hi = s.base;
  for (int i = 0; i < s.n; i++) { lo = min(lo, s.pts[i]); hi = max(hi, s.pts[i]); }
  if (hi - lo < 1e-6f) { hi += 1; lo -= 1; }
  auto yOf = [&](float v) { return cy + ch - 1 - (int)lroundf((v - lo) / (hi - lo) * (ch - 1)); };
  uint16_t fill = mix(col, CARD_BG, 55);
  int16_t ys[SCR_W / 2];
  for (int px = 0; px < cw; px++) {              // tinted area under the line
    float f = (float)px * (s.n - 1) / (cw - 1);
    int i = min((int)f, s.n - 2);
    ys[px] = yOf(s.pts[i] + (s.pts[i + 1] - s.pts[i]) * (f - i));
    tft.drawFastVLine(cx + px, ys[px], cy + ch - ys[px], fill);
  }
  int by = yOf(s.base);                          // start of the range / previous close, dotted
  for (int px = 0; px < cw; px += 3) tft.drawPixel(cx + px, by, TXT_DIM);
  for (int px = 1; px < cw; px++) tft.drawLine(cx + px - 1, ys[px - 1], cx + px, ys[px], col);
}
void drawStockCard(const Stock& s, int x, int y, int w, int h) { offscreen(x, y, w, h, [&] { paintStockCard(s, x, y, w, h); }); }

void drawStocks() {
  if (!stockCount) {
    tft.fillRoundRect(4, FC_Y, SCR_W - 8, FC_H, 8, CARD_BG);
    tft.setTextDatum(MC_DATUM);
    tft.setTextFont(2);
    tft.setTextColor(TFT_WHITE, CARD_BG, false);
    bool waiting = stocksHttp == 0 || stocksBusy;
    tft.drawString(waiting ? "Loading stock prices..." :
                   stocksHttp == 200 ? "No prices for these symbols" : "NUI.os not reachable",
                   SCR_W / 2, FC_Y + FC_H / 2 - 8);
    tft.setTextColor(TXT_DIM, CARD_BG, false);
    tft.drawString(stocksHttp == 200 || waiting ? "" : "Stock prices come through NUI.os",
                   SCR_W / 2, FC_Y + FC_H / 2 + 10);
    return;
  }
  const int gap = 4, w = (SCR_W - 8 - gap * (STOCK_MAX - 1)) / STOCK_MAX;
  int total = stockCount * w + (stockCount - 1) * gap, x = (SCR_W - total) / 2;
  for (int i = 0; i < stockCount; i++, x += w + gap) drawStockCard(stocks[i], x, FC_Y, w, FC_H);
}

void paintIdleBottom() {
  wpRect(WP_CLOCK, 0, FC_Y, SCR_W, SCR_H - FC_Y, TFT_BLACK);
  int v = bottomView();
  if (v == BV_STOCKS) drawStocks();
  else if (v == BV_FORECAST) drawForecast();
  else if (v == BV_MUSIC) drawMusicCard();
  else if (v == BV_CLAUDE) drawClaudeCard();
  else {
    tft.setTextDatum(ML_DATUM);
    tft.setTextFont(2);
    clockText(wpOn(WP_CLOCK) ? TXT_DIM : 0x6B4D);
    String hint = "Tap anywhere to open NDeck";
    int w = LOGO_S + 8 + tft.textWidth(hint), x = (SCR_W - w) / 2, cy = FC_Y + FC_H / 2;
    drawLogo(x, cy - LOGO_S / 2, LOGO_S, TFT_BLACK, WP_CLOCK);
    tft.drawString(hint, x + LOGO_S + 8, cy);
  }
}
void drawIdleBottom() { if (offFirst) idleShownBottom = bottomViewKey(); offscreen(0, FC_Y, SCR_W, SCR_H - FC_Y, paintIdleBottom); }

void drawIdle() {
  pageOnScreen = false;
  if (phMode == 2 && phStored()) { saver = SV_NONE; return; }   // photos only: saverTick draws the next one
  offscreen(0, 0, SCR_W, SCR_H, [] {
    wpRect(WP_CLOCK, 0, 0, SCR_W, SCR_H, TFT_BLACK);
    drawIdleClock();
    drawIdleWeather();
  });
}

// ---------------- Claude Code view (full screen) ----------------
// Opened by a "Claude Code" key or from the manager. Back with the "< NDeck" bar; a tap elsewhere
// refreshes. Header: model badge. Tiles: today / week / month with the change against the same
// point of the previous period. Gauges: the ring counts down to the reset (5-hour block, day,
// 7-day window), tokens in the middle, red when above your busiest such window. Bottom: the plan.
static const int CV_HDR = 28, CV_TY = 33, CV_TH = 58, CV_GY = 141, CV_GR = 38, CV_GIR = 31, CV_SY = 205, CV_SH = 32;

uint16_t modelColor(const char* fam) {
  if (!strcmp(fam, "opus")) return CLAUDE_COL;
  if (!strcmp(fam, "sonnet")) return tft.color565(74, 144, 226);
  if (!strcmp(fam, "haiku")) return tft.color565(46, 170, 110);
  if (!strcmp(fam, "fable")) return tft.color565(155, 100, 220);
  return 0x6B4D;
}

String fmtLeft(uint16_t m) {               // 42m, 1h 58m, 5d 9h
  if (m < 60) return String(m) + "m";
  if (m < 1440) return String(m / 60) + "h " + (m % 60 < 10 ? "0" : "") + String(m % 60) + "m";
  return String(m / 1440) + "d " + String((m % 1440) / 60) + "h";
}

void paintClaudeHeader() {
  tft.fillRect(0, 0, SCR_W, CV_HDR, BAR_BG);
  int cx = 12, cy = CV_HDR / 2;                   // "<" chevron: back to the deck
  for (int d = 0; d < 2; d++) {
    tft.drawLine(cx + 5 + d, cy - 6, cx - 1 + d, cy, TFT_WHITE);
    tft.drawLine(cx - 1 + d, cy, cx + 5 + d, cy + 6, TFT_WHITE);
  }
  drawLogo(24, (CV_HDR - LOGO_S) / 2, LOGO_S, BAR_BG);
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, BAR_BG, false);
  tft.drawString("NDeck", 24 + LOGO_S + 6, cy);
  drawClaudeSpark(122, cy, 6, CLAUDE_COL);
  tft.drawString("Claude Code", 133, cy);
  const char* name = claude.cm[0] ? claude.cm : claude.m;   // model badge
  if (name[0]) {
    tft.setTextFont(1);
    int w = tft.textWidth(name) + 14, x = SCR_W - 6 - w;
    uint16_t c = modelColor(claude.cf);
    tft.fillRoundRect(x, cy - 8, w, 16, 8, c);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_WHITE, c, false);
    tft.drawString(name, x + w / 2, cy + 1);
  }
}
void drawClaudeHeader() { offscreen(0, 0, SCR_W, CV_HDR, paintClaudeHeader); }

void paintClaudeTile(int i) {
  static const char* LBL[3] = {"TODAY", "THIS WEEK", "THIS MONTH"};
  static const char* PREV[3] = {"vs yesterday", "vs last week", "vs last month"};
  const int w = 101, x = 5 + i * (w + 4), y = CV_TY;
  tft.fillRoundRect(x, y, w, CV_TH, 8, CARD_BG);
  tft.setTextFont(1);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(LBL[i], x + 8, y + 6);
  String v = fmtTokens(claude.pt[i]);
  tft.setTextFont(tft.textWidth(v, 4) <= w - 14 ? 4 : 2);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString(v, x + 7, y + 18);
  tft.setTextFont(1);
  int32_t c = claude.pc[i];
  int ty = y + CV_TH - 15;                       // the smooth 10 px font: clear of the card's rounded bottom
  if (c == NO_CHANGE) {
    tft.setTextColor(TXT_DIM, CARD_BG, false);
    tft.drawString("no earlier data", x + 8, ty);
    return;
  }
  uint16_t col = c > 0 ? OK_COL : c < 0 ? BAD_COL : TXT_DIM;
  int ax = x + 12, ay = ty + 3;                   // up / down triangle
  if (c > 0) tft.fillTriangle(ax - 4, ay + 3, ax + 4, ay + 3, ax, ay - 4, col);
  else if (c < 0) tft.fillTriangle(ax - 4, ay - 3, ax + 4, ay - 3, ax, ay + 4, col);
  else tft.fillRect(ax - 4, ay - 1, 9, 3, col);
  int32_t a = c < 0 ? -c : c;
  String s = a >= 1000 ? String((a + 100) / 100.0f, a >= 9900 ? 0 : 1) + "x" : String(a) + "%";
  tft.setTextColor(col, CARD_BG, false);
  tft.drawString(s, x + 20, ty);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  int sx = x + 20 + tft.textWidth(s) + 4;
  if (sx + tft.textWidth(PREV[i] + 3) <= x + w - 4) tft.drawString(PREV[i] + 3, sx, ty);   // "yesterday"... if it fits
}
void drawClaudeTile(int i) { offscreen(5 + i * 105, CV_TY, 101, CV_TH, [=] { paintClaudeTile(i); }); }

void paintClaudeGauge(int i) {
  static const char* LBL[3] = {"5-HOUR", "TODAY", "7-DAY"};
  const int x = 55 + i * 105, y = CV_GY;
  const uint32_t a0 = 50, a1 = 310;               // 0 deg = bottom, clockwise: a gap at the bottom
  bool on = i != 0 || claude.act;
  if (i == 2 && !claude.gr[2][0]) on = false;
  uint16_t track = 0x2945, col = claude.gp[i] > 100 ? BAD_COL : CLAUDE_COL;
  tft.drawSmoothArc(x, y, CV_GR, CV_GIR, a0, a1, track, TFT_BLACK, true);
  int pct = on ? claude.gt[i] : 0;
  if (pct > 0) tft.drawSmoothArc(x, y, CV_GR, CV_GIR, a0, a0 + max<uint32_t>(2, (a1 - a0) * pct / 100), col, TFT_BLACK, true);
  tft.fillCircle(x, y, CV_GIR - 2, TFT_BLACK);
  String v = on ? fmtTokens(claude.gk[i]) : String("-");
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(tft.textWidth(v, 4) <= 2 * CV_GIR - 8 ? 4 : 2);
  tft.setTextColor(TFT_WHITE, TFT_BLACK, false);
  tft.drawString(v, x, y - 7);
  tft.setTextFont(1);
  tft.setTextColor(TXT_DIM, TFT_BLACK, false);
  tft.drawString(on ? "tokens" : (i == 0 ? "no block" : "idle"), x, y + 13);
  tft.setTextColor(on ? col : TXT_DIM, TFT_BLACK, false);
  tft.drawString(LBL[i], x, y + CV_GR - 6);
  tft.setTextColor(TFT_WHITE, TFT_BLACK, false);
  tft.drawString(on ? String("resets ") + claude.gr[i] : String("-"), x, y + CV_GR + 9);
  tft.setTextColor(TXT_DIM, TFT_BLACK, false);
  tft.drawString(on ? fmtLeft(claude.gl[i]) + " left" : String(""), x, y + CV_GR + 20);
}
void drawClaudeGauge(int i) { offscreen(3 + i * 105, CV_GY - CV_GR - 1, 105, CV_SY - (CV_GY - CV_GR - 1), [=] { paintClaudeGauge(i); }); }

void drawClaudePlan() {                    // one tag: "(o) Pro  .  paid until 28 Dec"
  tft.fillRect(0, CV_SY, SCR_W, SCR_H - CV_SY, TFT_BLACK);
  if (!claude.pl[0]) return;
  tft.setTextFont(2);
  String a = claude.pl, b = claude.pu[0] ? String("paid until ") + claude.pu : String(claude.pa ? "active" : "signed out");
  int wa = tft.textWidth(a), wb = tft.textWidth(b), w = 22 + wa + 14 + wb + 12, h = 22;
  int x = (SCR_W - w) / 2, y = CV_SY + 8;
  tft.fillRoundRect(x, y, w, h, h / 2, CARD_BG);
  tft.fillCircle(x + 12, y + h / 2, 3, claude.pa ? OK_COL : 0xFD20);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString(a, x + 22, y + h / 2 + 1);
  tft.fillCircle(x + 22 + wa + 7, y + h / 2, 1, TXT_DIM);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(b, x + 22 + wa + 14, y + h / 2 + 1);
}

void paintClaudeView() {
  drawClaudeHeader();
  tft.fillRect(0, CV_HDR, SCR_W, SCR_H - CV_HDR, TFT_BLACK);
  if (!claudeFresh()) {
    tft.setTextDatum(MC_DATUM);
    tft.setTextFont(4);
    tft.setTextColor(TFT_WHITE, TFT_BLACK, false);
    bool loading = claudeHttp == 0 || (claudeBusy && claudeHttp != 200);
    tft.drawString(loading ? "Loading..." : claudeHttp == 200 ? "Claude Code not found" : "Manager not reachable",
                   SCR_W / 2, 118);
    tft.setTextFont(2);
    tft.setTextColor(TXT_DIM, TFT_BLACK, false);
    tft.drawString(loading ? "asking NUI.os" : claudeHttp == 200 ? "no Claude Code logs on the PC"
                   : "start NUI.os on the PC", SCR_W / 2, 148);
    return;
  }
  for (int i = 0; i < 3; i++) drawClaudeTile(i);
  for (int i = 0; i < 3; i++) drawClaudeGauge(i);
  drawClaudePlan();
}
void drawClaudeView() {
  if (!claudeMode) return;
  if (monView) { drawMonView(); return; }
  pageOnScreen = false;
  offscreen(0, 0, SCR_W, SCR_H, paintClaudeView);
}

void openClaude(bool monitor) {
  if (lockMode || locked) return;
  claudeMode = true;
  monView = monitor;
  playerMode = idleMode = netMode = aboutMode = inSettings = mktMode = prMode = false;
  toastUntil = 0;
  dimmed = false;
  setBacklight(fullBacklight());
  claudeDue = true;
  lastActivity = millis();
  drawClaudeView();
}
void enterClaude() { openClaude(false); }

void exitClaude() {
  claudeMode = mktMode = prMode = monView = false;
  lastActivity = millis();
  drawPage();
}

// ---------------- Monitor view: this PC or the deck ----------------
// A "Monitor" key (or POST /api/monitor) opens it. The buttons under the header choose what it shows
// (PC, DECK) and over how long (5m, 30m, 1h): the same gauges, indicators and charts as NUI.os's Monitor tab
// (two charts a source, as there: tap the chart for the other one).
// Every 3 s the deck asks
//   GET <pcUrl>/api/board/monitor/?w=<seconds>&hp=..&hs=..&rs=..&tc=..&bt=..&fs=..  (with its own numbers)
// and gets both at once (deck/monitor.py board()), so a source button changes the view at once.
// Each part is drawn off screen (the key canvas for a gauge, a 320x24 band for the rest) and pushed
// whole: nothing blinks on a refresh.
struct MonData {
  bool ok = false, bc = false;
  int16_t c = -1, r = -1, d = -1, b = -1;
  uint16_t u = 0, w = 0, pr = 0;
  int32_t pu = -1;
  int16_t s[6][60];                               // CPU, RAM %, download, upload KB/s, deck memory %, WiFi dBm (-1: a gap)
  char nm[15] = "", os[17] = "";
};
MonData mon, monNew;
volatile bool monReady = false;
volatile int monHttp = 0;
uint32_t monLast = 0;
uint8_t monSrc = 0, monWin = 0, monPick = 0;      // PC / DECK, 5 min / 30 min / 1 h, the source's 1st or 2nd chart
String monUrl;
static const int MV_SY = 28, MV_GY = 52, MV_TY = 122, MV_CY = 170, MV_BH = 24;   // MV_TY: two rows of indicators
static const int MVB_X[5] = {4, 70, 214, 248, 286}, MVB_W[5] = {62, 62, 32, 36, 30};
static const char* MVB_T[5] = {"PC", "DECK", "5m", "30m", "1h"};
static const uint16_t MV_WIN_S[3] = {300, 1800, 3600};
static uint16_t mvBlue() { return tft.color565(0x33, 0x8c, 0xed); }
static uint16_t mvOrange() { return tft.color565(0xe7, 0x66, 0x24); }
static uint8_t deckMemPct() {
  uint32_t t = heap_caps_get_total_size(MALLOC_CAP_8BIT), f = heap_caps_get_free_size(MALLOC_CAP_8BIT);
  return t ? (uint8_t)(100 - 100ULL * f / t) : 0;
}
static int wifiPct() { int r = WiFi.RSSI(); return r ? constrain(2 * (r + 100), 0, 100) : -1; }
static int flashPct() { return fsOk && LittleFS.totalBytes() ? (int)(100ULL * LittleFS.usedBytes() / LittleFS.totalBytes()) : -1; }

void monTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "GET", monUrl, 5000, true);
  if (code == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, c)) {
      monNew.ok = (doc["ok"] | 0) != 0;
      monNew.c = doc["c"] | -1; monNew.r = doc["r"] | -1; monNew.d = doc["d"] | -1; monNew.b = doc["b"] | -1;
      monNew.bc = (doc["bc"] | 0) != 0;
      monNew.u = min<int32_t>(doc["u"] | 0, 65535);
      monNew.w = min<int32_t>(doc["w"] | 0, 65535);
      strlcpy(monNew.nm, doc["n"] | "PC", sizeof(monNew.nm));
      strlcpy(monNew.os, doc["os"] | "", sizeof(monNew.os));
      monNew.pu = doc["pu"] | -1;
      monNew.pr = doc["pr"] | 0;
      static const char* K[6] = {"h", "m", "nd", "nu", "dh", "dr"};
      for (int k = 0; k < 6; k++) {
        int i = 0;
        for (JsonVariant v : doc[K[k]].as<JsonArray>()) {
          if (i >= 60) break;
          monNew.s[k][i++] = constrain(v.as<int>(), -200, 30000);
        }
        while (i < 60) monNew.s[k][i++] = -1;
      }
      monReady = true;
    } else code = -2;
  }
  c.stop();
  monHttp = code;
  monBusy = false;
  vTaskDelete(nullptr);
}

void monGauge(TFT_eSPI& g, int ox, int oy, const char* lbl, int v) {
  const int x = ox + 40, y = oy + 32;
  g.drawSmoothArc(x, y, 30, 24, 50, 310, 0x2945, TFT_BLACK, true);
  if (v > 0) g.drawSmoothArc(x, y, 30, 24, 50, 50 + max(2, 260 * min(v, 100) / 100), mvBlue(), TFT_BLACK, true);
  g.setTextDatum(MC_DATUM);
  g.setTextColor(TFT_WHITE, TFT_BLACK, false);
  g.drawString(v >= 0 ? String(v) : String("-"), x, y + 1, 4);
  g.setTextColor(TXT_DIM, TFT_BLACK, false);
  g.drawString(lbl, x, oy + 62, 2);
}

void monGauges() {                                // the four gauges of NUI.os's Monitor tab for this source
  static const char* L[2][4] = {{"CPU", "MEMORY", "DISK", "BATTERY"}, {"MEMORY", "WIFI", "CHIP", "FLASH"}};
  int v[4];
  if (monSrc == 0) { v[0] = mon.ok ? mon.c : -1; v[1] = mon.ok ? mon.r : -1; v[2] = mon.ok ? mon.d : -1; v[3] = mon.ok ? mon.b : -1; }
  else { v[0] = deckMemPct(); v[1] = wifiPct(); v[2] = (int)temperatureRead(); v[3] = flashPct(); }
  for (int i = 0; i < 4; i++) {
    if (keyCanvasOk) {
      keyCanvas.fillSprite(TFT_BLACK);
      monGauge(keyCanvas, 0, 0, L[monSrc][i], v[i]);
      keyCanvas.pushSprite(i * CELL_W, MV_GY);
    } else {
      tft.fillRect(i * CELL_W, MV_GY, CELL_W, CELL_H, TFT_BLACK);
      monGauge(tft, i * CELL_W, MV_GY, L[monSrc][i], v[i]);
    }
  }
}

void monSel(TFT_eSPI& g, int oy) {               // PC DECK ... 5m 30m 1h
  g.setTextDatum(MC_DATUM);
  for (int i = 0; i < 5; i++) {
    bool on = i < 2 ? monSrc == i : monWin == i - 2;
    uint16_t bg = on ? mvBlue() : (uint16_t)0x2104;
    g.fillRoundRect(MVB_X[i], MV_SY + 3 - oy, MVB_W[i], 19, 6, bg);
    g.setTextColor(on ? TFT_WHITE : TXT_DIM, bg, false);
    g.drawString(MVB_T[i], MVB_X[i] + MVB_W[i] / 2, MV_SY + 13 - oy, 2);
  }
}

// The indicators: the same chips as the Monitor tab of NUI.os (static/deck/monitor.js), with the same
// words for a state, its colour on a dot beside it (good, warning, serious, critical; grey: unknown).
// They flow over two rows, drawn in one pass per row; what doesn't fit is left out.
static const uint16_t MV_ST[5] = {0x0D64, 0xFD82, 0xF44B, 0xD9E7, TXT_DIM};
static TFT_eSPI* mcG;
static int mcX, mcRow, mcWant, mcOy;
static void monChip(const char* k, const char* v, int8_t st = -1, const char* w = "") {
  TFT_eSPI& g = *mcG;
  int kw = *k ? g.textWidth(k, 2) + 4 : 0, vw = *v ? g.textWidth(v, 2) + 4 : 0;
  int wd = 12 + kw + vw + (st >= 0 ? 12 + g.textWidth(w, 2) : 0);
  if (mcX + wd > SCR_W - 4) { mcRow++; mcX = 4; }
  if (mcRow == mcWant) {
    int y = MV_TY + mcRow * MV_BH + 2 - mcOy, cy = y + 10, tx = mcX + 8;
    g.fillRoundRect(mcX, y, wd, 20, 10, 0x18E3);
    g.setTextColor(TXT_DIM, 0x18E3, false); g.drawString(k, tx, cy, 2); tx += kw;
    g.setTextColor(TFT_WHITE, 0x18E3, false); g.drawString(v, tx, cy, 2); tx += vw;
    if (st >= 0) { g.fillCircle(tx + 3, cy, 4, MV_ST[st]); g.drawString(w, tx + 11, cy, 2); }
  }
  mcX += wd + 4;
}
static void monDur(char* b, int32_t t) {          // 2 d 5 h, 3 h 12 min, 14 min, 40 s (like the tab)
  int32_t d = t / 86400, h = t % 86400 / 3600, m = t % 3600 / 60;
  if (t < 0) strcpy(b, "-");
  else if (d) sprintf(b, "%ld d %ld h", (long)d, (long)h);
  else if (h) sprintf(b, "%ld h %ld min", (long)h, (long)m);
  else if (m) sprintf(b, "%ld min", (long)m);
  else sprintf(b, "%ld s", (long)t);
}

void monChips(TFT_eSPI& g, int oy, int row) {
  mcG = &g; mcX = 4; mcRow = 0; mcWant = row; mcOy = oy;
  g.setTextDatum(ML_DATUM);
  char b[24];
  if (monSrc == 0) {
    if (!mon.ok) {
      g.setTextColor(TXT_DIM, TFT_BLACK, false);
      if (!row) g.drawString("asking NUI.os...", 6, MV_TY + 12 - oy, 2);
      return;
    }
    monChip(mon.nm, mon.os);
    monDur(b, mon.pu); monChip("Up", b);
    if (mon.b >= 0) {
      int8_t st = mon.bc ? 0 : mon.b > 30 ? 0 : mon.b > 15 ? 1 : 3;
      sprintf(b, "%d %%", mon.b);
      monChip("Battery", b, st, mon.bc ? "Plugged in" : mon.b > 30 ? "OK" : mon.b > 15 ? "Low" : "Very low");
    }
    if (mon.pr) { sprintf(b, "%u", mon.pr); monChip("Processes", b); }
  } else {
    static const char* WW[4] = {"Strong", "Fair", "Weak", "Very weak"};
    bool on = lockHttp == 200;
    monChip("Deck", "", on ? 0 : 3, on ? "Online" : "Offline");
    int r = WiFi.RSSI(), st = r >= -60 ? 0 : r >= -70 ? 1 : r >= -80 ? 2 : 3;
    sprintf(b, "%d dBm", r); monChip("WiFi", b, st, WW[st]);
    monChip("Bluetooth", ble.isConnected() ? "connected" : "not connected");
    sprintf(b, "%d C", (int)temperatureRead()); monChip("Chip", b);
    monDur(b, millis() / 1000); monChip("Deck up", b);
    monChip("Firmware", FW_VERSION);
  }
}

// NUI.os's four charts (static/deck/monitor.js specs()), two a source: their series, names, axis and unit
struct MonSpec { const char* title; int8_t k[2]; const char* n[2]; int16_t lo, hi; uint8_t unit; };   // hi 0: from the data
static const MonSpec MV_SPEC[4] = {
  {"CPU and memory", {0, 1}, {"CPU", "Memory"}, 0, 100, 0}, {"Network", {2, 3}, {"Download", "Upload"}, 0, 0, 1},
  {"Memory in use", {4, -1}, {"In use", ""}, 0, 100, 0},     {"WiFi signal", {5, -1}, {"Signal", ""}, -100, -20, 2}};
static const char* const MV_UNIT[3] = {" %", " KB/s", " dBm"};

// One chart like the tab's: its title and legend, an axis with its scale, the times under it, each line
// broken where nothing came for more than 45 s, and its last value written at its end.
void monChart(TFT_eSPI& g, int oy) {
  const MonSpec& c = MV_SPEC[monSrc * 2 + monPick];
  const int ns = c.k[1] < 0 ? 1 : 2, PT = MV_CY + 18 - oy, PB = SCR_H - 17 - oy, PL = 30, TY = MV_CY + 6 - oy;
  const uint16_t col[2] = {mvBlue(), mvOrange()};
  g.setTextColor(TFT_WHITE, TFT_BLACK, false);
  g.setTextDatum(ML_DATUM);
  g.drawString(c.title, 4, TY, 1);
  for (int i = 0; i < 2; i++) g.fillCircle(SCR_W - 15 + i * 7, TY, 2, i == monPick ? TFT_WHITE : (uint16_t)0x4208);   // 1 of 2
  // the last values (named at the lines' ends), the highest one, the legend right of the title like the tab's
  int last[2] = {-1, -1}, top = 0, endW = 0, rx = SCR_W - 26;
  char end[2][24];
  for (int s = ns - 1; s >= 0; s--) {
    const int16_t* a = mon.s[c.k[s]];
    for (int i = 0; i < 60; i++) if (a[i] != -1) { last[s] = i; top = max<int>(top, a[i]); }
    if (ns > 1) {
      rx -= g.textWidth(c.n[s], 1);
      g.drawString(c.n[s], rx, TY, 1);
      g.drawWideLine(rx - 16, TY, rx - 4, TY, 2, col[s], TFT_BLACK);
      rx -= 30;
    }
    if (last[s] < 0) continue;
    int v = a[last[s]];
    if (c.unit == 1 && v >= 1024) snprintf(end[s], 24, "%s%s%d.%d MB/s", ns > 1 ? c.n[s] : "", ns > 1 ? " " : "", v / 1024, v % 1024 * 10 / 1024);
    else snprintf(end[s], 24, "%s%s%d%s", ns > 1 ? c.n[s] : "", ns > 1 ? " " : "", v, MV_UNIT[c.unit]);
    endW = max<int>(endW, g.textWidth(end[s], 1));
  }
  if (last[0] < 0 && last[1] < 0) {
    g.setTextDatum(MC_DATUM);
    g.setTextColor(TXT_DIM, TFT_BLACK, false);
    if (mon.ok || monHttp == 200) g.drawString(monSrc ? "No numbers from the deck yet" : "Collecting this PC...", SCR_W / 2, (PT + PB) / 2, 2);
    return;
  }
  int lo = c.lo, hi = c.hi;
  if (!hi) {                                     // KB/s: a round top over the highest, never under 4 (niceMax)
    int x = max(top * 11, 40), p = 1;            // tenths
    while (p * 100 <= x) p *= 10;
    static const uint8_t NICE[] = {10, 12, 16, 20, 24, 30, 40, 50, 60, 80, 100};
    for (uint8_t m : NICE) if (m * p >= x) { hi = m * p / 10; break; }
  }
  const int PR = SCR_W - 22 - endW, pw = PR - PL, ph = PB - PT, span = hi - lo;
  g.setTextDatum(MR_DATUM);
  g.setTextColor(TXT_DIM, TFT_BLACK, false);
  for (int k = 0; k <= 2; k++) {
    int y = PB - ph * k / 2;
    g.drawFastHLine(PL, y, pw, k ? (uint16_t)0x2104 : (uint16_t)0x39C7);
    g.drawNumber(lo + span * k / 2, PL - 4, y, 1);
  }
  // the times under the axis: whole minutes, far enough apart to never touch
  const int win = MV_WIN_S[monWin];
  struct tm now;
  if (localTime(now)) {
    int st = 1800;
    for (int x : {60, 120, 300, 600, 900, 1800}) if (win / x <= 5 && pw * x / win >= 40) { st = x; break; }
    long t1 = now.tm_hour * 3600L + now.tm_min * 60 + now.tm_sec + 86400, t0 = t1 - win;
    g.setTextDatum(MC_DATUM);
    for (long t = t0 / st * st + st; t <= t1; t += st) {
      int x = PL + pw * (t - t0) / win;
      if (x < PL + 14 || x > PR - 14) continue;
      char hm[6];
      snprintf(hm, 6, "%02ld:%02ld", t / 3600 % 24, t / 60 % 60);
      g.drawFastVLine(x, PB + 1, 3, 0x39C7);
      g.drawString(hm, x, PB + 10, 1);
    }
  }
  const int gap = 45 / (win / 60);               // empty slices a line may cross: 45 s at most
  int ey[2] = {-999, -999};
  for (int s = 0; s < ns; s++) {
    const int16_t* a = mon.s[c.k[s]];
    int prev = -1, py = 0;
    for (int i = 0; i < 60; i++) {
      if (a[i] == -1) continue;
      int y = PB - ph * (constrain(a[i], lo, hi) - lo) / span, x = PL + pw * (2 * i + 1) / 120;
      if (prev >= 0 && i - prev - 1 <= gap) g.drawWideLine(PL + pw * (2 * prev + 1) / 120, py, x, y, 2, col[s], TFT_BLACK);
      prev = i, py = ey[s] = y;
    }
  }
  if (ns > 1 && last[0] >= 0 && last[1] >= 0 && abs(ey[0] - ey[1]) < 11) {   // end labels never overlap
    int u = ey[0] < ey[1] ? 0 : 1;
    ey[1 - u] = ey[u] + 11;
  }
  g.setTextDatum(ML_DATUM);
  g.setTextColor(TFT_WHITE, TFT_BLACK, false);
  for (int s = 0; s < ns; s++) {
    if (last[s] < 0) continue;
    g.drawWideLine(PR + 4, ey[s], PR + 10, ey[s], 2, col[s], TFT_BLACK);
    g.drawString(end[s], PR + 14, ey[s], 1);
  }
}

void monBody() {
  if (!claudeMode || !monView) return;
  monGauges();
  TFT_eSprite b(&tft);
  b.setColorDepth(16);
  bool ok = b.createSprite(SCR_W, MV_BH) != nullptr;
  for (int y = MV_SY; y < SCR_H; y = y == MV_SY ? MV_TY : y + MV_BH) {
    TFT_eSPI& g = ok ? (TFT_eSPI&)b : (TFT_eSPI&)tft;
    int oy = ok ? y : 0;
    if (ok) b.fillSprite(TFT_BLACK);
    else { tft.fillRect(0, y, SCR_W, min(MV_BH, SCR_H - y), TFT_BLACK); tft.setViewport(0, y, SCR_W, min(MV_BH, SCR_H - y), false); }
    if (y == MV_SY) monSel(g, oy); else if (y < MV_CY) monChips(g, oy, (y - MV_TY) / MV_BH); else monChart(g, oy);
    if (y >= MV_CY && !mon.ok && monHttp != 0 && monHttp != 200) {
      g.setTextDatum(MC_DATUM);
      g.setTextColor(TXT_DIM, TFT_BLACK, false);
      g.drawString("NUI.os not reachable", SCR_W / 2, MV_CY + 36 - oy, 2);
    }
    if (ok) b.pushSprite(0, y); else tft.resetViewport();
  }
  if (ok) b.deleteSprite();
}

void monTouch(int x, int y) {                     // a source or a time button, the chart: the other one; elsewhere: refresh now
  if (y >= MV_CY) { monPick ^= 1; monBody(); return; }
  if (y >= MV_SY && y < MV_GY + 4)
    for (int i = 0; i < 5; i++)
      if (x >= MVB_X[i] - 3 && x < MVB_X[i] + MVB_W[i] + 3) {
        if (i < 2) monSrc = i;
        else if (monWin != i - 2) { monWin = i - 2; monLast = 0; }
        monBody();
        return;
      }
  monLast = 0;
}

void drawMonView() {
  pageOnScreen = false;
  tft.fillRect(0, 0, SCR_W, CV_HDR, BAR_BG);
  int cx = 12, cy = CV_HDR / 2;
  for (int d = 0; d < 2; d++) {
    tft.drawLine(cx + 5 + d, cy - 6, cx - 1 + d, cy, TFT_WHITE);
    tft.drawLine(cx - 1 + d, cy, cx + 5 + d, cy + 6, TFT_WHITE);
  }
  drawLogo(24, (CV_HDR - LOGO_S) / 2, LOGO_S, BAR_BG);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, BAR_BG, false);
  tft.drawString("NDeck", 24 + LOGO_S + 6, cy, 2);
  tft.drawSmoothArc(SCR_W - 16, cy + 2, 7, 5, 50, 310, mvBlue(), BAR_BG, true);   // right: like the audio player
  tft.setTextDatum(MR_DATUM);
  tft.drawString("Monitor", SCR_W - 30, cy, 2);
  monBody();
}

void enterMonitor() {
  if (lockMode || locked) return;
  monLast = 0;
  tft.fillRect(0, CV_HDR, SCR_W, SCR_H - CV_HDR, TFT_BLACK);
  openClaude(true);                               // the same view and ways out, showing the Monitor
}

void monTick() {
  if (!claudeMode || !monView) return;
  static int shownHttp = 0;
  if (monReady && !monBusy) { mon = monNew; monReady = false; monBody(); }
  else if (monHttp != shownHttp) monBody();
  shownHttp = monHttp;
  if (!pcUrl.length() || wifiLevel <= 0 || monBusy || lockBusy || weatherBusy || stocksBusy || trackBusy || claudeBusy || netHold()) return;
  if (monLast && millis() - monLast < (monHttp == 200 ? 3000UL : 6000UL)) return;
  monUrl = pcUrl + "/api/board/monitor/?w=" + String(MV_WIN_S[monWin])
         + "&hp=" + String((unsigned)heap_caps_get_free_size(MALLOC_CAP_8BIT)) + "&hs=" + String((unsigned)heap_caps_get_total_size(MALLOC_CAP_8BIT))
         + "&rs=" + String(WiFi.RSSI()) + "&up=" + String(millis() / 1000) + "&tc=" + String((int)(temperatureRead() * 10))
         + "&bt=" + String(ble.isConnected() ? 1 : 0) + "&fs=" + String(flashPct());
  monLast = millis();
  monBusy = true;
  if (xTaskCreate(monTask, "mon", 6144, nullptr, 1, nullptr) != pdPASS) monBusy = false;
}

// ---------------- Markets view: one of the clock screen's stocks, and paper trades ----------------
// A tap on a stock card of the clock screen (or a "Markets" key) opens it. The manager answers
//   GET  <pcUrl>/api/board/markets/?s=NVDA&tf=H1   -> {s, n, p, c, cu, d, b: [[o,h,l,c] x 48], q, e, pl, eq, fr}
//   POST <pcUrl>/api/board/markets/order/?s=NVDA&side=1&q=10    POST .../close/?s=NVDA
// for the admin logged in on the deck (deck/trading_views.py), with the deck's X-Api-Key. The account
// is the one the web panel's Markets tab shows. BUY, SELL and CLOSE ask for a second tap within 3 s.
static const int MK_HDR = 28, MK_IY = 30, MK_CX = 4, MK_CY = 62, MK_CW = 262, MK_CH = 102, MK_PY = 168, MK_BY = 196, MK_BH = 40;
static const int MKB_X[6] = {4, 72, 104, 154, 186, 254}, MKB_W[6] = {64, 28, 46, 28, 64, 62};   // SELL - qty + BUY CLOSE
static const char* MKT_TFS[] = {"M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN"};   // the web panel's timeframes
static const int MKT_NTF = sizeof(MKT_TFS) / sizeof(MKT_TFS[0]);
bool mktTfPick = false;                // the row of timeframes is open over the chart (tap the H1 chip)
void drawMktTfPick();
static const float MKT_QTYS[] = {1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 5000, 10000};
static const int MKT_NQ = sizeof(MKT_QTYS) / sizeof(MKT_QTYS[0]);
static const int MKT_BARS = 48;
bool mktWatch = false;                 // Watch: only the chart, full height, no position and no order buttons
int mkCH() { return mktWatch ? SCR_H - MK_CY - 6 : MK_CH; }   // the chart's height in this mode
static const int MKW_X = 206, MKW_W = 40;                     // the WATCH / TRADE chip
struct MktData {
  bool ok = false;
  char s[11] = "", n[25] = "", cu[5] = "", err[72] = "";
  float p = 0, c = 0, q = 0, e = 0, pl = 0, eq = 0, fr = 0;
  bool hasC = false;
  uint8_t d = 2, nb = 0;
  float b[MKT_BARS][4];
};
bool mktMode = false;
int8_t mktSel = 0;
uint8_t mktTf = 4, mktQi = 3;          // H1, 10
bool mktLine = false;
MktData mkt, mktNew;
volatile bool mktBusy = false, mktReady = false, mktOrdBusy = false, mktOrdDone = false;
volatile int mktHttp = 0, mktOrdHttp = 0;
uint32_t mktLast = 0, mktArmAt = 0, mktMsgUntil = 0;
bool mktDue = false;
int8_t mktArm = 0;                                       // 1 buy, -1 sell, 2 close: waits for the second tap
String mktUrl, mktOrdUrl;
char mktOrdMsg[72] = "", mktMsg[72] = "";
uint16_t mktMsgCol = TFT_WHITE;

String urlEnc(const char* s) {
  String o;
  for (; *s; s++) {
    char ch = *s;
    if (isalnum((unsigned char)ch) || ch == '-' || ch == '_' || ch == '.' || ch == '~') o += ch;
    else { char h[4]; snprintf(h, sizeof(h), "%%%02X", (unsigned char)ch); o += h; }
  }
  return o;
}
static uint16_t mkUp() { return tft.color565(38, 166, 154); }
static uint16_t mkDown() { return tft.color565(239, 83, 80); }
static uint16_t mkBlue() { return tft.color565(78, 161, 255); }
static uint16_t mkOrange() { return tft.color565(255, 138, 61); }

String fmtMoney(float v) {                                // 9,950.20  25.01M  1.2B (the account, in USD)
  float a = fabsf(v);
  String s = a >= 1e9f ? String(a / 1e9f, 2) + "B" : a >= 1e6f ? String(a / 1e6f, 2) + "M" : a >= 1e5f ? String(a / 1e3f, 1) + "K" : String(a, 2);
  return (v < 0 ? "-" : "") + s;
}
String fmtQty(float q) {
  q = fabsf(q);
  return q == (int32_t)q ? String((int32_t)q) : String(q, 2);
}

void mktTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "GET", mktUrl, 8000, true);
  if (code > 0) {
    JsonDocument doc;
    if (!deserializeJson(doc, c)) {
      MktData& m = mktNew;
      m.ok = code == 200;
      strlcpy(m.err, doc["e"] | "", sizeof(m.err));
      if (m.ok) {
        strlcpy(m.s, doc["s"] | "", sizeof(m.s));
        strlcpy(m.n, doc["n"] | "", sizeof(m.n));
        strlcpy(m.cu, doc["cu"] | "", sizeof(m.cu));
        m.p = doc["p"] | 0.0f;
        m.hasC = !doc["c"].isNull();
        m.c = doc["c"] | 0.0f;
        m.d = constrain((int)(doc["d"] | 2), 0, 6);
        m.q = doc["q"] | 0.0f; m.e = doc["e"] | 0.0f; m.pl = doc["pl"] | 0.0f;
        m.eq = doc["eq"] | 0.0f; m.fr = doc["fr"] | 0.0f;
        JsonArray b = doc["b"];
        m.nb = 0;
        for (JsonArray bar : b) {
          if (m.nb >= MKT_BARS) break;
          for (int k = 0; k < 4; k++) m.b[m.nb][k] = bar[k] | 0.0f;
          m.nb++;
        }
      }
      mktReady = true;
    } else code = -2;
  }
  c.stop();
  mktHttp = code;
  mktBusy = false;
  vTaskDelete(nullptr);
}

void mktOrderTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "POST", mktOrdUrl, 10000, true);
  mktOrdMsg[0] = 0;
  if (code > 0) {
    JsonDocument doc;
    if (!deserializeJson(doc, c)) strlcpy(mktOrdMsg, doc["r"] | (const char*)(doc["e"] | ""), sizeof(mktOrdMsg));
  }
  c.stop();
  if (!mktOrdMsg[0]) strlcpy(mktOrdMsg, code < 0 ? "Manager not reachable" : "The order failed", sizeof(mktOrdMsg));
  mktOrdHttp = code;
  mktOrdDone = true;
  mktOrdBusy = false;
  vTaskDelete(nullptr);
}

void paintMktHeader() {
  tft.fillRect(0, 0, SCR_W, MK_HDR, BAR_BG);
  int cx = 12, cy = MK_HDR / 2;                           // "<": back to the deck
  for (int d = 0; d < 2; d++) {
    tft.drawLine(cx + 5 + d, cy - 6, cx - 1 + d, cy, TFT_WHITE);
    tft.drawLine(cx - 1 + d, cy, cx + 5 + d, cy + 6, TFT_WHITE);
  }
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, BAR_BG, false);
  tft.drawString("Markets", 24, cy);
  tft.setTextFont(1);
  tft.setTextDatum(MC_DATUM);
  const int w = 62;
  for (int i = 0; i < stockCount && i < 3; i++) {          // the clock screen's stocks: tap one
    int x = SCR_W - 4 - (stockCount - i) * (w + 4) + 4;
    bool on = i == mktSel;
    uint16_t bg = on ? mkBlue() : CARD_BG;
    tft.fillRoundRect(x, 4, w, 20, 10, bg);
    tft.setTextColor(on ? TFT_BLACK : TFT_WHITE, bg, false);
    tft.drawString(stocks[i].sym, x + w / 2, 14);
  }
}
void drawMktHeader() { offscreen(0, 0, SCR_W, MK_HDR, paintMktHeader); }

void paintMktInfo() {
  tft.fillRect(0, MK_IY, SCR_W, MK_CY - MK_IY - 2, TFT_BLACK);
  tft.setTextDatum(TL_DATUM);
  if (mkt.ok) {
    tft.setTextFont(4);
    tft.setTextColor(TFT_WHITE, TFT_BLACK, false);
    String p = String(mkt.p, (unsigned)mkt.d);
    tft.drawString(p, 6, MK_IY + 2);
    int x = 6 + tft.textWidth(p) + 8;
    tft.setTextFont(2);
    if (mkt.hasC) {
      tft.setTextColor(mkt.c > 0 ? mkUp() : mkt.c < 0 ? mkDown() : TXT_DIM, TFT_BLACK, false);
      tft.drawString((mkt.c >= 0 ? "+" : "") + String(mkt.c, 2) + "%", x, MK_IY + 4);
    }
    tft.setTextFont(1);
    tft.setTextColor(TXT_DIM, TFT_BLACK, false);
    tft.drawString(fitText(String(mkt.n) + (mkt.cu[0] ? String("  ") + mkt.cu : String()), MKW_X - 4 - x), x, MK_IY + 20);
  }
  tft.setTextFont(1);                                       // timeframe and chart type: tap to change
  tft.setTextDatum(MC_DATUM);
  uint16_t mb = mktWatch ? CARD_BG : mkBlue();             // Watch or Trade: tap to switch
  tft.fillRoundRect(MKW_X, MK_IY + 4, MKW_W, 20, 6, mb);
  tft.setTextColor(mktWatch ? TFT_WHITE : TFT_BLACK, mb, false);
  tft.drawString(mktWatch ? "WATCH" : "TRADE", MKW_X + MKW_W / 2, MK_IY + 14);
  tft.fillRoundRect(250, MK_IY + 4, 30, 20, 6, CARD_BG);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString(MKT_TFS[mktTf], 265, MK_IY + 14);
  tft.fillRoundRect(284, MK_IY + 4, 32, 20, 6, CARD_BG);
  int bx = 292, by = MK_IY + 9;                             // a little candle or a little line
  if (mktLine) {
    tft.drawLine(bx, by + 10, bx + 5, by + 4, mkBlue()); tft.drawLine(bx + 5, by + 4, bx + 10, by + 7, mkBlue());
    tft.drawLine(bx + 10, by + 7, bx + 16, by, mkBlue());
  } else {
    tft.drawFastVLine(bx + 3, by, 11, mkUp()); tft.fillRect(bx + 1, by + 3, 5, 6, mkUp());
    tft.drawFastVLine(bx + 12, by, 11, mkDown()); tft.fillRect(bx + 10, by + 2, 5, 6, mkDown());
  }
}
void drawMktInfo() { offscreen(0, MK_IY, SCR_W, MK_CY - MK_IY - 2, paintMktInfo); }

void paintMktChart() {
  const int MK_CH = mkCH();
  tft.fillRect(0, MK_CY - 2, SCR_W, MK_CH + 4, TFT_BLACK);
  tft.setTextDatum(MC_DATUM);
  if (!mkt.ok || !mkt.nb) {
    tft.setTextFont(2);
    tft.setTextColor(mkt.err[0] ? mkDown() : TXT_DIM, TFT_BLACK, false);
    const char* m = !stockCount ? "Choose stocks in the Clock screen tab" : mkt.err[0] ? mkt.err
                    : mktHttp < 0 ? "Manager not reachable" : "Loading...";
    tft.drawString(m, SCR_W / 2, MK_CY + MK_CH / 2);
    if (mktTfPick) drawMktTfPick();
    return;
  }
  float hi = -1e30f, lo = 1e30f;
  for (int i = 0; i < mkt.nb; i++) { hi = max(hi, mkt.b[i][1]); lo = min(lo, mkt.b[i][2]); }
  if (!mktWatch && mkt.q != 0 && mkt.e > 0) { hi = max(hi, mkt.e); lo = min(lo, mkt.e); }
  float pad = (hi - lo) * 0.06f;
  if (pad <= 0) pad = fabsf(hi) * 0.01f + 0.0001f;
  hi += pad; lo -= pad;
  auto Y = [&](float v) { return MK_CY + (int)((hi - v) / (hi - lo) * (MK_CH - 1) + 0.5f); };
  for (int g = 1; g < 4; g++) {                             // a faint grid
    int gy = MK_CY + g * MK_CH / 4;
    for (int x = MK_CX; x < MK_CX + MK_CW; x += 4) tft.drawPixel(x, gy, 0x18E3);
  }
  float step = (float)MK_CW / MKT_BARS;
  int bw = max(1, (int)(step * 0.6f));
  int x0 = MK_CX + (int)((MKT_BARS - mkt.nb) * step);       // fewer bars: they end at the right
  if (mktLine) {
    int px = -1, py = 0;
    for (int i = 0; i < mkt.nb; i++) {
      int x = x0 + (int)(i * step + step / 2), y = Y(mkt.b[i][3]);
      if (px >= 0) tft.drawWideLine(px, py, x, y, 2, mkBlue(), TFT_BLACK);
      px = x; py = y;
    }
  } else {
    for (int i = 0; i < mkt.nb; i++) {
      float o = mkt.b[i][0], h = mkt.b[i][1], l = mkt.b[i][2], c = mkt.b[i][3];
      uint16_t col = c >= o ? mkUp() : mkDown();
      int x = x0 + (int)(i * step), cx = x + (int)(step / 2);
      tft.drawFastVLine(cx, Y(h), max(1, Y(l) - Y(h) + 1), col);
      int yt = Y(max(o, c)), yb = Y(min(o, c));
      tft.fillRect(cx - bw / 2, yt, bw, max(1, yb - yt + 1), col);
    }
  }
  tft.setTextFont(1);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TXT_DIM, TFT_BLACK, false);
  tft.drawString(String(hi - pad, (unsigned)mkt.d), MK_CX + MK_CW + 4, MK_CY + 4);
  tft.drawString(String(lo + pad, (unsigned)mkt.d), MK_CX + MK_CW + 4, MK_CY + MK_CH - 4);
  if (!mktWatch && mkt.q != 0 && mkt.e > 0) {               // the position's entry: a dashed line and IN
    int ey = Y(mkt.e);
    uint16_t col = mkt.q > 0 ? mkBlue() : mkOrange();
    for (int x = MK_CX; x < MK_CX + MK_CW; x += 6) tft.drawFastHLine(x, ey, 3, col);
    tft.fillRoundRect(MK_CX, ey - 6, 18, 12, 3, col);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_BLACK, col, false);
    tft.drawString("IN", MK_CX + 9, ey);
  }
  int ly = Y(mkt.p);                                        // the price now: a line and its label
  uint16_t pc = mkt.nb && mkt.p >= mkt.b[mkt.nb - 1][0] ? mkUp() : mkDown();
  for (int x = MK_CX; x < MK_CX + MK_CW; x += 3) tft.drawPixel(x, ly, pc);
  String ps = String(mkt.p, (unsigned)mkt.d);
  int pw = tft.textWidth(ps) + 6;
  tft.fillRoundRect(MK_CX + MK_CW + 1, ly - 6, min(pw, SCR_W - MK_CX - MK_CW - 2), 12, 3, pc);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, pc, false);
  tft.drawString(ps, MK_CX + MK_CW + 4, ly);
  if (mktTfPick) drawMktTfPick();
}
void drawMktChart() { offscreen(0, MK_CY - 2, SCR_W, mkCH() + 4, paintMktChart); }

static const int MKTP_Y = MK_CY, MKTP_H = 26, MKTP_W = 34, MKTP_STEP = 35;
void drawMktTfPick() {                   // M1 .. MN: tap one (the chosen one is blue)
  tft.fillRect(0, MKTP_Y - 2, SCR_W, MKTP_H + 4, TFT_BLACK);
  tft.setTextFont(1);
  tft.setTextDatum(MC_DATUM);
  for (int i = 0; i < MKT_NTF; i++) {
    int x = 2 + i * MKTP_STEP;
    uint16_t bg = i == mktTf ? mkBlue() : CARD_BG;
    tft.fillRoundRect(x, MKTP_Y, MKTP_W, MKTP_H, 6, bg);
    tft.setTextColor(i == mktTf ? TFT_BLACK : TFT_WHITE, bg, false);
    tft.drawString(MKT_TFS[i], x + MKTP_W / 2, MKTP_Y + MKTP_H / 2 + 1);
  }
}

void paintMktPos() {                                       // IN / OUT, or the answer to an order
  tft.fillRect(0, MK_PY, SCR_W, MK_BY - MK_PY - 2, TFT_BLACK);
  tft.setTextDatum(ML_DATUM);
  int cy = MK_PY + 12;
  if (mktMsgUntil) {
    tft.setTextFont(2);
    tft.setTextColor(mktMsgCol, TFT_BLACK, false);
    tft.drawString(mktMsg, 6, cy);
    return;
  }
  if (!mkt.ok) return;
  bool in = mkt.q != 0;
  uint16_t col = !in ? 0x6B4D : mkt.q > 0 ? mkBlue() : mkOrange();
  tft.fillRoundRect(4, cy - 9, 34, 18, 9, col);
  tft.setTextFont(1);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(in ? TFT_BLACK : TFT_WHITE, col, false);
  tft.drawString(in ? "IN" : "OUT", 21, cy);
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, TFT_BLACK, false);
  if (in) {
    tft.drawString(String(mkt.q > 0 ? "Long " : "Short ") + fmtQty(mkt.q) + " @ " + String(mkt.e, (unsigned)mkt.d), 44, cy);
    tft.setTextDatum(MR_DATUM);
    tft.setTextColor(mkt.pl > 0 ? mkUp() : mkt.pl < 0 ? mkDown() : TXT_DIM, TFT_BLACK, false);
    tft.drawString((mkt.pl > 0 ? "+" : "") + fmtMoney(mkt.pl) + " USD", SCR_W - 6, cy);
  } else {
    tft.setTextColor(TXT_DIM, TFT_BLACK, false);
    tft.drawString("No position", 44, cy);
    tft.setTextDatum(MR_DATUM);
    tft.setTextColor(TFT_WHITE, TFT_BLACK, false);
    tft.drawString("Equity " + fmtMoney(mkt.eq), SCR_W - 6, cy);
  }
}
void drawMktPos() { if (!mktWatch) offscreen(0, MK_PY, SCR_W, MK_BY - MK_PY - 2, paintMktPos); }

void paintMktButton(int i) {
  int x = MKB_X[i], w = MKB_W[i], y = MK_BY, h = MK_BH;
  bool armed = (i == 0 && mktArm == -1) || (i == 4 && mktArm == 1) || (i == 5 && mktArm == 2);
  bool canClose = mkt.ok && mkt.q != 0;
  uint16_t bg = i == 0 ? tft.color565(150, 40, 38) : i == 4 ? tft.color565(22, 120, 110) : CARD_BG;
  if (armed) bg = i == 0 ? mkDown() : i == 4 ? mkUp() : mkOrange();
  tft.fillRect(x, y, w, h, TFT_BLACK);
  tft.fillRoundRect(x, y, w, h, 8, bg);
  if (armed) tft.drawRoundRect(x, y, w, h, 8, TFT_WHITE);
  tft.setTextDatum(MC_DATUM);
  uint16_t fg = i == 5 && !canClose ? 0x6B4D : TFT_WHITE;
  tft.setTextColor(fg, bg, false);
  if (i == 1 || i == 3) {                                   // - and +
    tft.fillRect(x + w / 2 - 6, y + h / 2 - 1, 12, 3, TFT_WHITE);
    if (i == 3) tft.fillRect(x + w / 2 - 1, y + h / 2 - 6, 3, 12, TFT_WHITE);
    return;
  }
  if (i == 2) {                                             // the volume
    tft.setTextFont(1);
    tft.setTextColor(TXT_DIM, bg, false);
    tft.drawString("VOL", x + w / 2, y + 10);
    tft.setTextFont(2);
    tft.setTextColor(TFT_WHITE, bg, false);
    tft.drawString(fmtQty(MKT_QTYS[mktQi]), x + w / 2, y + 26);
    return;
  }
  tft.setTextFont(2);
  const char* t = i == 0 ? "SELL" : i == 4 ? "BUY" : "CLOSE";
  tft.drawString(armed ? "OK?" : t, x + w / 2, y + h / 2 + 1);
}

void drawMktButton(int i) { if (!mktWatch) offscreen(MKB_X[i], MK_BY, MKB_W[i], MK_BH, [=] { paintMktButton(i); }); }
void drawMktButtons() { for (int i = 0; i < 6; i++) drawMktButton(i); }

void setMktWatch(bool on) {             // Watch: the chart alone; Trade: position and order buttons
  mktWatch = on;
  mktArm = 0;
  prefs.putBool("mktWatch", on);
  tft.fillRect(0, MK_CY - 2, SCR_W, SCR_H - MK_CY + 2, TFT_BLACK);
  drawMktView();
}

void drawMktView() {
  if (!mktMode) return;
  pageOnScreen = false;
  drawMktHeader();
  drawMktInfo();
  drawMktChart();
  drawMktPos();
  drawMktButtons();
}

void mktSay(const char* m, uint16_t col, uint32_t ms = 4000) {
  strlcpy(mktMsg, m, sizeof(mktMsg));
  mktMsgCol = col;
  mktMsgUntil = millis() + ms;
  drawMktPos();
}

void enterMarkets(int idx) {
  if (lockMode || locked) return;
  mktMode = true;
  playerMode = idleMode = netMode = aboutMode = inSettings = claudeMode = false;
  toastUntil = 0;
  dimmed = false;
  setBacklight(fullBacklight());
  if (idx >= 0 && idx < stockCount && idx != mktSel) { mktSel = idx; mkt.ok = false; mkt.err[0] = 0; }
  if (mktSel >= stockCount) mktSel = 0;
  mktArm = 0;
  mktMsgUntil = 0;
  mktDue = true;
  lastActivity = millis();
  tft.fillScreen(TFT_BLACK);
  drawMktView();
}

void exitMarkets() {
  mktMode = false;
  lastActivity = millis();
  drawPage();
}

void mktSend(int8_t what) {                               // 1 buy, -1 sell, 2 close
  if (mktOrdBusy || !pcUrl.length() || !stockCount) return;
  String s = urlEnc(stocks[mktSel].sym);
  mktOrdUrl = what == 2 ? pcUrl + "/api/board/markets/close/?s=" + s
                        : pcUrl + "/api/board/markets/order/?s=" + s + "&side=" + String((int)what) + "&q=" + fmtQty(MKT_QTYS[mktQi]);
  mktOrdBusy = true;
  mktSay(what == 2 ? "Closing..." : what > 0 ? "Buying..." : "Selling...", TXT_DIM, 15000);
  if (xTaskCreate(mktOrderTask, "mktord", 6144, nullptr, 1, nullptr) != pdPASS) {
    mktOrdBusy = false;
    mktSay("Busy: try again", mkDown());
  }
}

void mktTouch(int x, int y) {
  if (mktTfPick) {                                          // the row of timeframes takes this tap
    mktTfPick = false;
    int i = (x - 2) / MKTP_STEP;
    if (y >= MKTP_Y - 4 && y < MKTP_Y + MKTP_H + 4 && x >= 2 && i < MKT_NTF && i != mktTf) {
      mktTf = i; prefs.putUChar("mktTf", mktTf);
      mkt.nb = 0; mkt.ok = false; mktDue = true;
    }
    drawMktInfo(); drawMktChart();
    return;
  }
  if (y < MK_HDR) {
    if (x < 70) { exitMarkets(); return; }
    const int w = 62;
    for (int i = 0; i < stockCount && i < 3; i++) {
      int cx = SCR_W - 4 - (stockCount - i) * (w + 4) + 4;
      if (x >= cx && x < cx + w && i != mktSel) {
        mktSel = i; mkt.ok = false; mkt.err[0] = 0; mkt.nb = 0; mktArm = 0; mktMsgUntil = 0;
        mktDue = true; drawMktView();
      }
    }
    return;
  }
  if (y < MK_CY) {                                          // the timeframe and chart type chips
    if (x >= MKW_X - 2 && x < MKW_X + MKW_W + 2) { setMktWatch(!mktWatch); }
    else if (x >= 246 && x < 282) { mktTfPick = true; drawMktTfPick(); }   // the timeframe: pick one of M1 .. MN
    else if (x >= 282) { mktLine = !mktLine; drawMktInfo(); drawMktChart(); }
    return;
  }
  if (mktWatch || y < MK_BY - 4) { mktDue = true; return; } // the chart: refresh now (Watch: no orders)
  int b = -1;
  for (int i = 0; i < 6; i++) if (x >= MKB_X[i] && x < MKB_X[i] + MKB_W[i]) b = i;
  if (b < 0) return;
  if (b == 1 || b == 2 || b == 3) {                         // the volume
    mktQi = b == 1 ? (mktQi + MKT_NQ - 1) % MKT_NQ : (mktQi + 1) % MKT_NQ;
    drawMktButton(2);
    return;
  }
  if (!mkt.ok || mktOrdBusy) return;
  int8_t what = b == 0 ? -1 : b == 4 ? 1 : 2;
  if (what == 2 && mkt.q == 0) { mktSay("No position to close", TXT_DIM, 2500); return; }
  if (mktArm == what && millis() - mktArmAt < 3000) {       // the second tap: send it
    mktArm = 0;
    drawMktButtons();
    mktSend(what);
    return;
  }
  mktArm = what;
  mktArmAt = millis();
  drawMktButtons();
  char t[72];
  if (what == 2) snprintf(t, sizeof(t), "Tap CLOSE again to exit %s", mkt.s);
  else snprintf(t, sizeof(t), "Tap %s again: %s %s %s", what > 0 ? "BUY" : "SELL", what > 0 ? "buy" : "sell",
                fmtQty(MKT_QTYS[mktQi]).c_str(), mkt.s);
  mktSay(t, mkOrange(), 3000);
}

void mktTick() {
  if (!mktMode) return;
  if (mktReady && !mktBusy) {
    bool sameSym = !strcmp(mktNew.s, stocks[mktSel].sym) || !mktNew.ok;
    if (sameSym) {
      mkt = mktNew;
      drawMktInfo(); drawMktChart(); if (!mktMsgUntil) drawMktPos(); drawMktButton(5);
    }
    mktReady = false;
  }
  if (mktOrdDone) {
    mktOrdDone = false;
    mktSay(mktOrdMsg, mktOrdHttp == 200 ? mkUp() : mkDown(), 5000);
    mktDue = true;                                          // the new position
  }
  if (mktArm && millis() - mktArmAt > 3000) { mktArm = 0; drawMktButtons(); }
  if (mktMsgUntil && (int32_t)(millis() - mktMsgUntil) > 0 && !mktOrdBusy) { mktMsgUntil = 0; drawMktPos(); }
  if (!pcUrl.length() || !stockCount || wifiLevel <= 0 || mktBusy || mktOrdBusy || claudeBusy || weatherBusy ||
      stocksBusy || trackBusy || lockBusy || netHold()) return;
  if (!mktDue && millis() - mktLast < 5000) return;
  mktUrl = pcUrl + "/api/board/markets/?s=" + urlEnc(stocks[mktSel].sym) + "&tf=" + MKT_TFS[mktTf];
  mktDue = false;
  mktLast = millis();
  mktBusy = true;
  if (xTaskCreate(mktTask, "mkt", 8192, nullptr, 1, nullptr) != pdPASS) {
    mktBusy = false;
    mktLast = millis() - 3000;
  }
}

void enterIdle() {
  if (lockMode || locked) return;
  idleAt = millis();
  saver = SV_NONE;
  idleMode = true;
  playerMode = claudeMode = mktMode = prMode = false;   // the player too: both drew over each other
  claudeDue = true;                  // fresh Claude Code numbers for the card
  inSettings = false;
  netMode = aboutMode = false;
  toastUntil = 0;
  dimmed = false;
  setBacklight(fullBacklight());
  drawIdle();
}

void exitIdle() {
  idleMode = false;
  saver = SV_NONE;
  lastActivity = millis();
  drawPage();
}

// ---------------- Prompt view: write a prompt for the local AI on the PC, read (and hear) its answer ----------------
// Opened by a "Prompt" key. The manager (deck/llm.py) asks a small model in Ollama on the PC:
//   GET  <pcUrl>/api/board/prompt/          -> {id, st: idle|run|done|error|stop, q, a, e, m, n: the turn,
//                                               hs: 0 idle 1 listening 2 heard 3 failed 4 getting the model,
//                                               h: heard text, hv: its version, hm: a message,
//                                               au: a new answer to play here (its version), ax: stop playing, sp}
//   POST <pcUrl>/api/board/prompt/?t=<text>  send (&n=1 after NEW: a new conversation; else it goes on, with memory)
//   POST .../listen/  the PC's microphone (the deck has none)
//   POST .../speak/  read the answer aloud        POST .../stop/
//   POST .../confirm/ or .../cancel/  st "ask": a change waits (SPEAK / STOP read CONFIRM / CANCEL)
//   GET  .../audio/  the answer as 8 kHz 8-bit sound, played on the SPEAK connector (GPIO26, the built-in DAC)
//  +--------------------------------------+
//  | <  Prompt #2           (qwen2.5:1.5b)|  header: the turn, the model on an orange badge (or the status)
//  | [ the text being written...        ] |  text box (the last two lines)
//  | q  w  e  r  t  y  u  i  o  p         |  keyboard: letters, ?123, accents
//  |  a  s  d  f  g  h  j  k  l           |
//  | ^  z  x  c  v  b  n  m  <x           |
//  | ?123 ae mic [ space ] .  ,  SEND     |
//  +--------------------------------------+
// The answer: the prompt on top, the answer with up / down, then EDIT, NEW, SPEAK, STOP.
#include <soc/rtc_io_reg.h>
bool prMode = false;
uint8_t prView = 0;                                     // 0 the keyboard, 1 the answer
uint8_t prLayer = 0;                                    // 0 letters, 1 numbers and symbols, 2 accents
bool prShift = true;                                    // one capital (on at the start of the text)
String prText;                                          // what is being written
static const int PR_MAX = 300;                          // bytes of a prompt (the URL carries it)
static const int PR_HDR = 26, PR_TY = 28, PR_TH = 48, KB_Y = 80, KB_H = 40;
static const int PRA_Y = 48, PRA_LH = 19, PRA_N = 8, PRA_W = 274, PRB_Y = 204;
struct PrData {
  bool ok = false;
  int32_t id = 0;
  char st[6] = "idle";
  String q, a, h, hm, e, m;
  uint8_t hs = 0, n = 0;
  uint32_t hv = 0, au = 0, ax = 0;
  bool sp = false;
};
PrData pr, prNew;
volatile bool prBusy = false, prReady = false;
volatile int prHttp = 0;
String prUrl, prMethod;
uint8_t prCmd = 0;                                      // waiting to be sent: 1 send, 2 listen, 3 speak, 4 stop
bool prNewChat = false;                                 // NEW: the next prompt starts a new conversation
bool prPass = false;                                    // the keyboard types a WiFi password (Choose WiFi)
String prPassSsid, prKeep;                              // ...for this network; the prompt being written meanwhile
String prCmdText;
uint32_t prLast = 0;
bool prDue = false, prFirst = true, prListening = false;
uint32_t prHvTaken = 0, prAuSeen = 0, prAxSeen = 0;
char prNote[64] = "";                                   // a line under the text box (Nothing heard...)
uint32_t prNoteUntil = 0;
int8_t prKeyLit = -1, prKeyRow = -1;                    // the key drawn pressed, and when it lets go
uint32_t prKeyAt = 0;
uint16_t prLs[160], prLe[160];                          // the answer's lines (byte offsets)
int prNL = 0, prTopLine = 0;
bool prFollow = true;                                   // the answer scrolls with what comes in
volatile bool prAudioOn = false, prAudioStop = false;
String prAudioUrl;

static const char* const KB[3][3][10] = {
  {{"q","w","e","r","t","y","u","i","o","p"}, {"a","s","d","f","g","h","j","k","l"}, {"z","x","c","v","b","n","m"}},
  {{"1","2","3","4","5","6","7","8","9","0"}, {"@","#","$","%","&","-","+","(",")"}, {"\"","'",":",";","!","?","/"}},
  {{"\xC3\xA1","\xC3\xA0","\xC3\xA2","\xC3\xA3","\xC3\xA9","\xC3\xAA","\xC3\xAD","\xC3\xB3","\xC3\xB4","\xC3\xB5"},
   {"\xC3\xBA","\xC3\xBC","\xC3\xA7","\xC3\xB1","\xC2\xBF","\xC2\xA1","\xC2\xB0","=","*"}, {"_","<",">","[","]","~","\\"}}};
static const char* const KB_UP2[2][10] = {           // the accents with Shift
  {"\xC3\x81","\xC3\x80","\xC3\x82","\xC3\x83","\xC3\x89","\xC3\x8A","\xC3\x8D","\xC3\x93","\xC3\x94","\xC3\x95"},
  {"\xC3\x9A","\xC3\x9C","\xC3\x87","\xC3\x91","\xC2\xBF","\xC2\xA1","\xC2\xB0","=","*"}};
static const int KB_N[3] = {10, 9, 7};
static const int KB4_X[7] = {0, 44, 80, 120, 216, 244, 272}, KB4_W[7] = {44, 36, 40, 96, 28, 28, 48};
static const uint16_t KEY_COL = 0x3186, KEY_FN = 0x2104, KEY_LIT = 0x6B4D;
static uint16_t prGreen() { return tft.color565(38, 166, 91); }
static uint16_t prRed() { return tft.color565(229, 72, 77); }
static uint16_t prAmber() { return tft.color565(245, 185, 66); }
static uint16_t prOrange() { return tft.color565(232, 89, 12); }   // the model's badge

bool prWorking() { return !strcmp(pr.st, "run") || pr.hs == 1 || pr.hs == 4 || prCmd || prAudioOn; }

// ---- one request at a time: the state now, or a command (the answer is the state too) ----
void prTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, prMethod.c_str(), prUrl, 10000, true);
  if (code > 0) {
    JsonDocument doc;
    if (!deserializeJson(doc, c)) {
      PrData& d = prNew;
      d.ok = code == 200;
      d.e = (const char*)(doc["e"] | "");
      if (doc["st"].is<const char*>()) {
        d.id = doc["id"] | 0;
        strlcpy(d.st, doc["st"] | "idle", sizeof(d.st));
        d.q = (const char*)(doc["q"] | "");
        d.a = (const char*)(doc["a"] | "");
        d.m = (const char*)(doc["m"] | "");
        d.n = doc["n"] | 0;
        d.hs = doc["hs"] | 0;
        d.h = (const char*)(doc["h"] | "");
        d.hm = (const char*)(doc["hm"] | "");
        d.hv = doc["hv"] | 0;
        d.au = doc["au"] | 0;
        d.ax = doc["ax"] | 0;
        d.sp = (doc["sp"] | 0) != 0;
        d.ok = true;
      }
      prReady = true;
    } else code = -2;
  }
  c.stop();
  prHttp = code;
  prBusy = false;
  vTaskDelete(nullptr);
}

// ---- the answer on the speaker: 8 kHz 8-bit from the manager, on the DAC of GPIO26 (SPEAK) ----
// A hardware timer writes one sample every 125 us from a ring buffer that the download fills. Only
// DAC 2 (GPIO26) is used: DAC 1 is GPIO25, the touch controller's clock. (The I2S driver did the same
// for 16 KB more flash.)
static const int PR_RATE = 8000, RB_N = 4096;              // half a second of sound in RAM
static uint8_t* volatile prRb = nullptr;                   // only while it plays (RAM is short)
static volatile uint16_t prRbHead = 0, prRbTail = 0;
hw_timer_t* prTimer = nullptr;
void IRAM_ATTR prOnTimer() {
  if (!prRb || prRbTail == prRbHead) return;
  uint8_t v = prRb[prRbTail];
  prRbTail = (prRbTail + 1) & (RB_N - 1);
  SET_PERI_REG_BITS(RTC_IO_PAD_DAC2_REG, RTC_IO_PDAC2_DAC, v, RTC_IO_PDAC2_DAC_S);
}
void prAudioTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "GET", prAudioUrl, 8000, true);
  uint8_t* rb = code == 200 ? (uint8_t*)malloc(RB_N) : nullptr;
  if (rb) {
    prRbHead = prRbTail = 0;
    prRb = rb;
    dacWrite(26, 128);                                    // DAC 2 on, at the middle
    prTimer = timerBegin(1, 80, true);                    // 1 MHz
    timerAttachInterrupt(prTimer, &prOnTimer, true);
    timerAlarmWrite(prTimer, 1000000 / PR_RATE, true);
    timerAlarmEnable(prTimer);
    uint8_t in[256];
    uint32_t quietSince = millis();
    while (!prAudioStop && (c.connected() || c.available())) {
      int room = (prRbTail - prRbHead - 1) & (RB_N - 1);
      if (room < (int)sizeof(in)) { delay(10); continue; }
      int n = c.available() ? c.read(in, sizeof(in)) : 0;
      if (n <= 0) {
        if (millis() - quietSince > 3000) break;          // the manager stopped sending
        delay(2);
        continue;
      }
      quietSince = millis();
      for (int i = 0; i < n; i++) { prRb[prRbHead] = in[i]; prRbHead = (prRbHead + 1) & (RB_N - 1); }
    }
    while (!prAudioStop && prRbTail != prRbHead) delay(10);   // let the last half second play
    timerAlarmDisable(prTimer);
    timerDetachInterrupt(prTimer);
    timerEnd(prTimer);
    prTimer = nullptr;
    dacDisable(26);
    prRb = nullptr;
    free(rb);
  }
  c.stop();
  Serial.printf("prompt: audio http %d\n", code);
  prAudioOn = false;
  vTaskDelete(nullptr);
}

void prPlay() {
  if (prAudioOn || !pcUrl.length()) return;
  prAudioUrl = pcUrl + "/api/board/prompt/audio/";
  prAudioStop = false;
  prAudioOn = true;
  if (xTaskCreate(prAudioTask, "praudio", 4096, nullptr, 2, nullptr) != pdPASS) prAudioOn = false;
}

// ---- text helpers (UTF-8) ----
void utf8Pop(String& s) {                               // remove the last character
  int n = s.length();
  while (n > 0 && ((uint8_t)s[n - 1] & 0xC0) == 0x80) n--;
  s.remove(n > 0 ? n - 1 : 0);
}
String fitTail(const String& s, int w) {                // the end of s that fits in w pixels
  if (tft.textWidth(s) <= w) return s;
  int i = 0;
  while (i < (int)s.length()) {
    i++;
    while (i < (int)s.length() && ((uint8_t)s[i] & 0xC0) == 0x80) i++;
    String t = "..." + s.substring(i);
    if (tft.textWidth(t) <= w) return t;
  }
  return "";
}
String fitHead(const String& s, int w) {                // the start of s that fits in w pixels
  if (tft.textWidth(s) <= w) return s;
  String t = s;
  while (t.length() && tft.textWidth(t + "...") > w) utf8Pop(t);
  return t + "...";
}
// the lines of s at most w pixels wide (font loaded): byte offsets into s; returns how many
int wrapLines(const String& s, int w, uint16_t* ls, uint16_t* le, int maxN) {
  int n = 0, len = s.length(), i = 0;
  while (i < len && n < maxN) {
    int start = i, lastSpace = -1, j = i;
    while (j < len && s[j] != '\n') {
      int k = j + 1;
      while (k < len && ((uint8_t)s[k] & 0xC0) == 0x80) k++;
      if (tft.textWidth(s.substring(start, k)) > w) break;
      if (s[j] == ' ') lastSpace = j;
      j = k;
    }
    int end = j;
    if (j < len && s[j] != '\n' && lastSpace > start) end = lastSpace;
    if (end == start && j < len && s[j] != '\n') end = j > start ? j : j + 1;   // one long word
    ls[n] = start; le[n] = end; n++;
    i = end;
    if (i < len && (s[i] == ' ' || s[i] == '\n')) i++;
  }
  return n;
}

// ---- drawing ----
void paintPrHeader() {
  tft.fillRect(0, 0, SCR_W, PR_HDR, BAR_BG);
  int cx = 12, cy = PR_HDR / 2;
  for (int d = 0; d < 2; d++) {
    tft.drawLine(cx + 5 + d, cy - 6, cx - 1 + d, cy, TFT_WHITE);
    tft.drawLine(cx - 1 + d, cy, cx + 5 + d, cy + 6, TFT_WHITE);
  }
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, BAR_BG, false);
  if (prPass) {
    tft.drawString("WiFi password", 28, cy);
    tft.setTextDatum(MR_DATUM);
    tft.setTextColor(TXT_DIM, BAR_BG, false);
    tft.drawString(fitHead(prPassSsid, 150), SCR_W - 8, cy);
    return;
  }
  tft.drawString(pr.n > 1 ? "Prompt #" + String(pr.n) : String("Prompt"), 28, cy);
  const char* what = nullptr;
  uint16_t col = TXT_DIM;
  if (pr.hs == 1) { what = "Listening..."; col = prRed(); }
  else if (pr.hs == 4) { what = "Getting the speech model..."; col = prAmber(); }
  else if (prCmd == 1 || !strcmp(pr.st, "run")) { what = "Thinking..."; col = prAmber(); }
  else if (prAudioOn || pr.sp) { what = "Speaking..."; col = prGreen(); }
  else if (prHttp < 0 && !prFirst) { what = "Manager not reachable"; col = prRed(); }
  tft.setTextDatum(MR_DATUM);
  if (what) { tft.setTextColor(col, BAR_BG, false); tft.drawString(what, SCR_W - 8, cy); }
  else if (pr.m.length()) {                               // the model on an orange badge
    String m = fitHead(pr.m, 150);
    int bw = tft.textWidth(m) + 16, bx = SCR_W - 6 - bw;
    tft.fillRoundRect(bx, cy - 9, bw, 19, 9, prOrange());
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_WHITE, prOrange(), false);
    tft.drawString(m, bx + bw / 2, cy + 1);
  }
}
void drawPrHeader() { offscreen(0, 0, SCR_W, PR_HDR, paintPrHeader); }

void paintPrText() {
  tft.fillRect(0, PR_TY - 2, SCR_W, PR_TH + 4, TFT_BLACK);
  tft.fillRoundRect(4, PR_TY, SCR_W - 8, PR_TH, 8, CARD_BG);
  tft.setTextFont(2);
  tft.setTextDatum(TL_DATUM);
  const int x = 12, w = SCR_W - 26;
  String heard = (!prPass && (pr.hs == 1 || pr.hs == 4)) ? pr.h : String();
  if (!prText.length() && !heard.length()) {
    tft.setTextColor(TXT_DIM, CARD_BG, false);
    tft.drawString(prNoteUntil && millis() < prNoteUntil ? prNote : prPass ? "Type the WiFi's password" : "Type a prompt, or tap the mic", x, PR_TY + 6);
    if (prNoteUntil && millis() < prNoteUntil) return;
    tft.fillRect(x, PR_TY + 26, 2, 14, prGreen());     // the cursor
    return;
  }
  String all = prText + (heard.length() ? (prText.length() ? " " : "") + heard : String());
  uint16_t ls[24], le[24];
  int n = wrapLines(all, w, ls, le, 24);
  int first = n > 2 ? n - 2 : 0;
  int split = prText.length();                          // the heard words are drawn green
  for (int i = first; i < n; i++) {
    int y = PR_TY + 6 + (i - first) * 20;
    int a = ls[i], b = le[i], cx2 = x;
    if (a < split) {
      String t = all.substring(a, min(b, split));
      tft.setTextColor(TFT_WHITE, CARD_BG, false);
      cx2 += tft.drawString(t, cx2, y);
    }
    if (b > split) {
      String t = all.substring(max(a, split), b);
      tft.setTextColor(prGreen(), CARD_BG, false);
      cx2 += tft.drawString(t, cx2, y);
    }
    if (i == n - 1 && !heard.length()) tft.fillRect(cx2 + 1, y + 1, 2, 14, prGreen());
  }
  if (prNoteUntil && millis() < prNoteUntil) {
    tft.setTextFont(1);
    tft.setTextDatum(BR_DATUM);
    tft.setTextColor(prAmber(), CARD_BG, false);
    tft.drawString(prNote, SCR_W - 10, PR_TY + PR_TH - 3);
  }
}
void drawPrText() { offscreen(0, PR_TY - 2, SCR_W, PR_TH + 4, paintPrText); }

const char* prKeyLabel(int row, int i) {
  if (prLayer == 0) return KB[0][row][i];
  if (prLayer == 2 && prShift && row < 2) return KB_UP2[row][i];
  return KB[prLayer][row][i];
}
void prKeyRect(int row, int i, int& x, int& w) {
  if (row == 0) { x = i * 32; w = 32; }
  else if (row == 1) { x = 16 + i * 32; w = 32; }
  else if (row == 2) { if (i < 0) { x = 0; w = 48; } else if (i >= 7) { x = 272; w = 48; } else { x = 48 + i * 32; w = 32; } }
  else { x = KB4_X[i]; w = KB4_W[i]; }
}

void drawMicIcon(int cx, int cy, uint16_t col, uint16_t bg) {
  tft.fillRoundRect(cx - 3, cy - 9, 7, 12, 3, col);
  tft.drawArc(cx, cy - 2, 7, 6, 270, 360, col, bg, false);
  tft.drawArc(cx, cy - 2, 7, 6, 0, 90, col, bg, false);
  tft.drawFastVLine(cx, cy + 5, 4, col);
  tft.drawFastHLine(cx - 3, cy + 9, 7, col);
}

// a key; i = -1 Shift, 7 Backspace on row 2; row 3: 0 ?123, 1 accents, 2 mic, 3 space, 4 ".", 5 ",", 6 SEND
void drawPrKey(int row, int i, bool lit) {
  int x, w, y = KB_Y + row * KB_H;
  prKeyRect(row, i, x, w);
  bool fn = (row == 2 && (i < 0 || i >= 7)) || (row == 3 && i != 3 && i != 4 && i != 5);
  uint16_t bg = lit ? KEY_LIT : fn ? KEY_FN : KEY_COL;
  if (row == 3 && i == 6) bg = lit ? KEY_LIT : prText.length() && (prPass || (!prCmd && strcmp(pr.st, "run"))) ? prGreen() : KEY_FN;
  if (row == 3 && i == 2 && !prPass && (pr.hs == 1 || pr.hs == 4)) bg = prRed();
  if (row == 2 && i < 0 && prShift && prLayer != 1) bg = lit ? KEY_LIT : 0x5AEB;
  tft.fillRect(x, y, w, KB_H, TFT_BLACK);
  tft.fillRoundRect(x + 2, y + 3, w - 4, KB_H - 6, 6, bg);
  int cx = x + w / 2, cy = y + KB_H / 2;
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, bg, false);
  if (row < 2 || (row == 2 && i >= 0 && i < 7)) {
    tft.setTextFont(2);
    String s = prKeyLabel(row, i);
    if (prShift && prLayer == 0) s.toUpperCase();
    tft.drawString(s, cx, cy);
  } else if (row == 2 && i < 0) {                       // Shift: an arrow up
    tft.fillTriangle(cx - 8, cy, cx + 8, cy, cx, cy - 9, TFT_WHITE);
    tft.fillRect(cx - 4, cy, 9, 7, TFT_WHITE);
  } else if (row == 2) {                                // Backspace
    tft.fillTriangle(cx - 12, cy, cx - 5, cy - 7, cx - 5, cy + 7, TFT_WHITE);
    tft.fillRect(cx - 5, cy - 7, 17, 15, TFT_WHITE);
    tft.drawLine(cx - 1, cy - 3, cx + 6, cy + 4, bg); tft.drawLine(cx + 6, cy - 3, cx - 1, cy + 4, bg);
  } else if (i == 0) { tft.setTextFont(1); tft.drawString(prLayer == 1 ? "abc" : "?123", cx, cy); }
  else if (i == 1) { tft.setTextFont(2); tft.drawString(prLayer == 2 ? "abc" : "\xC3\xA1\xC3\xA9", cx, cy); }
  else if (i == 2) drawMicIcon(cx, cy, prPass ? TXT_DIM : TFT_WHITE, bg);
  else if (i == 3) { tft.setTextFont(1); tft.drawString("space", cx, cy); }
  else if (i == 4) { tft.setTextFont(2); tft.drawString(".", cx, cy); }
  else if (i == 5) { tft.setTextFont(2); tft.drawString(",", cx, cy); }
  else { tft.setTextFont(1); tft.drawString(prPass ? "JOIN" : "SEND", cx, cy); }
}

void drawPrKeys() {
  for (int r = 0; r < 2; r++) for (int i = 0; i < KB_N[r]; i++) drawPrKey(r, i, false);
  tft.fillRect(0, KB_Y + KB_H, 16, KB_H, TFT_BLACK); tft.fillRect(304, KB_Y + KB_H, 16, KB_H, TFT_BLACK);
  for (int i = -1; i <= 7; i++) drawPrKey(2, i, false);
  for (int i = 0; i < 7; i++) drawPrKey(3, i, false);
}

void prLayoutAnswer() {
  tft.setTextFont(2);
  prNL = wrapLines(pr.a.length() ? pr.a : pr.e, PRA_W, prLs, prLe, 160);
  int maxTop = max(0, prNL - PRA_N);
  if (prFollow || prTopLine > maxTop) prTopLine = maxTop;
}

void paintPrAnswer() {
  tft.fillRect(0, PR_HDR, SCR_W, PRB_Y - PR_HDR, TFT_BLACK);
  tft.setTextFont(2);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(TXT_DIM, TFT_BLACK, false);
  tft.drawString(fitHead(pr.q, SCR_W - 16), 8, PR_HDR + 3);
  tft.drawFastHLine(8, PRA_Y - 3, SCR_W - 16, 0x2945);
  bool err = !pr.a.length() && pr.e.length();
  if (!prNL) {
    tft.setTextColor(TXT_DIM, TFT_BLACK, false);
    tft.drawString(!strcmp(pr.st, "run") || prCmd == 1 ? "Thinking..." : "No answer", 8, PRA_Y + 2);
  }
  tft.setTextColor(err ? prRed() : TFT_WHITE, TFT_BLACK, false);
  for (int i = 0; i < PRA_N && prTopLine + i < prNL; i++) {
    int k = prTopLine + i;
    tft.drawString(pr.a.length() ? pr.a.substring(prLs[k], prLe[k]) : pr.e.substring(prLs[k], prLe[k]), 8, PRA_Y + 2 + i * PRA_LH);
  }
  // up / down on the right
  bool up = prTopLine > 0, down = prTopLine + PRA_N < prNL;
  int ax = SCR_W - 22;
  tft.fillRoundRect(ax - 10, PRA_Y, 28, 70, 6, up ? KEY_FN : TFT_BLACK);
  tft.fillRoundRect(ax - 10, PRA_Y + 80, 28, 70, 6, down ? KEY_FN : TFT_BLACK);
  if (up) tft.fillTriangle(ax - 3, PRA_Y + 40, ax + 11, PRA_Y + 40, ax + 4, PRA_Y + 30, TFT_WHITE);
  if (down) tft.fillTriangle(ax - 3, PRA_Y + 110, ax + 11, PRA_Y + 110, ax + 4, PRA_Y + 120, TFT_WHITE);
}
void drawPrAnswer() { offscreen(0, PR_HDR, SCR_W, PRB_Y - PR_HDR, paintPrAnswer); }

bool prAsks() { return !strcmp(pr.st, "ask"); }        // a change waits for CONFIRM (deck/actions.py)
void drawPrButtons() {
  static const char* L[4] = {"EDIT", "NEW", "SPEAK", "STOP"};
  bool running = !strcmp(pr.st, "run") || prCmd == 1;
  bool speaking = prAudioOn || pr.sp;
  for (int i = 0; i < 4; i++) {
    int x = 4 + i * 79, w = 75;
    uint16_t bg = KEY_FN;
    if (i == 2 && !running && pr.a.length()) bg = prGreen();
    if (i == 3 && (running || speaking || pr.hs == 1 || prAsks())) bg = prRed();
    tft.fillRoundRect(x, PRB_Y, w, SCR_H - PRB_Y - 4, 8, bg);
    tft.setTextFont(2);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_WHITE, bg, false);
    tft.drawString(prAsks() && i >= 2 ? (i == 2 ? "CONFIRM" : "CANCEL") : L[i], x + w / 2, PRB_Y + (SCR_H - PRB_Y - 4) / 2);
  }
}

void paintPrView() {
  pageOnScreen = false;
  tft.fillScreen(TFT_BLACK);
  drawPrHeader();
  if (prView == 0) { drawPrText(); drawPrKeys(); }
  else { prLayoutAnswer(); drawPrAnswer(); drawPrButtons(); }
}
void drawPrView() { offscreen(0, 0, SCR_W, SCR_H, paintPrView); }

void prSay(const char* m) {
  strlcpy(prNote, m, sizeof(prNote));
  prNoteUntil = millis() + 4000;
  if (prView == 0) drawPrText();
}

// ---- open, close, commands ----
void enterPrompt() {
  if (lockMode || locked) return;
  if (prPass) { prPass = false; prText = prKeep; }
  prMode = true;
  playerMode = idleMode = netMode = aboutMode = inSettings = claudeMode = mktMode = false;
  toastUntil = 0;
  dimmed = false;
  setBacklight(fullBacklight());
  prFirst = true;
  prDue = true;
  prView = (!strcmp(pr.st, "run") && prText.length() == 0) ? 1 : 0;
  if (!prText.length()) prShift = true;
  lastActivity = millis();
  drawPrView();
}

void exitPrompt() {
  prMode = false;
  lastActivity = millis();
  drawPage();
}

void drawNetScreen();
extern uint8_t netView;
void enterWifiPassword(const String& ssid) {            // Choose WiFi: the keyboard, for the password
  netMode = false;
  prPass = true; prPassSsid = ssid; prKeep = prText; prText = "";
  prMode = true; prView = 0; prLayer = 0; prShift = false;
  lastActivity = millis();
  drawPrView();
}

void exitWifiPassword() {                               // back to the Network screen
  prPass = false; prMode = false;
  prText = prKeep; prKeep = "";
  netMode = true; netView = lockNet ? 1 : 0;            // from the lock screen: back to its list only
  drawNetScreen();
}

void prCommand(uint8_t cmd) {
  if (!pcUrl.length()) { prSay("No manager: sync the deck first"); return; }
  prCmd = cmd;
  if (cmd == 1) prCmdText = prText;
  if (cmd == 4) prAudioStop = true;                     // stop playing here at once
  drawPrHeader();
}

void prInsert(const char* s) {
  if ((int)(prText.length() + strlen(s)) > PR_MAX) { prSay("The prompt is full"); return; }
  String t = s;
  if (prShift && prLayer == 0) t.toUpperCase();
  prText += t;
  if (prShift && prLayer != 1) { prShift = false; drawPrKeys(); }
  drawPrText();
}

void prKeyTouch(int x, int y) {
  int row = (y - KB_Y) / KB_H;
  if (row < 0 || row > 3) return;
  int hit = -2;
  if (row == 0) hit = constrain(x / 32, 0, 9);
  else if (row == 1) { if (x < 16 || x >= 304) return; hit = constrain((x - 16) / 32, 0, 8); }
  else if (row == 2) hit = x < 48 ? -1 : x >= 272 ? 7 : constrain((x - 48) / 32, 0, 6);
  else for (int i = 0; i < 7; i++) if (x >= KB4_X[i] && x < KB4_X[i] + KB4_W[i]) hit = i;
  if (hit == -2) return;
  drawPrKey(row, hit, true);
  prKeyLit = hit; prKeyRow = row; prKeyAt = millis();
  if (row < 2 || (row == 2 && hit >= 0 && hit < 7)) { prInsert(prKeyLabel(row, hit)); return; }
  if (row == 2 && hit < 0) { prShift = !prShift; drawPrKeys(); return; }
  if (row == 2) {                                         // Backspace
    utf8Pop(prText);
    if (!prText.length()) { prShift = true; drawPrKeys(); }
    drawPrText();
    return;
  }
  switch (hit) {
    case 0: prLayer = prLayer == 1 ? 0 : 1; drawPrKeys(); break;
    case 1: prLayer = prLayer == 2 ? 0 : 2; drawPrKeys(); break;
    case 2:
      if (prPass) break;                                  // no speaking a password
      if (pr.hs == 1 || pr.hs == 4) prCommand(4);         // listening: stop
      else { prListening = true; prCommand(2); }
      break;
    case 3: if (prText.length() && !prText.endsWith(" ")) prInsert(" "); break;
    case 4: prInsert("."); break;
    case 5: prInsert(","); break;
    case 6:
      if (!prText.length()) { prSay("Write something first"); break; }
      if (prPass) { String s = prPassSsid, p = prText; exitWifiPassword(); wifiJoin(s, p); if (lockNet) enterLock(); break; }
      if (!strcmp(pr.st, "run")) { prSay("Wait: an answer is on its way"); break; }
      prCommand(1);
      pr.a = ""; pr.e = ""; pr.q = prText; strlcpy(pr.st, "run", sizeof(pr.st));
      prFollow = true; prView = 1;
      drawPrView();
      break;
  }
}

void prTouch(int x, int y) {
  if (y < PR_HDR) { if (x < 90) { if (prPass) exitWifiPassword(); else exitPrompt(); } return; }
  if (prView == 0) {
    if (y >= KB_Y) prKeyTouch(x, y);
    else if (!prPass && pr.id && (pr.a.length() || !strcmp(pr.st, "run"))) { prView = 1; drawPrView(); }   // the text box: back to the answer
    return;
  }
  if (y >= PRB_Y) {
    int b = constrain((x - 4) / 79, 0, 3);
    if (b == 0) { prView = 0; if (!prText.length()) prText = pr.q; drawPrView(); }
    else if (b == 1) { prView = 0; prText = ""; prShift = true; prLayer = 0; prNewChat = true; pr.n = 0; drawPrView(); }
    else if (prAsks()) prCommand(b == 2 ? 5 : 6);         // CONFIRM / CANCEL
    else if (b == 2) { if (pr.a.length() && strcmp(pr.st, "run")) prCommand(3); }
    else prCommand(4);
    return;
  }
  if (x >= SCR_W - 34) {                                  // up / down
    int maxTop = max(0, prNL - PRA_N);
    if (y < PRA_Y + 75) prTopLine = max(0, prTopLine - (PRA_N - 1));
    else prTopLine = min(maxTop, prTopLine + (PRA_N - 1));
    prFollow = prTopLine >= maxTop;
    drawPrAnswer();
  }
}

void prApply() {
  PrData old = pr;
  bool first = prFirst;
  pr = prNew;
  if (!pr.ok && !pr.e.length() && prHttp != 200) pr = old;   // keep what is on screen
  if (prHttp != 200 && prNew.e.length()) {             // locked, admins only (premium), busy...
    prSay(prNew.e.c_str());
    pr = old;
    if (prHttp != 409 && !strcmp(pr.st, "run")) { strlcpy(pr.st, "error", sizeof(pr.st)); pr.a = ""; pr.e = prNew.e; }
  }
  if (first) { prAuSeen = pr.au; prAxSeen = pr.ax; prHvTaken = pr.hv; prFirst = false; }
  // what was heard on the PC's microphone goes into the text
  if (prListening && pr.hv != prHvTaken && (pr.hs == 2 || pr.hs == 3)) {
    prHvTaken = pr.hv;
    prListening = false;
    if (pr.hs == 2 && pr.h.length()) {
      if (prText.length() && !prText.endsWith(" ")) prText += " ";
      prText += pr.h;
      if ((int)prText.length() > PR_MAX) prText.remove(PR_MAX);
      prShift = false;
    } else prSay(pr.hm.length() ? pr.hm.c_str() : "Nothing heard");
  }
  if (pr.au != prAuSeen) { prAuSeen = pr.au; prPlay(); }
  if (pr.ax != prAxSeen) { prAxSeen = pr.ax; prAudioStop = true; }
  // redraw what changed
  drawPrHeader();
  if (prView == 0) {
    if (old.hs != pr.hs || old.h != pr.h || prListening || old.hs == 1) drawPrText();
    if (old.hs != pr.hs) drawPrKey(3, 2, false);
    if (strcmp(old.st, pr.st)) drawPrKey(3, 6, false);
  } else if (old.a != pr.a || old.e != pr.e || strcmp(old.st, pr.st) || old.q != pr.q) {
    prLayoutAnswer(); drawPrAnswer(); drawPrButtons();
  } else if (old.sp != pr.sp) drawPrButtons();
}

void prTick() {
  if (!prMode) {
    return;
  }
  if (prKeyLit != -1 && millis() - prKeyAt > 120) {      // the key lets go
    int r = prKeyRow, k = prKeyLit;
    prKeyLit = -1;
    if (prView == 0) drawPrKey(r, k, false);
  }
  if (prNoteUntil && millis() > prNoteUntil) { prNoteUntil = 0; if (prView == 0) drawPrText(); }
  if (prPass) return;                                   // typing a WiFi password: no prompt traffic
  if (prReady && !prBusy) { prReady = false; prApply(); }
  static bool wasAudio = false;
  if (wasAudio != prAudioOn) { wasAudio = prAudioOn; drawPrHeader(); if (prView == 1) drawPrButtons(); }
  if (!pcUrl.length() || wifiLevel <= 0 || prBusy || mktBusy || claudeBusy || weatherBusy || stocksBusy || trackBusy ||
      lockBusy || netHold()) return;
  if (prCmd) {
    static const char* PATH[7] = {"", "", "listen/", "speak/", "stop/", "confirm/", "cancel/"};
    prUrl = pcUrl + "/api/board/prompt/" + PATH[prCmd] +
            (prCmd == 1 ? "?t=" + urlEnc(prCmdText.c_str()) + (prNewChat ? "&n=1" : "") : String());
    if (prCmd == 1) prNewChat = false;
    prMethod = "POST";
    prCmd = 0;
  } else {
    uint32_t every = prWorking() || pr.sp ? 800 : 4000;
    if (!prDue && millis() - prLast < every) return;
    prUrl = pcUrl + "/api/board/prompt/";
    prMethod = "GET";
  }
  prDue = false;
  prLast = millis();
  prBusy = true;
  if (xTaskCreate(prTask, "prompt", 8192, nullptr, 1, nullptr) != pdPASS) { prBusy = false; prLast = millis() - 3000; }
}

// ---------------- Position: this PC's latitude and longitude, and a minimap (deck/geo.py) ----------------
// The lock poll brings la, lo and g (the map's version). A new g: the minimap is downloaded from
//   GET <pcUrl>/api/board/geo/map/  -> MAP_W x MAP_H RGB565 (like a wallpaper), kept in LittleFS /map.bin
// and drawn on the clock screen's weather card; the coordinates replace the city under the date.
static const int MAP_W = 72, MAP_H = 64;
bool posShow = true;                                    // the clock screen shows the position (manager setting)
float geoLat = 0, geoLon = 0;
uint32_t geoVer = 0, geoMapVer = 0;
bool geoMapOk = false;
volatile bool geoBusy = false, geoDone = false;
volatile int geoHttp = 0;
uint32_t geoLast = 0;
String geoUrl;
bool geoHave() { return posShow && geoVer > 0; }

void geoTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "GET", geoUrl, 8000, true);
  if (code == 200) {
    File f = LittleFS.open("/map.tmp", "w");
    uint8_t buf[512];
    size_t got = 0, want = (size_t)MAP_W * MAP_H * 2;
    uint32_t t0 = millis();
    while (f && got < want && millis() - t0 < 8000 && (c.connected() || c.available())) {
      int n = c.read(buf, min(sizeof(buf), want - got));
      if (n > 0) { f.write(buf, n); got += n; } else delay(2);
    }
    if (f) f.close();
    if (got == want) { LittleFS.remove("/map.bin"); LittleFS.rename("/map.tmp", "/map.bin"); }
    else { LittleFS.remove("/map.tmp"); code = -3; }
  }
  c.stop();
  geoHttp = code;
  geoDone = true;
  geoBusy = false;
  vTaskDelete(nullptr);
}

void drawIdleWeather();
void drawIdleClock();
void geoTick() {
  if (geoDone) {
    geoDone = false;
    if (geoHttp == 200) { geoMapOk = true; if (idleMode && !saver) drawIdleWeather(); }
  }
  if (!geoHave() || geoMapVer == geoVer || geoBusy || !pcUrl.length() || wifiLevel <= 0 || lockBusy || weatherBusy ||
      stocksBusy || trackBusy || claudeBusy || prBusy || netHold()) return;
  if (geoHttp != 200 && geoHttp != 0 && millis() - geoLast < 60000) return;   // failed: again in a minute
  geoUrl = pcUrl + "/api/board/geo/map/";
  geoLast = millis();
  geoMapVer = geoVer;
  geoBusy = true;
  if (xTaskCreate(geoTask, "geo", 4096, nullptr, 1, nullptr) != pdPASS) { geoBusy = false; geoMapVer = 0; }
}

// a new position from the lock poll (or the manager's push)
void geoApply(float la, float lo, uint32_t g) {
  bool moved = g != geoVer || fabsf(la - geoLat) > 1e-5f || fabsf(lo - geoLon) > 1e-5f;
  geoLat = la; geoLon = lo; geoVer = g;
  if (!g) { geoMapOk = false; geoMapVer = 0; }            // hidden (locked...): the map again when it is back
  if (moved && idleMode && !saver) { drawIdleClock(); drawIdleWeather(); }
}

String geoText() {                                       // -23.55052, -46.63331
  return String(geoLat, 5) + ", " + String(geoLon, 5);
}

void drawMiniMap(int x, int y) {
  if (tft.away(x - 1, y - 1, MAP_W + 2, MAP_H + 2)) return;
  File f = LittleFS.open("/map.bin", "r");
  if (!f || f.size() != (size_t)MAP_W * MAP_H * 2) { if (f) f.close(); return; }
  for (int r = 0; r < MAP_H; r++) {
    if (f.read((uint8_t*)lineBuf, MAP_W * 2) != (size_t)MAP_W * 2) break;
    tft.pushImage(x, y + r, MAP_W, 1, lineBuf);
  }
  f.close();
  tft.drawRoundRect(x - 1, y - 1, MAP_W + 2, MAP_H + 2, 4, 0x4208);
}

// ---------------- Matrix screen saver ----------------
// Green characters raining down in 32 columns: a white-green head, a bright trail that fades to
// dark green, characters that flicker now and then. Each column has its own speed and length.
static const int MX_CW = 10, MX_CH = 16, MX_COLS = SCR_W / MX_CW, MX_ROWS = SCR_H / MX_CH;
static const uint16_t MX_HEAD = 0xCFF9, MX_BRIGHT = 0x07E8, MX_MID = 0x0545, MX_DARK = 0x0282;
struct MxCol { int16_t head; uint8_t len, speed, tick; };
MxCol mxCol[MX_COLS];
char mxGlyph[MX_COLS][MX_ROWS];
uint32_t mxLast = 0;

char mxRandGlyph() {
  static const char G[] = "0123456789ABCDEFHKLNPRSTUVXZ$+-*=<>:";
  return G[esp_random() % (sizeof(G) - 1)];
}
void mxReset(int c, bool start) {
  mxCol[c].head = start ? -(int)(esp_random() % (MX_ROWS * 2)) : -(int)(esp_random() % 6);
  mxCol[c].len = 5 + esp_random() % 9;
  mxCol[c].speed = 1 + esp_random() % 3;
  mxCol[c].tick = 0;
}
void mxPut(int c, int r, uint16_t col) {
  if (r < 0 || r >= MX_ROWS) return;
  int x = c * MX_CW, y = r * MX_CH;
  tft.fillRect(x, y, MX_CW, MX_CH, TFT_BLACK);
  if (col == TFT_BLACK) return;
  char g[2] = {mxGlyph[c][r], 0};
  tft.setTextFont(2);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(col, TFT_BLACK);
  tft.drawString(g, x + 1, y);
}
void matrixStart() {
  pageOnScreen = false;
  tft.fillScreen(TFT_BLACK);
  for (int c = 0; c < MX_COLS; c++) {
    mxReset(c, true);
    for (int r = 0; r < MX_ROWS; r++) mxGlyph[c][r] = mxRandGlyph();
  }
  mxLast = 0;
}
void matrixFrame() {
  if (millis() - mxLast < 45) return;
  mxLast = millis();
  tft.startWrite();
  for (int c = 0; c < MX_COLS; c++) {
    MxCol& m = mxCol[c];
    if (++m.tick < m.speed) continue;
    m.tick = 0;
    int h = ++m.head;
    if (h >= 0 && h < MX_ROWS) mxGlyph[c][h] = mxRandGlyph();
    mxPut(c, h, MX_HEAD);
    mxPut(c, h - 1, MX_BRIGHT);
    mxPut(c, h - m.len / 2, MX_MID);
    mxPut(c, h - m.len + 1, MX_DARK);
    mxPut(c, h - m.len, TFT_BLACK);
    if (esp_random() % 6 == 0) {                         // a character in the trail flickers
      int r = h - 1 - (int)(esp_random() % max(1, m.len / 2 - 1));
      if (r >= 0 && r < MX_ROWS) { mxGlyph[c][r] = mxRandGlyph(); mxPut(c, r, MX_BRIGHT); }
    }
    if (h - m.len > MX_ROWS) mxReset(c, false);
  }
  tft.endWrite();
}
// ---------------- Photos on the standby screen ----------------
// The JPEG decoder in the ESP32's ROM (it takes no space in the firmware) hands over 16x16 blocks. A
// change goes like this: the next photo is decoded into a packed copy in RAM while the old one is still
// on screen (src/photo_fx.h), the effect runs from that copy as fast as the panel takes it, and the photo
// is drawn once more in full quality. The time and the date stand in a corner, on a dark plate that the
// photos are drawn around: it never flickers.
int phCur = -1, phMinute = -1;
uint32_t phAt = 0;
bool phTap = false;                                      // a tap ended the change: back to the keys
char phShown[16] = "";                                   // the photo on screen (a crossfade needs it again)
uint32_t phMs = 0, phPrepMs = 0;                         // the last change: all of it, the decoding before it
uint16_t phFrames = 0;                                   // and the pictures drawn in between

static const int PH_PX = 8, PH_PY = SCR_H - 42, PH_PW = 166, PH_PH = 34;   // the plate
enum : uint8_t { PLATE_NONE, PLATE_KEEP, PLATE_PAINT };  // no time yet, stays as it is, comes with the photo
enum : uint8_t { PH_DRAW, PH_PACK, PH_PACK_HALF };       // what becomes of the decoded blocks
struct PhJob {
  FxBand band[2][FX_BANDS];
  uint8_t to, pic, plate;
  bool stop, held;                                       // a tap: the keys come back at once (held: a finger from before)
  uint32_t lightAt;                                      // fade: the light comes up while the photo is drawn
} *phJob = nullptr;

bool phTouched() {
  bool t = ts.touched();
  if (!t) phJob->held = false;
  return phJob->stop = t && !phJob->held;
}
int phInset(int y) {                                     // the plate's round corners: where row y of it starts (-1: not in it)
  static const uint8_t IN[10] = {7, 5, 4, 3, 2, 1, 1, 0, 0, 0};
  y -= PH_PY;
  if (y < 0 || y >= PH_PH) return -1;
  return IN[min(min(y, PH_PH - 1 - y), 9)];
}
void phPut(int y, int x0, int x1, uint16_t* row) {       // pixels x0..x1-1 of a screen row (row[0] is x = 0)
  int in = phJob->plate ? phInset(y) : -1;
  if (in >= 0) {
    int a = PH_PX + in, b = PH_PX + PH_PW - in;
    if (phJob->plate == PLATE_PAINT) for (int x = max(a, x0); x < min(b, x1); x++) row[x] = CARD_BG;
    else if (x0 < b && x1 > a) {
      if (x0 < a) tft.pushImage(x0, y, a - x0, 1, row + x0);
      x0 = b;
    }
  }
  if (x0 < x1) tft.pushImage(x0, y, x1 - x0, 1, row + x0);
}
int phLight(uint32_t from, uint32_t ms) {                // 0..256 of the way, for a fade of ms
  return min((uint32_t)256, (uint32_t)(millis() - from) * 256 / ms);
}
void phBacklight(int v) { setBacklight((uint32_t)fullBacklight() * v * v >> 16); }   // even steps to the eye
void phDark() {
  int v;
  for (uint32_t t0 = millis(); (v = phLight(t0, 260)) < 256; delay(8)) phBacklight(256 - v);
  setBacklight(0);
}

UINT phRead(JDEC* jd, BYTE* buf, UINT n) {
  fs::File& f = *(fs::File*)jd->device;
  return buf ? f.read(buf, n) : f.seek(n, fs::SeekCur) ? n : 0;
}
UINT phBlock(JDEC*, void* rgb, JRECT* r) {
  PhJob& j = *phJob;
  const uint8_t* s = (const uint8_t*)rgb;
  int by = r->top / 16;
  if (!r->left) {
    if (phTouched()) return 0;
    if (j.lightAt) phBacklight(phLight(j.lightAt, 300));
  }
  if (j.to != PH_DRAW) {
    fxPack(j.band[j.pic][by], r->left / 16, s, j.to == PH_PACK_HALF);
    return 1;
  }
  uint16_t px[256], *o = px;
  for (int y = 0; y < 16; y++)
    for (int x = 0; x < 16; x++, s += 3) {
      int d = ((x ^ y) & 1) * 4 + (y & 1) * 2;             // a light dither: no bands in a sky
      *o++ = tft.color565(min(255, s[0] + d), min(255, s[1] + d / 2), min(255, s[2] + d));
    }
  if (j.plate && r->top + 16 > PH_PY && r->top < PH_PY + PH_PH && r->left < PH_PX + PH_PW)
    for (int y = 0; y < 16; y++) phPut(r->top + y, r->left, r->left + 16, px + y * 16 - r->left);
  else tft.pushImage(r->left, r->top, 16, 16, px);
  return 1;
}
bool phDecode(const String& path, uint8_t to, uint8_t pic) {
  fs::File f = LittleFS.open(path, "r");
  void* pool = malloc(3100);
  JDEC jd;
  phJob->to = to;
  phJob->pic = pic;
  bool ok = f && pool && esp_rom_tjpgd_prepare(&jd, phRead, pool, 3100, &f) == JDR_OK && jd.width == SCR_W && jd.height == SCR_H &&
            esp_rom_tjpgd_decomp(&jd, phBlock, 0) == JDR_OK;
  free(pool);
  if (f) f.close();
  return ok;
}
// The packed copy's memory, in small pieces: first what only 32-bit words can use, then normal RAM as long
// as enough of it is left for the web server and the WiFi
bool phLean = false;                                     // a slow download still runs: no packed copy this time
bool phAlloc(bool two) {
  if (phLean) return false;
  for (int p = 0; p <= (two ? 1 : 0); p++)
    for (int i = 0; i < FX_BANDS; i++) {
      phJob->band[p][i] = (FxBand)heap_caps_malloc(FX_BAND_WORDS * 4 / (two ? 2 : 1), MALLOC_CAP_32BIT | MALLOC_CAP_INTERNAL);
      if (!phJob->band[p][i] || heap_caps_get_free_size(MALLOC_CAP_8BIT) < 16000) return false;
    }
  return true;
}
void phFree() {
  for (auto& p : phJob->band) for (FxBand& b : p) { heap_caps_free((void*)b); b = nullptr; }
}
// The panel's own scrolling moves the old picture out: no pixel has to be sent again for it
void fxScroll(int px) {
  if (screenFlip) px = SCR_W - px;
  px %= SCR_W;
  tft.writecommand(0x37);
  tft.writedata(px >> 8);
  tft.writedata(px);
}
void fxRun(uint8_t fx, uint32_t ms) {                    // the effect, from the packed copy
  PhJob& j = *phJob;
  uint32_t t0 = millis();
  for (int p = 0, last = 0; p < FX_ONE && !j.stop; last = p) {
    p = fxEase((millis() - t0) * FX_ONE / ms);
    if (fx < FX_CROSS) p = FX_ONE;                       // at once
    int k = p * 32 / FX_ONE;
    if (fx == FX_CROSS ? k == last * 32 / FX_ONE : p == last) { delay(1); p = last; continue; }
    if (fx == FX_SLIDE) fxScroll(SCR_W * p / FX_ONE);
    tft.startWrite();
    for (int y = 0; y < SCR_H; y++) {
      if (fx == FX_CROSS) {
        fxCrossRow(j.band[0][y / 16], j.band[1][y / 16], y % 16, k, lineBuf);
        phPut(y, 0, SCR_W, lineBuf);
      } else fxReveal(fx, y, last, p, [&](int a, int b) {
        fxRow(j.band[0][y / 16], y % 16, a, b, lineBuf);
        phPut(y, a, b, lineBuf);
      });
    }
    tft.endWrite();
    phFrames++;
    phTouched();
    delay(1);
  }
  if (fx == FX_SLIDE) fxScroll(0);
}
void phClock(bool plate = true);
bool phDraw(int i, bool first) {                         // first: the clock or the keys are on screen, not a photo
  uint32_t t0 = millis();
  struct tm t;
  uint8_t fx = phFx < FX_RANDOM ? phFx : 1 + esp_random() % (FX_RANDOM - 1);
  String old = String("/ph_") + phShown;
  if (fx == FX_CROSS && (first || !phShown[0] || !LittleFS.exists(old))) fx = FX_FADE;   // nothing to mix it with
  if (!(phJob = (PhJob*)calloc(1, sizeof(PhJob)))) return true;      // no RAM now: the next turn tries again
  phJob->held = ts.touched();                            // the finger that opened the standby screen
  bool had = !first && phMinute >= 0;                    // the plate is there already
  phJob->plate = had && fx != FX_SLIDE ? PLATE_KEEP : localTime(t) ? PLATE_PAINT : PLATE_NONE;
  phFrames = 0;
  bool ok = true, packed = phAlloc(fx == FX_CROSS);
  if (!packed && fx == FX_CROSS) {                       // one of them may still fit
    phFree();
    packed = phAlloc(false);
    fx = FX_FADE;
  }
  if (!packed) { phFree(); fx = fx ? FX_FADE : FX_NONE; }            // a fade needs no copy
  else if (fx == FX_CROSS) {
    ok = phDecode(phPath(i), PH_PACK_HALF, 1);
    if (ok && !phDecode(old, PH_PACK_HALF, 0) && !phJob->stop) fx = FX_NONE;
  } else ok = phDecode(phPath(i), PH_PACK, 0);
  phPrepMs = millis() - t0;
  if (ok && !phJob->stop && fx == FX_FADE) phDark();
  if (ok && !phJob->stop && packed && !(fx == FX_NONE && phJob->band[1][0])) fxRun(fx, fx == FX_CROSS ? 900 : 750);
  phFree();
  if (ok && !phJob->stop) {
    bool lit = fx != FX_FADE || !packed;                 // without a copy the photo is drawn in the dark
    if (!lit) phJob->lightAt = millis();
    if (phJob->plate == PLATE_PAINT && packed) { phClock(false); phJob->plate = PLATE_KEEP; }
    ok = phDecode(phPath(i), PH_DRAW, 0);
    if (ok && phJob->plate == PLATE_PAINT) phClock(false);
    if (fx == FX_FADE && ok) {
      if (lit) phJob->lightAt = millis();
      for (int v = 0; v < 256; delay(8)) phBacklight(v = phLight(phJob->lightAt, 300));
    }
  }
  if (phJob->stop) ok = phTap = true;
  setBacklight(fullBacklight());
  if (ok) strlcpy(phShown, ph[i].id, sizeof(phShown));
  free(phJob);
  phJob = nullptr;
  phMs = millis() - t0;
  return ok;
}
void phClock(bool plate) {                               // plate: draw it too (a photo that came with it has it)
  struct tm t;
  if (!localTime(t)) { phMinute = -1; return; }
  phMinute = t.tm_min;
  char hm[6], d[12];
  snprintf(hm, sizeof(hm), "%02d:%02d", t.tm_hour, t.tm_min);
  snprintf(d, sizeof(d), "%s %d %.3s", WDAY3[t.tm_wday], t.tm_mday, MONTH[t.tm_mon]);
  for (int y = PH_PY; plate && y < PH_PY + PH_PH; y++) {
    int in = phInset(y);
    tft.drawFastHLine(PH_PX + in, y, PH_PW - 2 * in, CARD_BG);
  }
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.setTextFont(4);
  tft.drawString(hm, 18, SCR_H - 24);
  tft.setTextFont(2);
  tft.drawString(d, 92, SCR_H - 25);
}
void phNext(bool first) {
  pageOnScreen = false;
  for (int k = 0; k < phN; k++) {
    phCur = (phCur + 1) % phN;
    if (ph[phCur].st != PH_STORED) continue;
    if (phDraw(phCur, first)) break;
    ph[phCur].st = PH_SKIP;                                // it can't be read: not again before the next sync
    Serial.printf("Photo %s: can't be shown\n", ph[phCur].id);
  }
  phAt = millis();
}

// A download takes about 9 KB while it runs, a photo's change 42 KB: one after the other. None starts
// during a change (loop() stands still), so it only waits for one that runs already: at most 4 s, then
// the photo changes without its packed copy (a fade, or at once), which takes 3 KB.
bool phMayStart() {
  static uint32_t since = 0;
  bool busy = trackBusy || weatherBusy || stocksBusy || claudeBusy || lockBusy || monBusy || mktBusy || mktOrdBusy || prBusy ||
              geoBusy || wpBusy || launchBusy;
  phLean = busy;
  if (!busy) { since = 0; return true; }
  if (!since) since = millis() | 1;
  if (millis() - since < 4000) return false;
  since = 0;
  return true;
}

// called every loop: starts / runs / ends what takes the clock screen's place in its turn
void saverTick() {
  int want = idleTurn();
  if (want == SV_PHOTO && want != saver && !phMayStart()) want = saver;
  if (want != saver) {
    bool photo = saver == SV_PHOTO && idleMode;
    saver = want;
    if (photo) phDark();                                   // a photo leaves softly too
    if (want == SV_MATRIX) matrixStart();
    else if (want == SV_PHOTO) phNext(true);
    else if (idleMode) drawIdle();
    if (photo) setBacklight(fullBacklight());
  }
  if (saver == SV_MATRIX) matrixFrame();
  if (saver != SV_PHOTO) return;
  struct tm t;
  if (phTap) {}
  else if (phMode == 2 && phStored() > 1 && millis() - phAt >= phSlots * BOTTOM_SWAP_MS && phMayStart()) phNext(false);
  else if (localTime(t) && t.tm_min != phMinute) phClock();
  if (!phTap) return;
  phTap = false;                                           // what loop() does for a tap on the photo
  svcHit(SV_TOUCH);
  wasTouched = true;
  exitIdle();
  pressedIdx = -99;
}

void idleTick() {
  static uint32_t last = 0;
  if (!idleMode || saver || millis() - last < 1000) return;
  last = millis();
  struct tm t;
  int m = localTime(t) ? t.tm_hour * 60 + t.tm_min : -2;
  if (m != idleShownMinute) drawIdleClock();
  if (weatherViewKey() != idleShownWeather) drawIdleWeather();
  else if (bottomViewKey() != idleShownBottom) drawIdleBottom();
  else if (idleShownBottom % 4 == 0) drawMusicCardProgress();
}

// ---------------- Audio player screen ----------------
//  +--------------------------------------------+
//  | < Deck                          Spotify     |
//  | +--------+  Song title in big letters       |
//  | | cover  |  (two lines)                     |
//  | | 96x96  |  Artist                          |
//  | +--------+  Album                           |
//  | 1:23 =============-------------------- 3:45 |
//  |   (vol-)   (|<)    ( > )    (>|)   (vol+)   |
//  +--------------------------------------------+
static const int PL_HDR = 28, PL_ART_X = 10, PL_ART_Y = 36, PL_TX = 116, PL_PROG_Y = 146, PL_BTN_Y = 202;
static const int PL_BTN_X[5] = {34, 97, 160, 223, 286};
enum { PB_VOLDN, PB_PREV, PB_PLAY, PB_NEXT, PB_VOLUP };

String fitText(const String& s, int maxW) {      // with the current font
  if (tft.textWidth(s) <= maxW) return s;
  String t = s;
  while (t.length() && tft.textWidth(t + "...") > maxW) t.remove(t.length() - 1);
  t.trim();
  return t + "...";
}
int wrapAt(const String& s, int maxW) {          // chars of s that fit on a line, cut at a space
  if (tft.textWidth(s) <= maxW) return s.length();
  int fit = 0, space = -1;
  for (int i = 1; i <= (int)s.length(); i++) {
    if (tft.textWidth(s.substring(0, i)) > maxW) break;
    fit = i;
    if (i < (int)s.length() && s[i] == ' ') space = i;
  }
  return space > 0 ? space : max(fit, 1);
}

// The cover from /art.raw at (x,y): D = ART (player) or ART_S (clock screen card)
bool drawArt(int x, int y, int D) {
  if (!artFile[0] || strcmp(artFile, track.art) != 0) return false;
  if (tft.away(x, y, D, D)) return true;                 // not on this tile: the file isn't read
  fs::File f = LittleFS.open("/art.raw", "r");
  if (!f || f.size() != ART_BYTES) { if (f) f.close(); return false; }
  if (D != ART) { D = ART_S; f.seek((size_t)ART * ART * 2); }
  uint16_t row[ART];
  for (int r = 0; r < D; r++) {
    f.read((uint8_t*)row, D * 2);
    tft.pushImage(x, y + r, D, 1, row);
  }
  f.close();
  return true;
}
void drawArtPlaceholder(int x, int y, int D, uint16_t bg) {
  tft.fillRoundRect(x, y, D, D, 8, CARD_BG);
  int s = D >= 56 ? ICON_L_SIZE : ICON_SIZE;
  if (s == ICON_L_SIZE) {
    // the 28px note drawn 2x: big enough for the 96px box
    loadIcon(I_music_note);
    tft.startWrite();
    pushIcon(x + (D - s) / 2, y + (D - s) / 2, s, TXT_DIM, Face::flat(CARD_BG));
    tft.endWrite();
  } else drawIcon(I_music_note, x + (D - s) / 2, y + (D - s) / 2, TXT_DIM, CARD_BG);
}

// Player background: the cover's tint behind the cover and the text, fading to black below.
static const int PL_FADE_Y = PL_PROG_Y - 12;
uint16_t plBg(int y) {
  uint16_t t = track.ok ? track.bg : 0;
  if (!t || y < PL_FADE_Y) return t;
  int k = 255 - (y - PL_FADE_Y) * 255 / (SCR_H - PL_FADE_Y);
  return mix(t, TFT_BLACK, constrain(k, 0, 255));
}
uint16_t plBgAt(uint16_t x, uint16_t y) { return plBg(y); }
void plClear(int x, int y, int w, int h) {
  for (int r = 0; r < h; r++) tft.drawFastHLine(x, y + r, w, plBg(y + r));
}

// The player's source as a bar tile (20 x 20, radius 4, like the logo): the source's own colour
// with its mark in the middle 12 x 12, white or the logo's ink, whichever reads on that colour.
// Fixed colours on every theme, like the neon badges. x, y: the tile's top-left.
struct SourceLook { const char* id; uint16_t col; bool darkInk; };
static const SourceLook SOURCES[] = {
  {"spotify", 0x1EAC, true},  {"youtube", 0xF800, false}, {"vlc", 0xFC40, false},   {"deezer", 0xA1DF, false},
  {"apple", 0xF969, false},   {"tidal", 0xFFFF, true},    {"soundcloud", 0xFAA0, false}, {"amazon", 0x269B, true},
  {"twitch", 0x923F, false},  {"netflix", 0xE042, false}, {"browser", 0x443E, false}, {"media", 0x03DA, false},
};
SourceLook sourceLook(const char* id) {
  for (const SourceLook& l : SOURCES) if (!strcmp(l.id, id)) return l;
  return {"other", 0x6B4D, false};
}
// an arc of a circle (centre cx, cy; radius r) from angle -t to t, 0 = straight up: 5 strokes
void arcShapes(float cx, float cy, float r, float t, float hw, uint16_t ink) {
  float px = cx + r * sinf(-t), py = cy - r * cosf(-t);
  for (int i = 1; i <= 5; i++) {
    float a = -t + 2 * t * i / 5, nx = cx + r * sinf(a), ny = cy - r * cosf(a);
    scn.line(px, py, nx, ny, hw, ink);
    px = nx; py = ny;
  }
}
void sourceShapes(int x, int y, const char* id) {
  SourceLook L = sourceLook(id);
  uint16_t ink = L.darkInk ? BAR_INK : TFT_WHITE;
  scn.box(x, y, BAR_ICON, BAR_ICON, BAR_R, L.col);
  const float gx = x + 4, gy = y + 4;                     // the 12 x 12 mark
  const uint8_t* g = nullptr;
  if (!strcmp(L.id, "spotify")) {                         // three arcs, widest on top
    arcShapes(gx + 6, gy + 15, 12, 0.43f, 1.0f, ink);
    arcShapes(gx + 6, gy + 15, 9, 0.47f, 0.9f, ink);
    arcShapes(gx + 6, gy + 15, 6, 0.52f, 0.8f, ink);
  } else if (!strcmp(L.id, "youtube")) {                  // the play triangle
    const float t[6] = {gx + 3.5f, gy + 2, gx + 10.5f, gy + 6, gx + 3.5f, gy + 10};
    scn.poly(t, 3, ink);
  } else if (!strcmp(L.id, "vlc")) {                      // the cone: two stripes, on its base
    const float c[8] = {gx + 4.5f, gy + 0.5f, gx + 7.5f, gy + 0.5f, gx + 10, gy + 9, gx + 2, gy + 9};
    scn.poly(c, 4, ink);
    scn.box(gx + 1, gy + 3, 10, 1.5f, 0, L.col);
    scn.box(gx + 1, gy + 6, 10, 1.5f, 0, L.col);
    scn.box(gx + 0.5f, gy + 9.5f, 11, 2.5f, 1, ink);
  } else if (!strcmp(L.id, "deezer")) {                   // equaliser bars
    const float h[4] = {4, 8, 6, 11};
    for (int i = 0; i < 4; i++) scn.box(gx + 0.5f + 3 * i, gy + 11.5f - h[i], 2, h[i], 0.5f, ink);
  } else if (!strcmp(L.id, "tidal")) {                    // four diamonds
    const float d[4][2] = {{2.5f, 4}, {6, 4}, {9.5f, 4}, {6, 7.5f}};
    for (auto& c : d) {
      const float q[8] = {gx + c[0], gy + c[1] - 1.7f, gx + c[0] + 1.7f, gy + c[1], gx + c[0], gy + c[1] + 1.7f,
                          gx + c[0] - 1.7f, gy + c[1]};
      scn.poly(q, 4, ink);
    }
  } else if (!strcmp(L.id, "soundcloud")) g = IS_cloud;
  else if (!strcmp(L.id, "twitch"))       g = IS_live_tv;
  else if (!strcmp(L.id, "netflix"))      g = IS_movie;
  else if (!strcmp(L.id, "browser"))      g = IS_language;
  else if (!strcmp(L.id, "media"))        g = IS_play_arrow;
  else                                    g = IS_music_note;   // apple, amazon, other
  if (g) scn.glyph(g, ICON_BAR_SIZE, x + 4, y + 4, ink);
}

void drawPlayerHeader() {
  tft.fillRect(0, 0, SCR_W, PL_HDR, BAR_BG);
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(TFT_WHITE, BAR_BG);
  int cx = 12, cy = PL_HDR / 2;                  // "<" chevron
  for (int d = 0; d < 2; d++) {
    tft.drawLine(cx + 5 + d, cy - 6, cx - 1 + d, cy, TFT_WHITE);
    tft.drawLine(cx - 1 + d, cy, cx + 5 + d, cy + 6, TFT_WHITE);
  }
  drawLogo(24, (PL_HDR - LOGO_S) / 2, LOGO_S, BAR_BG);   // back to NDeck
  tft.drawString("NDeck", 24 + LOGO_S + 6, cy);
  tft.setTextDatum(MR_DATUM);
  if (!track.ok) {
    tft.setTextColor(TXT_DIM, BAR_BG, false);
    tft.drawString("Audio player", SCR_W - 10, cy);
    return;
  }
  // right: the source's badge, its name left of it ("VLC", "YouTube - Brave")
  const int bx = SCR_W - 8 - BAR_ICON, by = (PL_HDR - BAR_ICON) / 2;
  scn.clear(BAR_BG);
  sourceShapes(bx, by, track.src);
  scn.draw(bx, by, BAR_ICON, BAR_ICON);
  tft.setTextColor(TFT_WHITE, BAR_BG, false);
  const int nameR = bx - 6, nameL = 24 + LOGO_S + 6 + tft.textWidth("NDeck") + 12;
  tft.drawString(fitText(track.app, nameR - nameL), nameR, cy);
}

void paintPlayerButton(int i, bool pressed) {
  int x = PL_BTN_X[i], y = PL_BTN_Y, r = i == PB_PLAY ? 27 : 22;
  uint16_t face = i == PB_PLAY ? (pressed ? 0x1C83 : OK_COL) : (pressed ? 0x4208 : mix(TFT_WHITE, plBg(y), 28));
  uint16_t fg = i == PB_PLAY ? TFT_BLACK : TFT_WHITE;
  plClear(x - 30, y - 30, 60, 60);
  tft.fillCircle(x, y, r, face);
  if (i == PB_PLAY && track.ok && track.playing) {       // pause: two bars
    tft.fillRoundRect(x - 9, y - 11, 6, 22, 2, fg);
    tft.fillRoundRect(x + 3, y - 11, 6, 22, 2, fg);
    return;
  }
  const uint8_t* ic = i == PB_VOLDN ? I_volume_down : i == PB_PREV ? I_skip_previous : i == PB_PLAY ? I_play_arrow
                    : i == PB_NEXT ? I_skip_next : I_volume_up;
  drawIcon(ic, x - ICON_SIZE / 2 + (i == PB_PLAY ? 1 : 0), y - ICON_SIZE / 2, fg, face);
}
void drawPlayerButton(int i, bool pressed = false) { offscreen(PL_BTN_X[i] - 30, PL_BTN_Y - 30, 60, 60, [=] { paintPlayerButton(i, pressed); }); }

void paintPlayerProgress() {
  const int x = 10, w = SCR_W - 20, y = PL_PROG_Y;
  plClear(0, y - 5, SCR_W, 29);
  if (!track.ok) return;
  int32_t p = trackPosNow();
  int fw = track.dur > 0 ? (int)((int64_t)w * p / track.dur) : 0;
  tft.fillRoundRect(x, y, w, 5, 2, mix(TFT_WHITE, plBg(y), 60));
  if (fw > 0) tft.fillRoundRect(x, y, max(fw, 5), 5, 2, OK_COL);
  if (track.dur > 0) tft.fillCircle(x + fw, y + 2, 5, TFT_WHITE);
  tft.setTextFont(2);
  tft.setTextColor(mix(TFT_WHITE, plBg(y + 12), 170), plBg(y + 12), false);   // no box: the fade shows through
  tft.setCallback(plBgAt);                                    // smooth edges blended with the fade's own row
  tft.setTextDatum(TL_DATUM);
  tft.drawString(mmss(p), x, y + 8);
  tft.setTextDatum(TR_DATUM);
  tft.drawString(track.dur > 0 ? mmss(track.dur) : String("live"), x + w, y + 8);
  tft.setCallback(nullptr);
}
void drawPlayerProgress() { offscreen(0, PL_PROG_Y - 5, SCR_W, 29, paintPlayerProgress); }

void paintPlayerTrack() {
  drawPlayerHeader();
  plClear(0, PL_HDR, SCR_W, PL_PROG_Y - 5 - PL_HDR);
  const int tw = SCR_W - PL_TX - 8;
  const uint16_t bg = plBg(PL_ART_Y), dim = track.bg ? mix(TFT_WHITE, bg, 175) : TXT_DIM;
  if (!track.ok) {
    drawArtPlaceholder(PL_ART_X, PL_ART_Y, ART, bg);
    tft.setTextDatum(TL_DATUM);
    tft.setTextFont(4);
    tft.setTextColor(TFT_WHITE, bg);
    bool noPc = trackHttp != 0 && trackHttp != 200;
    tft.drawString(noPc ? "PC not reachable" : trackHttp == 0 ? "Loading..." : "Nothing playing", PL_TX, PL_ART_Y + 4);
    tft.setTextFont(2);
    tft.setTextColor(dim, bg);
    // each line fits in tw: a longer one goes on at the screen's left edge
    static const char* const HINT[2][3] = {{"Play music in Spotify,", "Deezer, Apple Music,", "a browser..."},
                                           {"Start NUI.os", "(start_manager.bat)", "and sync"}};
    if (noPc || trackHttp == 200)
      for (int i = 0; i < 3; i++) tft.drawString(HINT[noPc][i], PL_TX, PL_ART_Y + 36 + i * 18);
  } else {
    if (!drawArt(PL_ART_X, PL_ART_Y, ART)) drawArtPlaceholder(PL_ART_X, PL_ART_Y, ART, bg);
    tft.setTextDatum(TL_DATUM);
    tft.setTextFont(4);
    tft.setTextColor(TFT_WHITE, bg);
    String t = track.t[0] ? String(track.t) : String("(no title)");
    int cut = wrapAt(t, tw);
    int y = PL_ART_Y;
    tft.drawString(t.substring(0, cut), PL_TX, y);
    String rest = t.substring(cut);
    rest.trim();
    if (rest.length()) { y += 25; tft.drawString(fitText(rest, tw), PL_TX, y); }
    y += 30;
    tft.setTextFont(2);
    tft.setTextColor(TFT_WHITE, bg);
    tft.drawString(fitText(track.a, tw), PL_TX, y);
    tft.setTextColor(dim, bg);
    if (track.al[0] && y + 18 < PL_PROG_Y - 8) tft.drawString(fitText(track.al, tw), PL_TX, y + 18);
    if (!track.playing) {
      tft.setTextColor(0xFD20, bg);
      tft.drawString("paused", PL_TX, PL_ART_Y + ART - 16);
    }
  }
  drawPlayerProgress();
  plClear(0, PL_PROG_Y + 24, SCR_W, SCR_H - (PL_PROG_Y + 24));   // the button row, gaps included
  for (int i = 0; i < 5; i++) drawPlayerButton(i);
}
void drawPlayerTrack() { if (playerMode) offscreen(0, 0, SCR_W, SCR_H, paintPlayerTrack); }

void drawPlayer() {
  pageOnScreen = false;
  drawPlayerTrack();
}

void enterPlayer() {
  if (lockMode || locked) return;
  playerMode = true;
  claudeMode = mktMode = prMode = false;
  netMode = aboutMode = inSettings = false;
  playerAuto = false;
  idleMode = false;
  inSettings = false;
  toastUntil = 0;
  dimmed = false;
  setBacklight(fullBacklight());
  trackDue = true;
  lastActivity = millis();
  drawPlayer();
}

void exitPlayer() {
  playerMode = false;
  lastActivity = millis();
  drawPage();
}

// Nothing playing (stopped, paused, no player or the PC is off) and nobody touching the player
// for this long: the clock & weather screen takes over. A short pause between songs doesn't count.
static const uint32_t PLAYER_QUIET_MS = 20000;
void playerTick() {                    // once a second: the progress bar moves
  static uint32_t last = 0, quietSince = 0;
  if (!playerMode) { quietSince = 0; return; }
  if (millis() - last < 1000) return;
  last = millis();
  if (track.ok && track.playing) drawPlayerProgress();
  if ((track.ok && track.playing) || trackHttp == 0) { quietSince = 0; return; }   // playing, or no answer yet
  if (!quietSince) quietSince = millis();
  if (millis() - quietSince > PLAYER_QUIET_MS && millis() - lastActivity > PLAYER_QUIET_MS) {
    quietSince = 0;
    playerAuto = false;
    playerMode = false;
    if (idleMinutes > 0) enterIdle();
    else exitPlayer();
  }
}

// Music playing and nobody used the deck for autoPlayerMin minutes: the player takes the screen
// (also over the clock screen).
void autoPlayerTick(bool touched) {
  if (!autoPlayerMin || playerMode || claudeMode || touched || pressedIdx >= 0 || macroPlaying()) return;
  if (!track.ok || !track.playing || millis() - trackAt > 30000) return;   // fresh news only
  if (millis() - lastActivity < (uint32_t)autoPlayerMin * 60000UL) return;
  Serial.println("Music playing: showing the player");
  enterPlayer();
  playerAuto = true;
}

// play / next / previous through Bluetooth (any player), or through the manager without it
volatile bool pcMediaBusy = false;
void pcMediaTask(void* arg) {
  String* url = (String*)arg;
  WiFiClient c;
  int code = httpOpen(c, "POST", *url, 4000, true);
  c.stop();
  Serial.printf("MEDIA %s -> %d\n", url->c_str(), code);
  svcHit(SV_PCMEDIA, code);
  delete url;
  pcMediaBusy = false;
  vTaskDelete(nullptr);
}
void playerCommand(int b) {
  if (ble.isConnected()) {
    switch (b) {
      case PB_VOLDN: ble.write(KEY_MEDIA_VOLUME_DOWN); svcHit(SV_BLE_MEDIA); break;
      case PB_VOLUP: ble.write(KEY_MEDIA_VOLUME_UP); svcHit(SV_BLE_MEDIA); break;
      case PB_PREV:  ble.write(KEY_MEDIA_PREVIOUS_TRACK); svcHit(SV_BLE_MEDIA); break;
      case PB_NEXT:  ble.write(KEY_MEDIA_NEXT_TRACK); svcHit(SV_BLE_MEDIA); break;
      case PB_PLAY:  ble.write(KEY_MEDIA_PLAY_PAUSE); svcHit(SV_BLE_MEDIA); break;
    }
  } else if (b == PB_VOLDN || b == PB_VOLUP || !pcUrl.length() || pcMediaBusy) {
    return;                            // volume needs Bluetooth
  } else {
    const char* cmd = b == PB_PREV ? "previous" : b == PB_NEXT ? "next" : "play_pause";
    String* url = new String(pcUrl + "/api/board/media/" + cmd + "/");
    pcMediaBusy = true;
    if (xTaskCreate(pcMediaTask, "pcmedia", 6144, url, 1, nullptr) != pdPASS) { delete url; pcMediaBusy = false; }
  }
  if (b == PB_PLAY && track.ok) {      // show the new state right away
    track.pos = trackPosNow();
    trackAt = millis();
    track.playing = !track.playing;
    trackVer++;
    drawPlayerTrack();
  }
  if (b != PB_VOLDN && b != PB_VOLUP) trackRefreshSoon();
}
int playerHit(int x, int y) {
  if (y < PL_HDR + 4) return -2;       // header: back to the deck
  if (y < PL_BTN_Y - 32) return -1;
  for (int i = 0; i < 5; i++) if (abs(x - PL_BTN_X[i]) <= 31) return i;
  return -1;
}

// The song on the clock screen (bottom row)
static const int MC_ART = 56;
static const int MCP_X = 4 + 8 + MC_ART + 8, MCP_Y = FC_Y + 50;
void paintMusicCardProgress() {
  const int x = MCP_X, w = SCR_W - 8 - x, y = MCP_Y;
  tft.fillRect(x, y - 1, w + 2, 14, CARD_BG);
  int32_t p = trackPosNow();
  int bw = w - 78;
  tft.fillRoundRect(x, y + 4, bw, 3, 1, 0x39E7);
  if (track.dur > 0) tft.fillRoundRect(x, y + 4, max(3, (int)((int64_t)bw * p / track.dur)), 3, 1, OK_COL);
  tft.setTextFont(1);
  tft.setTextDatum(TR_DATUM);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(mmss(p) + (track.dur > 0 ? " / " + mmss(track.dur) : String("")), x + w - 4, y + 2);
}void drawMusicCardProgress() {
  if (idleMode && bottomView() == BV_MUSIC) offscreen(MCP_X, MCP_Y - 1, SCR_W - 6 - MCP_X, 14, paintMusicCardProgress);
}

void drawMusicCard() {
  tft.fillRoundRect(4, FC_Y, SCR_W - 8, FC_H, 8, CARD_BG);
  const int ax = 4 + 5, ay = FC_Y + (FC_H - MC_ART) / 2;
  if (!drawArt(ax, ay, MC_ART)) drawArtPlaceholder(ax, ay, MC_ART, CARD_BG);
  const int x = ax + MC_ART + 10, w = SCR_W - 8 - x - 6;
  tft.setTextDatum(TL_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, CARD_BG, false);
  tft.drawString(fitText(track.t, w), x, FC_Y + 6);
  tft.setTextColor(TXT_DIM, CARD_BG, false);
  tft.drawString(fitText(String(track.a) + (track.app[0] ? String("  -  ") + track.app : String("")), w), x, FC_Y + 25);
  drawMusicCardProgress();
}

// ---------------- WiFi ----------------
String htmlEsc(const String& s);
String scanOptions;   // <option> list for the setup page, scanned once BEFORE the AP starts

// The ESP32 refuses to scan while it is connecting, and the library connects again after every failure: with its
// WiFi out of range the deck never found another one, and its setup network kept dropping out. So stop trying
// first; wifiTick then looks now and then and joins what it finds.
void staPause() {
  if (WiFi.status() == WL_CONNECTED || !(WiFi.getMode() & WIFI_MODE_STA)) return;
  WiFi.setAutoReconnect(false);
  WiFi.disconnect(false);
  delay(120);                                           // the radio needs a moment to stop
}

// Scanning makes the radio hop channels, which kicks phones off the setup AP,
// so we only scan while the AP is down and cache the result.
void scanNetworksCached() {
  if (WiFi.getMode() == WIFI_OFF) { WiFi.mode(WIFI_STA); wifiTxCap(); }
  staPause();
  int n = WiFi.scanNetworks(false, false);
  scanOptions = "";
  std::vector<String> seen;
  Serial.printf("WiFi scan: %d networks\n", n);
  for (int i = 0; i < n && seen.size() < 25; i++) {     // results are sorted strongest first
    String ssid = WiFi.SSID(i);
    if (ssid.isEmpty()) continue;                       // hidden network
    bool dup = false;
    for (auto& s : seen) if (s == ssid) { dup = true; break; }
    if (dup) continue;
    seen.push_back(ssid);
    int rssi = WiFi.RSSI(i);
    const char* bars = rssi > -60 ? "&#9679;&#9679;&#9679;" : rssi > -75 ? "&#9679;&#9679;&#9675;" : "&#9679;&#9675;&#9675;";
    scanOptions += "<option value=\"" + htmlEsc(ssid) + "\">" + htmlEsc(ssid) + "  " + bars +
                   (WiFi.encryptionType(i) == WIFI_AUTH_OPEN ? " (open)" : "") + "</option>";
    Serial.printf("  %-32s %4d dBm  ch %d\n", ssid.c_str(), rssi, WiFi.channel(i));
  }
  WiFi.scanDelete();
}

void startAP() {
  if (apActive) return;
  scanNetworksCached();
  WiFi.mode(staSsid.length() ? WIFI_AP_STA : WIFI_AP);
  bool ok = WiFi.softAP(AP_SSID, AP_PASSWORD, 1 /*channel*/, 0 /*visible*/, 2 /*max clients*/);
  wifiTxCap();
  delay(100);
  dns.start(53, "*", WiFi.softAPIP());       // captive portal: every name -> setup page
  apActive = ok;
  Serial.printf("Setup WiFi %s: SSID '%s'  password '%s'  -> http://%s\n", ok ? "started" : "FAILED",
                AP_SSID, AP_PASSWORD, WiFi.softAPIP().toString().c_str());
  if (inSettings) drawNetRow();
}

void netsAdd(const String& ssid, const String& pass);
// USB serial WiFi setup (tools/set_wifi.py):  WIFI {"ssid":"My WiFi","password":"secret"}
void makePassword();
void serialTick() {
  static String line;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c != '\n') { if (line.length() < 300) line += c; continue; }
    svcHit(SV_SERIAL);
    if (line.startsWith("WIFI ")) {
      JsonDocument d;
      if (deserializeJson(d, line.substring(5)) || !d["ssid"].is<const char*>()) {
        Serial.println("WIFI ERROR bad JSON");
      } else {
        netsAdd((const char*)d["ssid"], (const char*)(d["password"] | ""));
        prefs.putString("ssid", (const char*)d["ssid"]);
        prefs.putString("pass", (const char*)(d["password"] | ""));
        Serial.printf("WIFI SAVED '%s' - rebooting\n", (const char*)d["ssid"]);
        Serial.flush();
        delay(300);
        ESP.restart();
      }
    } else if (line == "WIFI?") {
      Serial.printf("WIFI STATUS ssid='%s' connected=%d ip=%s ap=%d\n", staSsid.c_str(),
                    wifiLevel > 0, WiFi.localIP().toString().c_str(), apActive);
    } else if (line == "STATE") {        // debug: what the background downloads are doing
      Serial.printf("STATE busy: weather=%d stocks=%d track=%d claude=%d lock=%d wallpaper=%d launch=%d quiet=%d | lock: locked=%d fails=%d last_ok=%lus ago http=%d | heap %u (largest %u) dram %u (largest %u, min %u) | wifiLevel %d | checks %u/%u, last %lus ago, pc '%s' \n",
                    (int)weatherBusy, (int)stocksBusy, (int)trackBusy, (int)claudeBusy, (int)lockBusy, (int)wpBusy, (int)launchBusy,
                    (int)netQuiet(), (int)locked, (int)lockFails, (unsigned long)((millis() - lockOkAt) / 1000), (int)lockHttp,
                    ESP.getFreeHeap(), ESP.getMaxAllocHeap(), (unsigned)heap_caps_get_free_size(MALLOC_CAP_8BIT), (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_8BIT), (unsigned)heap_caps_get_minimum_free_size(MALLOC_CAP_8BIT), wifiLevel,
                    (unsigned)lockStarts, (unsigned)lockEnds, (unsigned long)((millis() - lockLast) / 1000), pcUrl.c_str());
    } else if (line == "DMA0" || line == "DMA1") {
      dmaOk = line == "DMA1";
      Serial.printf("DMA %d\n", dmaOk);
    } else if (line == "TFTTEST") {      // time a full page redraw
      pageOnScreen = true;
      uint32_t t0 = micros();
      drawPage();
      Serial.printf("TFTTEST dma=%d page_redraw_us=%lu\n", dmaOk, micros() - t0);
    } else if (line == "INVERT 0" || line == "INVERT 1") {   // panel shows colours inverted? flip it
      tftInvert = line.endsWith("1");
      prefs.putUChar("invert", tftInvert);
      tft.invertDisplay(tftInvert);
      Serial.printf("INVERT %d (saved)\n", tftInvert);
    } else if (line == "ROTATE 0" || line == "ROTATE 180") {   // turn the screen (kept in flash)
      setScreenFlip(line.endsWith("180"));
      Serial.printf("ROTATE %d (saved)\n", screenFlip ? 180 : 0);
    } else if (line == "FLASH") {        // sent by tools/pio_flash_screen.py right before an upload
      flashWaitScreen();
    } else if (line == "FLASHTEST") {    // play both update screens (nothing is written)
      flashTestPending = true;
    } else if (line == "CLAUDE") {       // debug: open the Claude Code view
      enterClaude();
      Serial.println("CLAUDE shown");
    } else if (line == "PLAYER") {       // debug: open the audio player and say what it shows
      enterPlayer();
      Serial.printf("PLAYER shown: ok=%d playing=%d pos=%ld dur=%ld http=%d\n", (int)track.ok, (int)track.playing,
                    (long)trackPosNow(), (long)track.dur, (int)trackHttp);
    } else if (line == "PASSWORD") {     // debug: the bar's key (a new random password)
      if (!lockMode && !locked && !unlockPhase && !flashScreenOn) makePassword();
    } else if (line == "SOURCES") {      // debug: every player source badge, in a row on the header colour
      tft.fillRect(0, 0, SCR_W, 28, BAR_BG);
      int i = 0;
      for (const SourceLook& l : SOURCES) {
        scn.clear(BAR_BG);
        sourceShapes(4 + i * 24, 4, l.id);
        scn.draw(4 + i * 24, 4, BAR_ICON, BAR_ICON);
        i++;
      }
      Serial.println("SOURCES shown");
    } else if (line == "SDSCAN") {       // look for the microSD card now and print what it is
      sdProbe();
      Serial.printf("SD present=%d formatted=%d ndeck=%d type=%s fs=%s size=%llu total=%llu used=%llu\n", sdCard.present,
                    sdCard.mounted, sdCard.ndeck, sdTypeName(sdCard.type), sdFatName(sdCard.fat), sdCard.size, sdCard.total, sdCard.used);
      if (barShown()) drawBadges();
    } else if (line == "SDFORMAT YES") { // erase the microSD card: FAT32 + NDECK folder
      if (sdCard.present || sdProbe() || sdCard.present) sdCard.job = SDJ_FORMAT;
      else Serial.println("SD format: no card");
    } else if (line.startsWith("STORAGE")) {   // debug: the Storage screen ("STORAGE 2": the SD card tab)
      inSettings = false; aboutPage = line.endsWith("2") ? 2 : 1; aboutMode = true; drawAbout();
      Serial.println("STORAGE shown");
    } else if (line.startsWith("MKWATCH")) {   // debug: "MKWATCH 1" Watch, "MKWATCH 0" Trade
      mktWatch = line.endsWith("1"); prefs.putBool("mktWatch", mktWatch);
      Serial.println(mktWatch ? "MARKETS watch" : "MARKETS trade");
    } else if (line == "PROMPT") {      // debug: open the Prompt view
      enterPrompt();
      Serial.println("PROMPT shown");
    } else if (line.startsWith("MARKETS")) {   // debug: open the Markets view ("MARKETS 1": the second stock)
      enterMarkets(line.length() > 8 ? line.substring(8).toInt() : -1);
      Serial.println("MARKETS shown");
    } else if (line == "CLOCK") {        // debug: open the clock screen
      playerMode = claudeMode = mktMode = prMode = false;
      enterIdle();
      Serial.println("CLOCK shown");
    } else if (line.startsWith("PIXELS ")) {   // debug: colours read back from the panel, "PIXELS x y w h"
      int x, y, w, h;
      if (sscanf(line.c_str() + 7, "%d %d %d %d", &x, &y, &w, &h) == 4)
        for (int r = 0; r < h; r++) {
          Serial.printf("%3d:", y + r);
          for (int c = 0; c < w; c++) Serial.printf(" %04X", tft.readPixel(x + c, y + r));
          Serial.println();
        }
    } else if (line == "NETWORK") {      // debug: open the Network screen
      idleMode = playerMode = claudeMode = mktMode = prMode = false;
      enterNet();
      Serial.println("NETWORK shown");
    } else if (line == "SETTINGS") {     // debug: open the status screen
      idleMode = playerMode = claudeMode = mktMode = prMode = false;
      inSettings = true;
      drawSettings();
      Serial.println("SETTINGS shown");
    } else if (line.startsWith("PIX ")) {  // debug: colour of the pixel at x y, read back from the panel
      int x = line.substring(4).toInt(), y = line.substring(line.lastIndexOf(' ') + 1).toInt();
      uint16_t c = tft.readPixel(x, y);
      Serial.printf("PIX %d %d = 0x%04X  rgb(%d,%d,%d)\n", x, y, c, (c >> 11) << 3, ((c >> 5) & 63) << 2, (c & 31) << 3);
    } else if (line == "WIFI FORGET") {
      prefs.remove("ssid"); prefs.remove("pass");
      Serial.println("WIFI FORGOTTEN - rebooting");
      delay(300);
      ESP.restart();
    }
    line = "";
  }
}

void stopAP() {
  if (!apActive) return;
  dns.stop();
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  wifiTxCap();
  apActive = false;
  Serial.println("Setup WiFi stopped (connected to home network)");
}

volatile bool wifiNews = false;      // set by the WiFi driver's task: connected or lost
volatile bool wifiLeft = false;      // a connection, or a try at one, ended: join again
volatile uint8_t wifiWhy = 0;        // why it was lost last (wifi_err_reason_t)
uint32_t wifiDrops = 0, wifiGapMs = 0;   // since the start: how often, and how long the last one took to come back
void onWifi(arduino_event_id_t e, arduino_event_info_t i) {
  if (e == ARDUINO_EVENT_WIFI_STA_GOT_IP) { if (!bootWifi) bootWifi = millis(); wifiLeft = false; wifiNews = true; }
  else if (e == ARDUINO_EVENT_WIFI_STA_CONNECTED) { if (!bootLink) bootLink = millis(); }
  else if (e == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    if (wifiLevel > 0 && !wifiNews) wifiWhy = i.wifi_sta_disconnected.reason;
    wifiLeft = wifiNews = true;
  }
}

void startWifi() {
  WiFi.onEvent(onWifi);
  WiFi.persistent(false);
  WiFi.setHostname(DECK_HOSTNAME);
  if (staSsid.length()) {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(true);          // modem sleep is required for WiFi + BLE coexistence
    WiFi.setAutoReconnect(true);
    bootJoin = millis();
    WiFi.begin(staSsid.c_str(), staPass.c_str(), prefs.getUChar("chan", 0));   // the channel it was on is tried first
    wifiTxCap();
    staStart = millis();
    wifiLevel = 0;
    Serial.printf("Connecting to WiFi '%s'...\n", staSsid.c_str());
  } else {
    wifiLevel = -1;
    startAP();
  }
}

extern int netN;
extern uint32_t roamAt;
extern uint8_t scanFor;
void scanStart(uint8_t who);
void scanTick();
void wifiTick() {
  static uint32_t last = 0;
  bool news = wifiNews;                                  // the driver just connected or lost it: now, not at the next look
  if (!news && millis() - last < (wifiLevel > 0 ? 2000UL : 250UL)) return;
  wifiNews = false;
  last = millis();
  bool up = staSsid.length() && WiFi.status() == WL_CONNECTED;
  static bool wasUp = false;
  static uint32_t lostAt = 0;
  if (wasUp && !up) { staStart = lostAt = millis(); wifiDrops++; Serial.printf("WiFi lost (reason %d)\n", (int)wifiWhy); }
  if (!wasUp && up) {
    if (lostAt) wifiGapMs = millis() - lostAt;
    lockDue = true;                                      // ask NUI.os right away
    int ch = WiFi.channel();                             // the router's channel: the next start looks there first
    if (ch != prefs.getUChar("chan", 0)) prefs.putUChar("chan", ch);
  }
  wasUp = up;
  // The library doesn't join again after every kind of drop: when the router ends the connection
  // with "leaving" it takes it for our own wish. (While it is joining already the driver refuses this.)
  static uint32_t rejoinAt = 0;
  if (!up && !scanFor && staSsid.length() && WiFi.getAutoReconnect() && wifiLeft && millis() - staStart > 400 && millis() - rejoinAt > 1500) {
    rejoinAt = millis();
    wifiLeft = false;
    esp_wifi_connect();
  }
  int lvl = staSsid.length() == 0 ? -1 : (up ? rssiToLevel(WiFi.RSSI()) : 0);
  if (up) {
    if (!WiFi.getAutoReconnect()) WiFi.setAutoReconnect(true);
    static bool ntpStarted = false;
    if (!ntpStarted) {             // clock for the idle screen (UTC; local offset comes from the weather/manager)
      configTime(0, 0, "pool.ntp.org", "time.google.com");
      ntpStarted = true;
      svcHit(SV_NTP);
    }
    if (!mdnsStarted && MDNS.begin(DECK_HOSTNAME)) {
      MDNS.addService("http", "tcp", 80);
      mdnsStarted = true;
      svcHit(SV_MDNS);
    }
    if (apActive && !apManual) { stopAP(); if (inSettings) drawNetRow(); }   // setup network no longer needed
  } else if (!apActive && (staSsid.length() == 0 || millis() - staStart > 20000)) {
    startAP();                     // can't reach home WiFi -> open setup network
  }
  if (!up && staSsid.length() && millis() - staStart > 8000 && millis() - roamAt > (apActive ? 30000UL : 10000UL) &&
      !(apActive && WiFi.softAPgetStationNum())) {        // not while somebody uses the setup network
    roamAt = millis();             // lost for 8 s: look for it, or for another saved network
    scanStart(1);
  }
  scanTick();
  if (lvl != wifiLevel) {
    if (up && wifiLevel <= 0)
      Serial.printf("WiFi connected: %s  IP %s  http://%s.local\n", staSsid.c_str(),
                    WiFi.localIP().toString().c_str(), DECK_HOSTNAME);
    else if (!up && wifiLevel > 0) Serial.println("WiFi disconnected");
    wifiLevel = lvl;
    drawWifiIcon();
    if (inSettings) drawNetRow();
  }
}

// ---------------- HTTP API & setup page ----------------
//  GET  /                 setup page (WiFi) + status
//  POST /wifi             ssid, password            -> saves and reboots
//  GET  /api/info         status JSON (cpu, memory, storage, wifi, bluetooth, deck)
//  GET  /api/config       current config.json (404 if using built-in buttons)
//  POST /api/config       JSON body                 -> saves to flash, applies immediately
//  POST /api/config/upload  multipart file config.json -> same, streamed (needs less RAM)
//  DELETE /api/config     back to built-in buttons
//  POST /api/icons        multipart file upload     -> /icons/<filename>
//  POST /api/icons/bundle  multipart file: many icons, PackBits-packed (the manager's Optimize)
//  POST /api/icons/clear  delete all icons
//  POST /api/press        page, index               -> press a button remotely
//  POST /api/notify       text, c (b / s / i)       -> a message over the top bar (a Markets strategy's entry or exit)
//  POST /api/page         index                     -> show a page
//  POST /api/brightness   value (10..100)
//  POST /api/rotate       value (0 | 180): turn the screen
//  POST /api/idle         show the clock & weather screen now
//  POST /api/flashtest    play the firmware update screens (nothing is written)
//  POST /api/sd/format    erase the microSD card: FAT32 + an NDECK folder (sd.job in /api/info)
//  POST /api/sd/scan      look for the microSD card now
//  POST /api/markets      mode=watch|trade, i: open the Markets view on a clock screen stock
//  POST /api/network/reset  forget WiFi + Bluetooth pairings, restart in setup mode
//  GET|POST /api/networks  the saved WiFi networks (n, s0, p0...): joined by themselves when the WiFi is lost
//  POST /api/ble/forget   forget the paired PCs (Bluetooth)
// All /api POSTs and /wifi (unless sent over the setup AP) need header X-Api-Key.

void syncShow();
void syncHide();
bool viaAP() { return apActive && server.client().localIP() == WiFi.softAPIP(); }
bool authOk() {
  bool ok = viaAP() || server.header("X-Api-Key") == apiKey || server.arg("key") == apiKey;
  svcHit(SV_API, ok ? 200 : 401);
  // The manager is syncing (it starts with GET /api/icons) or changing something: the deck's own
  // downloads (weather, stocks, now playing, Claude, lock check) wait, so the sync has the RAM.
  // With them running, a new config didn't fit (NoMemory) and the deck fell back to its built-in keys.
  if (ok && (server.method() != HTTP_GET || server.uri() == "/api/icons")) netQuietUntil = millis() + 20000;
  const String& u = server.uri();                       // a sync's requests: the yellow sync tile
  if (ok && ((server.method() == HTTP_GET && u == "/api/icons") ||
             (server.method() == HTTP_POST && (u == "/api/icons" || u == "/api/icons/bundle" || u == "/api/icons/clear" ||
                                               u == "/api/config" || u == "/api/config/upload")))) syncShow();
  return ok;
}
bool requireAuth() {
  if (authOk()) return true;
  server.send(401, "application/json", "{\"error\":\"missing or wrong X-Api-Key\"}");
  return false;
}
void sendJson(int code, JsonDocument& d) {
  String out;
  serializeJson(d, out);
  server.send(code, "application/json", out);
}
void sendOk(const char* msg = "ok") {
  server.send(200, "application/json", String("{\"result\":\"") + msg + "\"}");
}
String htmlEsc(const String& s) {
  String o;
  for (char c : s) {
    if (c == '<') o += "&lt;"; else if (c == '>') o += "&gt;";
    else if (c == '&') o += "&amp;"; else if (c == '"') o += "&quot;"; else o += c;
  }
  return o;
}

void handleRoot() {
  svcHit(SV_WEB, 200);
  const String& opts = scanOptions;   // never scan here: it would disconnect the phone
  String st = wifiLevel > 0 ? "Connected to <b>" + htmlEsc(staSsid) + "</b> - " + WiFi.localIP().toString()
                            : String("Not connected to a home network");
  String h = F("<!doctype html><html><head><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width,initial-scale=1'><title>NDeck</title>"
    "<link rel=icon href=\"data:image/svg+xml," NDECK_SVG_URI "\">"
    "<style>body{font-family:system-ui,sans-serif;background:#111;color:#eee;max-width:420px;margin:24px auto;padding:0 16px}"
    "input,select,button,.btn{display:block;width:100%;box-sizing:border-box;padding:12px;margin:6px 0 14px;"
    "border-radius:8px;border:1px solid #444;background:#222;color:#eee;font-size:16px;text-align:left}"
    "button{background:#2e8b57;border:0;font-weight:600;text-align:center}"
    ".btn{text-align:center;text-decoration:none;background:#333}"
    ".card{background:#1c1c1c;border-radius:12px;padding:14px 16px;margin:14px 0}small{color:#999}"
    ".ver{display:inline-block;vertical-align:middle;margin-left:8px;padding:2px 9px;border-radius:20px;"
    "background:#2fdf30;color:#000;font-size:12px;font-weight:700}"
    ".logo{width:30px;height:30px;vertical-align:middle;margin-right:10px}</style></head><body>"
    "<h2><img class=logo alt='' src=\"data:image/svg+xml," NDECK_SVG_URI "\">NDeck<span class=ver title='Firmware version'>v" FW_VERSION "</span></h2><div class=card>");
  h += st + "<br><small>Bluetooth: " + String(ble.isConnected() ? "connected" : "not connected") +
       "</small></div>";
  h += F("<form method=post action=/wifi class=card><b>Connect to WiFi (2.4 GHz)</b><br><br>Network");
  if (opts.length()) {
    h += F("<select name=ssid_pick><option value=''>-- choose your network --</option>");
    h += opts;
    h += F("</select><small>Not in the list? Type its name:</small>");
  } else {
    h += F("<br><small>No scan results yet - type the network name or tap Rescan.</small>");
  }
  h += F("<input name=ssid placeholder='Network name (optional if chosen above)' autocomplete=off "
         "autocapitalize=none>Password<input name=password type=password>");
  if (!viaAP()) h += F("API key<input name=key placeholder='DECK_API_KEY from .env'>");
  h += F("<button>Save &amp; reboot</button></form>");
  if (apActive) h += F("<a class=btn href=/rescan>Rescan networks</a>");
  h += F("<small>Manage buttons with the Django manager (server/ folder).</small></body></html>");
  server.send(200, "text/html", h);
}

bool rescanRequested = false;
void handleRescan() {
  if (!requireAuth()) return;
  server.send(200, "text/html",
              "<meta name=viewport content='width=device-width'><meta http-equiv=refresh content='12;url=/'>"
              "<body style='font-family:sans-serif;background:#111;color:#eee;padding:20px'>"
              "<h3>Scanning for networks...</h3>The NDeck WiFi turns off for a few seconds. "
              "If your phone doesn't reconnect by itself, join <b>" AP_SSID "</b> again and open "
              "<b>http://192.168.4.1</b>.</body>");
  rescanRequested = true;      // done in loop() after this response is sent
}

void handleWifiSave() {
  if (!requireAuth()) return;
  String ssid = server.arg("ssid");
  ssid.trim();
  if (ssid.isEmpty()) ssid = server.arg("ssid_pick");   // typed name wins over the dropdown
  if (ssid.isEmpty()) {
    server.send(400, "text/html", "<meta name=viewport content='width=device-width'>"
                "<body style='font-family:sans-serif'><h3>Choose or type a network name.</h3>"
                "<a href=/>Back</a></body>");
    return;
  }
  netsAdd(ssid, server.arg("password"));
  prefs.putString("ssid", ssid);
  prefs.putString("pass", server.arg("password"));
  server.send(200, "text/html",
              "<meta name=viewport content='width=device-width'><body style='font-family:sans-serif'>"
              "<h3>Saved. Rebooting and connecting to " + htmlEsc(ssid) + "...</h3>"
              "Then open <b>http://" DECK_HOSTNAME ".local</b></body>");
  delay(800);
  ESP.restart();
}

// GET /api/services: what each service did (counts, when, last result) and the state of the radios.
// The manager adds the names and explanations (server/deck/services.py).
void handleServices() {
  JsonDocument d;
  uint32_t now = millis();
  d["uptime_ms"] = now;
  JsonObject w = d["wifi"].to<JsonObject>();
  w["connected"] = wifiLevel > 0;
  w["ssid_set"] = staSsid.length() > 0;
  w["rssi"] = wifiLevel > 0 ? WiFi.RSSI() : 0;
  w["ap"] = apActive;
  w["mdns"] = mdnsStarted;
  w["time_ok"] = time(nullptr) > 1600000000;
  JsonObject b = d["ble"].to<JsonObject>();
  b["connected"] = ble.isConnected();
  b["macro_playing"] = macroPlaying();
  bool pc = pcUrl.length() > 0;
  bool on[SV_COUNT] = {
    wifiLevel > 0, true, hasLocation, stocksOn, pc, pc, pc, pc,
    wifiLevel > 0, mdnsStarted, ble.isConnected(), ble.isConnected(), ble.isConnected(), macroPlaying(), true, true,
    claudeOn && pc, LOCK_ON && pc};
  JsonArray a = d["services"].to<JsonArray>();
  for (int i = 0; i < SV_COUNT; i++) {
    JsonObject o = a.add<JsonObject>();
    o["id"] = SV_IDS[i];
    o["on"] = on[i];
    o["n"] = svc[i].count;
    if (svc[i].at) o["ago_ms"] = now - svc[i].at;
    if (svc[i].code) o["code"] = svc[i].code;
  }
  String out;
  serializeJson(d, out);
  server.send(200, "application/json", out);
}

void handleInfo() {
  svcHit(SV_API, 200);
  JsonDocument d;
  d["name"] = "NDeck";
  d["firmware"] = FW_VERSION;
  d["ota_slot"] = otaSlotSize();            // > 0: it can be updated over WiFi
  d["tft_invert"] = tftInvert;
  JsonObject cpu = d["cpu"].to<JsonObject>();
  cpu["model"] = ESP.getChipModel();
  cpu["revision"] = ESP.getChipRevision();
  cpu["mhz"] = ESP.getCpuFreqMHz();
  cpu["cores"] = ESP.getChipCores();
  cpu["uptime_s"] = millis() / 1000;
  cpu["reset_reason"] = resetReasonName();
  JsonObject mem = d["memory"].to<JsonObject>();
  mem["heap_total"] = ESP.getHeapSize();
  mem["heap_free"] = ESP.getFreeHeap();
  mem["heap_min_free"] = ESP.getMinFreeHeap();
  mem["max_alloc"] = ESP.getMaxAllocHeap();
  JsonObject sto = d["storage"].to<JsonObject>();
  sto["flash_size"] = ESP.getFlashChipSize();
  sto["app_used"] = appUsed;
  sto["app_total"] = appTotal;
  sto["fs_used"] = fsOk ? LittleFS.usedBytes() : 0;
  sto["fs_total"] = fsOk ? LittleFS.totalBytes() : 0;
  uint32_t phBytes = 0;                            // photos on the standby screen: whole flash blocks
  for (int i = 0; i < phN; i++) if (ph[i].st == PH_STORED) phBytes += (ph[i].size + 8191) / 4096 * 4096;
  sto["photos"] = phStored();
  sto["photo_bytes"] = phBytes;
  JsonObject sdj = d["sd"].to<JsonObject>();       // the microSD card, as the last probe found it
  sdj["present"] = sdCard.present;
  sdj["formatted"] = sdCard.mounted;
  sdj["ndeck"] = sdCard.ndeck;
  sdj["type"] = sdTypeName(sdCard.type);
  sdj["fs"] = sdFatName(sdCard.fat);
  sdj["size"] = sdCard.size;
  sdj["total"] = sdCard.total;
  sdj["used"] = sdCard.used;
  static const char* const JOBS[] = {"idle", "queued", "formatting", "formatted", "failed"};
  sdj["job"] = JOBS[sdCard.job];
  sdj["error"] = sdCard.err;
  sdj["checked_s_ago"] = (millis() - sdCard.checked) / 1000;
  JsonObject w = d["wifi"].to<JsonObject>();
  w["connected"] = wifiLevel > 0;
  w["ssid"] = staSsid;
  w["tx_dbm"] = WiFi.getMode() != WIFI_OFF ? WiFi.getTxPower() / 4.0 : 0;   // the capped transmit power (wifiTxCap)
  w["ip"] = WiFi.localIP().toString();
  w["rssi"] = wifiLevel > 0 ? WiFi.RSSI() : 0;
  w["drops"] = wifiDrops;                               // since the start; why, and how long the last one took to come back
  w["drop_reason"] = (int)wifiWhy;
  w["back_ms"] = wifiGapMs;
  w["hostname"] = DECK_HOSTNAME ".local";
  w["setup_ap_active"] = apActive;
  w["setup_ap_ssid"] = AP_SSID;
  d["bluetooth"]["connected"] = ble.isConnected();
  d["bluetooth"]["paired"] = bondCount();
  JsonObject dk = d["deck"].to<JsonObject>();
  dk["pages"] = pages.size();
  dk["current_page"] = page;
  dk["source"] = customConfig ? "manager" : "built-in";
  dk["brightness"] = brightnessPct;
  dk["rotation"] = screenFlip ? 180 : 0;
  dk["draw_ms"] = offMs;                               // the last area put together off screen, and the longest one
  dk["draw_max_ms"] = offMaxMs;
  dk["nui_lost"] = lockLost;                           // times NUI.os stopped answering since the start
  JsonObject bt = dk["boot"].to<JsonObject>();         // ms after the start: logo, joining the WiFi, ready, joined, got an address, NUI.os answered, keys shown
  bt["logo"] = bootInit; bt["join"] = bootJoin; bt["ready"] = bootReady; bt["link"] = bootLink; bt["wifi"] = bootWifi; bt["nui"] = bootNui; bt["keys"] = bootKeys;
  dk["idle_screen"] = idleMode;
  dk["player_screen"] = playerMode;
  dk["claude_screen"] = claudeMode;
  dk["idle_minutes"] = idleMinutes;
  dk["pc_url"] = pcUrl;
  dk["locked"] = locked;
  dk["lock_screen"] = lockMode || lockNet;
  dk["wallpaper_keys"] = wpId[WP_KEYS];
  dk["wallpaper_clock"] = wpId[WP_CLOCK];
  JsonObject mu = d["music"].to<JsonObject>();
  mu["on_idle"] = musicOnIdle;
  mu["auto_player_minutes"] = autoPlayerMin;
  mu["ok"] = track.ok;
  mu["playing"] = track.playing;
  mu["title"] = track.t;
  mu["artist"] = track.a;
  mu["app"] = track.app;
  mu["last_http"] = (int)trackHttp;
  JsonObject wx = d["weather"].to<JsonObject>();
  wx["city"] = wCity;
  wx["ok"] = weather.ok;
  wx["last_http"] = (int)weatherHttp;
  if (weather.ok) { wx["temp"] = weather.temp; wx["code"] = weather.code; }
  JsonObject sk = d["stocks"].to<JsonObject>();
  sk["on"] = stocksOn;
  sk["last_http"] = (int)stocksHttp;
  sk["parse"] = stocksErr;
  JsonArray sl = sk["shown"].to<JsonArray>();
  for (int i = 0; i < stockCount; i++) sl.add(String(stocks[i].sym) + " " + String(stocks[i].price, 2));
  sendJson(200, d);
}

void applyNewConfig() {
  // icons are named after their content, so if nothing was uploaded and the pack has
  // every icon the new pages use, it is still valid (saves ~4 s per sync)
  if (iconsChanged || !packAttach()) packBuild();
  iconsChanged = false;
  pageOnScreen = false;                    // theme / page colour may have changed
  prefs.putBool("iconsOnly", iconsOnly);   // a sync sets the text on/off switch and theme too
  prefs.putUChar("theme", theme);
  ble.releaseAll();
  pressedIdx = -1;
  if (page >= (int)pages.size()) page = 0;
  redraw();
}

void handleConfigGet() {
  if (!fsOk || !LittleFS.exists("/config.json")) {
    server.send(404, "application/json", "{\"error\":\"using built-in buttons\"}");
    return;
  }
  fs::File f = LittleFS.open("/config.json", "r");
  server.streamFile(f, "application/json");
  f.close();
}

// Install /config.tmp as the new config. A weather or stock download in progress holds
// several KB of RAM, so wait for it to finish first (they time out after a few seconds).
void installConfigTmp() {
  for (uint32_t t0 = millis(); (weatherBusy || stocksBusy || launchBusy || trackBusy || claudeBusy || lockBusy || wpBusy) && millis() - t0 < 15000;) delay(20);
  Serial.printf("Parsing new config, free heap %u (largest %u)\n", ESP.getFreeHeap(), ESP.getMaxAllocHeap());
  String err;
  bool ok = false;
  for (int i = 0; i < 3 && !ok; i++) {
    if (i) { delay(300 * i); Serial.printf("New config: out of RAM, again (free %u, largest %u)\n", ESP.getFreeHeap(), ESP.getMaxAllocHeap()); }
    fs::File f = LittleFS.open("/config.tmp", "r");
    cfgLive = true;
    ok = parseConfig(f, err);
    cfgLive = false;
    f.close();
    if (!ok && err.indexOf("NoMemory") < 0) break;
  }
  syncHide();                        // the sync is over: the keys come back with the new config
  if (!ok) {
    LittleFS.remove("/config.tmp");
    Serial.println("New config rejected: " + err);
    loadConfig();                    // keep the previous config
    server.send(400, "application/json", "{\"error\":\"" + err + "\"}");
    return;
  }
  if (LittleFS.exists("/config.json")) LittleFS.remove("/config.json");
  LittleFS.rename("/config.tmp", "/config.json");
  applyNewConfig();
  Serial.printf("New config received: %d pages, free heap %u\n", (int)pages.size(), ESP.getFreeHeap());
  sendOk();
}

void handleConfigPost() {
  if (!requireAuth()) return;
  if (!fsOk) { server.send(500, "application/json", "{\"error\":\"filesystem not available\"}"); return; }
  {
    fs::File f = LittleFS.open("/config.tmp", "w");
    if (!f || f.print(server.arg("plain")) != server.arg("plain").length()) {
      if (f) f.close();
      server.send(500, "application/json", "{\"error\":\"could not store the config (flash full?)\"}");
      return;
    }
    f.close();
  }
  installConfigTmp();
}

// POST /api/config/upload (multipart file): the config is written to flash in small chunks
// and then parsed from the file, so it needs far less free RAM than POST /api/config.
fs::File cfgUpload;
bool cfgUploadOk = false, cfgUploadCut = false;     // cut: the upload stopped half way (lossy WiFi)
void handleConfigUpload() {
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    cfgUploadOk = authOk() && fsOk;
    cfgUploadCut = false;
    if (cfgUploadOk) phYield(49152);
    if (cfgUploadOk) cfgUpload = LittleFS.open("/config.tmp", "w");
    cfgUploadOk = cfgUploadOk && cfgUpload;
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (cfgUploadOk && cfgUpload.write(up.buf, up.currentSize) != up.currentSize) cfgUploadOk = false;
  } else if (up.status == UPLOAD_FILE_END || up.status == UPLOAD_FILE_ABORTED) {
    if (cfgUpload) cfgUpload.close();
    if (up.status == UPLOAD_FILE_ABORTED) { cfgUploadOk = false; cfgUploadCut = true; }
  }
}
void handleConfigUploadDone() {
  if (!authOk()) { server.send(401, "application/json", "{\"error\":\"missing or wrong X-Api-Key\"}"); return; }
  if (!cfgUploadOk) {
    if (fsOk) LittleFS.remove("/config.tmp");
    if (cfgUploadCut) { server.send(503, "application/json", "{\"error\":\"the upload was cut off: send it again\"}"); return; }
    server.send(500, "application/json", "{\"error\":\"could not store the config (flash full?)\"}");
    return;
  }
  cfgUploadOk = false;                                 // the next upload starts from scratch
  installConfigTmp();
}

void handleConfigDelete() {
  if (!requireAuth()) return;
  if (fsOk) LittleFS.remove("/config.json");
  loadBuiltin();
  applyNewConfig();
  sendOk("built-in buttons restored");
}

fs::File uploadFile;
bool uploadAuthorized = false;
void handleIconUpload() {
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    uploadAuthorized = authOk() && fsOk;
    if (!uploadAuthorized) return;
    String name = up.filename;
    int slash = name.lastIndexOf('/');
    if (slash >= 0) name = name.substring(slash + 1);
    String safe;
    for (char c : name) if (isalnum(c) || c == '.' || c == '_' || c == '-') safe += c;
    if (safe.isEmpty() || safe.length() > 24) { uploadAuthorized = false; return; }
    phYield(24576);
    uploadFile = LittleFS.open("/icons/" + safe, "w");
    iconsChanged = true;
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (uploadAuthorized && uploadFile) uploadFile.write(up.buf, up.currentSize);
  } else if (up.status == UPLOAD_FILE_END || up.status == UPLOAD_FILE_ABORTED) {
    if (uploadFile) uploadFile.close();
  }
}
void handleIconUploadDone() {
  if (!uploadAuthorized) {
    server.send(401, "application/json", "{\"error\":\"unauthorized, bad filename or no filesystem\"}");
    return;
  }
  sendOk();
}

void handleIconsClear() {
  if (!requireAuth()) return;
  std::vector<String> names;
  fs::File dir = LittleFS.open("/icons");
  if (dir && dir.isDirectory()) {
    for (fs::File f = dir.openNextFile(); f; f = dir.openNextFile()) {
      names.push_back(String("/icons/") + f.name());
      f.close();
    }
  }
  for (auto& n : names) LittleFS.remove(n);
  iconsChanged = true;
  sendOk();
}

// POST /api/icons/bundle (multipart file, sent by the manager when Optimize is on): every new icon
// in one upload instead of one request each. "NIB1", then per icon: name length (1 byte), name,
// size (4 bytes, little-endian) and the icon packed with PackBits (header n: n+1 bytes as they are
// if n < 128, the next byte 257-n times if n > 128). It is unpacked as it arrives, a few bytes at a
// time, so the files on flash are the same as the ones POST /api/icons writes.
enum IbState : uint8_t { IB_MAGIC, IB_NLEN, IB_NAME, IB_SIZE, IB_HDR, IB_LIT, IB_RUN };
IbState ibSt = IB_MAGIC;
bool ibOk = false, ibCut = false;
uint8_t ibPos = 0, ibNLen = 0, ibBuf[128];
uint16_t ibBn = 0;
int ibN = 0, ibCount = 0;
uint32_t ibLeft = 0;
char ibName[26];
fs::File ibFile;
String ibErr;

void ibFail(const char* why) {
  if (!ibOk) return;
  ibOk = false;
  ibErr = why;
  if (ibFile) { ibFile.close(); LittleFS.remove(String("/icons/") + ibName); }   // no half icon on flash
}
void ibPut(uint8_t c) {
  ibBuf[ibBn++] = c;
  bool last = --ibLeft == 0;
  if (ibBn == sizeof(ibBuf) || last) {
    if (ibFile.write(ibBuf, ibBn) != ibBn) { ibFail("could not store an icon (flash full?)"); return; }
    ibBn = 0;
  }
  if (last) { ibFile.close(); ibCount++; ibSt = IB_NLEN; }
}
void ibFeed(uint8_t c) {
  switch (ibSt) {
    case IB_MAGIC:
      if (c != (uint8_t)"NIB1"[ibPos]) { ibFail("not an icon bundle"); return; }
      if (++ibPos == 4) ibSt = IB_NLEN;
      break;
    case IB_NLEN:
      if (c == 0 || c > 24) { ibFail("bad icon name"); return; }
      ibNLen = c; ibPos = 0; ibSt = IB_NAME;
      break;
    case IB_NAME:
      if (!isalnum(c) && c != '.' && c != '_' && c != '-') { ibFail("bad icon name"); return; }
      ibName[ibPos++] = c;
      if (ibPos == ibNLen) { ibName[ibPos] = 0; ibPos = 0; ibLeft = 0; ibSt = IB_SIZE; }
      break;
    case IB_SIZE:
      ibLeft |= (uint32_t)c << (8 * ibPos);
      if (++ibPos < 4) break;
      if (ibLeft == 0 || ibLeft > 65536) { ibFail("bad icon size"); return; }
      phYield(24576);
      ibFile = LittleFS.open(String("/icons/") + ibName, "w");
      if (!ibFile) { ibFail("could not store an icon (flash full?)"); return; }
      iconsChanged = true;
      ibBn = 0; ibSt = IB_HDR;
      break;
    case IB_HDR:
      if (c < 128) { ibN = c + 1; ibSt = IB_LIT; }
      else if (c > 128) { ibN = 257 - c; ibSt = IB_RUN; }
      break;
    case IB_LIT:
      ibPut(c);
      if (ibSt == IB_LIT && --ibN == 0) ibSt = IB_HDR;
      break;
    case IB_RUN:
      while (ibN > 0 && ibSt == IB_RUN && ibOk) { ibN--; ibPut(c); }
      if (ibSt == IB_RUN) ibSt = IB_HDR;
      break;
  }
}
void handleIconBundle() {
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    ibOk = true; ibCut = false; ibErr = ""; ibSt = IB_MAGIC; ibPos = 0; ibCount = 0; ibBn = 0;
    if (!authOk() || !fsOk) { ibOk = false; ibErr = "unauthorized or no filesystem"; }
  } else if (up.status == UPLOAD_FILE_WRITE) {
    for (size_t i = 0; i < up.currentSize && ibOk; i++) ibFeed(up.buf[i]);
  } else if (up.status == UPLOAD_FILE_END || up.status == UPLOAD_FILE_ABORTED) {
    if (up.status == UPLOAD_FILE_ABORTED) { ibCut = ibOk; ibFail("the upload was cut off: send it again"); }
    else if (ibSt != IB_NLEN) ibFail("the bundle ends half way through an icon");
  }
}
void handleIconBundleDone() {
  if (!authOk()) { server.send(401, "application/json", "{\"error\":\"missing or wrong X-Api-Key\"}"); return; }
  if (!ibOk) { server.send(ibCut ? 503 : 400, "application/json", "{\"error\":\"" + ibErr + "\"}"); return; }
  Serial.printf("Icon bundle: %d icons\n", ibCount);
  JsonDocument d;
  d["result"] = "ok";
  d["icons"] = ibCount;
  sendJson(200, d);
}

// GET /api/icons -> {"icons":["name", ...], "cfg":"<hash>"}: what is stored, so a sync only sends
// new icons (and, with Optimize, no config the deck already has)
void handleIconList() {
  if (!requireAuth()) return;
  JsonDocument d;
  d["cfg"] = cfgHash;
  JsonArray a = d["icons"].to<JsonArray>();
  fs::File dir = LittleFS.open("/icons");
  if (dir && dir.isDirectory())
    for (fs::File f = dir.openNextFile(); f; f = dir.openNextFile()) { a.add(String(f.name())); f.close(); }
  sendJson(200, d);
}

// POST /api/icons/prune  keep=a.ic,b.ic,...  -> deletes every other icon file
void handleIconsPrune() {
  if (!requireAuth()) return;
  syncHide();                          // the last step of a sync
  String keep = "," + server.arg("keep") + ",";
  std::vector<String> gone;
  fs::File dir = LittleFS.open("/icons");
  if (dir && dir.isDirectory())
    for (fs::File f = dir.openNextFile(); f; f = dir.openNextFile()) {
      String n = f.name();
      f.close();
      if (keep.indexOf("," + n + ",") < 0) gone.push_back("/icons/" + n);
    }
  for (auto& n : gone) LittleFS.remove(n);
  JsonDocument d;
  d["removed"] = gone.size();
  sendJson(200, d);
}

bool refuseLocked() {
  if (!locked) return false;
  server.send(423, "application/json", "{\"error\":\"the deck is locked: log in to NUI.os\"}");
  return true;
}

void handlePress() {
  if (!requireAuth() || refuseLocked()) return;
  int pg = server.hasArg("page") ? server.arg("page").toInt() : page;
  int idx = server.arg("index").toInt();
  if (pg < 0 || pg >= (int)pages.size() || idx < 0 || idx > 11) {
    server.send(400, "application/json", "{\"error\":\"bad page/index\"}");
    return;
  }
  bool sent = runAction(pg, idx, false);
  // flash the key only while its page is what the deck shows: never over the clock, the player,
  // Claude, Markets, Prompts, a lock or a code screen (or a screen the key itself just opened)
  if (!inSettings && !deckHidden() && pg == page) {
    drawButton(idx, true); delay(120); drawButton(idx, false);
  }
  sendOk(sent ? "pressed" : "not sent (bluetooth not connected or empty button)");
}

void handlePage() {
  if (!requireAuth() || refuseLocked()) return;
  int idx = server.arg("index").toInt();
  if (idx < 0 || idx >= (int)pages.size()) { server.send(400, "application/json", "{\"error\":\"bad index\"}"); return; }
  page = idx;
  inSettings = false;
  idleMode = false;
  playerMode = claudeMode = mktMode = prMode = false;
  lastActivity = millis();
  drawPage();
  sendOk();
}

// POST /api/macro  {"macro": [[op, value], ...], "rep": 1}  -> play it now (test from the manager)
void handleMacro() {
  if (!requireAuth() || refuseLocked()) return;
  if (!ble.isConnected()) { server.send(409, "application/json", "{\"error\":\"Bluetooth is not connected to the PC\"}"); return; }
  JsonDocument doc;
  if (deserializeJson(doc, server.arg("plain"))) { server.send(400, "application/json", "{\"error\":\"bad JSON\"}"); return; }
  std::vector<uint32_t> steps;
  for (JsonArray st : doc["macro"].as<JsonArray>())
    steps.push_back(((uint32_t)(st[0] | 0) << 24) | ((uint32_t)(st[1] | 0) & 0xFFFFFF));
  if (steps.empty() || steps.size() > 600) { server.send(400, "application/json", "{\"error\":\"empty or too long\"}"); return; }
  macroStart(steps, constrain((int)(doc["rep"] | 1), 1, 50));
  sendOk("playing");
}

void handlePlayer() {
  if (!requireAuth() || refuseLocked()) return;
  enterPlayer();
  sendOk();
}

// POST /api/notify  text, c=b|s|i  -> a message over the top bar for 6 s: a Markets strategy's entry or exit
// (server/deck/strategies.py), green for a buy, red for a sell. While the clock, the player or another
// full-screen view shows, the newest one waits and shows when the deck's page is back.
String noteText;
uint16_t noteCol = TFT_NAVY;
void showNote() {
  if (!noteText.length() || deckHidden() || inSettings || toastUntil) return;
  showToast(noteText, noteCol);
  toastUntil = millis() + 6000;
  noteText = "";
}
void handleNotify() {
  if (!requireAuth()) return;
  String c = server.arg("c");
  noteText = server.arg("text").substring(0, 48);
  noteCol = c == "b" ? TFT_DARKGREEN : c == "s" ? TFT_MAROON : TFT_NAVY;
  showNote();
  sendOk(noteText.length() ? "waiting" : "shown");
}

// POST /api/claude  -> shows the Claude Code usage view
// POST /api/markets  mode=watch|trade, i=0..2 (which of the clock screen's stocks): open the Markets view
void handleMarkets() {
  if (!requireAuth() || refuseLocked()) return;
  String m = server.arg("mode");
  if (m == "watch" || m == "trade") { mktWatch = m == "watch"; prefs.putBool("mktWatch", mktWatch); }
  enterMarkets(server.hasArg("i") ? server.arg("i").toInt() : -1);
  sendOk();
}

void handleClaude() {
  if (!requireAuth() || refuseLocked()) return;
  enterClaude();
  sendOk();
}

void handleMonitor() {
  if (!requireAuth() || refuseLocked()) return;
  enterMonitor();
  sendOk();
}

// POST /api/network/reset  -> forgets the WiFi and Bluetooth pairings, restarts in setup mode
// GET/POST /api/networks: n, s0..s4, p0..p4 = this PC's saved WiFi networks (the manager's Network panel).
// Answers {"current", "connected", "saved": [names]}: never the passwords.
void handleNetworks() {
  if (!requireAuth()) return;
  if (server.method() == HTTP_POST) {
    int n = constrain(server.arg("n").toInt(), 0, NETS_MAX);
    netN = 0;
    for (int i = 0; i < n; i++) {
      String s = server.arg("s" + String(i));
      if (s.length() && s.length() <= 32) { netS[netN] = s; netP[netN++] = server.arg("p" + String(i)); }
    }
    netsSave();
  }
  JsonDocument d;
  d["current"] = staSsid;
  d["connected"] = wifiLevel > 0;
  JsonArray a = d["saved"].to<JsonArray>();
  for (int i = 0; i < netN; i++) a.add(netS[i]);
  sendJson(200, d);
}

// POST /api/ble/forget: forget the paired PCs (Bluetooth), so a new PC can pair with the deck
void handleBleForget() {
  if (!requireAuth()) return;
  forgetPairings();
  NimBLEDevice::startAdvertising();
  sendOk();
}

void handleNetworkReset() {
  if (!requireAuth()) return;
  sendOk();
  netResetPending = true;               // after the reply is out (netTick)
}

// POST /api/flashtest  -> plays the firmware update screens on the deck (nothing is written)
void handleFlashTest() {
  if (!requireAuth()) return;
  flashTestPending = true;
  sendOk();
}

// POST /api/sd/format: erase the microSD card and make it FAT (FAT32; FAT16 on small cards) with an NDECK folder. The loop does it
// (a few seconds): /api/info's sd.job goes queued -> formatting -> formatted / failed.
void handleSdFormat() {
  if (!requireAuth()) return;
  if (!sdCard.present) { server.send(409, "application/json", "{\"error\":\"no SD card\"}"); return; }
  if (sdCard.job == SDJ_FORMAT || sdCard.job == SDJ_FORMATTING) { server.send(409, "application/json", "{\"error\":\"already formatting\"}"); return; }
  sdCard.job = SDJ_FORMAT;
  sendOk();
}
// POST /api/sd/scan: look for the card now (it is also checked every 30 s while the deck is idle)
void handleSdScan() {
  if (!requireAuth()) return;
  sdNextProbe = 0;
  if (sdProbe() && barShown()) drawBadges();
  sendOk();
}

void handleIdle() {
  if (!requireAuth() || refuseLocked()) return;
  lastActivity = millis();             // asked for: while music plays, the player waits its minutes again
  enterIdle();
  sendOk();
}

void handleBrightness() {
  if (!requireAuth()) return;
  setBrightness(server.arg("value").toInt());
  if (inSettings) drawBrightness();
  sendOk();
}

// POST /api/rotate  value=0|180: the screen's way up (180: USB on the left)
void handleRotate() {
  if (!requireAuth()) return;
  int v = server.arg("value").toInt();
  if (v != 0 && v != 180) { server.send(400, "application/json", "{\"error\":\"value: 0 or 180\"}"); return; }
  setScreenFlip(v == 180);
  sendOk();
}

// ---------------- Lock: the deck works only while someone is logged in to NUI.os ----------------
//  [logo] NDeck                                   wifi  bt
//                      (red shield + padlock)
//   +--------------------------------------------------+
//   |                NDeck locked                       |
//   |             Log in to NUI.os to unlock            |
//   +--------------------------------------------------+
//            On your PC, open NUI.os / reset code
// The deck asks the manager (GET /api/board/lock/) every 0.7 s while locked, every 15 s while
// unlocked (3 s after a check that failed) and as soon as the WiFi is back; logging in or out, and
// NUI.os starting, also push the state (POST /api/lock). No answer for 45 s (manager closed, PC off,
// WiFi gone) locks it again. Unlocking (somebody logs in, or the deck starts) plays: the badge turns
// green and the padlock opens, then the keys fade in, about 2 s in all. After a lost connection the
// keys come at once.
volatile int lockHttp = 0;
String lockUrl, lockUser;
uint32_t lockLast = 0, lockOkAt = 0;
bool lockHeard = false;              // the manager has answered at least once since boot
volatile uint8_t lockFails = 0;      // lock checks in a row that got no answer
volatile uint32_t lockStarts = 0, lockEnds = 0;   // diagnostics (serial STATE)
char resetCode[8] = "", resetFor[17] = "";
uint32_t resetUntil = 0;
uint8_t unlockPhase = 0;              // 1 badge turns green, 2 hold, 3 fade out, 4 keys fade in
static const uint32_t UL_GREEN = 700, UL_HOLD = 1100, UL_FADE = 700, UL_IN = 300;   // ms: green at, hold until, the fades
uint32_t unlockAt = 0;
int lockInfoShown = -1;
// unlocked: a check every 15 s is only the fallback for a manager that went away (logging in
// and out reach the deck at once by POST /api/lock); each check costs ~8 KB of RAM for a moment
static const uint32_t LOCK_EVERY_LOCKED = 700, LOCK_EVERY = 15000, LOCK_EVERY_FAILED = 3000, LOCK_SILENT_MS = 45000;
static const uint8_t LOCK_FAILS = 3;
static const uint16_t LK_BG = 0x0861, LK_RED = 0xE249, LK_GREEN = 0x2DE9, LK_PINK = 0xFE18, LK_DIM = 0x9CF3;
static const int LK_BADGE_Y = 34, LK_BOX_Y = 112, LK_BOX_H = 58, LK_INFO_Y = 176;

// security badge: a shield (64 x 66 px, top at y) with a padlock, closed or open
void drawShield(int cx, int top, uint16_t col, bool open) {
  for (int y = 0; y < 66; y++) {
    int hw;
    if (y < 9) hw = 1 + 25 * y / 9;                     // the point at the top
    else if (y < 28) hw = 26;                           // straight sides
    else { float t = (y - 28) / 38.0f; hw = (int)(26 * sqrtf(1 - t * t)); }   // rounded bottom
    tft.drawFastHLine(cx - hw, top + y, 2 * hw + 1, col);
  }
  int sy = top + (open ? 20 : 27), by = top + 31;       // shackle centre, padlock body top
  tft.fillCircle(cx, sy, 10, TFT_WHITE);
  tft.fillCircle(cx, sy, 6, col);
  tft.fillRect(cx - 10, sy + 1, 21, 11, col);           // keep the upper half of the ring
  tft.fillRect(cx + 6, sy, 5, by - sy + 1, TFT_WHITE);  // right leg
  tft.fillRect(cx - 10, sy, 5, open ? 4 : by - sy + 1, TFT_WHITE);   // left leg: out of the body when open
  tft.fillRoundRect(cx - 13, by, 26, 19, 4, TFT_WHITE);
  tft.fillCircle(cx, by + 8, 3, col);                   // keyhole
  tft.fillRect(cx - 1, by + 9, 3, 6, col);
}

void drawLockBox(bool open) {
  uint16_t edge = open ? LK_GREEN : LK_RED, fill = mix(edge, LK_BG, 50);
  tft.fillRoundRect(14, LK_BOX_Y, SCR_W - 28, LK_BOX_H, 10, fill);
  tft.drawRoundRect(14, LK_BOX_Y, SCR_W - 28, LK_BOX_H, 10, edge);
  tft.drawRoundRect(15, LK_BOX_Y + 1, SCR_W - 30, LK_BOX_H - 2, 9, edge);
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(4);
  tft.setTextColor(TFT_WHITE, fill);
  tft.drawString(open ? "NDeck unlocked" : "NDeck locked", SCR_W / 2, LK_BOX_Y + 20);
  tft.setTextFont(2);
  tft.setTextColor(open ? 0xC7F8 : LK_PINK, fill);
  String l2 = open ? (lockUser.length() ? "Welcome, " + lockUser : String("Welcome back"))
                   : String("Log in to NUI.os to unlock");
  tft.drawString(fitText(l2, SCR_W - 44), SCR_W / 2, LK_BOX_Y + 43);
}

// Locked with no way to NUI.os (no WiFi, or another network than the PC's): "Choose WiFi" on the lock screen
// opens the network list, and nothing else. Without it such a deck could only be helped over USB or by NUI.os.
static const int LK_BTN_X = 80, LK_BTN_W = 160, LK_BTN_Y = LK_INFO_Y + 27, LK_BTN_H = 32;
static const uint32_t LOCK_NET_MS = 120000;             // nobody touches the list: back to the lock screen
bool lockJoining() { return wifiLevel <= 0 && staSsid.length() && millis() - staStart < 20000; }
bool lockWifiButton() {
  return lockMode && locked && !unlockPhase && !resetCode[0] && !lockJoining() &&
         (wifiLevel <= 0 || (lockHttp != 200 && lockHttp != 0));
}
void openLockWifi() {
  lockNet = true;
  lockMode = false;                                     // locked stays: no key, view or API call works
  netMode = true;
  netView = 1;
  pickN = -1;
  lastActivity = millis();
  scanStart(2);
  drawWifiPick();
}

int lockInfoKey() {
  if (resetCode[0]) return 1000 + (int)(resetCode[5] - '0');
  return (wifiLevel > 0 ? 1 : 0) + (pcUrl.length() ? 2 : 0) + (lockHttp == 200 ? 4 : 0) + (lockWifiButton() ? 8 : 0) +
         (lockJoining() ? 16 : 0);
}

void paintLockInfo() {
  tft.fillRect(0, LK_INFO_Y, SCR_W, SCR_H - LK_INFO_Y, LK_BG);
  tft.setTextDatum(MC_DATUM);
  if (resetCode[0]) {                                   // "forgot password": the code to type in the manager
    tft.fillRoundRect(46, LK_INFO_Y + 4, SCR_W - 92, 56, 10, CARD_BG);
    tft.setTextFont(2);
    tft.setTextColor(LK_DIM, CARD_BG);
    String who = String("Password reset code") + (resetFor[0] ? String(" for ") + resetFor : String(""));
    tft.drawString(fitText(who, SCR_W - 104), SCR_W / 2, LK_INFO_Y + 16);
    char shown[8];
    snprintf(shown, sizeof(shown), "%.3s %.3s", resetCode, resetCode + 3);
    tft.setTextFont(4);
    tft.setTextColor(0xFFE0, CARD_BG);
    tft.drawString(shown, SCR_W / 2, LK_INFO_Y + 41);
    return;
  }
  const char* a;
  const char* b;
  if (lockJoining())           { a = "Connecting to WiFi...";           b = staSsid.c_str(); }
  else if (wifiLevel <= 0)     { a = "No WiFi";                         b = "The deck must reach NUI.os"; }
  else if (!pcUrl.length())    { a = "Not set up yet";                  b = "Sync once from NUI.os on your PC"; }
  else if (lockHttp != 200 && lockHttp != 0)
                               { a = "NUI.os not reachable";     b = "Start it on your PC (start_manager.bat)"; }
  else                         { a = "On your PC, open NUI.os"; b = "and log in: the deck unlocks by itself"; }
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, LK_BG);
  if (lockWifiButton()) {
    tft.drawString(a, SCR_W / 2, LK_INFO_Y + 13);
    netArmed = NB_NONE;
    drawNetButton(NB_PICK, LK_BTN_X, LK_BTN_Y, LK_BTN_W, LK_BTN_H, "Choose WiFi");
    return;
  }
  tft.drawString(a, SCR_W / 2, LK_INFO_Y + 20);
  tft.setTextColor(LK_DIM, LK_BG);
  tft.drawString(fitText(b, SCR_W - 20), SCR_W / 2, LK_INFO_Y + 40);
}
void drawLockInfo() { if (offFirst) lockInfoShown = lockInfoKey(); offscreen(0, LK_INFO_Y, SCR_W, SCR_H - LK_INFO_Y, paintLockInfo); }

void paintLockScreen() {
  pageOnScreen = false;
  tft.fillScreen(LK_BG);
  tft.fillRect(0, 0, SCR_W, BAR_H, barBg());
  if (theme == TH_EINK) tft.drawFastHLine(0, BAR_H - 1, SCR_W, TFT_BLACK);
  drawBarLogo(8);
  tft.setTextFont(2);
  tft.setTextDatum(ML_DATUM);
  tft.setTextColor(barFg(), barBg());
  tft.drawString("NDeck", 34, BAR_H / 2);
  drawWifiIcon();
  drawBtIcon();
  drawShield(SCR_W / 2, LK_BADGE_Y, LK_RED, false);
  drawLockBox(false);
  drawLockInfo();
}
void drawLockScreen() { offscreen(0, 0, SCR_W, SCR_H, paintLockScreen); }

void enterLock() {
  lockMode = true;
  lockNet = false;
  if (prPass) { prPass = false; prText = prKeep; prKeep = ""; }   // a WiFi password being typed: gone
  idleMode = playerMode = claudeMode = netMode = aboutMode = inSettings = vaultCodeMode = vaultPadMode = pwMode = false;
  mktMode = prMode = false;                             // left on, they took the touches on the lock screen
  memset(pwText, 0, sizeof(pwText));                    // a password never waits behind the lock screen
  saver = SV_NONE;
  toastUntil = 0;
  dimmed = false;
  unlockPhase = 0;
  setBacklight(fullBacklight());
  drawLockScreen();
}

// Locked only because the manager went quiet (closed, restarting, the WiFi dropped a moment):
// when it answers again the keys come straight back, with no fade, so a short gap doesn't
// make the screen blink. A real logout, and a start of the deck, keep the unlock animation.
bool lockSilent = false;

void setLock(bool l, const char* why, bool silent = false) {
  if (!LOCK_ON || l == locked) return;
  locked = l;
  if (l) {
    lockSilent = silent;
    Serial.printf("Locked (%s)\n", why);
    macroStop();
    if (ble.isConnected()) ble.releaseAll();
    enterLock();
  } else {
    Serial.printf("Unlocked by %s\n", lockUser.c_str());
    if (!bootKeys) bootKeys = millis();
    if (lockNet) enterLock();                           // the network list closes first
    bool quiet = lockSilent;
    lockSilent = false;
    if (lockMode && quiet && !unlockPhase) {            // the manager is back: the keys, at once
      lockMode = false;
      pageOnScreen = false;
      setBacklight(fullBacklight());
      lastActivity = millis();
      drawPage();                                       // every key cell drawn whole: no clear, no blink
    } else if (lockMode) {                              // the unlock animation (unlockTick)
      unlockPhase = 1;
      unlockAt = millis();
      drawLockBox(true);
      tft.fillRect(0, LK_INFO_Y, SCR_W, SCR_H - LK_INFO_Y, LK_BG);
    }
  }
}

// ---------------- Vault (the manager's password vault, admins only) ----------------
// Two ways to open it, both with a random 6-digit code (5 minutes, 5 tries):
//  - by the PC: "Show a code on the deck" in the Vault tab. The lock state brings it (vc, vt s):
//    the code screen shows it, like the lock screen's reset code, to type in the Vault tab.
//  - by the deck: "Type a code on the deck". The lock state asks for the keypad (vk s): it opens
//    by itself, the code is on the PC, and the deck sends what is typed to POST /api/board/vault/.
// A tap on the app bar hides either screen. While a Vault is open (v=1) the green locker shows.
// Both use the lock screen's look: the shield (green: the Vault), its box and the code card.
uint32_t vaultShownSec = 0;
char vaultFor[17] = "";                                   // who asked (vu)
uint32_t vaultPadUntil = 0;                               // the keypad request ends
bool vaultPadWanted = false;                              // the manager asks for the keypad (vk > 0)
char padDigits[7] = "";
uint8_t padLen = 0;
String padMsg;                                            // under the slots: the result, or the time left
uint16_t padMsgCol = 0;
uint32_t padDoneAt = 0;                                   // opened: the keypad closes a moment later
int8_t padPressed = -1;

void vaultScreenTop(const char* title, const String& line) {     // app bar, shield, box: like the lock screen
  pageOnScreen = false;
  tft.fillScreen(LK_BG);
  drawSettingsHeader(vaultName());
  drawShield(SCR_W / 2, LK_BADGE_Y, LK_GREEN, false);
  uint16_t fill = mix(LK_GREEN, LK_BG, 50);
  tft.fillRoundRect(14, LK_BOX_Y, SCR_W - 28, LK_BOX_H, 10, fill);
  tft.drawRoundRect(14, LK_BOX_Y, SCR_W - 28, LK_BOX_H, 10, LK_GREEN);
  tft.drawRoundRect(15, LK_BOX_Y + 1, SCR_W - 30, LK_BOX_H - 2, 9, LK_GREEN);
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(4);
  tft.setTextColor(TFT_WHITE, fill);
  tft.drawString(title, SCR_W / 2, LK_BOX_Y + 20);
  tft.setTextFont(2);
  tft.setTextColor(0xC7F8, fill);
  tft.drawString(fitText(line, SCR_W - 44), SCR_W / 2, LK_BOX_Y + 43);
}

// the code card (the lock screen's reset code card): "Vault code for boss - 4:59", then 123 456
void drawVaultCodeLeft() {
  uint32_t left = vaultCode[0] && (int32_t)(vaultCodeUntil - millis()) > 0 ? (vaultCodeUntil - millis()) / 1000 : 0;
  vaultShownSec = left;
  char t[48];
  snprintf(t, sizeof(t), "%s code%s%s  -  %u:%02u", vaultName(), vaultFor[0] ? " for " : "", vaultFor, (unsigned)(left / 60), (unsigned)(left % 60));
  offscreen(52, LK_INFO_Y + 6, SCR_W - 104, 20, [&] {
    tft.fillRect(52, LK_INFO_Y + 6, SCR_W - 104, 20, CARD_BG);
    tft.setTextFont(2);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(left < 30 ? LK_RED : LK_DIM, CARD_BG, false);
    tft.drawString(fitText(t, SCR_W - 104), SCR_W / 2, LK_INFO_Y + 16);
  });
}
void drawVaultCode() {
  vaultScreenTop("NDeck Vault", "Type this code in the Vault tab on your PC");
  tft.fillRoundRect(46, LK_INFO_Y + 4, SCR_W - 92, 56, 10, CARD_BG);
  drawVaultCodeLeft();
  char shown[8];
  snprintf(shown, sizeof(shown), "%.3s %.3s", vaultCode, vaultCode + 3);
  tft.setTextFont(4);
  tft.setTextColor(0xFFE0, CARD_BG);
  tft.drawString(shown, SCR_W / 2, LK_INFO_Y + 41);
}

// The keypad: the shield and the slots on the left, 3 x 4 keys on the right (the lock screen's colours).
static const int KP_X = 164, KP_Y = BAR_H + 4, KP_W = 50, KP_H = 48, KP_G = 3;
static const char KP_KEYS[] = "123456789<0>";              // < delete, > OK
static const int PAD_CX = 80, PAD_SLOT_Y = 160;
void drawPadKey(int i, bool pressed = false) {
  int x = KP_X + (i % 3) * (KP_W + KP_G), y = KP_Y + (i / 3) * (KP_H + KP_G);
  char k = KP_KEYS[i];
  uint16_t fill = k == '>' ? (padLen == 6 ? LK_GREEN : mix(LK_GREEN, CARD_BG, 90)) : CARD_BG;
  if (pressed) fill = mix(TFT_WHITE, fill, 70);
  tft.fillRoundRect(x, y, KP_W, KP_H, 8, fill);
  int cx = x + KP_W / 2, cy = y + KP_H / 2;
  tft.setTextDatum(MC_DATUM);
  if (k == '<') {                                         // delete: a key with an x
    uint16_t c = padLen ? TFT_WHITE : LK_DIM;
    tft.fillTriangle(cx - 13, cy, cx - 5, cy - 8, cx - 5, cy + 8, c);
    tft.fillRect(cx - 5, cy - 8, 18, 17, c);
    for (int d = 0; d < 2; d++) {
      tft.drawLine(cx - 1 + d, cy - 4, cx + 7 + d, cy + 4, fill);
      tft.drawLine(cx + 7 + d, cy - 4, cx - 1 + d, cy + 4, fill);
    }
  } else if (k == '>') {
    tft.setTextFont(4);
    tft.setTextColor(TFT_WHITE, fill);
    tft.drawString("OK", cx, cy + 1);
  } else {
    char t[2] = {k, 0};
    tft.setTextFont(4);
    tft.setTextColor(TFT_WHITE, fill);
    tft.drawString(t, cx, cy + 1);
  }
}
void drawPadSlots() {
  int w = 20, g = 3, x0 = PAD_CX - (6 * w + 5 * g) / 2;
  tft.setTextFont(4);
  tft.setTextDatum(MC_DATUM);
  for (int i = 0; i < 6; i++) {
    int x = x0 + i * (w + g);
    bool next = i == padLen;
    tft.fillRoundRect(x, PAD_SLOT_Y, w, 28, 5, CARD_BG);
    if (next) tft.drawRoundRect(x, PAD_SLOT_Y, w, 28, 5, LK_GREEN);
    if (i < padLen) {
      char t[2] = {padDigits[i], 0};
      tft.setTextColor(0xFFE0, CARD_BG);                  // the code card's yellow
      tft.drawString(t, x + w / 2, PAD_SLOT_Y + 15);
    }
  }
}
void drawPadMsg() {
  if (!padMsg.length() || !padMsgCol) {                   // nothing to say: the time left
    uint32_t left = (int32_t)(vaultPadUntil - millis()) > 0 ? (vaultPadUntil - millis()) / 1000 : 0;
    vaultShownSec = left;
    char t[24];
    if (vaultPadWanted) snprintf(t, sizeof(t), "%u:%02u left", (unsigned)(left / 60), (unsigned)(left % 60));
    else strcpy(t, "Start on your PC");
    padMsg = t;
    padMsgCol = 0;
  }
  tft.setTextFont(2);
  tft.setTextDatum(MC_DATUM);
  tft.setTextPadding(156);
  tft.setTextColor(padMsgCol ? padMsgCol : LK_DIM, LK_BG);
  tft.drawString(fitText(padMsg, 156), PAD_CX, 212);
  tft.setTextPadding(0);
  if (!padMsgCol) padMsg = "";
}
void padSay(const String& msg, uint16_t col) { padMsg = msg; padMsgCol = col; drawPadMsg(); }
void drawVaultPad() {
  pageOnScreen = false;
  tft.fillScreen(LK_BG);
  drawSettingsHeader(vaultName());
  drawShield(PAD_CX, BAR_H + 6, LK_GREEN, false);
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, LK_BG);
  tft.drawString("Unlock the Vault", PAD_CX, 112);
  tft.setTextColor(0xC7F8, LK_BG);
  tft.drawString("Type the code shown", PAD_CX, 130);
  tft.drawString("on your PC", PAD_CX, 146);
  drawPadSlots();
  drawPadMsg();
  for (int i = 0; i < 12; i++) drawPadKey(i);
}

void vaultScreenOn() {                                    // what any Vault screen does first
  idleMode = playerMode = claudeMode = netMode = aboutMode = inSettings = pwMode = false;
  memset(pwText, 0, sizeof(pwText));
  saver = SV_NONE;
  toastUntil = 0;
  dimmed = false;
  setBacklight(fullBacklight());
  lastActivity = millis();
}
void enterVaultCode() {
  if (lockMode || locked || flashScreenOn) return;
  vaultScreenOn();
  vaultPadMode = false;
  vaultCodeMode = true;
  drawVaultCode();
}
void enterVaultPad() {
  if (lockMode || locked || flashScreenOn) return;
  vaultScreenOn();
  vaultCodeMode = false;
  vaultPadMode = true;
  padLen = 0;
  padDigits[0] = 0;
  padMsg = "";
  padMsgCol = 0;
  padDoneAt = 0;
  padPressed = -1;
  drawVaultPad();
}
void leaveVaultScreen() {
  if (!vaultCodeMode && !vaultPadMode) return;
  vaultCodeMode = vaultPadMode = false;
  lastActivity = millis();
  pageOnScreen = false;
  drawPage();
}
void leaveVaultCode() { if (vaultCodeMode) leaveVaultScreen(); }

void padSend() {                                          // the 6 digits go to the manager (launchTask)
  if (launchBusy) return;
  if (pcUrl.isEmpty() || wifiLevel <= 0) { padSay("Can't reach the PC", LK_RED); return; }
  launchBusy = true;
  launchKind = LK_VAULT;
  String* url = new String(pcUrl + "/api/board/vault/?code=" + padDigits);
  if (xTaskCreate(launchTask, "vault", 6144, url, 1, nullptr) != pdPASS) {
    delete url;
    launchBusy = false;
    launchKind = LK_APP;
    padSay("Busy - try again", LK_RED);
    return;
  }
  padSay("Checking...", 0xC7F8);
}
void vaultPadResult(int r) {                              // the manager's answer (launchFeedback)
  if (!vaultPadMode) return;
  if (r == 200) { padSay(String(vaultName()) + " open", LK_GREEN); padDoneAt = millis(); drawShield(PAD_CX, BAR_H + 6, LK_GREEN, true); return; }
  padLen = 0;
  padDigits[0] = 0;
  drawPadSlots();
  drawPadKey(9);
  drawPadKey(11);
  if (r == 400)      padSay("Wrong code - try again", LK_RED);
  else if (r == 403) padSay("Too many tries: start again", LK_RED);
  else if (r == 409) padSay("No code waiting: start on PC", LK_RED);
  else if (r == 401) padSay("PC refused: API keys differ", LK_RED);
  else if (r < 0)    padSay("PC not reachable", LK_RED);
  else               padSay("The PC said " + String(r), LK_RED);
}
void padTouch(int x, int y) {
  if (y < BAR_H) { if (x < 140) leaveVaultScreen(); return; }   // the app bar's arrow: hide it
  if (padDoneAt || x < KP_X || y < KP_Y) return;
  int c = (x - KP_X) / (KP_W + KP_G), r = (y - KP_Y) / (KP_H + KP_G);
  if (c > 2 || r > 3) return;
  int i = r * 3 + c;
  char k = KP_KEYS[i];
  padPressed = i;
  drawPadKey(i, true);
  if (launchBusy && launchKind == LK_VAULT) return;        // waiting for the answer
  if (padMsgCol) { padMsg = ""; padMsgCol = 0; drawPadMsg(); }
  if (k == '<') { if (padLen) padDigits[--padLen] = 0; }
  else if (k == '>') { if (padLen == 6) padSend(); return; }
  else if (padLen < 6) { padDigits[padLen++] = k; padDigits[padLen] = 0; }
  drawPadSlots();
  drawPadKey(9);
  drawPadKey(11);
  if (padLen == 6) padSend();                              // the 6th digit sends it
}
void padRelease() {
  if (padPressed >= 0 && vaultPadMode) drawPadKey(padPressed);
  padPressed = -1;
}

// Each code is a request with its own number (vn). A request is shown once, as soon as the deck
// can: not over the lock screen, the unlock animation or a firmware update (vaultTick tries again).
// Hidden with a tap, it stays hidden; a new code (a new number) shows again.
uint32_t vaultReq = 0, vaultReqShown = 0;
void vaultMaybeShow() {
  if (!vaultReq || vaultReq == vaultReqShown || lockMode || locked || unlockPhase || flashScreenOn) return;
  if (vaultCode[0]) enterVaultCode();
  else if (vaultPadWanted) enterVaultPad();
  else return;
  vaultReqShown = vaultReq;
  Serial.printf("vault: request %u on screen\n", (unsigned)vaultReq);
}
void vaultApply(bool on, const char* code, uint16_t ttl, uint16_t pad, const char* who, uint32_t req) {
  bool gone = !code[0] && vaultCode[0];
  strlcpy(vaultCode, code, sizeof(vaultCode));
  strlcpy(vaultFor, who, sizeof(vaultFor));
  vaultCodeUntil = code[0] ? millis() + (uint32_t)ttl * 1000UL : 0;
  bool padGone = !pad && vaultPadWanted;
  vaultReq = (code[0] || pad) ? req : 0;
  vaultPadWanted = pad > 0;
  vaultPadUntil = pad ? millis() + (uint32_t)pad * 1000UL : 0;
  if (on != vaultOn) {                                  // nothing on screen shows it: only the log
    vaultOn = on;
    Serial.printf("vault: %s\n", on ? "open" : "closed");
  }
  if (gone && !vaultPadWanted) leaveVaultCode();         // typed in (or expired)
  if (padGone && vaultPadMode && !padDoneAt) leaveVaultScreen();   // the request ended on the PC
  vaultMaybeShow();                                     // a new one: the code screen or the keypad
}
void vaultTick() {
  vaultMaybeShow();                                     // one that came while the deck couldn't show it
  if (vaultCodeMode) {
    lastActivity = millis();                            // no clock screen or player over the code
    if (!vaultCode[0] || (int32_t)(millis() - vaultCodeUntil) > 0) { vaultCode[0] = 0; leaveVaultCode(); return; }
    if ((vaultCodeUntil - millis()) / 1000 != vaultShownSec) drawVaultCodeLeft();
  } else if (vaultPadMode) {
    lastActivity = millis();
    if (padDoneAt) { if (millis() - padDoneAt > 1500) leaveVaultScreen(); return; }
    if (vaultPadWanted && (int32_t)(millis() - vaultPadUntil) > 0) { vaultPadWanted = false; padSay("The code expired", LK_RED); }
    uint32_t left = (int32_t)(vaultPadUntil - millis()) > 0 ? (vaultPadUntil - millis()) / 1000 : 0;
    if (!padMsgCol && vaultPadWanted && left != vaultShownSec) drawPadMsg();
  }
}

// ---------------- Generated password (the web panel's Password generator, passgen.py) ----------------
// The key in the bar makes one here (makePassword); the web panel's comes with
// POST /api/password  p=<8..15 characters> t=<seconds, 1..120>  -> the "Password" screen: the
// password in the code card's yellow, a countdown, and in the last 3 s it fades into the card.
// Then (or on a tap, or when the deck locks) it is wiped from memory and the keys come back.
static const uint32_t PW_FADE_MS = 3000;
uint32_t pwShownSec = 0;
uint8_t pwShownFade = 0;
bool pwFromPc = true;                                    // where it was made: what the screen says
void drawPwLeft() {
  uint32_t left = (int32_t)(pwUntil - millis()) > 0 ? (pwUntil - millis() + 999) / 1000 : 0;
  pwShownSec = left;
  char t[32];
  snprintf(t, sizeof(t), "Disappears in 0:%02u", (unsigned)left);
  tft.setTextFont(2);
  tft.setTextDatum(MC_DATUM);
  tft.setTextPadding(SCR_W - 60);
  tft.setTextColor(left <= 5 ? LK_RED : LK_DIM, LK_BG);
  tft.drawString(t, SCR_W / 2, 186);
  tft.setTextPadding(0);
}
void drawPwText(uint8_t fade) {                          // fade 0..255: 255 = gone into the card
  tft.setTextFont(4);
  tft.setTextDatum(MC_DATUM);
  tft.setTextPadding(SCR_W - 48);
  tft.setTextColor(mix(CARD_BG, 0xFFE0, fade), CARD_BG);
  tft.drawString(pwText, SCR_W / 2, 133);
  tft.setTextPadding(0);
  pwShownFade = fade;
}
void drawPassword() {
  pageOnScreen = false;
  tft.fillScreen(LK_BG);
  drawSettingsHeader("Password");
  tft.setTextDatum(MC_DATUM);
  tft.setTextFont(2);
  tft.setTextColor(TFT_WHITE, LK_BG);
  tft.drawString(pwFromPc ? "New password from your PC" : "New password from your deck", SCR_W / 2, 72);
  tft.setTextColor(0xC7F8, LK_BG);
  tft.drawString(pwFromPc ? "Copy it from the web panel" : "It shows only here", SCR_W / 2, 90);
  tft.fillRoundRect(20, 106, SCR_W - 40, 54, 10, CARD_BG);
  tft.drawRoundRect(20, 106, SCR_W - 40, 54, 10, LK_GREEN);
  drawPwText(0);
  drawPwLeft();
  tft.setTextColor(LK_DIM, LK_BG);
  tft.drawString("Tap to hide", SCR_W / 2, 214);
}
void leavePassword() {
  memset(pwText, 0, sizeof(pwText));
  pwUntil = 0;
  if (!pwMode) return;
  pwMode = false;
  lastActivity = millis();
  pageOnScreen = false;
  drawPage();
}
void enterPassword() {
  idleMode = playerMode = claudeMode = netMode = aboutMode = inSettings = vaultCodeMode = vaultPadMode = false;
  saver = SV_NONE;
  toastUntil = 0;
  dimmed = false;
  setBacklight(fullBacklight());
  lastActivity = millis();
  pwMode = true;
  drawPassword();
}
// The deck's own password, made like the manager's (passgen.py): the same characters, length and
// time, one of each kind at least. esp_random() is the chip's hardware random source, truly random
// while WiFi or Bluetooth is on (they always are). It is sent nowhere and logged nowhere.
static const char* const PW_KINDS[4] = {"abcdefghijkmnpqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789", "!@#$%&*?-_=+"};
static const int PW_LEN = 14, PW_SECONDS = 30;
uint32_t randomBelow(uint32_t n) {                      // 0..n-1, every one as likely
  uint32_t limit = UINT32_MAX - UINT32_MAX % n, v;
  do v = esp_random(); while (v >= limit);
  return v % n;
}
void makePassword() {
  int all = 0;
  for (const char* k : PW_KINDS) all += strlen(k);
  for (int i = 0; i < PW_LEN; i++) {
    if (i < 4) { pwText[i] = PW_KINDS[i][randomBelow(strlen(PW_KINDS[i]))]; continue; }   // one of each kind
    int c = randomBelow(all), k = 0;
    while (c >= (int)strlen(PW_KINDS[k])) c -= strlen(PW_KINDS[k++]);
    pwText[i] = PW_KINDS[k][c];
  }
  pwText[PW_LEN] = 0;
  for (int i = PW_LEN - 1; i > 0; i--) std::swap(pwText[i], pwText[randomBelow(i + 1)]);   // those four anywhere
  pwUntil = millis() + PW_SECONDS * 1000UL;
  pwFromPc = false;
  Serial.printf("password: made here, shown for %d s\n", PW_SECONDS);
  enterPassword();
}
void pwTick() {
  if (!pwMode) return;
  if (lockMode || flashScreenOn || playerMode || idleMode || claudeMode || netMode || aboutMode || inSettings
      || vaultCodeMode || vaultPadMode) {               // another screen took over (the PC opened the player...):
    pwMode = false;                                     // the password goes, without redrawing over it
    memset(pwText, 0, sizeof(pwText));
    return;
  }
  lastActivity = millis();                              // no clock screen or player over it
  int32_t left = (int32_t)(pwUntil - millis());
  if (left <= 0) { leavePassword(); return; }
  if ((uint32_t)(left + 999) / 1000 != pwShownSec) drawPwLeft();
  if ((uint32_t)left < PW_FADE_MS) {                    // the last seconds: into the card, a step at a time
    uint8_t fade = 255 - (uint32_t)left * 255 / PW_FADE_MS;
    if (fade >= pwShownFade + 16) drawPwText(fade);
  }
}
void handlePassword() {
  if (!requireAuth()) return;
  String p = server.arg("p");
  int t = server.arg("t").toInt();
  bool printable = p.length() >= 8 && p.length() < sizeof(pwText);
  for (size_t i = 0; printable && i < p.length(); i++) printable = p[i] > 32 && p[i] < 127;
  if (!printable || t < 1 || t > 120) {
    server.send(400, "application/json", "{\"error\":\"p: 8 to 15 printable characters, t: 1 to 120 s\"}");
    return;
  }
  if (lockMode || locked || unlockPhase || flashScreenOn) {
    server.send(409, "application/json", "{\"error\":\"the deck is locked or updating: nothing shown\"}");
    return;
  }
  strlcpy(pwText, p.c_str(), sizeof(pwText));
  pwUntil = millis() + (uint32_t)t * 1000UL;
  pwFromPc = true;
  Serial.printf("password: shown for %d s (from %s)\n", t, server.client().remoteIP().toString().c_str());
  sendOk("shown");
  enterPassword();
}

void geoApply(float la, float lo, uint32_t g);
void lockApply(const LockInfo& in) {
  lockOkAt = millis();
  geoApply(in.la, in.lo, in.l ? 0 : in.g);
  lockHeard = true;
  lockFails = 0;
  lockUser = in.u;
  if (in.os[0] && strcmp(pcOs, in.os)) {                 // (nothing comes while it is locked: the last one stays)
    strlcpy(pcOs, in.os, sizeof(pcOs));
    if (aboutMode && !aboutPage && !flashScreenOn) drawAbout();
  }
  if (in.a != appsOn) {
    appsOn = in.a;
    Serial.printf("apps: %s\n", appsOn == 'D' ? "web panel" : appsOn == 'P' ? "phone" : appsOn == 'B' ? "web panel + phone" : "none");
    drawAppsIcon();
  }
  bool codeChanged = strcmp(resetCode, in.c) != 0;
  strlcpy(resetCode, in.c, sizeof(resetCode));
  strlcpy(resetFor, in.cu, sizeof(resetFor));
  resetUntil = resetCode[0] ? millis() + (uint32_t)in.ct * 1000UL : 0;
  if (!bootNui) bootNui = millis();
  if (in.l) lockSilent = false;                         // nobody is logged in: the next unlock is a real one
  setLock(in.l, "the manager says nobody is logged in");
  if (codeChanged && lockMode && !unlockPhase) drawLockInfo();
  vaultKind = in.l ? 0 : in.vp;
  vaultApply(in.l ? false : in.v, in.l ? "" : in.vc, in.vt, in.l ? 0 : in.vk, in.vu, in.l ? 0 : in.vn);
  bool m = !in.l && in.m;
  if (m != musicOn) {
    musicOn = m;
    Serial.printf("music: %s\n", m ? "playing" : "stopped");
    if (!deckHidden() && !inSettings && !idleMode && !lockMode) drawBar();
  }
}

void lockTask(void*) {
  WiFiClient c;
  int code = httpOpen(c, "GET", lockUrl, 4000, true, locked ? 600 : 0);   // locked: an answer takes ~0.1 s; the first packet after joining is often lost, so ask again soon
  if (code == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, c)) {
      lockNew.l = (doc["l"] | 1) != 0;
      strlcpy(lockNew.u, doc["u"] | "", sizeof(lockNew.u));
      strlcpy(lockNew.c, doc["c"] | "", sizeof(lockNew.c));
      strlcpy(lockNew.cu, doc["cu"] | "", sizeof(lockNew.cu));
      lockNew.ct = doc["ct"] | 0;
      lockNew.a = ((const char*)(doc["a"] | ""))[0];
      lockNew.v = (doc["v"] | 0) != 0;
      strlcpy(lockNew.vc, doc["vc"] | "", sizeof(lockNew.vc));
      lockNew.vt = doc["vt"] | 0;
      lockNew.vk = doc["vk"] | 0;
      strlcpy(lockNew.vu, doc["vu"] | "", sizeof(lockNew.vu));
      lockNew.vn = doc["vn"] | 0;
      lockNew.m = (doc["m"] | 0) != 0;
      lockNew.vp = doc["vp"] | 0;
      lockNew.la = doc["la"] | 0.0f;
      lockNew.lo = doc["lo"] | 0.0f;
      lockNew.g = doc["g"] | 0;
      strlcpy(lockNew.os, doc["os"] | "", sizeof(lockNew.os));
      if (lockNew.l != locked) Serial.printf("lock: poll says l=%d u=%s\n", (int)lockNew.l, lockNew.u);
      lockReady = true;
    } else code = -2;
  }
  c.stop();
  if (code != 200) Serial.printf("lock: poll failed %d, heap %u (largest %u), wifi %d\n", code, ESP.getFreeHeap(), ESP.getMaxAllocHeap(), (int)WiFi.status());
  lockHttp = code;
  if (code != 200 && lockFails < 255) lockFails++;
  svcHit(SV_LOCK, code);
  lockEnds++;
  lockBusy = false;
  vTaskDelete(nullptr);
}

void unlockTick() {
  if (!unlockPhase) return;
  static uint32_t lastFrame = 0;
  uint32_t t = millis() - unlockAt;
  uint8_t full = fullBacklight();
  if (unlockPhase == 1) {                               // red -> green, the padlock opens halfway
    if (t < UL_GREEN && millis() - lastFrame < 40) return;
    lastFrame = millis();
    uint8_t k = t >= UL_GREEN ? 255 : t * 255 / UL_GREEN;
    drawShield(SCR_W / 2, LK_BADGE_Y, mix(LK_GREEN, LK_RED, k), t > UL_GREEN / 2);
    if (t >= UL_GREEN) unlockPhase = 2;
  } else if (unlockPhase == 2) {                        // a moment to see it green
    if (t >= UL_HOLD) unlockPhase = 3;
  } else if (unlockPhase == 3) {                        // fade out
    uint32_t f = t - UL_HOLD;
    if (f < UL_FADE) { setBacklight(full - (uint32_t)full * f / UL_FADE); return; }
    setBacklight(0);
    lockMode = false;
    pageOnScreen = false;
    unlockPhase = 4;                                    // drawPage must not see an animation running
    drawPage();
    unlockAt = millis() - (UL_HOLD + UL_FADE);
  } else if (unlockPhase == 4) {                        // the keys fade in
    uint32_t f = t - (UL_HOLD + UL_FADE);
    if (f < UL_IN) { setBacklight((uint32_t)full * f / UL_IN); return; }
    setBacklight(full);
    unlockPhase = 0;
    lastActivity = millis();
  }
}

void lockTick() {
  if (!LOCK_ON) return;
  if (lockReady && !lockBusy) { lockReady = false; lockApply(lockNew); }
  unlockTick();
  if (resetCode[0] && (int32_t)(millis() - resetUntil) > 0) {   // the code expired
    resetCode[0] = 0;
    if (lockMode && !unlockPhase) drawLockInfo();
  }
  if (lockNet && millis() - lastActivity > LOCK_NET_MS) enterLock();
  if (lockMode && !unlockPhase && lockInfoKey() != lockInfoShown) drawLockInfo();
  if (netQuiet() && !locked) { lockOkAt = millis(); return; }   // a sync or a wallpaper download is running
  if (netQuiet() && wpBusy) return;                    // (locked: it asks, but not next to the wallpaper download)
  // the manager stopped answering (closed, PC off, WiFi gone): lock. Only checks that really
  // failed count: a check that waited for its turn behind a slow download proves nothing.
  if (!locked && lockHeard && lockFails >= LOCK_FAILS && millis() - lockOkAt > LOCK_SILENT_MS && pcUrl.length()) {
    lockUser = "";
    appsOn = 0;                                        // no manager, no apps
    vaultApply(false, "", 0, 0, "", 0);                // no manager, no Vault
    Serial.printf("lock: no answer from the manager for %lu ms (last http %d)\n", (unsigned long)(millis() - lockOkAt), lockHttp);
    lockLost++;
    setLock(true, "NUI.os stopped answering", true);
  }
  if (!pcUrl.length() || wifiLevel <= 0 || lockBusy || weatherBusy || stocksBusy || trackBusy || claudeBusy || monBusy) return;
  if (!lockDue && millis() - lockLast < (locked ? LOCK_EVERY_LOCKED : lockFails ? LOCK_EVERY_FAILED : LOCK_EVERY)) return;
  lockDue = false;
  // with the deck's memory (8-bit heap), WiFi signal, uptime, chip temperature and Bluetooth, for the Monitor
  lockUrl = pcUrl + "/api/board/lock/?fw=" FW_VERSION "&ota=" + String(otaSlotSize() ? 1 : 0)
          + "&hp=" + String((unsigned)heap_caps_get_free_size(MALLOC_CAP_8BIT)) + "&hs=" + String((unsigned)heap_caps_get_total_size(MALLOC_CAP_8BIT))
          + "&rs=" + String(WiFi.RSSI()) + "&up=" + String(millis() / 1000) + "&tc=" + String((int)(temperatureRead() * 10))
          + "&bt=" + String(ble.isConnected() ? 1 : 0) + "&fs=" + String(flashPct());
  lockLast = millis();
  lockBusy = true;
  lockStarts++;
  if (xTaskCreate(lockTask, "lock", 5120, nullptr, 1, nullptr) != pdPASS) lockBusy = false;
}

// POST /api/lock  l=0|1 u=<user> c=<reset code> cu=<its user> ct=<seconds> a=D|P|B
//                 v=0|1 (a Vault is open) vc=<Vault code> vt=<its seconds> vk=<keypad seconds> vu=<who> vn=<request>
//                 (the manager, on login/logout, Vault codes...)
void handleLock() {
  if (!requireAuth()) return;
  String pc = server.arg("pc");                         // the PC's address now: after a WiFi change it moved
  if (pc.startsWith("http://") && pc.length() < 80 && pc != pcUrl) {
    Serial.printf("PC now at %s\n", pc.c_str());
    pcUrl = pc;
    prefs.putString("pc", pc);                          // kept: after a restart the deck asks there at once
    prefs.putString("pcFor", cfgPc);
  }
  LockInfo in;
  in.l = server.arg("l") != "0";
  strlcpy(in.u, server.arg("u").c_str(), sizeof(in.u));
  strlcpy(in.c, server.arg("c").c_str(), sizeof(in.c));
  strlcpy(in.cu, server.arg("cu").c_str(), sizeof(in.cu));
  in.ct = server.arg("ct").toInt();
  in.a = server.arg("a")[0];
  in.v = server.arg("v") == "1";
  strlcpy(in.vc, server.arg("vc").c_str(), sizeof(in.vc));
  in.vt = server.arg("vt").toInt();
  in.vk = server.arg("vk").toInt();
  strlcpy(in.vu, server.arg("vu").c_str(), sizeof(in.vu));
  in.vn = server.arg("vn").toInt();
  in.m = server.arg("m") == "1";
  in.vp = server.arg("vp").toInt();
  in.la = server.arg("la").toFloat();
  in.lo = server.arg("lo").toFloat();
  in.g = server.arg("g").toInt();
  strlcpy(in.os, server.arg("os").c_str(), sizeof(in.os));
  Serial.printf("lock: pushed by %s: l=%s u=%s\n", server.client().remoteIP().toString().c_str(), server.arg("l").c_str(), in.u);
  sendOk(in.l ? "locked" : "unlocked");
  lockApply(in);
}

// ---------------- Wallpaper download (the deck fetches it from the manager) ----------------
// A sync tells the deck which pictures it should have ("wp": {"keys": "<id>", "clock": "<id>"},
// "" = none). When one differs from what is on flash, a background task downloads it:
//   GET <pcUrl>/api/board/wallpaper/<slot>/?id=<id>&from=N&len=M  ->  that part of the 153,600 bytes
// into /wp.tmp, 512 bytes at a time, like the album cover. The deck reads at its own pace: while
// it writes to flash it doesn't read, and TCP makes the manager wait. (Receiving it as an upload
// through the web server ran the deck out of memory.) Only a complete file replaces the old one.
// GET /api/wallpaper  ->  {"keys": "<id>", "clock": "<id>", "want_keys": ..., "want_clock": ...,
//                          "busy": bool, "got": bytes so far, "fails": n, "free": bytes}
static const char* WP_TMP = "/wp.tmp";
static const char* WP_TMP_ID = "/wp.tmpid";
static const uint8_t WP_MAX_FAILS = 10;
static const uint32_t WP_RETRY_MS = 15000, WP_STALL_MS = 3000, WP_CHUNK = 16384;
static const uint8_t WP_MAX_MISSES = 20;
String wpWant[2];                     // the ids the last sync asked for
bool wpWantKnown = false;             // a config without "wp" (older manager) changes nothing
volatile bool wpBusy = false, wpReady = false;
volatile uint32_t wpGot = 0;          // bytes downloaded so far (for /api/wallpaper)
volatile int wpHttp = 0;
uint8_t wpFails = 0, wpTaskSlot = 0;
uint32_t wpRetryAt = 0, wpTaskSize = 0;
String wpTaskUrl, wpTaskId;

// Downloaded in chunks (?from=N&len=WP_CHUNK) and resumable: on a busy or lossy WiFi (and the
// deck's modem sleep, needed next to Bluetooth) a long transfer stalls now and then. A chunk that
// stalls for WP_STALL_MS is cut and asked for again from the byte where it stopped. What arrived
// stays in /wp.tmp (named in /wp.tmpid), so a later try, even after a restart, goes on from there.
uint32_t wpTmpHave(const String& id) {                  // bytes of this picture already in /wp.tmp
  if (!LittleFS.exists(WP_TMP) || !LittleFS.exists(WP_TMP_ID)) return 0;
  fs::File i = LittleFS.open(WP_TMP_ID, "r");
  String have = i ? i.readString() : String();
  if (i) i.close();
  have.trim();
  if (have != id) return 0;
  fs::File f = LittleFS.open(WP_TMP, "r");
  uint32_t n = f ? f.size() : 0;
  if (f) f.close();
  return n <= wpTaskSize ? n : 0;
}

void wpTask(void*) {
  uint32_t total = wpTmpHave(wpTaskId), t0 = millis();
  fs::File f;
  if (total) f = LittleFS.open(WP_TMP, "a");
  else {
    fs::File i = LittleFS.open(WP_TMP_ID, "w");
    if (i) { i.print(wpTaskId); i.close(); }
    f = LittleFS.open(WP_TMP, "w");
  }
  uint8_t buf[512];
  uint8_t misses = 0;                                   // chunks in a row that brought nothing
  int code = f ? 200 : -4;
  uint32_t first = total;
  wpGot = total;
  while (code == 200 && total < wpTaskSize && misses < WP_MAX_MISSES) {
    netQuietUntil = millis() + 20000;                   // the heavy downloads keep waiting
    uint32_t want = min<uint32_t>(WP_CHUNK, wpTaskSize - total), got = 0;
    WiFiClient c;
    int r = httpOpen(c, "GET", wpTaskUrl + "&from=" + String(total) + "&len=" + String(want), 5000, true);
    if (r == 200) {
      uint32_t last = millis();
      while (got < want && millis() - last < WP_STALL_MS) {
        int n = c.read(buf, min<uint32_t>(sizeof(buf), want - got));
        if (n > 0) {
          if (f.write(buf, n) != (size_t)n) { r = -4; break; }   // flash full
          got += n;
          last = millis();
        } else if (!c.connected() && !c.available()) break;
        else delay(5);
      }
    } else if (r == 401 || r == 404 || r == 409) {
      code = r;                                         // not ours / gone / changed: stop
    }
    c.stop();
    if (r == -4) code = -4;
    total += got;
    wpGot = total;
    misses = got ? 0 : misses + 1;
    if (got < want && code == 200) delay(500);          // stalled or failed: ask again from here
  }
  if (f) f.close();
  bool ok = code == 200 && total == wpTaskSize;
  if (code == 200 && total < wpTaskSize) code = -3;       // gave up for now: the next try goes on
  if (code == 409 || code == 404 || code == -4) { LittleFS.remove(WP_TMP); LittleFS.remove(WP_TMP_ID); }
  Serial.printf("Wallpaper download: %u of %u bytes (%u now) in %lu ms (%d)\n", total, wpTaskSize, total - first,
                (unsigned long)(millis() - t0), code);
  wpHttp = ok ? 200 : code;
  wpReady = ok;
  wpBusy = false;
  vTaskDelete(nullptr);
}

void wpStore(int s, bool fromTmp) {                     // main loop only: nobody draws meanwhile
  if (wpFile[s]) wpFile[s].close();
  LittleFS.remove(WP_FILE[s]);
  LittleFS.remove(WP_IDF[s]);
  LittleFS.remove(WP_TMP_ID);
  if (fromTmp && LittleFS.rename(WP_TMP, WP_FILE[s])) {
    fs::File i = LittleFS.open(WP_IDF[s], "w");
    if (i) { i.print(wpWant[s]); i.close(); }
  }
  wpLoad();
  wpDirty = true;
}

// a photo that arrived gets its own name, if the last sync still wants it
void phKeep() {
  LittleFS.remove(WP_TMP_ID);
  for (int i = 0; i < phN; i++)
    if (wpTaskId == ph[i].id && LittleFS.rename(WP_TMP, phPath(i))) { ph[i].st = PH_STORED; return; }
  LittleFS.remove(WP_TMP);
}

// ---------------- Firmware update over WiFi ----------------
// The manager builds the firmware from the project on the PC (with its .env) and asks:
//   POST /api/ota  v=<version> size=<bytes> md5=<hex>   (X-Api-Key)
// The deck then downloads it from <pcUrl>/api/board/firmware/?v=<version>&from=N&len=M in chunks,
// like a wallpaper (a stalled chunk is asked for again from where it stopped), and writes it into
// its other app slot (partitions_ota.csv: two slots of 1.5 MB). Only a complete image whose MD5
// matches is made the one to start; the deck restarts into it. Anything else leaves the running
// firmware as it is. While it runs, the screen shows the progress and nothing else happens.
//   GET /api/ota  ->  {"busy", "got", "size", "code", "error", "version", "slot"}
volatile bool otaBusy = false;
volatile uint32_t otaGot = 0, otaSize = 0;
volatile int otaCode = 0;                 // 0 none, 1 running, 200 written, other: failed
String otaVersion, otaMd5, otaErr;
const uint32_t OTA_CHUNK = 32768;
const uint32_t OTA_STALL_MS = 4000;
uint32_t otaShownAt = 0;
int otaShownPct = -1;

uint32_t otaSlotSize() {                  // 0: one app slot only (flash once over USB first)
  const esp_partition_t* next = esp_ota_get_next_update_partition(nullptr);
  return next ? next->size : 0;
}

void otaTask(void*) {
  uint32_t t0 = millis();
  int code = 200;
  uint8_t buf[1024];
  if (!Update.begin(otaSize, U_FLASH)) { code = -10; otaErr = Update.errorString(); }
  else if (otaMd5.length() == 32) Update.setMD5(otaMd5.c_str());
  String base = pcUrl + "/api/board/firmware/?v=" + otaVersion;
  uint8_t misses = 0;
  while (code == 200 && otaGot < otaSize && misses < 20) {
    netQuietUntil = millis() + 20000;     // the other downloads keep waiting
    uint32_t want = min<uint32_t>(OTA_CHUNK, otaSize - otaGot), got = 0;
    WiFiClient c;
    int r = httpOpen(c, "GET", base + "&from=" + String(otaGot) + "&len=" + String(want), 5000, true);
    if (r == 200) {
      uint32_t last = millis();
      while (got < want && millis() - last < OTA_STALL_MS) {
        int n = c.read(buf, min<uint32_t>(sizeof(buf), want - got));
        if (n > 0) {
          if (Update.write(buf, n) != (size_t)n) { code = -11; otaErr = Update.errorString(); break; }
          got += n;
          otaGot += n;
          last = millis();
        } else if (!c.connected() && !c.available()) break;
        else delay(5);
      }
    } else if (r == 401 || r == 404 || r == 409) {
      code = r;
      otaErr = r == 409 ? "the manager has another version now" : (r == 404 ? "the manager has no firmware for this" : "wrong API key");
    }
    c.stop();
    misses = got ? 0 : misses + 1;
    if (got < want && code == 200) delay(500);
  }
  if (code == 200 && otaGot < otaSize) { code = -3; otaErr = "the download kept stalling"; }
  if (code == 200 && !Update.end()) { code = -12; otaErr = Update.errorString(); }   // checks size + MD5
  if (code != 200) Update.abort();
  Serial.printf("OTA: v%s %u of %u bytes in %lu ms (%d %s)\n", otaVersion.c_str(), (unsigned)otaGot, (unsigned)otaSize,
                (unsigned long)(millis() - t0), code, otaErr.c_str());
  otaCode = code;
  otaBusy = false;
  vTaskDelete(nullptr);
}

void otaScreen(int pct) {
  if (otaShownPct < 0) {
    idleMode = playerMode = inSettings = netMode = aboutMode = claudeMode = mktMode = prMode = false;
    dimmed = false;
    setBacklight(255);
    drawFlashScreen("Updating firmware", "v" + otaVersion + " over WiFi - do not unplug", FLASH_COL);
  }
  if (pct != otaShownPct) { drawFlashBar(pct, FLASH_COL); otaShownPct = pct; }
}

// true while an update runs or ends: loop() then does nothing else (no redraws, no downloads)
bool otaTick() {
  if (!otaBusy && otaCode != 200 && otaShownPct < 0) return false;
  if (otaBusy) {
    if (millis() - otaShownAt > 300) {
      otaShownAt = millis();
      otaScreen(otaSize ? (int)((uint64_t)otaGot * 100 / otaSize) : 0);
    }
    return true;
  }
  if (otaCode == 200) {                   // written and checked: start the new firmware
    otaScreen(100);
    tft.setTextDatum(MC_DATUM);
    tft.setTextFont(2);
    tft.setTextColor(OK_COL, TFT_BLACK);
    tft.fillRect(0, 160, SCR_W, 24, TFT_BLACK);
    tft.drawString("Restarting into v" + otaVersion, SCR_W / 2, 172);
    delay(1500);
    ESP.restart();
  }
  // failed: back to the keys (the running firmware is unchanged)
  otaShownPct = -1;
  flashScreenOn = false;
  netQuietUntil = 0;
  pageOnScreen = false;
  drawPage();
  showToast("Update failed: " + otaErr, BAD_COL);
  return false;
}

void handleOtaPost() {
  if (!requireAuth()) return;
  if (otaBusy) { server.send(409, "application/json", "{\"error\":\"an update is already running\"}"); return; }
  uint32_t size = server.arg("size").toInt(), slot = otaSlotSize();
  if (!slot) { server.send(507, "application/json", "{\"error\":\"no second firmware slot: flash the deck once over USB (tools/flash.py)\"}"); return; }
  if (!size || size > slot) { server.send(413, "application/json", "{\"error\":\"the firmware does not fit the update slot\"}"); return; }
  if (!pcUrl.length()) { server.send(400, "application/json", "{\"error\":\"the deck does not know the manager's address yet: sync first\"}"); return; }
  otaVersion = server.arg("v");
  otaMd5 = server.arg("md5");
  otaSize = size;
  otaGot = 0;
  otaErr = "";
  otaCode = 1;
  otaShownPct = -1;
  otaBusy = true;
  netQuietUntil = millis() + 20000;
  if (xTaskCreate(otaTask, "ota", 8192, nullptr, 1, nullptr) != pdPASS) {
    otaBusy = false;
    otaCode = -1;
    otaErr = "no RAM to start the update";
    server.send(503, "application/json", "{\"error\":\"no RAM to start the update\"}");
    return;
  }
  Serial.printf("OTA: v%s, %u bytes, asked by %s\n", otaVersion.c_str(), (unsigned)size, server.client().remoteIP().toString().c_str());
  sendOk("downloading");
}

void handleOtaGet() {
  JsonDocument d;
  d["busy"] = (bool)otaBusy;
  d["got"] = (uint32_t)otaGot;
  d["size"] = (uint32_t)otaSize;
  d["code"] = (int)otaCode;
  d["error"] = otaErr;
  d["version"] = otaVersion;
  d["slot"] = otaSlotSize();
  d["running"] = FW_VERSION;
  sendJson(200, d);
}

// may a download start now? A failed one is counted first, and waits a bit
bool wpMayStart() {
  if (wpFails >= WP_MAX_FAILS || (wpRetryAt && (int32_t)(millis() - wpRetryAt) < 0)) return false;
  if (!pcUrl.length() || wifiLevel <= 0 || weatherBusy || stocksBusy || trackBusy || claudeBusy || lockBusy || launchBusy || (LOCK_ON && locked)) return false;
  if (wpHttp != 0 && wpHttp != 200) {
    wpFails++;
    wpRetryAt = millis() + WP_RETRY_MS;
    Serial.printf("Picture download failed (%d), try %d of %d\n", wpHttp, wpFails, WP_MAX_FAILS);
    wpHttp = 0;
    return false;
  }
  return true;
}
void wpStart(uint8_t slot, const char* name, const String& id, uint32_t size) {
  wpTaskSlot = slot;
  wpTaskId = id;
  wpTaskSize = size;
  wpTaskUrl = pcUrl + "/api/board/wallpaper/" + name + "/?id=" + id;
  wpRetryAt = 0;
  wpBusy = true;
  netQuietUntil = millis() + 60000;                     // the other downloads wait (RAM)
  if (xTaskCreate(wpTask, "wallpaper", 6144, nullptr, 1, nullptr) != pdPASS) { wpBusy = false; netQuietUntil = 0; }
}

static const uint8_t WP_PHOTO = 2;                      // wpTaskSlot of a photo
void wpTick() {
  if (otaBusy) return;
  if (wpReady && !wpBusy) {                             // a download finished
    wpReady = false;
    wpFails = 0;
    if (wpTaskSlot == WP_PHOTO) phKeep();
    else if (wpTaskId == wpWant[wpTaskSlot]) wpStore(wpTaskSlot, true);   // (else a sync changed it meanwhile)
    netQuietUntil = millis() + 500;
    Serial.printf("Picture %s: stored\n", wpTaskId.c_str());
  }
  if (wpBusy || !fsOk) return;
  if (phStale) phScan();
  if (wpTaskSlot == WP_PHOTO && (wpHttp == 404 || wpHttp == 409 || wpHttp == -4)) {   // this one won't come: the next
    for (int i = 0; i < phN; i++) if (wpTaskId == ph[i].id) ph[i].st = PH_SKIP;
    wpHttp = 0;
  }
  for (int s = 0; s < 2 && wpWantKnown; s++) {
    if (wpWant[s] == wpId[s]) continue;
    if (!wpWant[s].length()) { wpStore(s, false); continue; }   // removed in the manager
    if (!wpMayStart()) return;
    // room for the new one next to the old one? If not, photos make room, then the old one goes first
    phYield(WP_BYTES + 16384);
    if (fsFree() < WP_BYTES + 16384 && wpFile[s]) wpStore(s, false);
    wpStart(s, s == WP_KEYS ? "keys" : "clock", wpWant[s], WP_BYTES);
    return;
  }
  for (int i = 0; i < phN; i++) {
    if (ph[i].st != PH_MISSING) continue;
    if (!wpMayStart()) return;
    if (fsFree() < ph[i].size + 8192 + PH_RESERVE) { ph[i].st = PH_SKIP; continue; }      // full: what is here stays
    wpStart(WP_PHOTO, "photo", ph[i].id, ph[i].size);
    return;
  }
}

void handleWallpaperGet() {
  if (!requireAuth()) return;
  JsonDocument d;
  d["keys"] = wpId[WP_KEYS];
  d["clock"] = wpId[WP_CLOCK];
  d["want_keys"] = wpWant[WP_KEYS];
  d["want_clock"] = wpWant[WP_CLOCK];
  d["busy"] = (bool)wpBusy;
  d["got"] = (uint32_t)wpGot;
  d["fails"] = wpFails;
  d["photos"] = phStored();
  d["change_ms"] = phMs;
  d["change_prep_ms"] = phPrepMs;
  d["change_frames"] = phFrames;
  d["free"] = fsOk ? fsFree() : 0;
  sendJson(200, d);
}

void handleNotFound() {
  if (apActive && !viaAP()) { server.send(404, "text/plain", "not found"); return; }
  if (apActive) {   // captive portal: send phones/PCs to the setup page
    server.sendHeader("Location", "http://192.168.4.1/", true);
    server.send(302, "text/plain", "");
    return;
  }
  server.send(404, "application/json", "{\"error\":\"not found\"}");
}

void setupServer() {
  const char* hdrs[] = {"X-Api-Key"};
  server.collectHeaders(hdrs, 1);
  server.on("/", HTTP_GET, handleRoot);
  server.on("/wifi", HTTP_POST, handleWifiSave);
  server.on("/rescan", HTTP_GET, handleRescan);
  server.on("/api/info", HTTP_GET, handleInfo);
  server.on("/api/services", HTTP_GET, handleServices);
  server.on("/api/config", HTTP_GET, handleConfigGet);
  server.on("/api/config", HTTP_POST, handleConfigPost);
  server.on("/api/config", HTTP_DELETE, handleConfigDelete);
  server.on("/api/config/upload", HTTP_POST, handleConfigUploadDone, handleConfigUpload);
  server.on("/api/icons", HTTP_POST, handleIconUploadDone, handleIconUpload);
  server.on("/api/icons/bundle", HTTP_POST, handleIconBundleDone, handleIconBundle);
  server.on("/api/icons/clear", HTTP_POST, handleIconsClear);
  server.on("/api/icons", HTTP_GET, handleIconList);
  server.on("/api/icons/prune", HTTP_POST, handleIconsPrune);
  server.on("/api/press", HTTP_POST, handlePress);
  server.on("/api/page", HTTP_POST, handlePage);
  server.on("/api/brightness", HTTP_POST, handleBrightness);
  server.on("/api/rotate", HTTP_POST, handleRotate);
  server.on("/api/idle", HTTP_POST, handleIdle);
  server.on("/api/flashtest", HTTP_POST, handleFlashTest);
  server.on("/api/sd/format", HTTP_POST, handleSdFormat);
  server.on("/api/sd/scan", HTTP_POST, handleSdScan);
  server.on("/api/network/reset", HTTP_POST, handleNetworkReset);
  server.on("/api/networks", HTTP_GET, handleNetworks);
  server.on("/api/networks", HTTP_POST, handleNetworks);
  server.on("/api/ble/forget", HTTP_POST, handleBleForget);
  server.on("/api/player", HTTP_POST, handlePlayer);
  server.on("/api/claude", HTTP_POST, handleClaude);
  server.on("/api/monitor", HTTP_POST, handleMonitor);
  server.on("/api/markets", HTTP_POST, handleMarkets);
  server.on("/api/notify", HTTP_POST, handleNotify);
  server.on("/api/macro", HTTP_POST, handleMacro);
  server.on("/api/lock", HTTP_POST, handleLock);
  server.on("/api/password", HTTP_POST, handlePassword);
  server.on("/api/wallpaper", HTTP_GET, handleWallpaperGet);
  server.on("/api/ota", HTTP_POST, handleOtaPost);
  server.on("/api/ota", HTTP_GET, handleOtaGet);
  server.onNotFound(handleNotFound);
  server.begin();
}

// ---------------- Touch ----------------
enum { HIT_NONE = -1, HIT_PREV = -2, HIT_NEXT = -3, HIT_GEAR = -4, HIT_SLEEP = -7, HIT_SD = -8, HIT_KEY = -9 };

bool readTouch(int& x, int& y) {
  if (!ts.touched()) return false;
  TS_Point p = ts.getPoint();
  if (p.z < 200) return false;
  x = constrain(map(p.x, TS_MINX, TS_MAXX, 0, SCR_W - 1), 0, SCR_W - 1);
  y = constrain(map(p.y, TS_MINY, TS_MAXY, 0, SCR_H - 1), 0, SCR_H - 1);
  if (screenFlip) { x = SCR_W - 1 - x; y = SCR_H - 1 - y; }   // same calibration, turned
  return true;
}

int hitTest(int x, int y) {
  if (y < BAR_H) {
    // finger-sized zones around the 20 px icons: the key from the page name's end, the gear
    // over the WiFi bars too (they can't be tapped)
    int gx = barGearX(), mx = barMoonX(), kx = barKeyX();
    if (x >= gx - BAR_GAP / 2 && x < barWifiX() + BAR_ICON / 2) return HIT_GEAR;
    if (sdCard.present && x >= barSdX() - BAR_GAP / 2 && x < kx - BAR_GAP / 2) return HIT_SD;
    if (x >= mx - BAR_GAP / 2 && x < gx - BAR_GAP / 2) return HIT_SLEEP;
    if (x >= kx - (sdCard.present || optimizeOn || musicOn ? BAR_GAP / 2 : BAR_GAP * 2) && x < mx - BAR_GAP / 2) return HIT_KEY;   // not over the badges
    if (x < NAV_W) return HIT_PREV;
    if (x > SCR_W - NAV_W) return HIT_NEXT;
    return HIT_NONE;
  }
  int c = x / CELL_W, r = (y - BAR_H) / CELL_H;
  if (c >= COLS || r >= ROWS) return HIT_NONE;
  return r * COLS + c;
}

// ---------------- Setup / loop ----------------
void setup() {
  Serial.begin(115200);
  pinMode(LED_R, OUTPUT); pinMode(LED_G, OUTPUT); pinMode(LED_B, OUTPUT);
  setLed(false, false, false);

  prefs.begin("deck", false);
  brightnessPct = constrain(prefs.getUChar("bright", 100), 10, 100);
  staSsid = prefs.getString("ssid", WIFI_SSID);
  staPass = prefs.getString("pass", WIFI_PASSWORD);
  netsLoad();
  apiKey  = DECK_API_KEY;

  ledcSetup(0, 5000, 8);
  ledcAttachPin(PIN_BL, 0);
  setBacklight(fullBacklight());

  tft.init();
  // Some CYD panels show every colour inverted (black as white, green as purple): they need the
  // display's inversion command. On by default (-D DECK_TFT_INVERT=0 to change the default);
  // the serial command "INVERT 0" / "INVERT 1" overrides it and is kept in flash.
  tftInvert = prefs.getUChar("invert", DECK_TFT_INVERT);
  tft.invertDisplay(tftInvert);
  screenFlip = prefs.getBool("flip", false);
  tft.setRotation(screenFlip ? 3 : 1);   // landscape, USB on the right (or turned 180: on the left)
  tft.setSwapBytes(true);       // for pushImage() of icon buffers
  keyCanvasInit();
  dmaOk = tft.initDMA();        // icons are sent with DMA while the next rows are computed
  showUpdatedOnce();            // "Update complete" on the first boot of a new firmware
  flashScreenOn = false;
  bootInit = millis();
  drawSplash();
  uint32_t splashAt = millis();
  touchSPI.begin(XPT_CLK, XPT_MISO, XPT_MOSI, XPT_CS);
  ts.begin(touchSPI);
  sdProbe();                                 // a microSD card in the slot? (the bar shows its tile)
  Serial.printf("SD card: %s %s %s\n", sdCard.present ? "in" : "none", sdTypeName(sdCard.type), fmtSize(sdCard.size).c_str());
  sdNextProbe = millis() + 30000;
  ts.setRotation(1);

  fsOk = LittleFS.begin(true);  // formats on first boot
  if (fsOk && !LittleFS.exists("/icons")) LittleFS.mkdir("/icons");
  if (!fsOk) Serial.println("LittleFS mount failed");
  loadConfig();
  if (!packAttach()) packBuild();
  wpLoad();
  iconsOnly = prefs.getBool("iconsOnly", iconsOnly);   // last choice made on the board or by a sync
  mktWatch = prefs.getBool("mktWatch", false);         // the Markets view: Watch or Trade, as last chosen
  mktTf = min((int)prefs.getUChar("mktTf", 4), MKT_NTF - 1);   // and its timeframe (H1)
  theme = prefs.getUChar("theme", theme);
  if (theme >= TH_COUNT) theme = 0;
  if (optimizeOn) theme = TH_EINK;

  const esp_partition_t* app = esp_ota_get_running_partition();
  appTotal = app ? app->size : 0;
  appUsed  = ESP.getSketchSize();

  // Bluetooth runs on NimBLE, in BLE-only mode (NimBLE gives Classic Bluetooth's memory back
  // itself). Bluedroid left so little RAM that WiFi, the web server and syncs ran out of memory.
  heap_caps_register_failed_alloc_callback(allocFailed);   // log which allocation ran out of RAM
  ble.begin();
  // The deck has no way to show or type a PIN: "Just Works" pairing (bond + secure connections).
  // The library asks for MITM too, which NimBLE can't satisfy without IO: the PC then
  // connected and dropped in a loop.
  NimBLEDevice::setSecurityAuth(true, false, true);
  NimBLEDevice::setSecurityIOCap(BLE_HS_IO_NO_INPUT_OUTPUT);
  Serial.printf("Free heap after BLE: %u (largest block %u)\n", ESP.getFreeHeap(), ESP.getMaxAllocHeap());
  startWifi();
  setupServer();

  while (millis() - splashAt < 700) delay(10);    // keep the logo up long enough to be seen
  drawPage();
  lastActivity = millis();
  bootReady = millis();
  Serial.println("NDeck ready. Pair Bluetooth device 'NDeck'.");
}

void loop() {
  // The web server allocates its upload buffer (~1.5 KB) when a request comes in; with the RAM
  // almost gone (a download starting right after boot) that throws and restarts the deck. Let
  // the request wait in the network stack a moment instead (at most 3 s, then serve it anyway).
  static uint32_t lowRamSince = 0;
  if (ESP.getMaxAllocHeap() < 6000 && (!lowRamSince || millis() - lowRamSince < 3000)) {
    if (!lowRamSince) lowRamSince = millis();
  } else {
    lowRamSince = 0;
    server.serve();
  }
  if (apActive) dns.processNextRequest();
  serialTick();
  if (rescanRequested) {          // restart the setup AP around a fresh scan
    rescanRequested = false;
    delay(300);
    stopAP();
    startAP();
  }
  wifiTick();
  if (otaTick()) return;                     // a firmware update runs: nothing else
  weatherTick();
  stocksTick();
  claudeTick();
  monTick();
  mktTick();
  prTick();
  geoTick();
  sdTick(millis() - lastActivity);
  lockTick();
  wpTick();
  macroTick();
  macroBadgeTick();
  syncTick();
  trackTick();
  saverTick();
  idleTick();
  playerTick();
  launchFeedback();
  flashTestTick();
  netTick();
  vaultTick();
  pwTick();
  if (wpDirty) {                             // a wallpaper arrived or was removed
    wpDirty = false;
    if (idleMode && !saver) drawIdle();
    else if (!deckHidden()) { pageOnScreen = false; drawPage(); }
  }
  if (toastUntil && (int32_t)(millis() - toastUntil) > 0) {
    toastUntil = 0;
    if (!deckHidden()) drawBar();
  }
  if (noteText.length()) showNote();          // a strategy's message that waited for the deck's page

  // Bluetooth status changes
  bool conn = ble.isConnected();
  if (conn != lastConnected) {
    lastConnected = conn;
    drawBtIcon();
    if (inSettings) drawNetRow();
    Serial.println(conn ? "BLE connected" : "BLE disconnected");
    if (!conn) { delay(300); NimBLEDevice::startAdvertising(); }  // allow re-pairing
  }
  if (pressedIdx < 0) setLed(false, false, conn);  // blue LED = connected

  // live values on the settings screen
  static uint32_t lastInfo = 0;
  if (aboutMode && !aboutPage && millis() - lastInfo > 1000) {
    lastInfo = millis();
    drawCardValues();
  }

  int x, y;
  bool touched = readTouch(x, y);

  if (touched && !wasTouched) {              // finger down
    svcHit(SV_TOUCH);
    lastActivity = millis();
    wasTouched = true;
    if (pwMode) {                            // a generated password: a tap hides it (and wipes it)
      leavePassword();
      pressedIdx = -99;
      return;
    }
    if (vaultCodeMode) {                     // the Vault code: a tap hides it (it still works until it expires)
      leaveVaultCode();
      pressedIdx = -99;
      return;
    }
    if (vaultPadMode) {                      // the Vault keypad
      pressedIdx = -99;
      padTouch(x, y);
      return;
    }
    if (idleMode && !saver && !lockMode && stockCount && y >= FC_Y && bottomView() == BV_STOCKS) {   // a stock card: its chart
      const int gap = 4, w = (SCR_W - 8 - gap * (STOCK_MAX - 1)) / STOCK_MAX;
      int x0 = (SCR_W - (stockCount * w + (stockCount - 1) * gap)) / 2;
      int i = (x - x0) / (w + gap);
      if (x >= x0 && i >= 0 && i < stockCount && (x - x0) % (w + gap) < w) {
        pressedIdx = -99;
        enterMarkets(i);
        return;
      }
    }
    if (idleMode) {                          // a tap on the clock screen brings the deck back
      exitIdle();
      pressedIdx = -99;
      return;
    }
    if (playerMode) {                        // audio player: its own buttons
      playerAuto = false;                    // someone uses it now (it still yields to the clock when nothing plays)
      int b = playerHit(x, y);
      pressedIdx = -99;
      if (b == -2) { exitPlayer(); return; }
      if (b >= 0) {
        drawPlayerButton(b, true);
        playerCommand(b);
        pressedIdx = -100 - b;               // un-highlight it when the finger lifts
      }
      return;
    }
    if (prMode) {                            // Prompt view: its keyboard and buttons
      pressedIdx = -99;
      prTouch(x, y);
      return;
    }
    if (mktMode) {                           // Markets view: its own buttons
      pressedIdx = -99;
      mktTouch(x, y);
      return;
    }
    if (claudeMode) {                        // Claude view: the bar goes back, elsewhere refreshes
      pressedIdx = -99;
      if (y < CV_HDR + 4) exitClaude();
      else if (monView) monTouch(x, y);
      else claudeDue = true;
      return;
    }
    if (dimmed) {                            // first tap only wakes the screen
      dimmed = false;
      setBacklight(fullBacklight());
      pressedIdx = -99;
      return;
    }
    if (lockMode) {                          // locked: no key works until someone logs in
      pressedIdx = -99;
      if (lockWifiButton() && y >= LK_BTN_Y - 6 && x >= LK_BTN_X - 10 && x < LK_BTN_X + LK_BTN_W + 10) openLockWifi();
      return;
    }
    if (netMode) {                           // Network screen: its own buttons
      pressedIdx = -99;
      netTouch(x, y);
      return;
    }
    if (aboutMode) {                         // About: the app bar goes back to Settings
      pressedIdx = -99;
      if (aboutPage) { storageTouch(x, y); return; }
      if (y < BAR_H && x < 160) enterSettings();
      else if (x >= cardX(2) && x < cardX(2) + CARD_W && y >= CARD_Y && y < CARD_Y + CARD_H) {
        aboutPage = 1; drawAbout();          // the Storage card: internal and SD in detail
      }
      return;
    }
    if (inSettings) {                        // Settings list
      pressedIdx = -99;
      settingsTouch(x, y);
      return;
    }
    int hit = hitTest(x, y);
    Serial.printf("touch x=%d y=%d hit=%d\n", x, y, hit);
    pressedIdx = -99;
    const uint8_t ht = hit >= 0 ? pages[page].btn[hit].type : ACT_NONE;   // a key that opens a view: logged here, once
    if (ht == ACT_PLAYER || ht == ACT_CLAUDE || ht == ACT_MARKETS || ht == ACT_PROMPT || ht == ACT_MONITOR || ht == ACT_SLEEP)
      Serial.printf("BTN %d %d %s\n", page, hit, pages[page].btn[hit].label.c_str());
    if (ht == ACT_PLAYER) {
      enterPlayer();                         // "Audio player" key: what plays on the PC
    } else if (ht == ACT_CLAUDE) {
      enterClaude();                         // "Claude Code" key: the usage view
    } else if (ht == ACT_MARKETS) {
      enterMarkets(-1);                      // "Markets" key: a stock and paper trades
    } else if (ht == ACT_PROMPT) {
      enterPrompt();                         // "Prompt" key: the keyboard for the local AI
    } else if (ht == ACT_MONITOR) {
      enterMonitor();                        // "Monitor" key: this PC, the deck and the phone
    } else if (hit == HIT_SLEEP || ht == ACT_SLEEP) {
      enterIdle();                           // moon in the bar or a "Sleep" key: clock screen now
    } else if (hit == HIT_KEY) {
      makePassword();                        // the key in the bar: a new random password
    } else if (hit == HIT_GEAR) {
      enterSettings();
    } else if (hit == HIT_SD) {              // the SD tile: Storage, on the card's tab
      inSettings = false; aboutMode = true; aboutPage = 2; drawAbout();
    } else if (hit == HIT_PREV || hit == HIT_NEXT) {
      int np = pages.size();
      page = (page + (hit == HIT_NEXT ? 1 : np - 1)) % np;
      drawPage();
    } else if (hit >= 0 && pages[page].btn[hit].type != ACT_NONE) {
      pressedIdx = hit;
      drawButton(hit, true);
      setLed(false, true, false);            // green = sent
      runAction(page, hit);
    }
  } else if (touched && briDrag) {           // dragging the brightness slider
    setBrightnessAt(x, false);
  } else if (!touched && wasTouched) {       // finger up
    if (playerMode && pressedIdx <= -100) {
      drawPlayerButton(-100 - pressedIdx);
    } else if (pressedIdx >= 0) {
      if (pages[page].btn[pressedIdx].type == ACT_HOLD && ble.isConnected()) ble.releaseAll();
      if (pages[page].btn[pressedIdx].type == ACT_MACRO && pages[page].btn[pressedIdx].mmode == MM_HOLD &&
          macroKeyActive(page, pressedIdx)) macroStop();   // "while held" macro: finger up = stop
      drawButton(pressedIdx, false);
    } else if (inSettings) {
      settingsRelease();                     // store the brightness, un-highlight the row
    } else if (vaultPadMode) {
      padRelease();                          // un-highlight the keypad key
    }
    pressedIdx = -1;
  }
  wasTouched = touched;

  uint32_t idleFor = millis() - lastActivity;
  if (idleMinutes > 0) {                     // clock & weather screen after N minutes
    if (!idleMode && !playerMode && !claudeMode && !lockMode && !(prMode && prWorking()) && !touched && pressedIdx < 0 && idleFor > (uint32_t)idleMinutes * 60000UL) enterIdle();
  } else if (!dimmed && idleFor > DIM_AFTER_MS) {
    dimmed = true;
    setBacklight(fullBacklight() < BL_DIM ? fullBacklight() : BL_DIM);
  }
  autoPlayerTick(touched);                   // music playing and nobody touched it: the player
  delay(10);
}
