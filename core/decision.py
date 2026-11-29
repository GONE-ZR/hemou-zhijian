# -*- coding: utf-8 -*-
"""模块一：虫害防控决策（虫量预测 + 四方案净收益 + 不确定性区间 + 安全约束）。

在方案书四方案净收益的基础上，按仿真平台的实际情况补了三样：

* **PDI 温湿耦合病虫害诱发指数**（0~100，安全 <50 / 预警 50~74 / 高危 ≥75）
  —— 用温湿度做"发病前哨"，不等虫量超阈值才动作；
* **视觉定量分级**（0~3 级，按分割掩码面积占比）—— 决定要不要用化学农药，
  而不是只看虫口数；
* **IPM 处置原则**：分级 ≤1 时把"喷药"从最优候选中排除（净收益仍然展示，
  但标注不推荐），避免"一有虫就打药"。

全部是纯函数，输入 环境/虫量/分级 与 参数表，输出可解释决策。
"""
import math

PLAN_ORDER = ('none', 'lamp', 'spray', 'water')
PLAN_LABEL = {'none': '不防治', 'lamp': '杀虫灯', 'spray': '喷药', 'water': '喷水'}


# ---------------- 虫量预测 ----------------
def temp_factor(temp, g):
    if temp is None:
        return 1.0
    lo, hi = g['temp_opt']
    if temp < lo:
        return g['temp_cold_factor']
    if temp > g['temp_hot_over']:
        return g['temp_hot_factor']
    if temp > hi:
        return 1.0 + (temp - hi) * 0.03
    return 1.0


def humidity_factor(hum, g):
    if hum is None:
        return 1.0
    return max(0.6, 1.0 + g['humidity_gain'] * (hum - 50.0) / 50.0)


def predict_count(count, temp, humidity, params):
    g = params['growth']
    rate = g['base_rate_per_day'] * temp_factor(temp, g) * humidity_factor(humidity, g)
    days = float(g['days_ahead'])
    return count * math.pow(max(0.0, 1.0 + rate), days)


# ---------------- PDI：温湿耦合病虫害诱发指数 ----------------
def calc_pdi(env, count, threshold, params):
    cfg = params.get('pdi')
    if not cfg:
        return None
    temp, hum = env.get('temp'), env.get('humidity')

    h_part = 0.0
    if hum is not None:
        h_part = (float(hum) - cfg['humidity_low']) / max(1.0, cfg['humidity_span'])
        h_part = max(0.0, min(1.0, h_part))

    t_part = 0.0
    if temp is not None:
        sigma = max(0.1, float(cfg['temp_sigma']))
        t_part = math.exp(-((float(temp) - cfg['temp_peak']) ** 2) / (2 * sigma * sigma))

    score = 100.0 * (cfg['w_humidity'] * h_part + cfg['w_temp'] * t_part)
    pest_term = 0.0
    if threshold:
        pest_term = cfg['pest_weight'] * min(1.0, float(count or 0) / float(threshold))
        score += pest_term
    score = max(0.0, min(100.0, score))

    level = cfg['levels'][-1][1]
    for limit, name in cfg['levels']:
        if score < limit:
            level = name
            break
    return {
        'score': round(score, 1),
        'level': level,
        'h_part': round(h_part, 3),
        't_part': round(t_part, 3),
        'p_part': round(pest_term, 1),
        # 三项对总分的贡献分（加在一起 ≈ score），界面直接显示，避免前端拿 score 反推
        'h_points': round(100.0 * cfg['w_humidity'] * h_part, 1),
        't_points': round(100.0 * cfg['w_temp'] * t_part, 1),
        'alert': level in ('预警', '高危'),
    }


