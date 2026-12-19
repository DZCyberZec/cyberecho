'use strict';
// Cielo vivo: kitchen home screen. Polls /api/state every 5 s; the DOM is touched only when text changes,
// so a screenshot streamer sees at most ~1 change per second (clock minutes, running timers).
const TZ = 'Europe/Rome';
const $ = id => document.getElementById(id);
const fmtHM = new Intl.DateTimeFormat('it-IT', {timeZone: TZ, hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
const fmtDate = new Intl.DateTimeFormat('it-IT', {timeZone: TZ, weekday: 'long', day: 'numeric', month: 'long'});
let S = null, offset = 0, wokeUntil = 0, lastTouch = Date.now();
const pending = {};  // entity -> {on, until}: optimistic toggles

function set(el, html) { if (el && el.__h !== html) { el.innerHTML = html; el.__h = html; } }
function txt(el, t) { if (el && el.textContent !== t) el.textContent = t; }
function now() { return Date.now() + offset; }
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const hm = ts => fmtHM.format(new Date(ts * 1000));
function fmtTimer(s) { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  const p = n => String(n).padStart(2, '0'); return h ? `${h}:${p(m)}:${p(x)}` : `${p(m)}:${p(x)}`; }
const dec = (v, d = 1) => v.toFixed(d).replace('.', ',');
const kW = v => v == null ? '—' : Math.abs(v) < 1 ? `${Math.round(v * 1000)} W` : `${dec(v)} kW`;
const kWh = v => v == null ? '—' : `${dec(v)} kWh`;

// ---------------------------------------------------------------- icons
const P = {
  sun: '<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  cloud: '<path d="M7 18h10a4 4 0 0 0 0-8 6 6 0 0 0-11.5 1.5A3.3 3.3 0 0 0 7 18z"/>',
  partly: '<path d="M8 2.5V4M2.5 8H4M4.1 4.1l1 1M11.9 4.1l-1 1M5.5 10.5a3 3 0 1 1 5.4-2.6"/><path d="M8 20h9a3.5 3.5 0 0 0 0-7 5 5 0 0 0-9.6 1.3A2.9 2.9 0 0 0 8 20z"/>',
  rain: '<path d="M7 15h10a4 4 0 0 0 0-8 6 6 0 0 0-11.5 1.5A3.3 3.3 0 0 0 7 15zM9 18l-1 2M13 18l-1 2M17 18l-1 2"/>',
  storm: '<path d="M7 15h10a4 4 0 0 0 0-8 6 6 0 0 0-11.5 1.5A3.3 3.3 0 0 0 7 15zM12.5 16l-2 3.5h3l-2 3.5"/>',
  snow: '<path d="M7 15h10a4 4 0 0 0 0-8 6 6 0 0 0-11.5 1.5A3.3 3.3 0 0 0 7 15zM9 19h.01M13 19h.01M17 19h.01M11 22h.01M15 22h.01"/>',
  fog: '<path d="M4 9h16M4 13h16M6 17h12"/>',
  bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z"/>',
  plug: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>',
  rise: '<path d="M4 18h16M7 18a5 5 0 0 1 10 0M12 5v5M9 8l3-3 3 3"/>',
  set: '<path d="M4 18h16M7 18a5 5 0 0 1 10 0M12 5v5M9 7l3 3 3-3"/>',
};
const COL = {sun: '#FFC531', moon: '#E8EEF8', cloud: '#B8C4C8', partly: '#FFC531', rain: '#4DA3FF', storm: '#4DA3FF', snow: '#E8EEF8', fog: '#B8C4C8', rise: '#FFC531', set: '#FF8C46'};
function icon(k, size, night, sw = 2, label) {
  if (night && k === 'sun') k = 'moon'; else if (night && k === 'partly') k = 'cloud';
  const a = label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"';
  return `<svg ${a} width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${COL[k]}" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round">${P[k]}</svg>`;
}

// ---------------------------------------------------------------- sky layers (built once)
const rnd = (a, b) => a + Math.random() * (b - a);
(function buildFx() {
  let s = '';
  for (let i = 0; i < 70; i++) s += `<circle ${i % 2 ? 'class="tw"' : ''} cx="${rnd(0, 1280) | 0}" cy="${rnd(0, 480) | 0}" r="${rnd(0.7, 1.8).toFixed(1)}" fill="#fff" opacity="${rnd(0.35, 0.9).toFixed(2)}"/>`;
  $('stars').innerHTML = s;
  let e = '';
  for (let i = 0; i < 30; i++) e += `<circle cx="${rnd(0, 1280) | 0}" cy="${rnd(0, 240) | 0}" r="${rnd(0.7, 1.6).toFixed(1)}" fill="#fff" opacity="${rnd(0.3, 0.8).toFixed(2)}"/>`;
  $('e-stars').innerHTML = e;
  let r = '';
  for (let l = 0; l < 3; l++) {
    let p = '';
    for (let i = 0; i < 28; i++) p += `<path d="M${rnd(0, 1280) | 0} ${rnd(0, 620) | 0} l-6 22" opacity="${[0.28, 0.4, 0.55][i % 3]}"/>`;
    r += `<svg width="1280" height="640" viewBox="0 0 1280 640" stroke="#AAD2FA" stroke-width="3" stroke-linecap="round" ${l ? '' : 'class="on"'}>${p}</svg>`;
  }
  $('rain').innerHTML = r + '<div class="dim"></div>';
})();
let rainI = 0, starAlt = false;
const swapLayers = () => {  // rain layer and star half: chosen once per weather change, no swapping (screenshot streaming)
  const b = document.body.classList;
  if (b.contains('rain')) { const L = $('rain').querySelectorAll('svg'); L[rainI].classList.remove('on'); rainI = (rainI + 1) % L.length; L[rainI].classList.add('on'); }
  if (b.contains('stars')) $('stars').classList.toggle('alt', starAlt = !starAlt);
};

let skyFront = $('skyA'), skyBack = $('skyB'), skyKey = '';
function paintSky(colors) {
  const key = colors.join();
  if (key === skyKey) return;
  const g = `linear-gradient(180deg, ${colors[0]} 0%, ${colors[1]} 55%, ${colors[2]} 100%)`;
  if (!skyKey) { skyFront.style.background = g; skyKey = key; return; }
  skyBack.style.background = g; skyBack.style.opacity = 1; skyFront.style.opacity = 0;
  [skyFront, skyBack] = [skyBack, skyFront]; skyKey = key;
}
function setBody(sky) {
  const c = {night: sky.phase === 'night', rain: sky.kind === 'rain', stars: sky.phase === 'night' && sky.kind === 'clear',
    glow: (sky.phase === 'dawn' || sky.phase === 'day') && sky.kind === 'clear', 'k-clear': sky.kind === 'clear', 'k-dawn': sky.phase === 'dawn'};
  for (const k in c) document.body.classList.toggle(k, c[k]);
}

// ---------------------------------------------------------------- routing
const PAGES = [...document.querySelectorAll('[data-page]')];
function show(path) {
  if (!PAGES.some(p => p.dataset.page === path)) path = '/';
  PAGES.forEach(p => p.hidden = p.dataset.page !== path);
  document.querySelectorAll('.fx,#sunglow').forEach(e => e.style.visibility = path === '/' ? '' : 'hidden');
  document.querySelectorAll('#hills,.sky').forEach(e => e.style.visibility = path === '/energia' ? 'hidden' : '');
  render();
}
function go(path) { if (location.pathname !== path) history.pushState(null, '', path); show(path); }
addEventListener('popstate', () => show(location.pathname));
document.addEventListener('click', e => { const a = e.target.closest('a[data-nav]'); if (a) { e.preventDefault(); go(a.getAttribute('href')); } });
document.addEventListener('pointerdown', () => { lastTouch = Date.now(); }, true);
$('p-night').addEventListener('pointerdown', e => { e.preventDefault(); wokeUntil = Date.now() + 60000; tick(); });

// ---------------------------------------------------------------- actions
async function post(url, body) {
  try { const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})}); return r.ok; }
  catch { return false; } finally { setTimeout(refresh, 700); }
}
function isOn(x) { const p = pending[x.id]; return p && Date.now() < p.until ? p.on : x.on; }
function toggle(id) {
  const all = S ? [...S.lights.lights, ...S.lights.plugs, ...S.lights.quick] : [];
  const x = all.find(l => l.id === id); if (!x) return;
  pending[id] = {on: !isOn(x), until: Date.now() + 6000};
  render();
  post(`/api/light/${encodeURIComponent(id)}/toggle`).then(ok => { if (!ok) { delete pending[id]; render(); } });
}
document.addEventListener('click', e => {
  const t = e.target.closest('[data-toggle]'); if (t && !t.disabled) toggle(t.dataset.toggle);
  const st = e.target.closest('[data-set]');
  if (st && S) {
    const k = st.dataset.set, cur = S.echo[k] ?? 50, v = Math.max(k === 'brightness' ? 10 : 0, Math.min(100, cur + +st.dataset.step));
    S.echo[k] = v; render(); post(`/api/echo/${k}`, {pct: v});
  }
});
$('timers').addEventListener('click', () => { if (S && S.timers.ringing) post('/api/timer/stop'); });
$('all-off').addEventListener('click', () => { if (S) [...S.lights.lights, ...S.lights.plugs].filter(isOn).forEach(x => toggle(x.id)); });

