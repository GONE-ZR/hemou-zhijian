# -*- coding: utf-8 -*-
"""处方双轨合一的适配层（P1）。

现状：决策建议弹层走「规则引擎处方」，AI 智能分析走「大模型处方」，
两者字段不同构、流程两套。本模块把规则处方**归一成 AI 处方的同一形状**，
并提供规则版审批（大模型不可用时的离线降级 / 交叉校验），
让「生成 → 审批 → 人工批准 → 下发」四步永远只有一条链路。

不引入任何模型依赖：纯函数 + 传入的 App 状态。
"""
import time

PLAN_WORDS = (
    ('spray', ('喷药', '化学', '药剂', 'spray')),
    ('lamp', ('杀虫灯', '诱杀', '灯', 'lamp')),
    ('water', ('灌溉', '喷灌', '补水', '水', 'water')),
    ('none', ('不防治', '观察', 'none')),
)


def plan_of(text):
    """从中文/英文描述里猜方案键（只用于规则处方兜底，猜不到就返回空串）。"""
    s = str(text or '').lower()
    for key, words in PLAN_WORDS:
        if any(w in s for w in words):
            return key
    return ''


def normalize_actions(rx):
    """统一下发用的动作格式：保证 seq / plan / target / duration_s / reason 齐全。"""
    out = []
    for i, act in enumerate((rx or {}).get('actions') or []):
        if not isinstance(act, dict):
            continue
        plan = str(act.get('plan') or '').strip()
        if plan not in ('lamp', 'spray', 'water', 'none'):
            plan = plan_of(act.get('target') or act.get('name') or act.get('action'))
        target = act.get('target') or act.get('name') or act.get('action') or {
            'spray': '变量喷药', 'lamp': '杀虫灯', 'water': '灌溉', 'none': '不处置'}.get(plan, '')
        item = {
            'seq': act.get('seq', i + 1),
            'plan': plan or 'none',
            'target': str(target),
            'duration_s': act.get('duration_s'),
            'reason': act.get('reason') or act.get('note') or '',
        }
        if act.get('relay') is not None:
            item['relay'] = act.get('relay')
        if act.get('executable') is not None:
            item['executable'] = bool(act.get('executable'))
        out.append(item)
    return out


def build_report(state, rule_rx):
    """用真实感知数据拼结构化诊断报告（与 LLM 输出 report 同构）。"""
    dec = state.decision or {}
    env = dict(state.env)
    pest = dict(state.pest)
    ctx = state.stage_ctx()
    sev = dec.get('severity') or {}
    pdi = dec.get('pdi') or {}
    diag = (rule_rx or {}).get('diagnosis') or {}
    risk = (rule_rx or {}).get('risk') or {}
    grade = sev.get('grade', diag.get('grade'))
    score = pdi.get('score', risk.get('pdi'))
    level = pdi.get('level', risk.get('level'))

    if grade is not None and grade >= 2:
        attention = '紧急处置'
    elif level == '高危' or (score is not None and score >= 75):
        attention = '关注预防'
    elif grade == 1 or level == '预警':
        attention = '关注预防'
    else:
        attention = '常规管理'

    soil = env.get('soil_moisture')
    soil_src = {'measured': '实测', 'estimated': '估算'}.get(env.get('soil_source'), '缺测')
    ranges = ctx.get('ranges') or [60, 80]
    soil_word = '偏干' if soil is not None and soil < ranges[0] else (
        '偏湿' if soil is not None and soil > ranges[1] else '适宜')
    metrics = [
        {'label': 'PDI', 'value': '%s 分(%s)' % (_num(score), level or '--')},
        {'label': '墒情', 'value': '%s%%(%s·%s)' % (_num(soil), soil_src, soil_word)},
        {'label': '空气湿度', 'value': '%s%%' % _num(env.get('humidity'))},
        {'label': '气温', 'value': '%s℃' % _num(env.get('temp'))},
        {'label': '视觉分级', 'value': '%s 级(%s)' % (_num(grade), sev.get('label') or '--')},
        {'label': '虫量', 'value': '%s 头/图' % _num(pest.get('count'))},
    ]

    irrigation = next((a for a in state.advice if a.get('kind') == 'irrigation'), None)
    sections = [
        {'title': '墒情与水肥研判', 'tag': '精准补水',
         'text': ('土壤墒情 %s%%（%s），作物适宜区间 %s~%s%%。%s'
                  % (_num(soil), soil_src, ranges[0], ranges[1],
                     (irrigation or {}).get('text') or '当前无需补水，按生育期常规管理。'))},
        {'title': '微气象×生育期耦合', 'tag': '',
         'text': ('当前 %s · %s，PDI %s 分（%s）。%s'
                  % (ctx['crop'], ctx['stage'], _num(score), level or '--',
                     _pdi_hint(level)))},
        {'title': '病虫害定量分流结论', 'tag': '',
         'text': ('虫量 %s 头/图、病斑面积占比 %s%%，判为 %s。%s'
                  % (_num(pest.get('count')), _num(sev.get('area_pct')),
                     sev.get('label') or '--',
                     dec.get('reason') or '按 IPM 原则分级处置。'))},
    ]
    return {
        'attention': attention,
        'headline': {'crop': ctx['crop'], 'stage': ctx['stage']},
        'metrics': metrics,
        'sections': sections,
        'guidance': dec.get('reason') or '按分级结论执行，并保持 2 小时周期监测。',
    }


