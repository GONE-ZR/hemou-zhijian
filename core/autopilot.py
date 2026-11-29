# -*- coding: utf-8 -*-
"""自动执行引擎：规则表 + 仲裁器 + 执行后回读（方案一 + 方案二的仲裁器）。

设计取舍
--------
- 规则表（JSON 声明，不是 eval 字符串）→ 可解释、可热改、出 bug 好查
- 仲裁器（安全等级 > 优先级 > 互斥组）→ 安全类永远压过生产类，内涝强排会挂起灌溉
- 字段缺失 = 规则「跳过并记录」，不报错 → 4 个新传感器（水温/肥桶称重/泵转速/闸门位移）
  还没接入时，工况 1/2/4/6 的规则先存在，通道补齐后自动生效
- verify：下发开泵后 3 秒回读转速，<=阈值 判卡堵/缺相 → 急停（工况 4）

等级（数字越大越优先，高等级会挂起低等级）
    estop 100  急停按钮
    fire   80  火焰/烟雾/PM2.5
    flood  60  内涝强排
    fault  50  泵卡堵/继电器粘连
    prod   40  抗旱/追氮/灌溉
    info   10  仅提示
"""

import json
import os
import threading
import time

LEVELS = {'estop': 100, 'fire': 80, 'flood': 60, 'fault': 50, 'prod': 40, 'info': 10}
LEVEL_CN = {'estop': '急停', 'fire': '火灾', 'flood': '内涝', 'fault': '故障', 'prod': '生产', 'info': '提示'}

# 物理量程，防止画布给了 0 或离谱值时误动作
SANE = {
    'soil_moisture': (0, 100), 'nh3': (0, 500), 'ph': (0, 14),
    'pressure': (80, 110), 'level': (0, 3000), 'pm25': (0, 1000),
    'light': (0, 200000), 'angle': (0, 90), 'vibration': (0, 10),
    'water_temp': (-5, 60), 'fert_weight': (0, 50000), 'pump_rpm': (0, 6000),
    'gate_pos': (-50, 2000), 'sound': (0, 200), 'co2': (0, 5000),
}

