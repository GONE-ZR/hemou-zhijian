/* ================================================================
   禾眸智鉴 · 监控大屏  app.js
   数据层：SSE(/api/stream) 实时 + /api/alarms、/api/detection/latest 轮询
   渲染：零依赖原生 JS；识别框走 Canvas 叠加（cover 缩放含裁剪偏移）
   ================================================================ */
'use strict';

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v, d = 1) => {
  if (v === null || v === undefined || v === '') return '--';
  const n = Number(v);
  return Number.isNaN(n) ? '--' : n.toFixed(d);
};

let state = null;                 // 最近一次 /api/stream 的 state
let alarmItems = [];              // /api/alarms 缓存
let alarmFilter = 'all';
let selectedAlarm = null;
let detCache = null;              // /api/detection/latest 缓存
let gridCols = 2;
let devView = 'card';
let rules = [];                   // 联动策略
const sparkHist = { dev: [], online: [], alarm: [], pending: [] };
let lastFocusKey = '';

async function get(url) {
  try {
    const r = await fetch(url, { cache: 'no-store' });
    return await r.json();
  } catch (e) { return { ok: false, msg: e.message }; }
}
async function post(url, body) {
  try {
    const r = await fetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
    const d = await r.json().catch(() => ({}));
    return { ok: r.ok && d.ok !== false, msg: d.msg || ('HTTP ' + r.status), data: d };
  } catch (e) { return { ok: false, msg: e.message, data: {} }; }
}
function toast(msg, isErr) {
  const el = $('toast');
  el.textContent = msg;
  el.className = 'toast show' + (isErr ? ' err' : '');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.className = 'toast'; }, 3200);
}
function hm(sec) {
  const n = Math.round(Number(sec));
  if (!isFinite(n) || n <= 0) return '--';
  if (n < 60) return n + '秒';
  const m = Math.floor(n / 60), r = n % 60;
  if (m < 60) return r ? m + '分' + r + '秒' : m + '分钟';
  const h = Math.floor(m / 60), mm = m % 60;
  return mm ? h + '小时' + mm + '分' : h + '小时';
}

/* ---------------- 时钟 ---------------- */
setInterval(() => {
  const d = new Date();
  const p = (x) => String(x).padStart(2, '0');
  $('clock').textContent = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}, 1000);

/* ---------------- 页面路由 ---------------- */
document.querySelectorAll('.nav-it').forEach((b) => {
  b.addEventListener('click', () => {
    document.querySelectorAll('.nav-it').forEach((x) => x.classList.toggle('on', x === b));
    document.querySelectorAll('.page').forEach((p) =>
      p.classList.toggle('on', p.id === 'page-' + b.dataset.page));
    location.hash = b.dataset.page;
    if (b.dataset.page === 'alarms') loadAlarms(true);
    if (b.dataset.page === 'devices') { renderDevices(); loadRules(); }
    if (b.dataset.page === 'overview') requestAnimationFrame(drawBoxes);
  });
});
(function initRoute() {
  const h = (location.hash || '').replace(/^#\/?/, '');   // '#/overview' 与 '#overview' 都支持
  const btn = document.querySelector(`.nav-it[data-page="${h}"]`);
  if (btn) btn.click();
})();

/* ---------------- 视频网格 ---------------- */
function buildGrid() {
  const host = $('vgrid');
  const n = gridCols * gridCols;
  host.className = 'vgrid cols-' + gridCols;
  host.innerHTML = '';
  for (let i = 0; i < n; i++) {
    const cell = document.createElement('div');
    cell.className = 'vcell';
    cell.dataset.idx = String(i);
    if (i === 0) {
      cell.innerHTML = `<img src="/video?t=${Date.now()}" alt="live">
        <canvas></canvas>
        <span class="vtag">CAM 0 · USB 摄像头</span>
        <span class="vfps" id="vFps">-- fps</span>`;
    } else {
      cell.innerHTML = `<div class="voff">CAM ${i} · 未接入<br><span style="font-size:10px;opacity:.7">
        在 config.json → platform.relays / camera 扩展后自动接入</span></div>
        <span class="vtag" style="color:#868b74">CAM ${i} · 空闲</span>`;
    }
    host.appendChild(cell);
  }
  requestAnimationFrame(drawBoxes);
}
$('gridSwitch').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  gridCols = Number(b.dataset.cols);
  document.querySelectorAll('#gridSwitch button').forEach((x) => x.classList.toggle('on', x === b));
  buildGrid();
});

