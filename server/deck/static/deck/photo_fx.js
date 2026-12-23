// How one photo turns into the next on the deck's standby screen: the preview in the Clock screen tab.
// reveal() gives the same shapes as fxReveal() in src/photo_fx.h, so the preview moves as the deck does.
(function (root) {
  const NONE = 0, FADE = 1, CROSS = 2, SLIDE = 3, WIPE = 4, SPLIT = 5, BOX = 6, BLINDS = 7, CHECKER = 8, DISSOLVE = 9, RANDOM = 10;
  const W = 320, H = 240, ONE = 1024;                    // ONE: the change is complete
  const at = (size, p) => Math.floor(size * p / ONE);
  const ease = t => t >= 1 ? ONE : t <= 0 ? 0 : Math.floor(t * t * (3 - 2 * t) * ONE);      // slow at both ends
  function dot(cx, cy) {                                 // dissolve: when a dot of 8x8 pixels appears
    let h = (Math.imul(cx, 374761393) + Math.imul(cy, 668265263)) >>> 0;
    h = Math.imul((h ^ h >>> 13) >>> 0, 1274126177) >>> 0;
    return h >>> 16 & 1023;
  }
  /** What of row y becomes visible between the progress p0 and p1: [[x0, x1], …] */
  function reveal(fx, y, p0, p1) {
    const out = [], part = (a, b) => { a = Math.max(a, 0); b = Math.min(b, W); if (a < b) out.push([a, b]); };
    let w0 = at(W / 2, p0);
    const w1 = at(W / 2, p1);
    switch (fx) {
      case SLIDE: case WIPE: part(at(W, p0), at(W, p1)); break;
      case BOX: case SPLIT:
        if (fx === BOX) {
          const d = y < H / 2 ? H / 2 - 1 - y : y - H / 2;
          if (d >= at(H / 2, p1)) break;
          if (d >= at(H / 2, p0)) w0 = 0;                // this row is new: all of it
        }
        if (!w0) { part(W / 2 - w1, W / 2 + w1); break; }
        part(W / 2 - w1, W / 2 - w0);
        part(W / 2 + w0, W / 2 + w1);
        break;
      case BLINDS: if (y % 24 >= at(24, p0) && y % 24 < at(24, p1)) part(0, W); break;
      case CHECKER:
        for (let x = Math.floor(y / 40) & 1 ? -40 : 0; x < W; x += 80) part(x + at(80, p0), x + at(80, p1));
        break;
      case DISSOLVE:
        for (let c = 0, from = -1; c <= W / 8; c++) {
          const t = c < W / 8 ? dot(c, y >> 3) : ONE, on = t >= p0 && t < p1;
          if (on && from < 0) from = c;
          if (!on && from >= 0) { part(from * 8, c * 8); from = -1; }
        }
        break;
      default: if (!p0 && p1) part(0, W);                // at once
    }
    return out;
  }
  let run = 0;
  /** Plays the effect on a 320x240 canvas, from one picture to the other. Starting another one stops it. */
  async function play(canvas, from, to, fx) {
    const g = canvas.getContext('2d'), me = ++run, frame = () => new Promise(r => requestAnimationFrame(r));
    if (fx === RANDOM) fx = 1 + Math.floor(Math.random() * (RANDOM - 1));
    const draw = (img, x = 0, a = 1) => { g.globalAlpha = a; g.drawImage(img, x, 0, W, H); g.globalAlpha = 1; };
    const next = Object.assign(document.createElement('canvas'), {width: W, height: H});      // the new photo, in the deck's pixels
    next.getContext('2d').drawImage(to, 0, 0, W, H);
    draw(from);
    await new Promise(r => setTimeout(r, 500));
    const t0 = performance.now(), ms = fx === FADE ? 560 : fx === CROSS ? 900 : 750;
    for (let p = 0, last = 0; p < ONE && me === run; last = p) {
      const t = (performance.now() - t0) / ms;
      p = fx === NONE ? ONE : ease(t);
      if (fx === FADE) {                                 // the deck does it with its backlight
        if (t >= 1) p = ONE; else p = Math.min(p, ONE - 1);
        draw(t < .5 ? from : to, 0, 1);
        g.globalAlpha = Math.max(0, 1 - Math.abs(t - .5) * 2); g.fillStyle = '#000'; g.fillRect(0, 0, W, H); g.globalAlpha = 1;
      } else if (fx === CROSS) { draw(from); draw(next, 0, p / ONE); }
      else if (fx === SLIDE) { const off = at(W, p); draw(from, -off); draw(next, W - off); }
      else for (let y = 0; y < H; y++) for (const [a, b] of reveal(fx, y, last, p)) g.drawImage(next, a, y, b - a, 1, a, y, b - a, 1);
      await frame();
    }
  }
  root.PhotoFx = {reveal, ease, play};
  if (typeof module !== 'undefined') module.exports = root.PhotoFx;
})(typeof window !== 'undefined' ? window : globalThis);