# 默认规则：覆盖 10 个工况。actions 里的 device 是 relays 里的 id 或名称关键字。
DEFAULT_RULES = [
    # ---------- 工况 1 精准抗旱（防冷害） ----------
    {
        'id': 'drought_pump', 'name': '精准抗旱抽水', 'level': 'prod', 'priority': 40,
        'when': {'all': [{'field': 'soil_moisture', 'lt': 38},
                         {'field': 'water_temp', 'gte': 10}]},
        'exit_when': {'any': [{'field': 'soil_moisture', 'gte': 60}]},
        'then': [{'device': '深井主抽水泵', 'action': 'on'},
                 {'device': '微喷', 'action': 'on'}],
        'exit_then': [{'device': '深井主抽水泵', 'action': 'off'},
                      {'device': '微喷', 'action': 'off'}],
        'verify': {'field': 'pump_rpm', 'op': 'gt', 'value': 50, 'after_s': 3.0},
        'on_verify_fail': [{'device': '深井主抽水泵', 'action': 'off'}],
        'min_hold_s': 30, 'cooldown_s': 60,
    },
    {
        'id': 'drought_hold_cold', 'name': '水温过低延迟抽水（蓄温防僵苗）', 'level': 'info', 'priority': 10,
        'when': {'all': [{'field': 'soil_moisture', 'lt': 38},
                         {'field': 'water_temp', 'lt': 10}]},
        'exit_when': {'any': [{'field': 'water_temp', 'gte': 10},
                              {'field': 'soil_moisture', 'gte': 60}]},
        'then': [{'action': 'note', 'text': '土湿偏低但水温过低，延迟抽水蓄温防僵苗'}],
        'cooldown_s': 300,
    },
    # ---------- 工况 2 水肥测土追氮（防干烧） ----------
    {
        'id': 'nh3_topdress', 'name': '缺氮追肥', 'level': 'prod', 'priority': 40,
        'when': {'all': [{'field': 'nh3', 'lt': 32},
                         {'field': 'fert_weight', 'gte': 800}]},
        'exit_when': {'any': [{'field': 'nh3', 'gte': 45}]},
        'then': [{'device': '注肥', 'action': 'on'}],
        'exit_then': [{'device': '注肥', 'action': 'off'}],
        'verify': {'field': 'pump_rpm', 'op': 'gt', 'value': 50, 'after_s': 3.0},
        'on_verify_fail': [{'device': '注肥', 'action': 'off'}],
        'min_hold_s': 20, 'cooldown_s': 60,
    },
    {
        'id': 'fert_dry_run_guard', 'name': '肥桶将空切断注肥泵（防干烧）', 'level': 'fault', 'priority': 50,
        'when': {'all': [{'field': 'fert_weight', 'lte': 500}]},
        'exit_when': {'any': [{'field': 'fert_weight', 'gte': 800}]},
        'then': [{'device': '注肥', 'action': 'off'}],
        'note_always': True, 'cooldown_s': 120,
    },
    # ---------- 工况 3 水质酸碱拦截 ----------
    {
        'id': 'ph_interlock', 'name': '酸碱异常拦截', 'level': 'fault', 'priority': 55,
        'when': {'any': [{'field': 'ph', 'lt': 5.5}, {'field': 'ph', 'gt': 8.5}]},
        'exit_when': {'all': [{'field': 'ph', 'gte': 5.5}, {'field': 'ph', 'lte': 8.5}]},
        'then': [{'device': '深井主抽水泵', 'action': 'off'},
                 {'device': '注肥', 'action': 'off'},
                 {'device': '高杆', 'action': 'on'}],
        'exit_then': [{'device': '高杆', 'action': 'off'}],
        'cooldown_s': 30,
    },
    # ---------- 工况 4 泵卡堵 / 反转 ----------
    {
        'id': 'pump_stall', 'name': '泵卡堵/缺相急停', 'level': 'fault', 'priority': 60,
        'when': {'all': [{'field': 'pump_rpm', 'lte': 5}]},
        'exit_when': {'any': [{'field': 'pump_rpm', 'gte': 50}]},
        'then': [{'device': '深井主抽水泵', 'action': 'off'},
                 {'device': '注肥', 'action': 'off'},
                 {'device': '高杆', 'action': 'on'}],
        'delay_s': 3, 'cooldown_s': 60,
    },
    # ---------- 工况 5 低气压 + 内涝强排 ----------
    {
        'id': 'storm_warn', 'name': '低气压强对流预警', 'level': 'info', 'priority': 15,
        'when': {'all': [{'field': 'pressure', 'lt': 98.5}]},
        'exit_when': {'any': [{'field': 'pressure', 'gte': 99.5}]},
        'then': [{'action': 'note', 'text': '气压 98.5kPa 以下，注意强对流天气'}],
        'cooldown_s': 600,
    },
    {
        'id': 'flood_drain', 'name': '沟渠超标强排', 'level': 'flood', 'priority': 60,
        'when': {'all': [{'field': 'level', 'gte': 850}]},
        'exit_when': {'any': [{'field': 'level', 'lte': 500}]},
        'then': [{'device': '深井主抽水泵', 'action': 'off'},
                 {'device': '微喷', 'action': 'off'},
                 {'device': '强排', 'action': 'on'},
                 {'device': '高杆', 'action': 'on'}],
        'exit_then': [{'device': '强排', 'action': 'off'},
                      {'device': '高杆', 'action': 'off'}],
        'min_hold_s': 60, 'cooldown_s': 30,
    },
    # ---------- 工况 6 水闸开度校核 ----------
    {
        'id': 'gate_check', 'name': '闸门未开却引水校核', 'level': 'fault', 'priority': 52,
        'when': {'all': [{'field': 'gate_pos', 'lte': 5},
                         {'field': 'soil_moisture', 'lt': 38}]},
        'exit_when': {'any': [{'field': 'gate_pos', 'gte': 50}]},
        'then': [{'device': '深井主抽水泵', 'action': 'off'},
                 {'action': 'note', 'text': '闸门开度 0mm，无法引水，已停泵'}],
        'delay_s': 5, 'cooldown_s': 120,
    },
    # ---------- 工况 7 风振 + 倒伏双因子 ----------
    {
        'id': 'lodging', 'name': '倒伏判定（风振+倾角）', 'level': 'fault', 'priority': 58,
        'when': {'all': [{'field': 'angle', 'gte': 30},
                         {'field': 'vibration', 'gte': 1}]},
        'exit_when': {'any': [{'field': 'angle', 'lt': 15}]},
        'then': [{'device': '高杆', 'action': 'on'},
                 {'action': 'note', 'text': '倾角≥30° 且有风振，判定真倒伏'}],
        'exit_then': [{'device': '高杆', 'action': 'off'}],
        'delay_s': 3, 'cooldown_s': 120,
    },
    # ---------- 工况 8 三源火灾 ----------
    {
        'id': 'fire_three_source', 'name': '火灾多源交叉确认', 'level': 'fire', 'priority': 80,
        'when': {'any': [{'field': 'flame', 'gte': 1},
                         {'field': 'smoke', 'gte': 1},
                         {'field': 'pm25', 'gte': 260}]},
        'exit_when': {'all': [{'field': 'flame', 'lt': 1},
                              {'field': 'smoke', 'lt': 1},
                              {'field': 'pm25', 'lt': 150}]},
        'then': [{'device': '蜂鸣', 'action': 'on'},
                 {'device': '高杆', 'action': 'on'},
                 {'device': '微喷', 'action': 'on'},
                 {'device': '深井主抽水泵', 'action': 'off'},
                 {'device': '注肥', 'action': 'off'}],
        'exit_then': [{'device': '蜂鸣', 'action': 'off'}],
        'cooldown_s': 20,
    },
    # ---------- 工况 9 夜间护苗 ----------
    {
        'id': 'night_lamp', 'name': '天黑自动开杀虫灯', 'level': 'prod', 'priority': 30,
        'when': {'all': [{'field': 'light', 'lt': 40}]},
        'exit_when': {'any': [{'field': 'light', 'gte': 200}]},
        'then': [{'device': '杀虫灯', 'action': 'on'}],
        'exit_then': [{'device': '杀虫灯', 'action': 'off'}],
        'cooldown_s': 300,
    },
    {
        'id': 'bird_scare', 'name': '鸟害驱离', 'level': 'prod', 'priority': 30,
        'when': {'all': [{'field': 'sound', 'gte': 1}]},
        'exit_when': {'any': [{'field': 'sound', 'lt': 1}]},
        'then': [{'device': '蜂鸣', 'action': 'on'}],
        'exit_then': [{'device': '蜂鸣', 'action': 'off'}],
        'cooldown_s': 60,
    },
    # ---------- 工况 10 周界 + 急停 ----------
    {
        'id': 'perimeter', 'name': '周界光栅侵入', 'level': 'flood', 'priority': 65,
        'when': {'any': [{'field': 'beam', 'gte': 1}]},
        'exit_when': {'all': [{'field': 'beam', 'lt': 1}]},
        'then': [{'device': '蜂鸣', 'action': 'on'},
                 {'device': '电磁锁', 'action': 'on'}],
        'exit_then': [{'device': '电磁锁', 'action': 'off'}],
        'cooldown_s': 30,
    },
    {
        'id': 'estop', 'name': '田头紧急停泵', 'level': 'estop', 'priority': 100,
        'when': {'any': [{'field': 'estop', 'gte': 1}]},
        'exit_when': {'all': [{'field': 'estop', 'lt': 1}]},
        'then': [{'device': '深井主抽水泵', 'action': 'off'},
                 {'device': '注肥', 'action': 'off'},
                 {'device': '强排', 'action': 'off'},
                 {'device': '微喷', 'action': 'off'},
                 {'device': '蜂鸣', 'action': 'on'}],
        'cooldown_s': 5,
    },
]

