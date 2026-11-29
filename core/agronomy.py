# -*- coding: utf-8 -*-
"""模块二：水肥农事提醒（独立附属，只推送、不控制设备）。

按 KPC 实验台的实际情况做了两处适配：

1. **墒情来源分级**：实验台只有土壤温度模拟器、没有土壤湿度传感器
   （dataSTH 第二路恒 0），所以当真实墒情缺失时，用「空气温度 + 光照 + 土壤温度」
   驱动的水量平衡模型给出**估算墒情**，并在文字里明确标注"估算"，
   绝不把估算值冒充实测值。
2. **建议可执行**：灌溉量除了给 mm，还按喷灌流量换算成"喷灌多少分钟"，
   现场可以直接照着开阀（开阀由人工确认，模块二自己不驱动设备）。
"""
from . import decision  # noqa: F401  (保持同包结构，便于后续扩展)


def _ranges(ctx):
    r = ctx.get('ranges') or [60, 80]
    return float(r[0]), float(r[1])


def et_mm_per_day(env, cfg):
    """简化蒸散估算：温度越高、光照越强，蒸散越大（缺测时按晴天基准）。"""
    temp = env.get('temp')
    light = env.get('light')
    base = float(cfg['et_mm_per_day'])
    t_ref = float(cfg.get('et_temp_ref', 20))
    t_gain = float(cfg.get('et_temp_gain', 0.03))
    half = max(1.0, float(cfg.get('et_light_half', 20000)))

    f_t = 1.0 if temp is None else max(0.55, min(1.9, 1.0 + t_gain * (float(temp) - t_ref)))
    f_l = 0.85 if light is None else max(0.35, min(1.35, 0.7 + 0.6 * float(light) / half))
    return round(max(1.0, min(14.0, base * f_t * f_l)), 2)


def predict_soil_48h(soil, rain_forecast, cfg, et=None):
    """水量平衡：48h 后墒情 = 当前 + 降雨 − 蒸散 − 渗漏（折算成百分比）。"""
    cap = max(1.0, cfg['field_capacity_mm'])
    et2 = (et if et is not None else cfg['et_mm_per_day']) * 2
    leak = cfg['leakage_mm_per_day'] * 2
    delta = ((rain_forecast or 0.0) - et2 - leak) / cap * 100.0
    return max(0.0, min(100.0, float(soil) + delta))


def suggest_irrigation(soil, rain_forecast, ctx, cfg, et=None):
    """建议灌溉量（mm），按水量平衡反推补到目标区间中值。"""
    lo, hi = _ranges(ctx)
    target = (lo + hi) / 2.0
    cap = max(1.0, cfg['field_capacity_mm'])
    et2 = (et if et is not None else cfg['et_mm_per_day']) * 2
    leak = cfg['leakage_mm_per_day'] * 2
    need_pct = target - float(soil)
    if need_pct <= 0:
        return 0.0
    mm = need_pct / 100.0 * cap + et2 + leak - (rain_forecast or 0.0)
    return round(max(0.0, mm), 1)


def mm_to_minutes(mm, flow_mm_per_h):
    if not flow_mm_per_h or mm <= 0:
        return 0
    return int(round(mm / float(flow_mm_per_h) * 60.0))