/* ---------------- 识别框叠加 ---------------- */
async function pollDetection() {
  const r = await get('/api/detection/latest?simple=1');
  if (r.ok) detCache = r.detection || {};
  drawBoxes();
}
function drawBoxes() {
  const cam = (state && state.camera) || {};
  const fw = Number(cam.width || 0), fh = Number(cam.height || 0);
  const cell = document.querySelector('.vcell[data-idx="0"]');
  if (!cell) return;
  const cv = cell.querySelector('canvas');
  const img = cell.querySelector('img');
  if (!cv || !img) return;
  const rect = cell.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(rect.width * dpr)) {
    cv.width = Math.round(rect.width * dpr);
    cv.height = Math.round(rect.height * dpr);
  }
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, rect.width, rect.height);
  const det = detCache || {};
  const boxes = det.boxes || [];
  if (!boxes.length || !fw || !fh) return;
  // object-fit: cover 的缩放与裁剪偏移
  const scale = Math.max(rect.width / fw, rect.height / fh);
  const ox = (fw * scale - rect.width) / 2;
  const oy = (fh * scale - rect.height) / 2;
  g.lineWidth = 1.6;
  g.font = '11px ' + getComputedStyle(document.body).fontFamily;
  for (const b of boxes) {
    const [x1, y1, x2, y2, label, conf] = b;
    const x = x1 * scale - ox, y = y1 * scale - oy;
    const w = (x2 - x1) * scale, h = (y2 - y1) * scale;
    if (x + w < 0 || y + h < 0 || x > rect.width || y > rect.height) continue;
    const hot = Number(conf) >= 0.6;
    g.strokeStyle = hot ? 'rgba(224,122,95,.95)' : 'rgba(154,176,189,.9)';
    g.setLineDash(hot ? [] : [5, 4]);
    g.strokeRect(x, y, w, h);
    g.setLineDash([]);
    const text = `${label} ${(Number(conf) * 100).toFixed(0)}%`;
    const tw = g.measureText(text).width + 10;
    const ty = y > 18 ? y - 16 : y + 2;
    g.fillStyle = hot ? 'rgba(224,122,95,.88)' : 'rgba(154,176,189,.85)';
    g.fillRect(x, ty, tw, 15);
    g.fillStyle = '#0b0c09';
    g.fillText(text, x + 5, ty + 11);
  }
}
window.addEventListener('resize', () => requestAnimationFrame(drawBoxes));

/* ---------------- 状态渲染 ---------------- */
function renderChips(s) {
  const mqttOk = !!(s.mqtt && s.mqtt.connected);
  const camOk = !!(s.camera && s.camera.online && !s.camera.paused);
  const setChip = (el, ok, onText, offText) => {
    el.classList.toggle('on', ok);
    el.classList.toggle('off', !ok);
    el.innerHTML = `<i class="dot"></i>${ok ? onText : offText}`;
  };
  setChip($('chipMqtt'), mqttOk, 'MQTT', 'MQTT 断开');
  setChip($('chipCam'), camOk, '摄像头', '摄像头离线');
  const age = s.env_age_s;
  $('dataAge').textContent = age == null ? '--' : (age < 1 ? '0s' : Math.round(age) + 's');
}