MODES = ('off', 'hint', 'auto')
MODE_CN = {'off': '关闭', 'hint': '仅提示', 'auto': '自动执行'}

# 规则里用「人话设备名」，下发前映射到 config.json platform.relays 的真实 device 名。
# 2026-11-24 实测：现网 15 路继电器里没有「深井主抽水泵」这个通道，
# 最接近的是「机井首部电磁锁」（井口电磁阀）；「微喷」= 玉米/土壤喷灌阀；
# 「注肥」= 水肥滴灌喷头。映射集中在这里，改设备只要改这张表。
DEV_ALIAS = {
    # 2026-11-24：v4.0 画布把深井泵单独接在 0x2019 ch1，不再借用电磁锁
    '深井主抽水泵': '深井主抽水泵',
    '微喷': '玉米喷灌',
    '注肥': '水肥滴灌喷头',
    '强排': '排涝强排泵口',
    '高杆': '高杆灾害警示灯',
    '蜂鸣': '次声波驱鸟火警蜂鸣器',
    '杀虫灯': '太阳能杀虫灯',
    '电磁锁': '机井首部电磁锁',
}


def _log_swallowed(owner, where, exc):
    """记录被忽略的异常：同一位置/同类型 60 秒内只记一次，避免刷屏。"""
    import logging
    import time

    key = (where, type(exc).__name__)
    now = time.time()
    if now - _SWALLOW_LOG.get(key, 0) < 60:
        return
    _SWALLOW_LOG[key] = now
    msg = f'[忽略异常] {where}: {type(exc).__name__}: {str(exc)[:200]}'
    log = getattr(owner, 'log', None)
    if callable(log):
        try:
            log(msg)
        except Exception:  # noqa: BLE001 —— 日志再失败也只能放弃，不能影响主流程
            return
        return
    try:
        logging.getLogger(__name__).debug(msg)
    except Exception:  # noqa: BLE001 —— 兜底日志失败同样只能放弃
        return


