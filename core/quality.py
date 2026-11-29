# -*- coding: utf-8 -*-
"""数据质量校验：缺项、超物理范围、跳变（变化率异常）。

按 KPC 实验台的实际量程校准：
- 空气温度 / 土壤温度：模拟器 0~100℃，农业场景留到 -10~60℃；
- 空气湿度 / 土壤湿度：0~100%；
- 光照度：模拟器标称 0~10000，实测会报 32000（晴天室外量级），上限放宽到 0~120000；
- CO2：0~5000 ppm。
"""
import math

# 物理合理范围
RANGES = {
    'temp': (-10.0, 60.0),
    'humidity': (0.0, 100.0),
    'soil_temp': (-10.0, 60.0),
    'soil_moisture': (0.0, 100.0),
    # 光照：实验台光照模拟器标称 0~10000，但实测报文会发 32000（晴天室外量级），
    # 真太阳直射可到 10 万 lux，所以上限放到 12 万，别把真实数据当成坏点丢掉。
    'light': (0.0, 120000.0),
    'co2': (0.0, 5000.0),
    'rain': (0.0, 500.0),
    'rain_forecast': (0.0, 500.0),
    # 2026-11-21：画布另外 5 路模拟器（PH/氨氮/大气压/火焰/红外热感）上链放行
    'ph': (0.0, 14.0),
    'nh3': (0.0, 1000.0),
    'pressure': (0.0, 200.0),
    'flame': (0.0, 1.0),
    'infrared': (0.0, 1.0),
    # 2026-11-23：补 7 路感知器件（PM2.5/烟雾/倒伏角度/震动/液位/声音/红外光栅）
    # 网关 18 路注册表里有、翻译桥 FIELD_MAP 也已放行，但此前本白名单没收 → 数据在入口被丢
    'pm25': (0.0, 1000.0),
    'smoke': (0.0, 1.0),
    'angle': (0.0, 90.0),
    'vibration': (0.0, 1.0),
    'level': (0.0, 5000.0),
    'sound': (0.0, 140.0),
    'beam': (0.0, 1.0),
    'water_temp': (-5.0, 60.0),
    'height': (0.0, 3000.0),
    'gate_pos': (-50.0, 2000.0),
    'fert_weight': (0.0, 50000.0),
    'pump_rpm': (0.0, 6000.0),
    'estop': (0.0, 1.0),
}

# 相邻两次采样允许的最大变化率（单位：值/秒）
# 2026-11-18：仿真平台的模拟器改值是瞬时大步长（一次编辑 ±20 很正常），
# 原阈值（temp 1.5/hum 8/soil 0.6/6）会把演示改动当坏点拦掉、且旧值永远卡住
# （每帧都拿"上次好值"和"新值"比，步长永远超限）。放宽到能容纳一次手动编辑；
# 物理范围校验 RANGES 仍然兜底，真实传感器的毛刺由范围+跳变双保险继续拦。
MAX_RATE = {
    'temp': 30.0,
    'humidity': 40.0,
    'soil_temp': 20.0,
    'soil_moisture': 40.0,
    'light': 60000.0,
    'co2': 2500.0,
    'rain': 250.0,
    'rain_forecast': 250.0,
    # 开关量翻 0/1 是正常动作，放开跳变限；PH/氨氮/气压按手动编辑步长放宽
    'ph': 8.0,
    'nh3': 300.0,
    'pressure': 60.0,
    'flame': 2.0,
    'infrared': 2.0,
    # 2026-11-23：7 路新增字段；开关量同样放开，模拟量按手动编辑步长放宽
    'pm25': 500.0,
    'smoke': 2.0,
    'angle': 45.0,
    'vibration': 2.0,
    'level': 2000.0,
    'sound': 100.0,
    'beam': 2.0,
    'water_temp': 30.0,
    'height': 500.0,
    'gate_pos': 500.0,
    'fert_weight': 20000.0,
    'pump_rpm': 3000.0,
    'estop': 2.0,
}

# 关键字段：缺失时不允许自动下发。
# 注意：KPC 实验台没有土壤湿度模拟器（dataSTH 的第二路恒为 0），
# 所以墒情不进关键字段，缺了只影响农事建议，不影响虫害决策下发。
KEY_FIELDS = ('temp', 'humidity')

