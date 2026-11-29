/* 禾眸智鉴 · 一屏总览：顶层函数声明（自内联 <script> 原样外置，保持原相对顺序）
 * 只含 function 声明（靠 JS 提升生效）+ 它们各自的注释；不含执行语句。 */



/* 静态趋势兜底：40 帧正弦，形状贴近真实采集（约 9Hz 采样，跨度数十秒）
   ⚠ 时间戳必须单调递增，否则 X 轴会乱序（第一版踩过） */
function seedHistory(n){
  const out = [];
  const base = new Date('2026-11-19T16:16:00');
  for (let i = 0; i < n; i++){
    const t = i / n;
    const d0 = new Date(base.getTime() + i * 8000);
    const p = (x) => String(x).padStart(2, '0');
    const ts = d0.getFullYear() + '-' + p(d0.getMonth() + 1) + '-' + p(d0.getDate())
             + ' ' + p(d0.getHours()) + ':' + p(d0.getMinutes()) + ':' + p(d0.getSeconds());
    out.push({
      ts,
      temp: +(26.8 + t * 2.4 + Math.sin(t * 6.28) * 0.9).toFixed(1),
      humidity: +(79.4 - t * 5.2 + Math.cos(t * 5.1) * 1.8).toFixed(1),
      soil_moisture: +(63.6 - t * 2.1 + Math.sin(t * 3.3) * 0.8).toFixed(1)
    });
  }
  return out;
}

/* 2026-11-23：LAST_REC_KEY 随防控方案比对卡删除（原来用于方案卡推荐变化的淡入动画） */

function toast(msg, type = 'ok'){
  const w = $('toastWrap');
  const el = document.createElement('div');
  el.className = 'toast ' + (type === 'ok' ? '' : type);
  el.innerHTML = '<span class="dot ' + (type === 'warn' ? 'dot-warn' : type === 'err' ? 'dot-bad' : 'dot-ok') + '"></span><span></span>';
  el.lastElementChild.textContent = msg;
  w.appendChild(el);
  setTimeout(() => el.remove(), 3600);
}


/* 2026-11-23：环境格升级为 Demo 卡片样式（徽章 + 涨跌 + 迷你趋势线），主题色不变 */
/* 图标：统一 24×24 线性 SVG（stroke=currentColor，随状态着色），替代原 emoji */
function svgIcon(inner){
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"'
    + ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + inner + '</svg>';
}

function envHistSeed(){
  Object.keys(ENV_HIST).forEach((k) => { delete ENV_HIST[k]; });
  (HISTORY || []).forEach((row) => {
    Object.keys(ENV_ICONS).forEach((k) => {
      const v = row[k];
      if (typeof v === 'number' && isFinite(v)){
        (ENV_HIST[k] = ENV_HIST[k] || []).push(v);
      }
    });
  });
  Object.keys(ENV_HIST).forEach((k) => { ENV_HIST[k] = ENV_HIST[k].slice(-32); });
}

function envHistPush(key, v){
  const buf = (ENV_HIST[key] = ENV_HIST[key] || []);
  if (typeof v === 'number' && isFinite(v)){
    buf.push(v);                       /* 每帧都推（含相同值），时间轴均匀，波形更自然 */
    if (buf.length > 32) buf.shift();
  }
  return buf;
}

function envSparkSVG(buf, st, key, x){
  if (!buf || buf.length < 3) return '';
  const w = 140, h = 36, padT = 7, padB = 7;
  const lo = Math.min(...buf), hi = Math.max(...buf), span = (hi - lo) || 1;
  /* 「心电图」波动：数据平缓时叠加正弦起伏（flat=1 全幅），数据自身波动明显时按比例衰减，不失真 */
  const eps = Math.max(0.6, ((x && x.max != null ? x.max : 100) - (x && x.min != null ? x.min : 0)) * 0.012);
  const flat = clamp(1 - span / eps, 0, 1);
  const amp = flat * (h - padT - padB) * 0.30;
  const xy = buf.map((v, i) => {
    const bx = +(i / (buf.length - 1) * w).toFixed(1);
    let by = h - padB - (v - lo) / span * (h - padT - padB);
    if (amp > 0){
      by += amp * Math.sin(i * 0.9 + 1.2) * (0.6 + 0.4 * Math.sin(i * 0.31 + 0.7));
      by = clamp(by, 2, h - 2);
    }
    return [bx, +by.toFixed(1)];
  });
  const pts = xy.map((p) => p[0] + ',' + p[1]).join(' ');
  const color = st === 'warn' ? 'var(--warn)' : st === 'bad' ? 'var(--bad)' : 'var(--ok)';
  const gid = 'envsg-' + key;
  const last = xy[xy.length - 1];
  /* 面积路径：沿线到底边闭合 */
  const areaPts = pts + ' ' + w + ',' + (h - 1) + ' 0,' + (h - 1);
  return '<svg class="ec-spark" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none" aria-hidden="true">'
    + '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1">'
    + '<stop offset="0%" style="stop-color:' + color + ';stop-opacity:.26"/>'
    + '<stop offset="100%" style="stop-color:' + color + ';stop-opacity:.02"/>'
    + '</linearGradient></defs>'
    + '<polygon class="area" points="' + areaPts + '" fill="url(#' + gid + ')"/>'
    + '<polyline class="line" points="' + pts + '" style="stroke:' + color + '"/>'
    + '<circle class="head-dot" cx="' + last[0] + '" cy="' + last[1] + '" r="2.8" style="fill:' + color + '"/>'
    + '</svg>';
}


function renderEnv(d){
  const grid = $('envGrid');
  const m = d.env_metrics || {};
  const keys = Object.keys(m);
  const html = keys.map((k) => {
    const x = m[k];
    const st = x.status || 'mute';
    const vPct = clamp(((x.value - x.min) / (x.max - x.min)) * 100, 0, 100);
    const o0 = clamp(((x.opt[0] - x.min) / (x.max - x.min)) * 100, 0, 100);
    const o1 = clamp(((x.opt[1] - x.min) / (x.max - x.min)) * 100, 0, 100);
    const digits = (x.unit === 'lx' || x.unit === 'ppm') ? 0 : 1;
    const buf = envHistPush(k, x.value);
    const prev = buf.length >= 2 ? buf[buf.length - 2] : null;
    const dv = prev == null ? null : (x.value - prev);
    const dCls = dv == null || Math.abs(dv) < Math.pow(10, -digits) / 2 ? 'flat'
      : dv > 0 ? 'up' : 'down';
    const dTxt = dv == null || dCls === 'flat' ? '持平'
      : (dv > 0 ? '▲ +' : '▼ −') + fmt(Math.abs(dv), digits);
    const pillCls = st === 'ok' ? 'badge-ok' : st === 'warn' ? 'badge-warn' : st === 'bad' ? 'badge-bad' : 'badge-mute';
    const ico = svgIcon(ENV_ICONS[k] || ICO_DEFAULT);
    return '<div class="env-cell st-' + st + '">'
      + '<div class="ec-hd"><span class="ec-label"><span class="ec-ico">' + ico + '</span>' + esc(x.label) + '</span>'
      + '<span class="badge ' + pillCls + '">' + (ST_TEXT[st] || '缺测') + '</span></div>'
      + '<div class="ec-val"><div class="ec-v">' + fmt(x.value, digits) + '<small>' + x.unit + '</small></div>'
      + '<span class="ec-delta ' + dCls + '">' + dTxt + '</span></div>'
      + envSparkSVG(buf, st, k, x)
      + '<div class="ec-bar">'
      +   '<div class="opt" style="left:' + o0 + '%;width:' + Math.max(2, o1 - o0) + '%"></div>'
      +   '<div class="v ' + st + '" style="width:' + Math.max(2, vPct) + '%"></div>'
      + '</div>'
      + '<div class="ec-foot"><span>适宜 ' + x.opt[0] + '~' + x.opt[1] + x.unit + '</span><span>量程 ' + fmt(x.max, 0) + x.unit + '</span></div>'
      + '</div>';
  }).join('');
  setHTMLIfChanged(grid, html);
  setText('envSource', '源 ' + (d.env && d.env.source || '--'));
  renderTopology(d);
}

function renderTopology(d){
  const env = d.env || {};
  const metrics = d.env_metrics || {};
  const ST = { ok: '适宜', warn: '偏离', bad: '超限', mute: '缺测' };
  const loraKeys = { ph: 1, nh3: 1, pressure: 1 };
  const nodes = TOPO_SENSORS.map(([label, key, unit, digits, bool]) => {
    const raw = env[key];
    const metric = metrics[key];
    const warn = bool ? !!raw : !!(metric && (metric.status === 'warn' || metric.status === 'bad'));
    const val = raw == null ? '--' : bool ? (raw ? '有' : '无') : fmt(raw, digits);
    /* 2026-11-26：raw == null 表示虚拟仿真平台这条连接里根本没这路帧，
       不是「后台收到了但没显示」。原来这里照样写「实时监测」，会误导成数据正常。 */
    const status = raw == null ? '画布未推送'
      : bool ? (raw ? '检测到信号' : '正常 / 无信号')
      : (metric ? (ST[metric.status] || '实时监测') : '实时监测');
    return '<div class="sim-dev' + (warn ? ' warn' : '') + (raw == null ? ' no-data' : '') + '">'
      + '<div class="sim-dev-hd"><span class="sim-dev-name">' + esc(label) + '</span>'
      + '<span class="sim-dev-tag ' + (loraKeys[key] ? 'tag-lora' : 'tag-zigbee') + '">' + (loraKeys[key] ? 'LoRa' : 'ZigBee') + '</span></div>'
      + '<div class="sim-dev-value">' + val + (unit ? '<small>' + unit + '</small>' : '') + '</div>'
      + '<div class="sim-dev-sub">' + esc(status) + '</div></div>';
  }).join('');
  setHTMLIfChanged($('topoSensors'), nodes);
  setText('topoCount', TOPO_SENSORS.length + ' 路');

  /* 2026-11-23：执行层设备网格已删除，不再渲染 MQTT 设备卡；
     下方执行区（relayGrid）仍完整展示设备状态与开关 */
  const devs = (d.platform && d.platform.devices) || [];

  const nets = devs.filter((x) => x.type === '采集器' || x.type === '网络').map((x) => x.name).filter(Boolean);
  setText('topoMeta', '感知 ' + TOPO_SENSORS.length + ' 路 · '
    + (nets.length ? nets.join(' → ') : '采集器 → 协调器 → 网关'));
}


/* 内联 SVG 双轴折线：温度走左轴(10~40℃)，湿度/含水走右轴(0~100%) */
/* 环境趋势图已移除：该位置改为实时画面；历史曲线仍保存在 /api/history。 */

/* 天气：数据来自 GET /api/weather —— /api/state 里没有 weather 字段（第一版就踩了这个坑） */
function parseWindLevel(s){
  const str = String(s || '');
  const m = str.match(/(\d+)\s*级/);
  if (m) return Number(m[1]);
  if (/<\s*3\s*级/.test(str)) return 2;
  return null;
}


function renderWxDays(days){
  const box = $('wxDays');
  if (!box) return;
  const list = (days || []).slice(0, 7);
  if (!list.length){
    setHTMLIfChanged(box, '<div class="dim" style="grid-column:1/-1;font-size:12px">无逐日预报</div>');
    return;
  }
  const html = list.map((x, i) => {
    const rain = Number(x.rain_mm) || 0;
    const tone = rain >= 10 ? 'var(--info)' : rain >= 1 ? 'var(--accent-2)' : 'var(--txt-3)';
    return '<div class="wx-day' + (i === 0 ? ' today' : '') + '">'
      + '<div class="dim" style="font-size:10px">' + esc(String(x.date || '').slice(5)) + '</div>'
      + '<div class="wd-type" title="' + esc(x.type || '') + '">' + esc(x.type || '--') + '</div>'
      + '<div class="num" style="font-size:11px;color:var(--txt-2);margin-top:4px">'
      +   fmt(x.high, 0) + '° / ' + fmt(x.low, 0) + '°</div>'
      + '<div class="num" style="font-size:11px;color:' + tone + ';margin-top:2px">'
      +   (rain ? fmt(rain, 1) + 'mm' : '—') + '</div>'
      + '</div>';
  }).join('');
  setHTMLIfChanged(box, html);
}


function renderWeather(d){
  const w = WX || d.weather || {};
  const now = w.now || {};

  const fa = String(w.fetched_at || '');
  setText('wxUpdated', fa ? ('更新 ' + fa.slice(11, 16) + (w.stale ? ' · 缓存' : '')) : '--');

  const r24 = Number(w.rain_24h), r48 = Number(w.rain_48h), r72 = Number(w.rain_72h);
  setText('rain24', w.rain_24h == null ? '--' : fmt(r24, 1));
  setText('rain48', w.rain_48h == null ? '--' : fmt(r48, 1));
  setText('rain72', w.rain_72h == null ? '--' : fmt(r72, 1));

  /* 雨窗优先用后端真实的 rain_6h；拿不到才回落决策里推算的 rain_next_h */
  const r6 = w.rain_6h != null ? Number(w.rain_6h) : Number((d.decision && d.decision.rain_next_h) || 0);
  const win = $('rainWin');
  if (r6 >= 6) { win.className = 'badge badge-bad'; win.textContent = fmt(r6, 1) + ' mm · 喷药拦截'; }
  else if (r6 >= 1) { win.className = 'badge badge-warn'; win.textContent = fmt(r6, 1) + ' mm · 窗口紧张'; }
  else { win.className = 'badge badge-ok'; win.textContent = '未来 6h 基本无雨 · 可喷药'; }

  const wind = now.wind || '--';
  const lvl = parseWindLevel(wind);
  setText('wxWind', wind + (lvl !== null && lvl >= 4 ? ' · 风力偏大，不建议喷药' : ''));
  setText('wxSources', (w.city || '--') + ' · ' + ((w.sources && w.sources.daily) || '--'));

  /* 建议用「雨窗 + 风力 + 墒情」规则生成，不冒充大模型的结论 */
  const lines = [];
  const rainTxt = r6 >= 6 ? '6 小时内 ' + fmt(r6, 1) + ' mm 降雨，喷药应推迟'
                : r6 >= 1 ? '6 小时内 ' + fmt(r6, 1) + ' mm 降雨，窗口紧张'
                : '6 小时内基本无雨，可安排喷药';
  lines.push('喷药：' + rainTxt + '；实况 ' + (now.weather || '--') + ' '
    + fmt(now.temp, 1) + '℃，湿度 ' + fmt(now.humidity, 0) + '%。');

  const soil = d.env ? d.env.soil_moisture : null;
  const agr = Array.isArray(d.agronomy) ? d.agronomy : [];
  const irr = agr.find((a) => a && a.kind === 'irrigation');
  let irrTxt = '墒情 ' + fmt(soil, 1) + '%';
  if (irr && irr.payload && irr.payload.mm){
    irrTxt += '，低于生育期下限，建议灌溉约 ' + fmt(irr.payload.mm, 1) + ' mm ≈ '
           + fmt(irr.payload.minutes, 0) + ' 分钟；48h 后墒情预估 ' + fmt(irr.payload.soil_48h, 1) + '%';
  } else if (r48 >= 10){
    irrTxt += '，48h 内 ' + fmt(r48, 1) + ' mm 降雨可替代灌溉';
  } else {
    irrTxt += '，暂不需要灌溉';
  }
  lines.push('灌溉：' + irrTxt + '。');
  if (w.rain_estimated) lines.push('注：逐日雨量按天气类型估算，不是实测。');

  setHTMLIfChanged($('wxAdvice'), lines.map((t) => esc(t)).join('<br>'));
  renderWxDays(w.days);
}


/* ══════════════════════════════════════════════════════════════
   3. 渲染：识别
   ══════════════════════════════════════════════════════════════ */
/* ══════════ 定格识别（拍照 / 上传）状态机 · 移植自 v4.0 ══════════ */
function stageGradeOf(det){
  const pc = (det && det.per_class) || {};
  const keys = Object.keys(pc);
  const sev = (STATE && STATE.params && STATE.params.severity) || {};
  const th = Array.isArray(sev.thresholds) && sev.thresholds.length >= 2 ? sev.thresholds : [5, 15];
  const labels = Array.isArray(sev.grade_labels) && sev.grade_labels.length >= 4
    ? sev.grade_labels
    : ['0级 健康', '1级 轻度发生', '2级 中度发生', '3级 重度发生'];
  const principles = Array.isArray(sev.principles) ? sev.principles : [];
  if (!keys.length){
    return { grade: 0, label: labels[0] || '0级 健康', route: principles[0] || '未检出病虫害，保持常规监测。' };
  }
  const pa = (det && det.per_class_area) || {};
  const area = det.area_pct != null
    ? Number(det.area_pct)
    : Object.keys(pa).reduce((s, k) => s + (Number(pa[k]) || 0), 0);
  const g = area >= Number(th[1]) ? 3 : area >= Number(th[0]) ? 2 : 1;
  return {
    grade: g,
    label: labels[g] || (g + '级'),
    route: principles[g] || (g === 1 ? '优先物理诱杀（杀虫灯/黄板），免喷化学农药'
      : g === 2 ? '物理手段 + 低毒药剂，守安全间隔'
      : '立即处置并加密监测复核')
  };
}

function stageBtnBusy(btn, busy, label){
  if (!btn) return;
  if (busy){
    btn.dataset.oldText = btn.textContent;
    btn.setAttribute('aria-disabled', 'true');
    btn.textContent = label || '识别中…';
  } else {
    btn.removeAttribute('aria-disabled');
    if (btn.dataset.oldText) btn.textContent = btn.dataset.oldText;
  }
}

function enterStageShot(shot){
  if (!shot) return;
  if (STAGE_SHOT && STAGE_SHOT.objectUrl && STAGE_SHOT.objectUrl !== shot.objectUrl){
    try { URL.revokeObjectURL(STAGE_SHOT.objectUrl); } catch (e) {}
  }
  STAGE_SHOT = shot;
  PI_SHOT = shot;
  PI_PICK = null;
  CAM_PULLING = false;
  CAM_HOOKED = false;

  const box = $('camBox');
  const img = $('camImg');
  const bar = $('camStageBar');
  if (box) box.classList.add('live', 'is-shot');
  if ($('camEmpty')) $('camEmpty').style.display = 'none';
  if (img){
    img.style.display = 'block';
    img.onload = () => drawCamOverlay();
    img.onerror = () => { if (shot.shotUrl && img.src !== shot.shotUrl) img.src = shot.shotUrl; };
    img.src = shot.previewUrl || shot.shotUrl || '';
  }

  const det = shot.det || {};
  const pc = det.per_class || {};
  const totalBoxes = Array.isArray(det.boxes) ? det.boxes.length : 0;
  const best = shot.best;
  const bestCn = best ? ((CLS_INFO[best.key] && CLS_INFO[best.key].cn) || best.cn || best.key) : '';
  const summary = shot.pending
    ? '模型正在识别图像中的病虫害目标…'
    : (best
      ? ('检出 ' + bestCn + (Object.keys(pc).length > 1 ? ' 等 ' + Object.keys(pc).length + ' 类' : '')
        + ' · 共 ' + totalBoxes + ' 处目标 · 耗时 ' + fmt(det.infer_ms, 0) + ' ms')
      : ('未检出明显害虫目标 · 耗时 ' + fmt(det.infer_ms, 0) + ' ms'));

  setText('csbTag', shot.kind === 'upload' ? '上传定格' : '拍照定格');
  setText('csbText', summary);
  const saveLink = $('btnStageSave');
  if (saveLink){
    if (shot.shotUrl){
      saveLink.href = shot.shotUrl;
      saveLink.download = shot.name || '识别留档.jpg';
      saveLink.hidden = false;
    } else {
      saveLink.hidden = true;
    }
  }
  const planBtn = $('btnStagePlan');
  if (planBtn) planBtn.hidden = !!shot.pending || !Object.keys(pc).length;
  const backBtn = $('btnBackLive');
  if (backBtn) backBtn.textContent = (STATE && STATE.camera && STATE.camera.online) ? '↩ 返回实时画面' : '✕ 清除定格画面';
  if (bar) bar.hidden = false;

  if (det && !shot.pending){
    STATE.detection = det;
    if (STATE.camera) STATE.camera.detection = det;
  }
  renderDetect(STATE);
}

function exitStageShot(){
  if (STAGE_SHOT && STAGE_SHOT.objectUrl){
    try { URL.revokeObjectURL(STAGE_SHOT.objectUrl); } catch (e) {}
  }
  STAGE_SHOT = null;
  PI_SHOT = null;
  PI_PICK = null;
  const box = $('camBox');
  const bar = $('camStageBar');
  const img = $('camImg');
  if (bar) bar.hidden = true;
  if (box) box.classList.remove('is-shot');
  if (img && !(LIVE && STATE && STATE.camera && STATE.camera.online)){
    img.removeAttribute('src');
    img.style.display = 'none';
  }
  hookVideo(true);
  renderDetect(STATE);
}