function renderKpi(s) {
  const relays = s.platform && s.platform.relays || [];
  const rel = relays.length;
  const onCount = relays.filter((r) => (r.get ? r.get('on') : r.on)).length;
  const camOk = !!(s.camera && s.camera.online && !s.camera.paused);
  const mqttOk = !!(s.mqtt && s.mqtt.connected);

  $('kDevTotal').textContent = 1 + rel + 5;   // 摄像头 + 执行器 + 五类传感器
  $('kDevSub').textContent = `摄像头 ×1 · 执行器 ${rel} 路 · 传感器 5 类`;
  const onlineN = (camOk ? 1 : 0) + (mqttOk ? rel : 0) + (s.env && s.env.valid ? 5 : 0);
  $('kDevOnline').textContent = onlineN;
  $('kDevOnlineSub').textContent = camOk ? '视觉链路正常' : '视觉链路异常';

  const sum = (window._alarmSummary || { critical: 0, warn: 0, info: 0, handled: 0 });
  $('kAlarmToday').textContent = sum.critical + sum.warn + sum.info + sum.handled;
  $('kAlarmSub').textContent = `严重 ${sum.critical} · 一般 ${sum.warn}`;
  const pending = sum.critical + sum.warn + sum.info;
  $('kAlarmPending').textContent = pending;
  $('kpiPending').classList.toggle('alerting', sum.critical > 0);
  $('kpiAlarm').classList.toggle('alerting', sum.critical > 0);

  // 迷你趋势
  pushSpark(sparkHist.alarm, pending);
  pushSpark(sparkHist.online, onlineN);
  drawSpark($('kpiAlarm').querySelector('.spark'), sparkHist.alarm, '#e07a5f');
  drawSpark($('kpiOnline').querySelector('.spark'), sparkHist.online, '#8fb95e');
  drawSpark($('kpiDev').querySelector('.spark'), sparkHist.online, '#9ab0bd');
  drawSpark($('kpiPending').querySelector('.spark'), sparkHist.alarm, '#d9a441');

  $('alarmBadge').hidden = pending === 0;
  $('alarmBadge').textContent = pending;
}
function pushSpark(arr, v) {
  arr.push(Number(v) || 0);
  if (arr.length > 40) arr.shift();
}
function drawSpark(cv, arr, color) {
  if (!cv) return;
  const g = cv.getContext('2d');
  g.clearRect(0, 0, cv.width, cv.height);
  if (arr.length < 2) return;
  const max = Math.max(...arr, 1), min = Math.min(...arr);
  const span = Math.max(1, max - min);
  g.beginPath();
  arr.forEach((v, i) => {
    const x = (i / (arr.length - 1)) * cv.width;
    const y = cv.height - 3 - ((v - min) / span) * (cv.height - 6);
    i ? g.lineTo(x, y) : g.moveTo(x, y);
  });
  g.strokeStyle = color; g.lineWidth = 1.6; g.stroke();
  g.lineTo(cv.width, cv.height); g.lineTo(0, cv.height); g.closePath();
  g.globalAlpha = .13; g.fillStyle = color; g.fill(); g.globalAlpha = 1;
}

function renderSite(s) {
  const m = s.env_metrics || {};
  const ctx = s.plot || {};
  $('plotSub').textContent = `${ctx.crop || '--'} · ${ctx.growth_stage || '--'}`;
  const map = { temp: 'nTemp', humidity: 'nHum', soil_moisture: 'nSoil', light: 'nLight', co2: 'nCo2' };
  for (const [k, id] of Object.entries(map)) {
    const el = $(id); if (!el) continue;
    const mm = m[k] || {};
    el.textContent = mm.value == null ? '--' : (k === 'light' || k === 'co2'
      ? Math.round(mm.value) : Number(mm.value).toFixed(1));
    const node = el.closest('.site-node');
    node.className = 'site-node ' + (mm.status || 'mute');
  }
  const bad = Object.values(m).some((x) => x.status === 'bad');
  const warn = Object.values(m).some((x) => x.status === 'warn');
  const tag = $('senseTag');
  tag.textContent = bad ? '存在超限' : warn ? '存在偏离' : '全部适宜';
  tag.style.color = bad ? 'var(--bad)' : warn ? 'var(--warn)' : 'var(--ok)';

  $('envMini').innerHTML = Object.keys(m).map((k) => {
    const x = m[k];
    return `<div class="em ${x.status || 'mute'}">
      <div class="l"><span>${esc(x.label)}</span><span>${x.status === 'ok' ? '✓' : x.status === 'bad' ? '✗' : x.status === 'warn' ? '!' : '–'}</span></div>
      <div class="v">${fmt(x.value, x.unit === 'lx' || x.unit === 'ppm' ? 0 : 1)}<small> ${esc(x.unit || '')}</small></div>
    </div>`;
  }).join('');
}

