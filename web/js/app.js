/* 禾眸智鉴 · 一屏总览：执行语句 / 常量 / 状态（自内联 <script> 原样外置，顺序与原文一致）
 * 依赖 js/functions.js 先加载；本文件里的函数调用都发生在 DOMContentLoaded 之后。 */


/* ══════════════════════════════════════════════════════════════
   0. 内置快照（后端未启动时的兜底，字段名与 /api/state 对齐）
   ══════════════════════════════════════════════════════════════ */
const SNAPSHOT = {
  ts: '2026-11-19 16:20:08',
  env_age_s: 12,
  plot: { name: '试验田 · 东 3 号', crop: '夏玉米', growth_stage: '拔节期' },
  env: { temp: 28.4, humidity: 76.2, soil_temp: 24.1, soil_moisture: 61.3,
         light: 7420, co2: 512, valid: true, source: 'IVS 采集器', rain_forecast: 11.4,
         soil_source: 'measured' },
  env_metrics: {
    temp:          { label: '空气温度', value: 28.4, unit: '℃',  min: 0,   max: 45,    opt: [18, 32],   status: 'ok' },
    humidity:      { label: '空气湿度', value: 76.2, unit: '%',  min: 0,   max: 100,   opt: [50, 80],   status: 'ok' },
    soil_temp:     { label: '土壤温度', value: 24.1, unit: '℃',  min: 0,   max: 45,    opt: [15, 30],   status: 'ok' },
    soil_moisture: { label: '土壤含水', value: 61.3, unit: '%',  min: 0,   max: 100,   opt: [65, 85],   status: 'warn' },
    light:         { label: '光照强度', value: 7420, unit: 'lx', min: 0,   max: 12000, opt: [800, 10000], status: 'ok' },
    co2:           { label: 'CO₂ 浓度', value: 512,  unit: 'ppm', min: 300, max: 900,  opt: [380, 700], status: 'ok' }
  },
  camera: { online: false, fps: 0, width: 0, height: 0, detection: { enabled: false, infer_ms: 0 } },
  pest: { count: 6.5, count_low: 4.0, count_high: 9.0, area_pct: 7.8, source: 'vision' },
  triage: {
    overall: { grade: 2, label: '2级 中度' },
    pest:    { label: '中度', count: 6.5, area_pct: 7.8 },
    disease: { label: '轻度', count: 4,   area_pct: 3.2 },
    routes: ['物理+生物防治优先', '局部定点处理，不全田喷药']
  },
  detection: {
    enabled: true, infer_ms: 38.6, conf: 0.35, total: 6.5,
    count_low: 4.0, count_high: 9.0,
    per_class: { '玉米螟': 4.0, '蚜虫': 2.5 },
    per_class_area: { '玉米螟': 5.1, '蚜虫': 2.7 },
    class_names: ['玉米螟', '蚜虫'], segments: []
  },
  decision: {
    pdi: { score: 62.4, level: '预警', h_points: 24.1, t_points: 16.8, p_points: 21.5 },
    crop: '夏玉米', stage: '拔节期',
    count: 6.5, count_low: 4.0, count_high: 9.0,
    predicted_count: 9.2, predicted_high: 12.4,
    threshold: 10, over_threshold: false,
    humidity_factor: 1.18, unit_loss_yuan: 3.6, rain_next_h: 11.4,
    severity: { label: '2级 中度' }, confidence: '中',
    best_name: '方案B · 定点生物制剂',
    best_net: 128,
    reason: 'PDI 62.4 处于预警区（50~75），湿度贡献最高；虫口 6.5 头/图未超经济阈值 10，'
          + '但未来 6h 有 11.4 mm 降雨，喷药窗口不足，因此排除全田化学防治，改走定点生物制剂 + 天敌释放。',
    plans: [
      { key: 'chem', name: '方案A · 全田化学点喷', net: 46,  cost: 58, efficacy: 0.92, blocked: '降雨窗口不足 6h，喷药被拦截', recommended: false, excluded: true },
      { key: 'bio',  name: '方案B · 定点生物制剂', net: 128, cost: 42, efficacy: 0.78, blocked: '', recommended: true,  excluded: false },
      { key: 'nat',  name: '方案C · 天敌释放（赤眼蜂）', net: 96,  cost: 36, efficacy: 0.64, blocked: '', recommended: false, excluded: false },
      { key: 'none', name: '方案D · 仅监测不处置', net: 12,  cost: 0,  efficacy: 0,    blocked: '预测 3 天后超阈值，风险累积', recommended: false, excluded: true }
    ]
  },
  prescription: {
    source: 'llm', attention: '需处置', model: 'deepseek-chat', elapsed_s: 6.8,
    headline: { crop: '夏玉米', stage: '拔节期' },
    guidance: '保持现有水肥节奏，暂不灌溉（墒情 61.3% 接近下限但 48h 内有雨）。'
            + '病虫害走定点处置：只处理东侧 3 行，用药后 6 小时内避免灌水。',
    summary: '本次处置成本 42 元/亩、防效 0.78、净收益 128 元/亩，为四方案中最优。',
    actions: [
      { seq: 1, plan: 'bio', relay_name: '农药喷灌（通道2）', target: 'relay-02', state: 'ready',   duration_s: 600,  state_note: '已接线，MQTT QoS1 可下发' },
      { seq: 2, plan: 'bio', relay_name: '土壤喷灌（通道1）', target: 'relay-01', state: 'blocked', duration_s: 300, state_note: '联锁：喷药后 6h 内禁止灌水' }
    ],
    cautions: ['雨窗喷药拦截', '用药次数与间隔', '墒情上限联锁']
  },
  /* 平台/执行层：字段名与 GET /api/state 的 platform 完全对齐，名称直接沿用 ivms 实验台 */
  platform: {
    name: 'KPC 智慧农业实验台（ivms.ivms）',
    online: 0,
    interlock: { enabled: true, soil_moisture_max: 75, night_light_max: 1200 },
    relays: [
      { id: 1, name: '土壤喷灌（继电器通道1）', device: '土壤喷灌', plan: 'water', on: false, wired: true,
        token: 1, remaining_s: null, duration_s: null, since: null, last_msg: null,
        ack_ok: null, ack_msg: null, ack_ts: null, record_count: 0, record_ts: null, flow_mm_per_h: 6.0 },
      { id: 2, name: '农药喷灌（继电器通道2）', device: '农药喷灌', plan: 'spray', on: false, wired: true,
        token: 1, remaining_s: null, duration_s: null, since: null, last_msg: null,
        ack_ok: null, ack_msg: null, ack_ts: null, record_count: 0, record_ts: null, flow_mm_per_h: null },
      { id: 3, name: '杀虫灯（继电器通道3）', device: '杀虫灯', plan: 'lamp', on: false, wired: true,
        token: null, remaining_s: null, duration_s: null, since: null, last_msg: null,
        ack_ok: null, ack_msg: null, ack_ts: null, record_count: 0, record_ts: null, flow_mm_per_h: null },
      { id: 4, name: '照明灯（继电器通道4）', device: '照明灯', plan: null, on: false, wired: true,
        token: 1, remaining_s: null, duration_s: null, since: null, last_msg: null,
        ack_ok: null, ack_msg: null, ack_ts: null, record_count: 0, record_ts: null, flow_mm_per_h: null },
      { id: 5, name: '备用 05', device: null, plan: null, on: false, wired: false,
        token: null, remaining_s: null, last_msg: null, ack_ok: null, ack_msg: null, record_count: 0 },
      { id: 6, name: '备用 06', device: null, plan: null, on: false, wired: false,
        token: null, remaining_s: null, last_msg: null, ack_ok: null, ack_msg: null, record_count: 0 },
      { id: 7, name: '备用 07', device: null, plan: null, on: false, wired: false,
        token: null, remaining_s: null, last_msg: null, ack_ok: null, ack_msg: null, record_count: 0 },
      { id: 8, name: '备用 08', device: null, plan: null, on: false, wired: false,
        token: null, remaining_s: null, last_msg: null, ack_ok: null, ack_msg: null, record_count: 0 }
    ],
    devices: [
      { name: '火焰模拟器', role: '模拟量传感器', type: '传感器' },
      { name: '火焰传感器', role: '模拟量传感器', type: '传感器' },
      { name: '网关', role: '边缘网关，MQTT 上云', type: '网络' },
      { name: '协调器', role: 'ZigBee/LoRa 组网协调', type: '网络' },
      { name: '继电器', role: '5V 供电', type: '执行器' },
      { name: '电源 5V 2A', role: '5V 2A', type: '电源' },
      { name: '智能农业数据采集器', role: '汇聚多路传感器，经协调器上报', type: '采集器' },
      { name: '土壤喷灌', role: '继电器通道1 · 12V 供水灌溉', type: '执行器' },
      { name: '农药喷灌', role: '继电器通道2 · 12V 供药喷施', type: '执行器' },
      { name: '空气温度模拟器', role: '量程 0~100 ℃', type: '传感器' },
      { name: '空气湿度模拟器', role: '量程 0~100 %', type: '传感器' },
      { name: '土壤温度模拟器', role: '量程 0~100 ℃', type: '传感器' },
      { name: '土壤湿度模拟器', role: '量程 0~100 %', type: '传感器' },
      { name: '光照度模拟器', role: '量程 0~10000 流明', type: '传感器' },
      { name: 'CO2浓度模拟器', role: '量程 0~10000 ppm', type: '传感器' },
      { name: '杀虫灯', role: '继电器通道3 · 物理诱杀', type: '执行器' },
      { name: '照明灯', role: '继电器通道4 · 田间补光', type: '执行器' },
      { name: '红外热感模拟器', role: '模拟量传感器', type: '传感器' },
      { name: '红外热感传感器', role: '模拟量传感器', type: '传感器' },
      { name: '电源 12V 1A ×4', role: '12V 1A', type: '电源' }
    ]
  },
  safety: { spray_count: 1, spray_max: 3 },
  last_ack: { msg: '农药喷灌已确认关闭', ts: '2026-11-19 15:44:36' },
  mqtt: { connected: true, host: '127.0.0.1', port: 1883, msgs: 58214, pkts: 12046,
          last_ts: '2026-11-19 16:20:08', text: 'hemou/env → 6 字段 · hemou/ack → relay-02 closed' },
  model: { ready: true, path: 'models/best.pt', classes: ['玉米螟', '蚜虫', '褐斑病', '锈病'], error: '' },
  ai: { llm: { ready: true, model: 'deepseek-chat', base_url: 'https://api.deepseek.com/v1' } },
  auth: { required: false, bound_host: '127.0.0.1', session_hours: 12, has_password: false },
  simulator: { running: false },
  /* 快照里的天气：字段名与 GET /api/weather 完全对齐，避免上线后静默变成 -- */
  weather: {
    city: '川汇', province: '河南', parent_city: '周口',
    fetched_at: '2026-11-19 16:55:26', stale: false,
    rain_24h: 0.0, rain_48h: 0.0, rain_72h: 0.0, rain_6h: 0.0,
    rain_estimated: false, rain_location: 'Zhoukou',
    now: { temp: 12.0, humidity: 30.0, weather: '晴', wind: '西风 2 级', aqi: 36, rain_24h: 0.0, obs_time: '16:30' },
    sources: { daily: '官方 7 天', now: '官方实况', rain: '所属市参考' },
    days: [
      { date: '2026-11-19', week: '今天', type: '多云转晴', high: 13, low: 1, rain_mm: 0.0 },
      { date: '2026-11-20', week: '明天', type: '晴',       high: 13, low: 2, rain_mm: 0.0 },
      { date: '2026-11-21', week: '后天', type: '晴',       high: 14, low: 3, rain_mm: 0.0 },
      { date: '2026-11-22', week: '周日', type: '多云',     high: 12, low: 4, rain_mm: 0.0 },
      { date: '2026-11-23', week: '周一', type: '阴转多云', high: 10, low: 3, rain_mm: 0.0 },
      { date: '2026-11-24', week: '周二', type: '多云',     high: 11, low: 2, rain_mm: 0.0 },
      { date: '2026-11-25', week: '周三', type: '晴',       high: 12, low: 1, rain_mm: 0.0 }
    ]
  },
  timeline: [
    { ts: '2026-11-19 16:18:42', group: 'vision', title: '检出玉米螟 4 头 · 蚜虫 2.5 头', detail: '面积占比 7.8%，分级 2 级中度', status: 'ok' },
    { ts: '2026-11-19 16:05:11', group: 'weather', title: '天气刷新 · 未来 24h 雨量 11.4 mm', detail: '周口商水 · 东风 2 级', status: 'ok' },
    { ts: '2026-11-19 15:44:36', group: 'relay',  title: '农药喷灌 关闭并回执', detail: '持续 600 秒 · QoS1 已确认', status: 'ok' }
  ]
};


/* ══════════════════════════════════════════════════════════════
   1. 工具函数
   ══════════════════════════════════════════════════════════════ */
const $ = (id) => document.getElementById(id);

const setText = (id, v) => {
  const el = $(id); if (!el) return;
  v = (v === null || v === undefined || v === '') ? '--' : String(v);
  if (el.textContent !== v) el.textContent = v;   // 同值不写 DOM：轮询期间不再无谓失效
};

/* 丝滑关键：innerHTML 先比对后写入——数据没变的区块整体跳过重建，
   悬停/焦点/文本选区不再被 2 秒轮询打断，布局与绘制开销大幅下降 */
const HTML_MEMO = new WeakMap();

const setHTMLIfChanged = (el, html) => {
  if (HTML_MEMO.get(el) === html) return false;
  el.innerHTML = html; HTML_MEMO.set(el, html);
  return true;
};

const fmt = (v, d = 1, suffix = '') => (v === null || v === undefined || v === '' || isNaN(Number(v))) ? '--' : Number(v).toFixed(d) + suffix;

const ago = (s) => (s === null || s === undefined) ? '--'
  : s < 60 ? s + ' 秒前' : s < 3600 ? Math.floor(s / 60) + ' 分钟前' : Math.floor(s / 3600) + ' 小时前';

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));


/* 用户手动选中的方案 key；null = 跟随后端推荐 */
let SELECTED_PLAN = null;

let CLS_PICK = null;

let CLS_LAST_SNAP = 0;

let PI_PICK = null;

let PI_SHOT = null;
   /* 2026-11-24：拍照识别结果（照片 + 当帧检测明细），非空时右侧锁定显示拍照结果 */

/* 2026-11-26 移植自 v4.0：大屏定格照片状态
   { kind:'capture'|'upload', previewUrl, shotUrl, objectUrl, name, ts, det, best, pending }
   PI_SHOT 仍作为右侧卡片的兼容别名（与 STAGE_SHOT 同一个对象） */