/* 浏览器端轻量矢量叠加（检测框 + 中文标签 + 可选分割掩码），实时态与定格态共用 */
function drawCamOverlay(){
  const img = $('camImg');
  const cv = $('camCanvas');
  if (!img || !cv) return;
  const _cl = (v, a, b) => Math.min(b, Math.max(a, v));
  const cam = (STATE && STATE.camera) || {};
  const shot = STAGE_SHOT;
  const det = shot ? (shot.det || {}) : ((STATE && (STATE.detection || cam.detection)) || {});
  const active = shot
    ? (img.style.display !== 'none' && !shot.pending)
    : (LIVE && cam.online && img.style.display !== 'none' && !!det.enabled);
  if (!active){
    cv.style.display = 'none';
    if (cv.width > 0 && cv.height > 0){
      const c0 = cv.getContext('2d');
      if (c0) c0.clearRect(0, 0, cv.width, cv.height);
    }
    return;
  }
  const cw = img.clientWidth;
  const ch = img.clientHeight;
  if (cw < 8 || ch < 8) return;

  /* object-fit:contain（竖屏上传照）时把框对齐到真实图像矩形 */
  let ox = 0, oy = 0, rw = cw, rh = ch;
  if (img.naturalWidth > 0 && img.naturalHeight > 0 && getComputedStyle(img).objectFit === 'contain'){
    const natR = img.naturalWidth / img.naturalHeight;
    const boxR = cw / ch;
    if (natR > boxR){ rw = cw; rh = cw / natR; oy = (ch - rh) / 2; }
    else { rh = ch; rw = ch * natR; ox = (cw - rw) / 2; }
  }

  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const pw = Math.round(cw * dpr);
  const ph = Math.round(ch * dpr);
  if (cv.width !== pw || cv.height !== ph){ cv.width = pw; cv.height = ph; }
  const ctx = cv.getContext('2d');
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cw, ch);

  const boxes = Array.isArray(det.boxes) ? det.boxes : [];
  const segs = Array.isArray(det.segments) ? det.segments : [];
  cv.style.display = 'block';
  if (!boxes.length && !(maskOn && segs.length)) return;

  const names = det.class_names || [];
  const confs = det.confs || [];
  const boxCls = det.box_classes || [];
  const pa = det.per_class_area || {};
  const palette = ['#65a30d', '#f59e0b', '#0284c7', '#e11d48', '#7c3aed'];

  if (maskOn && segs.length){
    segs.forEach((seg) => {
      const parts = String(seg).trim().split(/\s+/).map(Number);
      if (parts.length < 7) return;
      ctx.beginPath();
      for (let i = 1; i + 1 < parts.length; i += 2){
        const x = ox + parts[i] * rw, y = oy + parts[i + 1] * rh;
        i === 1 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.fillStyle = 'rgba(101,163,13,0.20)';
      ctx.strokeStyle = 'rgba(101,163,13,0.88)';
      ctx.lineWidth = 1.6;
      ctx.fill();
      ctx.stroke();
    });
  }

  ctx.font = '600 12px "HarmonyOS Sans SC","Microsoft YaHei",system-ui,sans-serif';
  ctx.textBaseline = 'middle';
  /* 2026-11-27：标签胶囊绘制助手（英文类名 + 中文名两枚并排） */
  const drawPill = (text, x, y, w, h, bg, fg) => {
    ctx.fillStyle = bg;
    if (ctx.roundRect){
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, 5);
      ctx.fill();
    } else {
      ctx.fillRect(x, y, w, h);
    }
    ctx.fillStyle = fg;
    ctx.fillText(text, x + 6, y + h / 2 + 0.5);
  };
  boxes.forEach((bx, idx) => {
    if (!Array.isArray(bx)) return;
    /* 后端 det.boxes 口径：YOLO 归一化 [cid, cx, cy, w, h]（vision.py 留样格式）；
       兼容外部传 [x1,y1,x2,y2] 的 4 元素写法。 */
    let x1, y1, x2, y2, cidInline = null;
    if (bx.length >= 5){
      cidInline = Number(bx[0]);
      const cx = Number(bx[1]), cy = Number(bx[2]), w = Number(bx[3]), h = Number(bx[4]);
      x1 = cx - w / 2; y1 = cy - h / 2; x2 = cx + w / 2; y2 = cy + h / 2;
    } else if (bx.length >= 4){
      x1 = Number(bx[0]); y1 = Number(bx[1]); x2 = Number(bx[2]); y2 = Number(bx[3]);
    } else {
      return;
    }
    const X1 = ox + _cl(x1, 0, 1) * rw;
    const Y1 = oy + _cl(y1, 0, 1) * rh;
    const X2 = ox + _cl(x2, 0, 1) * rw;
    const Y2 = oy + _cl(y2, 0, 1) * rh;
    const bw = Math.max(4, X2 - X1);
    const bh = Math.max(4, Y2 - Y1);
    const cid = boxCls[idx] != null ? Number(boxCls[idx]) : (cidInline != null ? cidInline : 0);
    const stroke = palette[Math.abs(cid) % palette.length];
    const rawName = names[cid] != null ? String(names[cid]) : ('class_' + cid);
    const cnName = (typeof CLS_INFO !== 'undefined' && CLS_INFO[rawName] && CLS_INFO[rawName].cn) || rawName;
    const cf = confs[idx] != null ? (' ' + Math.round(Number(confs[idx]) * 100) + '%') : '';
    const areaVal = shot && pa[rawName] != null ? (' · ' + Number(pa[rawName]).toFixed(1) + '%') : '';
    /* 2026-11-27：框上只标英文类名 + 置信度；中文名放到英文标签右侧的第二枚胶囊 */
    const label = rawName + cf;
    const cnLabel = cnName;

    ctx.fillStyle = shot ? 'rgba(101,163,13,0.11)' : 'rgba(101,163,13,0.08)';
    ctx.fillRect(X1, Y1, bw, bh);
    ctx.strokeStyle = stroke;
    ctx.lineWidth = shot ? 2.4 : 2;
    ctx.strokeRect(X1, Y1, bw, bh);

    const tick = Math.min(12, bw * 0.22, bh * 0.22);
    if (tick >= 4){
      ctx.beginPath();
      ctx.lineWidth = 3;
      ctx.moveTo(X1, Y1 + tick); ctx.lineTo(X1, Y1); ctx.lineTo(X1 + tick, Y1);
      ctx.moveTo(X2 - tick, Y1); ctx.lineTo(X2, Y1); ctx.lineTo(X2, Y1 + tick);
      ctx.moveTo(X1, Y2 - tick); ctx.lineTo(X1, Y2); ctx.lineTo(X1 + tick, Y2);
      ctx.moveTo(X2 - tick, Y2); ctx.lineTo(X2, Y2); ctx.lineTo(X2, Y2 - tick);
      ctx.stroke();
    }

    const tw = Math.ceil(ctx.measureText(label).width);
    const twCn = Math.ceil(ctx.measureText(cnLabel).width);
    const pillH = 22;
    const pillW = tw + 12;
    const pillWCn = twCn + 12;
    const gap = 4;
    const rowW = pillW + gap + pillWCn;
    /* 两枚胶囊放得下就并排（英文左、中文右）；放不下时中文换到英文下方 */
    const fitsRow = rowW + 4 <= cw;
    const px = fitsRow ? _cl(X1, 2, Math.max(2, cw - rowW - 2)) : _cl(X1, 2, Math.max(2, cw - pillW - 2));
    const py = Y1 >= pillH + 4 ? (Y1 - pillH - 2) : Math.min(ch - pillH - 2, Y1 + 2);
    const px2 = fitsRow ? (px + pillW + gap) : px;
    const py2 = fitsRow ? py : Math.min(ch - pillH - 2, py + pillH + 2);
    drawPill(label, px, py, pillW, pillH, stroke, '#ffffff');
    drawPill(cnLabel, px2, py2, pillWCn, pillH, 'rgba(17,24,12,0.78)', stroke);
  });

  /* 2026-11-26：识别到病虫害时，把带框那一帧钉在实时画面角落（定格态由大屏负责） */
  if (!shot) pinEvidence(det);
}

/* ── 2026-11-26：识别证据图 ─────────────────────────────────────────
   需求：「识别病虫的画面要保存在这块图面上」。做法是把 img 当前帧 + camCanvas
   上的矢量框合成一张小图，钉在 #camEvidence 里；框消失后保留最近一次
   （否则一闪就没了，答辩/报告截不到）。
   限流：900ms 内最多合成一次，不把 350ms 轮询拖卡。 */
let EVIDENCE_TS = 0;
let EVIDENCE_URL = '';

function pinEvidence(det, force){
  const box = $('camEvidence');
  const img = $('camImg');
  const cv = $('camCanvas');
  if (!box || !img || !cv) return;
  const boxes = Array.isArray(det && det.boxes) ? det.boxes : [];
  if (!boxes.length) return;                    /* 没检出就保留上一张 */
  const now = Date.now();
  if (!force && now - EVIDENCE_TS < 900) return;
  const nw = img.naturalWidth, nh = img.naturalHeight;
  if (!nw || !nh) return;
  /* 2026-11-27：证据图不再整帧缩略，改为裁剪到最优目标框（留 22% 边距），
     让整块证据画面就是这个病虫；并加黑帧保护——合成结果几乎全黑
     （画布未运行 / 帧未就绪的空帧）时不更新，保留上一张有效证据。 */
  const cl = (v, a, b) => Math.min(b, Math.max(a, v));
  const confs0 = Array.isArray(det.confs) ? det.confs : [];
  let bi = -1, bScore = -1;
  boxes.forEach((bx, i) => {
    if (!Array.isArray(bx)) return;
    const sc = Number(confs0[i]) || 0;
    const ar = bx.length >= 5
      ? Math.abs(Number(bx[3]) * Number(bx[4]))
      : Math.abs((Number(bx[2]) - Number(bx[0])) * (Number(bx[3]) - Number(bx[1])));
    const score = sc * 1000 + ar;
    if (score > bScore){ bScore = score; bi = i; }
  });
  const bb = bi >= 0 ? boxes[bi] : null;
  let nx1 = 0, ny1 = 0, nx2 = 1, ny2 = 1, bx1 = null, by1 = null, bx2 = null, by2 = null;
  if (bb){
    if (bb.length >= 5){
      const cx0 = Number(bb[1]), cy0 = Number(bb[2]), bw0 = Number(bb[3]), bh0 = Number(bb[4]);
      bx1 = cx0 - bw0 / 2; by1 = cy0 - bh0 / 2; bx2 = cx0 + bw0 / 2; by2 = cy0 + bh0 / 2;
    } else {
      bx1 = Number(bb[0]); by1 = Number(bb[1]); bx2 = Number(bb[2]); by2 = Number(bb[3]);
    }
    const M = 0.22;
    nx1 = cl(bx1 - (bx2 - bx1) * M, 0, 1);
    ny1 = cl(by1 - (by2 - by1) * M, 0, 1);
    nx2 = cl(bx2 + (bx2 - bx1) * M, 0, 1);
    ny2 = cl(by2 + (by2 - by1) * M, 0, 1);
    if (nx2 - nx1 < 0.05 || ny2 - ny1 < 0.05){ nx1 = 0; ny1 = 0; nx2 = 1; ny2 = 1; bx1 = null; }
  }
  const sx = nx1 * nw, sy = ny1 * nh;
  const sw = Math.max(8, (nx2 - nx1) * nw), sh = Math.max(8, (ny2 - ny1) * nh);
  const W = 480;
  const H = Math.max(1, Math.round(W * sh / sw));
  const c = document.createElement('canvas');
  c.width = W; c.height = H;
  const ctx = c.getContext('2d');
  if (!ctx) return;
  try{
    ctx.drawImage(img, sx, sy, sw, sh, 0, 0, W, H);
    if (bb && bx1 != null){
      /* 在裁剪画面上重画检测框 + 英文类名标签（证据图自包含，不依赖主画布） */
      const rw = W / (nx2 - nx1), rh = H / (ny2 - ny1);
      const X1 = (bx1 - nx1) * rw, Y1 = (by1 - ny1) * rh;
      const X2 = (bx2 - nx1) * rw, Y2 = (by2 - ny1) * rh;
      const names0 = Array.isArray(det.class_names) ? det.class_names : [];
      const boxCls0 = Array.isArray(det.box_classes) ? det.box_classes : [];
      const cid0 = boxCls0[bi] != null ? Number(boxCls0[bi]) : (bb.length >= 5 ? Number(bb[0]) : 0);
      const rawName0 = names0[cid0] != null ? String(names0[cid0]) : ('class_' + cid0);
      const cf0 = confs0[bi] != null ? (' ' + Math.round(Number(confs0[bi]) * 100) + '%') : '';
      ctx.font = '600 13px "HarmonyOS Sans SC","Microsoft YaHei",system-ui,sans-serif';
      ctx.textBaseline = 'middle';
      ctx.lineWidth = 2.4;
      ctx.strokeStyle = '#f59e0b';
      ctx.strokeRect(X1, Y1, X2 - X1, Y2 - Y1);
      const label0 = rawName0 + cf0;
      const tw0 = Math.ceil(ctx.measureText(label0).width);
      const pw0 = tw0 + 12, ph0 = 22;
      const px0 = cl(X1, 2, Math.max(2, W - pw0 - 2));
      const py0 = Y1 >= ph0 + 4 ? (Y1 - ph0 - 2) : Math.min(H - ph0 - 2, Y1 + 2);
      ctx.fillStyle = '#f59e0b';
      if (ctx.roundRect){ ctx.beginPath(); ctx.roundRect(px0, py0, pw0, ph0, 5); ctx.fill(); }
      else ctx.fillRect(px0, py0, pw0, ph0);
      ctx.fillStyle = '#ffffff';
      ctx.fillText(label0, px0 + 6, py0 + ph0 / 2 + 0.5);
    }
  } catch (e) { return; }                       /* 跨域/无帧时跳过，不影响主流程 */
  /* 黑帧保护：网格采样亮度，几乎全黑视为空帧，不更新（保留上一张有效证据） */
  try{
    const gd = ctx.getImageData(0, 0, W, H).data;
    let sum = 0, cnt = 0;
    const step = 4 * 16;                          /* 每 16 个像素采 1 个 */
    for (let i = 0; i + 2 < gd.length; i += step){ sum += gd[i] + gd[i + 1] + gd[i + 2]; cnt++; }
    if (cnt && sum / (cnt * 3) < 12) return;
  } catch (e) {}
  let url = '';
  try { url = c.toDataURL('image/jpeg', 0.82); } catch (e) { return; }
  if (!url) return;
  EVIDENCE_TS = now;
  EVIDENCE_URL = url;
  const ei = $('camEvidenceImg');
  if (ei) ei.src = url;
  setText('camEvidenceMeta', '识别 ' + boxes.length + ' 处 · ' + new Date().toTimeString().slice(0, 8));
  box.hidden = false;
}

/* 实时检测轮询：比 /api/state 快（350ms），定格期间暂停 */
function startDetPoll(){
  if (window.__hemouDetTimer) return;
  let busy = false;
  window.__hemouDetTimer = setInterval(async () => {
    if (busy || document.hidden || !LIVE) return;
    if (STAGE_SHOT) return;
    const cam = STATE && STATE.camera;
    if (!cam || !cam.online || !cam.detection || !cam.detection.enabled) return;
    busy = true;
    try {
      const r = await fetchJSON('/api/detection/latest', 1200);
      if (STAGE_SHOT) return;
      if (r && r.ok && r.detection){
        STATE.detection = r.detection;
        if (STATE.camera) STATE.camera.detection = r.detection;
        renderPestInfo(r.detection);
        drawCamOverlay();
      }
    } finally {
      busy = false;
    }
  }, 350);
}

function renderDetect(d){
  const detLive = d.detection || (d.camera && d.camera.detection) || {};
  const shot = STAGE_SHOT;
  const det = (shot && !shot.pending) ? (shot.det || {}) : detLive;
  const tr = d.triage || {};
  const pest = d.pest || {};

  let g = (tr.overall && tr.overall.grade) ?? 0;
  let gLabel = (tr.overall && tr.overall.label) || '--';
  let gRoutes = (tr.routes || []).join('；') || '等待识别结果…';
  if (shot && !shot.pending){
    const sg = stageGradeOf(det);
    g = sg.grade;
    gLabel = sg.label;
    gRoutes = sg.route;
  }
  const ring = $('gradeRing');
  ring.className = 'grade-ring' + (g ? ' g-' + Math.min(3, g) : ' g-0');
  setText('gradeNum', g);
  setText('gradeLabel', gLabel);
  setText('gradeRoutes', gRoutes);

  setText('pestCount', fmt(pest.count, 1));
  setText('pestRange', '区间 ' + fmt(pest.count_low, 1) + ' ~ ' + fmt(pest.count_high, 1));
  setText('pestArea', fmt(pest.area_pct, 1));
  setText('detConf', det.conf ?? '--');
  setText('pestSource', shot ? (shot.kind === 'upload' ? '上传定格' : '拍照定格')
    : (pest.source === 'vision' ? '视觉优先' : (pest.source || '--')));


  const on = !!(d.camera && d.camera.online);
  const fps = d.camera && d.camera.fps || 0;
  setText('camCardTitle', shot ? (shot.kind === 'upload' ? '定格画面 · 上传识别' : '定格画面 · 拍照识别') : '实时画面');
  setText('camFps', on ? (fps + ' fps · ' + d.camera.width + '×' + d.camera.height) : '未开启');
  setText('detMeta', (shot ? '定格推理 ' : '推理 ') + fmt(det.infer_ms, 1) + ' ms/帧 · 实时框选 '
    + (detLive.enabled ? '开' : '关'));

  const st = $('detState');
  if (shot){
    st.textContent = (shot.kind === 'upload' ? '上传定格 · ' : '拍照定格 · ') + fmt(det.infer_ms, 1) + ' ms';
    st.className = 'badge badge-warn';
  } else {
    st.textContent = detLive.enabled ? ('实时检测开 · ' + fmt(detLive.infer_ms, 1) + ' ms/帧') : '实时检测关';
    st.className = 'badge ' + (detLive.enabled ? 'badge-ok' : 'badge-mute');
  }
  const db = $('btnDetect');
  if (db) db.setAttribute('aria-pressed', detLive.enabled ? 'true' : 'false');
  const mb = $('btnMask');
  if (mb) mb.setAttribute('aria-pressed', maskOn ? 'true' : 'false');

  const hudTags = [];
  if (shot){
    const nBox = Array.isArray(det.boxes) ? det.boxes.length : 0;
    hudTags.push('<span class="badge badge-warn">' + (shot.kind === 'upload' ? '上传定格' : '拍照定格')
      + ' ' + (shot.ts || '') + '</span>');
    hudTags.push('<span class="badge badge-info">检出 ' + nBox + ' 处</span>');
  } else {
    hudTags.push('<span class="badge badge-mute">掩码叠加</span>');
    hudTags.push(on ? '<span class="badge badge-ok">LIVE</span>' : '<span class="badge badge-mute">SNAPSHOT</span>');
  }
  if (maskOn) hudTags.push('<span class="badge badge-mute">分割掩码</span>');
  setHTMLIfChanged($('camHud'), hudTags.join(''));

  renderPestInfo(det);
  drawCamOverlay();
}


/* 摄像头右侧：当前虫害/病害 + 占比 + 特征 + 多发季节 + 建议 */
function renderPestInfo(det){
  /* 2026-11-24：拍过照就锁定拍照那一帧的识别结果（否则 2 秒一次的状态刷新会把它冲掉） */
  if (PI_SHOT && PI_SHOT.det) det = PI_SHOT.det;
  const pc = det.per_class || {};
  const pa = det.per_class_area || {};
  const keys = Object.keys(pc);
  const labelOf = (k) => (CLS_INFO[k] && CLS_INFO[k].cn) || k;
  setText('piMeta', det.enabled ? ('检测开 · ' + fmt(det.infer_ms, 1) + ' ms/帧') : '检测关');

  if (!keys.length){
    PI_PICK = null;
    setText('piName', '未检出');
    setText('piSub', '当前帧没有识别到病虫害目标');
    setText('piLevel', '等待');
    $('piLevel').className = 'badge badge-mute';
    setText('piArea', '--');
    $('piBar').style.width = '0%';
    setText('piFeature', '当前帧尚未识别到目标，可调整检测置信度或检查摄像头画面。');
    setText('piSeason', '--');
    setText('piAdvice', '保持监测，等待下一帧识别结果。');
    setHTMLIfChanged($('piChips'), '');
    return;
  }

  if (!PI_PICK || !keys.includes(PI_PICK)){
    PI_PICK = keys.reduce((a, k) => (pc[k] > pc[a] ? k : a), keys[0]);
  }
  const info = CLS_INFO[PI_PICK] || {
    desc: '该类别由当前 YOLO 模型识别，暂无内置说明，请结合田间症状复核。',
    advice: '建议人工复核识别结果，确认后再决定是否处置。'
  };
  const area = pa[PI_PICK];
  const areaTxt = area != null ? fmt(area, 1) + '%' : '--';
  setText('piName', labelOf(PI_PICK));
  setText('piSub', '本帧最高置信度 ' + (det.max_conf != null ? (Number(det.max_conf) * 100).toFixed(1) + '%' : '--')
    + ' · 检出 ' + fmt(pc[PI_PICK], 0) + ' 处');
  setText('piArea', areaTxt);
  const bar = $('piBar');
  bar.style.width = clamp(Number(area) || 0, 0, 100) + '%';
  bar.style.background = area >= 15 ? 'var(--bad)' : area >= 5 ? 'var(--warn)' : 'var(--accent)';
  setText('piLevel', area >= 15 ? '重度' : area >= 5 ? '中度' : '轻度');
  $('piLevel').className = 'badge ' + (area >= 15 ? 'badge-bad' : area >= 5 ? 'badge-warn' : 'badge-ok');
  setText('piFeature', info.desc);
  setText('piSeason', PEST_SEASON[PI_PICK] || '—');
  setText('piAdvice', info.advice);
  setHTMLIfChanged($('piChips'), keys.map((k) =>
    '<button class="pi-chip' + (k === PI_PICK ? ' on' : '') + '" data-pi="' + esc(k) + '">'
    + esc(labelOf(k)) + '</button>').join(''));
}