// ---------------------------------------------------------------- render
function timersHTML() {
  const T = S.timers, sun = S.sun;
  if (T.ringing) return [true, `<span class="t-main"><span class="lbl">SUONA · ${esc(T.ringing.toUpperCase())}</span><span class="t-big">Ferma</span><span class="sub" style="color:#080E10">Tocca per fermare</span></span>`];
  const items = T.items.map(t => ({...t, left: t.running ? Math.max(0, t.ends_at - now() / 1000) : t.left}));
  if (!items.length) {
    const ev = [['rise', 'Alba', sun.sunrise_txt], ['set', 'Tramonto', sun.sunset_txt]];
    if (now() / 1000 > sun.sunrise) ev.reverse();
    return [false, `<span class="t-main"><span class="lbl muted">NESSUN TIMER</span><span class="t-sun">${ev.map(([k, n, t]) => `<div>${icon(k, 40)}${n} <b>${t}</b></div>`).join('')}</span><span class="sub">Chiedi un timer all'Echo</span></span>`];
  }
  const f = items[0], name = f.label ? ` · ${esc(f.label.toUpperCase())}` : '';
  let h = `<span class="t-main"><span class="lbl">TIMER${name}${f.running ? '' : ' · IN PAUSA'}</span><span class="t-big${f.running ? '' : ' paused'}">${fmtTimer(f.left)}</span><span class="bar"><i style="width:${(100 * f.left / (f.total || 1)).toFixed(1)}%"></i></span></span>`;
  if (items.length > 1) {
    h += '<span class="t-side">' + items.slice(1, 3).map(t => `<span class="t-row"><span>${esc(t.label || 'Timer')}</span><span>${fmtTimer(t.left)}</span></span>`).join('');
    if (items.length > 3) h += `<span class="chip-more">+${items.length - 3} altri</span>`;
    h += '</span>';
  }
  return [false, h];
}