let STAGE_SHOT = null;

/* 类别展示名 + 识别说明（模型输出英文时转中文；未知类别原样显示） */
const CLS_INFO = {
  /* 2026-11-24：当前 YOLO 模型（玉米害虫 15 类）输出的英文类名，原先一个都没收录，
     导致识别出虫时右侧只能显示 grub / corn borer 这种英文。以下按模型类名精确建键。 */
  'grub': {
    cn: '蛴螬（金龟子幼虫）', desc: '体乳白弯曲呈「C」形，三对胸足发达，躲在土中啃食玉米种子与幼根，造成缺苗断垄。',
    advice: '播种前土壤处理（辛硫磷颗粒剂），生长期发现断苗及时扒土查虫，夜间可灯光诱杀成虫。'
  },
  'mole cricket': {
    cn: '蝼蛄', desc: '前足特化为开掘足，在表土钻隧道，咬食种子和根茎，地表常见虚土隧道。',
    advice: '毒谷/毒饵诱杀效果最好，结合灌水后撒药；秋季深翻破坏越冬虫道。'
  },
  'wireworm': {
    cn: '金针虫', desc: '幼虫细长坚硬呈黄褐色针状，蛀入种子、根茎内部，造成枯心苗。',
    advice: '种子包衣（吡虫啉/噻虫嗪）为主，重发田块沟施颗粒剂；避免连作与未腐熟有机肥。'
  },
  'white margined moth': {
    cn: '白边地老虎', desc: '成虫前翅有明显白边，幼虫夜间出土咬断幼苗基部，白天潜伏土缝。',
    advice: '糖醋液/黑光灯诱杀成虫，幼龄期用氯虫苯甲酰胺喷雾或撒毒土于根际。'
  },
  'black cutworm': {
    cn: '小地老虎', desc: '幼虫黑褐色，受惊卷缩成环，常将幼苗齐地面咬断拖入洞中。',
    advice: '清晨查断苗、扒土捕虫；用糖醋液+黑光灯诱蛾，三龄前喷药防治。'
  },
  'large cutworm': {
    cn: '大地老虎', desc: '体型较地老虎更大，食量大，一夜可咬断多株幼苗，多发生于低洼潮湿地块。',
    advice: '同小地老虎：诱杀成虫 + 幼龄期药剂，注意田间排水降湿。'
  },
  'yellow cutworm': {
    cn: '黄地老虎', desc: '幼虫黄褐色，危害方式与地老虎一致，春秋两季均有发生。',
    advice: '秋耕灭茬压低越冬基数，苗期重点巡查，必要时药剂灌根。'
  },
  'red spider': {
    cn: '红蜘蛛（叶螨）', desc: '叶片出现密集黄白小点，翻叶背可见红色螨体与细丝网，高温干旱爆发快。',
    advice: '点片发生时用螺螨酯/联苯肼酯重点喷叶背，避免盲目全田用药保护天敌。'
  },
  'corn borer': {
    cn: '玉米螟', desc: '幼虫钻蛀茎秆和穗轴，叶面排孔与蛀道明显，严重时折秆、穗腐。',
    advice: '心叶末期撒颗粒剂或释放赤眼蜂；穗期防穗部钻蛀，秸秆粉碎灭越冬幼虫。'
  },
  'army worm': {
    cn: '粘虫', desc: '幼虫体侧有纵条纹，群集暴食叶片，可成群迁移，暴发时几天吃光叶片。',
    advice: '三龄前是防治关键，用甲维盐/氯虫苯甲酰胺；成虫期用糖醋液和黑光灯监测。'
  },
  'aphids': {
    cn: '蚜虫', desc: '群集嫩叶和心叶吸汁，叶片卷曲发黄，分泌蜜露诱发煤污，还传播病毒病。',
    advice: '点片挑治，用吡虫啉/噻虫嗪或释放瓢虫草蛉；避免偏施氮肥造成徒长。'
  },
  'Potosiabre vitarsis': {
    cn: '白星花金龟', desc: '成虫体表有白色星状斑点，啃食花丝、嫩穗和灌浆籽粒，造成缺粒秕粒。',
    advice: '利用其趋甜性设置糖醋液诱杀；成虫盛期喷施高效氯氟氰菊酯，注意避开授粉高峰。'
  },
  'peach borer': {
    cn: '桃蛀螟', desc: '幼虫蛀入穗轴和籽粒，蛀孔外堆虫粪，常与玉米螟混发。',
    advice: '穗期喷药防蛀，清除田间残穗和秸秆；可与玉米螟防治同步进行。'
  },
  'bollworm': {
    cn: '棉铃虫', desc: '幼虫蛀食嫩穗、花丝和籽粒，蛀孔较大，一条幼虫可为害多个穗。',
    advice: '成虫期用性诱剂/黑光灯监测，卵孵化盛期至二龄前用药（氯虫苯甲酰胺等）。'
  },
  'fall armyworm': {
    cn: '草地贪夜蛾', desc: '心叶被啃成窗孔状并堆积大量虫粪，头部有倒 Y 纹、末节四点呈方形排列。',
    advice: '重点查心叶，低龄幼虫期用药最有效；轮换药剂并保护天敌，注意迁飞监测。'
  },
  'Corn Borers': {
    cn: '玉米螟', desc: '幼虫钻蛀茎秆、穗轴和果穗，叶面常见排孔与虫粪，严重时折秆、穗腐。',
    advice: '重点查心叶和穗部；可释放赤眼蜂或喷施苏云金杆菌，化学防治避开高温和雨前。'
  },
  'Corn Earworms': {
    cn: '玉米穗虫', desc: '幼虫取食籽粒和穗轴，穗顶常有虫粪与残渣，易诱发穗腐。',
    advice: '穗期是防治关键；可选用氯虫苯甲酰胺等药剂，注意安全间隔期，雨后补查。'
  },
  '玉米大斑病': {
    cn: '玉米大斑病', desc: '叶片出现长梭形灰褐色病斑，严重时连片枯死，多雨低温易流行。',
    advice: '发病初期喷施苯醚甲环唑·丙环唑，及时清除病叶，避免密植郁闭。'
  },
  '玉米小斑病': {
    cn: '玉米小斑病', desc: '叶片散生椭圆形黄褐色小斑，高温高湿扩展快。',
    advice: '加强通风降湿，发病初期用代森锰锌或嘧菌酯类药剂防治。'
  },
  '玉米普通锈病': {
    cn: '玉米普通锈病', desc: '叶片两面散生铁锈色/橙褐色圆形隆起夏孢子堆，表皮破裂散出锈粉。',
    advice: '多发于中温多雨寡照天气，建议飞防喷施肟菌·戊唑醇，并补磷钾叶面肥增强抗逆。'
  },
  '草地贪夜蛾虫蚀叶': {
    cn: '草地贪夜蛾虫蚀叶', desc: '叶片被啃食成窗孔状或撕裂状，心叶内常见幼虫和大量虫粪。',
    advice: '重点查心叶，低龄幼虫期用药效果最好，注意轮换药剂并保护天敌。'
  },
  '生理性缺氮黄叶': {
    cn: '生理性缺氮黄叶', desc: '下部老叶先均匀发黄，叶脉间失绿，非病斑状，常与脱肥或积水有关。',
    advice: '结合土壤墒情追施氮肥，叶面补喷尿素/氨基酸；排除渍害和根系损伤。'
  },
  '健康浓绿叶片': {
    cn: '健康浓绿叶片', desc: '叶色浓绿、叶面完整，无明显病斑或虫孔。',
    advice: '保持当前水肥与监测节奏，无需用药；继续关注天气与虫情变化。'
  }
};

const PEST_SEASON = {
  'grub': '播期至苗期（4—6 月），土壤温湿适宜时重发',
  'mole cricket': '春播与秋播期（4—5 月、9—10 月），雨后活动强',
  'wireworm': '播期与苗期（4—6 月），多年连作田偏重',
  'white margined moth': '苗期（5—6 月）',
  'black cutworm': '苗期（4—6 月），第一代危害最重',
  'large cutworm': '苗期（5—7 月），低洼潮湿地块偏重',
  'yellow cutworm': '春秋两季（5—6 月、8—9 月）',
  'red spider': '高温干旱的 7—8 月',
  'corn borer': '心叶期至穗期（5—8 月），秋玉米 8—9 月',
  'army worm': '夏秋（6—9 月），迁飞暴发',
  'aphids': '高温少雨的 6—8 月',
  'Potosiabre vitarsis': '抽雄吐丝至灌浆期（7—8 月）',
  'peach borer': '穗期（7—9 月）',
  'bollworm': '穗期（7—9 月），高温少雨年份偏重',
  'fall armyworm': '夏秋玉米心叶期（6—9 月），迁飞性害虫',
  'Corn Borers': '春玉米心叶期至穗期（5—8 月），秋玉米 8—9 月',
  'Corn Earworms': '穗期（7—9 月），高温少雨年份偏重',
  '玉米大斑病': '多雨低温的 6—8 月',
  '玉米小斑病': '高温高湿的 7—9 月',
  '玉米普通锈病': '中温多雨寡照的 7—9 月',
  '草地贪夜蛾虫蚀叶': '夏秋玉米心叶期（6—9 月）',
  '生理性缺氮黄叶': '雨季或脱肥期，雨后更明显',
  '健康浓绿叶片': '—'
};


/* ══════════════════════════════════════════════════════════════
   2. 渲染：感知
   ══════════════════════════════════════════════════════════════ */
const ST_TEXT = { ok: '适宜', warn: '偏离', bad: '超限', mute: '缺测' };

const ENV_ICONS = {
  temp: '<path d="M12 4a2.5 2.5 0 0 1 2.5 2.5v6.1a4.6 4.6 0 1 1-5 0V6.5A2.5 2.5 0 0 1 12 4Z"/><path d="M12 9.5v4.5"/>',
  humidity: '<path d="M12 3.5S6.5 10 6.5 14a5.5 5.5 0 0 0 11 0C17.5 10 12 3.5 12 3.5Z"/>',
  soil_temp: '<path d="M12 20v-7"/><path d="M12 13C12 9.5 9.5 7.5 6 7.5c0 3.5 2.5 5.5 6 5.5Z"/><path d="M12 11c0-3 2-4.8 5-4.8 0 3-2 4.8-5 4.8Z"/>',
  soil_moisture: '<path d="M12 3.5S8.5 8 8.5 10.5a3.5 3.5 0 0 0 7 0C15.5 8 12 3.5 12 3.5Z"/><path d="M3 18c2-1.4 4-1.4 6 0s4 1.4 6 0 4-1.4 6 0"/>',
  light: '<circle cx="12" cy="12" r="3.5"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/>',
  co2: '<path d="M5 19C5 10 11 5 19 5c0 8-5 14-14 14Z"/><path d="M5 19c3-5 7-9 11-11"/>',
  ph: '<path d="M10 3v5l-4.5 8A3 3 0 0 0 8 20h8a3 3 0 0 0 2.5-4L14 8V3"/><path d="M9 3h6M8 15h8"/>',
  nh3: '<path d="M9 3h6M10 3v5.2L5.8 16a3.4 3.4 0 0 0 3 5h6.4a3.4 3.4 0 0 0 3-5L14 8.2V3"/><path d="M10.5 13h.01M13 16h.01"/>',
  pressure: '<path d="M5 15a7.5 7.5 0 1 1 15 0"/><path d="M12 15l3.2-3.8"/><path d="M4 19h16"/>',
  flame: '<path d="M12 4s4 4.2 4 8a4 4 0 0 1-8 0c0-1.6.7-3 1.6-4.4.5 1.1 1.2 1.9 2.4 2.4C11.4 8.4 11.6 6 12 4Z"/>',
  infrared: '<circle cx="12" cy="13" r="1.5"/><path d="M8.5 9.5a5 5 0 0 1 7 0M6.2 7a8.2 8.2 0 0 1 11.6 0"/><path d="M12 14.5V20M9 20h6"/>',
  pm25: '<path d="M6 7h.01M10 5h.01M14 8h.01M18 6h.01M5 12h.01M9 11h.01M13 13h.01M17 12h.01M7 17h.01M11 16h.01M15 18h.01"/>',
  smoke: '<path d="M4 8c2-2 4 2 6 0s4 2 6 0"/><path d="M4 13c2-2 4 2 6 0s4 2 6 0"/><path d="M4 18c2-2 4 2 6 0s4 2 6 0"/>',
  angle: '<path d="M5 19h14"/><path d="M5 19 13 8"/><path d="M9.5 19a4.5 4.5 0 0 0-1.3-3.2"/>',
  vibration: '<rect x="8" y="5" width="8" height="14" rx="1.5"/><path d="M4.5 9v6M19.5 9v6"/>',
  level: '<path d="M6 4v12a3 3 0 0 0 3 3h6a3 3 0 0 0 3-3V4"/><path d="M4 4h16"/><path d="M6 12c2-1.4 4-1.4 6 0s4 1.4 6 0"/>',
  sound: '<path d="M4 9v6h3l5 4V5L7 9H4Z"/><path d="M15.5 9.5a3.5 3.5 0 0 1 0 5M18 7.5a7 7 0 0 1 0 9"/>',
  beam: '<path d="M5 4v16M19 4v16"/><path d="M5 8h14M5 12h14M5 16h14"/>'
};

const ICO_DEFAULT = '<path d="M4 17l4.5-6 3.5 3 6-8"/><circle cx="18" cy="6" r="1"/>';

/* 滚动缓冲：每帧把当前值推入各指标的小时序（≤24 点），供迷你趋势线用 */
const ENV_HIST = {};


/* 虚拟仿真分层：把画布上的感知节点、网络链路、执行设备按三层呈现 */
/* 2026-11-23：空气温度/空气湿度/土壤温度/土壤含水/光照/CO₂ 六项已由顶部环境格
   （01 感知·环境与天气 envGrid，数据源 /api/state env_metrics）实时展示，
   感知层网格不再重复出卡，仅保留环境格没有的 12 项 */
/* 2026-11-26：烟雾 / 震动 / 声音三路后台发的是 1/0 布尔量（kv_codec 的
   get_bool_sensor_status），原来没标 bool 会被当成数字显示成「1」「1 dB」。
   补上第 5 位 bool 标记，声音也去掉误加的 dB 单位。 */
const TOPO_SENSORS = [
  ['pH', 'ph', 'pH', 1], ['氨氮', 'nh3', 'ppm', 1],
  ['大气压', 'pressure', 'kPa', 1], ['火焰', 'flame', '', 0, 1],
  ['红外热感', 'infrared', '', 0, 1],
  ['PM2.5', 'pm25', 'μg/m³', 0], ['烟雾', 'smoke', '', 0, 1],
  ['倒伏角度', 'angle', '°', 1], ['震动', 'vibration', '', 0, 1],
  ['液位', 'level', 'mm', 0], ['声音', 'sound', '', 0, 1],
  ['红外光栅', 'beam', '', 0, 1]
];


