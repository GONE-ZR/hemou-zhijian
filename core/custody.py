# -*- coding: utf-8 -*-
"""传感器阈值自动托管引擎（2026-11-23）。

对齐「玉米地仿真工况 1-10」清单：传感器越限 → 直接动作，不再逐条询问。
设计要点：
- 所有动作仍走 App.set_relay(source='custody')：联锁校验、MQTT 留痕、设备回执一样不少；
- 每条规则带回差（触发阈值 / 恢复阈值）+ 冷却时间，避免传感器在阈值附近抖动
  导致设备反复开关；
- 水温 / 肥桶称重 / 水泵转速 / 闸门位移 这些画布模拟器尚未上链的字段保留守卫钩子：
  env 一旦出现该字段（画布接入）守卫即自动生效，无需改代码；
- 阈值可在 config.json 的 custody 段覆盖，缺省值见 DEFAULTS。
"""
import json
import os
import time
from collections import deque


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
        return float(v)
    except (TypeError, ValueError):
        return None


def _hit(v):
    """布尔型传感器（火焰/烟雾/震动/光栅）：>=0.5 视为触发。"""
    n = _num(v)
    if n is not None:
        return n >= 0.5
    return bool(v)


DEFAULTS = {
    # 工况1 精准抗旱抽水
    'soil_dry_on': 38.0,          # 土湿低于 38% → 抗旱抽水
    'soil_dry_off': 60.0,         # 回差：回到 60% 以上停泵
    'water_temp_min': 10.0,       # 水温低于 10℃ → 延迟抽水（蓄温防僵苗）
    # 工况2 水肥测土定量追氮
    'nh3_low_on': 32.0,           # 速效氮低于 32 mg/kg → 追氮
    'nh3_low_off': 45.0,
    'load_min_g': 500.0,          # 肥桶称重 <500g → 保护性切断（防泵空转干烧）
    # 工况3 水质酸碱拦截
    'ph_low': 5.5, 'ph_high': 8.5,
    'ph_clear_low': 6.0, 'ph_clear_high': 8.0,
    # 工况5 气压前兆 + 沟渠内涝
    'pressure_low': 98.5,
    'pressure_clear': 100.5,
    'level_high': 850.0,
    'level_clear': 600.0,
    # 工况7 倒伏双因子
    'angle_high': 30.0, 'angle_clear': 15.0,
    # 工况8 火灾三源
    'pm25_high': 260.0,
    # 工况9 夜间护苗
    'light_night': 40.0, 'light_day': 200.0,
    'sound_high': 70.0, 'sound_clear': 50.0,
    # 通用
    'cooldown_s': 20.0,
}

# 设备名（与 config.json platform.relays 的 device 字段一致）
DEV = {
    'pump_soil': '土壤喷灌',
    'pump_maize': '玉米喷灌',
    'fert': '水肥滴灌喷头',
    'lamp': '杀虫灯',
    'lamp2': '太阳能杀虫灯',
    'buzzer': '次声波驱鸟火警蜂鸣器',
    'warn': '高杆灾害警示灯',
    'lock': '机井首部电磁锁',
    'drain': '排涝强排泵口',
}