function renderHome() {
  const w = S.weather, night = S.sky.phase === 'night';
  if (w) {
    set($('w-icon'), icon(w.icon, 72, night, 1.8, w.desc));
    txt($('w-temp'), `${w.temp}°`);
    txt($('w-desc'), w.desc);
    const sub = $('w-sub');
    txt(sub, w.rain_until ? `Smette verso le ${w.rain_until}` : `Max ${w.max}° · Min ${w.min}° · ${S.location}`);
    sub.style.color = w.rain_until ? '#BFE0FF' : '';
    set($('strip'), w.hourly.map(x => `<div class="hr${x.rain ? ' wet' : ''}"><span class="h">${x.h}</span>${icon(x.icon, 38, x.night)}<span class="t">${x.temp}°</span></div>`).join(''));
    const evening = +fmtHM.format(new Date(now())).slice(0, 2) >= 18 && w.tomorrow;
    $('strip').hidden = !!evening; $('tomorrow').hidden = !evening;
    if (evening) { txt($('tom-desc'), w.tomorrow.desc); txt($('tom-sub'), `Max ${w.tomorrow.max}° · Min ${w.tomorrow.min}°` + (w.tomorrow.pop != null ? ` · pioggia ${w.tomorrow.pop}%` : '')); }
  }
  const [ringing, th] = timersHTML();
  set($('timers'), th); $('timers').classList.toggle('ringing', ringing);

  const E = S.energy, en = $('energy');
  en.classList.toggle('idle', !E.configured);
  $('e-ico').style.display = E.configured ? '' : 'none';
  txt($('e-big'), E.configured ? kW(E.pv_power) : 'Fotovoltaico');
  txt($('e-sub'), E.configured ? `dal sole · casa ${kW(E.load_power)}` : "in arrivo · tocca per l'anteprima");
  $('e-flow').classList.toggle('on', !!(E.configured && E.pv_power > 0));

  set($('quick'), S.lights.quick.map(x => `<button type="button" class="toggle${isOn(x) ? ' on' : ''}" data-toggle="${esc(x.id)}" aria-pressed="${isOn(x)}" ${x.available ? '' : 'disabled'}>${esc(x.name)}</button>`).join(''));
  const on = S.lights.lights.filter(isOn).length;
  txt($('nav-luci'), on ? `Luci · ${on}` : 'Luci');
}