$('piChips').addEventListener('click', (e) => {
  const b = e.target.closest('[data-pi]');
  if (!b) return;
  PI_PICK = b.dataset.pi;
  renderPestInfo(STATE.detection || (STATE.camera && STATE.camera.detection) || {});
});


/* 动作状态 → 徽标（ready=可下发；record=仅记录；blocked/unmapped=红线或未接线）
   2026-11-24：新增 redline —— 前端按后端同一套红线自己算一遍。
   以前徽标只看「方案存不存在」，化学防治标着「可下发」，点下去却被后端
   409「低于化学防治门槛」拦下，用户以为按钮坏了。 */
const RX_STATE_LABEL = { ready: '可下发', record: '仅记录', skip: '不执行',
  blocked: '被拦截', redline: '红线拦截', unmapped: '无执行器' };


/* 后端 execute_plan 只接受这三种方案；其他 plan 下发必然 400 未知方案 */
const RX_PLAN_OK = ['lamp', 'spray', 'water'];


/* ── 2026-11-23 v2：报告右栏统一渲染（对齐「研判合并布局 demo」）── */
const RX_ROW_ST = {};
               /* 逐条动作本地状态：confirmed / acked */
let RX_LAST = null;


/* 逐条动作：确认执行（经 MQTT 下发单项）/ 知悉 / 撤销 */
$('rxList').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-rxact]');
  if (!b) return;
  const key = b.dataset.key;
  const op = b.dataset.rxact;
  if (op === 'undo'){ delete RX_ROW_ST[key]; if (RX_LAST) rxPanel(RX_LAST.rx, RX_LAST.source, RX_LAST.ctx); return; }
  if (op === 'ack'){
    RX_ROW_ST[key] = 'acked';
    toast('已标记知悉，不改动设备');
    if (RX_LAST) rxPanel(RX_LAST.rx, RX_LAST.source, RX_LAST.ctx);
    return;
  }
  if (op === 'confirm'){
    const act = (window.__RX_ACTS || []).find((a, i) =>
      ((a.plan || ('a' + i)) + ':' + (a.seq || (i + 1))) === key);
    if (!act){ toast('未找到对应动作', 'warn'); return; }
    if (!guardOffline()) return;
    const r = await postJSON('/api/confirm',
      { plan: act.plan, duration_s: act.recommended_duration_s || act.duration_s || null }, 20000);
    toast(r.msg || (r.ok ? '已下发' : '下发失败'), r.ok ? 'ok' : 'warn');
    if (r.ok) RX_ROW_ST[key] = 'confirmed';
    if (RX_LAST) rxPanel(RX_LAST.rx, RX_LAST.source, RX_LAST.ctx);
    if (r.ok) refreshState();
  }
});


/* 来源胶囊点击 = 重新生成 */
$('rxSource').addEventListener('click', () => $('btnRxGen').click());


/* 一键执行：把本次报告里所有「可下发」动作逐条经 MQTT 下发（与单条「确认执行」同一接口） */
$('btnQuickExec').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const acts = window.__RX_ACTS || [];
  const todo = [];
  const blockedBy = [];
  acts.forEach((a, i) => {
    const bd = rxBadge(a);
    if (bd.st === 'redline'){ blockedBy.push(bd.reason || '红线拦截'); return; }
    if (bd.st !== 'ready') return;
    const key = (a.plan || ('a' + i)) + ':' + (a.seq || (i + 1));
    if (RX_ROW_ST[key] === 'confirmed') return;
    todo.push({ a: a, key: key });
  });
  if (!todo.length){
    if (blockedBy.length){
      /* 2026-11-24：不再统一说「都已执行」骗人，把红线原因说清楚 */
      const uniq = blockedBy.filter((v, i) => blockedBy.indexOf(v) === i);
      toast('没有可下发的动作：' + uniq.slice(0, 2).join('；'), 'warn');
      if (uniq.length > 2) console.warn('[一键执行] 全部拦截原因:', uniq);
    } else {
      toast('可下发的建议动作都已执行', 'ok');
    }
    return;
  }
  const b = $('btnQuickExec');
  b.disabled = true; b.textContent = '⚡ 正在下发 ' + todo.length + ' 项…';
  let okN = 0;
  const fails = [];
  for (const x of todo){
    const name = x.a.target || x.a.relay_name || x.a.plan || '动作';
    const r = await postJSON('/api/confirm',
      { plan: x.a.plan, duration_s: x.a.recommended_duration_s || x.a.duration_s || null }, 20000);
    if (r.ok){ RX_ROW_ST[x.key] = 'confirmed'; okN++; }
    else fails.push(name + '：' + (r.msg || '下发失败'));
  }
  b.disabled = false;
  if (okN === todo.length) toast('已一键执行 ' + okN + ' 项建议动作', 'ok');
  else if (okN > 0) toast('部分成功 ' + okN + '/' + todo.length + '：' + fails.slice(0, 2).join('；'), 'warn');
  else toast('全部下发失败：' + fails.slice(0, 2).join('；'), 'warn');
  if (RX_LAST) rxPanel(RX_LAST.rx, RX_LAST.source, RX_LAST.ctx);
  refreshState();
});



/* ⋯ 菜单：API 配置 / AI 留痕 / 复制结论 / 导出报告 */
$('rxMore').addEventListener('click', (e) => { e.stopPropagation(); $('rxMenu').classList.toggle('hidden'); });

document.addEventListener('click', (e) => {
  if (!e.target.closest('.rx-menu-wrap')) $('rxMenu').classList.add('hidden');
});