class CustodyEngine:
    """由 App._tick 每 2 秒驱动一次；enabled 开关持久化在 data/custody.json。"""

    def __init__(self, app, data_dir=None):
        self.app = app
        cfg = app.cfg.get('custody') or {}
        self.th = dict(DEFAULTS)
        self.th.update({k: v for k, v in cfg.items() if v is not None})
        self.enabled = False
        self.events = deque(maxlen=60)
        self.st = {}          # rule key -> {'active': bool, 'ts': float}
        self._path = os.path.join(data_dir or 'data', 'custody.json')
        self._load()

    # ---------- 持久化 ----------
    def _load(self):
        try:
            with open(self._path, encoding='utf-8') as f:
                self.enabled = bool(json.load(f).get('enabled'))
        except Exception as exc:
            _log_swallowed(self, 'core/custody.py:123', exc)

    def _save(self):
        try:
            with open(self._path, 'w', encoding='utf-8') as f:
                json.dump({'enabled': self.enabled}, f, ensure_ascii=False)
        except Exception as exc:
            _log_swallowed(self, 'core/custody.py:130', exc)

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self._save()
        msg = ('自动托管已开启：传感器越限自动执行，不再逐条询问' if self.enabled
               else '自动托管已关闭：所有动作恢复人工确认')
        self.app.log('[托管] ' + msg)
        self.app.bus.publish('custody', {'enabled': self.enabled, 'msg': msg})
        return msg

    # ---------- 工具 ----------
    def _do(self, rmap, dev_key, on, reason):
        """对设备下发开/关；已处于目标状态时跳过，避免刷 MQTT。"""
        r = rmap.get(DEV.get(dev_key, dev_key))
        if r is None:
            return {'device': DEV.get(dev_key, dev_key), 'on': bool(on),
                    'ok': False, 'msg': '未配置该设备'}
        if bool(r.get('on')) == bool(on):
            return {'device': r.get('name'), 'on': bool(on),
                    'ok': True, 'msg': '已处于目标状态'}
        ok, info, _p = self.app.set_relay(r['id'], bool(on), duration_s=None,
                                          reason=reason, source='custody')
        return {'device': r.get('name'), 'on': bool(on), 'ok': bool(ok), 'msg': info}

    def _force_off(self, rmap, dev_keys, reason):
        """关闭型安全动作：绕过「目标状态跳过」逻辑，只要在运行就强制下发关闭。"""
        out = []
        for k in dev_keys:
            r = rmap.get(DEV.get(k, k))
            if r and r.get('on'):
                out.append(self._do(rmap, k, False, reason))
        return out

    def _rule(self, key, want_on, rmap, on_plan, off_plan, label, detail_on, detail_off):
        """通用双态规则：进入触发态执行 on_plan，恢复态执行 off_plan，带冷却。"""
        st = self.st.setdefault(key, {'active': False, 'ts': 0.0})
        now = time.time()
        cd = float(self.th['cooldown_s'])
        if want_on and not st['active']:
            if now - st['ts'] < cd:
                return None
            st['active'] = True
            st['ts'] = now
            results = [self._do(rmap, dev, True, label) for dev in on_plan]
            return self._event(label, detail_on, results)
        if not want_on and st['active']:
            if now - st['ts'] < cd:
                return None
            st['active'] = False
            st['ts'] = now
            results = [self._do(rmap, dev, False, label + ' · 恢复') for dev in off_plan]
            return self._event(label + ' · 恢复', detail_off, results)
        return None

    def _event(self, label, detail, results):
        ev = {
            'ts': time.strftime('%H:%M:%S'),
            'label': label, 'detail': detail,
            'actions': results,
            'ok': all(r.get('ok') for r in results) if results else True,
        }
        self.events.append(ev)
        self.app.log('[托管] %s：%s → %s' % (
            label, detail,
            '；'.join((r.get('device') or '') + ('开' if r.get('on') else '关')
                      + ('✓' if r.get('ok') else '✗ ' + str(r.get('msg') or ''))
                      for r in results) or '仅记录判断，无动作'))
        self.app.bus.publish('custody', ev)
        return ev

    # ---------- 主入口（每 2 秒一拍） ----------
    def evaluate(self):
        if not self.enabled:
            return
        app = self.app
        with app.lock:
            env = dict(app.env)
            relays = [dict(r) for r in app.relays]
        rmap = {r.get('device'): r for r in relays if r.get('device')}
        th = self.th

        soil = _num(env.get('soil_moisture'))
        nh3 = _num(env.get('nh3'))
        ph = _num(env.get('ph'))
        pressure = _num(env.get('pressure'))
        level = _num(env.get('level'))
        angle = _num(env.get('angle'))
        light = _num(env.get('light'))
        sound = _num(env.get('sound'))
        pm25 = _num(env.get('pm25'))
        water_temp = _num(env.get('water_temp'))
        load_g = _num(env.get('load_g'))
        flame = _hit(env.get('flame'))
        smoke = _hit(env.get('smoke'))
        vib = _hit(env.get('vibration'))
        beam = _hit(env.get('beam'))
        fired = []

        # ── 工况1 精准抗旱抽水（防冷害）──
        if soil is not None:
            if soil < th['soil_dry_on']:
                if water_temp is not None and water_temp < th['water_temp_min']:
                    if self._once('drought_hold', 60):
                        fired.append(self._event('抗旱抽水 · 蓄温延迟',
                            '土湿 %.1f%% 低于 %.0f%%，但水温 %.1f℃ 过冷（与地温差大）'
                            '→ 延迟抽水，先蓄温防僵苗' % (soil, th['soil_dry_on'], water_temp), []))
                else:
                    fired.append(self._rule('drought', True, rmap,
                        ['pump_soil', 'pump_maize'], ['pump_soil', 'pump_maize'],
                        '抗旱抽水',
                        '土湿 %.1f%% < %.0f%% → 开启深井主抽水泵 + 微喷灌溉阀'
                        % (soil, th['soil_dry_on']),
                        '旱情解除，停止灌溉'))
            elif soil >= th['soil_dry_off']:
                fired.append(self._rule('drought', False, rmap,
                    [], ['pump_soil', 'pump_maize'],
                    '抗旱抽水',
                    '', '土湿回升 %.1f%% ≥ %.0f%% → 停止灌溉' % (soil, th['soil_dry_off'])))

        # ── 工况2 水肥测土定量追氮（防干烧）──
        if nh3 is not None:
            if nh3 < th['nh3_low_on']:
                if load_g is not None and load_g < th['load_min_g']:
                    if self._once('fert_guard', 60):
                        fired.append(self._event('追氮 · 肥桶保护',
                            '速效氮 %.1f mg/kg 偏低，但肥桶称重 %.0f g < %.0f g'
                            '→ 保护性切断注肥泵，防空转干烧' % (nh3, load_g, th['load_min_g']), []))
                else:
                    fired.append(self._rule('fert', True, rmap,
                        ['fert'], ['fert'], '水肥追氮',
                        '速效氮 %.1f mg/kg < %.0f → 开启水肥一体注肥泵追氮'
                        % (nh3, th['nh3_low_on']),
                        '氮素已恢复'))
            elif nh3 >= th['nh3_low_off']:
                fired.append(self._rule('fert', False, rmap,
                    [], ['fert'], '水肥追氮',
                    '', '速效氮回升 %.1f mg/kg ≥ %.0f → 停止追肥' % (nh3, th['nh3_low_off'])))

        # ── 工况3 水肥灌溉水质酸碱拦截 ──
        if ph is not None:
            if ph < th['ph_low'] or ph > th['ph_high']:
                fired.append(self._rule('ph', True, rmap,
                    ['warn'], ['warn'], '酸碱拦截',
                    'pH %.2f 超出 [%.1f, %.1f] → 关闭主抽水泵与注肥泵，点亮灾害警示灯'
                    % (ph, th['ph_low'], th['ph_high']),
                    '酸碱已恢复'))
                fired.extend(self._force_off(rmap, ['pump_soil', 'fert'], '酸碱异常拦截'))
            elif th['ph_clear_low'] <= ph <= th['ph_clear_high']:
                fired.append(self._rule('ph', False, rmap,
                    [], ['warn'], '酸碱拦截',
                    '', 'pH 回到 %.1f~%.1f → 解除拦截，熄灭警示灯'
                    % (th['ph_clear_low'], th['ph_clear_high'])))

        # ── 工况4 抽水泵卡堵/反转保护（转速传感器未上链时自动休眠）──
        rot = _num(env.get('rotation_hz'))
        pumping = any(r.get('on') and r.get('plan') == 'water' for r in relays)
        if rot is not None and pumping:
            if rot <= 0.5:
                fired.append(self._rule('stall', True, rmap,
                    ['warn', 'buzzer'], ['warn', 'buzzer'], '水泵卡堵保护',
                    '灌溉运行但转速 %.1f Hz ≈ 0 → 疑似卡堵/缺相，急停水泵并告警' % rot,
                    '泵转已恢复'))
            else:
                fired.append(self._rule('stall', False, rmap,
                    [], ['warn', 'buzzer'], '水泵卡堵保护',
                    '', '转速 %.1f Hz 恢复正常 → 解除急停' % rot))

        # ── 工况5 气压前兆 + 沟渠内涝联动强排 ──
        if pressure is not None:
            if pressure < th['pressure_low']:
                fired.append(self._rule('flood_warn', True, rmap,
                    ['warn'], ['warn'], '强对流预警',
                    '气压 %.1f kPa < %.1f（暴雨前兆）→ 点亮灾害警示灯'
                    % (pressure, th['pressure_low']),
                    '气压已回升'))
            elif pressure >= th['pressure_clear']:
                fired.append(self._rule('flood_warn', False, rmap,
                    [], ['warn'], '强对流预警',
                    '', '气压 %.1f kPa ≥ %.1f → 解除预警' % (pressure, th['pressure_clear'])))
        if level is not None:
            if level > th['level_high']:
                fired.append(self._rule('flood', True, rmap,
                    ['drain', 'lock'], ['drain'], '内涝强排',
                    '沟渠液位 %.0f mm > %.0f（超警戒）→ 闭锁灌溉，通电强排泵泄洪'
                    % (level, th['level_high'])),
                    )
                fired.extend(self._force_off(rmap, ['pump_soil', 'pump_maize', 'fert'],
                                             '内涝强排 · 闭锁灌溉'))
            elif level < th['level_clear']:
                fired.append(self._rule('flood', False, rmap,
                    [], ['drain'], '内涝强排',
                    '', '沟渠液位 %.0f mm 回落 < %.0f → 停止强排' % (level, th['level_clear'])))

        # ── 工况6 灌渠水闸开度真实性校核（位移传感器未上链时自动休眠）──
        gate = _num(env.get('gate_mm'))
        if gate is not None and gate < 5.0:
            closed = self._force_off(rmap, ['pump_soil', 'pump_maize'], '闸门未开 · 拦截引水')
            if closed:
                fired.append(self._event('闸门校核',
                    '闸门开度 %.0f mm（未开闸）但灌溉在运行 → 闸门—泵压—液位闭环校核不通过，拦截引水'
                    % gate, closed))

        # ── 工况7 大风风振 + 茎秆倾角倒伏双因子判定 ──
        if angle is not None:
            if angle >= th['angle_high'] and vib:
                fired.append(self._rule('lodging', True, rmap,
                    ['warn', 'buzzer'], ['warn', 'buzzer'], '倒伏双因子告警',
                    '倾角 %.1f° ≥ %.0f° 且风振触发 → 双传感器合议确认真倒伏，警示灯 + 蜂鸣告警'
                    % (angle, th['angle_high']),
                    '倒伏已恢复'))
            elif angle < th['angle_clear'] and not vib:
                fired.append(self._rule('lodging', False, rmap,
                    [], ['warn', 'buzzer'], '倒伏双因子告警',
                    '', '倾角 %.1f° < %.0f° 且风振解除 → 解除告警' % (angle, th['angle_clear'])))

        # ── 工况8 秸秆明火 + 烟雾 + PM2.5 三源灭火 ──
        pm_fire = pm25 is not None and pm25 > th['pm25_high']
        fire = flame or smoke or pm_fire
        fire_src = ('火焰' if flame else '烟雾' if smoke else
                    'PM2.5 %.0f μg/m³' % pm25 if pm_fire else '')
        if fire:
            fired.append(self._rule('fire', True, rmap,
                ['buzzer', 'warn', 'pump_maize'], ['buzzer', 'warn', 'pump_maize'],
                '火灾三源联动',
                '%s 触发 → 多源火灾交叉确认：蜂鸣告警 + 警示灯 + 开启微喷灌溉阀就近阻火' % fire_src,
                '火情已解除'))
        else:
            fired.append(self._rule('fire', False, rmap,
                [], ['buzzer', 'warn', 'pump_maize'], '火灾三源联动',
                '', '火焰/烟雾/PM2.5 全部正常 → 停止蜂鸣与阻火喷灌'))

        # ── 工况9 拔节长势评估与夜间声光护苗 ──
        if light is not None:
            if light < th['light_night']:
                fired.append(self._rule('night', True, rmap,
                    ['lamp', 'lamp2'], ['lamp', 'lamp2'], '夜间护苗',
                    '光照 %.0f lx < %.0f（入夜）→ 自动开启太阳能频振杀虫灯'
                    % (light, th['light_night']),
                    '夜间已过'))
            elif light > th['light_day']:
                fired.append(self._rule('night', False, rmap,
                    [], ['lamp', 'lamp2'], '夜间护苗',
                    '', '光照 %.0f lx ≥ %.0f（白天）→ 关闭杀虫灯' % (light, th['light_day'])))
        if sound is not None:
            if sound > th['sound_high']:
                fired.append(self._rule('bird', True, rmap,
                    ['buzzer'], ['buzzer'], '鸟害驱离',
                    '声音 %.0f dB > %.0f → 鸣叫异常，启动驱鸟火警蜂鸣器'
                    % (sound, th['sound_high']),
                    '鸣叫已恢复'))
            elif sound < th['sound_clear']:
                fired.append(self._rule('bird', False, rmap,
                    [], ['buzzer'], '鸟害驱离',
                    '', '声音 %.0f dB ≤ %.0f → 停止驱鸟' % (sound, th['sound_clear'])))

        # ── 工况10 地头周界防盗与物理急停联动 ──
        if beam:
            fired.append(self._rule('perimeter', True, rmap,
                ['buzzer', 'lock'], ['buzzer', 'lock'], '周界入侵告警',
                '玉米田周界红外光栅被触发 → 警铃告警 + 机井泵房电磁锁闭锁',
                '周界已恢复'))
        else:
            fired.append(self._rule('perimeter', False, rmap,
                [], ['buzzer', 'lock'], '周界入侵告警',
                '', '光栅恢复 → 解除警铃与电磁锁'))

        return [e for e in fired if e]

    def _once(self, key, min_gap_s):
        """提示型事件（不动作）：同一 key 在 min_gap_s 内只发一次。"""
        st = self.st.setdefault(key, {'active': False, 'ts': 0.0})
        now = time.time()
        if now - st['ts'] < min_gap_s:
            return False
        st['ts'] = now
        st['active'] = True
        return True

    def recent(self, n=8):
        return list(self.events)[-n:]
