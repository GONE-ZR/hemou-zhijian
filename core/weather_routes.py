# -*- coding: utf-8 -*-
"""天气接口 + DeepSeek 农事建议。

接口：
    GET  /api/weather              当前城市的天气预报（缓存过期会后台刷新）
    GET  /api/weather/cities       可选城市列表
    POST /api/weather/location     切换城市 {"city":"洛阳"} 或 {"city":"某某","code":"101181901"}
    POST /api/weather/refresh      强制刷新
    POST /api/weather/advice       把天气 + 田间数据交给 DeepSeek，输出结构化农事建议

设计原则：
    - 天气数据缺失/过期时如实说明，绝不让大模型编造；
    - 打药/灌溉的硬红线由后端先算一遍（redlines），大模型的结论只作参考；
    - 每次建议都写进 AI 留痕（kind='weather'），可回查。
"""
import json
import re
import time

from flask import Blueprint, jsonify, request

from core.llm import LLMClient

weather_bp = Blueprint('weather', __name__)
_ctx = {'state': None}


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


def init(app_state):
    _ctx['state'] = app_state


def _s():
    return _ctx['state']


def _ai_log(kind, title, prompt, ok, resp, meta=None):
    s = _s()
    s.store.add_ai_log({
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'kind': kind, 'title': title,
        'prompt': prompt,
        'response': (resp.get('text') if isinstance(resp, dict) else str(resp))
        if ok else ('失败：' + str(resp)[:2000]),
        'status': 'ok' if ok else 'error', 'meta': meta or {}})


def _f(v, digits=1, suffix=''):
    if v is None:
        return '--'
    try:
        return ('%.' + str(digits) + 'f%s') % (float(v), suffix)
    except (TypeError, ValueError):
        return '--'


# ---------------- 天气数据 ----------------
@weather_bp.route('/api/weather')
def weather_get():
    return jsonify(_s().weather.snapshot())


@weather_bp.route('/api/weather/cities')
def weather_cities():
    from core import weather as weather_mod
    return jsonify({'ok': True, 'groups': weather_mod.city_options(),
                    'current': _s().weather.location()})


@weather_bp.route('/api/weather/location', methods=['POST'])
def weather_location():
    s = _s()
    body = request.get_json(silent=True) or {}
    ok, msg, loc = s.weather.set_location(body.get('city'), body.get('code'),
                                          body.get('pinyin'))
    if not ok:
        return jsonify({'ok': False, 'msg': msg, 'location': loc}), 400
    s.cfg['weather'] = dict(s.weather.cfg)
    s.save_cfg()
    # 首次切换直接取一遍（有转圈提示），失败也返回旧结构 + 原因
    p = s.weather.refresh(force=True)
    s.push_state()
    return jsonify({'ok': bool(p.get('ok')), 'msg': msg if p.get('ok') else
                    ('%s；但天气暂未取到：%s' % (msg, p.get('msg') or '未知原因')),
                    'location': loc, 'weather': p})


@weather_bp.route('/api/weather/refresh', methods=['POST'])
def weather_refresh():
    s = _s()
    p = s.weather.refresh(force=True)
    s.push_state()
    return jsonify({'ok': bool(p.get('ok')), 'msg': p.get('msg') or
                    ('已更新：%s' % p.get('fetched_at')), 'weather': p})


