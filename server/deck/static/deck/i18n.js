/* The web panel's languages: every visible string is translated in the browser (the same engine as the
   partners project).

   How it works
   • The panel is written in English. For any other language a phrase file (static/deck/i18n/<code>.js,
     built from deck/i18n/sources/*.txt by deck/i18n/build.py) maps each English phrase to its
     translation and is loaded on demand.
   • The whole page, the template AND everything the panel's JavaScript draws later (toasts, lists, the
     deck preview's tooltips), is translated by walking text nodes and the attributes people read
     (placeholder, title, aria-label, alt), then watching for new or changed nodes with a
     MutationObserver. Nothing has to be tagged.
   • A phrase containing {1}, {2}… is a pattern: "Page {1} of {2}: {3}" matches "Page 3 of 7: Media" and
     the translation may reorder the values. Values that are themselves known phrases are translated too.
   • Text that isn't a known phrase (page names, key labels, data from the deck) is left alone.
   • Web panel only: the deck's own screens stay in English. The choice is kept in localStorage
     (ndeck_lang), per browser.
   • Mark an element data-no-t to keep its subtree untranslated. */
(function () {
  'use strict';

  var LANGS = [
    { code: 'en',    flag: 'en', name: 'English',    native: 'English',   locale: 'en-US' },
    { code: 'pt-BR', flag: 'pt-BR', name: 'Portuguese', native: 'Português', locale: 'pt-BR' },
    { code: 'es',    flag: 'es', name: 'Spanish',    native: 'Español',   locale: 'es-ES' },
    { code: 'fr',    flag: 'fr', name: 'French',     native: 'Français',  locale: 'fr-FR' },
    { code: 'de',    flag: 'de', name: 'German',     native: 'Deutsch',   locale: 'de-DE' },
    { code: 'it',    flag: 'it', name: 'Italian',    native: 'Italiano',  locale: 'it-IT' },
    { code: 'ja',    flag: 'ja', name: 'Japanese',   native: '日本語',     locale: 'ja-JP' },
    { code: 'zh',    flag: 'zh', name: 'Chinese',    native: '中文',       locale: 'zh-CN' },
    { code: 'ru',    flag: 'ru', name: 'Russian',    native: 'Русский',   locale: 'ru-RU' },
    { code: 'ar',    flag: 'ar', name: 'Arabic',     native: 'العربية',   locale: 'ar', rtl: true },
  ];
  /* The flags as small SVGs (30 x 20): Windows has no flag emoji, it shows the letters "US", "BR". */
  function star(cx, cy, r, rot) {
    var pts = [];
    for (var i = 0; i < 10; i++) {
      var a = (rot || 0) + Math.PI * i / 5 - Math.PI / 2, rr = i % 2 ? r * 0.382 : r;
      pts.push((cx + rr * Math.cos(a)).toFixed(2) + ',' + (cy + rr * Math.sin(a)).toFixed(2));
    }
    return '<polygon points="' + pts.join(' ') + '" fill="#ffde00"/>';
  }
  function usStars() {
    var out = '';
    for (var r = 0; r < 9; r++) for (var c = 0; c < (r % 2 ? 5 : 6); c++)
      out += '<circle cx="' + (1.1 + c * 2 + (r % 2 ? 1 : 0)) + '" cy="' + (0.8 + r * 1.15).toFixed(2) + '" r=".42" fill="#fff"/>';
    return out;
  }
  function usStripes() {
    var out = '', h = 20 / 13;
    for (var i = 1; i < 13; i += 2) out += '<rect y="' + (i * h).toFixed(3) + '" width="30" height="' + h.toFixed(3) + '" fill="#fff"/>';
    return out;
  }
  var FLAG_SVG = {
    'en': '<rect width="30" height="20" fill="#b22234"/>' + usStripes() + '<rect width="12" height="' + (20 * 7 / 13).toFixed(3) + '" fill="#3c3b6e"/>' + usStars(),
    'pt-BR': '<rect width="30" height="20" fill="#009c3b"/><polygon points="3,10 15,2.2 27,10 15,17.8" fill="#ffdf00"/><circle cx="15" cy="10" r="4.6" fill="#002776"/>' +
             '<path d="M10.5 9.1 Q15 7.9 19.4 11.3" stroke="#fff" stroke-width=".9" fill="none"/>',
    'es': '<rect width="30" height="20" fill="#aa151b"/><rect y="5" width="30" height="10" fill="#f1bf00"/>',
    'fr': '<rect width="30" height="20" fill="#fff"/><rect width="10" height="20" fill="#0055a4"/><rect x="20" width="10" height="20" fill="#ef4135"/>',
    'de': '<rect width="30" height="20" fill="#ffce00"/><rect width="30" height="6.67" fill="#000"/><rect y="6.67" width="30" height="6.67" fill="#dd0000"/>',
    'it': '<rect width="30" height="20" fill="#fff"/><rect width="10" height="20" fill="#009246"/><rect x="20" width="10" height="20" fill="#ce2b37"/>',
    'ja': '<rect width="30" height="20" fill="#fff"/><circle cx="15" cy="10" r="6" fill="#bc002d"/>',
    'ru': '<rect width="30" height="20" fill="#fff"/><rect y="6.67" width="30" height="6.67" fill="#0039a6"/><rect y="13.33" width="30" height="6.67" fill="#d52b1e"/>',
    'ar': '<rect width="30" height="20" fill="#006c35"/><path d="M8 8.2h14M9 8.9h12" stroke="#fff" stroke-width=".9"/><path d="M8.5 12.6h12" stroke="#fff" stroke-width=".8"/><path d="M19.5 12.1l1.6.5-1.6.5" fill="#fff"/>',
    'zh': '<rect width="30" height="20" fill="#ee1c25"/>' + star(5, 5, 3) + star(10, 2, 1, 0.9) + star(12, 4, 1, 0.5) + star(12, 7, 1, 0) + star(10, 9, 1, -0.5),
  };
  function flagSvg(code) {
    return '<svg class="flag" viewBox="0 0 30 20" width="21" height="14" aria-hidden="true"><defs><clipPath id="fc-' + code + '-' + (++flagN) +
      '"><rect width="30" height="20" rx="3"/></clipPath></defs><g clip-path="url(#fc-' + code + '-' + flagN + ')">' + FLAG_SVG[code] + '</g></svg>';
  }
  var flagN = 0;
  var K_LANG = 'ndeck_lang';
  var ATTRS = ['placeholder', 'title', 'aria-label', 'alt'];
  var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, TEXTAREA: 1, NOSCRIPT: 1 };
  var BASE = (function () {
    var s = document.currentScript;
    return s && s.src ? s.src.replace(/i18n\.js(\?.*)?$/, 'i18n/') : '/static/deck/i18n/';
  }());

  var current = 'en';
  var ready = false;                   // the language file is in and the page has been translated
  var waiting = [];
  var exact = Object.create(null);     // "Pages" → "Páginas"
  var patterns = [];                   // [{ re, order:[n…], out }]
  var cache = new Map();               // normalised source → translation | null
  var observer = null;

  function entry(code) { return LANGS.filter(function (l) { return l.code === code; })[0] || LANGS[0]; }
  function getLang() { try { return localStorage.getItem(K_LANG) || 'en'; } catch (e) { return 'en'; } }

  /* Arabic reads right to left: the page is mirrored at once (this script runs in <head>, after the
     stylesheets), with Bootstrap's own right-to-left stylesheet. */
  var RTL_CSS = 'https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.rtl.min.css';
  var RTL_SRI = 'sha384-PJsj/BTMqILvmcej7ulplguok8ag4xFTPryRq8xevL7eBYSmpXKcbNVuy+P0RMgq';
  (function rtl() {
    if (!entry(getLang()).rtl) return;
    document.documentElement.setAttribute('dir', 'rtl');
    var links = document.querySelectorAll('link[rel="stylesheet"][href*="bootstrap.min.css"]');
    Array.prototype.forEach.call(links, function (l) { l.integrity = RTL_SRI; l.href = RTL_CSS; });
  }());

  /* ── phrase tables ─────────────────────────────────────────────────────── */
  function install(dict) {
    exact = Object.create(null); patterns = []; cache.clear();
    dict = dict || {};
    Object.keys(dict).forEach(function (src) {
      var out = dict[src];
      if (!/\{\d+\}/.test(src)) { exact[src] = out; return; }
      var order = [], literal = 0, words = false;
      var re = src.split(/\{(\d+)\}/).map(function (part, i) {
        if (i % 2) { order.push(part); return '([\\s\\S]*?)'; }
        literal += part.length;
        if (/[A-Za-z]/.test(part)) words = true;
        return part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      }).join('');
      patterns.push({ re: new RegExp('^' + re + '$'), order: order, out: out, weight: literal, bare: !words });
    });
    patterns.sort(function (a, b) { return b.weight - a.weight; });
  }

  function lookup(core) {
    var hit = exact[core];
    if (hit !== undefined) return hit;
    for (var i = 0; i < patterns.length; i++) {
      var m = core.match(patterns[i].re);
      if (!m) continue;
      var p = patterns[i], changed = false;
      var res = p.out.replace(/\{(\d+)\}/g, function (_, n) {
        var v = m[p.order.indexOf(n) + 1];
        if (v === undefined) return '';
        var t = translate(v);
        if (t !== v) changed = true;
        return t;
      });
      // "{1}: {2}" has no words of its own: it only applies when a part is a known phrase
      if (p.bare && !changed) continue;
      return res;
    }
    return null;
  }

  /* Translate one string, keeping its surrounding whitespace. Unknown text comes back unchanged. */
  function translate(s) {
    if (current === 'en' || !s) return s;
    var m = /^(\s*)([\s\S]*?)(\s*)$/.exec(s);
    var core = m[2].replace(/\s+/g, ' ');
    if (!core) return s;
    var out = cache.get(core);
    if (out === undefined) { out = lookup(core); cache.set(core, out); }
    return out === null ? s : m[1] + out + m[3];
  }

  /* ── the DOM walk ──────────────────────────────────────────────────────── */
  function skipped(node) {
    for (var el = node.nodeType === 1 ? node : node.parentNode; el && el.nodeType === 1; el = el.parentNode) {
      if (SKIP_TAGS[el.tagName] || el.hasAttribute('data-no-t') || el.isContentEditable) return true;
    }
    return false;
  }

  /* A node we've translated remembers its English source (__src) and what we wrote (__out); if the page
     later writes different text into it, that is a new source. */
  function doText(node) {
    var src = node.__out !== undefined && node.data === node.__out ? node.__src : node.data;
    var out = translate(src);
    node.__src = src; node.__out = out;
    if (node.data !== out) node.data = out;
  }

  function doAttrs(el) {
    for (var i = 0; i < ATTRS.length; i++) {
      var a = ATTRS[i];
      if (!el.hasAttribute(a)) continue;
      var rec = el.__attr || (el.__attr = {});
      var now = el.getAttribute(a);
      var src = rec[a] && rec[a].out === now ? rec[a].src : now;
      var out = translate(src);
      rec[a] = { src: src, out: out };
      if (now !== out) el.setAttribute(a, out);
    }
  }

  function walk(root) {
    if (!root || skipped(root)) return;
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 9) return;
    if (root.nodeType === 1) doAttrs(root);
    var tw = document.createTreeWalker(root.nodeType === 9 ? root.documentElement : root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) {
        if (n.nodeType === 1 && (SKIP_TAGS[n.tagName] || n.hasAttribute('data-no-t'))) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    var n;
    while ((n = tw.nextNode())) { if (n.nodeType === 3) doText(n); else doAttrs(n); }
  }

  function observe() {
    if (observer || !window.MutationObserver) return;
    observer = new MutationObserver(function (records) {
      records.forEach(function (r) {
        if (r.type === 'childList') r.addedNodes.forEach(walk);
        else if (r.type === 'characterData') { if (!skipped(r.target)) doText(r.target); }
        else if (r.type === 'attributes') { if (!skipped(r.target)) doAttrs(r.target); }
      });
    });
    observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }

  function applyAll() {
    ready = true;
    updateBtn();
    document.documentElement.setAttribute('lang', current);
    if (current !== 'en') { walk(document); observe(); }   // English: nothing to do, no observer
    waiting.splice(0).forEach(function (fn) { try { fn(); } catch (e) { /* a listener must not break translation */ } });
  }

  /* ── language files ────────────────────────────────────────────────────── */
  function load(code, done) {
    if (code === 'en') { install({}); done(); return; }
    var s = document.createElement('script');
    s.src = BASE + code + '.js';
    s.onload = function () { done(); };
    s.onerror = function () { install({}); done(); };
    document.head.appendChild(s);
  }
  /* Called by each phrase file as it loads. */
  function register(code, dict) { if (code === current) install(dict); }

  /* The page reloads: what the panel drew with the old language is drawn again from English. */
  function setLang(code) {
    code = entry(code).code;
    try { localStorage.setItem(K_LANG, code); } catch (e) {}
    try { window.dispatchEvent(new CustomEvent('ndeck:lang', {detail: code})); } catch (e) {}   // e.g. saved to the profile
    location.reload();
  }

  /* ── language selector ─────────────────────────────────────────────────── */
  function updateBtn() {
    var e = entry(current);
    var flagEl = document.querySelector('.lang-btn .lang-flag');
    if (flagEl) flagEl.innerHTML = flagSvg(e.flag);
    document.querySelectorAll('.lang-opt').forEach(function (el) {
      var active = el.dataset.code === current;
      el.classList.toggle('active', active);
      el.setAttribute('aria-selected', active ? 'true' : 'false');
    });
  }

  function buildSelector() {
    var host = document.querySelector('[data-lang-host]');
    if (!host || document.querySelector('.lang-selector')) return;
    var wrap = document.createElement('div');
    wrap.className = 'lang-selector';

    var btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'lang-btn';
    btn.setAttribute('aria-haspopup', 'listbox'); btn.setAttribute('aria-expanded', 'false');
    btn.setAttribute('aria-label', 'Select language'); btn.setAttribute('title', 'Language of the web panel');
    btn.innerHTML = '<span class="lang-flag">' + flagSvg(entry(current).flag) + '</span><span class="lang-chevron">▼</span>';

    var menu = document.createElement('div');
    menu.className = 'lang-menu'; menu.setAttribute('role', 'listbox');
    LANGS.forEach(function (l) {
      var opt = document.createElement('button');
      opt.type = 'button'; opt.className = 'lang-opt'; opt.dataset.code = l.code;
      opt.setAttribute('role', 'option');
      opt.innerHTML = '<span class="lo-flag">' + flagSvg(l.flag) + '</span><span class="lo-name" data-no-t>' + l.name + '</span><span class="lo-native" data-no-t>' + l.native + '</span>';
      opt.addEventListener('click', function () { close(); if (l.code !== current) setLang(l.code); });
      menu.appendChild(opt);
    });
    function close() { menu.classList.remove('open'); btn.setAttribute('aria-expanded', 'false'); }
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      var open = !menu.classList.contains('open');
      menu.classList.toggle('open', open); btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    document.addEventListener('click', close);
    wrap.appendChild(menu); wrap.appendChild(btn);
    host.appendChild(wrap);
  }

  /* Native dialogs: translate the message before it is shown, line by line (a "- " bullet stays), so the
     line breaks survive and each line matches its own row. */
  function translateLines(msg) {
    return msg.split('\n').map(function (line) {
      var m = /^(\s*(?:[-•]\s+)?)([\s\S]*)$/.exec(line);
      return m[1] + translate(m[2]);
    }).join('\n');
  }
  ['alert', 'confirm', 'prompt'].forEach(function (name) {
    var orig = window[name];
    if (typeof orig !== 'function') return;
    window[name] = function (msg) {
      var args = Array.prototype.slice.call(arguments);
      if (typeof msg === 'string') args[0] = translateLines(msg);
      return orig.apply(window, args);
    };
  });

  /* ── boot ──────────────────────────────────────────────────────────────── */
  function boot() {
    current = entry(getLang()).code;
    buildSelector();
    load(current, applyAll);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();

  /* Run `fn` once the language file is loaded (immediately if it already is). */
  function whenReady(fn) { if (ready) fn(); else waiting.push(fn); }

  window.ndeckI18n = {
    whenReady: whenReady,
    setLang: setLang, getLang: getLang, register: register,
    /* Translate an English string (for code that builds text itself). */
    t: translate,
    /* BCP-47 locale of the chosen language, for Intl / toLocaleString. */
    locale: function () { return entry(current).locale; },
    languages: LANGS,
  };
}());