/* ---------------- 联动命中 ---------------- */
function renderLinkage(s) {
  const fired = s.linkage_fired || [];
  const bar = $('focusBar');
  const cells = document.querySelectorAll('.vcell');
  cells.forEach((c) => c.classList.remove('focus'));
  if (!fired.length) { bar.hidden = true; lastFocusKey = ''; return; }
  const f = fired[0];
  const key = f.metric + f.op + f.value;
  if (key !== lastFocusKey) {
    lastFocusKey = key;
    toast(`联动触发：${f.metric} ${f.op} ${f.value}（当前 ${f.current}）→ 聚焦 CAM ${f.target}`, false);
  }
  const target = Math.min(Number(f.target) || 0, cells.length - 1);
  const cell = document.querySelector(`.vcell[data-idx="${target}"]`);
  if (cell) cell.classList.add('focus');
  bar.hidden = false;
  bar.textContent = `⇄ 联动命中：${f.metric} ${f.op} ${f.value}（当前 ${f.current}）→ 已聚焦 CAM ${f.target} · ${f.ts}`;
}

/* ---------------- 告警中心 ---------------- */
async function loadAlarms(force) {
  const r = await get('/api/alarms?limit=100');
  if (!r.ok) return;
  alarmItems = r.items || [];
  window._alarmSummary = r.summary || {};
  if (state) renderKpi(state);
  renderAlarmList();
  if (force || !selectedAlarm) {
    if (selectedAlarm) {
      const again = alarmItems.find((x) => x.id === selectedAlarm.id);
      if (again) selectAlarm(again);
    }
  }
}
function renderAlarmList() {
  const host = $('alarmList');
  const items = alarmItems.filter((x) => alarmFilter === 'all' || x.level === alarmFilter);
  $('alarmMeta').textContent =
    `共 ${alarmItems.length} 条 · 严重 ${alarmItems.filter((x) => x.level === 'critical').length}`;
  const lvName = { critical: '严重', warn: '一般', info: '提示' };
  const flagName = { ack: '已确认', false: '误报', order: '已派单' };
  host.innerHTML = items.length ? items.map((a) => `
    <div class="al-item ${a.level} ${a.handled ? 'handled' : ''} ${selectedAlarm && selectedAlarm.id === a.id ? 'on' : ''}" data-id="${a.id}">
      <span class="al-lv ${a.level}"></span>
      <div class="al-body">
        <div class="al-title">${esc(a.title)}</div>
        <div class="al-detail">${esc(a.detail)}</div>
        <div class="al-meta"><span>${esc(a.ts)}</span><span>${esc(a.source || a.type_text)}</span></div>
      </div>
      ${a.handled ? `<span class="al-flag ${a.handled}">${flagName[a.handled] || a.handled}</span>` : ''}
    </div>`).join('')
    : '<div class="empty-big"><div class="ic">✓</div><p>当前没有告警</p></div>';
  host.querySelectorAll('.al-item').forEach((el) => {
    el.addEventListener('click', () => {
      const a = alarmItems.find((x) => x.id === el.dataset.id);
      if (a) selectAlarm(a);
    });
  });
}
function selectAlarm(a) {
  selectedAlarm = a;
  renderAlarmList();
  $('detailEmpty').hidden = true;
  $('detailBody').hidden = false;
  $('detailSub').textContent = `${a.type_text} · ${a.source || '--'}`;
  const lv = { critical: ['bad', '严重'], warn: ['warn', '一般'], info: ['info', '提示'] }[a.level] || ['', a.level];
  $('snapAnno').src = a.has_snap ? `/api/alarms/snap/${a.id}?t=${Date.now()}` : '';
  $('snapAnno').style.display = a.has_snap ? '' : 'none';
  $('snapRaw').src = `/api/frame.jpg?t=${Date.now()}`;
  const kv = [
    ['级别', `<span class="badge ${lv[0] === 'bad' ? 'off' : lv[0]}">${lv[1]}</span>`],
    ['类型', esc(a.type_text)],
    ['设备来源', esc(a.source || '—')],
    ['发生时间', `<span class="num">${esc(a.ts)}</span>`],
    ['详情', esc(a.detail)],
    ['处置状态', a.handled
      ? ({ ack: '已确认真实', false: '已标记误报', order: '已派单' }[a.handled] || a.handled)
        + (a.handled_note ? ` · ${esc(a.handled_note)}` : '')
      : '待处理'],
  ];
  $('detailKv').innerHTML = kv.map(([l, v]) =>
    `<div class="kv" style="grid-column:span ${l === '详情' || l === '处置状态' ? 2 : 1}">
      <div class="l">${l}</div><div class="v">${v}</div></div>`).join('');
  const hb = $('handledBanner');
  if (a.handled) {
    hb.hidden = false;
    hb.textContent = `本条已由 ${a.operator || '操作员'} 于 ${a.handled_ts} 处置：${
      { ack: '确认真实', false: '标记误报', order: '派单' }[a.handled] || a.handled}`;
  } else hb.hidden = true;
}
$('alarmFilter').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  alarmFilter = b.dataset.lv;
  document.querySelectorAll('#alarmFilter button').forEach((x) => x.classList.toggle('on', x === b));
  renderAlarmList();
});
$('detailActions').addEventListener('click', async (e) => {
  const b = e.target.closest('.act');
  if (!b || !selectedAlarm) return;
  const act = b.dataset.act;
  if (!selectedAlarm) return;
  if (act === 'ack' && !confirm('确认这条告警为真实事件？')) return;
  if (act === 'false' && !confirm('确认标记为误报？')) return;
  if (act === 'order' && !confirm('为这条告警创建工单并派发？')) return;
  const r = await post('/api/alarms/ack', {
    id: selectedAlarm.id, action: act, note: $('actNote').value,
  });
  toast(r.msg, !r.ok);
  loadAlarms();
});