$('rxMenu').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-rxmenu]');
  if (!btn) return;
  $('rxMenu').classList.add('hidden');
  const k = btn.dataset.rxmenu;
  if (k === 'api') openView('settings');
  else if (k === 'trace') openView('trace');
  else if (k === 'copy'){
    const t = $('rxGuidance').textContent || '';
    if (navigator.clipboard && navigator.clipboard.writeText){
      navigator.clipboard.writeText(t).then(() => toast('结论已复制', 'ok'), () => toast('复制失败', 'warn'));
    } else toast('当前浏览器不支持一键复制', 'warn');
  } else if (k === 'export'){
    const blob = new Blob([JSON.stringify(window.__RX_RAW || {}, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = '农情分析报告_' + new Date().toISOString().slice(0, 19).replace(/[T:]/g, '-') + '.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
    toast('报告已导出', 'ok');
  }
});


/* AI 原始返回 折叠 / 数据留痕 */
$('btnRxRaw').addEventListener('click', () => {
  const pre = $('rxRaw');
  if (pre.classList.contains('hidden')){
    pre.textContent = JSON.stringify(window.__RX_RAW || { note: '尚未生成报告' }, null, 2);
    pre.classList.remove('hidden');
    $('btnRxRaw').textContent = '收起原始返回';
  } else {
    pre.classList.add('hidden');
    $('btnRxRaw').textContent = 'AI 原始返回';
  }
});

$('btnRxTrace').addEventListener('click', () => openView('trace'));


/* 平台/执行层：字段全部取自 /api/state 的 platform，名称直接沿用 ivms 实验台，不自己编 */
/* 时长选择（本地暂存，点「开启」时才随请求发出） */
const DUR_PICK = {};

/* 执行设备分组：按名称归类，和仿真画布的三类执行系统对齐 */
const EXEC_GROUPS = [
  { key: 'plant', title: '绿色植保诱控系统', test: /农药|杀虫灯|诱虫|植保/ },
  { key: 'water', title: '水肥与排灌系统', test: /喷灌|滴灌|排涝|泵|水肥|机井|电磁锁/ },
  { key: 'safety', title: '防灾警示与田间安防', test: /警示|报警|蜂鸣|声光|门禁|光栅|应急|红外/ },
  { key: 'other', title: '田头数显与其他设备', test: /数码管|显示|插座/ }
];

const execGroupOf = (name) => EXEC_GROUPS.find((g) => g.test.test(String(name || ''))) || EXEC_GROUPS[3];

const EXEC_PAIRS = {
  '智能插座-排涝抽水泵': '排涝强排泵口',
  '智能插座-水肥注肥泵': '水肥滴灌喷头'
};

/* 2026-11-24：图上的下游负载 / 传感器不再重复列成“未接线”
   它们要么由对应继电器控制，要么属于感知层 */
const EXTRA_SKIP_RE = /玉米田微喷灌溉阀|田间强排抽水泵|水肥一体注肥泵|机井泵房电磁锁|太阳能频振杀虫灯|驱鸟火警蜂鸣器|抽水泵转速工况编码器|田头紧急停泵按钮|玉米田周界红外光栅/;

/* 控制行显示名：把后端设备名换回图上的名称 */
const RELAY_DISPLAY = {
  '玉米喷灌': '玉米田微喷灌溉阀',
  '太阳能杀虫灯': '太阳能频振杀虫灯',
  '次声波驱鸟火警蜂鸣器': '驱鸟火警蜂鸣器',
  '机井首部电磁锁': '机井泵房电磁锁',
  '排涝强排泵口': '田间强排抽水泵',
  '水肥滴灌喷头': '水肥一体注肥泵'
};

const INPUT_DEV_RE = /红外对射光栅|应急按钮|人体感知|红外热感传感器|声音传感器|烟雾传感器/;

let AUTO_CUSTODY = false, AUTO_LAST_KEY = null, AUTO_PRIMED = false;

/* 自动执行三档（2026-11-24）：以后端 autopilot 为准 */
let AUTO_MODE = 'off';

const AP_MODES = ['off', 'hint', 'auto'];

const AUTO_MODE_CN = { off: '关闭', hint: '仅提示', auto: '自动执行' };

const AUTO_MODE_TIP = {
  off: '完全不再自动下发（规则仍会记住状态）',
  hint: '只记命中与仲裁结果，不下发任何继电器命令（演示先看这个）',
  auto: '命中即自动下发继电器，执行后回读校核，全程留痕'
};

const AP_KIND_CN = { enter: '触发', exit: '解除', blocked: '被仲裁拦下', verify: '回读校验', note: '提示' };

let CAM_HOOKED = false;
   /* 2026-11-23：视频流是否已挂载（摄像头离线恢复在线时自动补挂） */
let CAM_PULLING = false;
  /* 2026-11-23：链式拉帧是否进行中（加载完一帧立刻拉下一帧，匹配摄像头真实帧率） */
const CAM_PULL_MS = 55;
   /* 链式拉帧节流：采集降到 640x480 后实测 ~16fps（60ms/帧），55ms 略快于出帧间隔 */
let LAST_CUSTODY_SIG = null;


/* 生育期下拉：与后端 /api/plot 同步，避免报告一直显示过期的“抽雄期” */
const STAGE_OPTS = ['幼苗期', '拔节期', '抽雄期', '灌浆期', '成熟期', '采摘期', '休耕期'];


/* ══════════════════════════════════════════════════════════════
   7. 主渲染 + 数据接入
   ══════════════════════════════════════════════════════════════ */
let STATE = SNAPSHOT;

let HISTORY = seedHistory(40);

envHistSeed();
   /* 2026-11-23：用历史数据预填环境迷你趋势线 */
let LIVE = false;

let WX = null;


/* file:// 双击打开时，相对路径 /api/xxx 会被解析成 file:///api/xxx（硬盘根），压根到不了后台。
   所以 file:// 下必须显式写绝对地址；http(s):// 下继续走同源，不做无谓的跨域。 */
const FILE_MODE = location.protocol === 'file:';

const API_BASE = FILE_MODE ? 'http://127.0.0.1:5001' : '';


/* ── 人员经过（2026-11-23 定稿）：双条件确认（摄像头识别到人 且 画布红外=有人）后
   只发一条轻提醒 toast，不进红色警报框、不弹模态框；动物仅记录 ── */
let personToastShown = false;

const WATER_LEVEL_ALARM_MM = 2000;


/* ── 火情 / 人员入侵 告警（2026-11-21 改版 / 2026-11-23 重新武装）：
   触发 → 弹窗 + 屏幕四周红色警报框同步闪烁；
   点「确定」/×/遮罩 → 本次触发期间不再重复弹（防阈值抖动连弹）；
   信号解除（模拟器关闭 / 数值归零 / 字段消失）→ 自动重新武装，下一次触发重新弹窗；
   重新进入页面 → 若火焰/人员仍在，会再次显示 ── */
const alarmState = {
  flame:  {active: false, dismissed: false},
  smoke:  {active: false, dismissed: false},
  water:  {active: false, dismissed: false},
};


/* ── 告警粒子特效（2026-11-21）：陶红火星沿屏幕四边升腾，additive 辉光 + 呼吸闪烁。
   预渲染 3 档色相 sprite → drawImage，120 粒子 rAF 开销可忽略；告警关闭即停帧清屏 ── */
const alarmFx = (function(){
  let cv, ctx, raf = 0, running = false, parts = [], W = 0, H = 0, boxes = [];
  const MAX = 130;

  /* 2026-11-25：粒子锚定到"当前可见的告警弹窗卡片"上（用户要求只让提示框有粒子）。
     火情 + 烟雾可能同时弹两个框 → 收集所有可见卡片，粒子随机落到其中一张上。
     一张都没找到就退回屏幕四边，保证不会静默失效。 */
  function measureBoxes(){
    boxes = [];
    const masks = document.querySelectorAll('.mask');
    for (let i = 0; i < masks.length; i++){
      const m = masks[i];
      if (getComputedStyle(m).display === 'none') continue;
      const card = m.querySelector('.modal');
      if (!card) continue;
      const r = card.getBoundingClientRect();
      if (r.width > 40 && r.height > 40) boxes.push(r);
    }
  }
  function makeSprite(hue){
    const s = document.createElement('canvas'); s.width = s.height = 64;
    const c = s.getContext('2d');
    const g = c.createRadialGradient(32, 32, 0, 32, 32, 32);
    g.addColorStop(0, 'hsla(' + hue + ',85%,80%,1)');
    g.addColorStop(0.28, 'hsla(' + hue + ',80%,60%,0.5)');
    g.addColorStop(1, 'hsla(' + hue + ',80%,50%,0)');
    c.fillStyle = g; c.fillRect(0, 0, 64, 64);
    return s;
  }
  const SPRITES = [10, 16, 22].map(makeSprite);
  function spawn(initial){
    if (!W) return;
    const edge = Math.random();
    const B = boxes.length ? boxes[(Math.random() * boxes.length) | 0] : null;
    let x, y;
    if (B){
      /* 沿弹窗卡片发射：底边为主（火星往上腾，盖在卡片上），两侧铺一条 */
      if (edge < 0.50){ x = B.left + Math.random() * B.width; y = B.bottom - 2; }
      else if (edge < 0.72){ x = B.left + 2; y = B.top + Math.random() * B.height; }
      else if (edge < 0.94){ x = B.right - 2; y = B.top + Math.random() * B.height; }
      else { x = B.left + Math.random() * B.width; y = B.top + 2; }
    } else {
      if (edge < 0.42){ x = Math.random() * W; y = H - 2; }        /* 底边为主 */
      else if (edge < 0.66){ x = 2; y = Math.random() * H; }
      else if (edge < 0.9){ x = W - 2; y = Math.random() * H; }
      else { x = Math.random() * W; y = 2; }
    }
    parts.push({
      x, y, b: B,
      vx: (Math.random() - 0.5) * 0.35,
      vy: -(0.4 + Math.random() * 0.95),
      r: 0.9 + Math.random() * 2.2 + (Math.random() < 0.08 ? 2.4 : 0),
      life: initial ? Math.random() : 1,
      decay: 0.004 + Math.random() * 0.009,
      s: (Math.random() * SPRITES.length) | 0,
      tw: Math.random() * Math.PI * 2,
    });
  }
  function frame(){
    if (!running) return;
    ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = 'lighter';
    while (parts.length < MAX) spawn(false);
    for (let i = parts.length - 1; i >= 0; i--){
      const p = parts[i];
      p.x += p.vx + Math.sin(p.tw += 0.03) * 0.18;
      p.y += p.vy;
      p.life -= p.decay;
      if (p.life <= 0 || p.y < -10 || p.x < -10 || p.x > W + 10
          || (p.b && (p.y < p.b.top - 60 || p.x < p.b.left - 60 || p.x > p.b.right + 60))){ parts.splice(i, 1); continue; }
      const a = Math.max(0, p.life) * (0.5 + 0.5 * Math.sin(p.tw * 2.1));
      const d = p.r * 7;
      ctx.globalAlpha = Math.max(0, a);
      ctx.drawImage(SPRITES[p.s], p.x - d / 2, p.y - d / 2, d, d);
    }
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
    raf = requestAnimationFrame(frame);
  }
  function resize(){
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = cv.clientWidth || window.innerWidth;
    H = cv.clientHeight || window.innerHeight;
    cv.width = Math.max(1, Math.round(W * dpr));
    cv.height = Math.max(1, Math.round(H * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    measureBoxes();                     /* 窗口尺寸变化时重新量卡片位置 */
  }
  function start(){
    cv = document.getElementById('alarmFx');
    if (!cv) return;
    ctx = cv.getContext('2d');
    if (running){ measureBoxes(); return; }   /* 已在跑：只更新卡片位置，不重复预热 */
    running = true;
    resize();
    measureBoxes();
    for (let i = 0; i < 60; i++) spawn(true);   /* 预热：进场即有一定规模 */
    if (!raf) raf = requestAnimationFrame(frame);
  }
  function stop(){
    running = false;
    if (raf){ cancelAnimationFrame(raf); raf = 0; }
    parts = [];
    if (ctx && W){ ctx.clearRect(0, 0, W, H); }
  }
  window.addEventListener('resize', () => { if (running) resize(); });   /* 缩放只重排位图，不重启粒子 */
  return { start: start, stop: stop };
})();


let pollTimer = null;

let wxTimer = null;


/* ── 打开网页自动拉起 MQTT 数据链路（2026-11-21）──
   后台 /api/link/ensure 幂等补件：mosquitto / 翻译桥 / 数据网关（网关只等 IVS 通电）。
   页面打开时拉一次；轮询里发现 env 数据龄 > 60 秒（链路断）自动重拉，15 秒节流。 */
let lastEnsure = 0;

let ensureToastShown = false;



/* ══════════════════════════════════════════════════════════════
   8. 交互
   ══════════════════════════════════════════════════════════════ */

/* ── 侧栏：展开 / 收缩 / 隐藏（状态记忆） ── */
const SHELL = document.querySelector('.shell');

const SB_KEY = 'hemou.single.sidebar';

let sbState = 'expanded';

try { sbState = localStorage.getItem(SB_KEY) || 'expanded'; } catch (e) { sbState = 'expanded'; }

$('sbToggle').addEventListener('click', () => {
  sbState = sbState === 'expanded' ? 'collapsed' : 'expanded';
  applySidebar();
});

$('sbHide').addEventListener('click', () => {
  sbState = 'hidden';
  applySidebar();
  toast('侧栏已隐藏，点左侧边缘的 › 展开');
});

$('sbHandle').addEventListener('click', () => {
  /* 点一下就把侧栏整个隐藏（不再只收窄成图标栏）；再点展开 */
  sbState = sbState === 'hidden' ? 'expanded' : 'hidden';
  applySidebar();
});

applySidebar();


/* ── 抽屉：数据留痕 / 系统设置 ── */
const MASK = $('drawerMask');

let openDrawerId = null;

MASK.addEventListener('click', closeDrawer);

document.addEventListener('click', (e) => { if (e.target.closest('.drawer-x')) closeDrawer(); });

document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeDrawer(); });


/* ── 侧栏导航：锚点滚动或进独立页 ── */
document.querySelectorAll('.sb-nav .sb-item, .quicknav button').forEach((el) => {
  el.addEventListener('click', () => {
    const t = el.dataset.target, d = el.dataset.drawer, v = el.dataset.view;
    if (v){ openView(v); return; }
    if (d){ openDrawer(d); return; }
    if (!t) return;
    closeView();
    const node = $(t);
    if (node) node.scrollIntoView({ behavior: 'smooth', block: 'start' });
    markSidebar(t);
  });
});


/* ── 滚动高亮当前段 ── */
const OBS_KEYS = ['secDecide', 'secAct'];

if ('IntersectionObserver' in window){
  const ratios = new Map();
  const io = new IntersectionObserver((entries) => {
    entries.forEach((en) => ratios.set(en.target.id, en.isIntersecting ? en.intersectionRatio : 0));
    if (openDrawerId) return;              // 抽屉开着时不抢高亮
    let bestKey = null, bestV = 0;
    OBS_KEYS.forEach((k) => {
      const v = ratios.get(k) || 0;
      if (v > bestV){ bestV = v; bestKey = k; }
    });
    if (bestKey) markSidebar(bestKey);
  }, { threshold: [0, 0.12, 0.35, 0.7], rootMargin: '-80px 0px -45% 0px' });
  OBS_KEYS.forEach((k) => { const n = $(k); if (n) io.observe(n); });
}


let maskOn = false;
   /* 2026-11-21：打开网页默认不自动开掩码叠加，要用再点按钮开 */
$('btnMask').addEventListener('click', () => {
  maskOn = !maskOn;
  $('btnMask').textContent = '显示掩码 · ' + (maskOn ? '开' : '关');
  const cv = $('camCanvas');
  cv.style.display = (maskOn && LIVE) ? 'block' : 'none';
  if (maskOn && $('camImg').style.display !== 'none' && $('camImg').complete) $('camImg').onload();
});


/* ── 顶部镜头选择器 + 画质切换（2026-11-23 重做）──
   原来的 camSel 下拉框没绑事件也没填选项（摆设），这里补上：
   扫描本机全部摄像头（含 USB 外接）填充下拉框，切换即调后端 /api/camera；
   拔插后点 ↻ 重扫。画质按钮在 流畅640×480 / 高清1280×720 / 超清1920×1080 间循环。 */
let CAM_QUALITY_MODE = 'smooth';

if ($('camSel')) $('camSel').addEventListener('change', async (e) => {
  const idx = e.target.value;
  if (idx === '' || idx == null) return;
  const rr = await postJSON('/api/camera', { index: Number(idx) }, 20000).catch(() => null);
  if (rr && rr.ok){ toast('已切换到镜头 ' + idx, 'ok'); CAM_PULLING = false; CAM_HOOKED = false; refreshState(); }
  else toast((rr && rr.msg) || '切换失败：目标镜头可能被占用', 'warn');
});

if ($('camRescan')) $('camRescan').addEventListener('click', async () => {
  await scanAndFillCameras(false);
  refreshState();
});


/* ── 内置 ↔ USB 外接 互换（2026-11-24）──
   需求：网页最顶部一键在「电脑自带摄像头」和「USB 外接摄像头」之间切换。
   后端 /api/camera/switch 按类型切（不靠前端猜 index），切完写回 config.json。 */
if ($('camSwap')){
  const KIND_CN = { builtin: '内置', usb: 'USB 外接', ir: '红外', unknown: '未知' };
  const syncSwapLabel = () => {
    const cam = (STATE && STATE.camera) || {};
    const cur = KIND_CN[cam.kind] || '未识别';
    const target = cam.kind === 'usb' ? 'builtin' : 'usb';
    const tName = KIND_CN[target];
    $('camSwap').textContent = '⇄ 切到' + tName;
    $('camSwap').title = '当前：' + cur + (cam.name ? '（' + cam.name + '）' : '')
      + '。点击切到' + tName + '摄像头';
    $('camSwap').dataset.target = target;
  };
  syncSwapLabel();
  window.__syncSwapLabel = syncSwapLabel;
  $('camSwap').addEventListener('click', async () => {
    const cam = (STATE && STATE.camera) || {};
    const target = cam.kind === 'usb' ? 'builtin' : 'usb';
    const tName = target === 'usb' ? 'USB 外接' : '内置';
    toast('正在切到' + tName + '摄像头…');
    const rr = await postJSON('/api/camera/switch', { target }, 25000).catch(() => null);
    if (rr && rr.ok){
      toast(rr.msg || ('已切到' + tName), 'ok');
      CAM_PULLING = false; CAM_HOOKED = false;   /* 换设备后强制重挂视频流 */
      refreshState();
      scanAndFillCameras(true);
      setTimeout(syncSwapLabel, 800);
    } else {
      /* 2026-11-24：405 = 这条路由根本不存在，几乎总是「后端没重启」（旧进程
         把请求落到了静态文件兜底路由上）。别只弹一句「失败」让人干瞪眼。 */
      let why = (rr && rr.msg) || '';
      if (!why){
        if (rr && rr.status === 405) why = '接口不存在（405）—— 后端没重启。请双击项目目录里的「重启后台.bat」（桌面 lnk 不会重启，它检测到服务在跑就只开浏览器）';
        else if (rr && rr.status === 404) why = '没找到' + tName + '摄像头 —— 检查设备是否插好';
        else why = tName + '切换失败' + (rr && rr.status ? '（HTTP ' + rr.status + '）' : '（后台未运行？）');
      }
      toast(why, 'warn');
    }
  });
}

if ($('camQuality')){
  // 启动时按当前采集分辨率显示按钮文字
  const applyQualityLabel = () => {
    const cam = (STATE && STATE.camera) || {};
    /* 2026-11-24：用 target_*（用户在 config 里选的目标分辨率）而不是 width/height
       （实际出图，可能被驱动强制成 1080p）。否则按钮显示「超清」，
       用户点一下却跳到「流畅」，与实际行为错位。 */
    const w = cam.target_width || cam.width || 640;
    const h = cam.target_height || cam.height || 480;
    CAM_QUALITY_MODE = w >= 1900 ? 'high' : (w >= 1200 ? 'hd' : 'smooth');
    const names = { smooth: '流畅', hd: '高清', high: '超清' };
    $('camQuality').textContent = '画质：' + names[CAM_QUALITY_MODE];
    $('camQuality').title = '当前 ' + w + '×' + h + '。点击切换：流畅(640×480,~16fps) → 高清(1280×720,~4fps) → 超清(1920×1080,~2fps)';
  };
  applyQualityLabel();
  window.__applyQualityLabel = applyQualityLabel;
  $('camQuality').addEventListener('click', async () => {
    const order = ['smooth', 'hd', 'high'];
    const next = order[(order.indexOf(CAM_QUALITY_MODE) + 1) % order.length];
    toast('正在切换画质并重启摄像头…');
    const rr = await postJSON('/api/camera/quality', { mode: next }, 25000).catch(() => null);
    if (rr && rr.ok){
      CAM_QUALITY_MODE = next;
      const names = { smooth: '流畅', hd: '高清', high: '超清' };
      $('camQuality').textContent = '画质：' + names[next];
      CAM_PULLING = false; CAM_HOOKED = false;   // 强制重新挂载视频流
      toast('已切换：' + rr.msg, 'ok');
      refreshState();
    } else toast((rr && rr.msg) || '画质切换失败', 'warn');
  });
}

/* 首次加载后填充一次镜头列表（后台就绪时） */
scanAndFillCameras(true);


/* ── 切换镜头（2026-11-23）：扫描本机全部摄像头（含 USB 外接），点击循环切换 ── */
let camSwitchN = 0;

$('btnCamSwitch').addEventListener('click', async () => {
  toast('正在扫描本机摄像头（含 USB 外接）…');
  const r = await fetchJSON('/api/camera/scan', 30000).catch(() => null);
  if (!r || !r.ok){ toast('扫描失败（后台未运行？）', 'warn'); return; }
  const list = r.cameras || [];
  if (!list.length){
    toast('没扫到任何可用摄像头：检查 USB 线是否插好、Windows 隐私设置是否允许应用访问摄像头', 'warn');
    return;
  }
  const others = list.filter((c) => c.index !== r.current);
  if (!others.length){
    toast('本机只找到一个镜头（编号 ' + r.current + '，' + list[0].width + '×' + list[0].height + '），正在使用中');
    return;
  }
  const nxt = others[camSwitchN % others.length];
  camSwitchN++;
  const rr = await postJSON('/api/camera', { index: nxt.index }, 20000).catch(() => null);
  if (rr && rr.ok){
    toast('已切换到镜头 ' + nxt.index + '（' + nxt.width + '×' + nxt.height + '）。再点「切换镜头」可换下一个', 'ok');
    refreshState();
  } else {
    toast((rr && rr.msg) || '切换失败：目标镜头可能被其它程序占用', 'warn');
  }
});


$('relayGrid').addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const relays = (STATE.platform && STATE.platform.relays) || [];

  /* 自动执行三档切换（关闭 / 仅提示 / 自动执行） */
  if (b.dataset.autoMode !== undefined){
    const want = b.dataset.autoMode;
    if (want === AUTO_MODE) return;
    if (want === 'auto' && !confirm('切到「自动执行」后，传感器越限会直接下发继电器命令（QoS1，有留痕）。\n\n仿真环境可放心；连真实硬件前请确认。\n\n确定开启吗？')) return;
    const r = await postJSON('/api/autopilot', { mode: want }, 15000);
    AUTO_MODE = (r && r.autopilot && r.autopilot.mode) || want;
    AUTO_CUSTODY = (AUTO_MODE === 'auto');
    toast((r && r.msg) || ('已切换为「' + (AUTO_MODE_CN[AUTO_MODE] || want) + '」'),
          AUTO_MODE === 'auto' ? 'ok' : 'warn');
    refreshState();
    return;
  }

  /* 单条规则启停 */
  if (b.dataset.ruleToggle){
    const rid = b.dataset.ruleToggle;
    const on = b.dataset.ruleOn !== '1';
    const r = await postJSON('/api/autopilot', { rule_id: rid, enabled: on }, 15000);
    toast((r && r.msg) || (on ? '已启用' : '已禁用'), r && r.ok ? 'ok' : 'warn');
    refreshState();
    return;
  }

  /* 全田一键 / 本组一键：只动已接线或带 plan 的通道 */
  const isGlobal = b.dataset.execAll !== undefined;
  if (isGlobal || b.dataset.groupAll !== undefined){
    if (!LIVE){ toast('静态快照模式：继电器控制需要后台运行', 'warn'); return; }
    const wantOn = (isGlobal ? b.dataset.execAll : b.dataset.groupAll) === '1';
    let targets = relays.filter((r) => r.wired || r.plan);
    if (!isGlobal && b.dataset.groupKey){
      targets = targets.filter((r) => execGroupOf(r.device || r.name).key === b.dataset.groupKey);
    }
    if (!targets.length){ toast('没有可控制的通道', 'warn'); return; }
    b.disabled = true;
    let ok = 0;
    for (const r of targets){
      if (!!r.on === wantOn) { ok += 1; continue; }
      const mins = DUR_PICK[String(r.id)] !== undefined ? Number(DUR_PICK[String(r.id)]) : 10;
      const body = wantOn
        ? { id: Number(r.id), on: true, duration_s: mins > 0 ? mins * 60 : null, reason: isGlobal ? '全田一键开' : '本组全开' }
        : { id: Number(r.id), on: false, reason: isGlobal ? '全田一键关' : '本组全关' };
      const rr = await postJSON('/api/relay', body);
      if (rr.ok) ok += 1;
    }
    if (!wantOn && isGlobal){
      AUTO_CUSTODY = false; AUTO_LAST_KEY = null; AUTO_PRIMED = false;
    }
    b.disabled = false;
    toast('已下发 ' + ok + ' / ' + targets.length + ' 路，等待回执', 'ok');
    const s = await fetchJSON('/api/state', 2500);
    if (s && (s.ok || s.env)){ mergeState(s); renderAll(); }
    return;
  }

  const rid = b.dataset.relay;
  if (!rid) return;

  /* 时长按钮：只在本页记住选择，不发给后端（与 Vue 版一致） */
  if (b.dataset.dur !== undefined){
    DUR_PICK[rid] = Number(b.dataset.dur);
    renderActuators(STATE);
    return;
  }
  if (!b.dataset.toggle) return;

  const relay = relays.find((r) => String(r.id) === String(rid)) || {};
  const wantOn = !relay.on;

  if (!LIVE){
    toast('静态快照模式：继电器控制需要后台运行', 'warn');
    return;
  }
  const mins = DUR_PICK[String(rid)] !== undefined ? Number(DUR_PICK[String(rid)]) : 10;
  const body = wantOn
    ? { id: Number(rid), on: true, duration_s: mins > 0 ? mins * 60 : null, reason: '单页总览手动下发' }
    : { id: Number(rid), on: false, reason: '单页总览手动关闭' };

  b.disabled = true;
  const r = await postJSON('/api/relay', body);
  b.disabled = false;
  toast(r.msg || (r.ok ? '指令已下发，等待回执' : '下发失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){
    const s = await fetchJSON('/api/state', 2000);
    if (s && (s.ok || s.env)){ mergeState(s); renderAll(); }
  }
});