# ---------------- 视觉定量分级 ----------------
def grade_of(count, area_pct, threshold, params):
    """0 健康 / 1 轻度 / 2 中度 / 3 重度。

    有分割面积占比就用面积（方案书 + demo 的口径），
    只有虫口数（MQTT 手发）时按经济阈值折算。
    """
    cfg = params['severity']
    t1, t2 = cfg['thresholds'][0], cfg['thresholds'][1]
    if area_pct is None:
        if not count:
            grade = 0
        elif count >= threshold * 2:
            grade = 3
        elif count >= threshold:
            grade = 2
        else:
            grade = 1
        basis = '虫口数'
    else:
        if count <= 0 and area_pct < 0.5:
            grade = 0
        elif area_pct < t1:
            grade = 1
        elif area_pct < t2:
            grade = 2
        else:
            grade = 3
        basis = '面积占比'
    return {
        'grade': grade,
        'label': cfg['grade_labels'][grade],
        'basis': basis,
        'area_pct': None if area_pct is None else round(float(area_pct), 2),
        'principle': cfg['principles'][grade],
    }


# ---------------- 环境修正 ----------------
def humidity_loss_factor(hum, params):
    """高湿/降雨叠加修正系数，分档查表。"""
    if hum is None:
        return 1.0
    factor = 1.0
    for threshold, value in params['humidity_steps']:
        if hum >= threshold:
            factor = value
    return factor


def rain_decay(plan_key, rain_next_h, params):
    """未来 N 小时有雨：喷药被冲刷、按系数折减防效。"""
    base = params['rain_decay'].get(plan_key, 1.0)
    if plan_key == 'spray' and (rain_next_h or 0) > 0:
        return base
    return 1.0


# ---------------- 净收益 ----------------
def _plan_net(count, corrected_loss, plan_key, params, ctx):
    plan = params['plans'][plan_key]
    eff = plan['efficacy']
    if plan_key == 'water' and ctx.get('soil_moisture') is not None:
        pen = params['wet_soil_penalty']
        if ctx['soil_moisture'] > pen['soil_moisture_over']:
            eff *= pen['factor']
    decay = rain_decay(plan_key, ctx.get('rain_next_h'), params)
    recover = corrected_loss * eff * decay
    cost = plan['material'] + plan['energy'] + plan['labor']
    return recover - cost, recover, cost, eff, decay