/* ══════════════════════════════════════════════════════════════
   4. 渲染：研判
   ══════════════════════════════════════════════════════════════ */
/* 自动托管：推荐方案变化时自动下发；首次开启只记录基线，不立刻动作 */
function autoCustodyCheck(dec){
  if (!AUTO_CUSTODY) return;
  const rec = (dec.plans || []).find((p) => p.recommended && !p.excluded);
  if (!rec) return;
  if (AUTO_LAST_KEY === rec.key) return;
  const first = !AUTO_PRIMED;
  AUTO_LAST_KEY = rec.key;
  AUTO_PRIMED = true;
  if (first) return;
  postJSON('/api/confirm', { plan: rec.key, duration_s: null }, 20000).then((r) => {
    toast(r.ok ? ('自动托管已执行：' + rec.name) : ('自动托管下发失败：' + (r.msg || '')), r.ok ? 'ok' : 'warn');
    if (r.ok) refreshState();
  });
}


/* 按 /api/state 的决策数据复算红线（与 app.py execute_plan 的判定保持一致） */
function rxRedlineOf(a){
  const dec = (STATE && STATE.decision) || {};
  const sev = dec.severity || {};
  const params = (STATE && STATE.params) || {};
  const safety = (STATE && STATE.safety) || {};
  const plan = String(a.plan || '').toLowerCase();
  /* 2026-11-24：不能写 a.target || a.relay_name —— target='relay-02' 有值就短路了，
     永远看不到 relay_name 里的「农药喷灌」。必须把四个字段拼起来一起匹配。 */
  const name = [a.target, a.relay_name, a.name, a.label, a.plan].filter(Boolean).join(' ');
  const isSpray = plan === 'spray' || plan === 'bio'
    || /化学|农药|喷药|施药|喷粉/.test(name);
  /* 注意：不能把「喷灌」当化学关键词 —— 土壤喷灌/玉米喷灌 是灌溉，
     2026-11-24 实测拿 /喷灌/ 匹配把 water 方案误判成红线拦截。 */
  if (isSpray){
    const minGrade = Number((params.severity || {}).spray_min_grade != null
      ? params.severity.spray_min_grade : 2);
    const g = (sev.grade == null) ? null : Number(sev.grade);
    if (g != null && g < minGrade){
      return { blocked: true, reason: '当前 ' + (sev.label || (g + ' 级'))
        + '，低于化学防治门槛 ' + minGrade + ' 级，红线禁止喷药' };
    }
    const rain = Number(dec.rain_next_h || 0);
    const limit = Number(safety.rain_block_spray_next_h != null ? safety.rain_block_spray_next_h : 6);
    if (rain >= limit){
      return { blocked: true, reason: '未来 ' + rain + ' 小时内有降雨，红线禁止喷药' };
    }
  }
  return { blocked: false, reason: '' };
}


function rxBadge(a){
  const rl = rxRedlineOf(a);
  let st = a.state || (a.executable === false ? 'blocked' : 'ready');
  const plan = String(a.plan || '').toLowerCase();
  if (st === 'ready' && plan && RX_PLAN_OK.indexOf(plan) < 0) st = 'unmapped';
  if (rl.blocked) st = 'redline';
  const cls = st === 'ready' ? 'badge-ok'
    : (st === 'blocked' || st === 'unmapped' || st === 'redline') ? 'badge-warn' : 'badge-mute';
  let reason = rl.reason || a.state_note || '';
  if (st === 'unmapped' && !rl.reason){
    reason = '后端不支持该方案类型（plan=' + (a.plan || '空') + '），下发会被拒绝';
  }
  return { st: st, cls: cls, text: RX_STATE_LABEL[st] || '待确认', reason: reason };
}
                 /* 最近一次渲染参数，知悉/撤销后按它重绘 */

function rxCountStates(acts){
  let ready = 0, blocked = 0, hold = 0;
  (acts || []).forEach((a) => {
    const st = rxBadge(a).st;      /* 2026-11-24：用复算后的状态，红线拦截计入 blocked */
    if (st === 'ready') ready++;
    else if (st === 'blocked' || st === 'unmapped' || st === 'redline') blocked++;
    else hold++;
  });
  return { ready: ready, blocked: blocked, hold: hold, total: (acts || []).length };
}


function rxRowHtml(a, i){
  const bd = rxBadge(a);
  const key = (a.plan || ('a' + i)) + ':' + (a.seq || (i + 1));
  const st = RX_ROW_ST[key] || 'pending';
  const name = a.target || a.relay_name || a.plan || '—';
  const dur = a.duration_s ? ('≈ ' + fmt(a.duration_s / 60, 0) + ' 分钟')
    : (a.recommended_duration_s ? ('≈ ' + Math.round(Number(a.recommended_duration_s) / 60) + ' 分钟') : '');
  // 2026-11-24：红线拦截优先显示拦截原因，否则 note 会写着「已接线，MQTT QoS1 可下发」
  const note = (bd.st === 'redline' && bd.reason) ? bd.reason : (a.state_note || a.reason || '');
  const seq = a.seq || (i + 1);
  let sb = '';
  if (st === 'confirmed') sb = '<span class="badge badge-ok">✓ 已确认</span>';
  if (st === 'acked') sb = '<span class="badge badge-mute">知悉</span>';
  let btns = '';
  if (st === 'pending'){
    if (bd.st === 'ready'){
      btns = '<button class="btn btn-accent btn-sm" data-rxact="confirm" data-key="' + esc(key) + '">确认执行</button>'
        + '<button class="btn btn-ghost btn-sm" data-rxact="ack" data-key="' + esc(key) + '">知悉</button>';
    } else {
      btns = '<button class="btn btn-ghost btn-sm" data-rxact="ack" data-key="' + esc(key) + '">知悉</button>';
    }
  } else {
    btns = '<button class="btn btn-ghost btn-sm" data-rxact="undo" data-key="' + esc(key) + '">撤销</button>';
  }
  return '<div class="rrow' + (st === 'acked' ? ' done' : '') + '">'
    + '<div class="r-top"><span class="r-num">' + seq + '</span><b>' + esc(name) + '</b>'
    + '<span class="badge ' + bd.cls + '">' + bd.text + '</span>' + sb
    + (dur ? '<span class="r-val">' + esc(dur) + '</span>' : '')
    + '</div>'
    + (note ? '<p class="r-note" title="' + esc(note) + '">' + esc(note) + '</p>' : '')
    + '<div class="r-acts">' + btns + '</div></div>';
}


function rxPanel(rx, source, ctx){
  const report = rx.report || {};
  const acts = rx.actions || [];
  const c = rxCountStates(acts);
  window.__RX_RAW = rx;
  window.__RX_ACTS = acts;
  RX_LAST = { rx: rx, source: source, ctx: ctx };

  /* 来源胶囊 + tooltip（点击 = 重新生成） */
  const srcEl = $('rxSource');
  if (srcEl) srcEl.className = 'rx-src ' + (source === 'llm' ? 'llm' : 'rule');
  const rxModel = rx.model || report.model || '';
  setText('rxSource', source === 'llm'
    ? ('✦ 大模型' + (rxModel ? (' · ' + rxModel) : ''))
    : '⚡ 规则引擎 · 已降级');
  setText('rxSrcTip', source === 'llm'
    ? ('模型：' + (rxModel || '未回报模型名') + (rx.elapsed_s ? (' · 耗时 ' + fmt(rx.elapsed_s, 1) + ' s') : '') + '。点击胶囊可重新生成。')
    : '大模型不可用或超时，已自动降级规则引擎；阈值与红线与模型一致。点击胶囊可重新生成。');

  const att = report.attention || rx.attention || '';
  const at = $('rxAttention');
  at.textContent = att;
  at.className = 'badge ' + (/需处置|紧急/.test(att) ? 'badge-warn' : 'badge-ok');
  at.hidden = !att;

  setText('rxMeta', rx.gen_ts ? ('生成 ' + rx.gen_ts) : (rx.elapsed_s ? ('耗时 ' + fmt(rx.elapsed_s, 1) + ' 秒') : '--'));
  const pdi = ctx && ctx.dec && ctx.dec.pdi;
  const pdiV = pdi && (pdi.score != null ? pdi.score : pdi.value);
  setText('rxPdi', pdiV != null ? ('PDI ' + fmt(pdiV, 1)) : '');
  $('rxPdiDot').style.display = pdiV != null ? '' : 'none';

  setText('rxHeadline', (report.headline && report.headline.crop) || (STATE.plot && STATE.plot.crop) || rx.crop || '玉米');

  const gtext = report.guidance || rx.guidance || rx.summary
    || '本次未返回结论，可按下列动作逐条处置；采纳后经 MQTT 下发，未接线设备只留记录。';
  const gd = $('rxGuidance');
  if (gd) gd.title = gtext;
  setText('rxGuidance', gtext);

  /* 2026-11-24：关键指标胶囊 —— 模型/规则引擎都给了 metrics，但旧渲染整块丢掉了 */
  const mets = Array.isArray(report.metrics) ? report.metrics : [];
  const mw = $('rxMetricsWrap');
  if (mw){
    if (mets.length){
      setHTMLIfChanged($('rxMetrics'), mets.map((m) => {
        const v = String(m.value == null ? '' : m.value);
        const short = v.length > 26 ? (v.slice(0, 26) + '…') : v;
        return '<span class="rx-metric" title="' + esc((m.label || '') + '：' + v) + '"><span>'
          + esc(m.label || '') + '</span><b>' + esc(short) + '</b></span>';
      }).join(''));
      mw.hidden = false;
    } else { mw.hidden = true; setHTMLIfChanged($('rxMetrics'), ''); }
  }

  /* 2026-11-24：分维度研判（墒情 / 微气象 / 病虫害分流）—— 默认只展开第一节，避免右栏被撑爆 */
  const secs = Array.isArray(report.sections) ? report.sections : [];
  const sw = $('rxSectionsWrap');
  if (sw){
    if (secs.length){
      setHTMLIfChanged($('rxSections'), secs.map((sec, i) =>
        '<details class="rx-sec"' + (i === 0 ? ' open' : '') + '>'
        + '<summary>' + esc(sec.title || ('研判 ' + (i + 1)))
        + (sec.tag ? '<span class="sec-tag">' + esc(sec.tag) + '</span>' : '')
        + '</summary><p>' + esc(sec.text || '') + '</p></details>').join(''));
      sw.hidden = false;
    } else { sw.hidden = true; setHTMLIfChanged($('rxSections'), ''); }
  }

  setText('rxListCnt', acts.length ? (acts.length + ' 条 · 可逐条处置') : '暂无动作项');
  setHTMLIfChanged($('rxList'), acts.length ? acts.map((a, i) => rxRowHtml(a, i)).join('')
    : '<div class="rx-empty">这条建议没有动作项</div>');

  /* 一键执行：有「可下发」且尚未执行的动作时，结论下方直接给主行动按钮 */
  const readyTodo = [];
  const redlineActs = [];
  acts.forEach((a, i) => {
    const bd = rxBadge(a);
    if (bd.st === 'redline'){ redlineActs.push({ a: a, reason: bd.reason }); return; }
    if (bd.st !== 'ready') return;
    const key = (a.plan || ('a' + i)) + ':' + (a.seq || (i + 1));
    if (RX_ROW_ST[key] === 'confirmed') return;
    readyTodo.push({ a: a, key: key });
  });
  const qe = $('btnQuickExec');
  if (qe){
    if (readyTodo.length){
      qe.hidden = false; qe.disabled = false;
      const names = readyTodo.map((x) => x.a.target || x.a.relay_name || x.a.plan).filter(Boolean);
      qe.textContent = '⚡ 一键执行 · ' + readyTodo.length + ' 项（'
        + names.slice(0, 2).join(' + ') + (names.length > 2 ? ' 等' : '') + '）';
      qe.title = '一次性下发本报告所有「可下发」动作（如喷灌、开杀虫灯）';
    } else if (redlineActs.length){
      /* 2026-11-24：全部被红线拦下时不再隐藏按钮 —— 明说为什么不能执行 */
      qe.hidden = false; qe.disabled = true;
      qe.textContent = '⚡ 一键执行 · ' + redlineActs.length + ' 项全部被红线拦截';
      qe.title = redlineActs.map((x) => (x.a.target || x.a.relay_name || x.a.plan)
        + '：' + x.reason).join('\n');
    } else {
      qe.hidden = true; qe.disabled = false;
      /* 2026-11-24：空态必须把文案/标题一并清掉，否则会残留上次的
         「N 项全部被红线拦截」，按钮却看不见，非常迷惑。 */
      qe.textContent = '⚡ 一键执行建议动作';
      qe.title = '一次性下发本报告所有「可下发」动作（如喷灌、开杀虫灯）';
    }
  }


  /* 决策依据（2026-11-24 去重）：先摆报告里的关键指标（有数可查），
     再补动作理由——但动作行下面已经写着同一句话的就不重复列了。 */
  const basis = [];
  mets.slice(0, 4).forEach((m) => {
    if (m && m.label) basis.push([m.label, String(m.value == null ? '' : m.value)]);
  });
  (acts || []).forEach((a) => {
    const t = String(a.reason || '').trim();
    const shownInRow = String(a.state_note || a.reason || '').trim();
    if (!t || shownInRow === t) return;      /* 动作行里已显示同一句 → 跳过 */
    if (!basis.some((b) => b[1] === t)) basis.push([a.target || a.relay_name || a.plan || '动作', t]);
  });
  setHTMLIfChanged($('rxBasis'), basis.slice(0, 6).map((b) =>
    '<div class="bi"><b>' + esc(b[0]) + '</b>：' + esc(b[1]) + '</div>').join(''));
  $('rxBasisWrap').style.display = basis.length ? '' : 'none';

  /* 待决定框：当前选中 + 统计芯片 + 采纳/驳回 + 执行预览 */
  const best = (ctx && ctx.selPlan) || null;
  const bestName = rx.best_name || (best && best.name) || '--';
  setText('rxPick', '当前选中：' + bestName);
  $('rxRecTag').hidden = !((best && best.recommended) || rx.recommended);
  setText('rxSummary', rx.summary || (best && best.blocked)
    || '按当前约束评估完成；采纳后经 MQTT 下发可执行动作，未接线设备只写留痕。');
  setHTMLIfChanged($('rxStats'),
    '<span class="stat">可下发 <b>' + c.ready + '</b></span>'
    + '<span class="stat">拦截 <b>' + c.blocked + '</b></span>'
    + '<span class="stat">仅留档 <b>' + c.hold + '</b></span>');
  const acceptBtn = $('btnAccept');
  const excluded = !!(best && best.excluded);
  acceptBtn.textContent = excluded
    ? '当前方案被约束排除'
    : (c.ready ? ('采纳并执行 · ' + c.ready + ' 项') : '采纳结论 · 仅留档');
  acceptBtn.disabled = excluded;
  acceptBtn.title = excluded
    ? ('该方案当前被约束排除：' + ((best && best.blocked) || '约束不满足'))
    : (c.ready ? '经 MQTT 下发可执行动作' : '本次没有可下发动作，采纳后只写入决策留痕');

  setHTMLIfChanged($('rxPrevList'), acts.map((a, i) => {
    const bd = rxBadge(a);
    return '<div class="ei"><span>' + (a.seq || (i + 1)) + '.</span>'
      + '<span class="nm">' + esc(a.target || a.relay_name || a.plan || '—') + '</span>'
      + '<span class="badge ' + bd.cls + '">' + bd.text + '</span></div>';
  }).join(''));
  $('rxPrev').hidden = !acts.length;
}


function renderDecision(d){
  const dec = d.decision || {};

  setText('decMeta', (dec.severity && dec.severity.label || '--') + ' · 置信度 ' + (dec.confidence || '--'));
  /* 2026-11-23：决策依据卡已删除，dec* 字段不再渲染 */

  /* 2026-11-23：防控方案比对卡已删除，不再渲染四方案卡；
     方案数据仍保留，用于下方处方摘要（当前选中/推荐方案）与自动托管判定 */
  const plans = dec.plans || [];
  plans.forEach((p, i) => { p.__k = p.key || ('plan-' + i); });
  const recommend = plans.find((p) => p.recommended);
  let selKey = SELECTED_PLAN;
  if (!selKey || !plans.some((p) => p.__k === selKey)) selKey = recommend ? recommend.__k : (plans[0] && plans[0].__k);
  const selPlan = plans.find((p) => p.__k === selKey) || null;
  autoCustodyCheck(dec);
  /* 有「待处理处方」时，卡片由 renderPrescription 绘制，轮询不再覆盖 */
  if (window.__RX_ACTIVE) return;

  /* 处方摘要（2026-11-23 v2：统一走 rxPanel 按 demo 结构渲染） */
  const rx = d.prescription || {};
  rxPanel(rx, rx.source === 'llm' ? 'llm' : 'rule', { dec: dec, selPlan: selPlan });
}


/* ══════════════════════════════════════════════════════════════
   5. 渲染：执行
   ══════════════════════════════════════════════════════════════ */
function fmtRemain(s){
  if (!s) return '—';
  const m = Math.floor(s / 60), ss = s % 60;
  return m + ' 分 ' + String(ss).padStart(2, '0') + ' 秒';
}

function apPanelHtml(){
  const ap = STATE.autopilot || {};
  const rules = ap.rules || [];
  if (!rules.length) return '';
  const activeN = rules.filter((r) => r.active).length;
  const rows = rules.map((r) =>
    '<div class="ap-rule' + (r.active ? ' on' : '') + (r.enabled ? '' : ' off') + '">'
    + '<i class="ap-dot"></i>'
    + '<span class="ap-nm" title="' + (r.name || '') + '">' + (r.name || r.id) + '</span>'
    + '<span class="ap-lvtag">' + (r.level_cn || '') + '</span>'
    + '<button class="ap-tog" data-rule-toggle="' + r.id + '" data-rule-on="' + (r.enabled ? '1' : '0')
    + '">' + (r.enabled ? '禁用' : '启用') + '</button></div>').join('');
  const evs = (ap.events || []).slice(-6).reverse().map((e) =>
    '<div class="ap-ev' + (e.kind === 'blocked' ? ' warn' : '') + '">'
    + (e.ts || '') + ' · <b>' + (e.name || e.rule || '') + '</b> · '
    + (AP_KIND_CN[e.kind] || e.kind || '') + (e.detail ? ' · ' + e.detail : '') + '</div>').join('');
  return '<div class="ap-panel">'
    + '<div class="ap-head"><b>规则引擎 · ' + AUTO_MODE_CN[AUTO_MODE] + '</b>'
    + '<span>' + activeN + ' / ' + rules.length + ' 条生效</span></div>'
    + '<div class="ap-rules">' + rows + '</div>'
    + (evs ? '<div class="ap-events">' + evs + '</div>' : '')
    + '</div>';
}
   /* 最近一条托管事件签名：状态轮询里用于去重弹提示 */

/* 执行层 KPI（移植自 v4.0 computeMultiSourceEval，只取 loop-bar 需要的五项） */
function computeExecEval(d){
  const env = (d && d.env) || {};
  const num = (v, dflt) => (v == null || v === '' || isNaN(Number(v))) ? dflt : Number(v);
  const fertKg = env.fert_kg != null ? num(env.fert_kg, 0)
    : (env.fert_weight != null ? +(num(env.fert_weight, 0) / 1000).toFixed(2) : 0);
  const waterTemp = num(env.water_temp, NaN);
  return {
    pumpRpm: num(env.pump_rpm, 0),
    fertKg: fertKg,
    gatePos: num(env.gate_pos, 0),
    waterTemp: waterTemp,
    chillPumpWarn: isFinite(waterTemp) && waterTemp < 12.0,
    estop: num(env.estop, 0) >= 1,
    locks: {}
  };
}