$('relayGrid').addEventListener('change', (e) => {
  const inp = e.target.closest && e.target.closest('[data-dur-input]');
  if (!inp) return;
  const v = Math.max(0, Number(inp.value) || 0);
  DUR_PICK[inp.dataset.durInput] = v;
  inp.value = v;
});


/* ── 处方：生成 → 采纳 / 放弃（对应原后台 /api/ai/prescription + /api/ai/decide）── */
let RX = null;

let RX_SOURCE = '';


/* 2026-11-23 v2：API 配置入口移入报告卡右上 ⋯ 菜单（data-rxmenu="api"） */
$('rxStageSel').addEventListener('change', async () => {
  const sel = $('rxStageSel');
  const stage = sel.value;
  if (!stage) return;
  const tg = $('rxStageTag');
  if (tg){ tg.textContent = '人工指定'; tg.className = 'tag tag-rec'; }
  const r = await postJSON('/api/plot', { growth_stage: stage }, 15000);
  toast(r.msg || (r.ok ? '生育期已更新' : '更新失败'), r.ok ? 'ok' : 'warn');
  if (!r.ok) return;
  if (!STATE.plot) STATE.plot = {};
  STATE.plot.growth_stage = stage;
  if (RX){
    RX.report = RX.report || {};
    RX.report.stage = stage;
    RX.report.headline = STATE.plot.crop || RX.report.headline || '玉米';
    renderPrescription();
  } else {
    setText('rxHeadline', STATE.plot.crop || '玉米');
  }
  refreshState();
});

$('btnRxGen').addEventListener('click', async () => {
  const b = $('btnRxGen');
  if (b.disabled) return;
  b.disabled = true; b.textContent = '生成中…';
  const r = await postJSON('/api/ai/prescription', {}, 60000);
  b.disabled = false; b.textContent = '重新生成';
  if (!r.ok){ toast(r.msg || '生成失败', 'warn'); return; }
  RX = r.llm || r.prescription || r;
  RX_SOURCE = r.source || (RX && RX.model ? 'llm' : 'rule');
  RX.gen_ts = new Date().toTimeString().slice(0, 5);   /* demo 元信息行：生成 HH:MM */
  renderPrescription();
  toast('处方已生成，请确认采纳或放弃', 'ok');
});


$('btnAccept').addEventListener('click', async () => {
  if (!RX){ toast('先点【生成建议】', 'warn'); return; }
  if (!LIVE){ toast('后台未连接，无法采纳', 'warn'); return; }
  const r = await postJSON('/api/ai/decide',
    { decision: 'adopt', prescription: RX, overrides: {}, note: '单页总览采纳' }, 30000);
  toast(r.msg || (r.ok ? '已采纳并下发' : '采纳失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('btnReject').addEventListener('click', async () => {
  if (!RX){ toast('还没有可放弃的处方', 'warn'); return; }
  if (!LIVE){ toast('后台未连接', 'warn'); return; }
  const r = await postJSON('/api/ai/decide',
    { decision: 'reject', prescription: RX, note: '单页总览放弃' }, 20000);
  toast(r.msg || (r.ok ? '已记录不采纳' : '操作失败'), r.ok ? 'ok' : 'warn');
});

tick();

setInterval(tick, 1000);


/* ══════════════════════════════════════════════════════════════
   11. 系统设置独立页（与 Vue 版 4 个 tab 一致）
   ══════════════════════════════════════════════════════════════ */
const WRAP = document.querySelector('.wrap');

const VS_FILLED = { llm: false, ds: false, market: false, vis: false };


/* ── 检测参数持久化（2026-11-24）─────────────────────────────────────
   旧行为：改完输入框必须手动点「保存检测参数」；只要没点，刷新/重启
   就被 /api/state 里的旧值冲掉，等于每次都要重调。
   新行为：change 即写 config.json（后端 /api/vision/config 已落盘），
   localStorage 同时留一份，后台没起或请求失败也不丢；下次打开时
   若后端值与本地记录不一致，自动补写一次。 */
const VIS_KEY = 'hemou.vision.params.v1';

let VIS_SAVE_TIMER = null;

/* 页面一打开先按本地记录还原，后端连上后 renderSettingsPage 再以 /api/state 为准 */
try { fillVisInputs(readVisLocal()); } catch (e) { /* 忽略：DOM 未就绪时不阻塞 */ }


let traceTimer = null;

const VIEW_KINDS = ['settings', 'harvest', 'gdd', 'samples', 'weather', 'trace'];


$('vsBack').addEventListener('click', closeView);

$('hvBack').addEventListener('click', closeView);

$('gddBack').addEventListener('click', closeView);

$('wxBack').addEventListener('click', closeView);

$('smpBack').addEventListener('click', () => openView('settings'));

/* 任务栏入口已去掉：从首页常驻卡片进入完整模块 */
$('gddHomeOpen').addEventListener('click', (e) => { e.stopPropagation(); openView('gdd'); });

$('gddHomeCard').addEventListener('click', () => openView('gdd'));

$('gddHomeCard').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' || e.key === ' '){ e.preventDefault(); openView('gdd'); }
});


/* ══════════════════════════════════════════════════════════════
   11b. 玉米有效积温：逐日累加 → 判定生育阶段
   公式 GDD_i = max(0, min((Tmax+Tmin)/2, T上限) - T基)
   ══════════════════════════════════════════════════════════════ */
const GDD_STAGES = [
  { name: '播种～出苗',    short: '播种出苗', lo: 80,  hi: 120,  note: '地温直接影响出苗速度' },
  { name: '出苗～拔节',    short: '出苗拔节', lo: 300, hi: 400,  note: '营养生长关键期' },
  { name: '拔节～抽雄',    short: '拔节抽雄', lo: 600, hi: 750,  note: '穗分化核心阶段' },
  { name: '抽雄～吐丝',    short: '抽雄吐丝', lo: 150, hi: 200,  note: '授粉关键窗口期' },
  { name: '吐丝～生理成熟', short: '吐丝成熟', lo: 800, hi: 1000, note: '籽粒灌浆增重阶段' }
];

let _gddLo = 0, _gddHi = 0;

const GDD_CUM = GDD_STAGES.map((s) => { _gddLo += s.lo; _gddHi += s.hi; return { lo: _gddLo, hi: _gddHi }; });

const GDD_KEY = 'hemou.single.gdd';

let GDD_STATE = { sow: '', base: 10, ceil: 35, rows: [], source: '' };


$('gddRows').addEventListener('input', (e) => {
  const inp = e.target.closest('input[data-k]');
  if (!inp) return;
  const i = Number(inp.dataset.i), k = inp.dataset.k, row = GDD_STATE.rows[i];
  if (!row) return;
  row[k] = inp.value;
  row.src = '';   /* 手工改过就不再标记为预报值 */
  GDD_STATE.source = '手工录入';
  const c = gddCalc(), it = c.items[i], tr = inp.closest('tr');
  if (tr && it){ tr.children[3].textContent = fmt(it.gdd, 1); tr.children[4].textContent = fmt(it.cum, 1); }
  gddSave(); gddRender(true);
});

$('gddRows').addEventListener('change', (e) => { if (e.target.matches('input[data-k="date"]')) gddRender(); });

$('gddRows').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-del]');
  if (!b) return;
  GDD_STATE.rows.splice(Number(b.dataset.del), 1);
  GDD_STATE.source = '手工录入'; gddSave(); gddRender();
});

['gddBase', 'gddCeil', 'gddSowDate'].forEach((id) => {
  $(id).addEventListener('input', () => {
    if (id === 'gddSowDate') GDD_STATE.sow = $(id).value;
    gddSave(); gddRender(true);
  });
});

$('gddAddRow').addEventListener('click', () => {
  const last = GDD_STATE.rows.length ? GDD_STATE.rows[GDD_STATE.rows.length - 1].date : (GDD_STATE.sow || gddDate(-1));
  const temp = Number(STATE.env && STATE.env.temp);
  const t = isFinite(temp) && temp > 0 ? temp : 28;
  GDD_STATE.rows.push({ date: gddShiftDate(last, 1), tmax: +(t + 3).toFixed(1), tmin: +(t - 5).toFixed(1) });
  GDD_STATE.source = '手工录入'; gddSave(); gddRender();
  const tr = $('gddRows').lastElementChild;
  if (tr) tr.scrollIntoView({ block: 'nearest' });
});

$('gddWxImport').addEventListener('click', () => {
  const wi = gddWeatherInfo();
  if (!wi.days.length){ toast('未取到天气预报，请先在天气卡片刷新或检查后台是否运行', 'warn'); return; }
  let added = 0, updated = 0;
  wi.days.forEach((d) => {
    if (!d || !/^\d{4}-\d{2}-\d{2}$/.test(d.date || '')) return;
    if (d.high == null || d.low == null || !isFinite(Number(d.high)) || !isFinite(Number(d.low))) return;
    const hi = Number(d.high), lo = Number(d.low), row = GDD_STATE.rows.find((r) => r.date === d.date);
    if (row){ row.tmax = hi; row.tmin = lo; row.src = 'forecast'; updated++; }
    else { GDD_STATE.rows.push({ date: d.date, tmax: hi, tmin: lo, src: 'forecast' }); added++; }
  });
  if (!added && !updated){ toast('天气预报里没有可用的逐日最高/最低温', 'warn'); return; }
  GDD_STATE.source = '天气预报（' + wi.city + '）';
  gddSave(); gddRender();
  toast('已从 ' + wi.city + ' 导入 ' + added + ' 天、更新 ' + updated + ' 天（预报值）', 'ok');
});

$('gddImport').addEventListener('click', () => {
  const rows = [];
  $('gddPaste').value.split(/\r?\n/).forEach((line) => {
    const p = line.trim().split(/[,，\t\s]+/).filter(Boolean);
    if (p.length < 3 || !/^\d{4}-\d{2}-\d{2}$/.test(p[0])) return;
    const tmax = Number(p[1]), tmin = Number(p[2]);
    if (isFinite(tmax) && isFinite(tmin)) rows.push({ date: p[0], tmax: tmax, tmin: tmin });
  });
  if (!rows.length){ toast('未识别到有效行，格式：日期,最高温,最低温', 'warn'); return; }
  GDD_STATE.rows = rows; GDD_STATE.source = '粘贴导入';
  gddSave(); gddRender();
  toast('已导入 ' + rows.length + ' 天记录', 'ok');
});

$('gddClear').addEventListener('click', () => {
  if (!GDD_STATE.rows.length) return;
  if (!confirm('清空全部逐日温度记录？')) return;
  GDD_STATE.rows = []; GDD_STATE.source = '手工录入';
  gddSave(); gddRender();
});

$('gddReal').addEventListener('click', () => gddLoadReal());

$('gddSowDate').addEventListener('change', () => {
  GDD_STATE.sow = $('gddSowDate').value;
  gddSave();
  gddLoadReal();
});