# ---------------- 红线（后端先算，不依赖大模型） ----------------
def _redlines(s, w, env, ctx):
    out = []
    rain6 = w.get('rain_6h')
    rain48 = w.get('rain_48h')
    now = w.get('now') or {}
    d0 = (w.get('days') or [{}])[0]
    # 看今天和明天两天的风：明天要打药，不能只看此刻
    winds = [now.get('wind') or '']
    winds += [str(d.get('wind') or '') for d in (w.get('days') or [])[:2]]
    nums = [int(x) for x in re.findall(r'\d+', ' '.join(winds))]
    wind_lv = max(nums) if nums else None
    temp = env.get('temp')
    hum = env.get('humidity')
    soil = env.get('soil_moisture')

    if rain6 is not None and rain6 >= 0.5:
        out.append('未来 6 小时预计降水 %s mm，药液会被冲刷，不宜打药' % _f(rain6, 1))
    if any(k in str(d0.get('type') or '') for k in ('雨', '雪', '雷')):
        out.append('今天天气为「%s」，喷药后遇水会失效' % (d0.get('type') or '降水'))
    if wind_lv is not None and wind_lv >= 4:
        out.append('风力 %d 级（≥4 级），药液飘移风险大，不宜喷药' % wind_lv)
    if temp is not None and (float(temp) < 5 or float(temp) > 35):
        out.append('当前气温 %s℃，超出 5~35℃ 的安全喷药区间' % _f(temp, 1))
    if hum is not None and float(hum) > 90:
        out.append('空气湿度 %s%%（>90%%），叶面不易干燥，药害风险高' % _f(hum, 0))
    if soil is not None and ctx.get('ranges'):
        lo, hi = ctx['ranges'][0], ctx['ranges'][1]
        if float(soil) > float(hi):
            out.append('土壤含水率 %s%% 高于「%s」适宜上限 %s%%，不建议灌溉'
                       % (_f(soil, 0), ctx.get('stage') or '当前生育期', _f(hi, 0)))
    if rain48 is not None and float(rain48) >= 10:
        out.append('未来 48 小时预计降水 %s mm（≥10 mm），灌溉/施肥应推迟' % _f(rain48, 1))
    used = s.spray_count_period()
    mx = int(s.safety.get('spray_max_per_cycle') or 0)
    if mx and used >= mx:
        out.append('本周期用药已达上限 %d/%d 次，不得再喷' % (used, mx))
    last = s.store.last_spray_ts()
    if last:
        try:
            gap_h = (time.time() - time.mktime(time.strptime(last, '%Y-%m-%d %H:%M:%S'))) / 3600.0
            min_h = float(s.safety.get('spray_min_interval_h') or 0)
            if min_h and gap_h < min_h:
                out.append('距上次喷药仅 %.1f 小时（最小间隔 %g 小时）' % (gap_h, min_h))
        except Exception as exc:
            _log_swallowed(None, 'core/weather_routes.py:167', exc)
    if env.get('valid') is False:
        out.append('感知数据异常：%s，此时不允许下发任何执行动作' % (env.get('reason') or '原因未知'))
    return out


def _window_candidates(w, limit=3):
    """从逐日预报里挑「风不大、气温合适、不下雨」的时段。"""
    out = []
    for d in (w.get('days') or [])[:5]:
        r = d.get('rain_mm')
        if r is not None and float(r) >= 0.5:
            continue
        hi, lo = d.get('high'), d.get('low')
        if hi is not None and float(hi) > 35:
            continue
        if lo is not None and float(lo) < 5:
            continue
        nums = [int(x) for x in re.findall(r'\d+', str(d.get('wind') or ''))]
        if nums and max(nums) >= 4:
            continue
        out.append('%s（%s）%s，%s/%s℃，风 %s' % (
            d.get('date'), d.get('week') or '', d.get('type') or '',
            _f(hi, 0), _f(lo, 0), d.get('wind') or '--'))
        if len(out) >= limit:
            break
    return out


