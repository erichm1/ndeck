// How one photo turns into the next on the deck's standby screen: the preview in the Clock screen tab.
// The deck has no memory for two pictures, so it draws the new photo over the old one in a few steps of
// 16x16 blocks. step() and steps() are the same as fxStep() and fxSteps() in src/main.cpp.
(function (root) {
  const NONE = 0, FADE = 1, CROSS = 2, SLIDE = 3, WIPE = 4, SPLIT = 5, BOX = 6, BLINDS = 7, CHECKER = 8, DISSOLVE = 9, RANDOM = 10;
  const W = 320, H = 240, B = 16;
  const steps = fx => fx < CROSS ? 1 : fx === CHECKER ? 4 : fx === CROSS || fx === BLINDS ? 5 : 10;
  function step(fx, x, y) {                              // block x 0..19, y 0..14 -> the step that draws it
    const dx = x < 10 ? 9 - x : x - 10;
    switch (fx) {
      case SLIDE: case WIPE: return x >> 1;
      case SPLIT: return dx;
      case BOX: return Math.max(dx, Math.trunc(Math.abs(y - 7) * 5 / 4));
      case BLINDS: return x % 5;
      case CHECKER: return (x + (y & 2)) & 3;
      case DISSOLVE: return ((x * 51 + y * 57) * (x * 57 + y * 7 + 5) >> 3) % 10;
    }
    return 0;
  }
  let run = 0;
  /** Plays the effect on a 320x240 canvas, from one picture to the other. Starting another one stops it. */
  async function play(canvas, from, to, fx) {
    const g = canvas.getContext('2d'), me = ++run, wait = ms => new Promise(r => setTimeout(r, ms));
    if (fx === RANDOM) fx = 1 + Math.floor(Math.random() * (RANDOM - 1));
    const draw = (img, x = 0, a = 1) => { g.globalAlpha = a; g.drawImage(img, x, 0, W, H); g.globalAlpha = 1; };
    draw(from);
    await wait(500);
    if (fx === NONE) { if (me === run) draw(to); return; }
    if (fx === FADE) {
      for (let i = 0; i <= 32 && me === run; i++) {      // the deck does it with its backlight
        draw(i < 16 ? from : to);
        g.globalAlpha = 1 - Math.abs(i - 16) / 16; g.fillStyle = '#000'; g.fillRect(0, 0, W, H); g.globalAlpha = 1;
        await wait(i === 16 ? 150 : 18);
      }
      return;
    }
    const n = steps(fx);
    for (let p = 0; p < n; p++) {
      if (me !== run) return;
      if (fx === CROSS) draw(to, 0, 1 / (n - p));
      else if (fx === SLIDE) for (let c = 1; c <= 2 && me === run; c++) {
        const off = (p * 2 + c) * B;
        draw(from, -off); draw(to, W - off);
        if (c === 1) await wait(60);
      } else {
        const sx = (to.naturalWidth || to.width) / W, sy = (to.naturalHeight || to.height) / H;
        for (let y = 0; y < H / B; y++) for (let x = 0; x < W / B; x++)
          if (step(fx, x, y) === p) g.drawImage(to, x * B * sx, y * B * sy, B * sx, B * sy, x * B, y * B, B, B);
      }
      await wait(130);
    }
  }
  root.PhotoFx = {steps, step, play};
  if (typeof module !== 'undefined') module.exports = root.PhotoFx;
})(typeof window !== 'undefined' ? window : globalThis);
