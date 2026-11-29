# -*- coding: utf-8 -*-
"""KPC 智慧农业实验台适配层。

对照 `KPC1123/新建实验台.ivms` 的器件清单写死了三件事：

1. **采集器报文解码** —— KPC 的「智能农业数据采集器」把四路模拟量编码成
   固定长度的 base64 帧（dataTH / dataSTH / dataLight / dataCo2），
   本模块负责还原成标准字段；同时兼容"网关直接发数值 JSON"的情况。
2. **执行器映射** —— 平台只有 1 路真实继电器（LoRa继电器 → 喷灌），
   杀虫灯 / 喷药没有接线，指令要如实标注 `wired=false`，不能假装发得动。
3. **L1 边缘联锁** —— 土壤过湿时拦截灌溉开启（防淹田），规则写在 config.json。
"""
import base64
import binascii
import time

# 采集器原始帧里出现的键（出现任意一个就当 KPC 原始报文）
COLLECTOR_KEYS = ('dataTH', 'dataSTH', 'dataLight', 'dataCo2')

# KPC 帧尾的填充字节，出现即视为"无效值"
INVALID_BYTES = (0xFF,)


def _to_bytes(v):
    """把 KPC 给的 dataXXX 字段还原成 bytes；认不出就返回 None。"""
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    if isinstance(v, list) and all(isinstance(x, int) for x in v):
        return bytes(x & 0xFF for x in v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        # 有的网关会把 base64 里的 +/ 换成 -_，统一按 urlsafe 解
        pad = '=' * (-len(s) % 4)
        try:
            return base64.urlsafe_b64decode(s + pad)
        except (binascii.Error, ValueError):
            return None
    return None


def _u16(b, off):
    if len(b) < off + 2:
        return None
    hi, lo = b[off], b[off + 1]
    if hi == 0xFF and lo == 0xFF:
        return None
    return (hi << 8) | lo


def _pair(frame, scale):
    """5 字节帧 → (值1, 值2)，按 scale 缩放；0xFFFF/0xFF 当无效。"""
    raw = _to_bytes(frame)
    if not raw:
        return None, None
    a, b = _u16(raw, 0), _u16(raw, 2)
    return (None if a is None else a / scale,
            None if b is None else b / scale)


def looks_like_collector(payload):
    return isinstance(payload, dict) and any(k in payload for k in COLLECTOR_KEYS)


def decode_collector(payload):
    """把 KPC 采集器帧解码成标准字段（只返回解出来的，解不出就不放键）。"""
    out = {}
    if 'dataTH' in payload:
        t, h = _pair(payload['dataTH'], 100.0)
        if t is not None:
            out['temp'] = round(t, 2)
        if h is not None:
            out['humidity'] = round(h, 2)
    if 'dataSTH' in payload:
        st, sm = _pair(payload['dataSTH'], 100.0)
        if st is not None:
            out['soil_temp'] = round(st, 2)
        # 实验台没有土壤湿度传感器（dataSTH 第二路恒为 0），
        # 0 会被当成"实测墒情 0%"覆盖水量平衡软测量，所以按缺测处理
        if sm is not None and sm > 0:
            out['soil_moisture'] = round(sm, 2)
    if 'dataLight' in payload:
        light, _ = _pair(payload['dataLight'], 1.0)
        if light is not None:
            out['light'] = round(light, 1)
    if 'dataCo2' in payload:
        co2, _ = _pair(payload['dataCo2'], 1.0)
        if co2 is not None:
            out['co2'] = round(co2, 1)
    if payload.get('panId') or payload.get('address'):
        out['node'] = 'panId=%s addr=%s' % (payload.get('panId'), payload.get('address'))
    return out


# ---------------- 继电器指令 ----------------
def relay_payload(relay, on, duration_s=None, reason='', extra=None):
    """按平台字段拼一条继电器指令。

    KPC 的 LoRa继电器 器件对象里只有 `token`（0/1），所以指令里必须带 token，
    同时保留可读字段，方便 MQTTX 里肉眼核对。
    """
    ts = time.strftime('%Y-%m-%d %H:%M:%S')
    payload = {
        'timestamp': ts,
        'msg_id': 'relay-%d-%d' % (relay.get('id', 0), int(time.time() * 1000)),
        'cmd': (relay.get('cmd_on') if on else relay.get('cmd_off'))
               or ('%s_on' % (relay.get('plan') or 'relay') if on
                   else '%s_off' % (relay.get('plan') or 'relay')),
        'relay': relay.get('id'),
        'relay_name': relay.get('name'),
        'device': relay.get('device'),
        'token': relay.get('token') if on else 0,
        'state': 1 if on else 0,
        'operator': 'hemou-backend',
        'confirmed_by': 'manual',
    }
    if on and duration_s:
        payload['duration_s'] = int(duration_s)
    if reason:
        payload['reason'] = reason
    if extra:
        payload.update(extra)
    return payload


def interlock_block(relay, env, platform_cfg):
    """返回拦截原因字符串；能放行返回 None。"""
    il = (platform_cfg or {}).get('interlock') or {}
    if not il.get('enabled', True):
        return None
    rule = relay.get('interlock')
    soil = env.get('soil_moisture')
    if rule == 'soil_moisture_max' and soil is not None:
        limit = float(il.get('soil_moisture_max', 75))
        if soil > limit:
            return ('L1 联锁拦截：土壤湿度 %.0f%% 已超过 %.0f%% 防淹阈值，'
                    '禁止开启灌溉（需待墒情回落后再执行）' % (soil, limit))
    return None


def night_mode(env, platform_cfg):
    """demo 里的口径：光照 < 1200 lux 视为夜间（杀虫灯才有效）。"""
    il = (platform_cfg or {}).get('interlock') or {}
    limit = float(il.get('night_light_max', 1200))
    light = env.get('light')
    if light is None:
        return None
    return bool(light < limit)