/* ---------------- 设备管理 ---------------- */
// 仿真平台（IVS）连接状态 + 总线发现的设备 —— 与网关心跳实时同步
function renderEdge() {
  const e = (state && state.edge) || {};
  const badge = $('edgeBadge');
  const ivsOk = !!e.ivs_connected, collOk = !!e.collector_online;
  badge.textContent = ivsOk ? (collOk ? '在线 · 采集中' : '已连接 · 采集器未回数') : '未连接';
  badge.className = 'badge ' + (ivsOk ? (collOk ? 'ok' : 'warn') : 'off');
  $('edgeDiag').textContent = e.diagnostic || '边缘网关 ⇄ IVS 仿真软件 ⇄ 画布设备，状态实时同步';
  const iv = $('edgeIvs'); iv.textContent = ivsOk ? '已连接' : '未连接';
  iv.className = 'v ' + (ivsOk ? 'ok' : 'bad');
  const co = $('edgeColl'); co.textContent = collOk ? '回数中' : '无回数';
  co.className = 'v ' + (collOk ? 'ok' : 'bad');
  $('edgeDevCount').textContent = (e.discovered_devices || []).length;
  $('edgeRelayCount').textContent = (e.discovered_relays || []).length;

  const KIND = { sensor: '传感器', relay: '继电器组', virtual_switch: '虚拟开关' };
  const cells = document.querySelectorAll('.vcell');
  $('edgeDiscovered').innerHTML = (e.discovered_devices || []).length
    ? e.discovered_devices.map((d) => {
        const kind = KIND[d.kind] || d.kind || '设备';
        let name = '';
        if (d.kind === 'relay') {
          const r = (e.discovered_relays || []).find((x) => x.addr_hex === d.addr_hex);
          const ch = r && r.channels ? r.channels.map((x) => (x ? '开' : '关')).join('/') : '';
          name = `通道 ${ch}`;
        }
        return `<span class="dv"><b>${esc(d.addr_hex)}</b> ${esc(kind)}${name ? ' · ' + name : ''}
          <span class="st ${d.registered ? 'reg' : 'free'}">${d.registered ? '已注册' : '未注册'}</span></span>`;
      }).join('')
    : '<span class="dv" style="color:var(--txt-3)">IVS 未连接 —— 打开仿真软件并给画布通电后，这里会实时列出总线上发现的设备</span>';
}