def rule_to_llm_shape(rule, state):
    """规则引擎处方 → 与 AI 处方同构的对象（前端 / 审批 / 下发共用一份）。"""
    rx = (rule or {}).get('prescription') or {}
    actions = normalize_actions({'actions': rx.get('actions') or []})
    notes = list(rx.get('notes') or [])
    dec = state.decision or {}
    summary = '规则引擎：%s（分级 %s）' % (
        dec.get('best_name') or '暂不处置',
        (dec.get('severity') or {}).get('grade', '--'))
    return {
        'source': 'rule',
        'report': build_report(state, rx),
        'actions': actions,
        'notes': notes,
        'summary': summary,
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
    }


def rule_review(state, rx):
    """规则版审批官：逐条对照安全红线（与 LLM 审批同一套红线，不放过违规动作）。"""
    actions = normalize_actions(rx)
    dec = state.decision or {}
    sev = dec.get('severity') or {}
    env = state.env or {}
    grade = sev.get('grade')
    soil = env.get('soil_moisture')
    rain = dec.get('rain_next_h') or 0
    safety = state.safety or {}
    reasons = []
    suggestions = []
    reject = False
    modify = False

    if safety.get('block_on_invalid_data') and not env.get('valid', True):
        reject = True
        reasons.append('感知数据异常（%s），红线要求禁止下发。' % (env.get('reason') or '未知原因'))

    for act in actions:
        plan = act.get('plan')
        name = act.get('target') or plan
        if plan == 'none':
            reasons.append('#%s 无需处置，符合分级结论。' % act.get('seq'))
            continue
        if plan == 'spray':
            if grade is not None and grade <= 1:
                reject = True
                reasons.append('#%s 喷药：当前 %s 级，红线要求 ≤1 级禁化学农药。'
                               % (act.get('seq'), grade))
            if rain >= safety.get('rain_block_spray_next_h', 6):
                reject = True
                reasons.append('#%s 喷药：未来 %g 小时有雨，药液会被冲刷。'
                               % (act.get('seq'), rain))
            used = state.spray_count_period()
            if used >= safety.get('spray_max_per_cycle', 3):
                reject = True
                reasons.append('#%s 喷药：本周期已用 %d 次，达到上限 %d 次。'
                               % (act.get('seq'), used, safety.get('spray_max_per_cycle', 3)))
        elif plan == 'water':
            if soil is not None and soil > 75:
                reject = True
                reasons.append('#%s 灌溉：墒情 %s%% > 75%%，红线禁止灌溉（防涝）。'
                               % (act.get('seq'), soil))
            if rain >= 5:
                modify = True
                reasons.append('#%s 灌溉：未来有 %gmm 降雨，建议推迟或缩短时长。'
                               % (act.get('seq'), rain))
        elif plan == 'lamp':
            reasons.append('#%s 杀虫灯：物理诱杀，符合 IPM 优先原则。' % act.get('seq'))
        relay = state.relay_of_plan(plan)
        if not relay:
            modify = True
            suggestions.append('#%s %s 对应执行器未接线，只能记录型下发并由人工执行。'
                               % (act.get('seq'), name))

    if not actions:
        reasons.append('处方中没有动作项，按"仅记录、不动作"处理。')

    if reject:
        decision, risk = 'reject', '高'
    elif modify:
        decision, risk = 'modify', '中'
    else:
        decision, risk = 'approve', '低'
    if not reasons:
        reasons.append('逐条核对安全红线，未发现违规动作。')
    return {
        'decision': decision,
        'risk_level': risk,
        'reasons': reasons,
        'suggestions': suggestions,
        'summary': {'approve': '规则校验通过，可提交人工批准。',
                    'modify': '存在建议修改项（未接线 / 时机），可人工判断后批准。',
                    'reject': '触碰硬红线，禁止下发。'}[decision],
        'source': 'rule-check',
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
    }


def _num(v):
    if v is None or v == '':
        return '--'
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return ('%.0f' % f) if abs(f - round(f)) < 1e-9 else ('%.1f' % f)


def _pdi_hint(level):
    if level == '高危':
        return '温湿耦合已达高危，建议立即抽样查叶并加密监测，勿等虫量超阈值。'
    if level == '预警':
        return '环境已具备发病条件，保持 2 小时周期监测，夜间可提前布灯。'
    return '环境不利于病虫害流行，维持常规监测即可。'
