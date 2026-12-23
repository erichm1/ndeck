// How one photo of the standby screen turns into the next. Only plain C++ here: main.cpp does the
// drawing, and the same file can be compiled on a PC to look at the effects.
//
// There is no RAM for a second picture (150 KB), so the next photo is decoded once, before the change,
// into a packed copy: each block of 4x4 pixels keeps two colours and picks one of the four between them
// for every pixel, 8 bytes instead of 32 (38 KB in all). Rows of it can be drawn in any order as fast as
// the panel takes them. A crossfade needs both photos: each is packed at half the width.
#pragma once
#include <stdint.h>

enum : uint8_t { FX_NONE, FX_FADE, FX_CROSS, FX_SLIDE, FX_WIPE, FX_SPLIT, FX_BOX, FX_BLINDS, FX_CHECKER, FX_DISSOLVE, FX_RANDOM };
static const int FX_W = 320, FX_H = 240, FX_ONE = 1024;      // FX_ONE: the change is complete
static const int FX_BANDS = FX_H / 16;                       // the packed copy is in pieces of 16 rows
static const int FX_BAND_WORDS = FX_W / 4 * 4 * 2;           // 2560 bytes each (two of half that for a crossfade)

// 32-bit words read and written whole: the pieces may lie in the ESP32's instruction RAM, which has
// room that nothing else can use
typedef volatile uint32_t* FxBand;

// 565 spread over 32 bits (g . r . b): three channels in one multiplication
static const uint32_t FX_MASK = 0x07E0F81F;
static inline uint32_t fxWide(uint32_t c) { return (c | c << 16) & FX_MASK; }
static inline uint16_t fxThin(uint32_t w) { return (uint16_t)(w | w >> 16); }
static inline uint32_t fxBlend(uint32_t a, uint32_t b, int k) { return ((a * (32 - k) + b * k) >> 5) & FX_MASK; }   // k 0..32
static inline uint32_t fx565(int r, int g, int b) {          // rounded, not cut off
  r = (r * 31 + 127) / 255; g = (g * 63 + 127) / 255; b = (b * 31 + 127) / 255;
  return r << 11 | g << 5 | b;
}

// 4x4 pixels -> 2 words. half: 8x4 pixels, two next to each other become one
static void fxPack4(const uint8_t* rgb, int stride, bool half, FxBand out) {
  uint8_t p[16][3];
  int lo = 1 << 30, hi = -1, a = 0, b = 0;
  for (int i = 0; i < 16; i++) {
    const uint8_t* s = rgb + (i >> 2) * stride + (i & 3) * (half ? 6 : 3);
    for (int c = 0; c < 3; c++) p[i][c] = half ? (s[c] + s[c + 3] + 1) >> 1 : s[c];
    int l = p[i][0] * 5 + p[i][1] * 9 + p[i][2] * 2;
    if (l < lo) { lo = l; a = i; }
    if (l > hi) { hi = l; b = i; }
  }
  int d[3], len = 0;
  for (int c = 0; c < 3; c++) { d[c] = p[b][c] - p[a][c]; len += d[c] * d[c]; }
  uint32_t idx = 0;
  if (len) {
    for (int i = 0; i < 16; i++) {                           // 0..3 along the line from the darkest to the lightest
      int t = 0;
      for (int c = 0; c < 3; c++) t += (p[i][c] - p[a][c]) * d[c];
      idx |= (uint32_t)(t <= 0 ? 0 : t >= len ? 3 : (t * 3 + len / 2) / len) << (i * 2);
    }
  }
  out[0] = fx565(p[a][0], p[a][1], p[a][2]) << 16 | fx565(p[b][0], p[b][1], p[b][2]);
  out[1] = idx;
}
// One 16x16 block of the JPEG (rgb: 768 bytes), bx 0..19, into its band
static void fxPack(FxBand band, int bx, const uint8_t* rgb, bool half) {
  int per = half ? 2 : 4, line = FX_W / (half ? 8 : 4);
  for (int y = 0; y < 4; y++)
    for (int x = 0; x < per; x++)
      fxPack4(rgb + y * 4 * 48 + x * (half ? 24 : 12), 48, half, band + (y * line + bx * per + x) * 2);
}
static inline void fxColours(uint32_t w, uint32_t* c) {
  c[0] = fxWide(w >> 16); c[3] = fxWide(w & 0xFFFF);
  c[1] = fxBlend(c[0], c[3], 11); c[2] = fxBlend(c[0], c[3], 21);
}
// Row y (0..15 of its band), pixels x0..x1-1 -> out[x0..]
static void fxRow(FxBand band, int y, int x0, int x1, uint16_t* out) {
  FxBand b = band + (y / 4 * (FX_W / 4) + x0 / 4) * 2;
  for (int x = x0 & ~3; x < x1; x += 4, b += 2) {
    uint32_t c[4], i = b[1] >> ((y & 3) * 8);
    fxColours(b[0], c);
    for (int k = 0; k < 4; k++, i >>= 2)
      if (x + k >= x0 && x + k < x1) out[x + k] = fxThin(c[i & 3]);
  }
}
// A whole row between two photos of half the width: k/32 of the way from one to the other
static void fxCrossRow(FxBand from, FxBand to, int y, int k, uint16_t* out) {
  int o = y / 4 * (FX_W / 8) * 2, s = (y & 3) * 8;
  uint32_t last = 0;
  for (int x = 0; x < FX_W / 2; x += 4, o += 2) {
    uint32_t a[4], b[4], i = from[o + 1] >> s, j = to[o + 1] >> s;
    fxColours(from[o], a);
    fxColours(to[o], b);
    for (int n = 0; n < 4; n++, i >>= 2, j >>= 2) {
      uint32_t c = fxBlend(a[i & 3], b[j & 3], k);
      int at = (x + n) * 2;
      out[at] = fxThin(c);
      if (at) out[at - 1] = fxThin(((last + c) >> 1) & FX_MASK);   // the pixel between two: half of each
      last = c;
    }
  }
  out[FX_W - 1] = fxThin(last);
}