_SWALLOW_LOG = {}


def _num(v):
    try:
        if v is None or v == '':
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _eval_cond(cond, env):
    """返回 (matched, missing_field_list)。缺失字段 → 不匹配且记录。"""
    if 'all' in cond:
        missing, ok = [], True
        for c in cond['all']:
            m, mi = _eval_cond(c, env)
            missing += mi
            if not m:
                ok = False
        return ok, missing
    if 'any' in cond:
        missing, ok = [], False
        for c in cond['any']:
            m, mi = _eval_cond(c, env)
            missing += mi
            if m:
                ok = True
        return ok, missing
    if 'not' in cond:
        m, mi = _eval_cond(cond['not'], env)
        return (not m), mi

    field = cond.get('field')
    v = _num(env.get(field))
    if v is None:
        return False, [field]
    lo, hi = SANE.get(field, (None, None))
    if lo is not None and not (lo <= v <= hi):
        return False, [field]      # 越界当缺失，避免画布给 0/离谱值导致误动作
    if 'lt' in cond and not v < cond['lt']:
        return False, []
    if 'lte' in cond and not v <= cond['lte']:
        return False, []
    if 'gt' in cond and not v > cond['gt']:
        return False, []
    if 'gte' in cond and not v >= cond['gte']:
        return False, []
    if 'eq' in cond and not v == cond['eq']:
        return False, []
    return True, []


class RuleState:
    def __init__(self):
        self.active = False
        self.since = 0.0
        self.last_fire = 0.0
        self.last_exit = 0.0
        self.pending_verify = None     # {'at': ts, 'spec': {...}}
        self.fail_count = 0