(function gddInit(){
  gddLoad();
  $('gddBase').value = GDD_STATE.base;
  $('gddCeil').value = GDD_STATE.ceil;
  $('gddSowDate').value = GDD_STATE.sow || gddDefaultSow();
  GDD_STATE.sow = $('gddSowDate').value;
  gddRender();
  /* 没有真实记录时自动拉取本季历史温度，不再用示例数据占位 */
  if (!GDD_STATE.rows.length) setTimeout(() => { gddLoadReal(); }, 150);
})();


$('vsTabs').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-tab]');
  if (!b) return;
  setSettingsTab(b.dataset.tab);
});


/* ---- 已训练模型库 ---- */
let MODEL_VERSIONS = [];


$('vsModelVersion').addEventListener('change', () => {
  const sel = $('vsModelVersion'), i = sel.selectedOptions[0] && sel.selectedOptions[0].dataset.i;
  const it = i !== undefined && i !== '' ? MODEL_VERSIONS[Number(i)] : null;
  if (!it){ $('vsModelVersionMeta').textContent = '--'; return; }
  const m = it.meta || {};
  $('vsModelVersionMeta').textContent = 'mAP50 ' + (m.map50 != null ? Number(m.map50).toFixed(3) : '--')
    + ' · ' + it.size_mb + ' MB · ' + (m.created || it.mtime);
});

$('vsApplyVersion').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const path = $('vsModelVersion').value;
  if (!path){ toast('请先选择一个训练版本', 'warn'); return; }
  if (!confirm('应用这个训练版本，并覆盖 models/best.pt？\n旧文件会自动备份，可回滚。')) return;
  const r = await postJSON('/api/model/apply', { path: path, overwrite_best: true }, 60000);
  toast(r.msg || (r.ok ? '已应用' : '应用失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});


/* ---- 留样管理 ---- */
let SMP_ITEMS = [], SMP_SEL = new Set();


$('smpGrid').addEventListener('change', (e) => {
  const cb = e.target.closest('[data-pick]');
  if (!cb) return;
  const name = cb.dataset.pick;
  if (cb.checked) SMP_SEL.add(name); else SMP_SEL.delete(name);
  const card = cb.closest('.smp-card');
  if (card) card.classList.toggle('sel', cb.checked);
  $('smpSelectAll').textContent = SMP_SEL.size === SMP_ITEMS.length ? '取消全选' : '全选';
});

$('smpGrid').addEventListener('click', (e) => {
  const b = e.target.closest('[data-del]');
  if (b){ deleteSamples([b.dataset.del]); return; }
  const card = e.target.closest('.smp-card');
  if (card && e.target.closest('img')){ openSampleViewer(card.dataset.name); }
});

$('smpSelectAll').addEventListener('click', () => {
  if (SMP_SEL.size === SMP_ITEMS.length) SMP_SEL.clear();
  else SMP_ITEMS.forEach((it) => SMP_SEL.add(it.name));
  renderSamples();
});

$('smpDeleteSel').addEventListener('click', () => deleteSamples(Array.from(SMP_SEL)));

$('smpRefresh').addEventListener('click', loadSamples);

$('vsOpenSamples').addEventListener('click', () => openView('samples'));

$('vsViewShots').addEventListener('click', openLatestShot);


/* ---- 2026-11-24：留样标注查看器（原图 + 框 + 类别/置信度） ---- */
let SMP_VIEW_NAME = null;

let SMP_LIVE_TIMER = null;

const SMP_COLORS = ['#ef4444','#f59e0b','#10b981','#3b82f6','#8b5cf6','#ec4899','#14b8a6','#f97316'];


$('smpViewClose').addEventListener('click', closeSampleViewer);

$('smpViewer').addEventListener('click', (e) => { if (e.target.id === 'smpViewer') closeSampleViewer(); });

document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('smpViewer').style.display === 'grid') closeSampleViewer(); });

$('smpViewDelete').addEventListener('click', async () => {
  const n = $('smpViewDelete').dataset.name;
  if (!n) return;
  await deleteSamples([n]);
  closeSampleViewer();
});

$('smpDeleteAll').addEventListener('click', () => {
  if (!SMP_ITEMS.length){ toast('没有可删除的留样', 'warn'); return; }
  deleteSamples(SMP_ITEMS.map((it) => it.name));
});


/* ---- 设置页按钮 ---- */
$('vsTemp').addEventListener('input', () => setText('vsTempVal', $('vsTemp').value));


$('vsSaveLlm').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const r = await postJSON('/api/ai/config', {
    base_url: need('vsBaseUrl'), model: need('vsModel'), api_key: need('vsApiKey'),
    temperature: Number(need('vsTemp') || 0.4), timeout_s: 90,
    max_tokens: Number(need('vsTokens') || 2048),
    allow_local: $('vsAllowLocal').checked
  }, 20000);
  toast(r.msg || (r.ok ? '已保存' : '保存失败'), r.ok ? 'ok' : 'warn');
});

$('vsTestLlm').addEventListener('click', async () => {
  if (!guardOffline()) return;
  toast('正在测试连通性…', 'ok');
  const r = await postJSON('/api/ai/test', {}, 60000);
  toast(r.msg || (r.ok ? '连通' : '失败'), r.ok ? 'ok' : 'warn');
});

$('vsChangePwd').addEventListener('click', async () => {
  const np = need('vsPwdNew'), np2 = need('vsPwd2');
  if (!np || np.length < 4){ toast('新口令至少 4 位', 'warn'); return; }
  if (np !== np2){ toast('两次输入不一致', 'warn'); return; }
  if (!guardOffline()) return;
  const r = await postJSON('/api/auth/password', { old: need('vsPwdOld'), new: np }, 15000);
  toast(r.msg || (r.ok ? '口令已更新' : '修改失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){ $('vsPwdOld').value = ''; $('vsPwdNew').value = ''; $('vsPwd2').value = ''; }
});

$('vsEncrypt').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const r = await postJSON('/api/security/encrypt', { enabled: true }, 30000);
  toast(r.msg || (r.ok ? '已加密' : '失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('vsDemote').addEventListener('click', async () => {
  if (!guardOffline()) return;
  if (!confirm('改回明文后，config.json 里的 API Key 与 MQTT 密码可被本机任何程序直接读取。\n\n确定要改回明文吗？')) return;
  const r = await postJSON('/api/security/encrypt', { enabled: false }, 30000);
  toast(r.msg || (r.ok ? '已改回明文' : '失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('vsRefreshSec').addEventListener('click', async () => {
  if (!guardOffline()) return;
  await refreshState();
  renderSettingsPage();
  toast('状态已刷新', 'ok');
});

/* 改完即自动保存（失焦 / 回车 / 步进按钮触发 change），350ms 防抖 */
['vsVisConf', 'vsVisIou', 'vsVisImgsz'].forEach((id) => {
  const el = $(id);
  if (el) el.addEventListener('change', () => {
    clearTimeout(VIS_SAVE_TIMER);
    VIS_SAVE_TIMER = setTimeout(() => { saveVisParams(false); }, 350);
  });
});

$('vsSaveVis').addEventListener('click', async () => {
  if (!guardOffline()) return;
  clearTimeout(VIS_SAVE_TIMER);
  await saveVisParams(false);
});


/* 自愈：上次改过值但没写进后端（后台未启动 / 请求失败）时，本次打开补写一次。
   只跑一次；后端值与本地记录一致时直接跳过，不干扰之后的手动修改。 */
setTimeout(async () => {
  const p = readVisLocal();
  if (!p || !LIVE) return;
  const s = await fetchJSON('/api/state', 3000);
  const vc = (s && s.vision) || {};
  if (Number(vc.conf) === p.conf && Number(vc.iou) === p.iou
      && Number(vc.imgsz) === p.imgsz) return;
  const r = await postJSON('/api/vision/config', p, 8000);
  if (r.ok){
    fillVisInputs(p);
    toast('已恢复上次保存的检测参数', 'ok');
    await refreshState();
  }
}, 2500);

if ($('vsMarketProvider')){
$('vsMarketProvider').addEventListener('change', syncMarketFields);
$('vsMarketTest').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const out = $('vsMarketTestOut');
  out.style.display = 'block';
  out.textContent = '正在请求行情接口…';
  const r = await postJSON('/api/market/test', {
    provider: $('vsMarketProvider').value,
    crop: need('vsMarketCrop'),
    api_url: need('vsMarketUrl'),
    api_key: need('vsMarketKey')
  }, 20000);
  out.textContent = (r.ok ? '连接成功：' : '连接失败：') + (r.msg || '')
    + (r.ok && r.text ? '\n' + String(r.text).slice(0, 600) : '');
  toast(r.msg || (r.ok ? '连接成功' : '连接失败'), r.ok ? 'ok' : 'warn');
});
$('vsSaveMarket').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const provider = $('vsMarketProvider').value;
  if (provider === 'http' && !need('vsMarketUrl')){
    toast('HTTP 模式需要填写接口地址', 'warn');
    return;
  }
  const r = await postJSON('/api/market/config', {
    provider: provider,
    crop: need('vsMarketCrop'),
    api_url: need('vsMarketUrl'),
    api_key: need('vsMarketKey')
  }, 20000);
  toast(r.msg || (r.ok ? '已保存' : '保存失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){ VS_FILLED.market = false; refreshState(); }
});
}

$('vsRollbackModel').addEventListener('click', async () => {
  if (!guardOffline()) return;
  if (!confirm('回滚到最近的模型备份？当前 best.pt 会先自动备份。')) return;
  const r = await postJSON('/api/model/rollback', {}, 60000);
  toast(r.msg || (r.ok ? '已回滚' : '回滚失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('vsApplyModel').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const path = need('vsModelNewPath');
  if (!path){ toast('请填权重路径', 'warn'); return; }
  if (!/\.pt$/i.test(path)){ toast('权重文件必须是 .pt', 'warn'); return; }
  if (STATE.train && STATE.train.status === 'running'){
    toast('训练进行中，请先取消或等训练结束再切换模型', 'warn');
    return;
  }
  const overwrite = $('vsOverwriteBest').checked;
  if (!confirm('将热切换推理权重到：\n' + path
    + (overwrite ? '\n\n并覆盖 models/best.pt（旧文件会自动备份）' : '')
    + '\n\n继续？')) return;
  const r = await postJSON('/api/model/apply', {
    path: path, overwrite_best: overwrite
  }, 60000);
  toast(r.msg || (r.ok ? '已切换' : '失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('vsSaveDs').addEventListener('click', async () => {
  if (!guardOffline()) return;
  let classConf = null;
  const rawCc = need('vsDsClassConf').trim();
  if (rawCc){
    try { classConf = JSON.parse(rawCc); }
    catch (e){ toast('分类门槛不是合法 JSON，例如 {"玉米螟":0.7}', 'warn'); return; }
  }
  const r = await postJSON('/api/dataset', {
    save_dir: need('vsDsDir'), auto_save: $('vsDsAuto').checked,
    auto_save_empty: $('vsDsEmpty').checked,
    save_interval_s: Number(need('vsDsInterval') || 10),
    min_conf: Number(need('vsDsMinConf') || 0.6),
    all_boxes: $('vsDsAllBoxes').checked,
    min_sharp: Number(need('vsDsSharp') || 40),
    min_bright: Number(need('vsDsBright') || 35),
    dedup_hamming: Number(need('vsDsDedup') || 0),
    auto_save_bg_ratio: Number(need('vsDsBgRatio') || 20) / 100,
    class_conf: classConf
  }, 15000);
  toast(r.msg || (r.ok ? '已保存' : '失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){ VS_FILLED.ds = false; refreshState(); }
});

$('vsStartTrain').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const yaml = need('vsYaml') || 'auto';
  if (!confirm('训练会占用显卡并长时间运行，确认开始？')) return;
  const preset = $('vsBasePreset').value;
  const base = preset === 'custom' ? (need('vsBaseModel') || null) : (preset || null);
  const r = await postJSON('/api/train', {
    data_yaml: yaml,
    epochs: Number(need('vsEpochs') || 60),
    imgsz: Number(need('vsImgsz') || 640),
    base_model: base,
    split_mode: $('vsSplitMode').value
  }, 30000);
  toast(r.msg || (r.ok ? '已提交训练' : '失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('vsBasePreset').addEventListener('change', () => {
  $('vsBaseCustomWrap').style.display = $('vsBasePreset').value === 'custom' ? '' : 'none';
});


/* ══════════════════════════════════════════════════════════════
   12. 数据留痕独立页（与 Vue 版 3 个 tab 一致）
   ══════════════════════════════════════════════════════════════ */
const GROUP_LABEL = { decision: '决策', advice: '农事', mqtt: '报文', relay: '执行', ai: 'AI', review: '审批', interlock: '联锁' };

const TRACE = { tab: 'timeline', group: '', limit: 100, items: [], mqtt: [], decisions: [] };


$('tvBack').addEventListener('click', closeView);

$('tvTabs').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-ttab]');
  if (!b) return;
  TRACE.tab = b.dataset.ttab;
  $('tvTabs').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
  document.querySelectorAll('#viewData [data-tpane]').forEach((p) => {
    p.style.display = (p.dataset.tpane === TRACE.tab) ? '' : 'none';
  });
  $('tvFilters').style.display = (TRACE.tab === 'timeline') ? '' : 'none';
});

$('tvGroup').addEventListener('change', () => { TRACE.group = $('tvGroup').value; renderTracePage(); });

$('tvLimit').addEventListener('change', () => { TRACE.limit = Number($('tvLimit').value) || 100; loadTraceTimeline(); });

$('tvRefresh').addEventListener('click', () => { loadTraceTimeline(); loadTraceLogs(); toast('已刷新', 'ok'); });


/* ══════════════════════════════════════════════════════════════
   13. 补齐剩余接口（天气选地区 / 检测开关 / 农事推送 / 训练取消 / AI 日志 / 行情 / 报警）
   ══════════════════════════════════════════════════════════════ */
let BOOT_EXTRA_DONE = false;

let WX_CITIES = null;


$('wxCity').addEventListener('change', async () => {
  if (!guardOffline()) return;
  const box = $('wxCity');
  const code = box.value;
  if (!code) return;
  box.disabled = true;
  const r = await postJSON('/api/weather/location', { code: code }, 50000);
  box.disabled = false;
  if (r.ok && r.weather){ WX = r.weather; STATE.weather = r.weather; renderWeather(STATE); }
  toast(r.msg || (r.ok ? '已切换地点' : '切换失败'), r.ok ? 'ok' : 'warn');
});


/* ② 检测开关 */
$('btnDetect').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const det = (STATE.camera && STATE.camera.detection) || {};
  const r = await postJSON('/api/detection', { enabled: !det.enabled }, 15000);
  toast(r.msg || (r.ok ? '已切换' : '失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});


/* ③ 农事提醒推送 */
/* ④ 训练取消 */
$('vsTrainCancel').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const r = await postJSON('/api/train/cancel', {}, 15000);
  toast(r.msg || (r.ok ? '已请求取消' : '当前没有在训练'), r.ok ? 'ok' : 'warn');
});


/* ⑤ AI 调用记录 */
$('vsLoadAiLogs').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const box = $('vsAiLogList');
  box.innerHTML = '<div class="list-item dim">加载中…</div>';
  const r = await fetchJSON('/api/ai/logs', 20000);
  const logs = (r && r.logs) || [];
  setText('vsAiLogCount', logs.length + ' 条');
  box.innerHTML = logs.length ? logs.slice(0, 20).map((x) =>
    '<div class="list-item"><span class="mono dim" style="flex:0 0 62px">' + esc(String(x.ts || '').slice(11, 16)) + '</span>'
    + '<span style="flex:1;min-width:0">' + esc(x.title || x.kind || '')
    + '<span class="dim" style="display:block;font-size:11px">' + esc(String(x.response || x.meta || '').slice(0, 90)) + '</span></span>'
    + '<span class="badge badge-mute">' + esc(x.status || '') + '</span></div>').join('')
    : '<div class="list-item dim">暂无记录</div>';
});


/* ⑥ 行情接口（已从页面移除，仅保留后端能力） */
if ($('btnMarketAsk')){
$('btnMarketAsk').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const out = $('mkOut');
  out.style.display = '';
  out.textContent = '研判中…（可能需要 10~30 秒）';
  const b = $('btnMarketAsk');
  b.disabled = true;
  const r = await postJSON('/api/ai/market', {
    question: need('mkQuestion') || '现在卖玉米合适吗？',
    data: need('mkData'),
    use_api: $('mkUseApi').checked
  }, 130000);
  b.disabled = false;
  out.textContent = r.ok ? (r.text || '（无返回内容）') : (r.msg || '研判失败');
  toast(r.ok ? '研判完成' : (r.msg || '失败'), r.ok ? 'ok' : 'warn');
});
}


/* ⑥b 价格预测：近三年（价格/产量/灾害）回溯 → 下一年 DeepSeek 预测 → 推送 */
let pfBase = null, pfBaseLoaded = false;

$('pfRegionSel').addEventListener('change', (e) => {
  const v = e.target.value;
  if (v === 'auto'){ $('pfRegion').textContent = pfAutoRegion; renderPfPkg(pfAutoPkg); return; }
  const [p, c, d] = v.split('|');
  $('pfRegion').textContent = [p, c === d ? '' : c, d].filter(Boolean).join(' ');
  renderPfPkg(c === '周口' || ZHOUKOU_NAMES.includes(d) ? pfZkPkg : null);
});


let pfAutoRegion = '--', pfAutoPkg = null, pfZkPkg = null;

const ZHOUKOU_NAMES = ['川汇', '淮阳', '项城', '扶沟', '西华', '商水', '沈丘', '郸城', '太康', '鹿邑'];


$('btnPriceFc').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const out = $('pfOut');
  out.style.display = '';
  out.textContent = '预测中…（DeepSeek 先推断供需与产量，再给价格区间，约 20~60 秒）';
  const b = $('btnPriceFc');
  b.disabled = true;
  const selv = $('pfRegionSel').value;
  let region = null;
  if (selv && selv !== 'auto'){
    const [province, parent_city, city] = selv.split('|');
    region = { province, parent_city, city };
  }
  const r = await postJSON('/api/ai/market/forecast', { region }, 150000);
  b.disabled = false;
  if (!r.ok){
    out.textContent = (r.msg || '预测失败') + (r.raw ? ('\n\n【模型原文】\n' + r.raw) : '');
    toast(r.msg || '预测失败', 'warn');
    return;
  }
  $('btnPricePush').disabled = false;
  renderPfResult(r.forecast || {});
  toast('算好了，可以点「发到消息通知」', 'ok');
});


