'use strict';
/* Kids Health Log — vanilla JS front end. No build step, no external requests. */

// ------------------------------------------------------------------ utilities

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pad = (n) => String(n).padStart(2, '0');
const HOUR = 3600e3;

const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};

function fmtNum(v, decimals) {
  if (v === null || v === undefined || v === '' || Number.isNaN(v)) return '';
  const text = decimals === undefined || decimals === null
    ? String(Math.round(Number(v) * 100) / 100)
    : Number(v).toFixed(decimals);
  return text.replace('.', ',');
}
function parseNum(s) {
  if (s === null || s === undefined) return null;
  const t = String(s).trim().replace(',', '.');
  if (!t) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : NaN;
}
const fmtTime = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const fmtDate = (d) => `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}`;
const fmtShort = (d) => `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.`;
const WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const dayKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
function dayLabel(d) {
  const today = new Date();
  const yest = new Date(); yest.setDate(today.getDate() - 1);
  if (dayKey(d) === dayKey(today)) return 'Today';
  if (dayKey(d) === dayKey(yest)) return 'Yesterday';
  return `${WD[d.getDay()]} ${fmtDate(d)}`;
}
function whenLabel(d) {
  const today = new Date();
  const tom = new Date(); tom.setDate(today.getDate() + 1);
  if (dayKey(d) === dayKey(today)) return fmtTime(d);
  if (dayKey(d) === dayKey(tom)) return `tomorrow ${fmtTime(d)}`;
  return `${WD[d.getDay()]} ${fmtShort(d)} ${fmtTime(d)}`;
}
function duration(ms) {
  const m = Math.max(0, Math.round(ms / 60000));
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), mm = m % 60;
  if (h < 24) return `${h} h${mm ? ` ${mm} min` : ''}`;
  const d = Math.floor(h / 24), hh = h % 24;
  return `${d} ${d === 1 ? 'day' : 'days'}${hh ? ` ${hh} h` : ''}`;
}
function ago(ts) {
  const ms = Date.now() - new Date(ts).getTime();
  if (ms < 0) return 'future time';
  return ms < 60000 ? 'just now' : `${duration(ms)} ago`;
}
function toInputValue(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function luminance(hex) {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function inkFor(hex) {
  const L = luminance(hex);
  const white = 1.05 / (L + 0.05);
  const dark = (L + 0.05) / (luminance('#18203A') + 0.05);
  return white >= dark ? '#FFFFFF' : '#18203A';
}
const COLOR_NAMES = ['Blue', 'Orange', 'Aqua', 'Yellow', 'Pink', 'Green', 'Violet', 'Red'];

// ------------------------------------------------------------------ state & api

const S = {
  view: ['today', 'timeline', 'charts', 'settings'].includes(store.get('kh.view')) ? store.get('kh.view') : 'today',
  kidId: Number(store.get('kh.kid')) || null,
  kids: [], trackers: [], medicines: [], kidColors: [], medUnits: [], version: '',
  summary: null, recent: [], syncedAt: null, syncFailed: false,
  tl: { range: '3d', tracker: null, entries: [] },
  ch: { range: '3d', entries: [], sel: null },
  exp: { kid: null, from: '', to: '' },
  entries: new Map(),
};
let draft = null;      // entry being logged / edited
let tdraft = null;     // tracker being edited
let locked = false;
let viewRequest = 0;
let loading = false;
let opening = 0;

async function api(method, url, data) {
  const opt = { method, headers: {}, credentials: 'same-origin', cache: 'no-store' };
  if (data !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(data);
  }
  let res;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try { res = await fetch(url, { ...opt, signal: controller.signal }); } catch {
    throw new Error('Can’t reach the NAS. Check that you’re on home Wi-Fi or VPN.');
  } finally { clearTimeout(timeout); }
  let out = {};
  try { out = await res.json(); } catch { /* empty body */ }
  if (res.status === 401 && !['/api/login', '/api/pin'].some((p) => url.startsWith(p))) {
    closeSheet();
    renderLock();
    throw new Error('Not logged in');
  }
  if (!res.ok) {
    const err = new Error(out.error || `Something went wrong (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return out;
}

const kidById = (id) => S.kids.find((k) => k.id === id);
const kid = () => kidById(S.kidId);
const tracker = (id) => S.trackers.find((t) => t.id === id);
const trackerByKey = (key) => S.trackers.find((t) => t.key === key);
const med = (id) => S.medicines.find((m) => m.id === Number(id));
const visibleTrackers = () => S.trackers.filter((t) => !t.hidden);

function applyKidTheme() {
  const k = kid();
  const color = k ? k.color : '#257DE0';
  const root = document.documentElement.style;
  root.setProperty('--kid', color);
  root.setProperty('--kid-ink', inkFor(color));
}

function remember(entries) {
  for (const e of entries) S.entries.set(e.id, e);
  return entries;
}

// ------------------------------------------------------------------ describing entries

function valueText(f, v, e) {
  switch (f.type) {
    case 'number': return typeof v !== 'number' ? String(v) : `${fmtNum(v, f.decimals ?? 1)}${f.unit ? ` ${f.unit}` : ''}`;
    case 'dose': { const m = med(e.data.medicine); return `${fmtNum(v)}${m ? ` ${m.unit}` : ''}`; }
    case 'medicine': { const m = med(v); return m ? m.name : 'Unknown medicine'; }
    case 'bool': return `${f.label}: ${v ? 'yes' : 'no'}`;
    default: return String(v);
  }
}

function describe(e, t) {
  if (t.key === 'medicine') {
    const name = valueText({ type: 'medicine' }, e.data.medicine, e);
    const dose = e.data.dose != null ? ` ${valueText({ type: 'dose' }, e.data.dose, e)}` : ' · amount unknown';
    const rest = t.fields.filter((f) => !f.locked && e.data[f.id] != null && e.data[f.id] !== '')
      .map((f) => (f.type === 'choice' ? `${f.label}: ${e.data[f.id]}` : valueText(f, e.data[f.id], e)));
    return { main: name + dose, rest: rest.join(', ') };
  }
  let main = '';
  const rest = [];
  const multi = t.fields.length > 1;
  for (const f of t.fields) {
    const v = e.data[f.id];
    if (v === null || v === undefined || v === '') continue;
    const isMain = !main && (f.primary || !t.fields.some((x) => x.primary && e.data[x.id] != null));
    if (isMain) { main = valueText(f, v, e); continue; }
    if (f.type === 'choice') rest.push(`${f.label}: ${v}`);
    else if (f.type === 'number' && multi) rest.push(`${f.label} ${valueText(f, v, e)}`);
    else rest.push(valueText(f, v, e));
  }
  return { main, rest: rest.join(', ') };
}

// ------------------------------------------------------------------ loading

async function start() {
  let st;
  try { st = await api('GET', '/api/status'); } catch (err) { renderFatal(err.message); return; }
  if (st.setup_needed) { renderSetup(); return; }
  if (!st.authed) { renderLock(); return; }
  await reloadAll();
}

async function reloadAll() {
  locked = false;
  await refresh(true);
}

function rangeStart(r) {
  const hours = { '1d': 24, '3d': 72, '7d': 168, '30d': 720 }[r];
  return hours ? new Date(Date.now() - hours * HOUR) : null;
}

// Fetch into local variables. Only the newest request can publish its results.
async function refresh(reset = false) {
  const request = ++viewRequest;
  const view = S.view;
  const requestedKid = S.kidId;
  loading = true;
  if (reset) {
    opening++;
    S.summary = null;
    S.recent = [];
    S.tl.entries = [];
    S.ch.entries = [];
    S.entries.clear();
    S.syncedAt = null;
    S.syncFailed = false;
    if (S.kids.length && view !== 'settings') render();
  }
  try {
    const b = await api('GET', '/api/bootstrap');
    if (request !== viewRequest) return;
    const k = b.kids.find((item) => item.id === requestedKid)?.id ?? b.kids[0]?.id ?? null;
    let summary = null, entries = [];
    if (k && view === 'today') {
      const since = new Date(Date.now() - 24 * HOUR).toISOString();
      [summary, entries] = await Promise.all([
        api('GET', `/api/kids/${k}/summary`),
        api('GET', `/api/entries?kid_id=${k}&start=${encodeURIComponent(since)}&limit=300`),
      ]);
    } else if (k && (view === 'timeline' || view === 'charts')) {
      const timeline = view === 'timeline';
      const start = rangeStart(timeline ? S.tl.range : S.ch.range);
      const params = new URLSearchParams({ kid_id: k, limit: timeline ? 3000 : 5000 });
      if (start) params.set('start', start.toISOString());
      if (timeline && S.tl.tracker) params.set('tracker_id', S.tl.tracker);
      entries = await api('GET', `/api/entries?${params}`);
    }
    if (request !== viewRequest || locked) return;
    Object.assign(S, {
      kids: b.kids, trackers: b.trackers, medicines: b.medicines, kidId: k,
      kidColors: b.kid_colors, medUnits: b.med_units, version: b.version,
      syncedAt: new Date(), syncFailed: false, summary,
    });
    S.entries.clear();
    if (view === 'today') S.recent = remember(entries);
    if (view === 'timeline') S.tl.entries = remember(entries);
    if (view === 'charts') S.ch.entries = remember(entries);
    applyKidTheme();
  } catch (err) {
    if (request !== viewRequest || locked) return;
    S.syncFailed = true;
    if (!S.version || view === 'settings') { renderFatal(err.message); return; }
    toast(err.message);
  } finally {
    if (request === viewRequest) loading = false;
  }
  render();
}

function syncBar() {
  const label = S.syncedAt ? `Last synced ${whenLabel(S.syncedAt)}:${pad(S.syncedAt.getSeconds())}` : 'Waiting for data';
  const status = S.syncFailed ? `Sync failed · ${label}` : (loading ? 'Syncing…' : label);
  return `<div class="sync-bar ${S.syncFailed ? 'failed' : ''}">
    <span role="status">${esc(status)}</span>
    <button class="link-btn" data-action="refresh" ${loading ? 'disabled' : ''}>↻ Refresh</button></div>`;
}

// ------------------------------------------------------------------ shell

const ICONS = {
  today: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="3.5" width="7" height="9" rx="2"/><rect x="13.5" y="3.5" width="7" height="5" rx="2"/><rect x="3.5" y="15.5" width="7" height="5" rx="2"/><rect x="13.5" y="11.5" width="7" height="9" rx="2"/></svg>',
  timeline: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1.3"/><circle cx="4.5" cy="12" r="1.3"/><circle cx="4.5" cy="18" r="1.3"/></svg>',
  charts: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 19.5h17"/><path d="M4.5 15l4.5-5 4 3.5 6.5-8"/></svg>',
  settings: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2.2"/><circle cx="10" cy="17" r="2.2"/></svg>',
};
const TAB_NAMES = { today: 'Today', timeline: 'Timeline', charts: 'Charts', settings: 'Settings' };

function tabBar() {
  return `<nav class="tabs" aria-label="Sections">${Object.keys(TAB_NAMES).map((v) =>
    `<button class="tab" data-action="tab" data-v="${v}" ${S.view === v ? 'aria-current="page"' : ''}>${ICONS[v]}<span>${TAB_NAMES[v]}</span></button>`).join('')}</nav>`;
}

function kidBar() {
  return `<header class="top"><div class="kid-bar" role="tablist" aria-label="Child">${S.kids.map((k) =>
    `<button class="kid-pill" role="tab" aria-selected="${k.id === S.kidId}" data-action="kid" data-id="${k.id}" style="--c:${k.color};--ci:${inkFor(k.color)}"><span class="dot" aria-hidden="true"></span>${esc(k.name)}</button>`).join('')}</div></header>`;
}

function render() {
  if (locked) return;
  const app = $('#app');
  let header, body;
  if (S.view === 'settings') {
    header = '<header class="top"><h1 class="page-title">Settings</h1></header>';
    body = settingsView();
  } else if (!S.kids.length) {
    header = '<header class="top"><h1 class="page-title">Kids Health Log</h1></header>';
    body = welcomeView();
  } else {
    header = kidBar();
    body = syncBar();
    if (S.syncedAt) body += S.view === 'timeline' ? timelineView() : S.view === 'charts' ? chartsView() : todayView();
  }
  app.innerHTML = `${header}<main class="view">${body}</main>${tabBar()}`;
}

function renderFatal(msg) {
  $('#app').innerHTML = `<div class="lock"><div class="lock-card"><h1>Can’t load the app</h1><p>${esc(msg)}</p>
    <button class="btn primary" data-action="reload">Try again</button></div></div>`;
}

// ------------------------------------------------------------------ lock & setup

function lockMark() {
  return `<svg class="lock-mark" viewBox="0 0 84 84" aria-hidden="true"><rect width="84" height="84" rx="26" fill="#10162A"/>
    <circle cx="42" cy="42" r="22" fill="#F2A600"/><circle cx="51" cy="35" r="17" fill="#10162A"/></svg>`;
}

function renderLock() {
  ++viewRequest;
  ++opening;
  loading = false;
  locked = true;
  $('#app').innerHTML = `<div class="lock"><div class="lock-card">${lockMark()}
    <h1>Kids Health Log</h1><p>Enter your PIN to open the log.</p>
    <form id="login-form" autocomplete="off">
      <input id="pin" class="pin-input" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="12" aria-label="PIN" autocomplete="current-password">
      <p class="form-error" role="alert" hidden></p>
      <button class="btn primary" type="submit">Unlock</button>
    </form></div></div>`;
  setTimeout(() => $('#pin')?.focus(), 50);
}

function renderSetup() {
  locked = true;
  $('#app').innerHTML = `<div class="lock"><div class="lock-card">${lockMark()}
    <h1>Choose a PIN</h1><p>Everyone who uses the log shares this PIN. Use 4 to 12 digits.</p>
    <form id="setup-form" autocomplete="off">
      <input id="pin1" class="pin-input" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="12" aria-label="New PIN" autocomplete="new-password">
      <input id="pin2" class="pin-input" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="12" aria-label="Repeat PIN" autocomplete="new-password" placeholder="Repeat">
      <p class="form-error" role="alert" hidden></p>
      <button class="btn primary" type="submit">Set PIN</button>
    </form></div></div>`;
}

function showError(form, msg) {
  const el = $('.form-error', form);
  if (!el) { toast(msg); return; }
  el.textContent = msg;
  el.hidden = !msg;
}

// ------------------------------------------------------------------ welcome (no kids yet)

function welcomeView() {
  return `<section class="welcome"><h2>Who are you keeping track of?</h2>
    <p>Add your first child. You can add more later in Settings.</p>
    <form id="kid-form" data-mode="new">${kidFields({ name: '', color: S.kidColors[0] })}
      <p class="form-error" role="alert" hidden></p>
      <div class="actions"><button class="btn primary" type="submit">Add child</button></div></form></section>`;
}

// ------------------------------------------------------------------ today

function todayView() {
  const ts = visibleTrackers();
  const sizes = ts.map((t, i) => (i === 0 ? 'hero wide' : t.key === 'medicine' ? 'wide' : ''));
  const small = sizes.map((s, i) => (s ? -1 : i)).filter((i) => i >= 0);
  if (small.length % 2 === 1) sizes[small[small.length - 1]] = 'wide';
  const tiles = ts.map((t, i) => (t.key === 'medicine' ? medTile(t, sizes[i]) : tile(t, sizes[i]))).join('');
  return `<section class="bento" aria-label="Log for ${esc(kid().name)}">${tiles}</section>
    <h2 class="section-title">Last 24 hours</h2>
    ${entryList(S.recent, 'Nothing logged in the last 24 hours. Tap a tile above to add an entry.')}`;
}

function tile(t, size) {
  const last = S.summary && S.summary.last[t.id];
  const primary = t.fields.find((f) => f.primary) || t.fields[0];
  let value = '';
  let flag = '';
  if (last) {
    const v = last.data[primary.id];
    if (primary.type === 'number' && typeof v === 'number') {
      value = `<span class="tile-value">${fmtNum(v, primary.decimals ?? 1)}${primary.unit ? `<small> ${esc(primary.unit)}</small>` : ''}</span>`;
      if (primary.ref !== undefined && v >= primary.ref) {
        flag = `<span class="tile-flag"><span aria-hidden="true">▲</span> At or above ${fmtNum(primary.ref, primary.decimals ?? 1)} ${esc(primary.unit || '')}</span>`;
      }
    } else {
      value = `<span class="tile-text">${esc(describe(last, t).main || t.name)}</span>`;
    }
  }
  const meta = last ? ago(last.ts) : 'Not logged yet';
  return `<button class="tile ${size}" data-action="log" data-id="${t.id}">
    <span class="tile-head"><span class="tile-emoji" aria-hidden="true">${esc(t.emoji)}</span><span class="tile-name">${esc(t.name)}</span></span>
    <span class="tile-plus" aria-hidden="true">+</span><span class="tile-spacer"></span>
    ${value}<span class="tile-meta">${meta}</span>${flag}</button>`;
}

function medStatus(ms) {
  const m = med(ms.medicine_id);
  if (!m) return '';
  const last = new Date(ms.last_ts);
  const since = Date.now() - last.getTime();
  let gap = '';
  if (m.min_interval_hours) {
    const need = m.min_interval_hours * HOUR;
    const pct = Math.min(1, since / need);
    const done = since >= need;
    const hours = `${fmtNum(m.min_interval_hours)} h gap`;
    gap = `<span class="gap ${done ? 'done' : ''}"><span class="gap-bar" aria-hidden="true"><span style="width:${(pct * 100).toFixed(1)}%"></span></span>
      <span class="gap-text">${done ? `${hours} has passed` : `${hours} ends ${whenLabel(new Date(last.getTime() + need))}`}</span></span>`;
  }
  const amount = ms.last_dose == null ? 'Amount unknown' : `${fmtNum(ms.last_dose)} ${esc(m.unit)}`;
  const count = m.max_per_24h ? `${ms.count_24h} of ${m.max_per_24h} in 24 h` : `${ms.count_24h}× in 24 h`;
  return `<span class="med-row"><span class="med-name">${esc(m.name)}</span><span class="med-count">${count}</span>
    <span class="med-when">${amount} at ${fmtTime(last)}, ${ago(ms.last_ts)}</span>${gap}</span>`;
}

function medTile(t, size) {
  const recent = ((S.summary && S.summary.medicines) || [])
    .filter((m) => Date.now() - new Date(m.last_ts).getTime() < 48 * HOUR).slice(0, 4);
  const rows = recent.map(medStatus).join('');
  return `<button class="tile ${size}" data-action="log" data-id="${t.id}">
    <span class="tile-head"><span class="tile-emoji" aria-hidden="true">${esc(t.emoji)}</span><span class="tile-name">${esc(t.name)}</span></span>
    <span class="tile-plus" aria-hidden="true">+</span>
    ${rows ? `<span class="med-list">${rows}</span>` : '<span class="tile-meta" style="margin-top:6px">Nothing given in the last 2 days</span>'}</button>`;
}

function entryList(entries, emptyText) {
  if (!entries.length) return `<p class="empty">${esc(emptyText)}</p>`;
  let html = '';
  let current = null;
  for (const e of entries) {
    const t = tracker(e.tracker_id);
    if (!t) continue;
    const d = new Date(e.ts);
    const key = dayKey(d);
    if (key !== current) {
      if (current) html += '</ul>';
      current = key;
      html += `<h3 class="day">${dayLabel(d)}</h3><ul class="list">`;
    }
    const ds = describe(e, t);
    html += `<li><button class="row" data-action="edit" data-id="${e.id}">
      <span class="row-time">${fmtTime(d)}</span><span class="row-emoji" aria-hidden="true">${esc(t.emoji)}</span>
      <span class="row-main"><span class="row-title"><span class="sr">${esc(t.name)}: </span>${esc(ds.main || t.name)}</span>
      ${ds.rest ? `<span class="row-sub">${esc(ds.rest)}</span>` : ''}${e.note ? `<span class="row-note">${esc(e.note)}</span>` : ''}</span></button></li>`;
  }
  return `${html}</ul>`;
}

// ------------------------------------------------------------------ timeline

const RANGES_TL = [['1d', '24 h'], ['3d', '3 days'], ['7d', '7 days'], ['30d', '30 days'], ['all', 'All']];
const RANGES_CH = [['1d', '24 h'], ['3d', '3 days'], ['7d', '7 days'], ['30d', '30 days']];

function rangeChips(ranges, current, action) {
  return `<div class="chips scroll" role="group" aria-label="Period">${ranges.map(([v, l]) =>
    `<button class="chip" data-action="${action}" data-v="${v}" aria-pressed="${current === v}">${l}</button>`).join('')}</div>`;
}

function timelineView() {
  const trackerChips = [`<button class="chip" data-action="tl-tracker" data-v="" aria-pressed="${!S.tl.tracker}">Everything</button>`]
    .concat(S.trackers.map((t) => `<button class="chip" data-action="tl-tracker" data-v="${t.id}" aria-pressed="${S.tl.tracker === t.id}"><span aria-hidden="true">${esc(t.emoji)}</span> ${esc(t.name)}</button>`)).join('');
  return `<div class="filters">${rangeChips(RANGES_TL, S.tl.range, 'tl-range')}
    <div class="chips scroll" role="group" aria-label="Show">${trackerChips}</div></div>
    ${entryList(S.tl.entries, 'Nothing logged in this period.')}`;
}

// ------------------------------------------------------------------ charts

function niceStep(span, target) {
  const raw = span / target;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  return (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10) * mag;
}

function stepDecimals(step) {
  const t = String(Number(step.toFixed(6)));
  return t.includes('.') ? t.split('.')[1].length : 0;
}

function xTicks(start, end, range) {
  const ticks = [];
  if (range === '1d') {
    const d = new Date(start); d.setMinutes(0, 0, 0);
    d.setHours(Math.ceil(d.getHours() / 6) * 6);
    for (; d <= end; d.setHours(d.getHours() + 6)) ticks.push([new Date(d), fmtTime(d)]);
  } else {
    const every = range === '30d' ? 7 : 1;
    const d = new Date(start); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + 1);
    for (let i = 0; d <= end; d.setDate(d.getDate() + 1), i++) {
      if (i % every === 0) ticks.push([new Date(d), range === '3d' ? `${WD[d.getDay()]} ${fmtShort(d)}` : fmtShort(d)]);
    }
  }
  return ticks;
}

const CW = 340, CH = 196, PL = 38, PR = 12, PT = 12, PB = 46;

function lineChart(key, t, f, pts, meds, start, end) {
  const dec = f.decimals ?? 1;
  const vals = pts.map((p) => p.v);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (f.ref !== undefined && f.ref >= lo - 2 && f.ref <= hi + 2) { lo = Math.min(lo, f.ref); hi = Math.max(hi, f.ref); }
  const minSpan = dec ? 1 : 4;
  if (hi - lo < minSpan) { const mid = (hi + lo) / 2; lo = mid - minSpan / 2; hi = mid + minSpan / 2; }
  const step = niceStep(hi - lo, 4);
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  const pw = CW - PL - PR, ph = CH - PT - PB;
  const t0 = start.getTime(), t1 = end.getTime();
  const x = (ms) => PL + ((ms - t0) / (t1 - t0)) * pw;
  const y = (v) => PT + ph - ((v - lo) / (hi - lo)) * ph;
  let svg = '';
  for (let v = lo; v <= hi + step / 2; v += step) {
    svg += `<line class="grid" x1="${PL}" x2="${CW - PR}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>`;
    svg += `<text x="${PL - 6}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end">${fmtNum(v, stepDecimals(step))}</text>`;
  }
  for (const [d, label] of xTicks(start, end, S.ch.range)) {
    svg += `<text x="${x(d.getTime()).toFixed(1)}" y="${CH - 24}" text-anchor="middle">${label}</text>`;
  }
  if (f.ref !== undefined && f.ref >= lo && f.ref <= hi) {
    svg += `<line class="ref" x1="${PL}" x2="${CW - PR}" y1="${y(f.ref).toFixed(1)}" y2="${y(f.ref).toFixed(1)}"/>`;
  }
  const medY = CH - 8;
  if (meds.length) {
    svg += `<line class="axis" x1="${PL}" x2="${CW - PR}" y1="${medY}" y2="${medY}"/>`;
  }
  const sorted = pts.slice().sort((a, b) => a.t - b.t);
  if (sorted.length > 1) {
    svg += `<polyline class="series" points="${sorted.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(' ')}"/>`;
  }
  const sel = S.ch.sel && S.ch.sel.key === key ? S.ch.sel : null;
  if (sel && sel.kind === 'pt') {
    const p = sorted[sel.i];
    if (p) svg += `<line class="cross" x1="${x(p.t).toFixed(1)}" x2="${x(p.t).toFixed(1)}" y1="${PT}" y2="${PT + ph}"/>`;
  }
  sorted.forEach((p, i) => {
    const r = sel && sel.kind === 'pt' && sel.i === i ? 6.5 : 4.5;
    svg += `<circle class="pt" cx="${x(p.t).toFixed(1)}" cy="${y(p.v).toFixed(1)}" r="${r}"/>`;
  });
  meds.forEach((m, i) => {
    const mx = x(m.t);
    const on = sel && sel.kind === 'med' && sel.i === i;
    svg += `<rect class="med" x="${(mx - 5).toFixed(1)}" y="${medY - 5}" width="10" height="10" rx="3" ${on ? 'style="fill:var(--ink)"' : ''}/>`;
  });
  // hit targets (bigger than the marks)
  sorted.forEach((p, i) => {
    svg += `<circle class="hit" cx="${x(p.t).toFixed(1)}" cy="${y(p.v).toFixed(1)}" r="16" data-action="chart-sel" data-key="${key}" data-kind="pt" data-i="${i}"><title>${fmtNum(p.v, dec)} ${esc(f.unit || '')}, ${whenLabel(new Date(p.t))}</title></circle>`;
  });
  meds.forEach((m, i) => {
    svg += `<rect class="hit" x="${(x(m.t) - 14).toFixed(1)}" y="${medY - 14}" width="28" height="28" data-action="chart-sel" data-key="${key}" data-kind="med" data-i="${i}"/>`;
  });

  let detail = '';
  if (sel && sel.kind === 'pt' && sorted[sel.i]) {
    const p = sorted[sel.i];
    detail = `<b>${fmtNum(p.v, dec)} ${esc(f.unit || '')}</b> at ${fmtTime(new Date(p.t))}, ${dayLabel(new Date(p.t))}`;
  } else if (sel && sel.kind === 'med' && meds[sel.i]) {
    const m = meds[sel.i];
    detail = `<b>${esc(m.label)}</b> at ${fmtTime(new Date(m.t))}, ${dayLabel(new Date(m.t))}`;
  } else {
    detail = '<span style="color:var(--muted)">Tap a point to see its time.</span>';
  }
  const latest = sorted[sorted.length - 1];
  const title = f.primary || f.label === t.name ? t.name : `${t.name}: ${f.label}`;
  const legend = [];
  if (f.ref !== undefined && f.ref >= lo && f.ref <= hi) legend.push(`<span><i class="lg-ref" aria-hidden="true"></i>${fmtNum(f.ref, dec)} ${esc(f.unit || '')} line</span>`);
  if (meds.length) legend.push('<span><i class="lg-med" aria-hidden="true"></i>Medicine given</span>');
  return `<section class="chart-card"><div class="chart-head"><h3><span aria-hidden="true">${esc(t.emoji)}</span> ${esc(title)}</h3>
    <span class="latest">Last: <b>${fmtNum(latest.v, dec)} ${esc(f.unit || '')}</b><br>${ago(new Date(latest.t))}</span></div>
    <svg viewBox="0 0 ${CW} ${CH}" role="img" aria-label="${esc(title)} over time, ${sorted.length} values">${svg}</svg>
    ${legend.length ? `<div class="chart-legend">${legend.join('')}</div>` : ''}
    <p class="chart-detail" aria-live="polite">${detail}</p></section>`;
}

function barChart(key, t, entries, start, end) {
  const days = [];
  const d = new Date(start); d.setHours(0, 0, 0, 0);
  for (; d <= end; d.setDate(d.getDate() + 1)) days.push({ date: new Date(d), n: 0 });
  for (const e of entries) {
    const k = dayKey(new Date(e.ts));
    const bucket = days.find((b) => dayKey(b.date) === k);
    if (bucket) bucket.n += 1;
  }
  const max = Math.max(1, ...days.map((b) => b.n));
  const step = Math.max(1, Math.ceil(niceStep(max, 3)));
  const top = Math.max(2, Math.ceil(max / step) * step);
  const pw = CW - PL - PR, ph = CH - PT - PB + 18;
  const slot = pw / days.length;
  const bw = Math.max(4, Math.min(38, slot - 2));
  const y = (v) => PT + ph - (v / top) * ph;
  const sel = S.ch.sel && S.ch.sel.key === key ? S.ch.sel : null;
  let svg = '';
  for (let v = 0; v <= top + 0.001; v += step) {
    svg += `<line class="grid" x1="${PL}" x2="${CW - PR}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>`;
    svg += `<text x="${PL - 6}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end">${v}</text>`;
  }
  days.forEach((b, i) => {
    const cx = PL + slot * i + slot / 2;
    if (b.n) {
      const h = y(0) - y(b.n);
      const r = Math.min(4, bw / 2, h);
      const x0 = cx - bw / 2, y0 = y(b.n), yb = y(0);
      svg += `<path class="bar ${sel && sel.i === i ? 'sel' : ''}" d="M${x0},${yb} V${y0 + r} Q${x0},${y0} ${x0 + r},${y0} H${x0 + bw - r} Q${x0 + bw},${y0} ${x0 + bw},${y0 + r} V${yb} Z"/>`;
      if (days.length <= 7) svg += `<text x="${cx.toFixed(1)}" y="${(y0 - 5).toFixed(1)}" text-anchor="middle" style="fill:var(--ink);font-weight:700">${b.n}</text>`;
    }
    const every = days.length > 10 ? 7 : 1;
    if (i % every === 0) svg += `<text x="${cx.toFixed(1)}" y="${CH - 10}" text-anchor="middle">${days.length <= 7 ? WD[b.date.getDay()] : fmtShort(b.date)}</text>`;
    svg += `<rect class="hit" x="${(cx - slot / 2).toFixed(1)}" y="${PT}" width="${slot.toFixed(1)}" height="${ph}" data-action="chart-sel" data-key="${key}" data-kind="bar" data-i="${i}"><title>${b.n} on ${fmtDate(b.date)}</title></rect>`;
  });
  const b = sel ? days[sel.i] : null;
  const detail = b ? `<b>${b.n}</b> on ${dayLabel(b.date)}` : '<span style="color:var(--muted)">Tap a day to see the count.</span>';
  const total = entries.length;
  return `<section class="chart-card"><div class="chart-head"><h3><span aria-hidden="true">${esc(t.emoji)}</span> ${esc(t.name)} per day</h3>
    <span class="latest"><b>${total}</b> in this period</span></div>
    <svg viewBox="0 0 ${CW} ${CH}" role="img" aria-label="${esc(t.name)} per day">${svg}</svg>
    <p class="chart-detail" aria-live="polite">${detail}</p></section>`;
}

function chartsView() {
  const start = rangeStart(S.ch.range);
  const end = new Date();
  const entries = S.ch.entries;
  const medT = trackerByKey('medicine');
  const medMarks = entries.filter((e) => medT && e.tracker_id === medT.id)
    .map((e) => ({ t: new Date(e.ts).getTime(), label: describe(e, medT).main })).sort((a, b) => a.t - b.t);
  let cards = '';
  for (const t of visibleTrackers()) {
    const mine = entries.filter((e) => e.tracker_id === t.id);
    const numFields = t.fields.filter((f) => f.type === 'number');
    if (numFields.length) {
      for (const f of numFields) {
        const pts = mine.filter((e) => typeof e.data[f.id] === 'number').map((e) => ({ t: new Date(e.ts).getTime(), v: e.data[f.id] }));
        if (pts.length) cards += lineChart(`${t.id}:${f.id}`, t, f, pts, medMarks, start, end);
      }
    } else if (t.key !== 'note' && mine.length) {
      cards += barChart(`${t.id}:count`, t, mine, start, end);
    }
  }
  return `<div class="filters">${rangeChips(RANGES_CH, S.ch.range, 'ch-range')}</div>
    ${cards || '<p class="empty">Nothing to chart in this period yet. Charts appear once you log something.</p>'}`;
}

// ------------------------------------------------------------------ sheet helpers

function openSheet(html) {
  $('#sheet-root').innerHTML = `<div class="sheet-backdrop" data-action="close-sheet"></div>
    <div class="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title"><div class="grip" aria-hidden="true"></div>${html}</div>`;
  document.body.classList.add('sheet-open');
}
function closeSheet() {
  opening++;
  $('#sheet-root').innerHTML = '';
  document.body.classList.remove('sheet-open');
  draft = null;
  tdraft = null;
}
const sheetOpen = () => !!$('#sheet-root .sheet');
function sheetHead(title) {
  return `<header class="sheet-head"><h2 id="sheet-title">${title}</h2>
    <button type="button" class="icon-btn" data-action="close-sheet" aria-label="Close">×</button></header>`;
}

let toastTimer;
function toast(msg) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2400);
}

// ------------------------------------------------------------------ entry sheet

function lastValue(fieldId) {
  const last = S.summary && draft && S.summary.last[draft.t.id];
  return last && last.kid_id === draft.kidId ? last.data[fieldId] : undefined;
}

function stepFor(f, unit) {
  if (f.type === 'dose') return { ml: 0.5, mg: 5, 'tablet(s)': 0.5 }[unit] || 1;
  return 10 ** -(f.decimals ?? 1);
}

function numberField(f, value, unit, placeholder) {
  const id = `f-${f.id}`;
  return `<div class="field" data-field="${f.id}"><label for="${id}">${esc(f.label)}</label>
    <div class="stepper">
      <button type="button" class="step" data-action="step" data-f="${f.id}" data-dir="-1" aria-label="Less">−</button>
      <div class="num-wrap"><input id="${id}" data-f="${f.id}" class="num" inputmode="decimal" autocomplete="off" enterkeyhint="done"
        placeholder="${esc(placeholder)}" value="${esc(value)}"><span class="unit" data-unit="${f.id}">${esc(unit)}</span></div>
      <button type="button" class="step" data-action="step" data-f="${f.id}" data-dir="1" aria-label="More">+</button>
    </div></div>`;
}

function fieldHtml(f) {
  const v = draft.data[f.id];
  switch (f.type) {
    case 'number': {
      const lv = lastValue(f.id);
      const ph = typeof lv === 'number' ? fmtNum(lv, f.decimals ?? 1) : f.id === 'temp' ? '37,0' : '';
      return numberField(f, v != null ? String(v).replace('.', ',') : '', f.unit || '', ph);
    }
    case 'dose': {
      const m = selectedMedicine();
      const unknown = draft.entry && v == null;
      return numberField(f, v != null ? String(v).replace('.', ',') : '', m?.unit || '', '') +
        `<p id="dose-hint" class="hint" aria-live="polite"></p>
        <label class="check amount-unknown"><input type="checkbox" id="amount-unknown" ${unknown ? 'checked' : ''}> Amount unknown</label>`;
    }
    case 'choice':
      return `<fieldset class="field"><legend>${esc(f.label)}</legend><div class="chips">${f.options.map((o) =>
        `<button type="button" class="chip" data-action="choose" data-f="${f.id}" data-v="${esc(o)}" aria-pressed="${v === o}">${esc(o)}</button>`).join('')}</div></fieldset>`;
    case 'bool':
      return `<fieldset class="field"><legend>${esc(f.label)}</legend><div class="chips">
        <button type="button" class="chip" data-action="choose" data-f="${f.id}" data-v="true" aria-pressed="${v === true}">Yes</button>
        <button type="button" class="chip" data-action="choose" data-f="${f.id}" data-v="false" aria-pressed="${v === false}">No</button></div></fieldset>`;
    case 'text':
      return `<div class="field"><label for="f-${f.id}">${esc(f.label)}</label><textarea id="f-${f.id}" data-f="${f.id}" rows="3">${esc(v || '')}</textarea></div>`;
    case 'medicine': {
      const list = draft.history.medicines.filter((m) => !m.hidden || m.id === v);
      if (!list.length) {
        return `<div class="field"><p class="notice" style="background:var(--surface-2);color:var(--ink)">You haven’t added any medicines yet.</p>
          <button type="button" class="link-btn" data-action="goto-meds">Add a medicine in Settings</button></div>`;
      }
      return `<fieldset class="field"><legend>${esc(f.label)}</legend><div class="chips">${list.map((m) =>
        `<button type="button" class="chip" data-action="pick-med" data-v="${m.id}" aria-pressed="${v === m.id}">${esc(m.name)}</button>`).join('')}</div>
        <div id="med-notice" aria-live="polite"></div></fieldset>`;
    }
    default: return '';
  }
}

function timeHtml() {
  const opts = [['now', 'Now'], ['15', '15 min ago'], ['30', '30 min ago'], ['60', '1 h ago'], ['custom', 'Pick time']];
  const custom = draft.whenMode === 'custom';
  return `<fieldset class="field"><legend>Time</legend><div class="chips">${opts.map(([v, l]) =>
    `<button type="button" class="chip" data-action="when" data-v="${v}" aria-pressed="${draft.whenMode === v}">${l}</button>`).join('')}</div>
    <input id="f-when" class="input" type="datetime-local" style="margin-top:10px" ${custom ? '' : 'hidden'}
      value="${toInputValue(draft.when || new Date())}" aria-label="Date and time">
    <select id="time-fold" aria-label="Repeated hour" hidden>
      <option value="first">First occurrence · before clock change</option>
      <option value="second">Second occurrence · after clock change</option>
    </select></fieldset>`;
}

async function openEntry(trackerId, entry) {
  const t = tracker(trackerId);
  if (!t) return;
  const k = kidById(entry ? entry.kid_id : S.kidId);
  if (!k || k.id !== S.kidId || !S.syncedAt) return;
  const ticket = ++opening;
  let history;
  if (t.key === 'medicine') {
    try {
      history = await api('GET', `/api/kids/${k.id}/medicine-history`);
    } catch (err) {
      if (ticket === opening && !locked) {
        S.syncFailed = true;
        render();
        toast(err.message);
      }
      return;
    }
    if (ticket !== opening || locked || history.kid_id !== S.kidId || sheetOpen()) return;
    if (entry && !history.events.some((e) => e.id === entry.id && e.updated_at === entry.revision)) {
      toast('This entry changed. Open the updated entry.');
      await refresh();
      return;
    }
  }
  draft = {
    t, entry, kidId: k.id, history,
    data: entry ? { ...entry.data } : {},
    whenMode: entry ? 'custom' : 'now',
    when: entry ? new Date(entry.ts) : null,
  };
  const title = entry ? `Edit ${esc(t.name.toLowerCase())}` : `<span aria-hidden="true">${esc(t.emoji)}</span> ${esc(t.name)}`;
  openSheet(`${sheetHead(title)}
    <p class="for-kid" style="--c:${k.color}"><span class="dot" aria-hidden="true"></span>${esc(k.name)}</p>
    <form id="entry-form" class="${history ? 'medicine-form' : ''}" novalidate>
      ${t.fields.map(fieldHtml).join('')}
      ${timeHtml()}
      <div class="field"><label for="f-note">Note <span class="opt">(optional)</span></label>
        <textarea id="f-note" rows="2" placeholder="e.g. didn’t want to drink">${esc(entry ? entry.note : '')}</textarea></div>
      <p class="form-error" role="alert" hidden></p>
      <div class="actions">
        ${entry ? '<button type="button" class="btn danger" data-action="delete-entry">Delete</button>' : ''}
        <button type="submit" class="btn primary">${entry ? 'Save changes' : `Save for ${esc(k.name)}`}</button>
      </div>
    </form>`);
  updateTimeChoice();
  if (history) updateMedNotice();
}

function selectedMedicine() {
  return draft.history?.medicines.find((m) => m.id === draft.data.medicine);
}

function updateMedNotice() {
  const m = selectedMedicine();
  const unknown = $('#amount-unknown');
  const input = $('#f-dose');
  unknown.disabled = !m;
  input.disabled = !m || unknown.checked;
  $$('[data-field="dose"] .step').forEach((el) => { el.disabled = input.disabled; });
  const hint = $('#dose-hint');
  const box = $('#med-notice');
  hint.textContent = m ? '' : 'Choose a medicine first.';
  if (!box) return;
  box.innerHTML = '';
  const when = entryTime();
  if (!m || !when) return;

  const at = when.getTime();
  const { previous, next, peak } = medicineContext(draft.history.events, m.id, draft.entry?.id, at);
  if (previous) {
    const amount = previous.dose == null ? 'amount unknown' : `${fmtNum(previous.dose)} ${m.unit}`;
    hint.textContent = `Previous entry · ${amount} at ${whenLabel(new Date(previous.ts))}`;
  } else if (m.default_amount != null) {
    hint.textContent = `Usual amount in Settings · ${fmtNum(m.default_amount)} ${m.unit}`;
  } else {
    hint.textContent = 'No earlier entry for this child.';
  }

  const messages = [];
  if (at > Date.now() + 60000) messages.push('This time is in the future.');
  const gap = m.min_interval_hours * HOUR;
  for (const other of [previous, next]) {
    if (!other) continue;
    const time = Date.parse(other.ts);
    const distance = Math.abs(time - at);
    if (distance < gap) {
      const interval = `${fmtNum(m.min_interval_hours)} h gap`;
      const label = whenLabel(new Date(time));
      messages.push(other === previous
        ? `Previous entry at ${label}. The ${interval} ends at ${whenLabel(new Date(time + gap))}.`
        : `Next entry at ${label}, within the ${interval} you set.`);
    }
  }
  if (m.max_per_24h && peak >= m.max_per_24h) {
    messages.push(`This would make ${peak + 1} doses within 24 h. You set a limit of ${m.max_per_24h}.`);
  }
  box.innerHTML = messages.map((msg) => `<p class="notice">⚠︎ ${esc(msg)}</p>`).join('');
}

function pickMedicine(id) {
  if (id !== draft.data.medicine) {
    draft.data.medicine = id;
    delete draft.data.dose;
    $('#f-dose').value = '';
    $('#amount-unknown').checked = false;
  }
  $$('[data-action="pick-med"]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.v) === id)));
  $('[data-unit="dose"]').textContent = selectedMedicine().unit;
  updateMedNotice();
}

function stepNumber(fid, dir) {
  const f = draft.t.fields.find((x) => x.id === fid);
  const input = $(`#f-${fid}`);
  const m = selectedMedicine();
  if (f.type === 'dose' && !m) { toast('Pick a medicine first'); return; }
  const step = stepFor(f, m && m.unit);
  let v = parseNum(input.value);
  if (v === null || Number.isNaN(v)) {
    const ph = parseNum(input.placeholder);
    v = ph !== null && !Number.isNaN(ph) ? ph : 0;
  }
  v = Math.round((v + dir * step) / step) * step;
  if (f.min !== undefined) v = Math.max(f.min, v);
  if (f.max !== undefined) v = Math.min(f.max, v);
  if (f.type === 'dose') v = Math.max(step, v);
  input.value = fmtNum(v, f.type === 'dose' ? undefined : (f.decimals ?? 1));
}

// datetime-local drops seconds and cannot distinguish a repeated hour.
function updateTimeChoice() {
  const fold = $('#time-fold');
  const val = $('#f-when').value;
  const first = new Date(val);
  const tomorrow = new Date(first);
  tomorrow.setDate(first.getDate() + 1);
  const minutes = tomorrow.getTimezoneOffset() - first.getTimezoneOffset();
  const later = new Date(first.getTime() + minutes * 60000);
  fold.hidden = draft.whenMode !== 'custom' || !(minutes > 0 && toInputValue(later) === val);
  fold.dataset.minutes = String(minutes);
  fold.value = !fold.hidden && draft.when?.getTimezoneOffset() === later.getTimezoneOffset() ? 'second' : 'first';
}

function entryTime() {
  if (draft.whenMode === 'custom') {
    const val = $('#f-when').value;
    const d = new Date(val);
    if (!val || !Number.isFinite(d.getTime()) || toInputValue(d) !== val) return null;
    const fold = $('#time-fold');
    if (!fold.hidden && fold.value === 'second') d.setTime(d.getTime() + Number(fold.dataset.minutes) * 60000);
    if (draft.when && toInputValue(draft.when) === val && draft.when.getTimezoneOffset() === d.getTimezoneOffset()) {
      return draft.when;
    }
    return d;
  }
  if (draft.whenMode === 'now') return new Date();
  return new Date(Date.now() - Number(draft.whenMode) * 60000);
}

async function submitEntry(form) {
  const data = { ...draft.data };
  for (const f of draft.t.fields) {
    if (f.type === 'number' || f.type === 'dose') {
      const n = f.type === 'dose' && $('#amount-unknown').checked ? null : parseNum($(`#f-${f.id}`).value);
      if (Number.isNaN(n)) { showError(form, `${f.label} must be a number, like 38,5`); return; }
      if (n === null) delete data[f.id]; else data[f.id] = n;
    } else if (f.type === 'text') {
      const v = $(`#f-${f.id}`).value.trim();
      if (v) data[f.id] = v; else delete data[f.id];
    }
  }
  const when = entryTime();
  if (!when) { showError(form, 'Pick a date and time'); return; }
  const current = draft;
  const ts = when === draft.when ? draft.entry.ts : when.toISOString();
  const payload = { ts, data, note: $('#f-note').value.trim(), revision: draft.entry?.revision };
  if (draft.history) {
    if (!selectedMedicine()) { showError(form, 'Pick a medicine'); return; }
    payload.history_revision = draft.history.revision;
    payload.amount_unknown = $('#amount-unknown').checked;
    if (data.dose == null && !payload.amount_unknown) {
      showError(form, 'Enter an amount or mark it as unknown.');
      return;
    }
  }
  const btn = $('button[type="submit"]', form);
  btn.disabled = true;
  try {
    const k = kidById(draft.kidId);
    if (draft.entry) {
      await api('PUT', `/api/entries/${draft.entry.id}`, payload);
      toast('Changes saved');
    } else {
      await api('POST', '/api/entries', { ...payload, kid_id: draft.kidId, tracker_id: draft.t.id });
      toast(`Saved for ${k.name}`);
    }
    if (draft === current) closeSheet();
    await refresh();
  } catch (err) {
    if (draft !== current) return;
    btn.disabled = false;
    showError(form, err.message);
    if (err.status === 409 && draft.history) {
      btn.disabled = true;
      const fresh = await api('GET', `/api/kids/${current.kidId}/medicine-history`);
      if (draft !== current) return;
      if (current.entry && !fresh.events.some((e) => e.id === current.entry.id && e.updated_at === current.entry.revision)) {
        const updated = fresh.events.find((e) => e.id === current.entry.id);
        if (updated) {
          const m = fresh.medicines.find((item) => item.id === updated.medicine);
          const amount = updated.dose == null ? 'amount unknown' : `${fmtNum(updated.dose)} ${m?.unit || ''}`;
          showError(form, `Saved on the other device: ${m?.name || 'Medicine'} · ${amount} at ${whenLabel(new Date(updated.ts))}. ${err.message}`);
        }
        return;
      }
      if (JSON.stringify(fresh.medicines) !== JSON.stringify(current.history.medicines)) {
        showError(form, 'Medicine settings changed. Close this form and reopen it to check the new settings.');
        btn.disabled = true;
        return;
      }
      current.history = fresh;
      updateMedNotice();
      btn.disabled = false;
      const notices = $('#med-notice');
      if (notices) {
        const prompt = document.createElement('p');
        prompt.className = 'notice';
        prompt.textContent = 'History changed. Review the updated information before saving again.';
        notices.prepend(prompt);
        notices.scrollIntoView({ block: 'center' });
      }
    }
  }
}

// ------------------------------------------------------------------ settings

function settingsView() {
  const kids = S.kids.map((k) => `<li><button class="grow" data-action="edit-kid" data-id="${k.id}">
    <span class="dot" style="--c:${k.color}" aria-hidden="true"></span><span class="grow-main"><span class="grow-title">${esc(k.name)}</span></span><span aria-hidden="true">›</span></button></li>`).join('');
  const trackers = S.trackers.map((t, i) => `<li class="tracker-li"><button class="grow" data-action="edit-tracker" data-id="${t.id}">
    <span class="em" aria-hidden="true">${esc(t.emoji)}</span><span class="grow-main"><span class="grow-title">${esc(t.name)}</span>
    <span class="grow-sub">${t.fields.length} ${t.fields.length === 1 ? 'field' : 'fields'}${t.key ? ', built in' : ''}</span></span>
    ${t.hidden ? '<span class="tag">Hidden</span>' : ''}</button>
    <span class="order"><button data-action="move" data-id="${t.id}" data-dir="-1" aria-label="Move ${esc(t.name)} up" ${i === 0 ? 'disabled' : ''}>▲</button>
    <button data-action="move" data-id="${t.id}" data-dir="1" aria-label="Move ${esc(t.name)} down" ${i === S.trackers.length - 1 ? 'disabled' : ''}>▼</button></span></li>`).join('');
  const meds = S.medicines.map((m) => {
    const bits = [m.unit];
    if (m.default_amount != null) bits.push(`usually ${fmtNum(m.default_amount)} ${m.unit}`);
    if (m.min_interval_hours) bits.push(`${fmtNum(m.min_interval_hours)} h gap`);
    if (m.max_per_24h) bits.push(`max ${m.max_per_24h} in 24 h`);
    return `<li><button class="grow" data-action="edit-med" data-id="${m.id}"><span class="grow-main"><span class="grow-title">${esc(m.name)}</span>
      <span class="grow-sub">${esc(bits.join(', '))}</span></span>${m.hidden ? '<span class="tag">Hidden</span>' : ''}<span aria-hidden="true">›</span></button></li>`;
  }).join('');
  const expKid = S.exp.kid ?? (S.kidId || '');
  return `
    <h2 class="section-title">Children</h2>
    <ul class="group">${kids}<li><button class="grow add" data-action="add-kid">+ Add child</button></li></ul>
    <h2 class="section-title">Trackers</h2>
    <ul class="group">${trackers}<li><button class="grow add" data-action="add-tracker">+ Add tracker</button></li></ul>
    <h2 class="section-title">Medicines</h2>
    <ul class="group">${meds}<li><button class="grow add" data-action="add-med">+ Add medicine</button></li></ul>
    <h2 class="section-title">Export</h2>
    <div class="card">
      <div class="field"><label for="exp-kid">Child</label><select id="exp-kid">
        ${S.kids.map((k) => `<option value="${k.id}" ${String(expKid) === String(k.id) ? 'selected' : ''}>${esc(k.name)}</option>`).join('')}
        <option value="" ${expKid === '' ? 'selected' : ''}>All children (CSV only)</option></select></div>
      <div class="two"><div class="field"><label for="exp-from">From</label><input id="exp-from" class="input" type="date" value="${esc(S.exp.from)}"></div>
        <div class="field"><label for="exp-to">To</label><input id="exp-to" class="input" type="date" value="${esc(S.exp.to)}"></div></div>
      <p class="hint">Leave the dates empty to export everything.</p>
      <div class="actions"><a class="btn secondary" data-action="export" data-kind="csv" href="#">CSV file</a>
        <a class="btn primary" data-action="export" data-kind="pdf" href="#" target="_blank" rel="noopener" ${expKid === '' ? 'aria-disabled="true"' : ''}>PDF report</a></div>
    </div>
    <h2 class="section-title">Security</h2>
    <ul class="group"><li><button class="grow" data-action="change-pin"><span class="grow-main"><span class="grow-title">Change PIN</span></span><span aria-hidden="true">›</span></button></li>
      <li><button class="grow" data-action="logout"><span class="grow-main"><span class="grow-title">Lock on this device</span><span class="grow-sub">You’ll need the PIN to open the log again.</span></span></button></li></ul>
    <p class="version">Kids Health Log ${esc(S.version)}. Data is stored only on your NAS.</p>`;
}

function exportUrl(kind) {
  const kidId = $('#exp-kid').value;
  const from = $('#exp-from').value, to = $('#exp-to').value;
  S.exp = { kid: kidId, from, to };
  const q = new URLSearchParams();
  if (kidId) q.set('kid_id', kidId);
  if (from) q.set('start', new Date(`${from}T00:00:00`).toISOString());
  if (to) q.set('end', new Date(`${to}T23:59:59`).toISOString());
  return `/api/export.${kind}?${q}`;
}

// kids
function kidFields(k) {
  return `<div class="field"><label for="kid-name">Name</label><input id="kid-name" class="input" maxlength="40" value="${esc(k.name)}" autocomplete="off" autocapitalize="words"></div>
    <fieldset class="field"><legend>Colour</legend><div class="swatches" role="radiogroup">${S.kidColors.map((c, i) =>
      `<button type="button" class="swatch" style="--c:${c}" data-action="swatch" data-v="${c}" aria-pressed="${c === k.color}" aria-label="${COLOR_NAMES[i] || c}"></button>`).join('')}</div>
    <input type="hidden" id="kid-color" value="${esc(k.color)}"></fieldset>`;
}

function openKid(k) {
  const used = new Set(S.kids.map((x) => x.color));
  const data = k || { name: '', color: S.kidColors.find((c) => !used.has(c)) || S.kidColors[0] };
  openSheet(`${sheetHead(k ? `Edit ${esc(k.name)}` : 'Add child')}
    <form id="kid-form" data-mode="${k ? 'edit' : 'new'}" data-id="${k ? k.id : ''}">${kidFields(data)}
      <p class="form-error" role="alert" hidden></p>
      <div class="actions">${k ? '<button type="button" class="btn danger" data-action="delete-kid">Delete</button>' : ''}
      <button class="btn primary" type="submit">${k ? 'Save changes' : 'Add child'}</button></div></form>`);
}

async function submitKid(form) {
  const payload = { name: $('#kid-name', form).value, color: $('#kid-color', form).value };
  try {
    if (form.dataset.mode === 'edit') {
      await api('PUT', `/api/kids/${form.dataset.id}`, payload);
      toast('Changes saved');
    } else {
      const k = await api('POST', '/api/kids', payload);
      S.kidId = k.id;
      store.set('kh.kid', k.id);
      toast(`${k.name} added`);
    }
    closeSheet();
    await reloadAll();
  } catch (err) { showError(form, err.message); }
}

// trackers
const FIELD_TYPES = [['number', 'Number'], ['choice', 'Choice'], ['bool', 'Yes / no'], ['text', 'Text']];
const EMOJI_IDEAS = ['🤮', '🤧', '💧', '😴', '🩹', '🍼', '🥣', '⚖️', '👂', '😷', '💦', '🦷'];

function openTracker(t) {
  tdraft = t ? JSON.parse(JSON.stringify(t)) : {
    id: null, key: null, name: '', emoji: '📌', hidden: false,
    fields: [{ id: null, label: '', type: 'number', unit: '', decimals: 1 }],
  };
  renderTrackerSheet();
}

function fieldBox(f, i) {
  if (f.locked) {
    const what = f.type === 'medicine' ? 'Picked from your medicine list' : 'Unit comes from the medicine';
    return `<div class="fbox fbox-locked"><span><b>${esc(f.label)}</b><br>${what}</span><span class="tag">Built in</span></div>`;
  }
  const used = tdraft.used_fields?.includes(f.id);
  const typeSel = `<select ${used ? 'disabled' : ''} data-fi="${i}" data-prop="type" aria-label="Type">${FIELD_TYPES.map(([v, l]) => `<option value="${v}" ${f.type === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  let extra = '';
  if (f.type === 'number') {
    extra = `<div class="fbox-row"><div class="field"><label>Unit</label><input class="input" data-fi="${i}" data-prop="unit" maxlength="12" value="${esc(f.unit || '')}" placeholder="e.g. ml, kg, °C"></div>
      <div class="field"><label>Decimals</label><select data-fi="${i}" data-prop="decimals">${[0, 1, 2].map((d) => `<option value="${d}" ${(f.decimals ?? 1) === d ? 'selected' : ''}>${d === 0 ? 'None (12)' : d === 1 ? 'One (12,5)' : 'Two (12,25)'}</option>`).join('')}</select></div></div>`;
  } else if (f.type === 'choice') {
    extra = `<div class="field"><label>Choices, separated by commas</label><input class="input" data-fi="${i}" data-prop="options" value="${esc(Array.isArray(f.options) ? f.options.join(', ') : (f.options || ''))}" placeholder="e.g. Mild, Medium, Strong"></div>`;
  }
  return `<div class="fbox"><div class="fbox-row"><div class="field"><label>Field name</label><input class="input" data-fi="${i}" data-prop="label" maxlength="40" value="${esc(f.label)}" placeholder="e.g. Amount"></div>
    <div class="field"><label>Type</label>${typeSel}</div></div>${extra}
    ${used ? '<p class="hint">Type locked to keep saved values. Add a new field for a different type.</p>' : tdraft.key && f.primary ? '' : `<button type="button" class="link-btn danger" data-action="rm-field" data-i="${i}">Remove field</button>`}</div>`;
}

function renderTrackerSheet() {
  const t = tdraft;
  const isNew = !t.id;
  openSheet(`${sheetHead(isNew ? 'New tracker' : `Edit ${esc(t.name)}`)}
    <form id="tracker-form" novalidate>
      <div class="two" style="grid-template-columns:1fr 88px">
        <div class="field"><label for="t-name">Name</label><input id="t-name" class="input" maxlength="40" value="${esc(t.name)}" placeholder="e.g. Vomiting"></div>
        <div class="field"><label for="t-emoji">Emoji</label><input id="t-emoji" class="input" maxlength="16" value="${esc(t.emoji)}" style="text-align:center;font-size:22px"></div>
      </div>
      <div class="emoji-row" aria-label="Emoji ideas">${EMOJI_IDEAS.map((e) => `<button type="button" data-action="emoji" data-v="${e}">${e}</button>`).join('')}</div>
      <h3 class="section-title" style="font-size:18px;margin-top:24px">Fields</h3>
      <div id="fboxes">${t.fields.map(fieldBox).join('')}</div>
      <button type="button" class="link-btn" data-action="add-field" style="margin-top:8px">+ Add field</button>
      ${isNew ? '' : `<label class="check"><input type="checkbox" id="t-hidden" ${t.hidden ? 'checked' : ''}> Hide from Today and Charts</label>`}
      <p class="form-error" role="alert" hidden></p>
      <div class="actions">${!isNew && !t.key ? '<button type="button" class="btn danger" data-action="delete-tracker">Delete</button>' : ''}
        <button class="btn primary" type="submit">${isNew ? 'Add tracker' : 'Save changes'}</button></div>
    </form>`);
}

function syncTrackerDraft() {
  if (!tdraft) return;
  tdraft.name = $('#t-name').value;
  tdraft.emoji = $('#t-emoji').value;
  const hidden = $('#t-hidden');
  if (hidden) tdraft.hidden = hidden.checked;
}

async function submitTracker(form) {
  syncTrackerDraft();
  const fields = tdraft.fields.map((f) => {
    if (f.locked) return f;
    const out = { ...f };
    if (typeof out.options === 'string') out.options = out.options.split(',').map((s) => s.trim()).filter(Boolean);
    return out;
  });
  const payload = { name: tdraft.name, emoji: tdraft.emoji, fields, hidden: tdraft.hidden };
  try {
    if (tdraft.id) { await api('PUT', `/api/trackers/${tdraft.id}`, payload); toast('Changes saved'); }
    else { await api('POST', '/api/trackers', payload); toast(`${tdraft.name.trim()} added`); }
    closeSheet();
    await reloadAll();
  } catch (err) { showError(form, err.message); }
}

// medicines
function openMedicine(m) {
  const d = m || { name: '', unit: 'ml', default_amount: null, min_interval_hours: null, max_per_24h: null, hidden: false };
  openSheet(`${sheetHead(m ? `Edit ${esc(m.name)}` : 'Add medicine')}
    <form id="med-form" data-id="${m ? m.id : ''}" novalidate>
      <div class="field"><label for="m-name">Name</label><input id="m-name" class="input" maxlength="60" value="${esc(d.name)}" placeholder="e.g. Nurofen junior" autocomplete="off"></div>
      <div class="two">
        <div class="field"><label for="m-unit">Unit</label><select id="m-unit" ${m?.used ? 'disabled' : ''}>${S.medUnits.map((u) => `<option ${u === d.unit ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select></div>
        <div class="field"><label for="m-amount">Usual amount <span class="opt">(optional)</span></label><input id="m-amount" class="input" inputmode="decimal" value="${esc(fmtNum(d.default_amount))}"></div>
      </div>
      <div class="two">
        <div class="field"><label for="m-gap">Hours between doses <span class="opt">(optional)</span></label><input id="m-gap" class="input" inputmode="decimal" value="${esc(fmtNum(d.min_interval_hours))}"></div>
        <div class="field"><label for="m-max">Max doses per 24 h <span class="opt">(optional)</span></label><input id="m-max" class="input" inputmode="numeric" value="${esc(d.max_per_24h ?? '')}"></div>
      </div>
      ${m?.used ? '<p class="hint">This unit is locked to preserve earlier entries. For a different unit, hide this medicine and add another.</p>' : ''}
      <p class="hint">Copy these from the package leaflet or your doctor’s instructions. Reminders use only the limits you set. Previous amounts are shown as hints. Enter each new amount yourself.</p>
      ${m ? `<label class="check"><input type="checkbox" id="m-hidden" ${d.hidden ? 'checked' : ''}> Hide from the medicine list</label>` : ''}
      <p class="form-error" role="alert" hidden></p>
      <div class="actions">${m ? '<button type="button" class="btn danger" data-action="delete-med">Delete</button>' : ''}
        <button class="btn primary" type="submit">${m ? 'Save changes' : 'Add medicine'}</button></div>
    </form>`);
}

async function submitMedicine(form) {
  const payload = {
    name: $('#m-name').value, unit: $('#m-unit').value,
    default_amount: $('#m-amount').value, min_interval_hours: $('#m-gap').value, max_per_24h: $('#m-max').value,
    hidden: $('#m-hidden') ? $('#m-hidden').checked : false,
  };
  try {
    if (form.dataset.id) { await api('PUT', `/api/medicines/${form.dataset.id}`, payload); toast('Changes saved'); }
    else { await api('POST', '/api/medicines', payload); toast(`${payload.name.trim()} added`); }
    closeSheet();
    await reloadAll();
  } catch (err) { showError(form, err.message); }
}

function openPinChange() {
  openSheet(`${sheetHead('Change PIN')}
    <form id="pin-form" novalidate autocomplete="off">
      <div class="field"><label for="p-old">Current PIN</label><input id="p-old" class="input" type="password" inputmode="numeric" maxlength="12" autocomplete="current-password"></div>
      <div class="field"><label for="p-new">New PIN (4–12 digits)</label><input id="p-new" class="input" type="password" inputmode="numeric" maxlength="12" autocomplete="new-password"></div>
      <div class="field"><label for="p-rep">Repeat new PIN</label><input id="p-rep" class="input" type="password" inputmode="numeric" maxlength="12" autocomplete="new-password"></div>
      <p class="hint">Other phones will need the new PIN the next time they open the log.</p>
      <p class="form-error" role="alert" hidden></p>
      <div class="actions"><button class="btn primary" type="submit">Change PIN</button></div>
    </form>`);
}

// ------------------------------------------------------------------ events

const actions = {
  async reload() { location.reload(); },
  async refresh(el) {
    el.disabled = true;
    el.textContent = 'Syncing…';
    await refresh();
  },
  async tab(el) {
    S.view = el.dataset.v; store.set('kh.view', S.view); S.ch.sel = null;
    window.scrollTo(0, 0);
    await refresh(true);
  },
  async kid(el) {
    S.kidId = Number(el.dataset.id); store.set('kh.kid', S.kidId); S.ch.sel = null;
    applyKidTheme();
    await refresh(true);
  },
  log(el) { return openEntry(Number(el.dataset.id)); },
  edit(el) { const e = S.entries.get(Number(el.dataset.id)); if (e) return openEntry(e.tracker_id, e); },
  'close-sheet'() { closeSheet(); },
  step(el) { stepNumber(el.dataset.f, Number(el.dataset.dir)); },
  choose(el) {
    const f = el.dataset.f;
    let v = el.dataset.v;
    const field = draft.t.fields.find((x) => x.id === f);
    if (field.type === 'bool') v = v === 'true';
    draft.data[f] = draft.data[f] === v ? undefined : v;
    if (draft.data[f] === undefined) delete draft.data[f];
    $$(`[data-action="choose"][data-f="${CSS.escape(f)}"]`).forEach((b) => {
      const bv = field.type === 'bool' ? b.dataset.v === 'true' : b.dataset.v;
      b.setAttribute('aria-pressed', String(draft.data[f] === bv));
    });
  },
  'pick-med'(el) { pickMedicine(Number(el.dataset.v)); },
  when(el) {
    draft.whenMode = el.dataset.v;
    $$('[data-action="when"]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === draft.whenMode)));
    const input = $('#f-when');
    input.hidden = draft.whenMode !== 'custom';
    if (draft.whenMode === 'custom' && !draft.entry) input.value = toInputValue(new Date());
    updateTimeChoice();
    if (draft.history) updateMedNotice();
  },
  async 'delete-entry'() {
    if (!confirm('Delete this entry? This can’t be undone.')) return;
    try {
      await api('DELETE', `/api/entries/${draft.entry.id}?revision=${encodeURIComponent(draft.entry.revision)}`);
      S.entries.delete(draft.entry.id);
      closeSheet(); toast('Entry deleted');
      await refresh();
    } catch (err) { toast(err.message); }
  },
  'goto-meds'() { closeSheet(); S.view = 'settings'; store.set('kh.view', 'settings'); render(); openMedicine(null); },
  async 'tl-range'(el) { S.tl.range = el.dataset.v; await refresh(true); },
  async 'tl-tracker'(el) { S.tl.tracker = el.dataset.v ? Number(el.dataset.v) : null; await refresh(true); },
  async 'ch-range'(el) { S.ch.range = el.dataset.v; S.ch.sel = null; await refresh(true); },
  'chart-sel'(el) {
    const sel = { key: el.dataset.key, kind: el.dataset.kind, i: Number(el.dataset.i) };
    const same = S.ch.sel && S.ch.sel.key === sel.key && S.ch.sel.kind === sel.kind && S.ch.sel.i === sel.i;
    S.ch.sel = same ? null : sel;
    const y = window.scrollY; render(); window.scrollTo(0, y);
  },
  'add-kid'() { openKid(null); },
  'edit-kid'(el) { openKid(kidById(Number(el.dataset.id))); },
  swatch(el) {
    const form = el.closest('form');
    $$('.swatch', form).forEach((b) => b.setAttribute('aria-pressed', String(b === el)));
    $('#kid-color', form).value = el.dataset.v;
  },
  async 'delete-kid'(el) {
    const form = el.closest('form');
    const k = kidById(Number(form.dataset.id));
    if (!confirm(`Delete ${k.name} and all of ${k.name}’s entries? This can’t be undone.`)) return;
    try { await api('DELETE', `/api/kids/${k.id}`); closeSheet(); toast(`${k.name} deleted`); await reloadAll(); } catch (err) { showError(form, err.message); }
  },
  'add-tracker'() { openTracker(null); },
  'edit-tracker'(el) { openTracker(tracker(Number(el.dataset.id))); },
  async move(el) {
    const ids = S.trackers.map((t) => t.id);
    const i = ids.indexOf(Number(el.dataset.id));
    const j = i + Number(el.dataset.dir);
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    try { await api('PUT', '/api/trackers-order', { ids }); await refresh(); } catch (err) { toast(err.message); }
  },
  emoji(el) { $('#t-emoji').value = el.dataset.v; },
  'add-field'() {
    syncTrackerDraft();
    tdraft.fields.push({ id: null, label: '', type: 'choice', options: [] });
    renderTrackerSheet();
    const boxes = $$('#fboxes .fbox'); boxes[boxes.length - 1].scrollIntoView({ block: 'center' });
  },
  'rm-field'(el) {
    syncTrackerDraft();
    const f = tdraft.fields[Number(el.dataset.i)];
    if (f.id && !confirm(`Remove “${f.label}”? Values already saved in this field will no longer be shown.`)) return;
    tdraft.fields.splice(Number(el.dataset.i), 1);
    renderTrackerSheet();
  },
  async 'delete-tracker'(el) {
    const form = el.closest('form');
    if (!confirm(`Delete “${tdraft.name}” and all its entries? To keep the history, hide it instead.`)) return;
    try { await api('DELETE', `/api/trackers/${tdraft.id}`); closeSheet(); toast('Tracker deleted'); await reloadAll(); } catch (err) { showError(form, err.message); }
  },
  'add-med'() { openMedicine(null); },
  'edit-med'(el) { openMedicine(med(Number(el.dataset.id))); },
  async 'delete-med'(el) {
    const form = el.closest('form');
    if (!confirm('Delete this medicine?')) return;
    try { await api('DELETE', `/api/medicines/${form.dataset.id}`); closeSheet(); toast('Medicine deleted'); await reloadAll(); } catch (err) { showError(form, err.message); }
  },
  export(el, ev) {
    if (el.getAttribute('aria-disabled') === 'true') { ev.preventDefault(); return 'keep'; }
    el.href = exportUrl(el.dataset.kind);
    return 'keep';
  },
  'change-pin'() { openPinChange(); },
  async logout() {
    // Hide the record immediately. Only confirm logout after the response arrives.
    locked = true;
    ++viewRequest;
    ++opening;
    closeSheet();
    $('#app').innerHTML = '<div class="lock"><div class="lock-card" role="status">Locking…</div></div>';
    try {
      await api('POST', '/api/logout');
      renderLock();
    } catch {
      $('#app').innerHTML = `<div class="lock"><div class="lock-card">
        <h1>Lock unconfirmed</h1>
        <p role="alert">Your session may still be open. Reconnect to the NAS and try again.</p>
        <button class="btn primary" data-action="logout">Retry lock</button></div></div>`;
    }
  },
};

document.addEventListener('click', async (ev) => {
  const el = ev.target.closest('[data-action]');
  if (!el) return;
  const fn = actions[el.dataset.action];
  if (!fn) return;
  if (el.dataset.action !== 'export') ev.preventDefault();
  try { await fn(el, ev); } catch (err) { if (err.message !== 'Not logged in') toast(err.message); }
});

document.addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const form = ev.target;
  showError(form, '');
  try {
    if (form.id === 'entry-form') await submitEntry(form);
    else if (form.id === 'kid-form') await submitKid(form);
    else if (form.id === 'tracker-form') await submitTracker(form);
    else if (form.id === 'med-form') await submitMedicine(form);
    else if (form.id === 'login-form') {
      try {
        await api('POST', '/api/login', { pin: $('#pin').value });
        locked = false;
        await reloadAll();
      } catch (err) { showError(form, err.message); $('#pin').value = ''; }
    } else if (form.id === 'setup-form') {
      const a = $('#pin1').value, b = $('#pin2').value;
      if (!/^\d{4,12}$/.test(a)) { showError(form, 'Use 4 to 12 digits.'); return; }
      if (a !== b) { showError(form, 'The two PINs don’t match.'); return; }
      await api('POST', '/api/setup', { pin: a });
      locked = false;
      await reloadAll();
    } else if (form.id === 'pin-form') {
      const n = $('#p-new').value;
      if (n !== $('#p-rep').value) { showError(form, 'The new PINs don’t match.'); return; }
      await api('POST', '/api/pin', { old: $('#p-old').value, new: n });
      closeSheet(); toast('PIN changed');
    }
  } catch (err) { if (err.message !== 'Not logged in') showError(form, err.message); }
});

document.addEventListener('input', (ev) => {
  const el = ev.target;
  if (draft && (el.id === 'f-when' || el.id === 'time-fold')) {
    if (el.id === 'f-when') updateTimeChoice();
    if (draft.history) updateMedNotice();
  }
  if (tdraft && el.dataset.fi !== undefined) {
    const f = tdraft.fields[Number(el.dataset.fi)];
    const prop = el.dataset.prop;
    if (prop === 'decimals') f.decimals = Number(el.value);
    else if (prop === 'type') {
      syncTrackerDraft();
      f.type = el.value;
      if (f.type === 'number' && f.decimals === undefined) f.decimals = 1;
      if (f.type === 'choice' && !f.options) f.options = [];
      renderTrackerSheet();
    } else f[prop] = el.value;
  }
});
document.addEventListener('change', (ev) => {
  const el = ev.target;
  if (el.id === 'amount-unknown') {
    if (el.checked) $('#f-dose').value = '';
    updateMedNotice();
  }
  if (el.id === 'exp-kid') {
    S.exp.kid = el.value;
    const pdf = $('[data-kind="pdf"]');
    if (pdf) pdf.setAttribute('aria-disabled', String(el.value === ''));
  }
  if (tdraft && el.tagName === 'SELECT' && el.dataset.fi !== undefined && el.dataset.prop === 'type') {
    // handled in input listener; some browsers only fire change for selects
    const f = tdraft.fields[Number(el.dataset.fi)];
    if (f.type !== el.value) { syncTrackerDraft(); f.type = el.value; if (f.type === 'number' && f.decimals === undefined) f.decimals = 1; if (f.type === 'choice' && !f.options) f.options = []; renderTrackerSheet(); }
  }
});
document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && sheetOpen()) closeSheet(); });

// Fetch actual changes from the other phone while Today is open.
setInterval(() => {
  if (!document.hidden && !locked && !loading && !sheetOpen() && S.view === 'today' && S.kids.length) refresh();
}, 30000);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && !locked && !sheetOpen() && S.view !== 'settings') refresh();
});

start();