def build_advice(env, ctx, cfg, platform=None):
    """返回 [{kind, level, text, payload}]，只读环境数据，不调用模块一的输出。"""
    soil = env.get('soil_moisture')
    soil_src = env.get('soil_source') or ('measured' if soil is not None else 'missing')
    rain_recent = env.get('rain') or 0.0
    rain_fc = env.get('rain_forecast') or 0.0
    stage = ctx.get('stage', '抽雄期')
    crop = ctx.get('crop', '玉米')
    lo, hi = _ranges(ctx)
    et = et_mm_per_day(env, cfg)

    flow = None
    for r in (platform or {}).get('relays', []):
        if r.get('plan') == 'water' and r.get('wired', True):
            flow = r.get('flow_mm_per_h')
            break

    src_word = {'measured': '实测', 'estimated': '估算'}.get(soil_src, '缺测')
    out = []

    if soil is None:
        out.append({'kind': 'irrigation', 'level': 'muted',
                    'text': '土壤湿度数据缺失，暂不生成浇水建议，请检查传感器。',
                    'payload': {'reason': 'no_soil_data'}})
    else:
        p48 = predict_soil_48h(soil, rain_fc, cfg, et)
        mm = suggest_irrigation(soil, rain_fc, ctx, cfg, et)
        if float(soil) < lo and rain_fc < cfg['irrigation_trigger_rain_mm']:
            tail = ''
            minutes = mm_to_minutes(mm, flow)
            if minutes:
                tail = '，按喷灌 %.1f mm/h 约需开阀 %d 分钟' % (flow, minutes)
            out.append({'kind': 'irrigation', 'level': 'warn',
                        'text': '当前墒情 %.0f%%（%s，%s下限 %d%%），未来 48 小时降雨 %.1f mm 偏少，'
                                '建议灌溉约 %.1f mm%s；预计 48 小时后墒情 %.0f%%。'
                                % (soil, src_word, stage, lo, rain_fc, mm, tail, p48),
                        'payload': {'soil': soil, 'soil_source': soil_src, 'stage': stage,
                                    'mm': mm, 'minutes': mm_to_minutes(mm, flow),
                                    'soil_48h': round(p48, 1), 'et': et}})
        elif float(soil) >= lo and rain_recent >= 20:
            out.append({'kind': 'irrigation', 'level': 'ok',
                        'text': '墒情 %.0f%%（%s）充足，过去 24 小时降雨 %.1f mm，暂缓浇水，避免涝害。'
                                % (soil, src_word, rain_recent),
                        'payload': {'soil': soil, 'soil_source': soil_src, 'rain_recent': rain_recent}})
        elif float(soil) < lo:
            out.append({'kind': 'irrigation', 'level': 'muted',
                        'text': '墒情 %.0f%%（%s）偏低，但未来 48 小时预报降雨 %.1f mm，'
                                '暂不浇水，等雨后复测。' % (soil, src_word, rain_fc),
                        'payload': {'soil': soil, 'soil_source': soil_src, 'rain_forecast': rain_fc}})
        else:
            out.append({'kind': 'irrigation', 'level': 'ok',
                        'text': '墒情 %.0f%%（%s）处于%s适宜区间 %d~%d%%，无需灌溉；'
                                '当前蒸散约 %.1f mm/天。'
                                % (soil, src_word, stage, lo, hi, et),
                        'payload': {'soil': soil, 'soil_source': soil_src, 'stage': stage,
                                    'et': et, 'soil_48h': round(p48, 1)}})

    windows = ctx.get('fert_stages') or []
    if stage in windows:
        if rain_recent >= cfg['fertilizer_hold_rain_mm']:
            out.append({'kind': 'fertilizer', 'level': 'muted',
                        'text': '%s %s 属于施肥窗口，但过去 24 小时降雨 %.1f mm，'
                                '暂缓施肥，防止肥料被冲刷流失。' % (crop, stage, rain_recent),
                        'payload': {'stage': stage, 'rain_recent': rain_recent}})
        elif rain_fc >= cfg['fertilizer_hold_rain_mm']:
            out.append({'kind': 'fertilizer', 'level': 'muted',
                        'text': '%s %s 属于施肥窗口，未来 48 小时预报降雨 %.1f mm，'
                                '建议雨前 2~3 天少量多次施肥。' % (crop, stage, rain_fc),
                        'payload': {'stage': stage, 'rain_forecast': rain_fc}})
        else:
            out.append({'kind': 'fertilizer', 'level': 'ok',
                        'text': '%s %s 处于施肥窗口且近期无大雨（24h 降雨 %.1f mm），适合施肥。'
                                % (crop, stage, rain_recent),
                        'payload': {'stage': stage, 'rain_recent': rain_recent}})
    else:
        out.append({'kind': 'fertilizer', 'level': 'ok',
                    'text': '当前「%s」不在%s推荐施肥窗口（%s），暂不施肥。'
                            % (stage, crop, '/'.join(windows) or '—'),
                    'payload': {'stage': stage}})

    night_max = cfg.get('night_light_max')
    light = env.get('light')
    if night_max is not None and light is not None:
        out.append({'kind': 'light', 'level': 'ok' if light < night_max else 'muted',
                    'text': ('当前光照 %.0f，属夜间时段（<%.0f）：杀虫灯可正常诱杀，避免此时喷药。'
                             % (light, night_max)) if light < night_max else
                            ('当前光照 %.0f，日间时段：优先巡检、记录虫量，物理诱杀留到夜间进行。'
                             % light),
                    'payload': {'light': light, 'night': light < night_max}})

    return out
