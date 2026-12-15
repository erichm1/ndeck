/* Prompts tab: the local model (Ollama, deck/llm.py) answers prompts typed or spoken on the deck or here.
   Prompts.mount(el, {api, esc, toast, ask}) -> {show(), hide()}. The conversation now (from the deck or this panel)
   streams in; each prompt is sent with the turns before it, and with what the memory (deck/rag.py) finds in the
   notes and files, older conversations and the deck's configuration. Speech to text listens on this PC's
   microphone; the answer is read on the PC and/or the deck.
   Like Trading, the tab opens with a code from the deck (/api/prompts/gate/): for this login, while the deck is
   online, and it locks again after a while without use. */
(function (root) {
'use strict';
const FAST_MS = 900, SLOW_MS = 4000;

function mount(el, {api: api0, esc, toast, ask}) {
  const api = (path, opts = {}) => api0(path, {...opts, headers: {...(opts.headers || {}), 'X-NDeck-Panel': '1'}});
  const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  let gate = null, openLeft = 0, codeLeft = 0, tick = null;
  let st = null, timer = null, shown = false, lastVer = -1, lastLver = -1, lastKey = '', ollamaAt = 0, formDirty = false;
  let goOn = null;                                    // an older conversation the next prompt continues: {uid, title}
  let editing = null;                                 // the note being changed (its uid)
  const $ = s => el.querySelector(s);
  const fmtTime = iso => { const d = new Date(iso); return d.toLocaleString(undefined, {day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'}); };
  const SRC = {deck: ['bi-grid-3x3-gap', 'Deck'], web: ['bi-window', 'Web panel']};
  const STATE = {run: 'Answering…', done: 'Done', error: 'Failed', stop: 'Stopped', wait: 'Waiting', ask: 'Waiting for your Confirm'};
  const KIND = {note: ['bi-journal-text', 'Note or file'], chat: ['bi-chat-left-dots', 'Earlier conversation'], config: ['bi-grid-3x3-gap', 'Deck configuration'], market: ['bi-graph-up-arrow', 'Markets']};

  el.innerHTML = `
    <div class="pr-top">
      <h2 class="pr-title"><i class="bi bi-chat-square-text"></i>Prompts <span class="vault-premium">PREMIUM</span></h2>
      <span class="pr-ol pr-open d-none" id="prOl"><i></i><span>Checking Ollama…</span></span>
      <span class="muted small ms-auto pr-open d-none">Answered by a small model on this PC: nothing leaves it.</span>
      <span class="muted small d-none" id="prTimer"></span>
      <button class="btn btn-sm btn-ghost d-none" id="prLockBtn" title="Close Prompts now"><i class="bi bi-lock me-1"></i>Lock</button>
    </div>
    <div class="panel vault-gate d-none" id="prGate"><div class="panel-b py-4">
      <div class="vault-badge mb-3" id="prGateBadge"><i class="bi bi-lock-fill"></i></div>
      <h5 id="prGateTitle">Prompts is locked</h5>
      <p class="muted" id="prGateText">Open it with a code, either way:</p>
      <div class="vault-ways">
        <button type="button" class="vault-way pr-way" data-pway="deck"><i class="bi bi-display"></i><b>Code on the deck</b>
          <small>The deck shows 6 digits: type them here</small></button>
        <button type="button" class="vault-way pr-way" data-pway="pc"><i class="bi bi-grid-3x3-gap"></i><b>Code on this PC</b>
          <small>Type the 6 digits on the deck's keypad</small></button>
      </div>
      <div id="prPcWay" class="d-none mt-3">
        <div class="vault-pc-code" id="prPcCode">--- ---</div>
        <div class="muted small mt-2" id="prPcNote"></div>
        <button type="button" class="btn btn-sm btn-ghost mt-1" data-pway="pc"><i class="bi bi-arrow-repeat me-1"></i>New code (opens the keypad again)</button>
      </div>
      <form id="prCodeForm" class="d-none mt-3" autocomplete="off">
        <input id="prCodeIn" class="form-control vault-code" inputmode="numeric" maxlength="7" placeholder="······" aria-label="The 6-digit code on the deck">
        <div class="muted small mt-2" id="prCodeNote"></div>
        <button class="btn btn-acc mt-2"><i class="bi bi-unlock me-1"></i>Open Prompts</button>
      </form>
    </div></div>
    <div class="row g-3 d-none" id="prMain">
      <div class="col-xl-7">
        <div class="panel mb-3">
          <div class="panel-h"><i class="bi bi-chat-dots"></i>The conversation now <span class="ms-2 pr-src" id="prSrc"></span>
            <button class="btn btn-sm btn-ghost ms-auto" id="prNew" title="The next prompt starts without the turns before"><i class="bi bi-plus-lg me-1"></i>New conversation</button></div>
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
          <div class="panel-h"><i class="bi bi-pencil-square"></i>New prompt <span class="ms-auto muted small fw-normal" id="prWhere2"></span></div>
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
          <div class="panel-h"><i class="bi bi-clock-history"></i>Conversations <button class="btn btn-sm btn-ghost ms-auto" id="prClear"><i class="bi bi-trash3 me-1"></i>Clear</button></div>
          <div class="panel-b" id="prHist"></div>
        </div>
      </div>
      <div class="col-xl-5">
        <div class="panel mb-3">
          <div class="panel-h"><i class="bi bi-journal-bookmark"></i>Notes and files</div>
          <div class="panel-b">
            <p class="muted small mb-2">The model looks these up before it answers, with older conversations and the deck's configuration.</p>
            <input class="form-control form-control-sm mb-2" id="prNoteT" maxlength="160" placeholder="Title (optional)" aria-label="Title">
            <textarea class="form-control form-control-sm mb-2" id="prNoteX" rows="3" placeholder="Something the model should know, e.g. My Wi-Fi is called Home and my cat is Mingau." aria-label="Note"></textarea>
            <div class="d-flex flex-wrap gap-2 align-items-center mb-2">
              <button class="btn btn-sm btn-acc" id="prNoteAdd"><i class="bi bi-plus-lg me-1"></i>Add the note</button>
              <button class="btn btn-sm btn-ghost d-none" id="prNoteCancel">Cancel</button>
              <label class="btn btn-sm btn-ghost ms-auto mb-0" title="Text, Markdown, PDF or Word (.docx), up to 10 MB"><i class="bi bi-upload me-1"></i>Send a file
                <input type="file" id="prFile" class="d-none" accept=".txt,.md,.markdown,.csv,.json,.log,.ini,.yaml,.yml,.xml,.html,.htm,.py,.js,.pdf,.docx"></label>
            </div>
            <div id="prNotes"></div>
          </div>
        </div>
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
            <h6 class="fc-h">Actions</h6>
            <div class="form-check form-switch mb-1"><input class="form-check-input" type="checkbox" role="switch" name="actions" id="prAct">
              <label class="form-check-label" for="prAct">Prompts can act on the deck, NUI.os and Windows</label></div>
            <div class="form-text mb-3">A fixed list: Sync, brightness, a screen on the deck, media and volume keys, open an app or a site, lock the PC, the position on the clock. Reading runs at once; a change runs only after you tap Confirm, here or on the deck.</div>
            <h6 class="fc-h">Memory</h6>
            <div class="row g-2 mb-2">
              <div class="col-sm-6"><label class="form-label" for="prTurns">Earlier turns sent with a prompt</label>
                <input class="form-control form-control-sm" type="number" min="0" max="20" name="memory_turns" id="prTurns"></div>
              <div class="col-sm-6"><label class="form-label" for="prMins">New conversation after (minutes of quiet)</label>
                <input class="form-control form-control-sm" type="number" min="0" max="1440" step="5" name="memory_minutes" id="prMins"></div>
            </div>
            <div class="form-check form-switch mb-1"><input class="form-check-input" type="checkbox" role="switch" name="rag" id="prRag">
              <label class="form-check-label" for="prRag">Look things up before answering</label></div>
            <div class="d-flex flex-wrap gap-3 mb-2 ms-4 small">
              <div class="form-check"><input class="form-check-input" type="checkbox" name="rag_notes" id="prRagN"><label class="form-check-label" for="prRagN">Notes and files</label></div>
              <div class="form-check"><input class="form-check-input" type="checkbox" name="rag_chats" id="prRagC"><label class="form-check-label" for="prRagC">Older conversations</label></div>
              <div class="form-check"><input class="form-check-input" type="checkbox" name="rag_config" id="prRagD"><label class="form-check-label" for="prRagD">The deck's configuration</label></div>
              <div class="form-check" title="Your paper account, its trades, the bot and the forecasts: only for prompts sent from here while Trading is open"><input class="form-check-input" type="checkbox" name="rag_market" id="prRagM"><label class="form-check-label" for="prRagM">The markets (with Trading open)</label></div>
            </div>
            <div class="row g-2 mb-1">
              <div class="col-sm-4"><label class="form-label" for="prK">Pieces at most</label>
                <input class="form-control form-control-sm" type="number" min="1" max="10" name="rag_k" id="prK"></div>
              <div class="col-sm-8"><label class="form-label" for="prEmb">Embedding model (search by meaning)</label>
                <div class="d-flex gap-2"><input class="form-control form-control-sm" name="embed_model" id="prEmb">
                  <button type="button" class="btn btn-sm btn-ghost text-nowrap" id="prEmbPull" title="Download it in Ollama"><i class="bi bi-download"></i></button></div></div>
            </div>
            <div class="muted small mb-3"><span id="prMem"></span> <a href="#" id="prReindex">Index again</a></div>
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

  // ---- the lock: like Trading's ----
  const isLocked = e => /locked|Plug in|premium/.test(e.message);
  async function gateRefresh() {
    try { gate = await api('/api/prompts/gate/'); } catch (e) { return false; }
    const g = gate, open = g.open;
    $('#prGate').classList.toggle('d-none', open);
    $('#prMain').classList.toggle('d-none', !open);
    $('#prLockBtn').classList.toggle('d-none', !open);
    $('#prTimer').classList.toggle('d-none', !open);
    el.querySelectorAll('.pr-open').forEach(e => e.classList.toggle('d-none', !open));   // locked: the name and the lock only
    if (open) { openLeft = g.open_s; return true; }
    clearTimeout(timer);
    $('#prGateBadge').classList.toggle('is-off', !g.deck_online);
    $('#prGateTitle').textContent = g.deck_online ? 'Prompts is locked' : 'Plug in your NDeck';
    $('#prGateText').textContent = g.deck_online
      ? 'Send a code to your deck, then type the 6 digits it shows. Prompts opens for this login only.'
      : 'Prompts opens only while your deck is online: connect it to the WiFi and wait for its next check.';
    el.querySelectorAll('[data-pway]').forEach(b => b.disabled = !g.deck_online);
    codeLeft = g.code_s;
    gateWay(g.code_s ? g.code_via : '', g.pc_code);
    return false;
  }
  function gateWay(via, pcCode = '') {
    $('#prCodeForm').classList.toggle('d-none', via !== 'deck');
    $('#prPcWay').classList.toggle('d-none', via !== 'pc');
    el.querySelectorAll('.pr-way').forEach(b => b.classList.toggle('d-none', !!via && codeLeft > 0));
    if (via === 'pc') $('#prPcCode').textContent = pcCode.slice(0, 3) + ' ' + pcCode.slice(3);
    codeNote();
  }
  function codeNote() {
    const tries = gate && gate.code_tries < 5 ? ` · ${gate.code_tries} tries left` : '';
    $('#prCodeNote').textContent = codeLeft > 0
      ? `On your deck's screen now · expires in ${mmss(codeLeft)}${tries}` : 'The code expired: ask for a new one.';
    $('#prPcNote').textContent = codeLeft > 0
      ? `Type it on your deck: its keypad opened by itself · expires in ${mmss(codeLeft)}${tries}` : 'The code expired: ask for a new one.';
    if (codeLeft <= 0) el.querySelectorAll('.pr-way').forEach(b => b.classList.remove('d-none'));
  }
  async function opened() { if (await gateRefresh()) { lastVer = -1; lastKey = ''; renderNotes.key = ''; formDirty = false; load(true).then(loop); } }
  function secondTick() {                            // the two countdowns
    if (!shown || !gate) return;
    if (gate.open) {
      openLeft = Math.max(0, openLeft - 1);
      $('#prTimer').textContent = `Locks in ${mmss(openLeft)} without use`;
      if (!openLeft) gateRefresh();
    } else if (codeLeft > 0) {
      codeLeft--; codeNote();
      if (gate.code_via === 'pc' && codeLeft % 2 === 0)
        gateRefresh().then(open => { if (open) { toast('Prompts open - unlocked on the deck'); opened(); } });
    }
  }
  el.querySelectorAll('[data-pway]').forEach(b => b.addEventListener('click', async () => {
    const via = b.dataset.pway;
    try { const r = await api('/api/prompts/gate/code/', {method: 'POST', json: {via}}); toast(r.result);
          codeLeft = r.code_s; if (gate) { gate.code_tries = 5; gate.code_via = via; }
          gateWay(via, r.code || '');
          if (via === 'deck') { $('#prCodeIn').value = ''; $('#prCodeIn').focus(); } }
    catch (e) { toast(e.message, true); gateRefresh(); }
  }));
  $('#prCodeIn').addEventListener('input', e => {
    const d = e.target.value.replace(/\D/g, '').slice(0, 6);
    e.target.value = d.length > 3 ? d.slice(0, 3) + ' ' + d.slice(3) : d;
    if (d.length === 6) $('#prCodeForm').requestSubmit();
  });
  $('#prCodeForm').addEventListener('submit', async e => {
    e.preventDefault();
    try { await api('/api/prompts/gate/unlock/', {method: 'POST', json: {code: $('#prCodeIn').value}});
          toast('Prompts open'); opened(); }
    catch (err) { toast(err.message, true); $('#prCodeIn').value = ''; gateRefresh(); }
  });
  $('#prLockBtn').addEventListener('click', async () => {
    try { await api('/api/prompts/gate/lock/', {method: 'POST'}); } catch (e) {}
    toast('Prompts locked'); gateRefresh();
  });

  async function load(withOllama) {
    try {
      st = await api('/api/prompts/' + (withOllama ? '?ollama=1' : ''));
      if (withOllama) ollamaAt = Date.now();
      if (gate && gate.open) openLeft = gate.minutes * 60;     // in use: the lock waits again
      render();
    } catch (e) { if (isLocked(e)) gateRefresh(); }
  }
  el.addEventListener('click', e => {                 // a change a prompt asks for (deck/actions.py)
    const ok = e.target.closest('[data-confirm]'), no = e.target.closest('[data-cancel]');
    if (ok) act('confirm', {uid: ok.dataset.confirm}).then(() => load(true));
    else if (no) act('cancel', {uid: no.dataset.cancel}).then(() => load(true));
  });
  async function act(what, json = {}) {
    try { st = await api('/api/prompts/' + what + '/', {method: 'POST', json}); ollamaAt = Date.now(); render(); return true; }
    catch (e) { toast(e.message, true); if (isLocked(e)) gateRefresh(); return false; }
  }

  function renderOllama() {
    const o = st.ollama; if (!o) return;
    const b = $('#prOl');
    b.className = 'pr-ol ' + (o.ok ? 'ok' : 'bad');
    b.innerHTML = o.ok ? `<i></i><span>Ollama ${esc(o.version)}</span>`
      : `<i></i><span>${esc(o.error)}</span>${o.installed ? '<button type="button" class="btn btn-sm btn-ghost ms-2" id="prStart">Start</button>' : ' <a class="ms-2" href="https://ollama.com/download" target="_blank" rel="noopener">ollama.com</a>'}`;
    const s = b.querySelector('#prStart'); if (s) s.onclick = () => act('start');
    const sel = $('#prModel'), cur = st.settings.model, emb = st.settings.embed_model;
    const names = o.models.map(m => m.name).filter(n => n.split(':')[0] !== emb.split(':')[0]);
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
    for (const k of ['max_words', 'ollama_url', 'system', 'memory_turns', 'memory_minutes', 'rag_k', 'embed_model']) f[k].value = s[k];
    for (const k of ['auto_speak', 'rag', 'rag_notes', 'rag_chats', 'rag_config', 'rag_market', 'actions']) f[k].checked = s[k];
    f.lang.innerHTML = st.choices.lang.map(([v, n]) => `<option value="${v}"${v === s.lang ? ' selected' : ''}>${esc(n)}</option>`).join('');
    f.speak.innerHTML = st.choices.speak.map(([v, n]) => `<option value="${v}"${v === s.speak ? ' selected' : ''}>${esc(n)}</option>`).join('');
    const vs = (st.speech.voices || []);
    f.voice.innerHTML = `<option value="">One for the language</option>` +
      vs.map(v => `<option value="${esc(v.name)}"${v.name === s.voice ? ' selected' : ''}>${esc(v.name)} (${esc(v.lang)})</option>`).join('');
  }

  function renderMemory() {
    const m = st.memory, o = st.ollama;
    const has = o && o.models.some(x => x.name.split(':')[0] === m.model.split(':')[0]);
    const line = m.on ? `<span class="spinner-border spinner-border-sm me-1"></span>Indexing: ${m.embedded} of ${m.total} pieces`
      : m.error ? `<span class="bad">${esc(m.error)}</span>${has ? '' : ' (searching by the words in common until it is downloaded)'}`
      : `${m.embedded} of ${m.total} pieces searchable by meaning`;
    $('#prMem').innerHTML = line;
  }

  const srcChips = list => (list && list.length) ? `<div class="pr-srcs">${list.map(s => {
    const k = KIND[s.kind] || KIND.note;
    return `<span class="pr-chip" title="${esc(k[1])}"><i class="bi ${k[0]}"></i>${esc(s.title || k[1])}</span>`;
  }).join('')}</div>` : '';

  function renderNow() {
    const L = st.live, th = st.thread.map(p => ({...p}));
    const run = L.state === 'run';
    if (L.uid && L.conv && L.conv === st.conversation) {         // the answer streaming in, newer than the database
      const last = th.find(p => p.uid === L.uid);
      if (last) Object.assign(last, {answer: L.answer, state: L.state, error: L.error, sources: L.sources.length ? L.sources : last.sources});
    }
    const src = SRC[(th.length ? th[th.length - 1].source : L.source)] || SRC.web;
    $('#prSrc').innerHTML = th.length ? `<i class="bi ${src[0]} me-1"></i>${src[1]}` : '';
    if (!th.length) {
      $('#prNow').innerHTML = `<div class="muted">${st.conversations.length ? 'A new conversation: the next prompt starts without the turns before.'
        : 'No prompt yet. Type one below, or open a Prompt key on the deck.'}</div>`;
    } else {
      const secs = L.started ? Math.max(0, Math.round(Date.now() / 1000 - L.started)) : 0;
      const box = $('#prNow'), atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 30;
      box.innerHTML = th.map((p, i) => {
        const live = run && p.uid === L.uid, last = i === th.length - 1;
        return `<div class="pr-turn${last ? ' last' : ''}"><div class="pr-q">${esc(p.text)}</div>
          <div class="pr-a${p.state === 'error' ? ' bad' : ''}">${esc(p.answer || (p.state === 'error' ? p.error : ''))}${live ? '<span class="pr-caret"></span>' : ''}</div>
          ${srcChips(p.sources)}
          ${p.state === 'ask' ? `<div class="d-flex gap-2 mt-2"><button type="button" class="btn btn-sm btn-acc" data-confirm="${p.uid}"><i class="bi bi-check2 me-1"></i>Confirm</button>
            <button type="button" class="btn btn-sm btn-ghost" data-cancel="${p.uid}"><i class="bi bi-x-lg me-1"></i>Cancel</button></div>` : ''}
          ${last ? `<div class="pr-meta">${live ? '<span class="spinner-border spinner-border-sm me-1"></span>' : ''}${STATE[p.state] || ''}${live ? ` ${secs} s` : p.seconds != null ? ` · ${p.seconds} s` : ''}
            · ${esc(p.model)}${p.error && p.answer ? ` · <span class="bad">${esc(p.error)}</span>` : ''}</div>` : ''}</div>`;
      }).join('');
      if (atEnd || run) box.scrollTop = box.scrollHeight;
    }
    const n = th.length;
    $('#prWhere2').innerHTML = goOn ? `Goes on: ${esc(goOn.title)} <a href="#" id="prGoOff" title="Cancel">×</a>`
      : n ? `Goes on this conversation (turn ${n + 1})` : 'Starts a new conversation';
    const off = $('#prGoOff'); if (off) off.onclick = e => { e.preventDefault(); goOn = null; renderNow(); };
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
    const cs = st.conversations;
    $('#prHist').innerHTML = cs.length ? cs.map(c => `<details class="pr-h" data-uid="${esc(c.uid)}"><summary><i class="bi ${c.current ? 'bi-chat-dots-fill' : 'bi-chat-dots'}"></i>
        <span class="pr-h-q">${esc(c.title || c.prompts[0].text)}</span><span class="muted small text-nowrap">${c.prompts.length} · ${fmtTime(c.updated)}</span></summary>
        ${c.prompts.map(p => `<div class="pr-h-t"><div class="pr-h-tq"><i class="bi ${(SRC[p.source] || SRC.web)[0]} me-1"></i>${esc(p.text)}</div>
          <div class="pr-h-a${p.state === 'error' ? ' bad' : ''}">${esc(p.answer || p.error || STATE[p.state] || '')}</div></div>`).join('')}
        <div class="d-flex gap-2 mt-1 ms-4">${c.current ? '<span class="muted small">The conversation now</span>'
          : '<button class="btn btn-sm btn-ghost" data-go>Continue</button>'}<button class="btn btn-sm btn-ghost" data-forget><i class="bi bi-trash3 me-1"></i>Forget</button></div></details>`).join('')
      : '<div class="muted">Nothing asked yet.</div>';
  }

  function renderNotes() {
    const ns = st.knowledge;
    $('#prNotes').innerHTML = ns.length ? ns.map(k => `<div class="pr-note" data-uid="${esc(k.uid)}">
        <i class="bi ${k.kind === 'file' ? 'bi-file-earmark-text' : 'bi-journal-text'}"></i>
        <div class="pr-note-b"><div class="pr-note-t">${esc(k.title)}</div>
          <div class="muted small">${k.state === 'error' ? `<span class="bad">${esc(k.error)}</span>` : k.state === 'wait' ? 'Waiting'
            : `${k.pieces} pieces · ${k.chars} characters`}</div></div>
        ${k.kind === 'note' ? '<button class="btn btn-sm btn-ghost" data-edit title="Change"><i class="bi bi-pencil"></i></button>' : ''}
        <button class="btn btn-sm btn-ghost" data-del title="Forget"><i class="bi bi-trash3"></i></button></div>`).join('')
      : '<div class="muted small">No notes yet.</div>';
  }

  function render() {
    if (!st) return;
    renderOllama(); renderForm(); renderSpeech(); renderMemory();
    const key = st.conversations.map(c => c.uid + c.prompts.length + c.current).join() + '|' + st.conversation;
    if (st.live.ver !== lastVer || key !== lastKey) { renderNow(); renderHist(); lastVer = st.live.ver; lastKey = key; }
    else if (st.live.state === 'run') renderNow();
    const nk = st.knowledge.map(k => k.uid + k.state + k.pieces + k.updated).join();
    if (nk !== renderNotes.key) { renderNotes(); renderNotes.key = nk; }
  }

  function loop() {
    clearTimeout(timer);
    if (!shown || !gate || !gate.open) return;
    const fast = st && (st.live.state === 'run' || [1, 4].includes(st.speech.listen) || st.speech.speaking || (st.pull && st.pull.on) || st.memory.on);
    load(Date.now() - ollamaAt > 20000 || (st && st.pull && st.pull.on)).finally(() => { timer = setTimeout(loop, fast ? FAST_MS : SLOW_MS); });
  }

  async function send() {
    const t = $('#prText').value.trim();
    if (!t) return;
    try {
      st = await api('/api/prompts/', {method: 'POST', json: {text: t, conversation: goOn ? goOn.uid : ''}});
      $('#prText').value = ''; goOn = null; lastVer = -1; render(); loop();
    } catch (e) { toast(e.message, true); }
  }
  $('#prSend').onclick = send;
  $('#prText').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } });
  $('#prNew').onclick = () => { goOn = null; lastVer = -1; act('new'); };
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
  $('#prClear').onclick = async () => { if (await ask('Forget every conversation?', {ok: 'Forget', danger: true})) { lastVer = -1; act('clear'); } };
  $('#prHist').addEventListener('click', async e => {
    const d = e.target.closest('details'); if (!d) return;
    const c = st.conversations.find(x => x.uid === d.dataset.uid); if (!c) return;
    if (e.target.closest('[data-go]')) { goOn = {uid: c.uid, title: c.title || c.prompts[0].text}; renderNow(); $('#prText').focus(); }
    else if (e.target.closest('[data-forget]') && await ask('Forget this conversation? The model won\'t remember it any more.', {ok: 'Forget', danger: true})) {
      if (goOn && goOn.uid === c.uid) goOn = null;
      lastVer = -1; act('forget', {uid: c.uid});
    }
  });
  $('#prPull').onclick = async () => {
    const m = $('#prPullName').value.trim(); if (!m) return;
    if (await act('pull', {model: m})) { $('#prPullName').value = ''; loop(); }
  };
  $('#prEmbPull').onclick = async () => { const m = $('#prSet').embed_model.value.trim(); if (m && await act('pull', {model: m})) loop(); };
  $('#prReindex').onclick = async e => { e.preventDefault(); if (await act('reindex')) loop(); };

  // notes and files
  function noteForm(k) {
    editing = k ? k.uid : null;
    $('#prNoteT').value = k ? k.title : ''; $('#prNoteX').value = k ? k.text : '';
    $('#prNoteAdd').innerHTML = k ? '<i class="bi bi-check2 me-1"></i>Save the note' : '<i class="bi bi-plus-lg me-1"></i>Add the note';
    $('#prNoteCancel').classList.toggle('d-none', !k);
    if (k) $('#prNoteX').focus();
  }
  $('#prNoteAdd').onclick = async () => {
    const title = $('#prNoteT').value.trim(), text = $('#prNoteX').value.trim();
    if (!text) { toast('Write the note first', true); return; }
    try {
      await api('/api/prompts/knowledge/' + (editing ? editing + '/' : ''), {method: 'POST', json: {title, text}});
      toast(editing ? 'Saved' : 'Note added'); noteForm(null); load(); loop();
    } catch (e) { toast(e.message, true); }
  };
  $('#prNoteCancel').onclick = () => noteForm(null);
  $('#prFile').onchange = async e => {
    const f = e.target.files[0]; e.target.value = ''; if (!f) return;
    if (f.size > 10 * 1024 * 1024) { toast('The file is over 10 MB', true); return; }
    const fd = new FormData(); fd.append('file', f);
    try { await api('/api/prompts/knowledge/', {method: 'POST', body: fd}); toast('File added'); load(); loop(); }
    catch (err) { toast(err.message, true); }
  };
  $('#prNotes').addEventListener('click', async e => {
    const row = e.target.closest('.pr-note'); if (!row) return;
    const k = st.knowledge.find(x => x.uid === row.dataset.uid); if (!k) return;
    if (e.target.closest('[data-edit]')) noteForm(k);
    else if (e.target.closest('[data-del]') && await ask(`Forget "${k.title}"?`, {ok: 'Forget', danger: true})) {
      try { await api('/api/prompts/knowledge/' + k.uid + '/', {method: 'DELETE'}); if (editing === k.uid) noteForm(null); load(); }
      catch (err) { toast(err.message, true); }
    }
  });

  const f = $('#prSet');
  f.addEventListener('input', () => { formDirty = true; });
  f.addEventListener('submit', async e => {
    e.preventDefault();
    try {
      st = await api('/api/prompts/settings/', {method: 'POST', json: {model: f.model.value, ollama_url: f.ollama_url.value,
        system: f.system.value, max_words: +f.max_words.value, lang: f.lang.value, speak: f.speak.value, voice: f.voice.value,
        auto_speak: f.auto_speak.checked, memory_turns: +f.memory_turns.value, memory_minutes: +f.memory_minutes.value,
        rag: f.rag.checked, rag_notes: f.rag_notes.checked, rag_chats: f.rag_chats.checked, rag_config: f.rag_config.checked, rag_market: f.rag_market.checked,
        actions: f.actions.checked,
        rag_k: +f.rag_k.value, embed_model: f.embed_model.value}});
      formDirty = false; ollamaAt = 0; render(); toast('Saved'); load(true);
    } catch (err) { toast(err.message, true); }
  });

  return {
    show() { shown = true; clearInterval(tick); tick = setInterval(secondTick, 1000); opened(); },
    hide() { shown = false; clearTimeout(timer); clearInterval(tick); },
  };
}

root.Prompts = {mount};
})(window);