def evaluate(env, pest, params, safety, area_mu=1.0, threshold=None,
             prev_best=None, switch_margin=0.0):
    """核心评估。

    env  : {temp, humidity, soil_temp, soil_moisture, light, co2, rain, rain_forecast,
            valid, reason, soil_source?}
    pest : {count, count_low, count_high, area_pct?, classes?}
    prev_best     : 上一帧推荐方案 key，供滞回比较；None 时行为与改动前一致
    switch_margin : 滞回死区（元/亩）。新方案领先不足这么多就不切换
    返回可直接序列化成 JSON 的决策字典。
    """
    thr = float(threshold if threshold is not None else params['pest_threshold'])

    count = float(pest.get('count') or 0.0)
    low = float(pest.get('count_low') if pest.get('count_low') is not None else count * 0.75)
    high = float(pest.get('count_high') if pest.get('count_high') is not None else count * 1.25)
    low, high = max(0.0, min(low, count)), max(count, high)

    area_pct = pest.get('area_pct')
    area_pct = None if area_pct is None else float(area_pct)

    area = float(area_mu or 1.0)
    unit_loss = params['pest_loss_kg_per_unit'] * params['price_yuan_per_kg'] * area
    hf = humidity_loss_factor(env.get('humidity'), params)

    rain_next_h = env.get('rain_forecast') or 0.0
    predicted = predict_count(count, env.get('temp'), env.get('humidity'), params)
    predicted_high = predict_count(high, env.get('temp'), env.get('humidity'), params)

    base_loss = count * unit_loss
    corrected = base_loss * hf

    ctx = {'rain_next_h': rain_next_h, 'soil_moisture': env.get('soil_moisture')}

    plans = []
    for key in PLAN_ORDER:
        plan = params['plans'][key]
        net, recover, cost, eff, decay = _plan_net(count, corrected, key, params, ctx)
        net_low, _, _, _, _ = _plan_net(low, low * unit_loss * hf, key, params, ctx)
        net_high, _, _, _, _ = _plan_net(high, high * unit_loss * hf, key, params, ctx)
        plans.append({
            'key': key,
            'name': plan['name'],
            'net': round(net, 2),
            'net_low': round(net_low, 2),
            'net_high': round(net_high, 2),
            'recover': round(recover, 2),
            'cost': round(cost, 2),
            'efficacy': round(eff, 3),
            'rain_decay': round(decay, 3),
            'action': plan['action'],
            'recommended': False,
            'blocked': None,
            'excluded': False,
            'escalated': False,
        })
    by_key = {p['key']: p for p in plans}

    severity = grade_of(count, area_pct, thr, params)

    # IPM 原则：分级过低时，化学防治不进"最优"候选
    spray_min = params['severity'].get('spray_min_grade', 2)
    if severity['grade'] < spray_min:
        by_key['spray']['excluded'] = True
        by_key['spray']['blocked'] = '按分级原则（%s），暂不推荐化学防治' % severity['label']

    # 最优方案：净收益最大且 > 0（排除被 IPM 原则挡掉的）
    candidates = [p for p in plans if p['key'] != 'none' and not p['excluded']]
    best = max(candidates, key=lambda p: p['net']) if candidates else by_key['none']
    best_key = best['key'] if best['net'] > 0 else 'none'
    ordered = sorted(candidates, key=lambda p: -p['net'])

    # 2026-11-19 推荐滞回：虫口在阈值附近时，各方案净收益就在 0 元/亩附近打转，
    # 单帧噪点就能把正负号翻过来（实测 8 帧翻了 4 次：不防治 / 杀虫灯 / 喷药）。
    # 这里加一条死区：新方案领先不足 switch_margin 元/亩，就沿用上一帧的推荐。
    # 两条前提（踩过坑）：
    #   1) 比较对象必须是 by_key[best_key]，不能用局部变量 best —— best_key 被置为
    #      'none' 时 best 仍指向候选里的最大值对象，两边净收益相等，会把亏钱方案锁死；
    #   2) 旧推荐本身已经转为负收益时不做保护，否则会推荐一个亏钱的方案。
    # prev_best 传 None 或 switch_margin <= 0 时完全保持原有行为（沙盒测算不传）。
    if prev_best and switch_margin > 0 and best_key != prev_best and prev_best in by_key:
        keep = by_key[prev_best]
        cur = by_key[best_key]
        keep_usable = (not keep['excluded']) and (keep['net'] > 0 or prev_best == 'none')
        if keep_usable and (cur['net'] - keep['net']) < switch_margin:
            best = keep
            best_key = prev_best
            ordered = sorted([p for p in candidates if p['key'] != best_key],
                             key=lambda p: -p['net'])

    # 重度发生（≥3 级）升级规则：方案书要求"立即化学防治"，
    # 只要化学防治净收益为正，就把它提为最优（否则会因省成本而错过防控窗口）。
    escalated = False
    if (severity['grade'] >= 3 and not by_key['spray']['excluded']
            and by_key['spray']['net'] > 0 and best_key != 'spray'):
        best_key = 'spray'
        best = by_key['spray']
        best['escalated'] = True
        escalated = True
        ordered = sorted([p for p in candidates if p['key'] != 'spray'], key=lambda p: -p['net'])

    second = ordered[0] if escalated and ordered else (ordered[1] if len(ordered) > 1 else None)

    # 不确定性 → 可信度
    confidence = '高'
    if best_key == 'none':
        confidence = '高' if max(p['net_high'] for p in candidates) <= 0 else '中'
    elif second:
        if best['net_low'] > second['net_high']:
            confidence = '高'
        elif best['net_low'] > second['net_low']:
            confidence = '中'
        else:
            confidence = '低'

    # 安全约束
    blocked = None
    if safety.get('block_on_invalid_data') and not env.get('valid', True):
        blocked = '数据异常，请人工核查（已禁止自动下发）'
    elif best_key == 'spray' and rain_next_h >= safety.get('rain_block_spray_next_h', 6):
        blocked = '未来 %g 小时内有降雨，喷药会被冲刷，建议改用杀虫灯或等待' % rain_next_h
    elif best_key == 'spray' and ctx.get('soil_moisture') is not None and \
            ctx['soil_moisture'] > params['wet_soil_penalty']['soil_moisture_over']:
        blocked = '土壤过湿，喷水/喷药易诱发高湿病害，建议优先杀虫灯'

    for p in plans:
        p['recommended'] = (p['key'] == best_key)
        if p['key'] not in (best_key, 'none') and p['net'] <= 0 and not p['blocked']:
            p['blocked'] = '净收益≤0，不推荐'

    pdi = calc_pdi(env, count, thr, params)

    reason = build_reason(best_key, by_key, count, low, high, predicted, predicted_high,
                          env, hf, rain_next_h, blocked, thr, severity, pdi, escalated)

    return {
        'count': round(count, 2),
        'count_low': round(low, 2),
        'count_high': round(high, 2),
        'area_pct': None if area_pct is None else round(area_pct, 2),
        'severity': severity,
        'pdi': pdi,
        'predicted_count': round(predicted, 2),
        'predicted_high': round(predicted_high, 2),
        'threshold': thr,
        'over_threshold': count >= thr,
        'humidity_factor': round(hf, 3),
        'rain_next_h': rain_next_h,
        'unit_loss_yuan': round(unit_loss, 3),
        'base_loss': round(base_loss, 2),
        'corrected_loss': round(corrected, 2),
        'plans': plans,
        'best': best_key,
        'best_name': PLAN_LABEL[best_key],
        'best_net': by_key[best_key]['net'],
        'confidence': confidence,
        'blocked': blocked,
        'reason': reason,
        'ts': None,
    }


