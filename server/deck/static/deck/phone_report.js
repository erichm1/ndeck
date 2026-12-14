// The phone's part of the Monitor (deck/monitor.py): while the phone remote (/m/) or the web panel is
// open on a phone, send what its browser knows (battery, charging, network) every 15 s.
// Nothing is sent from this PC itself. Browsers without the Battery API (Safari, Firefox) send the network only.
(function () {
  const host = location.hostname;
  if (host === 'localhost' || host === '127.0.0.1' || host === '[::1]' || document.body.dataset.onPc === '1') return;
  const meta = document.querySelector('meta[name=csrf-token]');
  let id = localStorage.getItem('ndeckPhoneId');
  if (!id) { id = 'p' + Math.random().toString(36).slice(2, 12); localStorage.setItem('ndeckPhoneId', id); }
  const ua = navigator.userAgent;
  const name = (navigator.userAgentData && navigator.userAgentData.platform) ||
    (/iPad/.test(ua) ? 'iPad' : /iPhone/.test(ua) ? 'iPhone' : /Android/.test(ua) ? 'Android' : 'Phone');
  let every = 15000, timer = null, battery = null;
  async function send() {
    if (document.hidden) return;
    try {
      if (!battery && navigator.getBattery) battery = await navigator.getBattery();
    } catch (e) { battery = null; }
    const c = navigator.connection || {};
    const body = {id, name, net: c.effectiveType || '', type: c.type || '', downlink: c.downlink, rtt: c.rtt,
                  memory: navigator.deviceMemory, cores: navigator.hardwareConcurrency};
    if (battery) { body.battery = battery.level; body.charging = battery.charging; }
    try {
      const r = await fetch('/api/remote/monitor/', {method: 'POST', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json', 'X-CSRFToken': meta ? meta.content : ''}, body: JSON.stringify(body)});
      if (r.ok) {
        const d = await r.json();
        if (d.every && d.every * 1000 !== every) { every = d.every * 1000; start(); }
      }
    } catch (e) { /* offline: the next round tries again */ }
  }
  function start() { clearInterval(timer); timer = setInterval(send, every); }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) send(); });
  send(); start();
})();