# 所有参与校验的字段（顺序决定界面展示顺序）
# 2026-11-21：补 5 路画布模拟器字段（PH/氨氮/大气压/火焰/红外热感）
# 2026-11-23：补 7 路感知器件（PM2.5/烟雾/倒伏角度/震动/液位/声音/红外光栅）
FIELDS = ('temp', 'humidity', 'soil_temp', 'soil_moisture', 'light', 'co2', 'rain', 'rain_forecast',
          'ph', 'nh3', 'pressure', 'flame', 'infrared',
          'pm25', 'smoke', 'angle', 'vibration', 'level', 'sound', 'beam',
          # 2026-11-24：v4.0 画布新增 6 路（水温/株高/闸门/拉力/转速/急停）
          'water_temp', 'height', 'gate_pos', 'fert_weight', 'pump_rpm', 'estop')


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def validate(payload, prev=None, prev_ts=None):
    """返回 (cleaned, valid, reason)。payload 已做键名归一化。"""
    cleaned = {}
    problems = []
    for k in FIELDS:
        lo, hi = RANGES[k]
        v = _num(payload.get(k))
        if v is None:
            cleaned[k] = None
            continue
        if not (lo <= v <= hi):
            cleaned[k] = None
            problems.append('%s=%.2f 超出合理范围[%g,%g]' % (k, v, lo, hi))
            continue
        cleaned[k] = round(v, 2)

    # 跳变检查（同一字段相邻两帧变化过快 → 判为坏点）
    if prev and prev_ts and prev.get('ts'):
        try:
            import datetime
            t0 = datetime.datetime.fromisoformat(prev_ts)
            t1 = datetime.datetime.fromisoformat(payload.get('ts') or '')
            dt = max(1.0, (t1 - t0).total_seconds())
        except Exception:
            dt = 1.0
        for k, rate in MAX_RATE.items():
            a, b = _num(prev.get(k)), cleaned.get(k)
            if a is None or b is None:
                continue
            if abs(b - a) / dt > rate:
                cleaned[k] = None
                problems.append('%s 跳变 %.2f→%.2f (%.0fs)' % (k, a, b, dt))

    # 关键字段缺失
    missing = [k for k in KEY_FIELDS if cleaned.get(k) is None]
    if missing:
        problems.append('关键字段缺失/无效: ' + ','.join(missing))

    valid = not problems
    return cleaned, valid, ('；'.join(problems) if problems else '')


def merge_prev(cleaned, prev):
    """把这一帧并到上一帧上：没带（或越界被判无效）的字段沿用上次值。

    仿真平台是"一个模拟器一条报文"（温度模拟器只发 dataTH、光照只发 dataLight），
    如果每帧都整条替换，界面就会出现"温度有、土温和 CO2 是 --"的锯齿状空洞。
    返回 (merged, carried, missing)：carried=沿用上次值，missing=两帧都没有。
    """
    merged, carried, missing = {}, [], []
    for k in FIELDS:
        v = cleaned.get(k)
        if v is not None:
            merged[k] = v
            continue
        pv = (prev or {}).get(k)
        if pv is not None:
            merged[k] = pv
            carried.append(k)
        else:
            merged[k] = None
            missing.append(k)
    return merged, carried, missing


class SettleGate:
    """跳变闸门的"重复确认"补偿。

    真毛刺是单帧的；人手改模拟器是持续的（改完就一直报那个值）。
    同一个值连续出现 need 帧，就认定是真实改值、放行；
    量程（RANGES）之外的照样拦，物理上不可能的数不会被放进来。
    """

    def __init__(self, need=2):
        self.need = max(2, int(need))
        self._hold = {}

    def apply(self, cleaned, raw, prev):
        """就地补回被跳变拦下的字段，返回被放行的字段名列表。"""
        passed = []
        for key, _rate in MAX_RATE.items():
            v = _num((raw or {}).get(key))
            if v is None or cleaned.get(key) is not None:
                self._hold.pop(key, None)
                continue
            lo, hi = RANGES[key]
            if not (lo <= v <= hi):          # 真超量程，不补偿
                self._hold.pop(key, None)
                continue
            if _num((prev or {}).get(key)) is None:
                self._hold.pop(key, None)
                continue
            held = self._hold.get(key)
            if held and abs(held[0] - v) < 1e-6:
                self._hold[key] = (v, held[1] + 1)
            else:
                self._hold[key] = (v, 1)
            if self._hold[key][1] >= self.need:
                cleaned[key] = round(v, 2)
                passed.append(key)
                self._hold.pop(key, None)
        return passed


