'use strict';
/* Hardware pages: Overview (board, game panel, channel modules, pre-flight, storage, quick actions),
   CPU, GPU, RAM, drives and Power. */

let BOARD = null, BOARD_GPU = null, BOARD_NVME = null, POWERD = null;
const TAPES = {}, TOWERS = {};
let MEMMAP = null, DIE = null;

// ================================================================== overview
const MODS = [
  ['cpu', 'CPU', 'cpu', '%'], ['gpu', 'GPU', 'gpu', '%'], ['mem', 'Memory', 'ram', '%'], ['ssd', 'Storage', 'nvme', '% active'],
  ['pwr', 'Power', 'power', 'W'], ['net', 'Network', 'net', 'ms'],
];
function initOverview() {
  $('mods').innerHTML = MODS.map(([k, l, go, u]) => `<div class="mod" data-go="${go}" id="mod-${k}">
    <div class="mod-h"><span class="lbl">${l}</span><span class="st" id="mod-${k}-st"></span></div>
    <div class="rd-l"><span id="mod-${k}-v">--</span><span class="unit" id="mod-${k}-u">${u}</span></div>
    ${segHtml('', k === 'mem' ? 85 : k === 'cpu' ? 92 : k === 'gpu' || k === 'pwr' ? 101 : 80, k === 'mem' ? 95 : k === 'gpu' || k === 'pwr' ? 101 : 97, 24).replace('class="seg ', `id="mod-${k}-seg" class="seg `)}
    <div class="s1" id="mod-${k}-s1">&nbsp;</div><div class="s2" id="mod-${k}-s2">&nbsp;</div><canvas class="spk" id="mod-${k}-spk"></canvas></div>`).join('');
  BOARD = new Board($('boardCanvas'), 'boardTip', LAYOUT_MAIN, 'overview');
  TAPES.fps = anim('overview', new Tape($('fpsTape'), {
    span: 140, minor: 10, major: 20, min: 0, unit: 'FPS', idle: 0,
    bugs: () => { const hz = primaryDisplay().hz; return hz ? [{ v: hz, label: hz + ' Hz' }] : []; },
    bands: () => [[0, 30, COL.red], [30, 60, COL.amb]],
    caution: v => v < 30 ? 'red' : v < 60 ? 'amb' : '',
  }));
  $('ovCells').innerHTML = [['low1', '1% low', 'fps'], ['low01', '0.1% low', 'fps'], ['p99', 'p99 frame', 'ms'], ['lat', 'Latency', 'ms'], ['gpub', 'GPU busy', '%'], ['cpub', 'CPU busy', '%']]
    .map(([k, l, u]) => `<div class="cell"><span class="lbl">${l}</span><span class="rd-s" id="oc-${k}">--</span><small class="unit">${u}</small></div>`).join('');
  $('qaLock').onclick = () => doLockToggle();
  $('qaClean').onclick = () => cleanRam('both', true);
}
function setMod(k, o) {
  const v = $('mod-' + k + '-v'); if (v._t !== o.v) { v.textContent = o.v; v._t = o.v; }
  if (v.className !== (o.cls || '')) v.className = o.cls || '';
  const u = $('mod-' + k + '-u'); if (o.unit != null && u.textContent !== o.unit) u.textContent = o.unit;
  const st = $('mod-' + k + '-st'); if (st._h !== (o.st || '')) { st.innerHTML = o.st || ''; st._h = o.st || ''; }
  const s1 = $('mod-' + k + '-s1'), s2 = $('mod-' + k + '-s2');
  if (s1._h !== o.s1) { s1.innerHTML = o.s1 || '&nbsp;'; s1._h = o.s1; }
  if (s2._h !== o.s2) { s2.innerHTML = o.s2 || '&nbsp;'; s2._h = o.s2; }
  if (o.frac !== undefined) segSet($('mod-' + k + '-seg'), o.frac);
  if (o.spark) drawSpark($('mod-' + k + '-spk'), o.spark, o.sparkMax);
}
function renderOverview() {
  const s = S.snap, se = S.sensors || {}, g = dgpu(), pw = se.power || {}, f = S.frames, st = f.stats || {}, live = S.target && f.status === 'running' && !f.stale;
  // ---- game panel
  TAPES.fps.set(live ? st.avg_fps : null);
  $('ovFps').textContent = live ? n0(st.avg_fps) : '--';
  $('ovFps').className = 'rd-xl' + (!live ? ' c-off' : st.avg_fps < 30 ? ' c-red' : st.avg_fps < 60 ? ' c-amb' : '');
  $('ovFpsSub').textContent = live ? `average · ${INFO.settings.frame_window_s || 10} s · ${f.meta.mode || f.meta.runtime || ''}` : S.target ? (f.status === 'error' ? 'capture error: see the Frames page' : f.stale ? 'no frames: minimised or loading?' : 'starting frame capture…') : 'no game selected';
  $('ovGameState').innerHTML = S.target ? `${esc(S.target.name)}${S.lock.locked ? ' · <span class="c-grn">LOCKED</span>' : ''}` : 'no game';
  $('gamePnl').classList.toggle('lit', !!S.lock.locked);
  const ft = st.avg_fps ? 1000 / st.avg_fps : null, lat = st.input_ms ?? st.disp_lat_ms;
  const cell = (k, v) => { const e = $('oc-' + k); if (e.textContent !== v) e.textContent = v; };
  cell('low1', live ? n0(st.low1_fps) : '--'); cell('low01', live ? n0(st.low01_fps) : '--'); cell('p99', live ? n1(st.p99_ms) : '--');
  cell('lat', live && lat != null ? n1(lat) : '--');
  cell('gpub', live && ft && (st.gpu_busy_ms ?? st.gpu_ms) != null ? n0(100 * (st.gpu_busy_ms ?? st.gpu_ms) / ft) : '--');
  cell('cpub', live && ft && st.cpu_busy_ms != null ? n0(100 * st.cpu_busy_ms / ft) : '--');
  renderLimiter($('ovLimiter'), true);
  // ---- channel modules
  const ct = se.cpu_temp, gt = se.gpu_temp, f0 = se.fans || {};
  setMod('cpu', { v: n0(s.cpu.total), frac: s.cpu.total / 100, st: ct != null ? `<span class="${ct >= 95 ? 'c-red' : ct >= 90 ? 'c-amb' : ''}">${ct}°C</span>` : '',
    s1: joinOk((avg(s.cpu.cores.map(c => c.mhz)) / 1000 || 0).toFixed(2) + ' GHz', watts(s.cpu.pkg_w)), s2: joinOk(`busiest thread ${n0(Math.max(...s.cpu.cores.map(c => c.load || 0)))}%`, f0.cpu != null ? 'fan ' + f0.cpu : ''),
    spark: [{ data: H.cpu, color: COL.ink }], sparkMax: 100 });
  setMod('gpu', gpuOn(g) ? { v: n0(g.util), unit: '%', frac: (g.util || 0) / 100, st: gt != null ? `<span class="${gt >= 87 ? 'c-amb' : ''}">${gt}°C</span>` : '',
    s1: g.nv ? `${n0(g.nv.gfx_clock)} MHz · ${watts(pw.gpu_w)}` : esc(shortGpu(g.name)), s2: `${g.kind === 'integrated' ? 'memory' : 'VRAM'} ${GB(gpuMem(g)[0])} / ${GB(gpuMem(g)[1])} GB`, spark: [{ data: H.gpu, color: COL.ink }], sparkMax: 100 }
    : { v: 'off', unit: '', frac: 0, st: g.name ? 'asleep' : '', s1: g.name ? 'graphics card powered down' : 'no graphics card found', s2: igpu() ? `built-in GPU ${n0(igpu().util)}% · ${GB(igpu().sh_used)} GB` : '', spark: [{ data: H.gpu, color: COL.ink }], sparkMax: 100 });
  setMod('mem', { v: n0(s.mem.load), frac: s.mem.load / 100, st: `${GB(s.mem.total)} GB`, cls: s.mem.load >= 95 ? 'c-red' : s.mem.load >= 88 ? 'c-amb' : '',
    s1: `${GB(s.mem.in_use ?? s.mem.used)} GB in use`, s2: `${GB(s.mem.avail)} GB available · cache ${GB(s.mem.standby_all)}`, spark: [{ data: H.mem, color: COL.ink }], sparkMax: 100 });
  const rd = s.disks.reduce((a, d) => a + d.read_mbps, 0), wr = s.disks.reduce((a, d) => a + d.write_mbps, 0), busy = Math.max(0, ...s.disks.map(d => d.busy || 0));
  const dts = Object.values(se.disk_temps || {}).filter(x => x != null);
  setMod('ssd', { v: n0(busy), frac: busy / 100, st: dts.length ? dts.map(t => t + '°').join(' ') : '',
    s1: `<span class="c-ink">R ${rate(rd)}</span> · <span class="c-cya">W ${rate(wr)}</span>`, s2: `${n0(s.disks.reduce((a, d) => a + d.read_iops + d.write_iops, 0))} IOPS · ${s.disks.length} drive${s.disks.length === 1 ? '' : 's'}`,
    spark: [{ data: H.dr, color: COL.ink }, { data: H.dw, color: COL.cya }] });
  const tot = sumW(pw), b = se.battery || {};
  setMod('pwr', { v: n0(tot), frac: (tot || 0) / powerScale(), st: b.present ? (b.ac ? 'AC' : `<span class="c-amb">BATT ${b.percent ?? '--'}%</span>`) : '',
    s1: `CPU ${watts(pw.cpu_w)} · GPU ${watts(pw.gpu_w)}`, s2: pw.total_st === 'measured' ? `laptop total ${watts(pw.total_w)}` : b.present && b.ac ? `on charger · ${b.percent ?? '--'}%` : tot == null ? 'not reported by this PC' : '',
    spark: [{ data: H.pw, color: COL.ink }] });
  const p = NETMINI && NETMINI.ping;
  setMod('net', p && p.n ? { v: p.now == null ? 'lost' : String(p.now), unit: p.now == null ? '' : 'ms', frac: p.now == null ? 1 : clamp(p.now / 120, 0, 1), cls: p.now == null || p.now > 80 ? 'c-amb' : '',
    st: `jit ${p.jitter ?? '--'}`, s1: `<span class="c-ink">▼ ${rate(s.net.rx_mbps)}</span> · <span class="c-cya">▲ ${rate(s.net.tx_mbps)}</span>`,
    s2: `loss ${p.loss ?? '--'}% · router ${(NETMINI.router_ping || {}).avg ?? '--'} ms`, spark: [{ data: H.rx, color: COL.ink }, { data: H.tx, color: COL.cya }] }
    : { v: '--', unit: 'ms', frac: 0, st: '', s1: `▼ ${rate(s.net.rx_mbps)} · ▲ ${rate(s.net.tx_mbps)}`, s2: 'measuring ping…', spark: [{ data: H.rx, color: COL.ink }, { data: H.tx, color: COL.cya }] });
  // ---- storage activity
  const ov = $('ovDisks');
  if (ov.children.length !== s.disks.length)
    ov.innerHTML = s.disks.map(d => `<div class="ovd"><div class="ovd-h"><b>${esc(d.model)}</b><span class="tag">${esc(diskLetters(d))}</span></div>
      <div class="ovd-rw"><span class="r" id="ovr${d.num}"></span><span class="w" id="ovw${d.num}"></span><span id="ovx${d.num}"></span></div>
      <canvas class="spark" id="ovsp${d.num}"></canvas></div>`).join('');
  s.disks.forEach(d => {
    $('ovr' + d.num).textContent = 'R ' + rate(d.read_mbps); $('ovw' + d.num).textContent = 'W ' + rate(d.write_mbps);
    $('ovx' + d.num).textContent = `${n0(d.read_iops + d.write_iops)} IOPS · ${n0(d.busy)}%`;
    const h = H.disk[d.num] || { r: [], w: [] }; drawSpark($('ovsp' + d.num), [{ data: h.r, color: COL.ink }, { data: h.w, color: COL.cya }]);
  });
  // ---- quick actions
  $('qaLockLbl').textContent = S.lock.locked ? 'Release lock' : 'Lock game';
  $('qaLockSub').textContent = S.lock.locked ? `${S.lock.game.name} · ${hms(Date.now() / 1000 - S.lock.started)}` : S.target ? S.target.name : 'pick a game first';
  $('qaAppSub').textContent = S.applock && S.applock.active ? `on · ${S.applock.blocked} blocked` : ((S.applock_cfg || {}).enabled ? 'armed: starts with lock' : 'off');
  const rec = S.rec || {};
  $('qaRecSub').innerHTML = rec.active ? `<span class="c-red">● REC</span> ${hms(rec.seconds)}` : (INFO.settings.record === false ? 'recording off' : 'standby: arms with a game');
}

// ---- limiter (overview + frames page)
const LIM_TXT = { gpu: 'GPU-bound', cpu: 'CPU-bound', cap: 'Frame-capped', vsync: 'VSync-capped', mixed: 'Not saturated', idle: 'No frames' };
function renderLimiter(el, compact) {
  const ins = S.insight || {}, live = S.target && S.frames.status === 'running' && !S.frames.stale;
  const code = live ? ins.code : 'idle';
  const cr = ins.cpu_ratio, gr = ins.gpu_ratio;
  // pointer: CPU side (left) to GPU side (right) by which busy share is larger
  let pos = 50;
  if (live && cr != null && gr != null) pos = clamp(50 + (gr - cr) * 60, 4, 96); else if (live && gr != null) pos = clamp(gr * 100, 4, 96);
  const col = code === 'gpu' || code === 'cpu' ? 'var(--ink)' : code === 'cap' || code === 'vsync' ? 'var(--cya)' : 'var(--ink3)';
  const flags = (ins.flags || []).map(f => `<div class="lim-flag ${f.lvl}">${esc(f.text)}</div>`).join('');
  const html = `<div class="lim-h">${compact ? '<span class="lbl">Limiter</span>' : '<span class="lbl">Verdict</span>'}<span class="badge e" title="estimated: an inference from measured busy times">E</span><span class="lim-v" style="margin-left:auto;color:${col}">${esc(live ? (ins.label || LIM_TXT[code] || '--') : 'Standby')}</span></div>
    <div class="lim-bar"><div class="track"></div>${[0, 25, 50, 75, 100].map(t => `<div class="tick" style="left:${t}%"></div>`).join('')}
      ${live ? `<div class="ptr" data-g="lim" data-css="left" data-to="${(pos / 100).toFixed(4)}" style="left:${pos}%;border-top-color:${col}"></div>` : ''}<span class="lab" style="left:0">CPU</span><span class="lab" style="right:0">GPU</span></div>
    ${live ? `<div class="lim-why">${(ins.reasons || []).slice(0, compact ? 2 : 3).map(esc).join('<br>')}${ins.rule ? `<br><span class="c-dim">Rule: ${esc(ins.rule)} · confidence ${esc(ins.conf)}</span>` : ''}</div>`
      : `<div class="lim-why">${S.target ? 'Waiting for frames from PresentMon.' : 'Select a game: the limiter compares CPU and GPU busy time against each frame.'}</div>`}
    ${flags}`;
  if (el._h !== html) { el.innerHTML = html; el._h = html; glide(el); }
}

// ---- pre-flight (overview + lock page)
function pfItem(i, full) {
  const fix = i.fix ? (i.fix.kind === 'open' ? `<button class="btn sm" data-open="${esc(i.fix.key)}">${esc(i.fix.label)}</button>` : `<button class="btn sm" data-go="${esc(i.fix.tab)}">${esc(i.fix.label)}</button>`) : '';
  return `<div class="pf-i ${i.state}" title="${esc(i.detail)}"><span class="lt"></span><span class="pf-t">${esc(i.title)}</span><span class="pf-v">${esc(i.value)}</span>
    ${full ? `<span class="pf-d">${esc(i.detail)} ${fix}</span>` : ''}</div>`;
}
function pfSum(el) {
  const c = PRE.counts || {}, v = PRE.verdict;
  el.innerHTML = `<span class="v ${v === 'go' ? 'c-grn' : v === 'nogo' ? 'c-red' : 'c-amb'}">${v === 'go' ? 'Ready' : v === 'nogo' ? 'Not ready' : 'Check'}</span><span class="hd">${c.go || 0} good · ${c.caution || 0} to check${c.nogo ? ' · ' + c.nogo + ' bad' : ''}</span>`;
}
function renderPreflight() {
  if (!PRE || !PRE.items) return;
  const order = { nogo: 0, caution: 1, unknown: 2, go: 3, info: 4 };
  const sorted = [...PRE.items].sort((a, b) => order[a.state] - order[b.state]);
  const ov = sorted.filter(i => i.state !== 'info').slice(0, 9);
  const h1 = ov.map(i => pfItem(i, false)).join('');
  if ($('ovPre')._h !== h1) { $('ovPre').innerHTML = h1; $('ovPre')._h = h1; }
  const h2 = sorted.map(i => pfItem(i, true)).join('');
  if ($('pfList')._h !== h2) { $('pfList').innerHTML = h2; $('pfList')._h = h2; }
  pfSum($('ovPreSum')); pfSum($('pfSum'));
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-open]'); if (!b) return;
  const r = await api('/api/open', { key: b.dataset.open });
  toast(r.ok ? 'Opened in Windows Settings' : (r.error || 'Could not open'));
});

// ================================================================== small shared loaders
async function cleanRam(action, fromOverview) {
  if (!INFO.admin) { toast('RAM cleaning needs administrator rights: quit Game Lock, start it again and accept the Windows prompt'); return; }
  toast('Cleaning RAM…');
  const r = await api('/api/ram/clean', { action });
  const lines = (r.results || []).map(x => x.ok ? (x.action === 'trim'
    ? `Trimmed ${x.processes} background processes: available ${GB(x.avail_before)} → <b>${GB(x.avail_after)} GB</b>`
    : `Standby emptied: free memory ${GB(x.free_before)} → <b>${GB(x.free_after)} GB</b>`) : `Failed: ${esc(x.error)}`);
  const freed = (r.results || []).filter(x => x.ok && x.action === 'trim').map(x => x.avail_after - x.avail_before)[0];
  const freeGain = (r.results || []).filter(x => x.ok && x.action === 'purge').map(x => x.free_after - x.free_before)[0];
  $('cleanResult').innerHTML = `${freed != null ? `<div class="big">${freed >= 0 ? '+' : ''}${(freed / 1048576).toFixed(0)} MB</div><div class="lbl">more available</div>` : freeGain != null ? `<div class="big">+${(freeGain / 1048576).toFixed(0)} MB</div><div class="lbl">freed from standby</div>` : ''}
    <div style="margin-top:8px">${lines.join('<br>')}</div><div class="hint">Measured just now. It fades as apps touch their memory again.</div>`;
  toast(r.ok ? `RAM cleaned${freed != null ? ': +' + (freed / 1048576).toFixed(0) + ' MB available' : ''}` : 'RAM clean failed');
  if (fromOverview) $('qaCleanSub').textContent = freed != null ? `+${(freed / 1048576).toFixed(0)} MB just now` : 'done';
}

// ================================================================== CPU page
function initPages() {
  TAPES.cpu = anim('cpu', new Tape($('cpuTape'), { span: 50, minor: 2, major: 10, min: 20, max: 110, unit: '°C', idle: 40,
    bugs: () => [{ v: 100, label: 'limit 100' }], bands: () => [[90, 98, COL.amb], [98, 120, COL.red]], caution: v => v >= 98 ? 'red' : v >= 90 ? 'amb' : '' }));
  DIE = new Die($('cpuDie'), 'cpu');
  TOWERS.cpu = new Tower($('cpuTower'), v => n1(v) + '%', 'cpu');
  TOWERS.gpu = new Tower($('gpuTower'), v => GPU_K === 'vram' ? GB(v) + ' GB' : n1(v) + '%', 'gpu');
  TOWERS.ram = new Tower($('ramTower'), v => (v / 1073741824).toFixed(2) + ' GB', 'ram');
  TOWERS.io = new Tower($('ioTower'), v => rate(v), 'nvme');
  BOARD_GPU = new Board($('gpuFlow'), 'gpuTip', LAYOUT_GPU, 'gpu');
  BOARD_NVME = new Board($('nvmeFlow'), 'nvmeTip', LAYOUT_NVME, 'nvme');
  POWERD = new PowerDiagram($('powerCanvas'), 'powerTip');
  MEMMAP = new MemMap($('ramMap'), 'ram');
  $('gpuSeg').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; GPU_K = b.dataset.k; $('gpuSeg').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); onProcs(); });
  document.querySelectorAll('[data-clean]').forEach(b => b.onclick = () => cleanRam(b.dataset.clean));
  $('hoursDay').value = INFO.settings.hours_per_day || 8;
  $('hoursDay').onchange = e => api('/api/settings/hours', { hours: +e.target.value }).then(loadNvme);
  initAppLock();
}
let GPU_K = 'gpu';
function onProcs() {
  const C = PROCS.competitors || [];
  const pick = (key, min) => C.filter(c => c[key] > min).sort((a, b) => b[key] - a[key]).map(c => ({ key: c.key, label: c.name, value: c[key], sub: c.count > 1 ? c.count + ' processes' : '' }));
  if (TOWERS.cpu) TOWERS.cpu.update(pick('cpu', 0.05));
  if (TOWERS.gpu) TOWERS.gpu.update(GPU_K === 'vram' ? pick('vram', 20 * 1048576) : pick('gpu', 0.05));
  if (TOWERS.ram) TOWERS.ram.update(pick('mem', 30 * 1048576));
  if (TOWERS.io) TOWERS.io.update(pick('io_mbps', 0.01));
  kick();
}
function kpis(el, items) {
  const h = items.map(([l, v, cls]) => `<div class="kpi"><span class="l">${l}</span><span class="v ${cls || ''}">${v}</span></div>`).join('');
  if (el._h !== h) { el.innerHTML = h; el._h = h; }
}
/* Die map: one cell per core, one level per thread. Levels glide; the numbers are the newest reading.
   The same drawing fits 4 cores or 24: small cells drop the clock first, then the percentages. */
class Die {
  constructor(canvas, tab) { this.c = canvas; this.cur = []; this.key = ''; anim(tab, this); }
  draw(dt) {
    const W0 = this.c.clientWidth, H0 = this.c.clientHeight, cells = dieLayout(0, 0, W0, H0, INFO.cores.length > 24 ? 7 : 10), loads = dieLoads(cells);
    const moving = easeArr(this.cur, loads, dt), key = frameN + '|' + RESIZE_N;
    if (!moving && !this.was && this.key === key && !this.c._resized) return 0;
    this.key = key; this.was = moving; this.c._resized = false;
    const [ctx, W, Hh] = sizeCanvas(this.c), cur = this.cur, mhz = {};
    for (const c of S.snap.cpu.cores) mhz[c.i] = c.mhz;
    ctx.clearRect(0, 0, W, Hh);
    const label = (t, x, y, col, px, al, w) => { ctx.fillStyle = col; ctx.font = FONT(w || 600, px, true); tnum(ctx, t, x, y, al || 'left'); };
    let k = 0;
    for (const c of cells) {
      const n = c.threads.length, tw = (c.w - 2 * (n - 1)) / n, head = c.h >= 44 && c.w >= 26 ? 22 : 0, y = c.y + head, ch = c.h - head, mid = y + ch / 2, ig = c.kind === 'ig';
      if (head) {
        const clk = ig ? 0 : Math.max(0, ...c.threads.map(t => mhz[t] || 0));
        label(ig && c.w >= 110 ? 'Integrated GPU' : c.name, c.x + 1, c.y + 14, COL.ink2, 13);
        if (clk && c.w >= 92) label((clk / 1000).toFixed(2) + ' GHz', c.x + c.w, c.y + 14, COL.ink3, 12.5, 'right', 500);
      }
      const px = tw >= 44 && ch >= 30 ? 17 : 12, text = tw >= 32 && ch >= 18;
      c.threads.forEach((t, j) => {
        const x = c.x + j * (tw + 2), v = loads[k];
        levelCell(ctx, x, y, tw, ch, cur[k], ig ? COL.cya : null, text ? mid - 10 : null, mid + 9, px * 1.4);
        if (text) label(v != null ? Math.round(v) + '%' : '--', x + tw / 2, mid + px * 0.35, COL.ink, px, 'center', 500);
        k++;
      });
    }
    return moving ? 2 : 0;
  }
}
function renderCpu() {
  const s = S.snap, cpu = s.cpu, se = S.sensors || {}, ct = se.cpu_temp;
  $('cpuName').textContent = (INFO.cpu || 'CPU').replace(/\((R|TM)\)|\d+(st|nd|rd|th) Gen /g, '').replace(/ CPU @.*$/, '').replace(/\s+/g, ' ').trim();
  $('cpuSub').textContent = coreText() + ' · per-thread load and clocks';
  const mhz = cpu.cores.map(c => c.mhz || 0), noT = !H.cpuT.some(v => v != null), noW = !H.cpuW.some(v => v != null);   // sensors this PC does not have are left out
  if ($('cpuTape').hidden !== noT) { $('cpuTape').hidden = noT; $('cpuTape').parentElement.style.gridTemplateColumns = noT ? 'minmax(0,1fr)' : '78px minmax(0,1fr)'; }
  kpis($('cpuKpis'), [['Load', n0(cpu.total) + '<small>%</small>'], ...(noT ? [] : [['Temp', (ct ?? '--') + '<small>°C</small>', ct >= 95 ? 'c-red' : ct >= 90 ? 'c-amb' : '']]), ...(noW ? [] : [['Package', watts(cpu.pkg_w)]]),
    ['Avg clock', (avg(mhz) / 1000 || 0).toFixed(2) + '<small>GHz</small>'], ['Max clock', (Math.max(...mhz) / 1000).toFixed(2) + '<small>GHz</small>'], ...(se.fans && se.fans.cpu != null ? [['Fan', se.fans.cpu + '<small>rpm</small>']] : [])]);
  TAPES.cpu.set(ct);
  const hot = H.cpuT.filter(v => v != null && v >= 90).length, n = H.cpuT.filter(v => v != null).length;
  $('cpuThermState').innerHTML = ct == null ? 'not reported' : ct >= 95 ? '<span class="c-red">at the limit</span>' : ct >= 90 ? '<span class="c-amb">hot</span>' : 'normal';
  const th = ct == null ? `<div class="kv lead" style="margin-top:0"><span>Package power</span><b>${cpu.pkg_w == null ? 'not reported' : watts(cpu.pkg_w)}</b></div>
    <p class="hint">This PC does not give Windows its CPU temperature or fan speed. Game Lock reads them on ASUS laptops and Lenovo gaming laptops, and needs administrator rights on Lenovo. Other tools use a low-level driver for this; Game Lock does not, because anti-cheats can object to such drivers.</p>` : `<div class="kv lead"><span>Package temperature</span><b>${ct ?? '--'} °C</b><span>Typical limit (Tjmax)</span><b class="c-mag">100 °C</b>
    <span>Caution / warning</span><b>90 / 98 °C</b><span>Time ≥ 90 °C (shown window)</span><b>${n ? Math.round(100 * hot / n) : 0}%</b>
    <span>CPU fan</span><b>${se.fans && se.fans.cpu != null ? se.fans.cpu + ' rpm' : '--'}</b><span>GPU fan</span><b>${se.fans && se.fans.gpu != null ? se.fans.gpu + ' rpm' : '--'}</b>
    <span>Package power</span><b>${watts(cpu.pkg_w)}</b></div>
    <p class="foot">One sensor for the whole package (from the laptop's firmware, read-only). Many CPUs slow down at 95 to 105 °C. Windows does not report heat per core, so the map on the left shows load.</p>`;
  if ($('cpuTherm')._h !== th) { $('cpuTherm').innerHTML = th; $('cpuTherm')._h = th; }
  const gh = (TUNE && TUNE.ghelper) || {};
  drawLanes($('cpuLanes'), [
    { label: 'Load', data: H.cpu, max: 100, unit: '%', fmt: v => n0(v), warn: 95 },
    ...(noT ? [] : [{ label: 'Temperature', data: H.cpuT, min: 30, max: 105, unit: '°C', warn: 90, crit: 98, limit: 100, limitLabel: 'typical limit 100 °C' }]),
    ...(noW ? [] : [{ label: 'Package power', data: H.cpuW, max: Math.max(60, (gh.cpu_limit_fast_w || 0) * 1.1, ...H.cpuW.filter(v => v != null).map(v => v * 1.2)), unit: 'W', fmt: v => n1(v),
      limit: gh.cpu_limit_slow_w || null, limitLabel: gh.cpu_limit_slow_w ? `sustained ${gh.cpu_limit_slow_w} W` : '' }]),
    { label: 'Average clock', data: H.cpuMhz.map(v => v == null ? null : v / 1000), max: Math.max(5, ...H.cpuMhz.map(v => (v || 0) / 1000 * 1.05)), unit: 'GHz', fmt: v => n2(v) },
  ], INFO.settings.interval_ms);
}
let TUNE = null;
async function loadTuning() { try { TUNE = await api('/api/tuning'); renderTuning(); renderGpuOc(); } catch (e) {} }
function renderTuning() {
  if (!TUNE) return;
  const v = TUNE.cpu.values, gh = TUNE.ghelper || {};
  const row = (k, label) => v[k] ? `<div class="tune-row"><span>${label}</span><input type="range" min="0" max="100" value="${v[k].v}" data-tune="${k}"><output>${v[k].v}</output></div>` : '';
  $('tuneState').textContent = TUNE.cpu.has_original ? 'changed by Game Lock · original saved' : 'not changed by Game Lock';
  $('cpuTune').innerHTML = `<div class="grid g2" style="margin:0"><div>
    ${TUNE.notes.map(n => `<div class="tipc"><span class="no">!</span><span class="t">Note</span><span class="d">${esc(n)}</span></div>`).join('')}
    <div class="row"><button class="btn" data-preset="performance">Max performance</button><button class="btn" data-preset="balanced">Balanced</button><button class="btn" data-preset="cool" title="Keeps the boost clock; only biases the cores towards efficiency">Cool &amp; quiet</button></div>
    ${row('max_state', 'Max processor state %')}${row('min_state', 'Min processor state %')}${row('epp', (INFO.cores.some(c => c.cls === 'E') ? 'P-core' : 'Core') + ' bias (0 = speed, 100 = efficiency)')}${INFO.cores.some(c => c.cls === 'E') ? row('epp_e', 'E-core bias (0 = speed, 100 = efficiency)') : ''}
    <div class="row"><button class="btn primary" id="tuneApply">Apply</button><button class="btn ghost" id="tuneRestore" ${TUNE.cpu.has_original ? '' : 'disabled'}>Restore originals</button></div>
    <p class="foot">Keep max state at 100%: below that, many CPUs switch their boost clock off. A vendor tool such as Armoury Crate or G-Helper may put its own settings back when you change its mode.</p></div>
    <div><div class="kv lead" style="margin-top:0"><span>Boost mode</span><b>${esc((v.boost || {}).name || '--')}</b>
    ${gh.found ? `<span>G-Helper mode</span><b>${esc(gh.mode_name)}</b><span>CPU power limit (sustained / boost)</span><b>${gh.cpu_limit_slow_w ?? '--'} / ${gh.cpu_limit_fast_w ?? '--'} W</b>
      <span>Applied automatically</span><b>${gh.auto_apply_power ? 'yes' : 'no'}</b>` : ''}</div>
    <p class="foot">These are the Windows power settings for the processor, nothing deeper. Game Lock does not overclock, undervolt or change power limits: that takes a low-level CPU driver, and anti-cheats can object to those. On most laptops the power limit is set by the maker's own tool.</p></div></div>`;
  $('cpuTune').querySelectorAll('[data-tune]').forEach(r => r.oninput = () => r.nextElementSibling.textContent = r.value);
  $('cpuTune').querySelectorAll('[data-preset]').forEach(b => b.onclick = async () => { const r = await api('/api/tuning/cpu', { preset: b.dataset.preset }); toast(r.ok ? 'Applied: ' + b.textContent : r.error); loadTuning(); });
  $('tuneApply').onclick = async () => { const vals = {}; $('cpuTune').querySelectorAll('[data-tune]').forEach(r => vals[r.dataset.tune] = +r.value);
    const r = await api('/api/tuning/cpu', { values: vals }); toast(r.ok ? 'Processor settings applied' : r.error); loadTuning(); };
  $('tuneRestore').onclick = async () => { const r = await api('/api/tuning/restore', {}); toast(r.ok ? 'Original settings restored' : r.error); loadTuning(); };
}

// ================================================================== GPU page
const ENGN = { '3D': '3D', Copy: 'Copy', VideoDecode: 'Video decode', VideoEncode: 'Video encode', Compute: 'Compute' };
function renderGpu() {
  const g = dgpu(), nv = g.nv || {}, se = S.sensors || {}, lim = se.gpu_limits || {}, pw = se.power || {}, on = gpuOn(g), nvOn = !!g.nv, [vu, vt] = gpuMem(g);
  $('gpuName').textContent = shortGpu(g.name || INFO.nv_name || 'GPU');
  $('gpuSub').textContent = nvOn ? `${g.name} · NVML + PDH` : on ? `${g.name} · Windows counters` : g.name ? 'NVIDIA GPU · asleep' : 'no graphics card found';
  kpis($('gpuKpis'), [['Load', on ? n0(g.util) + '<small>%</small>' : 'off'], ...(on && !nvOn ? [] : [['Temp', (se.gpu_temp ?? '--') + '<small>°C</small>'], ['Power', watts(pw.gpu_w)], ['Core', n0(nv.gfx_clock) + '<small>MHz</small>']]),
    [g.kind === 'integrated' ? 'Memory' : 'VRAM', GB(vu) + '<small>GB</small>'], ...(se.fans && se.fans.gpu != null ? [['Fan', se.fans.gpu + '<small>rpm</small>']] : [])]);
  const ig = igpu();
  const sl = on || !g.name ? '' : `<div class="pnl" style="margin-bottom:12px"><div class="bd" style="display:flex;gap:16px;align-items:center"><span class="tag">asleep</span>
    <span class="hint" style="margin:0">Many laptops power the NVIDIA GPU down when nothing needs it, so there is nothing to read (clocks, watts, temperature). It wakes when a game starts.${ig ? ` The built-in ${esc(ig.name)} is at ${n0(ig.util)}%.` : ''}</span></div></div>`;
  if ($('gpuSleep')._h !== sl) { $('gpuSleep').innerHTML = sl; $('gpuSleep')._h = sl; }
  const lw = lim.enforced_limit_w || lim.limit_max_w;
  const thr = lim.throttle || [];
  const ph = on && !nvOn ? `<p class="hint" style="margin-top:0">Load, memory and engines of this GPU are read from Windows. Clocks, watts and temperature come from the NVIDIA driver only, so they stay empty here.</p>` : `<div class="pnum">${watts(pw.gpu_w)}<small>of ${watts(lw)} limit</small></div>
    ${bandHtml(0, (lw || 150) * 1.1, [[0, lw || 150, 'rgba(236,235,230,.22)'], [(lw || 150) * 0.97, (lw || 150) * 1.1, COL.mag]], pw.gpu_w ?? null, 'w')}
    <div class="kv lead"><span>Enforced limit (incl. Dynamic Boost)</span><b>${watts(lim.enforced_limit_w)}</b><span>Default limit</span><b>${watts(lim.default_limit_w)}</b>
    <span>Allowed range</span><b>${watts(lim.limit_min_w)} – ${watts(lim.limit_max_w)}</b></div>`;
  if ($('gpuPower')._h !== ph) { $('gpuPower').innerHTML = ph; $('gpuPower')._h = ph; glide($('gpuPower')); }
  const ch = on && !nvOn ? '' : `<div class="rows" style="margin-top:14px">
    <div class="meter-row"><span>Core clock</span>${segHtml('', 101, 101, 26).replace('class="seg', 'id="gcSeg" class="seg')}<span class="n">${n0(nv.gfx_clock)} MHz</span></div>
    <div class="meter-row"><span>Memory clock</span>${segHtml('', 101, 101, 26).replace('class="seg', 'id="gmSeg" class="seg')}<span class="n">${n0(nv.mem_clock)} MHz</span></div></div>
    <div class="kv lead"><span>Max core / memory</span><b>${n0(lim.max_gfx_clock)} / ${n0(lim.max_mem_clock)} MHz</b><span>Temperature (slows at)</span><b>${se.gpu_temp ?? '--'} °C (${lim.slowdown_temp ?? '--'} °C)</b>
    <span>PCIe link</span><b>Gen ${nv.pcie_gen ?? '?'} x${nv.pcie_width ?? '?'}</b></div>
    <div class="row">${on ? (thr.length ? thr.map(t => `<span class="tag ${t === 'idle' ? '' : /thermal|slowdown/.test(t) ? 'bad' : 'caution'}">${esc(t)}</span>`).join('') : '<span class="tag good">not limited</span>') : '<span class="tag">no readings while asleep</span>'}</div>
    <p class="foot">Tags = what holds the clock back right now (NVML clock event reasons).</p>`;
  if ($('gpuClocks')._h !== ch) { $('gpuClocks').innerHTML = ch; $('gpuClocks')._h = ch; }
  segSet($('gcSeg'), lim.max_gfx_clock ? (nv.gfx_clock || 0) / lim.max_gfx_clock : 0, 'gc'); segSet($('gmSeg'), lim.max_mem_clock ? (nv.mem_clock || 0) / lim.max_mem_clock : 0, 'gm');
  const eng = Object.entries(g.engines || {}).filter(([k, v]) => k && (v > 0 || ['3D', 'Copy', 'VideoDecode', 'VideoEncode'].includes(k))).sort((a, b) => b[1] - a[1]).slice(0, 6);
  const eh = `<div class="rows">${eng.map(([k]) => `<div class="meter-row"><span>${esc(ENGN[k] || k)}</span>${segHtml('', 101, 101, 26).replace('class="seg', `data-eng="${esc(k)}" class="seg`)}<span class="n" data-engv="${esc(k)}">--</span></div>`).join('') || '<div class="empty">No engine data.</div>'}</div>
    <div class="kv lead"><span>Dedicated VRAM</span><b>${GB(g.ded_used)} / ${GB(g.ded_total)} GB</b><span>Shared (system RAM)</span><b>${GB(g.sh_used)} GB</b>${nvOn ? `<span>Memory controller busy</span><b>${n0(nv.mem_busy)}%</b>` : ''}</div>`;
  const ekey = eng.map(e => e[0]).join(',') + GB(g.ded_used) + GB(g.sh_used) + n0(nv.mem_busy) + nvOn;
  if ($('gpuEngines')._k !== ekey) { $('gpuEngines').innerHTML = eh; $('gpuEngines')._k = ekey; }
  for (const [k, v] of eng) { segSet(document.querySelector(`[data-eng="${CSS.escape(k)}"]`), v / 100, 'eng' + k); const e = document.querySelector(`[data-engv="${CSS.escape(k)}"]`); if (e) e.textContent = n1(v) + '%'; }
  const vmax = vt ? vt / 1073741824 : 8;
  drawLanes($('gpuLanes'), on && !nvOn ? [
    { label: 'Load', data: H.gpu, max: 100, unit: '%' },
    { label: 'Memory in use', data: H.vram.map(v => v == null ? null : v / 1073741824), max: vmax, unit: 'GB', fmt: v => n1(v), warn: vmax * 0.95 },
  ] : [
    { label: 'Load', data: H.gpu, max: 100, unit: '%' },
    { label: 'Temperature', data: H.gpuT, min: 30, max: 100, unit: '°C', warn: 87, crit: (lim.slowdown_temp || 95) - 2, limit: lim.slowdown_temp || null, limitLabel: lim.slowdown_temp ? 'slows at ' + lim.slowdown_temp + ' °C' : '' },
    { label: 'Board power', data: H.gpuW, max: Math.max(40, (lw || 0) * 1.12), unit: 'W', limit: lw || null, limitLabel: lw ? 'limit ' + Math.round(lw) + ' W' : '' },
    { label: 'Core clock', data: H.gpuClk, max: Math.max(1000, (lim.max_gfx_clock || 0) * 1.05), unit: 'MHz', limit: lim.max_gfx_clock || null, limitLabel: lim.max_gfx_clock ? 'max ' + lim.max_gfx_clock : '' },
  ], INFO.settings.interval_ms);
  const igh = ig && ig !== g ? `<div class="pnl"><header><h3>${esc(ig.name)}</h3><span class="r"><span class="tag">integrated</span></span></header><div class="bd">
    <div class="meter-row"><span>Load</span>${segHtml('cy', 95, 99, 26).replace('class="seg', 'id="igSeg" class="seg')}<span class="n">${n1(ig.util)}%</span></div>
    <div class="kv lead"><span>Shared memory in use</span><b>${GB(ig.sh_used)} GB</b><span>Drives a display</span><b>${(INFO.displays || []).some(d => d.gpu === ig.name) ? 'yes' : 'no'}</b></div></div></div>` : '';
  if ($('igpuCard')._h !== igh) { $('igpuCard').innerHTML = igh; $('igpuCard')._h = igh; }
  if (ig && ig !== g) segSet($('igSeg'), (ig.util || 0) / 100, 'ig');
}
function renderGpuOc() {
  if (!TUNE) return;
  const gh = TUNE.ghelper || {};
  $('ocTag').textContent = gh.found ? 'G-Helper · read-only' : 'not touched';
  $('gpuOc').innerHTML = gh.found ? `<div class="kv lead" style="margin-top:0"><span>Core clock offset</span><b class="c-cya">${gh.gpu_core_offset != null ? '+' + gh.gpu_core_offset + ' MHz' : '--'}</b>
    <span>Memory clock offset</span><b class="c-cya">${gh.gpu_mem_offset != null ? '+' + gh.gpu_mem_offset + ' MHz' : '--'}</b><span>Dynamic Boost</span><b>${gh.gpu_dynamic_boost_w != null ? gh.gpu_dynamic_boost_w + ' W' : '--'}</b>
    <span>Clock limit</span><b>${gh.gpu_clock_limit ?? '--'} MHz</b><span>Temperature target</span><b>${gh.gpu_temp_target ?? '--'} °C</b><span>GPU mode</span><b>${esc(gh.gpu_mode || '--')}</b>
    <span>From G-Helper mode</span><b>${esc(gh.mode_name)}${gh.running ? '' : ' (not running)'}</b></div>
    <p class="foot">Your GPU overclock lives in G-Helper (Fans + Power → GPU). Two tools writing GPU clocks would fight, so Game Lock reads it and shows the effect live. After changing it, run the A/B benchmark and watch for crashes or artefacts.</p>`
    : '<p class="hint">Game Lock does not overclock. If you use MSI Afterburner or your PC maker\'s tool, the result shows up live in the clocks on this page (NVIDIA only). If G-Helper is installed on an ASUS laptop, its settings are listed here. After a change, run the A/B benchmark and watch for crashes or artefacts.</p>';
}

// ================================================================== RAM page
let RAMR = null;
async function loadRam() { try { RAMR = await api('/api/ram'); renderRamStatic(); } catch (e) {} }
function renderRam() {
  const m = S.snap.mem;
  kpis($('ramKpis'), [['In use', GB(m.in_use) + '<small>GB</small>'], ['Available', GB(m.avail) + '<small>GB</small>'], ['Cache', GB(m.standby_all) + '<small>GB</small>'],
    ['Committed', GB(m.commit) + '<small>/ ' + GB(m.commit_limit) + ' GB</small>'], ['Paging', rate(m.hard_faults_mbps), (m.hard_faults_mbps || 0) > 5 ? 'c-amb' : '']]);
  MEMMAP.update(m);
  const lg = `<span><i style="background:#d9d7d0;height:9px;width:9px"></i>in use ${GB(m.in_use)}</span><span><i style="background:var(--amb);height:9px;width:9px"></i>modified ${GB(m.modified)}</span>
    <span><i style="background:#4b4a46;height:9px;width:9px"></i>cache ${GB(m.standby_all)}</span><span><i style="background:#19191c;border:1px solid var(--hair3);height:9px;width:9px"></i>free ${GB(m.free)} GB</span>`;
  if ($('ramLegend')._h !== lg) { $('ramLegend').innerHTML = lg; $('ramLegend')._h = lg; }
  drawLanes($('ramChart'), [{ label: 'Used', data: H.mem, max: 100, unit: '%', warn: 88, crit: 95 }], INFO.settings.interval_ms);
}
function renderRamStatic() {
  if (!RAMR) return;
  $('ramAdvice').innerHTML = RAMR.advice.map(t => `<div class="tipc"><span class="${t.ok ? 'ok' : 'no'}">${t.ok ? '✓' : '!'}</span><span class="t">${esc(t.title)}</span><span class="d">${esc(t.text)}</span></div>`).join('');
  const slotName = (m, i) => (m.slot || 'Slot ' + i).replace(/Controller(\d+)/i, 'Ctrl $1').replace(/-?Channel([A-Z])/i, ' · Ch $1').replace(/-?DIMM(\d+)/i, ' · DIMM $1');
  $('ramMods').innerHTML = RAMR.modules.length ? RAMR.modules.map((m, i) => `<div class="dev"><div class="row sp" style="margin:0"><span class="nm">${esc(slotName(m, i))}</span>
      <span class="num c-ink">${m.size_mb ? (m.size_mb / 1024) + ' GB' : '<span class="c-dim">empty</span>'} · ${esc(m.type)} · ${m.configured_speed || m.speed || '--'} MT/s</span></div>
      <div class="sub">${esc(m.maker)} ${esc(m.part)}</div></div>`).join('') + '<p class="foot">From the firmware of this PC (SMBIOS).</p>' : '<p class="hint">Module info not available.</p>';
}

// ================================================================== NVMe page
let NV = null;
async function loadNvme() { try { NV = await api('/api/nvme'); renderNvmeStatic(); } catch (e) {} }
function renderNvmeStatic() {
  if (!NV) return;
  const html = NV.disks.map((x, i) => {
    const d = x.disk, h = x.health || {}, a = x.analysis || {}, ok = h.percent_used != null, pr = a.projection, life = a.life_pct;
    const tw = h.warn_temp_c || 70, tc = h.crit_temp_c || 80;
    return `<div class="pnl" style="margin-bottom:12px"><header><h3>${esc(h.model || d.model)}</h3>
      <span class="r"><span class="tag">${esc(d.bus)}</span>${x.volumes.map(v => `<span class="tag cya">${v.letter}:</span>`).join('')}<span class="hd">${ok && h.firmware ? `firmware ${esc(h.firmware || '--')} · ${h.capacity_gb ? h.capacity_gb + ' GB' : ''}` : ''}</span></span></header>
      <div class="drive">
        <div class="life"><span class="lbl">Life left</span><div class="rd-xl ${a.grade === 'Bad' ? 'c-red' : a.grade === 'Caution' ? 'c-amb' : ''}">${life != null ? life + '<span class="unit" style="font-size:16px">%</span>' : '<span class="rd-none">not readable</span>'}</div>
          ${segHtml('', 101, 101, 20).replace('class="seg', `data-life="${life ?? 0}" class="seg`)}
          <div class="grade ${a.grade}">${esc(a.grade || 'Unknown')}</div>
          ${pr ? `<p class="hint">${pr.kind === 'lower_bound' ? 'At least' : 'About'} <b>${pr.years_at > 50 ? '50+' : pr.years_at} years</b> at ${pr.hours_per_day} h/day. <span title="${esc(pr.text)}" style="cursor:help;border-bottom:1px dotted">why</span></p>` : ''}</div>
        <div>${ok ? `<span class="lbl">Temperature</span>
          ${bandHtml(20, tc + 10, [[20, tw, 'rgba(236,235,230,.22)'], [tw, tc, COL.amb], [tc, tc + 10, COL.red]], h.temp_c)}
          <div class="kv lead"><span>Now (warn / critical)</span><b>${h.temp_c ?? '--'} °C (${h.warn_temp_c ?? '--'} / ${h.crit_temp_c ?? '--'})</b>
          <span>Data written</span><b>${n2(h.tb_written)} TB</b><span>Data read</span><b>${n2(h.tb_read)} TB</b>
          <span>Power-on hours</span><b>${n0(h.power_on_hours)} h</b><span>Power cycles</span><b>${n0(h.power_cycles)}</b>
          <span>Unsafe shutdowns</span><b class="${h.unsafe_shutdowns > 200 ? 'c-amb' : ''}">${n0(h.unsafe_shutdowns)}</b><span>Media errors</span><b class="${h.media_errors ? 'c-red' : ''}">${n0(h.media_errors)}</b>
          <span>Available spare (threshold)</span><b>${h.spare}% (${h.spare_threshold}%)</b><span>Error log entries</span><b>${n0(h.error_log_entries)}</b>
          <span>Minutes above warn / critical</span><b>${n0(h.warn_temp_minutes)} / ${n0(h.crit_temp_minutes)}</b>
          ${a.gb_per_powered_hour != null ? `<span>Average writes</span><b>${a.gb_per_powered_hour} GB / powered hour</b>` : ''}</div>`
          : `<p class="hint">${esc((a.reasons || [])[0] || 'Health log not read yet (needs administrator rights).')}</p>`}
          ${x.volumes.map(v => { const used = 100 * (1 - v.free / v.total); return `<div class="vol"><div class="ovd-h"><span>${v.letter}: ${GB(v.total - v.free)} / ${GB(v.total)} GB</span><span>${(100 - used).toFixed(0)}% free</span></div>
            ${segHtml('', 85, 95, 40).replace('class="seg', `data-vol="${used.toFixed(1)}" class="seg`)}</div>`; }).join('')}
          <div class="ovd-rw" style="margin-top:10px"><span class="r" id="nvr${d.number}">R --</span><span class="w" id="nvw${d.number}">W --</span><span id="nvx${d.number}"></span></div>
          <canvas class="spark" id="nvsp${d.number}" style="height:50px"></canvas></div>
        <div><span class="lbl">Steps for a long, healthy life</span><div class="tips">${(a.tips || []).map(t => `<div class="tipc"><span class="${t.ok ? 'ok' : 'no'}">${t.ok ? '✓' : '!'}</span><span class="t">${esc(t.title)}</span><span class="d">${esc(t.text)}</span></div>`).join('') || '<p class="hint">Tips appear once the health log is readable (run as admin).</p>'}</div></div>
      </div><div class="bd" style="border-top:1px solid var(--hair)"><p class="foot" style="margin:0">${ok ? `Health = the drive's own NVMe SMART/Health log (measured). Life left = 100 − the drive's “percentage used” wear counter. ${a.reasons && a.reasons.length ? 'Verdict: ' + esc(a.reasons.join('; ')) + '.' : ''}` : 'Free space and TRIM are checked on every drive.'}</p></div></div>`;
  }).join('');
  if ($('nvmeDisks')._h === html) return;
  $('nvmeDisks').innerHTML = html; $('nvmeDisks')._h = html;
  if (S) renderNvmeLive();
  document.querySelectorAll('[data-life]').forEach(el => segSet(el, +el.dataset.life / 100));
  document.querySelectorAll('[data-vol]').forEach(el => segSet(el, +el.dataset.vol / 100));
}
function renderNvmeLive() {
  for (const d of S.snap.disks) {
    const r = $('nvr' + d.num); if (!r) continue;
    r.textContent = 'R ' + rate(d.read_mbps); $('nvw' + d.num).textContent = 'W ' + rate(d.write_mbps);
    $('nvx' + d.num).textContent = `${n0(d.read_iops)} / ${n0(d.write_iops)} IOPS · queue ${n2(d.avg_queue)} · ${n2(d.read_lat_ms)} / ${n2(d.write_lat_ms)} ms`;
    const h = H.disk[d.num] || { r: [], w: [] };
    drawSpark($('nvsp' + d.num), [{ data: h.r, color: COL.ink }, { data: h.w, color: COL.cya }]);
  }
}

// ================================================================== Power page
function renderPower() {
  const se = S.sensors || {}, p = se.power || {}, b = se.battery || {}, e = se.energy || {}, lim = se.gpu_limits || {};
  const hrs = Math.max(0.01, (Date.now() / 1000 - (e.since || Date.now() / 1000)) / 3600);
  kpis($('powKpis'), [['CPU', watts(p.cpu_w)], ['GPU', watts(p.gpu_w)], ['CPU + GPU', watts(p.cpu_w != null && p.gpu_w != null ? sumW(p) : null)],
    ...(b.present ? [['Laptop total', p.total_st === 'measured' ? watts(p.total_w) : '<small>n/a on AC</small>']] : []), ['Energy since start', (e.wh_cpu || e.wh_gpu ? n0((e.wh_cpu || 0) + (e.wh_gpu || 0)) : '--') + '<small>Wh</small>']]);
  const bh = b.present ? `<div class="pnum">${b.percent ?? '--'}<small>%  ·  ${b.ac ? (b.charging ? 'charging' : 'on charger') : 'on battery'}</small></div>
    ${segHtml('', 101, 101, 20).replace('class="seg', 'id="battSeg" class="seg')}
    <div class="kv lead"><span>Voltage</span><b>${b.volts ? b.volts.toFixed(2) + ' V' : '--'}</b>
    <span>${b.ac ? 'Charge rate' : 'Discharge rate'}</span><b>${b.rate_w != null ? watts(Math.abs(b.rate_w)) : '--'}</b>
    <span>Health (full ÷ design capacity)</span><b class="${b.health_pct < 80 ? 'c-amb' : ''}">${b.health_pct ?? '--'}%</b><span>Now / full / design</span><b>${n1((b.capacity_mwh || 0) / 1000)} / ${n1((b.full_mwh || 0) / 1000)} / ${n1((b.design_mwh || 0) / 1000)} Wh</b>
    ${b.cycles ? `<span>Charge cycles</span><b>${b.cycles}</b>` : ''}${!b.ac && b.rate_w ? `<span>Time left at this draw</span><b>${hms((b.capacity_mwh / 1000) / Math.abs(b.rate_w) * 3600)}</b>` : ''}</div>
    <p class="foot">Battery driver (IOCTL_BATTERY_QUERY_STATUS). If your laptop has a charge limit, setting it to 80% while you play plugged in slows battery wear.</p>` : b.present === false ? '<p class="hint">This PC has no battery.</p>' : '<p class="hint">Battery not read yet.</p>';
  if ($('powBatt')._h !== bh) { $('powBatt').innerHTML = bh; $('powBatt')._h = bh; }
  if (b.present) segSet($('battSeg'), (b.percent || 0) / 100, 'batt');
  $('powParts').innerHTML = (p.cpu_w == null && p.gpu_w == null ? '<p class="hint" style="margin-top:0">This PC does not report the power of its CPU or GPU to Windows. A plug-in power meter is the way to measure it.</p>' : '') + `<div class="kv lead" style="margin-top:0"><span>CPU package ${badge(p.cpu_w != null ? 'measured' : 'unavailable')}</span><b>${watts(p.cpu_w)}</b><span>CPU energy since start</span><b>${n1(e.wh_cpu)} Wh</b>
    <span>GPU board ${badge(p.gpu_w != null ? 'measured' : 'unavailable')}</span><b>${p.gpu_w != null ? `${watts(p.gpu_w)} / ${watts(lim.enforced_limit_w)}` : '--'}</b><span>GPU energy since start</span><b>${n1(e.wh_gpu)} Wh</b>
    <span>Everything else ${badge(p.rest_st || 'unavailable')}</span><b>${p.rest_w != null ? watts(p.rest_w) : b.present ? 'only on battery' : 'not reported'}</b>
    <span>Average CPU+GPU since start</span><b>${sumW(p) == null ? '--' : watts(((e.wh_cpu || 0) + (e.wh_gpu || 0)) / hrs)}</b></div>`;
}