function renderActuators(d, ev){
  ev = ev || computeExecEval(d);
  if ($('estopBanner')) $('estopBanner').hidden = !ev.estop;
  const pf = d.platform || { relays: [] };
  const relays = Array.isArray(pf.relays) ? pf.relays : [];
  const il = pf.interlock || {};
  const soil = d.env && d.env.soil_moisture;


  /* 执行区改成「按画布器件生成」：
     画布上有什么器件就出什么卡；接了继电器通道的给开关，其余（电源/传感器/网络）只展示 + 仅监测 */
  const devList = Array.isArray(pf.devices) ? pf.devices : [];
  const devBase = (n) => String(n || '')
    .replace(/\s*×\s*\d+\s*$/, '')          // 合并后的「喷灌 ×2」→「喷灌」
    .replace(/\s*\(\s*\d+\s*\)\s*$/, '')  // 继电器绑定的「灯光(1)」→「灯光」
    .trim();
  const SENSOR_VAL = {
    '空气温度模拟器': ['temp', '℃', 1],
    '空气湿度模拟器': ['humidity', '%', 1],
    '温度模拟器': ['temp', '℃', 1],
    '湿度模拟器': ['humidity', '%', 1],
    '土壤温度模拟器': ['soil_temp', '℃', 1],
    '土壤湿度模拟器': ['soil_moisture', '%', 1],
    '光照度模拟器': ['light', 'lx', 0],
    'CO2浓度模拟器': ['co2', 'ppm', 0],
    /* 2026-11-21：画布另外 5 路模拟器上链；第 4 位=1 表示开关量（有/无） */
    'PH值模拟器': ['ph', 'pH', 1],
    '氨氮模拟器': ['nh3', 'ppm', 1],
    '大气压力模拟器': ['pressure', 'kPa', 1],
    '火焰模拟器': ['flame', '', 0, 1],
    '红外热感模拟器': ['infrared', '', 0, 1]
  };
  /* 顶部环境区（env-grid）已实时展示的 6 项——仅监测列表不再重复出卡 */
  const ENV_TOP_FIELDS = { temp: 1, humidity: 1, soil_temp: 1, soil_moisture: 1, light: 1, co2: 1 };
  const envV = d.env || {};
  const used = {};

  /* 控制区：按画布继电器生成简洁行卡（名称 + 状态 + 开关），不再一张卡堆时长/回执 */
  const ctlRelays = relays.filter((r) => r.wired || r.plan);
  const durMin = (r) => {
    const v = DUR_PICK[String(r.id)];
    return (v === undefined || v === null || v === '') ? 10 : Number(v);
  };
  const relayRow = (r) => {
    const rid = String(r.id), on = !!r.on;
    const rawName = r.device || String(r.name || '').replace(/（.*?）/g, '') || ('通道 ' + rid);
    const name = RELAY_DISPLAY[rawName] || rawName;
    const state = on ? '运行中' : (r.wired ? '已关闭' : '仅记录');
    const meta = ['#' + rid, r.wired ? 'MQTT QoS1' : '未接线'];
    if (on && r.remaining_s != null) meta.push('剩余 ' + fmtRemain(r.remaining_s));
    return '<div class="relay-row' + (on ? ' on' : '') + '">'
      + '<div class="relay-row-main"><div class="relay-row-name">' + esc(name) + '</div>'
      + '<div class="relay-row-sub"><span class="' + (on ? 'ok' : '') + '">' + esc(state) + '</span>'
      + ' · ' + esc(meta.join(' · ')) + '</div></div>'
      + '<label class="relay-dur" title="运行时长（分钟），0 = 持续运行">'
      + '<input type="number" min="0" step="1" value="' + durMin(r) + '" data-dur-input="' + rid + '">'
      + '<span>分</span></label>'
      + '<button class="switch' + (on ? ' on' : '') + '" data-toggle="1" data-relay="' + rid
      + '" role="switch" aria-checked="' + (on ? 'true' : 'false') + '" title="' + (on ? '关闭' : '开启') + '"><i></i></button>'
      + '</div>';
  };
  /* 画布上还有大量「执行器 / 设备」不在四路继电器里，也要作为执行层展示；
     有继电器的给开关，输入类器件不给开关；插座与其执行端视为同一控制点 */
  const relayNames = new Set(relays.map((r) => devBase(r.device || r.name)));
  const parentCovered = (name) => Object.entries(EXEC_PAIRS).some(([parent, end]) =>
    name === parent && relayNames.has(end));
  const extras = devList.filter((dev) => {
    if (!['执行器', '设备'].includes(dev.type)) return false;
    if (/继电器|电源|网关|采集器|协调器|传感器|模拟器/.test(dev.name)) return false;
    if (EXTRA_SKIP_RE.test(dev.name)) return false;
    if (parentCovered(dev.name)) return false;
    const base = devBase(dev.name);
    return !relayNames.has(base);
  });
  const inputRow = (dev) => '<div class="relay-row">'
    + '<div class="relay-row-main"><div class="relay-row-name">' + esc(dev.name) + '</div>'
    + '<div class="relay-row-sub">输入设备 · 不下发 · 状态在感知层</div></div>'
    + '<span class="badge badge-mute">输入</span></div>';
  const extraRow = (dev) => '<div class="relay-row">'
    + '<div class="relay-row-main"><div class="relay-row-name">' + esc(dev.name) + '</div>'
    + '<div class="relay-row-sub">未接线 · ' + esc(dev.type || '设备') + ' · 仅展示</div></div>'
    + '<button class="switch" disabled title="画布上未接控制通道"><i></i></button></div>';

  const inputExtras = extras.filter((d) => INPUT_DEV_RE.test(d.name));
  const plainExtras = extras.filter((d) => !/数码管/.test(d.name) && !INPUT_DEV_RE.test(d.name));
  const items = ctlRelays.map((r) => ({
    kind: 'relay', name: r.device || r.name || '', on: !!r.on,
    group: execGroupOf(r.device || r.name), row: relayRow(r)
  }));
  /* 2026-11-26 对齐 v4.0：输入类 / 未接线设备不再当「路数」铺进分组，
     统一收进下方 lp-unwired 标签条，分组里只留真正可下达的继电器 */
  const totalExec = items.length;
  /* 输入类 / 未接线设备：只展示不统一下发（v4.0 的 lp-unwired 说明条） */
  const passiveList = inputExtras.concat(plainExtras);
  const passiveNote = passiveList.length
    ? '<div class="lp-unwired"><span>输入类 / 未接线设备（只展示，不下发）</span>'
      + passiveList.map((x) => '<span class="tag">' + esc(x.name || '') + '</span>').join('') + '</div>'
    : '';
  const onCount = ctlRelays.filter((r) => r.on).length;
  const groupsHtml = EXEC_GROUPS.map((g) => {
    const list = items.filter((x) => x.group.key === g.key);
    if (!list.length) return '';
    const canControl = list.some((x) => x.kind === 'relay');
    return '<div class="exec-group g-' + esc(g.key) + '"><div class="exec-group-hd">'
      + '<div style="min-width:0"><b>' + esc(g.title) + '</b> <span class="tag">' + list.length + ' 路</span></div>'
      + (canControl
        ? '<div class="row" style="gap:6px;margin-left:auto">'
          + '<button class="btn btn-accent btn-sm" data-group-all="1" data-group-key="' + g.key + '">本组全开</button>'
          + '<button class="btn btn-danger btn-sm" data-group-all="0" data-group-key="' + g.key + '">本组全关</button></div>'
        : '')
      + '</div><div class="relay-group-grid">' + list.map((x) => x.row).join('') + '</div></div>';
  }).join('');

  const custInfo = (d.custody && d.custody.events && d.custody.events.length)
    ? d.custody.events[d.custody.events.length - 1] : null;
  const custHint = custInfo ? (' · 最近：' + esc(custInfo.label) + ' ' + esc(custInfo.ts)) : '';
  const group = totalExec
    ? '<div class="card exec-panel">'
      + '<div class="exec-head"><div style="min-width:0">'
      + '<div class="exec-title">农田设备远程开关控制 <span class="dim">(MQTT)</span></div>'
      + '<div class="exec-sub">' + totalExec + ' 路执行开关 · 下发前校验在线与联锁 · 自动执行：'
      + '<b style="color:' + (AUTO_MODE === 'auto' ? 'var(--ok)' : (AUTO_MODE === 'hint' ? 'var(--warn)' : 'var(--txt-3)')) + '">'
      + (AUTO_MODE_CN[AUTO_MODE] || '关闭') + '</b>'
      + custHint + '</div></div>'
      + '<div class="row" style="gap:10px;align-items:center;margin-left:auto">'
      + '<span class="badge ' + (onCount ? 'badge-ok' : 'badge-mute') + '">运行 ' + onCount + ' / ' + totalExec + '</span>'
      + '<div class="ap-mode" role="group" aria-label="自动执行模式">'
      + AP_MODES.map((m) => '<button class="ap-mode-btn' + (AUTO_MODE === m ? ' on' : '')
          + '" data-auto-mode="' + m + '" title="' + AUTO_MODE_TIP[m] + '">'
          + AUTO_MODE_CN[m] + '</button>').join('')
      + '</div>'
      + '</div></div>'
      + '<div class="exec-global">'
      + '<button class="exec-global-btn on" data-exec-all="1"><b>全田设备一键全开</b><span>排灌 / 植保 / 安防联动上电</span></button>'
      + '<button class="exec-global-btn off" data-exec-all="0"><b>全田设备一键全关</b><span>全部安全断电并暂停自动托管</span></button>'
      + '</div>'
      + '<div class="loop-bar">'
      +   '<div class="loop-cell"><span>泵转速</span><b>' + fmt(ev.pumpRpm, 0) + ' RPM</b></div>'
      +   '<div class="loop-cell' + (ev.fertKg < 3 ? ' warn' : '') + '"><span>肥桶余量</span><b>' + fmt(ev.fertKg, 1) + ' kg</b></div>'
      +   '<div class="loop-cell"><span>闸门开度</span><b>' + fmt(ev.gatePos, 1) + ' mm</b></div>'
      +   '<div class="loop-cell' + (ev.chillPumpWarn ? ' warn' : '') + '"><span>机井水温</span><b>' + fmt(ev.waterTemp, 1) + ' ℃</b></div>'
      +   '<div class="loop-cell' + (ev.estop ? ' bad' : '') + '"><span>急停联锁</span><b>' + (ev.estop ? '已触发' : '正常') + '</b></div>'
      + '</div>'
      + '<div class="exec-groups">' + groupsHtml + '</div>'
      + passiveNote
      + apPanelHtml()
      + '<div class="lp-foot"><span>下发回执写入数据留痕</span><span>·</span><span>未接线设备仅做记录</span><span>·</span><span>联锁未满足会自动拦截</span></div>'
      + '</div>'
    : '<div class="list-item dim">画布上暂时没有执行器</div>';

  setHTMLIfChanged($('relayGrid'), group);

  /* 留痕抽屉统计 */
  const mq = d.mqtt || {};
  setText('stPkts', fmt(mq.pkts, 0));
  setText('stMsgs', fmt(mq.msgs, 0));
  setText('stAge', ago(d.env_age_s));

  const full = d.timeline || [];
  setHTMLIfChanged($('tlTable'), full.length ? full.map((t) =>
    '<tr><td class="mono">' + (t.ts || '') + '</td><td>' + (t.group || '事件') + '</td>'
    + '<td>' + (t.title || '') + '</td><td class="dim">' + (t.detail || '') + '</td>'
    + '<td>' + (t.status || 'ok') + '</td></tr>').join('')
    : '<tr><td colspan="5" class="dim">暂无记录</td></tr>');
}


/* ══════════════════════════════════════════════════════════════
   6. 渲染：顶栏 / 设置摘要
   ══════════════════════════════════════════════════════════════ */
function renderShell(d){
  const plot = d.plot || {};
  /* 优先用真实积温判定的阶段；后端 plot.growth_stage 可能是模拟剧本值 */
  const realStage = window.__gddRealStage || '';
  setText('plotLine', (plot.name || '试验田') + ' · ' + (plot.crop || '--') + ' · ' + (realStage || plot.growth_stage || '--'));

  const mq = d.mqtt || {};
  setHTMLIfChanged($('chipMqtt'), '<span class="dot ' + (mq.connected ? 'dot-ok' : 'dot-bad') + '"></span>链路 <b>'
    + (mq.connected ? '正常' : '断开') + '</b>');

  const age = d.env_age_s;
  const tone = (age == null) ? 'dot-mute' : age <= 30 ? 'dot-ok' : age <= 180 ? 'dot-warn' : 'dot-bad';
  setHTMLIfChanged($('chipData'), '<span class="dot ' + tone + '"></span>数据 <b>' + ago(age) + '</b>');

  /* 画布在线角标（2026-11-22）：帧龄 ≤30 秒=画布在跑、改模拟器值 2~5 秒自动同步；
     >30 秒=无帧（画布没运行或链路断，先重跑画布再核对数值）；无数据=后台还没收到过帧 */
  let cvDot = 'dot-bad', cvTxt = '无帧 ' + ago(age);
  let cvTip = '最后一帧 ' + ago(age) + '。画布没在运行或链路断：画布点「开始运行」+通电；仍无帧点顶部同步条【⚡自动匹配】或【重连网关】';
  if (age == null){
    cvDot = 'dot-mute'; cvTxt = '无数据';
    cvTip = '后台还没收到过环境帧：确认画布已「开始运行」且已通电，再点【重连数据网关】';
  } else if (age <= 30){
    cvDot = 'dot-ok'; cvTxt = '在线';
    cvTip = '环境帧龄 ' + age + ' 秒（≤30 秒），画布在运行，改模拟器值约 2~5 秒自动同步';
  }
  setHTMLIfChanged($('chipCanvas'), '<span class="dot ' + cvDot + '"></span>画布 <b>' + esc(cvTxt) + '</b>');
  const cvChip = $('chipCanvas');
  if (cvChip) cvChip.title = cvTip;

  const cam = d.camera || {};
  /* 顶端镜头选择器：后台摄像头编号变化（含热插拔自愈切换）时同步下拉框选中项 */
  const camSelEl = $('camSel');
  if (camSelEl && cam.index != null && camSelEl.options.length > 1
      && String(cam.index) !== camSelEl.value){
    camSelEl.value = String(cam.index);
  }
  const camChip = $('chipCam');
  if (camChip) setHTMLIfChanged(camChip, '<span class="dot ' + (cam.online ? 'dot-ok' : 'dot-mute') + '"></span>摄像头 <b>' + (cam.online ? '在线' : '关闭') + '</b>');

  const md = d.model || {};
  const mdChip = $('chipModel');
  if (mdChip) setHTMLIfChanged(mdChip, '<span class="dot ' + (md.ready ? 'dot-ok' : 'dot-warn') + '"></span>模型 <b>' + (md.ready ? '已加载' : '未加载') + '</b>');

  setText('seTs', d.ts || '--');
  setText('seModel', md.ready ? ('已加载 · ' + (md.classes || []).length + ' 类') : '未加载');
  setText('seInfer', fmt(d.camera && d.camera.detection && d.camera.detection.infer_ms, 1) + ' ms');
  const llm = (d.ai && d.ai.llm) || {};
  setText('seLlm', llm.ready ? ('就绪 · ' + (llm.model || '')) : '未就绪');
  const au = d.auth || {};
  setText('seAuth', au.required ? '强制登录' : '本地免登录');
  setText('seSim', (d.simulator && d.simulator.running) ? '运行中' : '停止');
  setText('sePath', md.path || '--');
  setText('seClasses', (md.classes || []).map((n) => (CLS_INFO[n] && CLS_INFO[n].cn) || n).join(' / ') || '--');
  syncStageSelect();
}

function syncStageSelect(){
  const sel = $('rxStageSel');
  if (!sel) return;
  const cur = (STATE.plot && STATE.plot.growth_stage) || '';
  const opts = (cur && !STAGE_OPTS.includes(cur)) ? STAGE_OPTS.concat([cur]) : STAGE_OPTS;
  const sig = opts.join('|');
  if (sel.dataset.sig !== sig){
    sel.innerHTML = opts.map((s) => '<option value="' + esc(s) + '">' + esc(s) + '</option>').join('');
    sel.dataset.sig = sig;
  }
  if (document.activeElement !== sel) sel.value = cur;
}
   // GET /api/weather 的结果（独立于 /api/state）

function renderAll(){
  renderShell(STATE);
  renderEnv(STATE);
  renderWeather(STATE);
  renderDetect(STATE);
  renderDecision(STATE);
  renderActuators(STATE);
  renderSettingsTags();
  const wrapEl = document.querySelector('.wrap');
  if (wrapEl){
    if (wrapEl.classList.contains('vs-open')) renderSettingsPage();
    else if (wrapEl.classList.contains('tv-open')) renderTracePage();
  }
  bootExtraOnce();
}


function setMode(live, note){
  LIVE = live;
  const bar = $('modebar');
  bar.className = 'modebar' + (live ? ' live' : '');
  bar.firstElementChild.className = 'dot ' + (live ? 'dot-ok' : 'dot-warn');
  setText('modeText', live ? '已连接后台 · 数据实时刷新' : '后台未连接 · 当前为内置静态快照（页面完整可用）');
  setText('modeHint', note || '');
}


async function fetchJSON(url, ms = 2500){
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), ms);
  try {
    const res = await fetch(API_BASE + url, { signal: ctrl.signal, credentials: 'same-origin' });
    if (!res.ok) return null;
    return await res.json();
  } catch { return null; }
  finally { clearTimeout(t); }
}


/* /api/state 不带 timeline / detection，直接 STATE = s 会把这两个字段冲掉；
   所有替换入口都走这里，把上一帧的完整数据保留下来（轮询每 2 秒执行一次，不保就会闪空表） */
function mergeState(s){
  const keptTimeline = STATE.timeline;
  const keptDet = STATE.detection;
  const keptDevices = (STATE.platform && STATE.platform.devices) || [];
  STATE = s;
  if (!Array.isArray(STATE.timeline) || !STATE.timeline.length){
    STATE.timeline = Array.isArray(keptTimeline) ? keptTimeline : [];
  }
  if (!STATE.detection && keptDet) STATE.detection = keptDet;
  if (keptDevices.length > (((STATE.platform || {}).devices || []).length)){
    STATE.platform = STATE.platform || {};
    STATE.platform.devices = keptDevices;
  }
  /* 自动执行：模式与事件以后端 autopilot 为准（持久化 data/autopilot.json） */
  const apState = STATE.autopilot || {};
  AUTO_MODE = apState.mode || 'off';
  AUTO_CUSTODY = (AUTO_MODE === 'auto');
  /* 2026-11-23：摄像头由离线恢复在线时自动补挂视频流（无需刷新页面） */
  hookVideo();
  const apEvs = apState.events || [];
  const apLast = apEvs[apEvs.length - 1];
  if (apLast){
    const sig = apLast.ts + '|' + (apLast.rule || '') + '|' + apLast.kind;
    if (LAST_CUSTODY_SIG && sig !== LAST_CUSTODY_SIG && apLast.kind !== 'note'){
      toast('【' + (apLast.name || '') + '】' + (AP_KIND_CN[apLast.kind] || '')
            + (apLast.detail ? '：' + String(apLast.detail).slice(0, 60) : ''),
            apLast.kind === 'blocked' ? 'warn' : 'ok');
    }
    LAST_CUSTODY_SIG = sig;
  }
  checkFlameAlert(STATE.env);
  checkSmokeAlert(STATE.env);
  checkWaterAlert(STATE.env);
  checkPersonAlert(STATE.camera);
  return STATE;
}

function checkPersonAlert(cam){
  const p = cam && cam.person;
  if (!p || !p.ready) return;
  const irOn = !!(STATE.env && Number(STATE.env.infrared) >= 1);
  const on = (p.person_count || 0) > 0 && irOn;
  /* 人员经过只做轻提醒，不进红色警报框/弹窗（用户定稿） */
  if (on && !personToastShown){
    personToastShown = true;
    toast('人员经过提醒：画面识别到人员 ' + p.person_count + ' 人（不触发红色警报）', 'warn');
  } else if (!on){
    personToastShown = false;
  }
}


/* ── 烟雾 / 水位告警：与火情同一套弹窗+红色警报框语义 ── */
/* 2026-11-24：画布跑「随机参数」工程时，火焰/烟雾寄存器会长期为 1，
   全屏模态会一直挡着演示（连镜头切换都点不到）。此模式下只保留
   红色呼吸警报框 + 一条轻提示，不再常驻遮罩；数值照样如实为 1。 */
function canvasRandom(){ return !!(STATE && STATE.canvas && STATE.canvas.random_mode); }