function renderLights() {
  const tile = (x, plug) => `<button type="button" class="lt${isOn(x) ? ' on' : ''}" data-toggle="${esc(x.id)}" aria-pressed="${isOn(x)}" ${x.available ? '' : 'disabled'}><svg aria-hidden="true" width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${plug ? P.plug : P.bulb}</svg><b>${esc(x.name)}</b><span>${x.available ? (plug ? 'Presa · ' : '') + (isOn(x) ? 'Accesa' : 'Spenta') : 'Non raggiungibile'}</span></button>`;
  set($('light-grid'), S.lights.lights.map(x => tile(x)).join('') + S.lights.plugs.map(x => tile(x, true)).join(''));
}

function renderSettings() {
  txt($('s-brightness'), S.echo.brightness == null ? '—' : `${S.echo.brightness}%`);
  txt($('s-volume'), S.echo.volume == null ? '—' : `${S.echo.volume}%`);
  if (S.night) txt($('s-note'), `Dalle ${S.night.start} alle ${S.night.end} resta solo l'orologio, tenue. Tocca lo schermo per riaccendere tutto.`);
}

function renderEnergy() {
  const E = S.energy, sun = S.sun, t = (now() / 1000 - sun.sunrise) / (sun.sunset - sun.sunrise), day = t >= 0 && t <= 1;
  const c = S.sky.phase === 'day' && S.sky.kind === 'clear' ? ['#0E3F6E', '#2D78B8', '#7FB8E0'] : S.sky.colors;
  ['es0', 'es1', 'es2'].forEach((id, i) => $(id).setAttribute('stop-color', c[i]));
  $('p-energia').classList.toggle('night', !day);
  $('e-stars').style.display = day ? 'none' : '';
  txt($('e-rise'), sun.sunrise_txt); txt($('e-set'), sun.sunset_txt);
  $('e-sun').style.display = day ? '' : 'none'; $('e-moon').style.display = day ? 'none' : '';
  const u = Math.min(1, Math.max(0, t)), x = (1 - u) ** 2 * 170 + 2 * (1 - u) * u * 640 + u * u * 1110, y = (1 - u) ** 2 * 236 + 2 * (1 - u) * u * -40 + u * u * 236;
  $('e-sun').setAttribute('transform', `translate(${x.toFixed(0)} ${y.toFixed(0)})`);
  const d = `M${x.toFixed(0)} ${(y + 28).toFixed(0)} C ${x.toFixed(0)} ${(y + 80).toFixed(0)}, 700 230, 650 262`;
  $('f-sun').setAttribute('d', d); $('f-sun-bg').setAttribute('d', d);
  const pv = E.pv_power, grid = E.grid_power, bat = E.battery_power, soc = E.battery_soc;
  const pvOn = day && pv > 0.005;
  $('f-sun').classList.toggle('on', pvOn); $('f-sun-bg').style.opacity = pvOn ? 1 : 0;
  $('f-grid').classList.toggle('on', Math.abs(grid || 0) > 0.005); $('f-grid').classList.toggle('rev', grid < 0);
  $('f-bat').classList.toggle('on', Math.abs(bat || 0) > 0.005); $('f-bat').classList.toggle('rev', bat < 0);
  const chip = $('c-pv'); chip.hidden = !day; chip.style.left = `${(x + 48).toFixed(0)}px`; chip.style.top = `${Math.max(64, y - 54).toFixed(0)}px`;
  txt(chip, kW(pv));
  txt($('c-status'), !E.configured ? "ENERGIA · IN ATTESA DELL'IMPIANTO SOLIS" : E.stale ? 'ENERGIA · DATI NON AGGIORNATI' : pvOn ? 'ENERGIA · IN PRODUZIONE' : 'ENERGIA · IMPIANTO A RIPOSO');
  $('c-dot').classList.toggle('live', pvOn);
  ['l-grid', 'l-bat', 'l-soc'].forEach(id => $(id).hidden = !E.configured);
  txt($('l-grid'), kW(grid == null ? null : Math.abs(grid)));
  txt($('l-bat'), bat == null ? '—' : (bat > 0 ? '+' : bat < 0 ? '−' : '') + kW(Math.abs(bat)));
  txt($('l-soc'), soc == null ? '—' : `${Math.round(soc)}%`);
  $('l-soc').style.color = soc > 30 ? '#071624' : '#F1F4EE';
  const h = soc == null ? 0 : 144 * Math.min(100, soc) / 100;
  $('bat-fill').setAttribute('height', h.toFixed(0)); $('bat-fill').setAttribute('y', (152 - h).toFixed(0));
  txt($('r-grid'), grid == null ? '—' : kW(Math.abs(grid)) + (grid < -0.005 ? ' immessi' : ''));
  txt($('r-load'), kW(E.load_power));
  txt($('r-bat'), soc == null ? '—' : `${Math.round(soc)}%` + (E.battery_full_at ? ` · piena alle ${hm(E.battery_full_at)}` : '') + (E.autonomy_h ? ` · dura ~${dec(E.autonomy_h)} h` : ''));
  txt($('k-pv'), kWh(E.pv_today)); txt($('k-load'), kWh(E.load_today));
  txt($('k-self'), E.self_sufficiency == null ? '—' : `${E.self_sufficiency}%`);
  txt($('k-save'), E.savings == null ? '—' : `${dec(E.savings, 2)} €`);
  txt($('k-exp'), kWh(E.export_today)); txt($('k-imp'), kWh(E.import_today));
  txt($('k-str'), E.pv1_power == null && E.pv2_power == null ? '—' : `${E.pv1_power == null ? '—' : dec(E.pv1_power)} · ${E.pv2_power == null ? '—' : dec(E.pv2_power)} kW`);
  txt($('k-fc'), kWh(E.forecast_tomorrow));
}