def _prompt(s, w, env, ctx):
    d = s.decision or {}
    pdi = d.get('pdi') or {}
    days = w.get('days') or []
    where = w.get('city') or '--'
    if w.get('parent_city'):
        where = '%s · %s' % (w.get('parent_city'), where)
    lines = [
        '【预报地点】%s（%s）  数据时间：%s' % (
            where, w.get('province') or '--', w.get('fetched_at') or '--'),
        '【当前实况】%s' % json.dumps(w.get('now') or {}, ensure_ascii=False),
        '【未来雨量】6h %s mm / 24h %s mm / 48h %s mm / 72h %s mm（%s）' % (
            _f(w.get('rain_6h')), _f(w.get('rain_24h')), _f(w.get('rain_48h')),
            _f(w.get('rain_72h')),
            '估算值' if w.get('rain_estimated') else
            ('所属市参考' if w.get('parent_city') else '参考雨量源')),
        '【逐日预报】',
    ]
    for x in days[:7]:
        lines.append('  %s %s %s %s/%s℃ 风 %s 雨 %s mm%s' % (
            x.get('date'), x.get('week') or '', x.get('type') or '',
            _f(x.get('high'), 0), _f(x.get('low'), 0), x.get('wind') or '--',
            _f(x.get('rain_mm')), '（估算）' if x.get('rain_est') else ''))
    lines += [
        '【当前田间环境】气温 %s℃，空气湿度 %s%%，土温 %s℃，土壤含水率 %s%%（%s），'
        '光照 %s lux，CO₂ %s ppm，数据龄 %s 秒' % (
            _f(env.get('temp')), _f(env.get('humidity')), _f(env.get('soil_temp')),
            _f(env.get('soil_moisture')),
            {'measured': '实测', 'estimated': '估算'}.get(env.get('soil_source'), '缺测'),
            _f(env.get('light'), 0), _f(env.get('co2'), 0), _f(env.get('age_s'), 0)),
        '【虫情】总虫量 %s 头/图（经济阈值 %s），病斑面积占比 %s%%，检出 %s' % (
            _f((s.pest or {}).get('count')), _f(ctx.get('pest_threshold')),
            _f((s.pest or {}).get('area_pct')), json.dumps((s.pest or {}).get('classes') or {},
                                                          ensure_ascii=False)),
        '【PDI 温湿耦合诱发指数】%s 分（%s）' % (_f(pdi.get('score')), pdi.get('level') or '--'),
        '【规则引擎决策】最优=%s，净收益 %s 元/亩，预测 2 天后虫量 %s 头/图' % (
            d.get('best_name') or '--', _f(d.get('best_net')), _f(d.get('predicted_count'))),
        '【作物】%s · %s，适宜土壤含水 %s~%s%%' % (
            ctx.get('crop'), ctx.get('stage'), _f((ctx.get('ranges') or [0, 0])[0], 0),
            _f((ctx.get('ranges') or [0, 0])[1], 0)),
        '【用药安全】本周期已用 %d/%d 次，上次喷药 %s，最小间隔 %g 小时' % (
            s.spray_count_period(), int(s.safety.get('spray_max_per_cycle') or 0),
            s.store.last_spray_ts() or '无记录',
            float(s.safety.get('spray_min_interval_h') or 0)),
    ]
    cand = _window_candidates(w)
    if cand:
        lines.append('【可供选择的作业窗口（系统按天气筛过）】')
        lines += ['  ' + x for x in cand]
    lines.append('【系统红线（已按硬规则算好，结论不得违反）】')
    rl = _redlines(s, w, env, ctx)
    lines += ['  - ' + x for x in rl] if rl else ['  无']
    return '\n'.join(lines)


SYS_PROMPT = (
    '你是「禾眸智鉴」的植保与农艺决策助手，服务对象是正在种玉米/小麦的农户。'
    '你要根据天气预报 + 田间实况 + 虫情，回答「这几天能不能打药、能不能浇地、要不要施肥」。'
    '必须遵守：'
    '① 只依据给定数据分析；天气或田间数据缺失、过期就明确说“该项数据缺失”，绝不编造数字；'
    '② 未来 6 小时有降水、或风力≥4级、气温<5℃或>35℃、空气湿度>90% 时，不得建议喷药；'
    '③ 作物处于花期时，打药避开 09:00-15:00 授粉/蜜蜂活动高峰，优先傍晚；'
    '④ 土壤含水率高于适宜上限时不得建议灌溉；未来 48 小时雨量≥10mm 时灌溉要推迟；'
    '⑤ 施肥只在允许的生育期、且未来 24 小时无大雨时建议；'
    '⑥ 本周期用药次数与最小间隔是红线，不得建议超限；'
    '⑦ 只输出一个 JSON 对象，不要输出 Markdown、代码围栏或其它文字。'
)