function checkSmokeAlert(env){
  const v = env && env.smoke;
  if (v == null){
    /* 2026-11-23：字段缺失 = 信号结束 → 与解除同等处理（同火焰告警） */
    if (alarmState.smoke.active){
      alarmState.smoke.active = false;
      alarmState.smoke.dismissed = false;
      $('smokeMask').style.display = 'none';
      updateAlarmFrame();
    }
    return;
  }
  const on = Number(v) >= 1;
  const st = alarmState.smoke;
  if (on && !st.active){
    st.active = true;
    if (!st.dismissed){
      /* 2026-11-25：随机参数模式下也弹窗（用户要求"要有提醒"）。
         以前这里只发一条会自动消失的 toast，用户经常看不到。
         弹窗里的说明行改成"随机模式"措辞，避免误当成真实火情。 */
      const rnd = canvasRandom();
      const note = $('smokeNote');
      if (note){
        note.textContent = rnd
          ? '　当前为「随机参数模式」，寄存器可能长期为 1，不代表真实烟雾；请结合现场确认。'
          : '　烟雾传感器处于告警状态，每 2 秒自动复核。';
      }
      $('smokeMask').style.display = 'grid';
      /* 2026-11-25：不再发 toast——弹窗已经足够，这两条提醒重复又吵（用户要求删除） */
    }
  } else if (!on && st.active){
    st.active = false;
    st.dismissed = false;   /* 2026-11-23：解除即重新武装，下次触发会重新告警 */
    $('smokeMask').style.display = 'none';
  }
  updateAlarmFrame();
}

function checkWaterAlert(env){
  const v = env && env.level;
  if (v == null){
    /* 2026-11-23：字段缺失 = 液位信号结束 → 与解除同等处理（同火焰/烟雾告警） */
    if (alarmState.water.active){
      alarmState.water.active = false;
      alarmState.water.dismissed = false;
      $('waterMask').style.display = 'none';
      updateAlarmFrame();
    }
    return;
  }
  const on = Number(v) >= WATER_LEVEL_ALARM_MM;
  const st = alarmState.water;
  if (on && !st.active){
    st.active = true;
    if (!st.dismissed){
      $('waterBody').textContent = '当前液位 ' + Number(v).toFixed(0) + ' mm，已超过 ' + WATER_LEVEL_ALARM_MM + ' mm 报警阈值。建议：排查灌水/排涝通道，必要时启动排涝强排泵。';
      $('waterMask').style.display = 'grid';
      toast('水位预警：液位超过报警阈值', 'warn');
    }
  } else if (!on && st.active){
    st.active = false;
    st.dismissed = false;   /* 2026-11-23：解除即重新武装，下次触发会重新告警 */
    $('waterMask').style.display = 'none';
  }
  updateAlarmFrame();
}

/* 2026-11-25：告警特效开关。
   true  = 粒子开启，但**只画在当前弹窗卡片上**（app.js 的 alarmFx 已改为锚定 .modal，
           不再沿屏幕四边升腾）；屏幕四边的呼吸红光始终关闭。
   false = 完全无特效，只留弹窗。
   注意：它只影响"怎么提醒"，不影响告警判断本身。 */
const ALARM_FX_ENABLED = true;

function updateAlarmFrame(){
  const anyOn = Object.keys(alarmState).some((k) => alarmState[k].active && !alarmState[k].dismissed);

  /* 屏幕四边的红色呼吸光：无论开关如何都不再点亮（用户嫌“一在四周”） */
  const frame = $('alarmFrame');
  if (frame) frame.classList.remove('on');

  const fx = $('alarmFx');
  if (fx) fx.classList.toggle('on', anyOn && ALARM_FX_ENABLED);

  if (!ALARM_FX_ENABLED) return anyOn;
  if (anyOn) alarmFx.start(); else alarmFx.stop();
  return anyOn;
}

function dismissAlarm(type, maskId){
  alarmState[type].dismissed = true;
  $(maskId).style.display = 'none';
  updateAlarmFrame();
}

function checkFlameAlert(env){
  const v = env && env.flame;
  if (v == null){
    /* 2026-11-23：字段缺失 = 信号结束（模拟器关闭/数据过期）→ 与解除同等处理，
       否则触发态卡死，模拟器再开也不会重新告警 */
    if (alarmState.flame.active){
      alarmState.flame.active = false;
      alarmState.flame.dismissed = false;
      $('flameMask').style.display = 'none';
      updateAlarmFrame();
    }
    return;
  }
  const on = Number(v) >= 1;
  const st = alarmState.flame;
  if (on && !st.active){
    st.active = true;
    if (!st.dismissed){
      /* 2026-11-25：随机参数模式下也弹窗（同烟雾，见上方注释） */
      const rnd = canvasRandom();
      const note = $('flameNote');
      if (note){
        note.textContent = rnd
          ? '　当前为「随机参数模式」，寄存器可能长期为 1，不代表真实火情；请结合现场确认。'
          : '　画布火焰模拟器处于触发状态，每 2 秒自动复核。';
      }
      $('flameMask').style.display = 'grid';
      /* 2026-11-25：不再发 toast（同上，弹窗已是主要提醒） */
    }
  } else if (!on && st.active){
    st.active = false;
    st.dismissed = false;   /* 2026-11-23：解除即重新武装，下次触发会重新告警（原来本会话不再弹） */
    $('flameMask').style.display = 'none';
  }
  updateAlarmFrame();
}


async function hydrate(){
  const s = await fetchJSON('/api/state', 2500);
  if (s && (s.ok || s.env || s.ts)){
    mergeState(s);
    LIVE = true;
    setMode(true, FILE_MODE ? ('跨域 ' + API_BASE + ' · 已放行') : 'SSE /api/stream');

    /* 并行请求：串行 await 最坏要 10 秒，期间趋势图/留痕抽屉会一直是空的 */
    const [h, det, tl, wx, plat] = await Promise.all([
      fetchJSON('/api/history?limit=70', 3000),
      fetchJSON('/api/detection/latest', 3000),
      fetchJSON('/api/timeline?limit=100', 3000),
      fetchJSON('/api/weather', 4000),
      fetchJSON('/api/platform/devices', 4000)
    ]);

    if (h && h.ok && (h.sensor || []).length){ HISTORY = h.sensor; envHistSeed(); }
    if (det && det.ok && det.detection) STATE.detection = det.detection;
    if (tl && tl.ok && (tl.items || []).length) STATE.timeline = tl.items;
    if (wx && wx.ok){ WX = wx; STATE.weather = wx; }
    if (plat && plat.ok && (plat.devices || []).length){
      STATE.platform = STATE.platform || {};
      STATE.platform.devices = plat.devices;
    }

    renderAll();
    hookVideo();
    startPoll();
    startWxPoll();
    ensureLink(true);   /* 打开网页即拉起 MQTT 数据链路 */
  } else {
  setMode(false, FILE_MODE ? ('正在探测 ' + API_BASE) : '同源未响应');
    toast('未连上后台，已用内置快照兜底', 'warn');
  }
}


/* 真正连上后台时才挂摄像头流 */
function hookVideo(force){
  const img = $('camImg');
  const cv = $('camCanvas');
  if (!LIVE || !(STATE.camera && STATE.camera.online)){
    CAM_HOOKED = false;            /* 摄像头离线：解除挂载标记，恢复在线后允许重新挂 */
    CAM_PULLING = false;
    return;
  }
  /* 2026-11-23：已挂载则跳过（轮询每 2 秒都会进来，避免反复重置视频流） */
  if (CAM_HOOKED && !force) return;
  CAM_HOOKED = true;
  img.style.display = 'block';
  /* 2026-11-23 流畅度修复：摄像头实测 ~5fps，但固定 1s 轮询只拿 1fps（丢 4/5 帧）→ 卡顿。
     方案：改「加载完一帧立刻拉下一帧」的链式拉取 + 150ms 节流，帧率自然贴合后端真实出帧速度，
     不再人为限速。后端 /api/frame.jpg 每帧实测 ~5fps 更新，无需改动。 */
  if (!CAM_PULLING){
    CAM_PULLING = true;
    img.src = API_BASE + '/api/frame.jpg?t=' + Date.now();
  }
  $('camBox').classList.add('live');
  $('camEmpty').style.display = 'none';
  cv.style.display = maskOn ? 'block' : 'none';
  img.onload = () => {
    /* 一帧显示完成 → 节流后拉下一帧（链式），帧率贴合后端真实出帧速度 */
    if (CAM_PULLING) setTimeout(() => {
      if (CAM_PULLING) img.src = API_BASE + '/api/frame.jpg?t=' + Date.now();
    }, CAM_PULL_MS);
    cv.width = img.clientWidth; cv.height = img.clientHeight;
    const ctx = cv.getContext('2d');
    ctx.clearRect(0, 0, cv.width, cv.height);
    if (!maskOn) return;
    const det = STATE.detection || {};
    const names = det.class_names || [];
    (det.segments || []).forEach((seg) => {
      const parts = String(seg).trim().split(/\s+/).map(Number);
      if (parts.length < 7) return;
      ctx.beginPath();
      for (let i = 1; i + 1 < parts.length; i += 2){
        const x = parts[i] * cv.width, y = parts[i + 1] * cv.height;
        i === 1 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.fillStyle = 'rgba(101,163,13,0.16)';
      ctx.strokeStyle = 'rgba(101,163,13,0.75)';
      ctx.lineWidth = 1.5;
      ctx.fill(); ctx.stroke();
      if (names[parts[0]]){
        ctx.fillStyle = '#a3c06b';
        ctx.font = '11px Consolas';
        ctx.fillText(names[parts[0]], parts[1] * cv.width + 4, parts[2] * cv.height - 4);
      }
    });
  };
  img.onerror = () => {
    CAM_PULLING = false;
    CAM_HOOKED = false;    /* 解除挂载标记，让下次 2s 轮询能重新挂上（否则守卫会永久跳过） */
    img.style.display = 'none'; cv.style.display = 'none';
    $('camBox').classList.remove('live');
    $('camEmpty').style.display = 'grid';
    $('camEmpty').innerHTML = '摄像头当前不可用<br><span class="dim">' + ((STATE.camera && STATE.camera.paused_reason) || '可能在初始化或被其它程序占用') + '</span>';
  };
}

/* 天气单独拉：后台自己有缓存，5 分钟一次就够，没必要跟着 2 秒的 state 轮询跑 */
function startWxPoll(){
  if (wxTimer) return;
  wxTimer = setInterval(async () => {
    const wx = await fetchJSON('/api/weather', 4000);
    if (wx && wx.ok){ WX = wx; STATE.weather = wx; renderWeather(STATE); }
  }, 300000);
}

function ensureLink(force){
  const now = Date.now();
  if (!force && now - lastEnsure < 15000) return;
  lastEnsure = now;
  fetchJSON('/api/link/ensure', 8000).then((r) => {
    if (!r || !r.ok) return;
    const started = (r.link && r.link.started) || (r.gateway && r.gateway.started);
    if (started && !ensureToastShown){
      ensureToastShown = true;
      toast('数据链路缺件已自动拉起，几秒后出数', 'ok');
    }
  }).catch(() => {});
}

function envAgeMs(s){
  const ts = s && s.env && s.env.ts;
  if (!ts) return Infinity;
  const t = new Date(String(ts).replace(' ', 'T')).getTime();
  return isNaN(t) ? Infinity : Date.now() - t;
}


function startPoll(){
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    const s = await fetchJSON('/api/state', 2000);
    if (s && (s.ok || s.env)){
      mergeState(s); renderAll();
      if (window.__syncSwapLabel) window.__syncSwapLabel();   /* 换镜头按钮文案跟着当前设备走 */
      if (envAgeMs(s) > 60000) ensureLink();   /* 数据龄过大 → 链路断了，自动补拉 */
    }
  }, 2000);
}


function applySidebar(){
  SHELL.classList.toggle('sb-collapsed', sbState === 'collapsed');
  SHELL.classList.toggle('sb-hidden', sbState === 'hidden');
  try { localStorage.setItem(SB_KEY, sbState); } catch (e) { /* file:// 下可能禁写，忽略 */ }
  const h = $('sbHandle');
  if (h){
    const expanded = sbState === 'expanded';
    h.textContent = expanded ? '‹' : '›';
    h.title = expanded ? '收起侧栏' : '展开侧栏';
  }
}


function markSidebar(key){
  document.querySelectorAll('.sb-item').forEach((a) => {
    a.classList.toggle('on', a.dataset.target === key || a.dataset.drawer === key
      || a.dataset.view === key);
  });
}

function openDrawer(id){
  const d = $(id);
  if (!d) return;
  closeDrawer();
  openDrawerId = id;
  d.classList.add('on');
  d.setAttribute('aria-hidden', 'false');
  MASK.classList.add('on');
  document.body.style.overflow = 'hidden';
  markSidebar(id);
}

function closeDrawer(){
  if (!openDrawerId) return;
  const d = $(openDrawerId);
  if (d){ d.classList.remove('on'); d.setAttribute('aria-hidden', 'true'); }
  openDrawerId = null;
  MASK.classList.remove('on');
  document.body.style.overflow = '';
}

async function scanAndFillCameras(quiet){
  if (!quiet) toast('正在扫描本机摄像头（含 USB 外接）…');
  const r = await fetchJSON('/api/camera/scan', 30000).catch(() => null);
  if (!r || !r.ok){ if (!quiet) toast('扫描失败（后台未运行？）', 'warn'); return []; }
  const list = r.cameras || [];
  const sel = $('camSel');
  if (sel){
    sel.innerHTML = '';
    if (!list.length){
      const o = document.createElement('option'); o.value = ''; o.textContent = '镜头：未扫描到设备'; sel.appendChild(o);
    } else {
      const KIND_CN = { builtin: '内置', usb: 'USB 外接', ir: '红外', unknown: '未知' };
      list.forEach((c) => {
        const o = document.createElement('option');
        o.value = String(c.index);
        /* 2026-11-24：用后端给的真实类型/设备名，不再用 index===0 硬猜。
           内置摄像头被禁用时，USB 会排到 index 0，硬猜就会标反。 */
        const kind = KIND_CN[c.kind] || (c.index === 0 ? '内置' : 'USB 外接');
        o.textContent = '镜头 ' + c.index + ' · ' + kind
          + (c.name ? ' · ' + c.name : '') + ' · ' + (c.width || '?') + '×' + (c.height || '?');
        sel.appendChild(o);
      });
      if (r.current != null) sel.value = String(r.current);
    }
  }
  return list;
}


/* 2026-11-23：防控方案比对卡已删除，方案卡选中 / 执行推荐方案 / 全部停止的交互随卡移除；
   方案的执行入口改为报告卡「一键经 MQTT 执行推荐动作」与执行区设备开关 */

/* 通用 POST：与后端 /api/* 对齐（credentials 同源，跨域时不带 cookie） */
async function postJSON(url, body, ms = 8000){
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), ms);
  try {
    const res = await fetch(API_BASE + url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), signal: ctrl.signal
    });
    let data = {};
    try { data = await res.json(); } catch (err) { data = {}; }
    return { ok: res.ok && data.ok !== false, status: res.status, ...data };
  } catch (err) {
    return { ok: false, msg: '请求失败：' + err.message };
  } finally { clearTimeout(t); }
}


function renderPrescription(){
  /* 2026-11-23 v2：待处理处方也走统一渲染；置位后 /api/state 轮询不再覆盖这张卡 */
  window.__RX_ACTIVE = true;
  const rx = RX || {};
  const merged = Object.assign({}, rx, rx.report || {});
  rxPanel(merged, RX_SOURCE, {});
}


/* 时钟 */
function tick(){
  const n = new Date(), p = (x) => String(x).padStart(2, '0');
  setText('clock', p(n.getHours()) + ':' + p(n.getMinutes()) + ':' + p(n.getSeconds()));
}


function readVisLocal(){
  try {
    const x = JSON.parse(localStorage.getItem(VIS_KEY) || 'null');
    if (!x) return null;
    const p = { conf: Number(x.conf), iou: Number(x.iou), imgsz: Number(x.imgsz) };
    if (!isFinite(p.conf) || !isFinite(p.iou) || !isFinite(p.imgsz)) return null;
    return p;
  } catch (e) { return null; }
}

function writeVisLocal(p){
  try { localStorage.setItem(VIS_KEY, JSON.stringify(p)); } catch (e) { /* file:// 可能禁写 */ }
}

function fillVisInputs(p){
  if (!p) return;
  $('vsVisConf').value = p.conf;
  $('vsVisIou').value = p.iou;
  $('vsVisImgsz').value = p.imgsz;
}

function currentVisParams(){
  return {
    conf: Number(need('vsVisConf') || 0.7),
    iou: Number(need('vsVisIou') || 0.45),
    imgsz: Number(need('vsVisImgsz') || 960)
  };
}