def build_reason(best_key, by_key, count, low, high, predicted, predicted_high,
                 env, hf, rain_next_h, blocked, threshold=5.0, severity=None, pdi=None,
                 escalated=False):
    sev_txt = ''
    if severity:
        if severity['area_pct'] is not None:
            sev_txt = '面积占比 %.1f%%（%s）' % (severity['area_pct'], severity['label'])
        else:
            sev_txt = severity['label']

    if best_key == 'none':
        top = max((p for k, p in by_key.items() if k != 'none'), key=lambda p: p['net'])
        txt = '当前虫量约 %.0f 头/图（区间 %.0f~%.0f）' % (count, low, high)
        if sev_txt:
            txt += '，%s' % sev_txt
        txt += '，未超过经济阈值 %.0f 或无方案净收益为正' % threshold
        if top['net'] <= 0:
            txt += '，最高方案「%s」净收益 %.0f 元' % (top['name'], top['net'])
        txt += '，建议继续观察并加密监测。'
        return txt

    b = by_key[best_key]
    parts = []
    if count >= threshold:
        parts.append('虫量 %.0f 头/图已超过经济阈值 %.0f' % (count, threshold))
    else:
        parts.append('虫量 %.0f 头/图尚未超阈值，但预测 2 天后将升至 %.0f 头/图' % (count, predicted))
    if sev_txt:
        parts.append(sev_txt)
    if escalated:
        parts.append('按 3 级重度发生规则升级为化学防治（净收益为正且未满安全间隔即可执行）')
    if pdi and pdi.get('alert'):
        parts.append('温湿耦合诱发指数 %g 分（%s）' % (pdi['score'], pdi['level']))
    if rain_next_h > 0:
        parts.append('未来 %g 小时有降雨（%.0f mm）' % (rain_next_h, rain_next_h))
    else:
        parts.append('6 小时内无降雨')
    if env.get('humidity') is not None:
        parts.append('湿度 %.0f%%（损失修正系数 %.2f）' % (env['humidity'], hf))
    parts.append('「%s」净收益最高（+%.0f 元/亩，区间 %.0f~%.0f）'
                 % (b['name'], b['net'], b['net_low'], b['net_high']))
    if blocked:
        parts.append('注意：' + blocked)
    else:
        parts.append('建议执行%s' % b['name'])
    return '，'.join(parts) + '。'