SCHEMA_PROMPT = (
    '输出 JSON 结构：\n'
    '{\n'
    ' "verdict": "可以打药|暂缓打药|不宜打药|可以灌溉|暂缓灌溉|不宜灌溉|按常规管理 之一",\n'
    ' "headline": "一句话结论，≤40字",\n'
    ' "best_window": {"date":"YYYY-MM-DD","time":"09:00-11:00","why":"为什么选这个窗口"} 或 null,\n'
    ' "actions": [{"type":"spray|irrigate|fertilize|ventilate|delay|none",'
    '"when":"今天傍晚/明天上午/3 天内",'
    '"level":"recommend|caution|avoid","reason":"≤80字，说明依据"}],\n'
    ' "risks": ["≤3 条风险提示"],\n'
    ' "summary": "80~150 字，给农户的大白话建议"\n'
    '}\n'
    '要求：actions 2~5 条，覆盖喷药/灌溉/施肥/通风/推迟中真正相关的项；'
    'level=avoid 的动作必须在 reason 里点明是哪条红线。'
)


@weather_bp.route('/api/weather/advice', methods=['POST'])
def weather_advice():
    s = _s()
    desc = s.llm.describe()
    if not desc.get('ready'):
        return jsonify({'ok': False, 'msg': '大模型还没配置好（设置 → AI），'
                        '先把接口地址和 API Key 填上'}), 400
    # 过期的先刷新一次，保证建议基于最新天气
    w = s.weather.refresh(force=False)
    if not w.get('ok'):
        return jsonify({'ok': False, 'msg': '天气数据没取到：%s' % (w.get('msg') or '未知原因'),
                        'weather': w}), 502
    with s.lock:
        env = dict(s.env or {})
        pest = dict(s.pest or {})
    env['age_s'] = s.env_age_s()
    ctx = s.stage_ctx()
    prompt = _prompt(s, w, env, ctx)
    body = request.get_json(silent=True) or {}
    extra = str(body.get('question') or '').strip()
    if extra:
        prompt += '\n\n【农户补充问题】' + extra[:500]
    msgs = [
        {'role': 'system', 'content': SYS_PROMPT},
        {'role': 'system', 'content': SCHEMA_PROMPT},
        {'role': 'user', 'content': prompt},
    ]
    ok, res = s.llm.chat(msgs, temperature=0.3)
    _ai_log('weather', '天气农事建议', prompt, ok, res,
            {'city': w.get('city'), 'city_code': w.get('city_code')})
    if not ok:
        return jsonify({'ok': False, 'msg': str(res), 'prompt': prompt}), 502
    parsed = LLMClient.extract_json(res['text'])
    degraded = not isinstance(parsed, dict)
    if degraded:
        parsed = {}
    parsed = dict(parsed)
    parsed.setdefault('verdict', '--')
    parsed.setdefault('headline', '')
    parsed.setdefault('best_window', None)
    parsed.setdefault('actions', [])
    parsed.setdefault('risks', [])
    parsed.setdefault('summary', '')
    return jsonify({
        'ok': True, 'degraded': degraded,
        'msg': '大模型返回的 JSON 解析失败，下面是原文' if degraded else '',
        'advice': parsed, 'raw': res['text'], 'prompt': prompt,
        'redlines': _redlines(s, w, env, ctx),
        'weather': w,
        'model': res.get('model'), 'elapsed_s': res.get('elapsed'),
    })