function renderDevices() {
  if (!state) return;
  const s = state;
  renderEdge();
  const cam = s.camera || {};
  const det = cam.detection || {};
  const modelOk = det.model_ready && !det.model_error;
  const camHtml = (view) => view === 'card' ? `
    <div class="dev-card">
      <div class="d-hd"><span class="d-name">USB 摄像头 #${cam.index ?? 0}</span>
        <span class="badge ${cam.paused ? 'warn' : cam.online ? 'ok' : 'off'}">
          ${cam.paused ? '已关闭' : cam.online ? '在线' : '离线'}</span></div>
      <div class="dev-kv">
        <span class="l">来源</span><span>本地 USB</span>
        <span class="l">分辨率</span><span class="num">${cam.width || '--'}×${cam.height || '--'}</span>
        <span class="l">帧率</span><span class="num">${fmt(cam.fps, 0)} fps</span>
        <span class="l">模型</span><span>${modelOk ? 'YOLO 已加载' : (det.model_error ? '加载失败' : '加载中')}</span>
        <span class="l">推理耗时</span><span class="num">${det.model_ready ? fmt(det.infer_ms, 1) + ' ms' : '--'}</span>
        <span class="l">检测开关</span><span>${det.enabled === false ? '已暂停' : '开启'}</span>
      </div>
    </div>`
    : `<tr><td>USB 摄像头 #${cam.index ?? 0}</td><td>本地 USB</td>
      <td class="num">${cam.width || '--'}×${cam.height || '--'}</td>
      <td class="num">${fmt(cam.fps, 0)}</td>
      <td>${modelOk ? 'YOLO 已加载' : (det.model_error ? '加载失败' : '加载中')}</td>
      <td class="num">${det.model_ready ? fmt(det.infer_ms, 1) + ' ms' : '--'}</td>
      <td><span class="badge ${cam.paused ? 'warn' : cam.online ? 'ok' : 'off'}">
        ${cam.paused ? '已关闭' : cam.online ? '在线' : '离线'}</span></td></tr>`;

  if (devView === 'card') {
    $('camCards').innerHTML = camHtml('card');
    $('camCards').hidden = false;
    $('camList').hidden = true;
  } else {
    $('camList').querySelector('tbody').innerHTML = camHtml('list');
    $('camCards').hidden = true;
    $('camList').hidden = false;
  }
  $('devViewSwitch').querySelectorAll('button').forEach((b) =>
    b.classList.toggle('on', b.dataset.v === devView));

  // 继电器
  const relays = (s.platform && s.platform.relays || []);
  $('relayGrid').innerHTML = relays.map((r) => {
    const left = r.on && r.duration_s && r.since
      ? Math.max(0, Math.round(r.since + r.duration_s - Date.now() / 1000)) : null;
    return `<div class="relay-card ${r.on ? 'on' : ''}">
      <div class="r-hd"><span class="r-name">${esc(r.name || '通道 ' + r.id)}</span>
        <span class="badge ${r.on ? 'ok' : r.wired ? '' : 'warn'}">${r.on ? '运行中' : r.wired ? '就绪' : '未接线'}</span></div>
      <div class="r-meta">#${r.id} · ${r.on
        ? ('剩余 ' + (left != null ? hm(left) : '手动关闭'))
        : (r.wired ? '待机' : '仅记录模式')}</div>
      <div class="r-msg" title="${esc(r.last_msg || '')}">${esc(r.last_msg || '--')}</div>
      ${r.wired ? `<div class="r-ctl">
        <button class="mini-btn ${r.on ? '' : 'primary'}" data-rid="${r.id}" data-on="${r.on ? 0 : 1}">
          ${r.on ? '■ 关闭' : '▶ 开启'}</button>
      </div>` : ''}
    </div>`;
  }).join('');
}
$('devViewSwitch').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  devView = b.dataset.v;
  renderDevices();
});
$('relayGrid').addEventListener('click', async (e) => {
  const b = e.target.closest('.mini-btn[data-rid]');
  if (!b) return;
  const id = Number(b.dataset.rid), on = b.dataset.on === '1';
  if (on && !confirm(`开启 #${id} 这路执行器？到时会自动关闭。`)) return;
  b.disabled = true;
  const r = await post('/api/relay', { id, on });
  toast(r.msg, !r.ok);
  setTimeout(() => { if (state) renderDevices(); }, 900);
});