# ---------------- 减损增效对比基线 ----------------
def baseline(decision, counters, params):
    """与传统定期喷药对比：减药率 / 减损率 / 净收益提升。

    counters: {trad_sprays, sys_sprays, period_days}
    """
    b = params['baseline']
    period = max(1.0, float(counters.get('period_days') or b['period_days']))
    trad_sprays = counters.get('trad_sprays')
    if trad_sprays is None:
        trad_sprays = max(1, int(round(period / b['traditional_spray_interval_days'])))
    sys_sprays = int(counters.get('sys_sprays') or 0)

    trad_material = params['plans']['spray']['material'] * trad_sprays
    trad_cost = trad_material + params['plans']['spray']['labor'] * trad_sprays
    sys_material = params['plans']['spray']['material'] * sys_sprays
    sys_cost = sys_material + params['plans']['spray']['labor'] * sys_sprays

    corrected = decision['corrected_loss'] if decision else 0.0
    # 传统定期喷药存在"防控空窗期"（虫量在两次喷药之间回升），平均防效打折
    trad_eff = b['traditional_efficacy'] * b.get('traditional_gap_factor', 0.75)
    trad_loss = corrected * (1 - trad_eff)
    best = decision['best'] if decision else 'none'
    eff = params['plans'][best]['efficacy'] if decision else 0.0
    sys_loss = corrected * (1 - eff) if best != 'none' else corrected

    trad_net = -(trad_loss + trad_cost)
    sys_net = -(sys_loss + sys_cost)
    reduce_rate = 0.0
    if trad_sprays > 0:
        reduce_rate = (trad_sprays - sys_sprays) / float(trad_sprays)

    return {
        'trad_sprays': trad_sprays,
        'sys_sprays': sys_sprays,
        'trad_cost': round(trad_cost, 1),
        'sys_cost': round(sys_cost, 1),
        'trad_loss': round(trad_loss, 1),
        'sys_loss': round(sys_loss, 1),
        'trad_net': round(trad_net, 1),
        'sys_net': round(sys_net, 1),
        'reduce_rate': round(reduce_rate, 3),
        'loss_reduce_rate': round((trad_loss - sys_loss) / trad_loss, 3) if trad_loss > 0 else 0.0,
        'net_gain_pct': round((sys_net - trad_net) / abs(trad_net), 3) if trad_net else 0.0,
        'period_days': period,
    }

# ---------------- 产量预估公式（2026-11-22，与决策损失模型同口径） ----------------
# 预估亩产 = 潜力单产 × (1 − 水分胁迫扣减%) − 虫害损失 kg − 病害损失 kg
# 各项全部可复算，DeepSeek 只做校验与补充说明，不得另拍一个数：
#   · 潜力单产 P：config params.yield_kg_per_mu（当地该作物常年亩产水平）；
#   · 水分胁迫：按当前生育期适宜墒情区间 [lo, hi]（plot.crops.<作物>.soil_moisture），
#     低于下限：扣减% = (lo−m)/lo × Ky×100，封顶 40%；高于上限（渍害）：扣减% =
#     (m−hi)/hi × 80，封顶 30%；区间内不扣。Ky 取 FAO-33 产量响应因子口径：
#     抽雄/灌浆等水分临界期 1.25，其余生育期 0.8（玉米抽雄-灌浆缺水最敏感）；
#   · 虫害损失：count × pest_loss_kg_per_unit × humidity_loss_factor（与决策引擎
#     corrected_loss 完全同一口径，单位 kg）；
#   · 病害损失：病斑面积占比% × 潜力单产 × 0.3（叶面积受损与减产的公开农学经验
#     系数 0.3~0.4，取保守值 0.3）；
#   · 未来天气（旱涝/台风）不在公式内——归入"风险"，由模型在 risks 里说明。
KY_CRITICAL_STAGES = ('抽雄', '灌浆', '抽穗扬花')   # 水分临界期（Ky=1.25）