// Slow at both ends: t and the result 0..FX_ONE
static int fxEase(int t) { return t >= FX_ONE ? FX_ONE : t <= 0 ? 0 : (int)((int64_t)t * t * (3 * FX_ONE - 2 * t) >> 20); }

static int fxDot(int cx, int cy) {                           // dissolve: when a dot of 8x8 pixels appears, 0..1023
  uint32_t h = (uint32_t)cx * 374761393u + (uint32_t)cy * 668265263u;
  h = (h ^ h >> 13) * 1274126177u;
  return h >> 16 & 1023;
}
// What of row y becomes visible between the progress p0 and p1 (0..FX_ONE): emit(x0, x1) for each piece.
// The manager's preview (static/deck/photo_fx.js) and the Android app (Photo.tsx) use the same shapes.
template <class F> static void fxReveal(int fx, int y, int p0, int p1, F emit) {
  auto part = [&](int a, int b) { if (a < 0) a = 0; if (b > FX_W) b = FX_W; if (a < b) emit(a, b); };
  auto at = [&](int size, int p) { return size * p / FX_ONE; };
  int w0 = at(FX_W / 2, p0), w1 = at(FX_W / 2, p1);
  switch (fx) {
    case FX_SLIDE: case FX_WIPE: part(at(FX_W, p0), at(FX_W, p1)); break;
    case FX_BOX: {
      int d = y < FX_H / 2 ? FX_H / 2 - 1 - y : y - FX_H / 2;
      if (d >= at(FX_H / 2, p1)) break;
      if (d >= at(FX_H / 2, p0)) w0 = 0;                     // this row is new: all of it
    }  // fall through
    case FX_SPLIT:
      if (!w0) { part(FX_W / 2 - w1, FX_W / 2 + w1); break; }
      part(FX_W / 2 - w1, FX_W / 2 - w0);
      part(FX_W / 2 + w0, FX_W / 2 + w1);
      break;
    case FX_BLINDS: if (y % 24 >= at(24, p0) && y % 24 < at(24, p1)) part(0, FX_W); break;
    case FX_CHECKER:
      for (int x = y / 40 & 1 ? -40 : 0; x < FX_W; x += 80) part(x + at(80, p0), x + at(80, p1));
      break;
    case FX_DISSOLVE:
      for (int c = 0, from = -1; c <= FX_W / 8; c++) {
        int t = c < FX_W / 8 ? fxDot(c, y / 8) : FX_ONE;
        bool on = t >= p0 && t < p1;
        if (on && from < 0) from = c;
        if (!on && from >= 0) { part(from * 8, c * 8); from = -1; }
      }
      break;
    default: if (!p0 && p1) part(0, FX_W);                   // at once
  }
}