class Autopilot:
    def __init__(self, app, data_dir):
        self.app = app
        self.path = os.path.join(data_dir, 'autopilot.json')
        self.lock = threading.Lock()
        self.mode = 'off'
        self.rules = []
        self.state = {}
        self.events = []
        self._last_tick = 0.0
        self._claims = {}
        self._load()
        self._resolve_rules()

    # ---------- 持久化 ----------
    def _load(self):
        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                d = json.load(f)
            self.mode = d.get('mode') if d.get('mode') in MODES else 'off'
        except Exception:
            self.mode = 'off'

    def _save(self):
        try:
            tmp = self.path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'mode': self.mode, 'enabled_rules': self._enabled_map()},
                          f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            self.app.log('[自动执行] 持久化失败：%s' % e)

    def _enabled_map(self):
        return {r['id']: bool(r.get('enabled', True)) for r in self.rules}

    def _resolve_rules(self):
        cfg = self.app.cfg.setdefault('autopilot', {})
        cfg.setdefault('rules', None)
        raw = cfg.get('rules')
        if not raw:
            raw = json.loads(json.dumps(DEFAULT_RULES))
            cfg['rules'] = raw
        saved = {}
        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                saved = json.load(f).get('enabled_rules') or {}
        except Exception as exc:
            _log_swallowed(self, 'core/autopilot.py:357', exc)
        self.rules = []
        for r in raw:
            r = dict(r)
            if r.get('id') in saved:
                r['enabled'] = saved[r['id']]
            r.setdefault('enabled', True)
            # 把「人话设备名」翻成 relays 里的真实 device 名
            for key in ('then', 'exit_then', 'on_verify_fail'):
                acts = []
                for a in (r.get(key) or []):
                    a = dict(a)
                    if a.get('device') in DEV_ALIAS:
                        a['device'] = DEV_ALIAS[a['device']]
                    acts.append(a)
                if acts:
                    r[key] = acts
            self.rules.append(r)
            self.state[r['id']] = RuleState()
        self.rules.sort(key=lambda r: (LEVELS.get(r.get('level'), 10), r.get('priority', 0)), reverse=True)

    # ---------- 对外接口 ----------
    @property
    def enabled(self):
        return self.mode in ('hint', 'auto')

    def set_mode(self, mode):
        if mode not in MODES:
            return '模式只能是 off / hint / auto'
        self.mode = mode
        self._save()
        self.app.log('[自动执行] 切换为「%s」' % MODE_CN[mode])
        return '已切换为「%s」' % MODE_CN[mode]

    def set_enabled(self, on):
        """兼容旧 /api/custody 接口。"""
        return self.set_mode('auto' if on else 'off')

    def recent(self, n=8):
        return self.events[-n:]

    def snapshot(self):
        active = [{'id': r['id'], 'name': r['name'], 'level': r.get('level'),
                   'level_cn': LEVEL_CN.get(r.get('level'), '')}
                  for r in self.rules if self.state[r['id']].active]
        return {
            'enabled': self.enabled,
            'mode': self.mode,
            'mode_cn': MODE_CN.get(self.mode, self.mode),
            'active': active,
            'rules': [{'id': r['id'], 'name': r['name'], 'level': r.get('level'),
                       'level_cn': LEVEL_CN.get(r.get('level'), ''),
                       'enabled': r.get('enabled', True),
                       'active': self.state[r['id']].active}
                      for r in self.rules],
            'events': self.recent(8),
        }

    # ---------- 动作 ----------
    def _resolve_device(self, kw):
        if not kw:
            return None
        for r in (self.app.relays or []):
            for k in ('id', 'name', 'device'):
                if kw == str(r.get(k) or ''):
                    return r
        for r in (self.app.relays or []):
            for k in ('id', 'name', 'device'):
                if kw in str(r.get(k) or ''):
                    return r
        return None

    def _apply(self, actions, rule):
        done = []
        lvl = LEVELS.get(rule.get('level'), 10)
        for a in actions or []:
            if a.get('action') == 'note':
                self._event(rule, 'note', a.get('text') or '')
                continue
            dev = self._resolve_device(a.get('device'))
            if dev is None:
                self._log_once('[自动执行] 规则「%s」找不到设备「%s」，已跳过'
                               % (rule['name'], a.get('device')))
                continue
            # ---- 仲裁：同一 tick 内，高等级规则优先占用设备，低等级不得抢 ----
            rid = dev.get('id')
            claimed = self._claims.get(rid)
            if claimed is not None and claimed > lvl:
                self._event(rule, 'blocked',
                            '设备「%s」已被更高等级规则占用，本次不下发'
                            % (dev.get('device') or dev.get('name') or rid))
                continue
            self._claims[rid] = lvl
            on = a.get('action') == 'on'
            try:
                # 真实签名：set_relay(relay_id, on, duration_s, reason, source) -> (ok, info, payload)
                ok, info, _payload = self.app.set_relay(
                    rid, on, duration_s=None,
                    reason='自动执行：%s' % rule['name'], source='autopilot')
                done.append({'device': dev.get('device') or dev.get('name'), 'on': on, 'ok': bool(ok)})
            except Exception as e:
                done.append({'device': a.get('device'), 'on': on, 'ok': False, 'msg': str(e)})
        return done

    _logged = set()

    def _log_once(self, msg):
        if msg in self._logged:
            return
        self._logged.add(msg)
        self.app.log(msg)

    def _event(self, rule, kind, detail, results=None):
        ev = {'ts': time.strftime('%H:%M:%S'), 'rule': rule['id'], 'name': rule['name'],
              'level': rule.get('level'), 'kind': kind, 'detail': detail,
              'actions': results or []}
        self.events.append(ev)
        self.events = self.events[-200:]
        try:
            self.app.bus.publish('autopilot', ev)
        except Exception as exc:
            _log_swallowed(self, 'core/autopilot.py:478', exc)
        return ev

    # ---------- 主循环 ----------
    def evaluate(self):
        if self.mode == 'off':
            return
        now = time.time()
        if now - self._last_tick < 1.0:
            return
        self._last_tick = now
        with self.lock:
            env = dict(getattr(self.app, 'env', {}) or {})
            # 仲裁窗口：每个 tick 重建，记录本 tick 内每个设备被哪一级占用
            self._claims = {}
            self._check_verify(env, now)
            for rule in self.rules:
                self._tick_rule(rule, env, now)

    def _tick_rule(self, rule, env, now):
        st = self.state[rule['id']]
        if not rule.get('enabled', True):
            return
        matched, missing = _eval_cond(rule.get('when') or {}, env)
        if not matched and missing:
            # 字段还没接入 → 判断不了（不是「没触发」），静默跳过，等通道补齐自动生效。
            # 注意不能写成 if missing —— 那会误杀「any」条件的规则：
            # 火灾规则是 flame OR smoke OR pm25，烟难缺字段但火焰已命中时必须照常动作。
            return

        # 延迟确认（防抖）：连续满足 delay_s 秒才动作
        delay = float(rule.get('delay_s') or 0)
        if matched and not st.active and delay > 0:
            if not getattr(st, 'cand_since', 0):
                st.cand_since = now
            if now - st.cand_since < delay:
                return
        elif not matched:
            st.cand_since = 0

        if matched and not st.active:
            if now - st.last_fire < float(rule.get('cooldown_s') or 0):
                return
            st.active = True
            st.since = now
            st.last_fire = now
            if self.mode == 'auto':
                res = self._apply(rule.get('then'), rule)
                self._event(rule, 'enter', '触发条件满足，已下发动作', res)
            else:
                self._event(rule, 'enter', '【仅提示】触发条件满足（未下发动作）')
            v = rule.get('verify')
            if v and self.mode == 'auto':
                st.pending_verify = {'at': now + float(v.get('after_s') or 3.0), 'spec': v}
            return

        # 仍处于激活：检查最小驻留
        if st.active:
            held = now - st.since >= float(rule.get('min_hold_s') or 0)
            exit_matched, _ = _eval_cond(rule.get('exit_when') or {}, env) if rule.get('exit_when') else (False, [])
            if exit_matched and held:
                st.active = False
                st.last_exit = now
                if self.mode == 'auto' and rule.get('exit_then'):
                    res = self._apply(rule.get('exit_then'), rule)
                    self._event(rule, 'exit', '解除条件满足，已复位', res)
                else:
                    self._event(rule, 'exit', '解除')

    def _check_verify(self, env, now):
        for rule in self.rules:
            st = self.state[rule['id']]
            pv = st.pending_verify
            if not pv or now < pv['at']:
                continue
            st.pending_verify = None
            spec = pv['spec']
            field = spec.get('field')
            v = _num(env.get(field))
            if v is None:
                self._event(rule, 'verify', '回读字段 %s 缺失，无法校核' % field)
                continue
            ok = False
            if spec.get('op') == 'gt':
                ok = v > float(spec.get('value') or 0)
            elif spec.get('op') == 'lte':
                ok = v <= float(spec.get('value') or 0)
            if ok:
                self._event(rule, 'verify', '回读 %s = %.0f，校核通过' % (field, v))
            else:
                st.fail_count += 1
                res = self._apply(rule.get('on_verify_fail'), rule) if rule.get('on_verify_fail') else []
                self._event(rule, 'verify', '回读 %s = %.0f，校核失败 → 保护动作' % (field, v), res)