$('btnPricePush').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const b = $('btnPricePush');
  b.disabled = true;
  const r = await postJSON('/api/ai/market/forecast/push', {}, 20000);
  b.disabled = false;
  toast(r.msg || (r.ok ? '已推送' : '推送失败'), r.ok ? 'ok' : 'warn');
});


/* ⑥c 收成预估（05 section）：农场收成 + 周口/全国产量 + 全因素价格矩阵 */
const HV_DIR_BADGE = { '利多': 'badge-ok', '利空': 'badge-warn', '中性': 'badge-mute' };

const HV_CATS = ['自然因素', '人为与政策', '战争地缘', '市场金融'];


$('btnHarvestEst').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const b = $('btnHarvestEst');
  b.disabled = true;
  b.textContent = '估算中…（约 20~60 秒）';
  const r = await postJSON('/api/ai/harvest/estimate', {}, 150000);
  b.disabled = false;
  b.textContent = '算一算今年收成';
  if (!r.ok){ toast(r.msg || '估算失败', 'warn'); return; }
  renderHarvest(r.estimate || {});
  toast('收成预估完成', 'ok');
});

$('tvLoadAlarms').addEventListener('click', loadAlarms);

$('tvAlarmList').addEventListener('click', async (e) => {
  const b = e.target.closest('button[data-ack]');
  if (!b) return;
  if (!guardOffline()) return;
  const r = await postJSON('/api/alarms/ack', { id: b.dataset.ack, action: 'ack' }, 15000);
  toast(r.msg || (r.ok ? '已确认' : '失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) loadAlarms();
});


/* ══════════════════════════════════════════════════════════════
   10. 原后台功能合并（摄像头 / 天气 / 复位 / 剧本 / 沙盒 / 自检 / AI / 设置 / 留痕）
   ══════════════════════════════════════════════════════════════ */
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const need = (id) => { const el = $(id); return el ? String(el.value).trim() : ''; };


/* ---- 实时画面 ---- */
$('btnCam').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const online = !!(STATE.camera && STATE.camera.online);
  const b = $('btnCam');
  b.disabled = true; b.textContent = online ? '关闭中…' : '开启中…';
  const r = await postJSON('/api/camera', online ? { action: 'stop' } : { action: 'start' }, 25000);
  b.disabled = false; b.textContent = '开启摄像头';
  toast(r.msg || (r.ok ? '已执行' : '操作失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){ await sleep(1500); await refreshState(); hookVideo(); }
});

$('btnSnap').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const r = await postJSON('/api/snapshot', {}, 20000);
  toast(r.msg || (r.ok ? '已保存截帧' : '截帧失败'), r.ok ? 'ok' : 'warn');
});


/* ---- 拍照识别（2026-11-24 / 2026-11-26 改走定格大屏）---- */
$('btnCapture').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const b = $('btnCapture');
  stageBtnBusy(b, true, '拍照中…');
  try{
    const r = await postJSON('/api/capture', {}, 25000);
    if (!r || !r.ok){ toast((r && r.msg) || '拍照失败', 'warn'); return; }
    enterStageShot({
      kind: 'capture',
      previewUrl: API_BASE + r.url + '?t=' + Date.now(),
      shotUrl: API_BASE + r.url,
      objectUrl: null,
      name: r.name,
      ts: r.shot_ts,
      det: r.det || {},
      best: r.best || null,
      pending: false
    });
    /* 右侧卡片仍然同步展示这张照片（旧交互保留） */
    $('piShotImg').src = API_BASE + r.url + '?t=' + Date.now();
    $('piShotWrap').style.display = 'block';
    const best = r.best;
    const bestCn = best ? ((CLS_INFO[best.key] && CLS_INFO[best.key].cn) || best.key) : '';
    setText('piShotMeta', '拍照 ' + (r.shot_ts || '') + ' · '
      + (best ? '认到 ' + bestCn + ' · ' + fmt(best.count, 0) + ' 处' : '本帧未检出虫害'));
    toast(r.msg || '已拍照定格识别', 'ok');
  } finally {
    stageBtnBusy(b, false);
  }
});

/* ---- 上传识别（2026-11-26 移植自 v4.0）：本地图片 → /api/vision/upload → 大屏定格框选 ---- */
if ($('btnUploadDetect') && $('inpUploadDetect')){
  $('btnUploadDetect').addEventListener('click', () => {
    const b = $('btnUploadDetect');
    if (b.getAttribute('aria-disabled') === 'true') return;
    if (!guardOffline()) return;
    $('inpUploadDetect').click();
  });
  $('inpUploadDetect').addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!file) return;
    const b = $('btnUploadDetect');
    const localUrl = URL.createObjectURL(file);
    enterStageShot({
      kind: 'upload', previewUrl: localUrl, objectUrl: localUrl, shotUrl: '',
      name: file.name || 'upload.jpg',
      ts: new Date().toTimeString().slice(0, 8),
      det: {}, best: null, pending: true
    });
    stageBtnBusy(b, true, '识别中…');
    try{
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch(API_BASE + '/api/vision/upload', {
        method: 'POST', body: fd, credentials: 'same-origin'
      });
      const r = await res.json().catch(() => null);
      if (!r || !r.ok){
        URL.revokeObjectURL(localUrl);
        exitStageShot();
        toast((r && r.msg) || '上传识别失败', 'warn');
        return;
      }
      enterStageShot({
        kind: 'upload', previewUrl: localUrl, objectUrl: localUrl,
        shotUrl: API_BASE + r.url, name: r.name, ts: r.shot_ts,
        det: r.det || {}, best: r.best || null, pending: false
      });
      $('piShotImg').src = API_BASE + r.url + '?t=' + Date.now();
      $('piShotWrap').style.display = 'block';
      setText('piShotMeta', '上传 ' + (r.shot_ts || '') + ' · ' + (r.msg || ''));
      await refreshState();
      toast(r.msg || '图片识别完成', r.best ? 'ok' : 'warn');
    } catch (err) {
      URL.revokeObjectURL(localUrl);
      exitStageShot();
      toast('上传识别异常：' + (err && err.message ? err.message : '网络错误'), 'warn');
    } finally {
      stageBtnBusy(b, false);
    }
  });
}

if ($('btnBackLive')) $('btnBackLive').addEventListener('click', exitStageShot);
if ($('btnStagePlan')) $('btnStagePlan').addEventListener('click', openPestPlan);

/* 2026-11-26：「保存图片」导出屏幕上真正见到的图。
   原来它是一个 <a download> 直下 shotUrl 原图 —— 框/掩码/标签是前端 canvas 画的，
   下载下来根本没有，答辩截图对不上。现在把 img + camCanvas 合成一张再下载。 */
(function attachStageSave(){
  const link = $('btnStageSave');
  if (!link) return;
  link.addEventListener('click', async (e) => {
    const img = $('camImg');
    const cv = $('camCanvas');
    const fallback = link.getAttribute('href') || '';
    if (!img || !cv || !img.naturalWidth || !img.naturalHeight) return;  /* 没画面 → 走原生下载 */
    e.preventDefault();
    try{
      const w = img.naturalWidth, h = img.naturalHeight;
      const c = document.createElement('canvas');
      c.width = w; c.height = h;
      const ctx = c.getContext('2d');
      if (!ctx) throw new Error('canvas 2d 不可用');
      ctx.drawImage(img, 0, 0, w, h);
      if (cv.width > 0 && cv.height > 0) ctx.drawImage(cv, 0, 0, w, h);
      const blob = await new Promise((res) => c.toBlob(res, 'image/jpeg', 0.92));
      if (!blob) throw new Error('合成失败');
      const obj = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = obj;
      a.download = link.getAttribute('download') || '识别留档.jpg';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(obj), 4000);
      if (typeof toast === 'function') toast('已保存带识别框的图片', 'ok');
    } catch (err){
      if (fallback) { window.location.href = fallback; return; }
      if (typeof toast === 'function') toast('保存失败：' + (err && err.message ? err.message : '未知错误'), 'warn');
    }
  });
})();

/* 识别证据图的「存图 / 收起」 */
if ($('btnEvidenceSave')) $('btnEvidenceSave').addEventListener('click', () => {
  if (!EVIDENCE_URL) return;
  const a = document.createElement('a');
  a.href = EVIDENCE_URL;
  a.download = '识别证据_' + new Date().toTimeString().slice(0, 8).replace(/:/g, '') + '.jpg';
  document.body.appendChild(a); a.click(); a.remove();
});
if ($('btnEvidenceClose')) $('btnEvidenceClose').addEventListener('click', () => {
  const b = $('camEvidence');
  if (b) b.hidden = true;
});
if (typeof startDetPoll === 'function') startDetPoll();

$('piShotClose').addEventListener('click', () => {
  if (typeof exitStageShot === 'function' && STAGE_SHOT){ exitStageShot(); return; }
  PI_SHOT = null;
  $('piShotWrap').style.display = 'none';
  $('piShotImg').removeAttribute('src');
  renderPestInfo((STATE && STATE.camera && STATE.camera.detection) || {});
});

$('piShotImg').addEventListener('click', openPestPlan);

$('ppClose').addEventListener('click', () => { $('pestMask').style.display = 'none'; });

$('pestMask').addEventListener('click', (e) => {
  if (e.target === $('pestMask')) $('pestMask').style.display = 'none';
});


/* ---- 天气 ---- */
$('btnWxRefresh').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const b = $('btnWxRefresh'); b.disabled = true; b.textContent = '刷新中…';
  const r = await postJSON('/api/weather/refresh', {}, 50000);
  b.disabled = false; b.textContent = '刷新';
  if (r.weather){ WX = r.weather; STATE.weather = r.weather; renderWeather(STATE); }
  else {
    const w = await fetchJSON('/api/weather', 8000);
    if (w && w.ok){ WX = w; STATE.weather = w; renderWeather(STATE); }
  }
  toast(r.msg || (r.ok ? '天气已更新' : '刷新失败'), r.ok ? 'ok' : 'warn');
});

$('btnWxAdvice').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const b = $('btnWxAdvice'); b.disabled = true; b.textContent = '思考中…';
  const r = await postJSON('/api/weather/advice', { question: '' }, 130000);
  b.disabled = false; b.textContent = 'AI 建议';
  if (r.weather){ WX = r.weather; STATE.weather = r.weather; renderWeather(STATE); }
  const adv = r.advice || r;
  const txt = adv.summary || adv.headline || (adv.advice && adv.advice.summary) || r.msg || '未返回建议';
  $('wxAdvice').innerHTML = esc(String(txt))
    + (r.model ? '<br><span class="dim">' + esc(r.model) + ' · ' + (r.elapsed_s || '--') + ' s</span>' : '');
  toast(r.ok ? 'AI 建议已更新' : (r.msg || '生成失败'), r.ok ? 'ok' : 'warn');
});