async function saveVisParams(quiet){
  const p = currentVisParams();
  writeVisLocal(p);                       /* 先本地兜底，后台没起也不丢 */
  if (!LIVE){
    if (!quiet) toast('后台未连接，参数已暂存本机，联机后自动写入', 'warn');
    return false;
  }
  const r = await postJSON('/api/vision/config', p, 15000);
  if (!quiet) toast(r.msg || (r.ok ? '检测参数已保存，重启后保持' : '保存失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){ VS_FILLED.vis = false; refreshState(); }
  return !!r.ok;
}


function openView(kind){
  const v = $(kind === 'settings' ? 'viewSettings' : kind === 'harvest' ? 'viewHarvest'
    : kind === 'gdd' ? 'viewGdd' : kind === 'samples' ? 'viewSamples'
    : kind === 'weather' ? 'viewWeather' : 'viewData');
  if (!v) return;
  /* 视图节点原本在 shell 外面（和抽屉一起），插进主内容区，避免大片空白 */
  if (v.parentElement !== WRAP){
    const foot = WRAP.querySelector('.foot');
    WRAP.insertBefore(v, foot || null);
  }
  WRAP.classList.remove('vs-open', 'tv-open', 'hv-open', 'gdd-open', 'smp-open', 'wx-open');
  document.querySelectorAll('.view').forEach((x) => x.classList.remove('on'));
  WRAP.classList.add(kind === 'settings' ? 'vs-open' : kind === 'harvest' ? 'hv-open'
    : kind === 'gdd' ? 'gdd-open' : kind === 'samples' ? 'smp-open'
    : kind === 'weather' ? 'wx-open' : 'tv-open');
  v.classList.add('on');
  if (traceTimer){ clearInterval(traceTimer); traceTimer = null; }

  if (kind === 'settings'){
    renderSettingsPage();
    loadModelVersions();
    let _tab = 'llm';
    try { _tab = localStorage.getItem('hemou.settingsTab') || 'llm'; } catch (e) { /* 忽略 */ }
    setSettingsTab(_tab, false);
  } else if (kind === 'harvest'){
    loadPfBase();                                  // 三年基准/周口包/地区下拉 懒加载
    fetchJSON('/api/ai/harvest/estimate', 10000).then((r) => {
      if (r && r.ok && r.estimate) renderHarvest(r.estimate);
    });
  } else if (kind === 'gdd'){
    gddRender();
  } else if (kind === 'weather'){
    renderWeather(STATE);
  } else if (kind === 'samples'){
    loadSamples();
  } else {
    renderTracePage();
    loadTraceTimeline();
    loadTraceLogs();
    traceTimer = setInterval(() => { loadTraceTimeline(); loadTraceLogs(); }, 20000);
  }
  markSidebar(kind);
  try {
    if (location.hash !== '#' + kind) history.replaceState(null, '', '#' + kind);
  } catch (e) { location.hash = kind; }
  window.scrollTo(0, 0);
}


function closeView(){
  WRAP.classList.remove('vs-open', 'tv-open', 'hv-open', 'gdd-open', 'smp-open', 'wx-open');
  document.querySelectorAll('.view').forEach((x) => x.classList.remove('on'));
  if (traceTimer){ clearInterval(traceTimer); traceTimer = null; }
  try {
    if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  } catch (e) { location.hash = ''; }
}


/* 天气地址直接取网页天气卡片用的同一份 WX（GET /api/weather），不另存一套配置 */
function gddWeatherInfo(){
  const w = (WX && WX.ok) ? WX : null;
  const city = w ? [w.province, w.parent_city, w.city].filter(Boolean).join('·') || '--' : '--';
  return { w: w, city: city, days: (w && Array.isArray(w.days)) ? w.days : [] };
}

function gddRegionNote(city){
  if (/川汇|周口/.test(city)){
    return '川汇区属黄淮海夏玉米区：河南省农科院规程给出夏玉米 6 月上中旬播种、生育期 70~115 天，'
      + '≥10℃ 活动积温 1800~2500 ℃·d。注意“活动积温”与本模块的“有效积温（减 10℃）”口径不同，不能直接套用。';
  }
  return '当前天气地址：' + city + '。阈值需按当地审定品种校准；不同熟期品种全生育期积温需求差异可达 500 ℃·d 以上。';
}

/* 首页常驻展示：随模块计算同步更新 */
function gddRenderHome(c, idx, mature, st, pct){
  const target = GDD_CUM[idx].lo;
  $('gddHomeStage').textContent = st.name;
  $('gddHomeSub').textContent = mature
    ? (/川汇|周口/.test(gddWeatherInfo().city) ? '按积温已达生理成熟，当前应已收获' : '已达生理成熟阈值，可结合田间实况安排收获')
    : '累计 ' + fmt(c.total, 1) + ' ℃·d，距完成本阶段还需 ≥ ' + fmt(Math.max(0, target - c.total), 1) + ' ℃·d';
  $('gddHomeBadge').textContent = mature ? '已成熟' : '第 ' + (idx + 1) + '/' + GDD_STAGES.length + ' 阶段';
  $('gddHomeTotal').textContent = fmt(c.total, 1);
  $('gddHomeMeter').style.width = pct.toFixed(1) + '%';
}


function gddDate(n = 0){
  const d = new Date(); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() + n);
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}

function gddShiftDate(s, n){
  const d = /^\d{4}-\d{2}-\d{2}$/.test(s || '') ? new Date(s + 'T12:00:00') : new Date();
  if (isNaN(d.getTime())) return gddDate(n);
  d.setDate(d.getDate() + n);
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}

function gddSave(){
  try { localStorage.setItem(GDD_KEY, JSON.stringify(GDD_STATE)); } catch (e) { /* file:// 下可能禁写，忽略 */ }
}

function gddDefaultSow(){
  const d = new Date(), y = d.getFullYear();
  return (d.getMonth() + 1 < 6 ? y - 1 : y) + '-06-10';   /* 黄淮海夏玉米常规播期 */
}

function gddLoad(){
  try {
    const raw = localStorage.getItem(GDD_KEY);
    if (raw){
      const o = JSON.parse(raw);
      /* 旧版示例数据直接丢弃，绝不把模拟值当真实情况 */
      if (o && Array.isArray(o.rows) && !/示例/.test(o.source || '')){
        GDD_STATE = {
          sow: o.sow || gddDefaultSow(), base: Number(o.base) || 10, ceil: Number(o.ceil) || 35,
          rows: o.rows.filter((r) => r && /^\d{4}-\d{2}-\d{2}$/.test(r.date)),
          source: o.source || '', lat: o.lat || null, lon: o.lon || null, coordCity: o.coordCity || ''
        };
        return;
      }
    }
  } catch (e) { /* 坏数据按空处理 */ }
  GDD_STATE = { sow: gddDefaultSow(), base: 10, ceil: 35, rows: [], source: '', lat: null, lon: null, coordCity: '' };
  gddSave();
}

async function gddCoords(){
  const wi = gddWeatherInfo();
  const cityName = (wi.w && wi.w.city) || '川汇';
  if (GDD_STATE.lat && GDD_STATE.lon && GDD_STATE.coordCity === cityName){
    return { lat: GDD_STATE.lat, lon: GDD_STATE.lon };
  }
  try {
    const u = 'https://geocoding-api.open-meteo.com/v1/search?name=' + encodeURIComponent(cityName)
      + '&count=1&language=zh&format=json';
    const r = await fetch(u, { cache: 'no-store' });
    const j = await r.json();
    const hit = (j.results || [])[0];
    if (hit){
      GDD_STATE.lat = hit.latitude; GDD_STATE.lon = hit.longitude; GDD_STATE.coordCity = cityName;
      gddSave();
      return { lat: hit.latitude, lon: hit.longitude };
    }
  } catch (e) { /* 落到川汇坐标 */ }
  return { lat: 33.62611, lon: 114.64917 };
}

async function gddLoadReal(){
  const sow = $('gddSowDate').value || GDD_STATE.sow;
  const end = gddDate(0);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(sow)){ toast('请先选择播种日期', 'warn'); return; }
  if (sow > end){ toast('播种日期不能晚于今天', 'warn'); return; }
  $('gddStage').textContent = '获取中';
  $('gddStageSub').textContent = '正在获取 ' + sow + ' 至 ' + end + ' 的真实历史温度…';
  const pos = await gddCoords();
  const u = 'https://archive-api.open-meteo.com/v1/archive?latitude=' + pos.lat + '&longitude=' + pos.lon
    + '&start_date=' + sow + '&end_date=' + end
    + '&daily=temperature_2m_max,temperature_2m_min&timezone=Asia%2FShanghai';
  try {
    const r = await fetch(u, { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const j = await r.json(), d = j.daily || {}, times = d.time || [];
    const rows = [];
    times.forEach((date, i) => {
      const hi = d.temperature_2m_max ? d.temperature_2m_max[i] : null;
      const lo = d.temperature_2m_min ? d.temperature_2m_min[i] : null;
      if (hi == null || lo == null || !isFinite(Number(hi)) || !isFinite(Number(lo))) return;
      rows.push({ date: date, tmax: Number(hi), tmin: Number(lo), src: 'archive' });
    });
    if (!rows.length) throw new Error('接口未返回逐日温度');
    GDD_STATE.rows = rows;
    GDD_STATE.sow = sow;
    GDD_STATE.source = '真实历史温度 · Open-Meteo（' + sow + ' 至 ' + end + '）';
    gddSave(); gddRender();
    toast('已载入 ' + rows.length + ' 天真实历史温度', 'ok');
  } catch (e) {
    $('gddStage').textContent = '获取失败';
    $('gddStageSub').textContent = '真实温度获取失败，请检查网络后重试';
    toast('真实温度获取失败：' + (e && e.message || e), 'warn');
  }
}

function gddCalc(){
  const rawBase = Number($('gddBase').value), rawCeil = Number($('gddCeil').value);
  const base = isFinite(rawBase) ? rawBase : 10, ceil = isFinite(rawCeil) ? rawCeil : 35;
  GDD_STATE.rows.sort((a, b) => String(a.date).localeCompare(String(b.date)));
  let cum = 0;
  const items = GDD_STATE.rows.map((r) => {
    const tmax = Number(r.tmax), tmin = Number(r.tmin);
    if (r.tmax === '' || r.tmin === '' || !isFinite(tmax) || !isFinite(tmin)) return null;
    const mean = (tmax + tmin) / 2;
    const gdd = Math.max(0, Math.min(mean, ceil) - base);
    cum += gdd;
    return { date: r.date, tmax, tmin, mean, gdd, cum, src: r.src || '' };
  }).filter(Boolean);
  return { items, total: cum, base, ceil };
}

/* 阶段转换点取各阶段「完成时累计」的下限：80 / 380 / 980 / 1130 / 1930 ℃·d
   GDD_CUM[i].hi 是同阶段的最晚完成累计，只用于展示区间，不用于切换阶段 */
function gddStageOf(total){
  /* 累计达到某阶段「完成时下限」即进入下一阶段：0=播种出苗 … 4=吐丝成熟 5=生理成熟 */
  let idx = 0;
  for (let i = 0; i < GDD_CUM.length; i++) if (total >= GDD_CUM[i].lo) idx = i + 1;
  return idx;
}

/* 收获状态：以累计首次达到成熟下限的日期为成熟日，之后 15 天视作收获窗口 */
function gddHarvestState(items){
  const m = items.find((it) => it.cum >= GDD_CUM[4].lo);
  if (!m) return { state: 'growing' };
  const end = gddShiftDate(m.date, 15), today = gddDate(0);
  if (today > end) return { state: 'fallow', matureDate: m.date, harvestEnd: end };
  if (today >= m.date) return { state: 'harvesting', matureDate: m.date, harvestEnd: end };
  return { state: 'growing', matureDate: m.date, harvestEnd: end };
}

/* 下一季夏玉米播种窗口：豫东南麦收后抢播，最迟 6 月 10 日 */
function gddNextSow(){
  const today = gddDate(0), y = parseInt(today.slice(0, 4), 10);
  const year = today > (y + '-06-10') ? y + 1 : y;
  return { year: year, start: year + '-06-05', end: year + '-06-10' };
}

function gddRender(skipRows){
  const c = gddCalc();
  const wi0 = gddWeatherInfo();
  $('gddWeatherLoc').textContent = wi0.city;
  $('gddWeatherLoc').title = gddRegionNote(wi0.city);
  $('gddSource').textContent = GDD_STATE.source || '暂无数据';
  if (!c.items.length){
    window.__gddRealStage = '';
    $('gddStage').textContent = '暂无数据';
    $('gddStageSub').textContent = '正在获取真实历史温度，或请在下方录入';
    $('gddStageBadge').textContent = '未计算';
    $('gddStageBadge').className = 'badge badge-mute';
    $('gddStageMeter').style.width = '0%';
    $('gddTrack').innerHTML = GDD_STAGES.map((s) =>
      '<div class="seg" title="' + esc(s.name) + '">' + esc(s.short) + '</div>').join('')
      + '<div class="seg" title="收获后至下一季播种">收获</div>';
    $('gddNext').textContent = '暂无有效温度记录';
    $('gddTotal').textContent = '--';
    $('gddDays').textContent = '0';
    $('gddDaysTag').textContent = '0 天';
    $('gddHomeStage').textContent = '暂无数据';
    $('gddHomeSub').textContent = '打开模块获取真实历史温度';
    $('gddHomeBadge').textContent = '未计算';
    $('gddHomeTotal').textContent = '--';
    $('gddHomeMeter').style.width = '0%';
    if (!skipRows){
      $('gddRows').innerHTML = '<tr><td colspan="6" class="dim">暂无记录</td></tr>';
    }
    return;
  }
  const raw = gddStageOf(c.total);
  const mature = raw >= GDD_STAGES.length;
  const idx = mature ? GDD_STAGES.length - 1 : raw;
  const st = mature ? { name: '生理成熟', short: '生理成熟' } : GDD_STAGES[idx];
  const cum = GDD_CUM[idx];
  const start = idx === 0 ? 0 : GDD_CUM[idx - 1].lo;
  const target = cum.lo;
  const pct = mature ? 100 : clamp((c.total - start) / Math.max(1, target - start) * 100, 0, 100);
  const hs = gddHarvestState(c.items);
  const post = hs.state !== 'growing';
  const season = (hs.matureDate || gddDate(0)).slice(0, 4);
  const ns = gddNextSow();
  const displayStage = hs.state === 'fallow' ? '待耕种' : hs.state === 'harvesting' ? '收获期' : st.name;
  const shownPct = post ? 100 : pct;

  $('gddStage').textContent = displayStage;
  $('gddStageSub').textContent = hs.state === 'fallow'
    ? season + '季累计 ' + fmt(c.total, 1) + ' ℃·d，已收获；下一季 ' + ns.start + ' 至 ' + ns.end + ' 播种'
    : hs.state === 'harvesting'
      ? '已成熟，处于收获期（约 ' + hs.matureDate + ' 至 ' + hs.harvestEnd + '）'
      : mature
        ? '累计 ' + fmt(c.total, 1) + ' ℃·d，已达生理成熟积温区间（最早阈值 ' + cum.lo + ' ℃·d）'
        : '累计 ' + fmt(c.total, 1) + ' ℃·d，距完成本阶段还需 ≥ ' + fmt(Math.max(0, target - c.total), 1) + ' ℃·d';
  const badge = $('gddStageBadge');
  badge.textContent = hs.state === 'fallow' ? season + '季已收获'
    : hs.state === 'harvesting' ? '收获期'
    : mature ? '已完成全季积温' : '第 ' + (idx + 1) + ' / ' + GDD_STAGES.length + ' 阶段';
  badge.className = 'badge ' + (post || mature ? 'badge-ok' : 'badge-info');
  $('gddStageMeter').style.width = shownPct.toFixed(1) + '%';
  $('gddTrack').innerHTML = GDD_STAGES.map((s, i) =>
    '<div class="seg ' + ((post || mature || i < idx) ? 'done' : i === idx ? 'cur' : '') + '" title="'
    + esc(s.name + ' 完成时累计 ' + GDD_CUM[i].lo + '~' + GDD_CUM[i].hi + ' ℃·d') + '">'
    + esc(s.short) + '</div>').join('')
    + '<div class="seg ' + (post ? 'cur' : '') + '" title="收获后至下一季播种">'
    + (hs.state === 'fallow' ? '待耕种' : '收获') + '</div>';

  if (hs.state === 'fallow'){
    $('gddNext').textContent = '当前无在田玉米；下一季夏玉米建议 ' + ns.start + ' 至 ' + ns.end
      + ' 播种（麦收后抢墒；河南农科院规程：豫中南最迟 6 月 10 日）。';
  } else if (hs.state === 'harvesting'){
    $('gddNext').textContent = '已成熟，处于收获期；建议在 ' + hs.harvestEnd
      + ' 前完成收获，下一季 ' + ns.start + ' 至 ' + ns.end + ' 播种。';
  } else if (!mature){
    const nextName = idx < GDD_STAGES.length - 1 ? GDD_STAGES[idx + 1].name : '生理成熟';
    const need = Math.max(0, target - c.total);
    const daily = c.items.length ? c.total / c.items.length : 0;
    const days = daily > 0 ? Math.ceil(need / daily) : null;
    $('gddNext').textContent = '距「' + nextName + '」还需 ≥ ' + fmt(need, 0) + ' ℃·d'
      + (days ? '（约 ' + days + ' 天）' : '');
  } else {
    const local = /川汇|周口/.test(wi0.city);
    $('gddNext').textContent = local
      ? '按积温已达生理成熟；川汇夏玉米正常收获期为 9 月底至 10 月初。'
      : '已达生理成熟积温，可结合田间实况安排收获。';
  }

  $('gddTotal').textContent = fmt(c.total, 1);
  $('gddDays').textContent = String(c.items.length);
  $('gddDaysTag').textContent = c.items.length + ' 天';
  window.__gddRealStage = displayStage;
  const p = (STATE && STATE.plot) || {};
  setText('plotLine', (p.name || '试验田') + ' · ' + (p.crop || '玉米') + ' · ' + window.__gddRealStage);
  gddRenderHome(c, idx, mature, st, pct);
  if (post){
    $('gddHomeStage').textContent = displayStage;
    $('gddHomeBadge').textContent = hs.state === 'fallow' ? season + '季已收获' : '收获期';
    $('gddHomeSub').textContent = hs.state === 'fallow'
      ? '下一季 ' + ns.start + ' 至 ' + ns.end + ' 播种'
      : '已成熟，处于收获期';
    $('gddHomeMeter').style.width = '100%';
  }

  if (!skipRows){
    $('gddRows').innerHTML = c.items.length ? c.items.map((r, i) =>
      '<tr class="gdd-row-edit">'
      + '<td><input type="date" data-k="date" data-i="' + i + '" value="' + esc(r.date) + '">'
      + (r.src === 'forecast' ? '<span class="dim" title="天气预报值"> ☁</span>' : '') + '</td>'
      + '<td><input type="number" step="0.1" data-k="tmax" data-i="' + i + '" value="' + esc(String(r.tmax)) + '"></td>'
      + '<td><input type="number" step="0.1" data-k="tmin" data-i="' + i + '" value="' + esc(String(r.tmin)) + '"></td>'
      + '<td class="num">' + fmt(r.gdd, 1) + '</td>'
      + '<td class="num">' + fmt(r.cum, 1) + '</td>'
      + '<td><button class="btn btn-ghost btn-sm" data-del="' + i + '" title="删除这一天">×</button></td>'
      + '</tr>').join('')
      : '<tr><td colspan="6" class="dim">暂无记录</td></tr>';
  }
}


function setSettingsTab(tab, save){
  const btn = document.querySelector('#vsTabs button[data-tab="' + tab + '"]');
  if (!btn) return;
  document.querySelectorAll('#vsTabs button').forEach((x) => x.classList.toggle('on', x === btn));
  document.querySelectorAll('#viewSettings [data-pane]').forEach((p) => {
    p.style.display = (p.dataset.pane === tab) ? '' : 'none';
  });
  if (save !== false){
    try { localStorage.setItem('hemou.settingsTab', tab); } catch (e) { /* 忽略 */ }
  }
}


function renderSettingsPage(){
  const d = STATE || {};
  const llm = (d.ai && d.ai.llm) || {};
  const auth = d.auth || {};
  const sec = d.security || {};
  const ds = d.dataset || {};
  const tr = d.train || {};
  const md = d.model || {};

  /* ① 大模型 */
  const lb = $('vsLlmState');
  lb.textContent = llm.ready ? '就绪' : '未就绪';
  lb.className = 'badge ' + (llm.ready ? 'badge-ok' : 'badge-warn');
  if (!VS_FILLED.llm && (llm.base_url || llm.model)){
    $('vsBaseUrl').value = llm.base_url || '';
    $('vsModel').value = llm.model || '';
    $('vsApiKey').value = llm.api_key || '';
    $('vsTemp').value = llm.temperature ?? 0.4;
    $('vsTokens').value = llm.max_tokens ?? 2048;
    $('vsAllowLocal').checked = !!llm.allow_local;
    setText('vsTempVal', $('vsTemp').value);
    VS_FILLED.llm = true;
  }

  /* ③ 安全与鉴权 */
  const ab = $('vsAuthState');
  ab.textContent = auth.required ? '强制登录' : '本地免登录';
  ab.className = 'badge ' + (auth.required ? 'badge-ok' : 'badge-mute');
  setText('vsBound', auth.bound_host || '--');
  setText('vsSession', (auth.session_hours ?? '--') + ' 小时');
  setText('vsHasPwd', auth.has_password ? '是' : '否');
  const eb = $('vsEncState');
  eb.textContent = sec.encrypt_secrets ? 'DPAPI 已加密' : '明文存储';
  eb.className = 'badge ' + (sec.encrypt_secrets ? 'badge-ok' : 'badge-warn');
  const pp = $('vsPlainPaths');
  const paths = sec.plaintext_paths || [];
  if (paths.length){ pp.style.display = ''; pp.textContent = '仍在明文：' + paths.join('、'); }
  else { pp.style.display = 'none'; }

  /* ④ 数据与模型 */
  const vc = d.vision || {};
  if (!VS_FILLED.vis && vc.conf !== undefined){
    $('vsVisConf').value = vc.conf;
    $('vsVisIou').value = vc.iou ?? 0.45;
    $('vsVisImgsz').value = vc.imgsz ?? 960;
    VS_FILLED.vis = true;
  }
  const mb = $('vsModelState');
  mb.textContent = md.ready ? '已加载' : '未加载';
  mb.className = 'badge ' + (md.ready ? 'badge-ok' : 'badge-bad');
  setText('vsModelPath', md.path || '--');
  setText('vsModelClasses', (md.classes || []).map((n) => (CLS_INFO[n] && CLS_INFO[n].cn) || n).join(' / ') || '--');
  setText('vsModelSize', md.size_mb != null ? md.size_mb + ' MB' : '--');
  setText('vsModelMtime', md.mtime || '--');
  setText('vsModelMap', tr.map50 != null ? Number(tr.map50).toFixed(3) : '--');
  if (md.error){
    $('vsModelErrRow').style.display = '';
    setText('vsModelError', md.error);
  } else { $('vsModelErrRow').style.display = 'none'; }

  setText('vsDsCount', ds.count ?? 0);
  setText('vsDsDirShow', ds.save_dir || '--');
  setText('vsDsDisk', ds.disk_free_gb != null
    ? '磁盘剩余 ' + ds.disk_free_gb + ' GB / 共 ' + ds.disk_total_gb + ' GB'
    : '磁盘信息不可用');
  if (!VS_FILLED.ds && ds.save_dir !== undefined){
    $('vsDsDir').value = ds.save_dir || '';
    $('vsDsAuto').checked = !!ds.auto_save;
    $('vsDsEmpty').checked = !!ds.auto_save_empty;
    $('vsDsInterval').value = ds.save_interval_s ?? 10;
    $('vsDsMinConf').value = ds.auto_save_min_conf ?? 0.6;
    $('vsDsSharp').value = ds.auto_save_min_sharp ?? 40;
    $('vsDsBright').value = ds.auto_save_min_bright ?? 35;
    $('vsDsDedup').value = ds.auto_save_dedup_hamming ?? 5;
    $('vsDsBgRatio').value = Math.round((ds.auto_save_bg_ratio ?? 0.2) * 100);
    $('vsDsAllBoxes').checked = ds.auto_save_all_boxes !== false;
    const cc = ds.auto_save_class_conf || {};
    $('vsDsClassConf').value = Object.keys(cc).length ? JSON.stringify(cc) : '';
    VS_FILLED.ds = true;
  }

  const tb = $('vsTrainState');
  const st = tr.status || 'idle';
  tb.textContent = st;
  tb.className = 'badge ' + (st === 'running' ? 'badge-warn' : st === 'done' ? 'badge-ok' : 'badge-mute');
  const ep = Number(tr.epoch || 0), et = Number(tr.epochs || 0);
  setText('vsTrainProgress', ep + ' / ' + et);
  $('vsTrainMeter').style.width = et ? (Math.min(100, ep / et * 100) + '%') : '0%';
  setText('vsTrainMsg', tr.msg || '尚未开始训练');
  if (tr.best_pt){ $('vsTrainBest').style.display = ''; setText('vsTrainBest', '最佳权重：' + tr.best_pt); }
  else { $('vsTrainBest').style.display = 'none'; }
  if (st === 'done' && tr.best_pt && tr.best_pt !== window.__lastTrainBest){
    window.__lastTrainBest = tr.best_pt;
    loadModelVersions();
  }

  const mk = d.market || {};
  if ($('vsMarketProvider')){
    if (!VS_FILLED.market && mk.provider){
      $('vsMarketProvider').value = mk.provider;
      $('vsMarketCrop').value = mk.crop || '玉米';
      $('vsMarketUrl').value = mk.api_url || '';
      $('vsMarketKey').value = '';
      VS_FILLED.market = true;
    }
    const ms = $('vsMarketState');
    if (mk.provider === 'manual'){
      ms.textContent = '手动模式'; ms.className = 'badge badge-mute';
    } else {
      ms.textContent = mk.configured ? '已接入' : '未配置';
      ms.className = 'badge ' + (mk.configured ? 'badge-ok' : 'badge-warn');
    }
    syncMarketFields();
  }
}


function syncMarketFields(){
  if (!$('vsMarketProvider')) return;
  const http = $('vsMarketProvider').value === 'http';
  $('vsMarketHttpFields').style.display = http ? '' : 'none';
  $('vsMarketHint').textContent = http
    ? 'HTTP 模式：系统 GET 接口 JSON，作为行情资料'
    : '手动模式：不联网，直接粘贴行情资料';
  const tb = $('vsMarketTest');
  if (tb){ tb.style.display = http ? '' : 'none'; tb.disabled = false; }
}

async function loadModelVersions(){
  const r = await fetchJSON('/api/model/versions', 15000);
  if (!r || !r.ok){
    $('vsModelVersion').innerHTML = '<option value="">模型库加载失败</option>';
    return;
  }
  MODEL_VERSIONS = r.items || [];
  const sel = $('vsModelVersion');
  sel.innerHTML = MODEL_VERSIONS.length
    ? '<option value="">共 ' + MODEL_VERSIONS.length + ' 个训练版本，请选择</option>'
      + MODEL_VERSIONS.map((it, i) => '<option value="' + esc(it.path) + '" data-i="' + i + '">'
        + esc(it.name) + ' · ' + esc(it.mtime) + '</option>').join('')
    : '<option value="">暂无训练版本（训练完成后自动归档）</option>';
  $('vsModelVersionMeta').textContent = r.dir ? ('归档目录：' + r.dir) : '--';
}


async function loadSamples(){
  const grid = $('smpGrid'), empty = $('smpEmpty');
  grid.innerHTML = '<div class="dim" style="font-size:12px">加载中…</div>';
  const r = await fetchJSON('/api/dataset/samples?limit=500', 15000);
  if (!r || !r.ok){
    grid.innerHTML = '';
    empty.style.display = '';
    empty.textContent = '留样加载失败：' + ((r && r.msg) || '后台未响应');
    return;
  }
  SMP_ITEMS = r.items || [];
  SMP_SEL.clear();
  $('smpDir').textContent = r.dir || '--';
  $('smpCount').textContent = (r.total || 0) + ' 张';
  renderSamples();
}


function renderSamples(){
  const grid = $('smpGrid'), empty = $('smpEmpty');
  if (!SMP_ITEMS.length){
    grid.innerHTML = '';
    empty.style.display = '';
    empty.textContent = '还没有留样图片';
    $('smpSelectAll').textContent = '全选';
    return;
  }
  empty.style.display = 'none';
  $('smpSelectAll').textContent = SMP_SEL.size === SMP_ITEMS.length ? '取消全选' : '全选';
  grid.innerHTML = SMP_ITEMS.map((it) => {
    const m = it.meta || {};
    const conf = m.max_conf != null ? Number(m.max_conf).toFixed(2) : '--';
    const sel = SMP_SEL.has(it.name);
    return '<div class="smp-card' + (sel ? ' sel' : '') + '" data-name="' + esc(it.name) + '">'
      + '<input type="checkbox" class="smp-check" data-pick="' + esc(it.name) + '"' + (sel ? ' checked' : '') + '>'
      + '<button class="smp-del" data-del="' + esc(it.name) + '" title="删除这张">删除</button>'
      + '<img loading="lazy" src="' + API_BASE + '/api/dataset/sample/' + encodeURIComponent(it.name) + '" alt="' + esc(it.name) + '">'
      + '<div class="smp-meta"><b>' + esc(it.name) + '</b><br>' + esc(it.mtime) + ' · ' + it.size_kb + ' KB<br>'
      + '置信度 ' + conf
      + (m.sharp != null ? ' · 清晰 ' + m.sharp : '')
      + (m.bright != null ? ' · 亮度 ' + m.bright : '')
      + (it.has_label ? '' : ' · <span style="color:var(--warn)">缺标注</span>')
      + '</div></div>';
  }).join('');
}


async function deleteSamples(names){
  if (!names.length){ toast('请先选择要删除的图片', 'warn'); return; }
  if (!confirm('确定删除 ' + names.length + ' 张留样？图片和同名标注会一起删除。')) return;
  const r = await postJSON('/api/dataset/delete', { files: names }, 20000);
  toast(r.msg || (r.ok ? '已删除' : '删除失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){ loadSamples(); refreshState(); }
}


function stopSampleLive(){
  if (SMP_LIVE_TIMER){ clearInterval(SMP_LIVE_TIMER); SMP_LIVE_TIMER = null; }
}


function closeSampleViewer(){
  stopSampleLive();
  $('smpViewer').style.display = 'none';
  $('smpViewImg').removeAttribute('src');
  SMP_VIEW_NAME = null;
}


function drawSampleBoxes(data){
  const img = $('smpViewImg'), cv = $('smpViewCanvas');
  const w = img.clientWidth || 1, h = img.clientHeight || 1;
  cv.width = w; cv.height = h;
  const ctx = cv.getContext('2d');
  ctx.clearRect(0, 0, w, h);
  const boxes = (data && data.boxes) || [];
  const legend = $('smpViewLegend');
  if (!boxes.length){
    legend.innerHTML = '<span class="dim">这张没有标注框</span>';
    return;
  }
  legend.innerHTML = boxes.map((b, i) => {
    const color = SMP_COLORS[i % SMP_COLORS.length];
    const x = (b.cx - b.w / 2) * w, y = (b.cy - b.h / 2) * h;
    const bw = b.w * w, bh = b.h * h;
    ctx.strokeStyle = color; ctx.lineWidth = 2;
    ctx.strokeRect(x, y, bw, bh);
    const text = b.name + (b.conf != null ? ' ' + Number(b.conf).toFixed(2) : '');
    ctx.font = '600 12px sans-serif';
    const tw = ctx.measureText(text).width;
    ctx.fillStyle = color;
    ctx.fillRect(x, Math.max(0, y - 18), tw + 10, 18);
    ctx.fillStyle = '#fff';
    ctx.fillText(text, x + 5, Math.max(12, y - 5));
    return '<span class="lg"><i class="dot" style="background:' + color + '"></i>' + esc(text) + '</span>';
  }).join('');
}


async function openSampleViewer(name){
  stopSampleLive();
  SMP_VIEW_NAME = name;
  $('smpViewDelete').style.display = '';
  $('smpViewTitle').textContent = '标注查看 · ' + name;
  $('smpViewLegend').innerHTML = '<span class="dim">加载中…</span>';
  $('smpViewer').style.display = 'grid';
  const r = await fetchJSON('/api/dataset/label/' + encodeURIComponent(name), 15000);
  const img = $('smpViewImg');
  img.onload = () => drawSampleBoxes(r || {});
  img.src = API_BASE + '/api/dataset/sample/' + encodeURIComponent(name) + '?t=' + Date.now();
  $('smpViewDelete').dataset.name = name;
}


/* 实时抓拍：直接显示后端已经画好框/类别/置信度的当前帧 */
async function openLiveShot(){
  stopSampleLive();
  SMP_VIEW_NAME = null;
  $('smpViewDelete').style.display = 'none';
  $('smpViewTitle').textContent = '实时抓拍 · ' + new Date().toLocaleTimeString('zh-CN', { hour12: false });
  $('smpViewer').style.display = 'grid';
  const img = $('smpViewImg');
  const cv = $('smpViewCanvas');
  cv.width = 0; cv.height = 0;                 /* 图上已经画好框，不再叠 canvas */
  img.onload = () => { $('smpViewLegend').dataset.ready = '1'; };
  img.src = API_BASE + '/api/frame.jpg?t=' + Date.now();
  const r = await fetchJSON('/api/detection/latest', 8000);
  const det = (r && r.detection) || {};
  const names = det.class_names || [];
  const boxes = det.boxes || [];
  const confs = det.confs || [];
  const cls = det.box_classes || [];
  const legend = $('smpViewLegend');
  legend.innerHTML = boxes.length
    ? boxes.map((b, i) => {
        const cid = cls[i] != null ? cls[i] : b[0];
        const nm = names[cid] || String(cid);
        const cf = confs[i] != null ? Number(confs[i]).toFixed(2) : '--';
        return '<span class="lg"><i class="dot" style="background:' + SMP_COLORS[i % SMP_COLORS.length] + '"></i>' + esc(nm + ' ' + cf) + '</span>';
      }).join('')
    : '<span class="dim">当前画面没有检出病虫（框和名称已画在图上）</span>';
  SMP_LIVE_TIMER = setInterval(() => { img.src = API_BASE + '/api/frame.jpg?t=' + Date.now(); }, 1000);
}


/* 一个按钮：有留样看最新一张，没留样看实时画面 */
async function openLatestShot(){
  const r = await fetchJSON('/api/dataset/samples?limit=1', 10000);
  if (r && r.ok && (r.items || []).length){
    openSampleViewer(r.items[0].name);
  } else {
    openLiveShot();
  }
}


async function loadTraceTimeline(){
  const r = await fetchJSON('/api/timeline?limit=' + TRACE.limit, 15000);
  if (r && r.ok) TRACE.items = r.items || [];
  renderTracePage();
}

async function loadTraceLogs(){
  const r = await fetchJSON('/api/logs?limit=40', 15000);
  if (r){ TRACE.mqtt = r.mqtt || []; TRACE.decisions = r.decisions || []; }
  renderTracePage();
}


function renderTracePage(){
  const sel = $('tvGroup');
  if (sel){
    const groups = Array.from(new Set(TRACE.items.map((i) => i.group).filter(Boolean)));
    sel.innerHTML = '<option value="">全部类型</option>'
      + groups.map((g) => '<option value="' + esc(g) + '">' + esc(GROUP_LABEL[g] || g) + '</option>').join('');
    sel.value = TRACE.group;
  }

  const rows = TRACE.group ? TRACE.items.filter((i) => i.group === TRACE.group) : TRACE.items;
  $('tvTlBody').innerHTML = rows.length ? rows.map((t) =>
    '<tr><td class="mono">' + esc(t.ts || '') + '</td>'
    + '<td><span class="tag">' + esc(GROUP_LABEL[t.group] || t.group || '事件') + '</span></td>'
    + '<td>' + esc(t.title || '') + '</td>'
    + '<td class="dim">' + esc(t.detail || '') + '</td>'
    + '<td><span class="badge ' + (t.ok ? 'badge-ok' : 'badge-warn') + '">'
    +   esc(t.status || (t.ok ? 'ok' : '观察')) + '</span></td></tr>').join('')
    : '<tr><td colspan="5" class="dim">暂无记录</td></tr>';

  $('tvMqttBody').innerHTML = TRACE.mqtt.length ? TRACE.mqtt.map((m) =>
    '<tr><td class="mono">' + esc(m.ts || '') + '</td>'
    + '<td><span class="badge ' + (m.direction === 'out' ? 'badge-info' : 'badge-ok') + '">'
    +   (m.direction === 'out' ? '下发' : '上报') + '</span></td>'
    + '<td class="mono" style="font-size:11px">' + esc(m.topic || '') + '</td>'
    + '<td class="mono dim" style="max-width:460px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap">'
    +   esc(m.payload || '') + '</td></tr>').join('')
    : '<tr><td colspan="4" class="dim">暂无 MQTT 报文</td></tr>';

  $('tvDecBody').innerHTML = TRACE.decisions.length ? TRACE.decisions.map((x) =>
    '<tr><td class="mono">' + esc(x.ts || '') + '</td>'
    + '<td><span class="badge badge-info">' + esc(x.best || '') + '</span></td>'
    + '<td class="num">' + fmt(x.net, 0) + '</td>'
    + '<td>' + esc(x.confidence || '') + '</td>'
    + '<td class="dim">' + esc(x.reason || '') + '</td></tr>').join('')
    : '<tr><td colspan="5" class="dim">暂无决策留痕</td></tr>';
}


/* ① 天气选地区 */
async function loadWeatherCities(){
  if (!LIVE) return;
  const r = await fetchJSON('/api/weather/cities', 15000);
  if (!r || !r.ok) return;
  WX_CITIES = r;
  const box = $('wxCity');
  if (!box) return;
  const cur = r.current || {};
  const html = [];
  (r.groups || []).forEach((g) => {
    html.push('<optgroup label="' + esc(g.group || '') + '">');
    (g.items || []).forEach((it) => {
      const citySel = String(it.code) === String(cur.city_code);
      html.push('<option value="' + esc(it.code) + '"' + (citySel ? ' selected' : '') + '>' + esc(it.name) + '</option>');
      (it.districts || []).forEach((d) => {
        if (String(d.code) === String(it.code)) return;
        const dSel = String(d.code) === String(cur.city_code);
        html.push('<option value="' + esc(d.code) + '"' + (dSel ? ' selected' : '') + '>　' + esc(it.name + ' · ' + d.name) + '</option>');
      });
    });
    html.push('</optgroup>');
  });
  box.innerHTML = html.join('');
}


async function loadPfBase(){
  if (pfBaseLoaded) return;
  pfBaseLoaded = true;
  const box = $('pfBase');
  const [r, citiesR, liveR] = await Promise.all([
    fetchJSON('/api/ai/market/forecast/baseline', 15000),
    fetchJSON('/api/weather/cities', 15000),
    fetchJSON('/api/ai/market/live', 12000)
  ]);
  if (!r || !r.ok){
    box.innerHTML = '<div class="dim" style="font-size:12px">基准加载失败（可重试：再折叠/展开一次）</div>';
    pfBaseLoaded = false;
    return;
  }
  pfBase = r.baseline || {};
  pfAutoRegion = r.region || '--';
  pfAutoPkg = r.region_package || null;
  pfZkPkg = r.zhoukou_package || pfAutoPkg;
  $('pfRegion').textContent = pfAutoRegion;
  $('pfYear').textContent = String(pfBase.forecast_year || '');
  fillPfRegionSelect(citiesR);
  renderPfPkg(pfAutoPkg);
  const years = (pfBase.years || []);
  const numed = years.filter((x) => !x.missing && typeof x.avg_t === 'number');
  const gmin = numed.length ? Math.min(...numed.map((x) => x.low_t)) : 0;
  const gmax = numed.length ? Math.max(...numed.map((x) => x.high_t)) : 1;
  const span = (gmax - gmin) || 1;
  /* 主行：年份 + 区间条 + 均价（大字）；产量/走势/灾害明细收进折叠（次要） */
  const barRow = (y) => {
    const left = ((y.low_t - gmin) / span) * 100;
    const w = Math.max(((y.high_t - y.low_t) / span) * 100, 2);
    const avgPos = ((y.avg_t - gmin) / span) * 100;
    const jin = (y.avg_t / 2000).toFixed(2);
    return '<div style="display:flex; align-items:center; gap:10px">'
      +   '<span class="mono" style="flex:0 0 44px; font-size:15px; font-weight:600">' + esc(String(y.year)) + '</span>'
      +   '<div style="flex:1; height:14px; background:var(--surface-2); border-radius:7px; position:relative">'
      +     '<div style="position:absolute; left:' + left + '%; width:' + w + '%; top:1px; bottom:1px; background:var(--accent); border-radius:6px; opacity:.72"></div>'
      +     '<div style="position:absolute; left:' + avgPos + '%; top:-2px; bottom:-2px; width:2px; background:var(--txt-2); border-radius:1px" title="全年均价"></div>'
      +   '</div>'
      +   '<span class="mono" style="flex:0 0 118px; text-align:right; font-size:16px; font-weight:600; color:var(--txt)">≈' + esc(jin) + ' <span style="font-size:11px; font-weight:400; color:var(--txt-3)">元/斤</span></span>'
      + '</div>';
  };
  const detailRow = (y) => '<div style="margin:6px 0 0 54px">'
    + '<div class="dim" style="font-size:12px; line-height:1.6">' + esc(y.output_note || '')
    + '。' + esc(y.trend || '') + '（约 ' + esc((y.avg_t / 2000).toFixed(2)) + ' 元/斤）</div>'
    + '<div style="font-size:12px; line-height:1.6; color:var(--warn)">' + esc(y.events || '') + '</div></div>';
  const mainRows = years.filter((y) => !y.missing).map(barRow).join('<div style="height:10px"></div>');
  const missingRows = years.filter((y) => y.missing).map((y) =>
    '<div class="dim" style="font-size:12px">' + esc(String(y.year)) + ' 年：' + esc(y.note || '暂无基准') + '</div>').join('');
  const detailRows = years.filter((y) => !y.missing).map(detailRow).join('');
  /* 价格刻度轴说明：条的位置 = 当年价格区间，越靠右越贵（否则会误解成进度条） */
  const axisRow = numed.length
    ? '<div style="display:flex; align-items:center; gap:10px; margin-bottom:4px">'
      + '<span style="flex:0 0 44px" class="dim"><span style="font-size:11px">年份</span></span>'
      + '<div style="flex:1; display:flex; justify-content:space-between">'
      +   '<span class="dim" style="font-size:11px">← 更便宜：约 ' + esc((gmin / 2000).toFixed(2)) + ' 元/斤</span>'
      +   '<span class="dim" style="font-size:11px">条越靠右越贵 → 约 ' + esc((gmax / 2000).toFixed(2)) + ' 元/斤</span>'
      + '</div>'
      + '<span style="flex:0 0 118px" class="dim"><span style="font-size:11px">全年均价</span></span>'
      + '</div>'
    : '';
  const live = (liveR && liveR.ok) ? liveR : null;
  const liveRow = live ? ('<div class="row-between mt8" style="font-size:12px">'
      + '<span class="dim">期货参考 · 大商所玉米连续（不是现货价）</span>'
      + '<span><b class="mono">' + fmt(live.latest && live.latest.close, 0) + '</b> 元/吨'
      + (live.latest && live.latest.date ? ' · ' + esc(live.latest.date) : '')
      + (live.latest && live.latest.change_pct != null
          ? ' <span class="dim">' + (live.latest.change_pct >= 0 ? '+' : '') + live.latest.change_pct + '%</span>' : '')
      + '</span></div>'
      + ((live.years || []).length
          ? '<div class="dim mt8" style="font-size:11px">近三年期货均价：'
            + live.years.map((y) => y.year + ' 年 ' + y.avg_t).join(' · ') + ' 元/吨</div>' : ''))
    : '';
  box.innerHTML = axisRow + mainRows
    + (missingRows ? '<div class="mt8">' + missingRows + '</div>' : '')
    + (detailRows ? '<details class="fold mt8"><summary>这三年每一年发生了啥（产量 / 天气灾害 / 买卖情况）</summary>'
        + detailRows
        + '<div class="dim" style="font-size:11px; margin-top:8px">数据来源：' + (pfBase.source_note || '')
        + (pfBase.latest ? ('　最新已知点：' + pfBase.latest.date + ' 全国均价约 '
          + pfBase.latest.avg_t + ' 元/吨（' + pfBase.latest.note + '）') : '') + '</div>'
        + '</details>' : '')
    + liveRow;
}


/* 周口市 = 精细主场景：下拉置顶 + 本地数据包展示；其他地区照常可选 */
function fillPfRegionSelect(citiesR){
  const sel = $('pfRegionSel');
  const groups = (citiesR && citiesR.groups) || [];
  const hn = groups.find((g) => g.group === '河南');
  const items = (hn && hn.items) || [];
  const zk = items.find((i) => i.name === '周口');
  let html = '';
  if (zk){
    html += '<optgroup label="周口市 · 精细主场景">';
    html += '<option value="河南|周口|周口">周口（全市）</option>';
    (zk.districts || []).forEach((d) => {
      if (d.name !== '周口') html += '<option value="河南|周口|' + esc(d.name) + '">' + esc(d.name) + '</option>';
    });
    html += '</optgroup>';
    const others = [];
    items.forEach((it) => {
      if (it.name === '周口') return;
      (it.districts || []).forEach((d) => others.push(
        '<option value="河南|' + esc(it.name) + '|' + esc(d.name) + '">' + esc(it.name) + ' · ' + esc(d.name) + '</option>'));
    });
    if (others.length) html += '<optgroup label="河南其他地市">' + others.join('') + '</optgroup>';
  }
  sel.innerHTML = '<option value="auto">跟随全局天气设置（' + esc(pfAutoRegion) + '）</option>' + html;
}


function renderPfPkg(pkg){
  const box = $('pfPkg');
  if (!pkg){ box.style.display = 'none'; box.innerHTML = ''; return; }
  box.style.display = '';
  /* 给农民看：本地数据默认收起，想看再点开 */
  box.innerHTML =
    '<details class="fold"><summary>看看周口本地的情况（官方数据，可不看）</summary>'
    + pkg.facts.map((f) => '<div class="dim" style="font-size:12px; line-height:1.7; margin-top:4px">· ' + esc(f) + '</div>').join('')
    + '<div class="dim" style="font-size:11px; margin-top:4px">' + esc(pkg.source_note || '') + '</div>'
    + '</details>';
}

/* 价格预测基准改为进入「收益评估」独立页时懒加载（openView('harvest') 触发） */

function renderPfResult(f){
  const out = $('pfOut');
  const l = f.llm || {};
  /* 三层：KPI 大字 → 判断/主意/风险 → 其余全收折叠（默认不见） */
  const conf = String(l.confidence || '');
  const cLv = (conf.match(/^高|^中|^低/) || [''])[0];
  const cWhy = conf.replace(/^高|^中|^低/, '').replace(/^[，,,:：\s]+/, '').trim();
  const detailSec = (title, text) => (text ? '<div class="mt8" style="font-size:12px; line-height:1.75">'
    + '<span class="dim">' + esc(title) + '：</span>' + esc(String(text)) + '</div>' : '');
  const stages = Array.isArray(l.stages) ? l.stages.map((s) =>
    '<div style="font-size:12px; margin-top:4px"><span class="mono" style="color:var(--accent)">'
    + esc(String(s.period || '')) + '</span> <span class="mono" style="font-weight:600">'
    + esc(String(s.range_yuan_per_jin || '')) + '</span><span class="dim"> '
    + esc(String(s.text || '')) + '</span></div>').join('') : '';
  const risks = Array.isArray(l.risks) ? l.risks.map((x) => esc(String(x))).join('；') : '';
  const detail = (l.supply_outlook || l.production_outlook || l.demand_outlook
    || l.region_view || l.local_focus || stages || cWhy)
    ? '<details class="fold mt8"><summary>为啥这么判？（粮多不多 / 明年产量 / 买家要多还是少 / 咱这儿的情况'
      + (l.local_focus ? ' / 周口本地情况' : '') + ' / 按时间段看价格）</summary>'
      + (cWhy ? '<div class="mt8" style="font-size:12px; line-height:1.75"><span class="dim">把握是这么说的：</span>'
          + esc(cWhy) + '</div>' : '')
      + detailSec('地里粮多不多（供给）', l.supply_outlook) + detailSec('明年产量怎么走', l.production_outlook)
      + detailSec('买家要多还是少（需求）', l.demand_outlook) + detailSec('咱这儿的情况', l.region_view)
      + detailSec('周口本地情况', l.local_focus)
      + (stages ? '<div class="dim mt8" style="font-size:12px">按时间段看价格</div>' + stages : '')
      + '<div class="dim mt12" style="font-size:11px">模型 ' + esc(String(f.model || '')) + ' · '
      + esc(String(f.ts || '')) + ' · 这些判断是按公开数据推算的，不是当天实时收购价，卖粮前再问问当地粮点</div>'
      + '</details>'
    : '';
  out.innerHTML =
    '<div style="display:flex; align-items:baseline; gap:10px; flex-wrap:wrap">'
    + '<span class="badge badge-ok">' + esc(String(f.forecast_year || '')) + ' 年预测</span>'
    + '<span class="mono" style="font-size:30px; font-weight:600; color:var(--accent); line-height:1">'
    +   esc(String(f.low_yuan_per_jin)) + '<span style="font-size:16px"> ~ </span>'
    +   esc(String(f.high_yuan_per_jin))
    +   ' <span style="font-size:14px; font-weight:400">元/斤</span></span>'
    + '<span class="mono" style="font-size:13px; color:var(--txt-2)">≈ '
    +   esc(String(f.low_yuan_per_ton)) + '~' + esc(String(f.high_yuan_per_ton)) + ' 元/吨</span>'
    + (cLv ? '<span class="badge badge-mute">把握：' + esc(cLv) + '</span>' : '')
    + '</div>'
    + (l.trend ? '<div class="mt8" style="font-size:13.5px; line-height:1.7">'
        + '<span class="dim">行情判断：</span><b style="font-weight:600">' + esc(String(l.trend)) + '</b></div>' : '')
    + (l.farm_advice ? '<div class="mt8" style="font-size:12px; line-height:1.75; padding:8px 12px;'
        + 'border-left:3px solid var(--accent); background:var(--surface-2); border-radius:0 8px 8px 0">'
        + '<span class="dim">给您的主意：</span>' + esc(String(l.farm_advice)) + '</div>' : '')
    + (risks ? '<div class="mt8" style="font-size:12px; color:var(--warn)">风险：' + risks + '</div>' : '')
    + detail;
}


function renderHarvest(e){
  const box = $('hvOut');
  if (!e || !e.llm){ box.style.display = 'none'; box.innerHTML = ''; return; }
  const l = e.llm || {};
  const fy = l.farm_yield || {};
  const inc = l.income || {};
  const gross = Number(inc.gross_yuan), cost = Number(inc.cost_yuan_est);
  const net = (isFinite(gross) && isFinite(cost)) ? gross - cost : null;
  const est = Number(fy.est_yield_kg_per_mu), baseY = Number(fy.base_yield_kg_per_mu);
  const loss = Number(fy.loss_pct);
  const conf = String(l.confidence || '');
  const hLv = (conf.match(/^高|^中|^低/) || [''])[0];
  const hWhy = conf.replace(/^高|^中|^低/, '').replace(/^[，,,:：\s]+/, '').trim();
  /* 产量公式（后端规则引擎计算，可复算）：KPI 主数 = 公式结果 */
  const fm = e.formula || { potential_kg: baseY, water_pct: isFinite(loss) ? loss : 0,
    pest_kg: 0, disease_kg: 0, est_kg: est, formula_text: '', steps: [] };
  const fmEst = isFinite(Number(fm.est_kg)) ? Number(fm.est_kg) : est;
  const diff = Math.abs(fmEst - est);
  const diffNote = (est && diff / fmEst > 0.10)
    ? ('注意：大模型给的亩产（' + fmt(est, '') + ' kg/亩）与公式（' + fmt(fmEst, '')
      + ' kg/亩）差了 ' + Math.round(diff / fmEst * 100) + '%，以公式为准。') : '';
  const sec = (title, text) => (text ? '<div class="mt8" style="font-size:12px; line-height:1.75">'
    + '<span class="dim">' + esc(title) + '：</span>' + esc(String(text)) + '</div>' : '');
  /* 因素矩阵：按四类分组（收进折叠，属第二层级） */
  const factors = Array.isArray(l.price_factors) ? l.price_factors : [];
  const matrix = HV_CATS.map((cat) => {
    const rows = factors.filter((f) => String(f.category || '').includes(cat.slice(0, 2))
      || String(f.category || '') === cat);
    if (!rows.length) return '';
    return '<div class="mt8" style="font-size:12px; color:var(--accent)">' + esc(cat)
      + '<span class="dim" style="font-size:11px">（' + rows.length + ' 件）</span></div>'
      + rows.map((f) => {
        const dir = HV_DIR_BADGE[String(f.direction)] || 'badge-mute';
        return '<div class="list-item" style="align-items:flex-start">'
          + '<span style="flex:1; min-width:0; font-size:12px; line-height:1.65">'
          + '<b style="font-weight:600">' + esc(String(f.name || '')) + '</b>'
          + '<span class="dim" style="display:block; font-size:12px">' + esc(String(f.note || '')) + '</span></span>'
          + '<span style="flex:0 0 auto; display:flex; gap:4px">'
          + '<span class="badge ' + dir + '">' + esc(String(f.direction || '中性')) + '</span>'
          + '<span class="badge badge-mute">' + esc(String(f.weight || '')) + '</span>'
          + '</span></div>';
      }).join('');
  }).join('');
  const ff = Array.isArray(fy.factors) ? fy.factors.map((x) =>
    '<span class="badge badge-mute" style="font-weight:400">' + esc(String(x.name || '')) + '</span>'
    + '<span class="dim" style="font-size:12px"> ' + esc(String(x.note || '')) + '</span>').join('<br>') : '';
  const fl = e.forecast_link;
  const fmt = (v, suf) => (isFinite(Number(v)) ? esc(String(Math.round(Number(v) * 10) / 10)) + suf : '--');
  const kpi = (label, big, unit, sub) => '<div style="flex:1 1 220px; border:1px solid var(--line-soft);'
    + ' border-radius:10px; padding:14px 16px; background:var(--surface-2)">'
    + '<div class="dim" style="font-size:12px">' + esc(label) + '</div>'
    + '<div class="mono" style="font-size:30px; font-weight:600; color:var(--accent); line-height:1.15">'
    + big + ' <span style="font-size:14px; font-weight:400">' + esc(unit) + '</span></div>'
    + '<div class="dim" style="font-size:12px; margin-top:4px">' + esc(sub) + '</div></div>';
  box.innerHTML =
    '<div style="display:flex; align-items:baseline; gap:8px; flex-wrap:wrap">'
    + '<span class="badge badge-ok">' + esc(String(e.year || '')) + ' 年收成预估</span>'
    + '<span style="font-size:12px; color:var(--txt-2)">' + esc(String(e.region || '')) + '</span>'
    + (hLv ? '<span class="badge badge-mute">把握：' + esc(hLv) + '</span>' : '')
    + '</div>'
    + '<div style="display:flex; gap:12px; flex-wrap:wrap; margin-top:12px">'
    +   kpi('咱家一亩地能打多少粮', fmt(fmEst, ''), 'kg/亩',
           '潜力 ' + fmt(fm.potential_kg, '') + ' × 水分 −' + esc(String(fm.water_pct)) + '% − 虫 '
           + esc(String(fm.pest_kg)) + 'kg − 病 ' + esc(String(fm.disease_kg)) + 'kg（公式可复算）')
    +   kpi(net !== null ? '一亩地能挣多少钱' : '一亩地毛收入', net !== null ? fmt(net, '') : fmt(gross, ''), '元',
           '毛收入 ' + fmt(gross, ' 元') + ' · 成本估算 ' + fmt(cost, ' 元'))
    + '</div>'
    + (l.advice ? '<div class="mt8" style="font-size:12px; line-height:1.75; padding:8px 12px;'
        + 'border-left:3px solid var(--accent); background:var(--surface-2); border-radius:0 8px 8px 0">'
        + '<span class="dim">给您的主意：</span>' + esc(String(l.advice)) + '</div>' : '')
    + (Array.isArray(l.risks) && l.risks.length
        ? '<div class="mt8" style="font-size:12px; color:var(--warn)">风险：'
          + l.risks.map((x) => esc(String(x))).join('；') + '</div>' : '')
    + '<details class="fold mt8"><summary>更细的账（产量公式逐项 / 影响收成的因素 / 周口和全国的情况 / 哪些事影响价格'
      + (factors.length ? ' · ' + factors.length + ' 件' : '') + '）</summary>'
    +   '<div class="mt8" style="font-size:12px; color:var(--accent)">产量公式（可复算）</div>'
    +   '<div class="mono" style="font-size:12px; margin-top:4px">' + esc(String(fm.formula_text || '')) + '</div>'
    +   (fm.steps || []).map((x) => '<div class="mt4" style="font-size:12px; line-height:1.7">'
        + '<b style="font-weight:600">' + esc(String(x.label)) + '</b>：<span class="mono">'
        + esc(String(x.value)) + '</span><span class="dim"> — ' + esc(String(x.note || '')) + '</span></div>').join('')
    +   (diffNote ? '<div class="mt4" style="font-size:12px; color:var(--warn)">' + esc(diffNote) + '</div>' : '')
    +   (hWhy ? '<div class="mt8" style="font-size:12px; line-height:1.75"><span class="dim">把握是这么说的：</span>' + esc(hWhy) + '</div>' : '')
    +   (fy.chain ? '<div class="mt8" style="font-size:12px; line-height:1.75">'
        + '<span class="dim">大模型的看法：</span>' + esc(String(fy.chain)) + '</div>' : '')
    +   (ff ? '<div class="mt8" style="line-height:1.9"><span class="dim" style="font-size:12px">影响收成的因素：</span><br>' + ff + '</div>' : '')
    +   sec('口径', inc.note)
    +   '<div class="mt8" style="font-size:12px; color:var(--accent)">周口和全国的粮食情况</div>'
    +   sec('周口本地', l.region_outlook) + sec('全国', l.national_outlook)
    +   '<div class="mt8" style="font-size:12px; color:var(--accent)">哪些事会影响玉米价钱</div>'
    +   (matrix || '<div class="dim mt4" style="font-size:12px">模型未给出因素矩阵</div>')
    +   '<div class="dim mt12" style="font-size:11px">模型 ' + esc(String(e.model || '')) + ' · ' + esc(String(e.ts || '')) + '</div>'
    + (fl ? '<div class="dim mt8" style="font-size:11px">接着看：' + esc(String(fl.year))
      + ' 年价格预测 ' + esc(String(fl.low_yuan_per_ton)) + '~' + esc(String(fl.high_yuan_per_ton))
      + ' 元/吨（约 ' + esc(String(fl.low_yuan_per_jin)) + '~' + esc(String(fl.high_yuan_per_jin))
      + ' 元/斤）· 看上面「明年玉米啥价」那张卡</div>' : '')
    + '</details>';
  box.style.display = '';
}


/* ⑦ 报警记录 + 确认 */
async function loadAlarms(){
  if (!guardOffline()) return;
  const box = $('tvAlarmList');
  box.innerHTML = '<div class="list-item dim">加载中…</div>';
  const r = await fetchJSON('/api/alarms', 15000);
  const items = (r && r.items) || [];
  box.innerHTML = items.length ? items.slice(0, 20).map((a) =>
    '<div class="list-item">'
    + '<span class="mono dim" style="flex:0 0 62px">' + esc(String(a.ts || '').slice(11, 16)) + '</span>'
    + '<span style="flex:1;min-width:0">' + esc(a.title || '')
    + '<span class="dim" style="display:block;font-size:11px">' + esc(a.detail || a.source || '') + '</span></span>'
    + '<span class="badge ' + (a.handled ? 'badge-ok' : 'badge-warn') + '">'
    +   esc(a.handled ? '已处置' : (a.level || '未处置')) + '</span>'
    + (a.handled ? '' : ' <button class="btn btn-ghost btn-sm" data-ack="' + esc(a.id) + '">确认</button>')
    + '</div>').join('')
    : '<div class="list-item dim">暂无报警</div>';
}


/* ⑧ 启动时补拉：城市列表 + 后端待处理处方 */
async function loadPendingPrescription(){
  const r = await fetchJSON('/api/ai/pending', 15000);
  if (r && r.ok && r.rx){ RX = r.rx; RX_SOURCE = 'llm'; renderPrescription(); }
}

function bootExtraOnce(){
  if (BOOT_EXTRA_DONE || !LIVE) return;
  BOOT_EXTRA_DONE = true;
  loadWeatherCities();
  loadPendingPrescription();
}


async function refreshState(){
  const s = await fetchJSON('/api/state', 3000);
  if (s && (s.ok || s.env)){ mergeState(s); renderAll(); }
}

function guardOffline(){
  if (LIVE) return true;
  toast('后台未连接，该操作需要后台运行', 'warn');
  return false;
}


/* ---- 点照片 → 生成针对这一只虫的处置方案（2026-11-24） ---- */
function ppSec(title, items){
  if (!items || !items.length) return '';
  return '<div class="pp-sec"><h4>' + esc(title) + '</h4><ul>'
    + items.map((t) => '<li>' + esc(t) + '</li>').join('') + '</ul></div>';
}

function renderPestPlan(p){
  $('ppName').textContent = p.name_cn || p.cn || '未知虫害';
  $('ppAlias').textContent = p.alias ? ('别名：' + p.alias) : '';
  let html = '';
  if (p.damage){
    html += '<div class="pp-sec"><h4>危害特征</h4><div style="font-size:12.5px;line-height:1.85;color:var(--txt-2)">'
      + esc(p.damage) + '</div></div>';
  }
  html += ppSec('立即处置', p.immediate);
  html += ppSec('用药建议', p.chemical);
  html += ppSec('农艺 / 生态措施', p.agronomy);
  html += ppSec('安全与注意', p.safety);
  $('ppBody').innerHTML = html || '<div class="dim" style="font-size:12px">暂无方案</div>';
  const src = p.source === 'llm'
    ? ('AI 生成 · ' + (p.model || '大模型'))
    : '本地知识库（大模型未启用或调用失败）';
  setText('ppSrc', src + (p.elapsed_s ? ' · 耗时 ' + p.elapsed_s + 's' : ''));
}

async function openPestPlan(){
  if (!PI_SHOT) return;
  const det = PI_SHOT.det || {};
  const pc = det.per_class || {};
  const keys = Object.keys(pc);
  $('ppImg').src = API_BASE + PI_SHOT.url + '?t=' + Date.now();
  $('pestMask').style.display = 'grid';
  $('ppBody').innerHTML = '<div class="dim" style="font-size:12px">正在生成方案…</div>';
  $('ppSrc').textContent = '';
  $('ppMeta').textContent = '拍照 ' + (PI_SHOT.ts || '') + (keys.length ? ' · 检出 ' + keys.length + ' 类' : ' · 本帧未检出');
  if (!keys.length){
    $('ppName').textContent = '未检出虫害';
    $('ppAlias').textContent = '';
    $('ppBody').innerHTML = '<div class="pp-sec"><h4>说明</h4><div style="font-size:12.5px;line-height:1.85;color:var(--txt-2)">'
      + '这张照片里模型没有认出害虫。把镜头靠近虫体、保证光照，再点一次「拍照识别」即可。</div></div>';
    return;
  }
  const cls = keys.reduce((a, k) => (pc[k] > pc[a] ? k : a), keys[0]);
  const info = CLS_INFO[cls] || {};
  const cn = info.cn || cls;
  const area = (det.per_class_area || {})[cls];
  const level = area >= 15 ? '重度' : area >= 5 ? '中度' : '轻度';
  /* 先给本地兜底，不让用户对着空的等大模型 */
  renderPestPlan({ name_cn: cn, damage: info.desc,
    immediate: ['人工复核识别结果，确认虫种与虫口密度'],
    chemical: info.advice ? [info.advice] : [],
    agronomy: PEST_SEASON[cls] ? [PEST_SEASON[cls]] : [],
    safety: [], source: 'local' });
  const r = await postJSON('/api/ai/pest-advice',
    { cls, cn, conf: det.max_conf, area_pct: area, count: pc[cls], level }, 60000);
  if (r && r.ok) renderPestPlan(r);
  else toast((r && r.msg) || '方案生成失败，已用本地知识库兜底', 'warn');
}


/* ---- 问问一（大模型）---- */
function pushChat(role, text, meta){
  const box = $('chatList');
  const el = document.createElement('div');
  el.className = 'chat-item' + (role === 'me' ? ' me' : '');
  el.innerHTML = '<div class="chat-avatar">' + (role === 'me' ? '我' : role === 'err' ? '!' : '禾') + '</div>'
    + '<div class="chat-bubble"></div>';
  el.querySelector('.chat-bubble').textContent = meta ? (text + '\n\n' + meta) : text;
  box.appendChild(el);
  /* 2026-11-23 内存审计：长会话下聊天 DOM 无限追加会缓慢吃内存，只保留最近 60 条 */
  while (box.children.length > 60) box.removeChild(box.firstElementChild);
  box.scrollTop = box.scrollHeight;
  return el;
}

async function askAI(){
  const q = need('askInput');
  if (!q){ toast('先输入问题', 'warn'); return; }
  if (!guardOffline()) return;
  $('askInput').value = '';
  pushChat('me', q);
  const pending = pushChat('ai', '思考中…');
  const r = await postJSON('/api/ai/analyze', { prompt: q, include_state: true }, 130000);
  pending.remove();
  if (r.ok) pushChat('ai', r.text || '（无返回内容）',
    r.model ? (r.model + ' · ' + (r.elapsed_s || '--') + ' s') : '');
  else pushChat('err', r.msg || '调用失败');
}


function renderSettingsTags(){
  const plot = STATE.plot || {};
  setText('tagPlot', (plot.crop || '--') + ' · ' + (plot.growth_stage || '--'));
  const llm = (STATE.ai && STATE.ai.llm) || {};
  setText('tagLlm', llm.ready ? (llm.model || '就绪') : '未就绪');
  const md = STATE.model || {};
  setText('tagModel', md.ready ? ((md.classes || []).length + ' 类') : '未加载');
  setText('tagDataset', (STATE.dataset && STATE.dataset.count) != null ? STATE.dataset.count : '--');
  const au = STATE.auth || {};
  setText('tagSec', au.required ? '强制登录' : '免登录');
  setText('tagTrain', (STATE.train && STATE.train.status) || 'idle');
}