$('relayReset').addEventListener('click', async () => {
  if (!confirm('确认把全部继电器复位（关闭）？')) return;
  const r = await post('/api/relay/reset', {});
  toast(r.msg, !r.ok);
});

/* ---------------- 联动策略 ---------------- */
const METRICS = [['temp', '空气温度'], ['humidity', '空气湿度'], ['soil_temp', '土壤温度'],
  ['soil_moisture', '土壤含水'], ['light', '光照强度'], ['co2', 'CO₂']];
async function loadRules() {
  const r = await get('/api/linkage');
  if (r.ok) { rules = r.rules || []; renderRules(); }
}
function renderRules() {
  const tb = $('ruleTable').querySelector('tbody');
  tb.innerHTML = rules.length ? rules.map((r, i) => `
    <tr>
      <td><select data-i="${i}" data-f="metric">${METRICS.map(([v, n]) =>
        `<option value="${v}" ${r.metric === v ? 'selected' : ''}>${n}</option>`).join('')}</select></td>
      <td><select data-i="${i}" data-f="op">${['>', '<', '>=', '<='].map((o) =>
        `<option ${r.op === o ? 'selected' : ''}>${o}</option>`).join('')}</select></td>
      <td><input class="num" data-i="${i}" data-f="value" type="number" value="${r.value}" step="10"></td>
      <td><select data-i="${i}" data-f="target">
        ${[0, 1, 2, 3].map((n) => `<option value="${n}" ${Number(r.target) === n ? 'selected' : ''}>聚焦 CAM ${n}${n ? '（未接入）' : ''}</option>`).join('')}</select></td>
      <td style="text-align:center"><input type="checkbox" data-i="${i}" data-f="enabled" ${r.enabled !== false ? 'checked' : ''}></td>
      <td><button class="rm" data-i="${i}" title="删除">✕</button></td>
    </tr>`).join('')
    : '<tr><td colspan="6" style="color:var(--txt-3);text-align:center;padding:16px">还没有策略 —— 例如「CO₂ > 800 → 聚焦 CAM 0」</td></tr>';

  tb.querySelectorAll('select,input').forEach((el) => {
    el.addEventListener('change', () => {
      const i = Number(el.dataset.i), f = el.dataset.f;
      rules[i][f] = f === 'enabled' ? el.checked
        : f === 'target' || f === 'value' ? Number(el.value) : el.value;
    });
  });
  tb.querySelectorAll('.rm').forEach((b) => {
    b.addEventListener('click', () => { rules.splice(Number(b.dataset.i), 1); renderRules(); });
  });
}
$('ruleAdd').addEventListener('click', () => {
  rules.push({ metric: 'co2', op: '>', value: 700, target: 0, enabled: true });
  renderRules();
});
$('ruleSave').addEventListener('click', async () => {
  const r = await post('/api/linkage', { rules });
  toast(r.msg, !r.ok);
  if (r.ok) loadRules();
});

/* ---------------- SSE 实时 ---------------- */
function applyState(s) {
  state = s;
  renderChips(s);
  if (document.getElementById('page-overview').classList.contains('on')) {
    renderKpi(s);
    renderSite(s);
    renderLinkage(s);
    $('vFps') && ($('vFps').textContent = `${fmt((s.camera || {}).fps, 0)} fps`);
    requestAnimationFrame(drawBoxes);
  }
  if (document.getElementById('page-devices').classList.contains('on')) renderDevices();
}
const es = new EventSource('/api/stream');
es.addEventListener('state', (e) => {
  try {
    const d = JSON.parse(e.data);
    // 后端首帧是全量 state；之后都是差分 {patch:{...}, ts} —— 逐字段合并进本地
    if (d && d.patch) {
      state = Object.assign(state || { ts: '' }, d.patch, { ts: d.ts || state.ts });
    } else {
      state = d;
    }
    applyState(state);
  } catch (err) { /* 忽略坏帧 */ }
});
es.onerror = () => { /* EventSource 自动重连 */ };

/* ---------------- 轮询 ---------------- */
buildGrid();
loadAlarms();
pollDetection();
setInterval(pollDetection, 700);
setInterval(() => loadAlarms(), 8000);
setInterval(() => {           // KPI 趋势采样
  if (!state) return;
  renderKpi(state);
}, 8000);