def yield_estimate(env, pest, params, stage, moist_range, area_mu=1.0):
    """按上面的公式算预估亩产，返回逐项步骤（供界面展示与 DeepSeek 校验）。"""
    potential = float(params.get('yield_kg_per_mu') or 600)
    lo, hi = (moist_range or [60, 80])[:2]
    lo, hi = float(lo), float(hi)
    m = env.get('soil_moisture')
    ky = 1.25 if any(k in str(stage or '') for k in KY_CRITICAL_STAGES) else 0.8

    water_pct = 0.0
    water_note = '墒情在适宜区间内，不扣'
    if m is not None:
        m = float(m)
        if m < lo:
            water_pct = min(40.0, (lo - m) / lo * ky * 100)
            water_note = ('墒情 %.1f%%，比该生育期下限 %.0f%% 缺 %.1f 个点；'
                          '按产量响应因子 Ky=%.2f 折算减产 %.1f%%（封顶 40%%）'
                          % (m, lo, lo - m, ky, water_pct))
        elif m > hi:
            water_pct = min(30.0, (m - hi) / hi * 80)
            water_note = ('墒情 %.1f%%，超过该生育期上限 %.0f%%，有渍害风险；'
                          '按经验折算减产 %.1f%%（封顶 30%%）' % (m, hi, water_pct))

    count = float(pest.get('count') or 0.0)
    hf = humidity_loss_factor(env.get('humidity'), params)
    pest_kg = count * float(params.get('pest_loss_kg_per_unit') or 8.0) * hf

    area_pct = pest.get('area_pct')
    area_pct = None if area_pct is None else float(area_pct)
    disease_kg = (area_pct / 100.0 * potential * 0.3) if area_pct is not None else 0.0

    est = max(0.0, potential * (1 - water_pct / 100.0) - pest_kg - disease_kg)
    steps = [
        {'label': '潜力单产', 'value': '%g kg/亩' % potential,
         'note': '当地该作物常年亩产水平（config 经营参数）'},
        {'label': '水分胁迫', 'value': ('-%.1f%%' % water_pct) if water_pct else '0',
         'note': water_note},
        {'label': '虫害损失', 'value': '-%g kg/亩' % round(pest_kg, 1),
         'note': '虫口 %g 头/图 × 每头损失 %g kg × 高湿修正 %.2f（与决策引擎同一口径）'
                 % (count, params.get('pest_loss_kg_per_unit') or 8, hf)},
        {'label': '病害损失', 'value': ('-%g kg/亩' % round(disease_kg, 1)) if area_pct is not None else '0',
         'note': ('病斑面积占比 %.2f%% × 潜力单产 × 0.3（叶面积受损经验系数）' % area_pct)
                 if area_pct is not None else '无病斑面积数据，不扣'},
    ]
    return {
        'potential_kg': round(potential, 1),
        'water_pct': round(water_pct, 1),
        'pest_kg': round(pest_kg, 1),
        'disease_kg': round(disease_kg, 1),
        'est_kg': round(est, 1),
        'ky': ky,
        'stage': stage,
        'steps': steps,
        'formula_text': ('预估亩产 = %g × (1 − %.1f%%) − %g − %g = %.0f kg/亩'
                         % (potential, water_pct, pest_kg, disease_kg, est)),
    }