/* 2026-11-23：演示剧本（A/B/C）、恢复视觉接管、沙盒测算入口随防控方案比对卡一并删除；
   后端 /api/scenario、/api/simulate、/api/vision/resume 接口保留 */

/* 告警关闭 = 确认：弹窗 + 四周红框一起消失，本次页面会话内不再显示（刷新后若仍有告警则再显示） */
$('flameAck').addEventListener('click', () => dismissAlarm('flame', 'flameMask'));

$('flameClose').addEventListener('click', () => dismissAlarm('flame', 'flameMask'));

$('flameMask').addEventListener('click', (e) => { if (e.target.id === 'flameMask') dismissAlarm('flame', 'flameMask'); });

$('smokeAck').addEventListener('click', () => dismissAlarm('smoke', 'smokeMask'));

$('smokeClose').addEventListener('click', () => dismissAlarm('smoke', 'smokeMask'));

$('waterAck').addEventListener('click', () => dismissAlarm('water', 'waterMask'));

$('waterClose').addEventListener('click', () => dismissAlarm('water', 'waterMask'));



/* ════════ 仿真网关自动同步条（2026-11-23）════════
   网页最顶端常驻：每 15 秒自动新开 IVS 会话核对「画布当前值 ↔ 网页值」；
   画布离线 → 自动调 /api/link/ensure 补拉链路；数值不一致 → 自动重建网关会话后复检。
   全程自动，无需人工干预；也可手动「重新检测 / 重连网关」。 */
(function(){
  const bar = $('gwBar');
  let gwBusy = false, gwLastOk = null, gwLastMeta = '', gwHealedAt = 0;

  function gwSet(cls, text, meta){
    if (meta != null) gwLastMeta = meta;
    bar.className = 'gwbar' + (cls ? ' ' + cls : '') + (bar.classList.contains('open') ? ' open' : '');
    setText('gwState', text);
    setText('gwMeta', gwLastMeta);
  }

  function renderRows(r){
    const rnd = !!(r.canvas && r.canvas.random_mode);
    setHTMLIfChanged($('gwRows'), (r.rows || []).map((row) => {
      const digits = (row.unit === 'lx' || row.unit === 'ppm') ? 0 : 1;
      const ivs = row.ivs == null ? '--' : fmt(row.ivs, digits) + (row.unit ? ' ' + row.unit : '');
      const web = row.web == null ? '--' : fmt(row.web, digits) + (row.unit ? ' ' + row.unit : '');
      const st = row.state === 'ok' ? '一致' : row.state === 'diff' ? '滞后' : '缺测';
      const badge = rnd ? ' <span class="dim" style="font-size:10px">随机</span>' : '';
      return '<div class="gw-row"><span>' + esc(row.label) + badge + '</span>'
        + '<span><b>' + ivs + '</b> <span class="dim">↔</span> ' + web
        + ' <span class="st-' + row.state + '">' + st + '</span></span></div>';
    }).join('') || '<div class="dim" style="font-size:11px">本次未收到任何数据帧</div>');
    setText('gwSummary', r.msg || '');
  }

  /* 自动修复：直接走「一键自动匹配」流水线（扫端口→修配置→重启网关→复核），25 秒节流防抖 */
  function autoHeal(kind){
    const now = Date.now();
    if (now - gwHealedAt < 25000) return;
    gwHealedAt = now;
    gwSet('syncing', kind === 'offline'
      ? '画布离线 · 正在自动匹配网关并补拉链路…'
      : '数值不一致 · 正在自动匹配网关并重建会话…');
    fetchJSON('/api/gateway/auto_match', 60000)
      .catch(() => null)
      .then((r) => {
        if (r && r.sync) renderRows(r.sync);
        setTimeout(() => gwCheck(true), 4000);
      });
  }

  async function gwCheck(silent){
    if (gwBusy) return;
    gwBusy = true;
    const wasOk = gwLastOk;
    gwSet('syncing', '正在自动检测仿真网关…');
    try{
      const r = await fetchJSON('/api/sync/check', 15000);
      if (!r){
        gwLastOk = false;
        gwSet('bad', '检测无响应（后台 5001 未运行？）');
        return;
      }
      const g = r.gateway || {};
      const meta = (g.ivs_ip ? g.ivs_ip + ':' + (g.ivs_port || '?') + ' · ' : '')
        + (r.frames != null ? r.frames + ' 帧 · ' : '')
        + (r.jitter ? '抖动 ≤' + r.jitter + '% · ' : '')
        + (r.elapsed != null ? '耗时 ' + r.elapsed.toFixed(1) + 's · ' : '')
        + '检查于 ' + new Date().toTimeString().slice(0, 8);
      if (r.ivs_online === false || g.control === false){
        gwLastOk = false;
        gwSet('bad', (r.msg || '画布离线（IVS 未运行或未通电）') + ' · 正在自动补拉链路…', meta);
        autoHeal('offline');
      } else if (r.ok){
        gwLastOk = true;
        gwSet('ok', r.msg || '已同步 · 网页数值 = 画布当前值', meta);
        renderRows(r);
      } else {
        /* 2026-11-24：数值抖动不再触发「一键自动匹配」（那会扫端口/重启网关、把会话打断），
           只如实显示落后原因；真正的断线在上面的 bad 分支里才自愈。 */
        gwLastOk = false;
        gwSet('warn', r.msg || '网页数值滞后于画布 · 等下一帧', meta);
        renderRows(r);
      }
      if (!silent && wasOk !== gwLastOk){
        toast(gwLastOk ? '仿真网关已同步' : '网关同步异常，已触发自动修复', gwLastOk ? 'ok' : 'warn');
      }
    } finally {
      gwBusy = false;
    }
  }

  /* 交互：点条展开/收起逐项对比面板；按钮各自独立（阻断冒泡） */
  bar.addEventListener('click', () => bar.classList.toggle('open'));
  $('gwPanel').addEventListener('click', (e) => e.stopPropagation());
  /* ⚡ 自动匹配：一键自愈（扫端口→修配置→重启网关→复核同步），期间屏蔽周期检测抢占 */
  $('gwMatch').addEventListener('click', async (e) => {
    e.stopPropagation();
    if (gwBusy) return;
    gwBusy = true;
    gwSet('syncing', '正在自动匹配虚拟仿真平台网关（扫描端口 → 修配置 → 重启网关 → 复核同步）…');
    try{
      const r = await fetchJSON('/api/gateway/auto_match', 60000).catch(() => null);
      if (!r){
        gwLastOk = false;
        gwSet('bad', '自动匹配请求失败（后台 5001 未运行？）');
        return;
      }
      if (r.sync) renderRows(r.sync);
      const drift = r.port_drift ? ('端口漂移已纠正：' + (r.changed || []).join('；')) : '端口无漂移';
      gwLastOk = !!r.ok;
      gwSet(r.ok ? 'ok' : 'warn',
        (r.ok ? '已匹配并同步 · ' : '匹配完成 · ') + drift,
        (r.target_port ? '目标端口 ' + r.target_port + ' · ' : '')
        + ((r.ports_found || []).length ? '在线端口 ' + r.ports_found.join('/') + ' · ' : '')
        + new Date().toTimeString().slice(0, 8));
      toast((r.ok ? '网关自动匹配成功：' : '自动匹配完成：') + (r.msg || ''), r.ok ? 'ok' : 'warn');
    } finally {
      gwBusy = false;
    }
  });
  $('gwRecheck').addEventListener('click', (e) => { e.stopPropagation(); gwCheck(); });
  $('gwReconnect').addEventListener('click', async (e) => {
    e.stopPropagation();
    if (!guardOffline()) return;
    gwSet('syncing', '正在重建数据网关 IVS 会话…');
    const r = await postJSON('/api/sync/reconnect', {}, 30000).catch(() => ({ ok:false, msg:'重连请求失败' }));
    toast(r.msg || (r.ok ? '已请求重连' : '重连失败'), r.ok ? 'ok' : 'warn');
    setTimeout(() => gwCheck(), 3200);
  });

  setTimeout(() => gwCheck(true), 1200);        /* 首轮：等后台就绪后再检测 */
  setTimeout(() => scanAndFillCameras(true), 3000);  /* 首轮：静默扫描镜头，填充顶端选择器 */
  setInterval(() => gwCheck(true), 15000);      /* 常驻自动检测：15 秒一轮 */
})();

$('btnAsk').addEventListener('click', () => openDrawer('drawerAI'));

$('btnAskSend').addEventListener('click', askAI);

$('askInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') askAI(); });


/* ---- 系统设置 ---- */
$('btnSavePlot').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const body = { crop: need('setCrop'), growth_stage: need('setStage') };
  if (!body.crop){ toast('作物名不能为空', 'warn'); return; }
  const r = await postJSON('/api/plot', body, 15000);
  toast(r.msg || (r.ok ? '地块已保存' : '保存失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('btnSaveLlm').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const body = { base_url: need('setLlmUrl'), model: need('setLlmModel') };
  const temp = need('setLlmTemp'), toks = need('setLlmTokens'), key = need('setLlmKey');
  if (temp !== '') body.temperature = Number(temp);
  if (toks !== '') body.max_tokens = Number(toks);
  if (key) body.api_key = key;
  const r = await postJSON('/api/ai/config', body, 20000);
  toast(r.msg || (r.ok ? '大模型配置已保存' : '保存失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('btnTestLlm').addEventListener('click', async () => {
  if (!guardOffline()) return;
  toast('正在测试连通性…', 'ok');
  const r = await postJSON('/api/ai/test', {}, 60000);
  toast(r.msg || (r.ok ? '连通' : '失败'), r.ok ? 'ok' : 'warn');
});

$('btnApplyModel').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const path = need('setModelPath') || 'models/best.pt';
  if (!confirm('将热切换权重到 ' + path + '，继续？')) return;
  const r = await postJSON('/api/model/apply', { path: path, overwrite_best: true }, 60000);
  toast(r.msg || (r.ok ? '已切换模型' : '切换失败'), r.ok ? 'ok' : 'warn');
  if (r.ok) refreshState();
});

$('btnSetPwd').addEventListener('click', async () => {
  const oldP = need('setPwdOld'), np = need('setPwdNew'), np2 = need('setPwd2');
  if (!np || np.length < 4){ toast('新口令至少 4 位', 'warn'); return; }
  if (np !== np2){ toast('两次输入不一致', 'warn'); return; }
  if (!guardOffline()) return;
  const r = await postJSON('/api/auth/password', { old: oldP, new: np }, 15000);
  toast(r.msg || (r.ok ? '口令已更新' : '修改失败'), r.ok ? 'ok' : 'warn');
  if (r.ok){ $('setPwdOld').value = ''; $('setPwdNew').value = ''; $('setPwd2').value = ''; }
});

$('btnEncrypt').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const cur = !!((STATE.security || {}).encrypt_secrets);
  const r = await postJSON('/api/security/encrypt', { enabled: !cur }, 30000);
  toast(r.msg || (r.ok ? '已更新加密状态' : '操作失败'), r.ok ? 'ok' : 'warn');
});

$('btnTrain').addEventListener('click', async () => {
  if (!guardOffline()) return;
  const yaml = need('setYaml');
  if (!yaml){ toast('data.yaml 路径不能为空', 'warn'); return; }
  if (!confirm('训练会占用显卡并长时间运行，确认开始？')) return;
  const r = await postJSON('/api/train', {
    data_yaml: yaml,
    epochs: Number(need('setEpochs') || 50),
    imgsz: Number(need('setImgsz') || 640),
    base_model: null
  }, 30000);
  toast(r.msg || (r.ok ? '已提交训练' : '提交失败'), r.ok ? 'ok' : 'warn');
  if ($('trainMsg')) $('trainMsg').textContent = r.msg || (r.ok ? '训练已提交' : '失败');
});


/* ---- 数据留痕：日志 / 报警 ---- */
$('btnLoadLogs').addEventListener('click', async () => {
  if (!guardOffline()) return;
  $('logBox').textContent = '加载中…';
  const r = await fetchJSON('/api/logs?limit=40', 15000);
  if (!r){ $('logBox').textContent = '接口无响应'; return; }
  /* /api/logs 真实结构：{ok, decisions:[], mqtt:[], next}（不是 lines） */
  const rows = [];
  (Array.isArray(r.decisions) ? r.decisions : []).forEach((x) =>
    rows.push('[决策] ' + String(x.ts || '') + '  ' + String(x.title || x.best || '') + '  ' + String(x.reason || '').slice(0, 120)));
  (Array.isArray(r.mqtt) ? r.mqtt : []).forEach((x) =>
    rows.push('[MQTT] ' + String(x.ts || '') + '  ' + String(x.topic || '') + '  ' + String(x.payload || '').slice(0, 120)));
  (Array.isArray(r.lines) ? r.lines : []).forEach((x) => rows.push(typeof x === 'string' ? x : JSON.stringify(x)));
  $('logBox').textContent = rows.length ? rows.join('\n') : JSON.stringify(r, null, 2).slice(0, 3000);
});

$('btnLoadAlarms').addEventListener('click', async () => {
  if (!guardOffline()) return;
  $('alarmList').innerHTML = '<div class="list-item dim">加载中…</div>';
  const r = await fetchJSON('/api/alarms', 15000);
  const items = (r && (r.items || r.alarms)) || [];
  $('alarmList').innerHTML = items.length ? items.slice(0, 20).map((a) =>
    '<div class="list-item"><span class="mono dim" style="flex:0 0 62px">' + esc(String(a.ts || '').slice(11, 16)) + '</span>'
    + '<span style="flex:1;min-width:0">' + esc(a.title || a.msg || a.kind || '报警')
    + '<span class="dim" style="display:block;font-size:11px">' + esc(a.detail || '') + '</span></span>'
    + '<span class="badge badge-mute">' + esc(a.level || a.status || '') + '</span></div>').join('')
    : '<div class="list-item dim">暂无报警</div>';
});


/* ══════════════════════════════════════════════════════════════
   9. 启动
   ══════════════════════════════════════════════════════════════ */
renderAll();
          // 先用快照立刻出画面，绝不白屏
setMode(false, FILE_MODE ? ('正在探测 ' + API_BASE) : '正在探测 /api/state');

hydrate();
            // 再尝试连接

/* 2026-11-24：刷新后停在当前视图（#settings / #samples / #trace …） */
(function restoreViewFromHash(){
  const k = (location.hash || '').replace(/^#/, '');
  if (k && VIEW_KINDS.includes(k)) openView(k);
})();

window.addEventListener('hashchange', () => {
  const k = (location.hash || '').replace(/^#/, '');
  if (!k){ closeView(); return; }
  if (VIEW_KINDS.includes(k)) openView(k);
});