function render() {
  if (!S) return;
  paintSky(S.sky.colors); setBody(S.sky);
  const p = location.pathname;
  if (p === '/energia') renderEnergy();
  else if (p === '/luci') renderLights();
  else if (p === '/impostazioni') renderSettings();
  else renderHome();
}

function isNightTime() {
  if (!S || !S.night) return false;
  const t = fmtHM.format(new Date(now())), {start, end} = S.night;
  return start > end ? (t >= start || t < end) : (t >= start && t < end);
}

function tick() {
  const d = new Date(now()), t = fmtHM.format(d);
  txt($('clock'), t); txt($('night-clock'), t);
  const ds = fmtDate.format(d); txt($('date'), ds.charAt(0).toUpperCase() + ds.slice(1));
  $('p-night').hidden = !(isNightTime() && Date.now() > wokeUntil);
  if (location.pathname !== '/' && Date.now() - lastTouch > 120000) { lastTouch = Date.now(); go('/'); }
  if (S && location.pathname === '/' && (S.timers.items.length)) { const [r, h] = timersHTML(); set($('timers'), h); $('timers').classList.toggle('ringing', r); }
}

let inflight = false;
async function refresh() {
  if (inflight) return; inflight = true;
  try {
    const r = await fetch('/api/state', {cache: 'no-store'});
    if (r.ok) {
      S = await r.json();
      const o = S.now * 1000 - Date.now();  // server sends whole seconds: ignore drift under 1.5 s so the clock does not jitter
      if (!offset || Math.abs(o - offset) > 1500) offset = o;
      for (const x of [...S.lights.lights, ...S.lights.plugs, ...S.lights.quick]) if (pending[x.id] && pending[x.id].on === x.on) delete pending[x.id];
      render();
      requestAnimationFrame(() => document.body.classList.add('ready'));
    }
  } catch { /* keep the last state on screen */ } finally { inflight = false; }
}
show(location.pathname); tick(); refresh();
setInterval(tick, 1000); setInterval(refresh, 5000);