# ---------- 键名归一化（兼容仿真平台与 MQTTX 手发的各种写法） ----------
ALIASES = {
    'temp': ('temp', 'temperature', 'tmp', 'T', 'wendu', '温度', '空气温度', '气温'),
    'humidity': ('humidity', 'hum', 'humid', 'rh', 'shidu', '湿度', '空气湿度'),
    'soil_temp': ('soil_temp', 'soil_temperature', 'soilT', 'tsoil', 'stemp',
                  '土壤温度', '土温'),
    'soil_moisture': ('soil_moisture', 'soil', 'soil_humidity', 'soil_humid', 'soil_moist',
                      'sm', 'shidu_soil', '土壤湿度', '墒情', '土壤水分', '土湿'),
    'light': ('light', 'lux', 'illumination', 'illuminance', 'lumen', '光照', '光照度', '流明'),
    'co2': ('co2', 'co₂', '二氧化碳', 'co2_ppm'),
    'rain': ('rain', 'rainfall', 'rain_fall', 'precip', '降水', '降雨', '雨量'),
    'rain_forecast': ('rain_forecast', 'forecast_rain', 'rain_next_48h', 'rain24h_forecast',
                      '预报降雨', '未来降雨'),
    # 2026-11-21：5 路画布模拟器字段别名（含画布中文键名兜底）
    'ph': ('ph', 'ph_value', 'ph值', '酸碱度'),
    'nh3': ('nh3', 'nh3_n', 'nh4', '氨氮'),
    'pressure': ('pressure', 'air_pressure', 'barometric', '气压', '大气压力'),
    'flame': ('flame', 'fire', '火焰', '火焰告警'),
    'infrared': ('infrared', 'ir', 'body_infrared', '红外', '红外热感', '红外触发'),
    # 2026-11-23：7 路新增感知字段别名（与网关 devices_config.json 的 metric_key 对齐）
    'pm25': ('pm25', 'pm2.5', 'pm2_5', '颗粒物'),
    'smoke': ('smoke', 'smoke_alarm', '烟雾', '烟感', '烟雾告警'),
    'angle': ('angle', 'lodging_angle', 'tilt', '倒伏角度', '倒伏', '倾角'),
    'vibration': ('vibration', 'shake', 'vibrate', '震动', '振动'),
    'level': ('level', 'liquid_level', 'water_level', '液位', '水位', '液位高度'),
    'sound': ('sound', 'noise', '声音', '噪声', '声级'),
    'beam': ('beam', 'infrared_beam', 'light_barrier', '红外光栅', '对射光栅', '红外对射'),
    'water_temp': ('water_temp', 'water_temperature', '水温', '灌溉水温'),
    'height': ('height', 'plant_height', '株高', '玉米株高'),
    'gate_pos': ('gate_pos', 'gate_position', 'gate_opening', '闸门开度', '闸门'),
    'fert_weight': ('fert_weight', 'fertilizer_weight', '拉力', '肥桶余量', '称重'),
    'pump_rpm': ('pump_rpm', 'rpm', '转速', '泵转速'),
    'estop': ('estop', 'emergency_stop', '急停', '紧急停泵'),
    'count': ('count', 'pest_count', 'pests', 'num', 'number', '虫量', '害虫数量'),
    'count_low': ('count_low', 'low', 'min', '虫量下界'),
    'count_high': ('count_high', 'high', 'max', '虫量上界'),
    'area_pct': ('area_pct', 'area_ratio', 'mask_ratio', '面积占比', '病斑面积占比'),
    'ts': ('ts', 'timestamp', 'time', 'datetime', 'created_at', '时间', '时间戳'),
}

_LOWER = {}
for std, names in ALIASES.items():
    for n in names:
        _LOWER[n.lower()] = std


def normalize(payload):
    """把任意键名的字典压成标准字段；同时展开 data/payload/sensor 之类嵌套层。"""
    flat = {}

    def walk(d, depth=0):
        if not isinstance(d, dict) or depth > 3:
            return
        for k, v in d.items():
            if isinstance(v, dict):
                walk(v, depth + 1)
                continue
            std = _LOWER.get(str(k).strip().lower())
            if std and std not in flat and not isinstance(v, (dict, list)):
                flat[std] = v

    walk(payload)
    return flat
