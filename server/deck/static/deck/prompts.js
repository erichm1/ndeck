/* Prompts tab: the local model (Ollama, deck/llm.py) answers prompts typed or spoken on the deck or here.
   Prompts.mount(el, {api, esc, toast, ask}) -> {show(), hide()}. The prompt now (from the deck or this panel)
   streams in; speech to text listens on this PC's microphone, the answer is read on the PC and/or the deck. */
(function (root) {
'use strict';
const FAST_MS = 900, SLOW_MS = 4000;

function mount(el, {api, esc, toast, ask}) {
  let st = null, timer = null, shown = false, lastVer = -1, lastLver = -1, ollamaAt = 0, formDirty = false;
  const $ = s => el.querySelector(s);
  const fmtTime = iso => { const d = new Date(iso); return d.toLocaleString(undefined, {day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'}); };
  const SRC = {deck: ['bi-grid-3x3-gap', 'Deck'], web: ['bi-window', 'Web panel']};
  const STATE = {run: 'Answering…', done: 'Done', error: 'Failed', stop: 'Stopped', wait: 'Waiting'};

  el.innerHTML = `
    <div class="pr-top">
      <h2 class="pr-title"><i class="bi bi-chat-square-text"></i>Prompts <span class="vault-premium">PREMIUM</span></h2>
      <span class="pr-ol" id="prOl"><i></i><span>Checking Ollama…</span></span>
      <span class="muted small ms-auto">Answered by a small model on this PC: nothing leaves it.</span>
    </div>
    <div class="row g-3">
      <div class="col-xl-7">
        <div class="panel mb-3">
          <div class="panel-h"><i class="bi bi-broadcast"></i>The prompt now <span class="ms-auto pr-src" id="prSrc"></span></div>
          <div class="panel-b">
            <div id="prNow" class="pr-now"><div class="muted">No prompt yet. Type one below, or open a Prompt key on the deck.</div></div>
            <div class="d-flex flex-wrap gap-2 mt-2">
              <button class="btn btn-sm btn-ghost" id="prSpeak"><i class="bi bi-volume-up me-1"></i>Read aloud</button>
              <button class="btn btn-sm btn-ghost" id="prStop"><i class="bi bi-stop-circle me-1"></i>Stop</button>
              <button class="btn btn-sm btn-ghost" id="prCopy"><i class="bi bi-clipboard me-1"></i>Copy the answer</button>
            </div>
          </div>
        </div>
        <div class="panel mb-3">
          <div class="panel-h"><i class="bi bi-pencil-square"></i>New prompt</div>
          <div class="panel-b">
            <textarea class="form-control" id="prText" rows="3" maxlength="2000" placeholder="Ask anything… (Ctrl+Enter sends)" aria-label="Prompt"></textarea>
            <div class="pr-heard d-none" id="prHeard"><span class="pr-lvl"><i id="prLvl"></i></span><span id="prHeardT"></span></div>
            <div class="d-flex flex-wrap gap-2 mt-2 align-items-center">
              <button class="btn btn-sm btn-ghost" id="prMic" title="Speak your prompt: this PC's microphone, recognised offline"><i class="bi bi-mic me-1"></i>Speak</button>
              <button class="btn btn-sm btn-acc ms-auto" id="prSend"><i class="bi bi-send me-1"></i>Send</button>
            </div>
          </div>
        </div>
        <div class="panel">
          <div class="panel-h"><i class="bi bi-clock-history"></i>History <button class="btn btn-sm btn-ghost ms-auto" id="prClear"><i class="bi bi-trash3 me-1"></i>Clear</button></div>
          <div class="panel-b" id="prHist"></div>
        </div>
      </div>
      <div class="col-xl-5">
        <form class="panel" id="prSet" autocomplete="off">
          <div class="panel-h"><i class="bi bi-sliders"></i>Settings</div>
          <div class="panel-b">
            <label class="form-label" for="prModel">Model</label>
            <div class="d-flex gap-2 mb-1"><select class="form-select form-select-sm" name="model" id="prModel"></select></div>
            <div class="d-flex gap-2 mb-1"><input class="form-control form-control-sm" id="prPullName" placeholder="Another model, e.g. llama3.2:1b" aria-label="Another model">
              <button type="button" class="btn btn-sm btn-ghost text-nowrap" id="prPull"><i class="bi bi-download me-1"></i>Download</button></div>
            <div class="muted small mb-3" id="prPullSt">Small models answer fast on a laptop: qwen2.5:1.5b, llama3.2:1b, gemma3:1b.</div>
            <div class="row g-2 mb-3">
              <div class="col-sm-6"><label class="form-label" for="prWords">Answer length (words at most)</label>
                <input class="form-control form-control-sm" type="number" min="20" max="400" step="10" name="max_words" id="prWords"></div>
              <div class="col-sm-6"><label class="form-label" for="prUrl">Ollama address</label>
                <input class="form-control form-control-sm" name="ollama_url" id="prUrl"></div>
            </div>
            <label class="form-label" for="prSys">Extra instructions for the model</label>
            <textarea class="form-control form-control-sm mb-3" rows="2" maxlength="1000" name="system" id="prSys" placeholder="e.g. Answer like a friendly teacher."></textarea>
            <h6 class="fc-h">Speech</h6>
            <div class="row g-2 mb-2">
              <div class="col-sm-6"><label class="form-label" for="prLang">Language (speech to text and voice)</label>
                <select class="form-select form-select-sm" name="lang" id="prLang"></select></div>
              <div class="col-sm-6"><label class="form-label" for="prWhere">Read answers on</label>
                <select class="form-select form-select-sm" name="speak" id="prWhere"></select></div>
              <div class="col-sm-6"><label class="form-label" for="prVoice">Voice</label>
                <select class="form-select form-select-sm" name="voice" id="prVoice"></select></div>
              <div class="col-sm-6 d-flex align-items-end"><div class="form-check form-switch"><input class="form-check-input" type="checkbox" role="switch" name="auto_speak" id="prAuto">
                <label class="form-check-label" for="prAuto">Read every answer when it ends</label></div></div>
            </div>
            <p class="muted small mb-3">The deck has no microphone: its mic key listens on this PC's microphone (Vosk, offline; the model of a language, about 50 MB, downloads the first time). The deck plays answers on a small speaker wired to its SPEAK connector.</p>
            <button class="btn btn-sm btn-acc"><i class="bi bi-check2 me-1"></i>Save</button>
          </div>
        </form>
      </div>
    </div>`;

  async function load(withOllama) {
    try {
      st = await api('/api/prompts/' + (withOllama ? '?ollama=1' : ''));
      if (withOllama) ollamaAt = Date.now();
      render();
    } catch (e) { /* the next round tries again */ }
  }
  async function act(what, json = {}) {
    try { st = await api('/api/prompts/' + what + '/', {method: 'POST', json}); ollamaAt = Date.now(); render(); return true; }
    catch (e) { toast(e.message, true); return false; }
  }

  function renderOllama() {
    const o = st.ollama; if (!o) return;
    const b = $('#prOl');
    b.className = 'pr-ol ' + (o.ok ? 'ok' : 'bad');
    b.innerHTML = o.ok ? `<i></i><span>Ollama ${esc(o.version)}</span>`
      : `<i></i><span>${esc(o.error)}</span>${o.installed ? '<button type="button" class="btn btn-sm btn-ghost ms-2" id="prStart">Start</button>' : ' <a class="ms-2" href="https://ollama.com/download" target="_blank" rel="noopener">ollama.com</a>'}`;
    const s = b.querySelector('#prStart'); if (s) s.onclick = () => act('start');
    const sel = $('#prModel'), cur = st.settings.model;
    const names = o.models.map(m => m.name);
    if (!names.includes(cur)) names.unshift(cur);
    if (!formDirty) sel.innerHTML = names.map(n => {
      const m = o.models.find(x => x.name === n);
      return `<option value="${esc(n)}"${n === cur ? ' selected' : ''}>${esc(n)} (${m ? (m.size / 1e9).toFixed(1) + ' GB' : 'not downloaded'})</option>`;
    }).join('');
    const p = st.pull || {};
    $('#prPullSt').textContent = p.on ? `${p.model}: ${p.status}${p.total ? ` ${Math.round(p.done / p.total * 100)}%` : ''}`
      : p.error ? `${p.model}: ${p.error}` : p.model ? `${p.model}: ${p.status}` : $('#prPullSt').textContent;
  }

  function renderForm() {
    if (formDirty) return;
    const s = st.settings, f = $('#prSet');
    f.max_words.value = s.max_words; f.ollama_url.value = s.ollama_url; f.system.value = s.system; f.auto_speak.checked = s.auto_speak;
    f.lang.innerHTML = st.choices.lang.map(([v, n]) => `<option value="${v}"${v === s.lang ? ' selected' : ''}>${esc(n)}</option>`).join('');
    f.speak.innerHTML = st.choices.speak.map(([v, n]) => `<option value="${v}"${v === s.speak ? ' selected' : ''}>${esc(n)}</option>`).join('');
    const vs = (st.speech.voices || []);
    f.voice.innerHTML = `<option value="">One for the language</option>` +
      vs.map(v => `<option value="${esc(v.name)}"${v.name === s.voice ? ' selected' : ''}>${esc(v.name)} (${esc(v.lang)})</option>`).join('');
  }

  function renderNow() {
    const L = st.live;
    if (!L.id) return;
    const src = SRC[L.source] || SRC.web;
    $('#prSrc').innerHTML = `<i class="bi ${src[0]} me-1"></i>${src[1]}`;
    const secs = L.started ? Math.max(0, Math.round(Date.now() / 1000 - L.started)) : 0;
    $('#prNow').innerHTML = `<div class="pr-q">${esc(L.text)}</div>
      <div class="pr-a${L.state === 'error' ? ' bad' : ''}">${esc(L.answer)}${L.state === 'run' ? '<span class="pr-caret"></span>' : ''}</div>
      <div class="pr-meta">${L.state === 'run' ? '<span class="spinner-border spinner-border-sm me-1"></span>' : ''}${STATE[L.state] || ''}${L.state === 'run' ? ` ${secs} s` : ''}
        · ${esc(L.model)}${L.error ? ` · <span class="bad">${esc(L.error)}</span>` : ''}</div>`;
  }

  function renderSpeech() {
    const s = st.speech, mic = $('#prMic'), h = $('#prHeard');
    const on = s.listen === 1 || s.listen === 4;
    mic.classList.toggle('on', on);
    mic.innerHTML = on ? '<i class="bi bi-mic-fill me-1"></i>Listening…' : '<i class="bi bi-mic me-1"></i>Speak';
    h.classList.toggle('d-none', !on && s.listen !== 3);
    $('#prHeardT').textContent = s.listen === 4 || s.listen === 3 ? s.msg : (s.heard || 'Speak now…');
    $('#prLvl').style.width = Math.min(100, s.level * 600) + '%';
    if (s.lver !== lastLver) {
      if (lastLver >= 0 && s.listen === 2) {                 // heard: into the box (the deck takes it too)
        if (s.heard) { const t = $('#prText'); t.value = (t.value.trim() ? t.value.trim() + ' ' : '') + s.heard; t.focus(); }
        else toast(s.msg || 'Nothing heard', true);
      }
      lastLver = s.lver;
    }
    $('#prSpeak').classList.toggle('on', !!s.speaking);
  }

  function renderHist() {
    const h = st.history;
    $('#prHist').innerHTML = h.length ? h.map(p => `<details class="pr-h"><summary><i class="bi ${(SRC[p.source] || SRC.web)[0]}"></i>
        <span class="pr-h-q">${esc(p.text)}</span><span class="muted small text-nowrap">${fmtTime(p.created)}${p.seconds != null ? ` · ${p.seconds} s` : ''}</span></summary>
        <div class="pr-h-a${p.state === 'error' ? ' bad' : ''}">${esc(p.answer || p.error || STATE[p.state] || '')}</div>
        <div class="muted small">${esc(p.model)}</div></details>`).join('')
      : '<div class="muted">Nothing asked yet.</div>';
  }

  function render() {
    if (!st) return;
    renderOllama(); renderForm(); renderSpeech();
    if (st.live.ver !== lastVer) { renderNow(); renderHist(); lastVer = st.live.ver; }
    else if (st.live.state === 'run') renderNow();
  }

  function loop() {
    clearTimeout(timer);
    if (!shown) return;
    const fast = st && (st.live.state === 'run' || [1, 4].includes(st.speech.listen) || st.speech.speaking || (st.pull && st.pull.on));
    load(Date.now() - ollamaAt > 20000 || (st && st.pull && st.pull.on)).finally(() => { timer = setTimeout(loop, fast ? FAST_MS : SLOW_MS); });
  }

  async function send() {
    const t = $('#prText').value.trim();
    if (!t) return;
    try {
      st = await api('/api/prompts/', {method: 'POST', json: {text: t}});
      $('#prText').value = ''; render(); loop();
    } catch (e) { toast(e.message, true); }
  }
  $('#prSend').onclick = send;
  $('#prText').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } });
  $('#prMic').onclick = async () => {
    if (st && [1, 4].includes(st.speech.listen)) { await act('stop'); return; }
    if (await act('listen')) loop();
  };
  $('#prSpeak').onclick = async () => { if (await act('speak')) loop(); };
  $('#prStop').onclick = () => act('stop');
  $('#prCopy').onclick = async () => {
    const a = st && st.live.answer; if (!a) return;
    try { await navigator.clipboard.writeText(a); toast('Copied'); } catch (e) { toast(e.message, true); }
  };
  $('#prClear').onclick = async () => { if (await ask('Delete every prompt in the history?', {ok: 'Delete', danger: true})) { lastVer = -1; act('clear'); } };
  $('#prPull').onclick = async () => {
    const m = $('#prPullName').value.trim(); if (!m) return;
    if (await act('pull', {model: m})) { $('#prPullName').value = ''; loop(); }
  };
  const f = $('#prSet');
  f.addEventListener('input', () => { formDirty = true; });
  f.addEventListener('submit', async e => {
    e.preventDefault();
    try {
      st = await api('/api/prompts/settings/', {method: 'POST', json: {model: f.model.value, ollama_url: f.ollama_url.value,
        system: f.system.value, max_words: +f.max_words.value, lang: f.lang.value, speak: f.speak.value, voice: f.voice.value,
        auto_speak: f.auto_speak.checked}});
      formDirty = false; ollamaAt = 0; render(); toast('Saved'); load(true);
    } catch (err) { toast(err.message, true); }
  });

  return {
    show() { shown = true; load(true).then(loop); },
    hide() { shown = false; clearTimeout(timer); },
  };
}

root.Prompts = {mount};
})(window);
