# -*- coding: utf-8 -*-
"""AI 接口块（P3：从 app.py 拆出来，Blueprint 挂载）。

包含：大模型设置 / 连通性测试 / 自定义分析 / 市场行情 / 智能建议（生成 → 采纳/不采纳）/ AI 留痕。

2026-11-17 流程简化：去掉了「LLM 审批」与「人工批准」两步，只保留
- 生成：大模型优先，不可用时规则引擎降级（同一条链路）；
- 决定：调用方在前端点「采纳」（立即下发到仿真平台）或「不采纳」（只留档）。
红线校验仍在 execute_plan 里兜底，不因去掉审批而放松。
"""
import json
import time

from flask import Blueprint, jsonify, request

from core import market as market_mod
from core import rx as rx_mod
from core import decision as decision_mod
from core.llm import LLMClient

_ctx = {'state': None}
ai_bp = Blueprint('ai', __name__, url_prefix='/api/ai')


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
        if ok else ('失败：' + (str(resp)[:2000])),
        'status': 'ok' if ok else 'error', 'meta': meta or {}})


def _pending(kind='rx'):
    s = _s()
    with s.lock:
        return dict(s.ai_pending.get(kind) or {})


def _set_pending(kind, rx, source, model, raw=''):
    s = _s()
    with s.lock:
        s.ai_pending[kind] = {'llm': rx, 'raw': raw, 'source': source, 'model': model,
                              'ts': time.strftime('%Y-%m-%d %H:%M:%S')}


# 每类设备允许的时长区间（秒）：(最小, 上限, 默认推荐)
# water 的单次上限由 config.safety.irrigation_max_batch_s 决定（默认 900s = 15 分钟），
# 灯 / 喷药给一个宽松但有限的区间，避免误填成长时间无人值守运行。
DURATION_RULES = {
    'water': (60, 900, 900),
    'lamp': (60, 3600, 600),
    'spray': (30, 1800, 300),
}


def _clamp_duration(plan, want, state=None):
    """把用户/AI 给的时长收进该设备的合法区间。返回 (实际秒数, 说明)。"""
    lo, hi, default = DURATION_RULES.get(plan, (30, 1800, 300))
    if plan == 'water' and state is not None:
        try:
            hi = int(float((getattr(state, 'safety', {}) or {}).get('irrigation_max_batch_s') or hi))
        except (TypeError, ValueError):
            pass
    try:
        v = float(want)
    except (TypeError, ValueError):
        v = float(default)
    if v != v or v <= 0:          # NaN / 0 / 负数
        v = float(default)
    note = ''
    if v < lo:
        v, note = float(lo), '已抬到最小 %d 秒' % lo
    elif v > hi:
        v, note = float(hi), '已收到单次上限 %d 秒' % hi
    return int(round(v)), note


def _duration_contract(state, plan, dur):
    """给界面用的时长契约：推荐值 / 可调区间 / AI 测算总量与需分次数。

    用户可以在前端直接把时长改成自己想要的秒数，也可以一键采用这里的推荐值；
    采纳时后端会再按同一套区间钳一次，界面改不了红线。
    """
    lo, hi, default = DURATION_RULES.get(plan, (30, 1800, 300))
    if plan == 'water' and state is not None:
        try:
            hi = int(float((getattr(state, 'safety', {}) or {}).get('irrigation_max_batch_s') or hi))
        except (TypeError, ValueError):
            pass
    total = None
    try:
        t = float(dur)
        if t > 0:
            total = int(round(t))
    except (TypeError, ValueError):
        pass
    if plan == 'none':
        return {'duration_min_s': None, 'duration_max_s': None,
                'recommended_duration_s': None, 'total_need_s': None,
                'splits': None, 'duration_note': '不处置，无需时长'}
    rec = min(max(total or default, lo), hi)
    note = ''
    if total and total > hi:
        # 单次上限已由输入框 max 与推荐按钮体现，这里只说"总量与需要几批"
        note = '总需 %s · 分 %d 次' % (_hm(total), int(-(-total // hi)))
    elif total:
        note = 'AI 测算 %s' % _hm(total)
    else:
        note = 'AI 未给时长'
    return {'duration_min_s': lo, 'duration_max_s': hi,
            'recommended_duration_s': rec, 'total_need_s': total,
            'splits': (int(-(-total // hi)) if total and total > hi else 1),
            'duration_note': note}


def _hm(sec):
    """秒 → 人类可读（15 分钟 / 2 小时 30 分）。"""
    try:
        sec = int(float(sec))
    except (TypeError, ValueError):
        return '--'
    if sec < 60:
        return '%d 秒' % sec
    m, s = divmod(sec, 60)
    if m < 60:
        return '%d 分钟' % m if s == 0 else '%d 分 %d 秒' % (m, s)
    h, m = divmod(m, 60)
    return '%d 小时 %d 分' % (h, m) if m else '%d 小时' % h


def _executable_actions(rx):
    """给每个动作补上"能不能真的执行"与"时长怎么定"。

    2026-11-17：采纳后只有喷灌这一路真的会驱动 IVS（继电器 1），灯/喷药在
    配置里标着"平台未接线"。界面必须如实显示，不能点了没反应还显示成功。

    2026-11-17（二）：每个设备都可自己设时长 —— 同时下发推荐值、可调区间、
    AI 测算总量与需分次数，前端既能"采用推荐"，也能改成自己的值。
    """
    s = _s()
    by_plan = {}
    for r in getattr(s, 'relays', []) or []:
        if r.get('plan'):
            by_plan[r['plan']] = r
    out = []
    for act in rx_mod.normalize_actions(rx):
        plan = str(act.get('plan') or 'none')
        relay = by_plan.get(plan)
        wired = bool(relay.get('wired')) if relay else False
        if plan == 'none':
            state, note = 'skip', '不处置，无需执行'
        elif not relay:
            state, note = 'unmapped', '没有对应的执行器'
        elif not wired:
            state, note = 'record', '执行器未接线：只记录，不下发'
        else:
            state, note = 'ready', '将下发到仿真平台'
        out.append(dict(act, relay_id=(relay or {}).get('id'),
                        relay_name=(relay or {}).get('name'),
                        executable=(state == 'ready'), state=state, state_note=note,
                        **_duration_contract(s, plan, act.get('duration_s'))))
    return out


# ---------------- 配置 ----------------
@ai_bp.route('/config', methods=['GET', 'POST'])
def ai_config():
    s = _s()
    if request.method == 'POST':
        body = request.get_json(silent=True) or {}
        key = body.get('api_key')
        # 空串/掩码回显 = 不修改已保存的 Key（掩码里带 ****，绝不把它当真 Key 存回去）
        if key is not None and ('****' in str(key) or not str(key).strip()):
            key = None
        s.llm.update(base_url=body.get('base_url'), api_key=key,
                     model=body.get('model'), temperature=body.get('temperature'),
                     timeout_s=body.get('timeout_s'), max_tokens=body.get('max_tokens'),
                     allow_local=body.get('allow_local'))
        s.cfg['llm'] = dict(s.llm.cfg)
        s.save_cfg()
        s.push_state()
        d = s.llm.describe()
        return jsonify({'ok': True, 'msg': '大模型配置已保存%s'
                        % ('，接口就绪' if d['ready'] else '（接口地址或 API Key 不全，尚未就绪）'),
                        'ai': {'llm': d}})
    return jsonify({'ok': True, 'ai': {'llm': s.llm.describe()}})


@ai_bp.route('/test', methods=['POST'])
def ai_test():
    s = _s()
    ok, res = s.llm.chat([{'role': 'user', 'content': '请只回复四个字：连接成功'}], timeout=30)
    _ai_log('test', '接口连通性测试', 'ping', ok, res)
    if not ok:
        return jsonify({'ok': False, 'msg': str(res)})
    text = res['text'].strip()[:80]
    return jsonify({'ok': True, 'msg': '%s（模型 %s · %.1f 秒）' % (text, res['model'], res['elapsed'])})


# ---------------- 自由分析 ----------------
@ai_bp.route('/analyze', methods=['POST'])
def ai_analyze():
    """自定义提示词分析：自由提问，可携带农场快照。"""
    s = _s()
    body = request.get_json(silent=True) or {}
    prompt = str(body.get('prompt') or '').strip()
    if not prompt:
        return jsonify({'ok': False, 'msg': '请输入提示词'}), 400
    include_state = bool(body.get('include_state', True))
    msgs = [{'role': 'system',
             'content': '你是智慧农业后台「禾眸智鉴」的分析助手，回答简洁、专业、可执行，用中文。'}]
    if include_state:
        msgs.append({'role': 'system', 'content': s.farm_snapshot()})
    msgs.append({'role': 'user', 'content': prompt[:8000]})
    ok, res = s.llm.chat(msgs)
    _ai_log('analyze', prompt[:60], prompt, ok, res, {'include_state': include_state})
    if not ok:
        return jsonify({'ok': False, 'msg': str(res)}), 502
    return jsonify({'ok': True, 'text': res['text'],
                    'elapsed_s': res['elapsed'], 'model': res['model']})


# ---------------- 市场行情 ----------------
@ai_bp.route('/market', methods=['POST'])
def ai_market():
    """市场行情分析：农场快照 + 行情资料（手动粘贴 / 已接入接口）+ 问题 → 研判。"""
    s = _s()
    body = request.get_json(silent=True) or {}
    question = str(body.get('question') or '').strip() \
        or '请分析当前玉米市场行情，并给出本农场的经营建议。'
    data = str(body.get('data') or '').strip()
    api_note = ''
    if body.get('use_api'):
        got = market_mod.fetch(s.cfg.get('market') or {})
        if got.get('ok'):
            data = (got.get('text') or '') + ('\n\n' + data if data else '')
            api_note = '已接入行情接口（%s · %s）' % (got.get('provider'), got.get('fetched_at'))
        else:
            api_note = '行情接口未取到数据：%s' % got.get('msg')
    prompt = '【本农场情况】\n' + s.farm_snapshot()
    if data:
        prompt += '\n\n【行情资料】\n' + data[:8000]
    prompt += ('\n\n【任务】' + question
               + '\n要求：① 有行情资料时以资料为准做研判；没有时明确说明"以下为一般性分析框架，'
               '非实时行情"，绝不编造具体价格数字；② 输出四节：行情研判 / 价格展望 / '
               '对本农场的经营建议（结合生育期与病虫害风险）/ 风险提示；③ 用中文。')
    ok, res = s.llm.chat([
        {'role': 'system',
         'content': '你是农产品市场行情分析师，擅长玉米/小麦供需、价格走势与种植收益分析。'},
        {'role': 'user', 'content': prompt}], temperature=0.5)
    _ai_log('market', question[:60], prompt, ok, res,
            {'has_data': bool(data), 'api': bool(body.get('use_api'))})
    if not ok:
        return jsonify({'ok': False, 'msg': str(res), 'api_note': api_note}), 502
    return jsonify({'ok': True, 'text': res['text'], 'api_note': api_note,
                    'elapsed_s': res['elapsed'], 'model': res['model']})


# ---------------- 玉米价格预测（三年回溯 → 下一年，2026-11-22 新增） ----------------
ZHOUKOU_DISTRICTS = market_mod.ZHOUKOU_DISTRICTS


def _region_of(s, override=None):
    """预测用地区：默认跟随天气设置；body.region 可临时覆盖（不动全局配置）。"""
    if isinstance(override, dict):
        prov = str(override.get('province') or '').strip()[:20]
        pc = str(override.get('parent_city') or '').strip()[:20]
        ct = str(override.get('city') or '').strip()[:20]
        if ct or pc or prov:
            return {'province': prov, 'parent_city': pc, 'city': ct}
    w = s.cfg.get('weather') or {}
    return {'province': str(w.get('province') or '').strip(),
            'parent_city': str(w.get('parent_city') or '').strip(),
            'city': str(w.get('city') or '').strip()}


def _region_label(reg):
    """地区三元组 → "河南 周口 川汇"（去重复）。没配则空串。"""
    prov = str(reg.get('province') or '').strip()
    pc = str(reg.get('parent_city') or '').strip()
    ct = str(reg.get('city') or '').strip()
    parts = [p for p in (prov, pc if pc != ct else '', ct) if p]
    return ' '.join(parts) if parts else ''


def _farm_price(s):
    try:
        price = float(s.params.get('price_yuan_per_kg'))
    except (TypeError, ValueError, KeyError):
        price = None
    try:
        yield_kg = float(s.params.get('yield_kg_per_mu'))
    except (TypeError, ValueError, KeyError):
        yield_kg = None
    try:
        area = float((getattr(s, 'plot', {}) or {}).get('area_mu'))
    except (TypeError, ValueError):
        area = None
    return {'price_yuan_per_kg': price, 'yield_kg_per_mu': yield_kg, 'area_mu': area}


@ai_bp.route('/market/live')
def market_live():
    """玉米期货行情（公开接口，自动抓取；不是现货价）。"""
    return jsonify(market_mod.futures_snapshot())


@ai_bp.route('/market/forecast/baseline')
def market_forecast_baseline():
    """近三年价格/产量/灾害基准 + 当前地区（含周口精细包）+ 农场粮价参数。"""
    s = _s()
    reg = _region_of(s)
    return jsonify({'ok': True,
                    'region': _region_label(reg),
                    'region_raw': reg,
                    'region_package': market_mod.regional_package(
                        reg['province'], reg['parent_city'], reg['city']),
                    'zhoukou_package': market_mod.ZHOUKOU_PACKAGE,
                    'farm': _farm_price(s),
                    'baseline': market_mod.history_baseline()})


@ai_bp.route('/market/forecast', methods=['POST'])
def market_forecast():
    """三年价格/产量/灾害回溯 → DeepSeek 推断下一年供需与产量 → 预测未来一年价格区间。

    事实底座（基准值）由后端内置（公开资料整理，见 market.BASELINE_META），
    模型只做研判、不得虚构数字来源；JSON 解析失败时如实返回原文，不硬凑结构。
    """
    s = _s()
    body = request.get_json(silent=True) or {}
    base = market_mod.history_baseline()
    reg = _region_of(s, body.get('region'))
    region = _region_label(reg)
    pkg = market_mod.regional_package(reg['province'], reg['parent_city'], reg['city'])
    if not region:
        return jsonify({'ok': False, 'msg': '尚未设置地区：请先在「天气」里选择省份/区县，'
                                            '或在预测面板的「预测地区」下拉里选一个，'
                                            '预测必须落在具体产区上'}), 400
    if not s.llm.ready():
        return jsonify({'ok': False,
                        'msg': '大模型接口未就绪：请在「AI 智能分析 → 大模型设置」'
                               '确认接口地址与 API Key（当前 DeepSeek 配置不完整）'}), 400

    farm = _farm_price(s)
    year_lines = []
    for y in base['years']:
        if y.get('missing'):
            year_lines.append('%d 年：%s' % (y['year'], y['note']))
        else:
            year_lines.append(
                '%d 年：全国均价约 %g 元/吨（低 ~%g / 高 ~%g），%s；产量 %s 万吨（%s）；'
                '重大灾害与供需事件：%s'
                % (y['year'], y['avg_t'], y['low_t'], y['high_t'], y['trend'],
                   y['output_wan_t'], y['output_note'], y['events']))
    latest = base.get('latest') or {}
    horizon = '未来一年（%d 年 12 月至 %d 年 11 月）' % (base['forecast_year'] - 1,
                                                    base['forecast_year'])
    # 周口市域 → 精细包注入（预测主场景）；其他地区不给地区专属数据，只给通用产区常识
    if pkg:
        region_line = ('【预测地区】%s（预测主场景：周口市域，下方附本地精细化数据；'
                       '请把全国区间修正到周口本地视角）' % region)
        pkg_block = ('【周口市域精细化数据（%s）】\n%s\n周口下辖：%s。\n'
                     % (pkg['title'], '\n'.join('· ' + f for f in pkg['facts']),
                        '/'.join(pkg['districts'])))
        local_focus_key = ('"local_focus":"周口本地视角要点：粮源流向（本地深加工/周口港外运）、'
                           '本地收购节奏、贴水特征，60~120字，只基于上方周口数据包事实，'
                           '不得虚构区县级报价",')
        local_rule = ('⑤ local_focus 只许引用周口数据包内的事实做定性研判，'
                      '绝不编造区县级具体报价数字。')
    else:
        region_line = ('【预测地区】%s（黄淮海夏玉米主产区，请结合该产区种植结构、'
                       '产销与物流特征，把全国区间修正到当地视角）' % region)
        pkg_block = ''
        local_focus_key = ''
        local_rule = ''
    # 自动抓取期货行情（公开接口）：给预测补当前市场温度 + 近三年真实走势
    live = market_mod.futures_snapshot()
    if live.get('ok'):
        lt = live.get('latest') or {}
        ytxt = '；'.join(
            '%d 年均价约 %g 元/吨（%g~%g）'
            % (y['year'], y['avg_t'], y['low_t'], y['high_t']) for y in live.get('years') or [])
        live_block = (
            '【玉米期货近三年真实行情（大商所连续 C0，元/吨，不是现货价）】\n'
            '最新：%s 收盘 %g 元/吨（日涨跌 %s%%）；%s\n'
            '用法：期货只作市场趋势参考，绝不把它说成本地现货收购价。\n'
            % (lt.get('date') or '--', float(lt.get('close') or 0),
               ('%.2f' % lt['change_pct']) if lt.get('change_pct') is not None else '--',
               ytxt or '近三年数据暂缺'))
    else:
        live_block = ('【玉米期货行情】暂未取到（%s）；不要编造期货价格。\n'
                      % (live.get('msg') or '网络不可用'))
    prompt = (
        '%s\n'
        '【近三年价格基准（全国，元/吨，公开资料概况）】\n%s\n'
        '%s'
        '%s'
        '【最新已知价格点】%s 全国均价约 %g 元/吨（%s）\n'
        '【本农场】玉米试验田，面积 %g 亩（规模以本句为准，绝不夸大），'
        '预期亩产 %g kg，当前经营粮价参数 %s 元/kg（约 %s 元/斤，仅供参考，'
        '预测请给市场区间而非农场成本价）\n\n'
        '【任务】第一步：推断 %d 年（下一自然年）玉米的供给（产量）、需求（饲用/深加工/进口）'
        '与供需格局；第二步：基于供需判断，预测%s该地区玉米价格。\n'
        '必须只输出一个 JSON 对象（不要输出其它文字）：\n'
        '{"supply_outlook":"下一年供需格局判断，60~120字，须引用上面产量与灾害事实",'
        '"production_outlook":"下一年产量推断，60~120字，说明增产/减产/持平及依据",'
        '"demand_outlook":"饲用/深加工/进口三大需求走向，60~120字",'
        '"region_view":"结合%s产区特征的一句话，30~60字",'
        '%s'
        '"trend":"未来一年走势一句话",'
        '"low_yuan_per_ton":整数,"high_yuan_per_ton":整数,'
        '"stages":[{"period":"阶段","range_yuan_per_jin":"x.xx~y.yy","text":"60字内"}],'
        '"farm_advice":"对本农场的售粮/存储建议，60~120字",'
        '"risks":["风险1","风险2","风险3"],'
        '"confidence":"高|中|低 之一，附一句话理由"}\n'
        '硬性要求：① 所有判断必须落在上面给出的价格/产量/灾害事实上；可补充你知识库内的'
        '公开常识（政策收储、国际行情、种植成本、宏观），但不得虚构具体数字的出处；'
        '② 区间须与近三年走势逻辑自洽且 low<high，单位元/吨（1 吨=2000 斤，'
        'x 元/吨 ÷ 2000 = 元/斤）；③ stages 给 2~4 个阶段，区间用元/斤；④ 用中文。%s'
        % (region_line, '\n'.join(year_lines), pkg_block, live_block,
           (latest.get('date') or '2025-11-19'), float(latest.get('avg_t') or 2318),
           (latest.get('note') or ''),
           float(farm['area_mu'] or 1.0),
           float(farm['yield_kg_per_mu'] or 600),
           (farm['price_yuan_per_kg'] or 2.4),
           round(float(farm['price_yuan_per_kg'] or 2.4) / 2, 2),
           base['forecast_year'], horizon, region, local_focus_key, local_rule))
    sys_prompt = ('你是农产品市场分析师，读者是种玉米的农民。'
                  '所有文字都要用通俗易懂的大白话：句子短，不打官腔，不用专业术语'
                  '（实在绕不开的词，后面用括号一句话解释），多打比方，直接说对农民'
                  '种地卖粮有什么影响。预测必须自洽、保守、给出区间而非单点，'
                  '明确区分"事实"与"推断"。')

    ok, res = s.llm.chat([{'role': 'system', 'content': sys_prompt},
                          {'role': 'user', 'content': prompt}],
                         temperature=0.4, timeout=120)
    _ai_log('market_forecast', '%d 年玉米价格预测（%s）' % (base['forecast_year'], region),
            prompt, ok, res, {'region': region, 'forecast_year': base['forecast_year']})
    if not ok:
        return jsonify({'ok': False, 'msg': str(res)}), 502

    parsed = LLMClient.extract_json(res['text'])
    if not isinstance(parsed, dict) or 'low_yuan_per_ton' not in parsed \
            or 'high_yuan_per_ton' not in parsed:
        return jsonify({'ok': False,
                        'msg': '大模型未返回约定 JSON（不硬凑结果，请重试一次）',
                        'raw': res['text'][:2000]}), 502

    try:
        low_t = float(parsed.get('low_yuan_per_ton'))
        high_t = float(parsed.get('high_yuan_per_ton'))
    except (TypeError, ValueError):
        return jsonify({'ok': False, 'msg': '预测区间字段不是数字', 'raw': res['text'][:2000]}), 502
    if low_t > high_t:
        low_t, high_t = high_t, low_t
    fc = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
          'region': region, 'forecast_year': base['forecast_year'],
          'llm': parsed, 'model': res.get('model') or '', 'elapsed': res.get('elapsed'),
          'low_yuan_per_ton': low_t, 'high_yuan_per_ton': high_t}
    trend_s = str(parsed.get('trend') or '—').strip().rstrip('。')
    advice_s = str(parsed.get('farm_advice') or '—').strip().rstrip('。')
    local_s = str(parsed.get('local_focus') or '').strip().rstrip('。')
    local_push = local_s[:140]
    if len(local_s) > 140:                    # 截到完整句，避免推送文案断在半句
        for sep in ('。', '；', ';'):
            idx = local_push.rfind(sep)
            if idx > 40:
                local_push = local_push[:idx + 1]
                break
    fc['push_text'] = (
        '【玉米价格预测·%s】%d 年预计 %g~%g 元/吨（约 %.2f~%.2f 元/斤）。走势：%s。%s'
        '建议：%s。' % (region, fc['forecast_year'], low_t, high_t,
                       low_t / 2000, high_t / 2000, trend_s[:80],
                       ('本地视角：%s' % local_push) if local_push else '',
                       advice_s[:120])
        + '（DeepSeek 结合近三年价格/产量/灾害基准推断，供参考）')
    with s.lock:
        s.price_forecast = fc
    s.push_state()
    return jsonify({'ok': True,
                    'forecast': {'ts': fc['ts'], 'region': fc['region'],
                                 'forecast_year': fc['forecast_year'],
                                 'low_yuan_per_ton': low_t, 'high_yuan_per_ton': high_t,
                                 'low_yuan_per_jin': round(low_t / 2000, 2),
                                 'high_yuan_per_jin': round(high_t / 2000, 2),
                                 'llm': parsed, 'model': fc['model'],
                                 'push_text': fc['push_text']},
                    'region_package': pkg,
                    'baseline': base,
                    'elapsed_s': res.get('elapsed')})


# ---------------- 今年收成预估（全因素研判，2026-11-22 新增） ----------------
# 用户要求"人为/自然/战争/市场等所有影响农产品价格的因素都要考虑"：
# 输出固定四类因素矩阵（自然因素 / 人为与政策 / 战争地缘 / 市场金融），
# 每条给方向（利多/利空/中性，从玉米价格即农户卖粮视角）与权重。
# 战争与地缘部分只做机制性研判（知识库公开事实），时效不确定的如实标注。
FACTOR_CATEGORIES = ('自然因素', '人为与政策', '战争地缘', '市场金融')
DIRECTION_BADGE = {'利多': 'badge-ok', '利空': 'badge-warn', '中性': 'badge-mute'}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


@ai_bp.route('/harvest/estimate', methods=['GET', 'POST'])
def harvest_estimate():
    """今年收成预估：本农场产量/收入推断 + 周口与全国当年产量 + 全因素价格矩阵。

    输入 = 农场快照（实时感知）+ 三年基准 + 周口精细包（地区在周口市域时）
          + 最近一次价格预测（衔接衔接）；GET 返回最近一次结果（重启后为空，
          历史可在 AI 留痕里看）。
    """
    s = _s()
    if request.method == 'GET':
        with s.lock:
            he = dict(s.harvest_estimate) if s.harvest_estimate else None
            pf = dict(s.price_forecast) if s.price_forecast else None
        fl = ({'year': pf['forecast_year'],
               'low_yuan_per_ton': pf['low_yuan_per_ton'],
               'high_yuan_per_ton': pf['high_yuan_per_ton'],
               'low_yuan_per_jin': pf['low_yuan_per_ton'] / 2000,
               'high_yuan_per_jin': pf['high_yuan_per_ton'] / 2000} if pf else None)
        if he:
            he['forecast_link'] = fl
        return jsonify({'ok': True, 'estimate': he})

    body = request.get_json(silent=True) or {}
    if not s.llm.ready():
        return jsonify({'ok': False,
                        'msg': '大模型接口未就绪：请在「AI 智能分析 → 大模型设置」'
                               '确认接口地址与 API Key'}), 400
    reg = _region_of(s, body.get('region'))
    region = _region_label(reg)
    pkg = market_mod.regional_package(reg['province'], reg['parent_city'], reg['city'])
    base = market_mod.history_baseline()
    this_year = base['forecast_year'] - 1          # 今年 = 预测年-1

    # 规则引擎产量公式（与决策损失模型同口径，可复算）——以公式结果为主，
    # DeepSeek 只做校验与补充，不得另拍一个数
    with s.lock:
        env_now = dict(s.env)
        pest_now = dict(s.pest)
    ctx0 = s.stage_ctx()
    formula = decision_mod.yield_estimate(env_now, pest_now, s.params,
                                          ctx0['stage'], ctx0['ranges'],
                                          float(_farm_price(s)['area_mu'] or 1.0))

    with s.lock:
        pf = dict(s.price_forecast) if s.price_forecast else None
    pf_line = ''
    if pf:
        pf_line = ('【已有价格预测（衔接用）】%s 年预计 %g~%g 元/吨（约 %.2f~%.2f 元/斤，%s）\n'
                   % (pf['forecast_year'], pf['low_yuan_per_ton'], pf['high_yuan_per_ton'],
                      pf['low_yuan_per_ton'] / 2000, pf['high_yuan_per_ton'] / 2000, pf['region']))

    year_lines = []
    for y in base['years']:
        if y.get('missing'):
            year_lines.append('%d 年：%s' % (y['year'], y['note']))
        else:
            year_lines.append(
                '%d 年：全国均价约 %g 元/吨；产量 %s 万吨（%s）；事件：%s'
                % (y['year'], y['avg_t'], y['output_wan_t'], y['output_note'], y['events']))
    if pkg:
        pkg_block = ('【%s】\n%s\n周口下辖：%s。\n'
                     % (pkg['title'], '\n'.join('· ' + f for f in pkg['facts']),
                        '/'.join(pkg['districts'])))
        region_hint = '预测主场景：周口市域，请用下方周口数据包做本地化推断'
    else:
        pkg_block = ''
        region_hint = '黄淮海夏玉米主产区，请结合产区常识做本地化推断'

    prompt = (
        '【今年】%d 年（当前自然年）\n'
        '【预测地区】%s（%s）\n'
        '%s'
        '【本农场实时快照（感知数据，可能是试验/演示状态，按所给数据如实估算）】\n'
        '%s\n'
        '【近三年基准（全国，公开资料概况）】\n%s\n'
        '【最新已知价格点】%s 全国均价约 %g 元/吨\n'
        '%s'
        '【规则引擎产量公式（可复算，以此为主）】\n'
        '%s\n'
        '逐项：%s\n'
        '第一步的本农场预估亩产必须直接采用上面的公式结果 est_kg（%.0f kg/亩）；'
        'income 收入测算也按这个数算。你可以补充公式没覆盖的因素（未来天气、'
        '管理措施），但只能写进 risks 与说明，不得改数字。\n'
        '【任务】三步走，输出一个 JSON 对象（不要输出其它文字）：\n'
        '第一步：本农场今年收成预估——按快照里的生育期与农情（墒情/虫口/PDI/分级/决策）'
        '推算到收获：单产潜力 → 病虫与墒情修正 → 预估亩产与总产；\n'
        '第二步：%s 当年（%d 年）产量与供需推断，以及全国当年产量推断；\n'
        '第三步：影响玉米价格的【全因素矩阵】——必须覆盖四大类，每类 2~4 条、'
        '共 8~12 条：自然因素（天气/灾害/单产）、人为与政策（收储/补贴/进口配额/'
        '种植成本/深加工产能/生猪产能）、战争地缘（国际冲突对化肥/能源/粮食贸易/'
        '航运的影响，用知识库内公开事实做机制性研判，时效不确定的写明'
        '"需以最新公开信息为准"，绝不虚构精确数字）、市场金融（国际粮价/汇率/能源价/'
        '期货资金/替代谷物）。每条给 direction（从玉米价格即农户卖粮视角：利多=推涨、'
        '利空=压价、中性）与 weight（高/中/低）。\n'
        'JSON 结构：\n'
        '{"farm_yield":{"est_yield_kg_per_mu":数字,"base_yield_kg_per_mu":数字(按生育期'
        '的潜力单产),"loss_pct":数字(合计损失百分数),"chain":"推断链60~120字",'
        '"factors":[{"name":"因子","note":"影响说明40字内"}]},'
        '"income":{"gross_yuan":数字(毛收入=亩产×粮价×面积),"cost_yuan_est":数字'
        '(种植成本估算,写明含地租/化肥/种子/农机),'
        '"note":"成本为估算值，口径60字内"},'
        '"region_outlook":"当年%s产量与供需推断80~150字",'
        '"national_outlook":"当年全国产量推断60~120字",'
        '"price_factors":[{"category":"自然因素|人为与政策|战争地缘|市场金融",'
        '"name":"因素名","direction":"利多|利空|中性","weight":"高|中|低",'
        '"note":"50字内"}],'
        '"advice":"售粮与农事建议60~120字",'
        '"risks":["风险1","风险2","风险3"],'
        '"confidence":"高|中|低 之一，附一句话理由"}\n'
        '硬性要求：① 农场数字必须从快照数据推算而来，周口/全国推断必须落在给出的'
        '基准与数据包事实上；② price_factors 四大类齐全、方向与权重不矛盾；'
        '③ 所有"估算/推断"字段在 note 或文案里如实标注是估算；④ 用中文。'
        % (this_year, region, region_hint, pkg_block, s.farm_snapshot(),
           '\n'.join(year_lines),
           (base.get('latest') or {}).get('date') or '2025-11-19',
           float((base.get('latest') or {}).get('avg_t') or 2318),
           pf_line,
           (formula['formula_text']),
           '\n'.join('· %s：%s（%s）' % (x['label'], x['value'], x['note'])
                     for x in formula['steps']),
           formula['est_kg'],
           ('周口' if pkg else region), this_year,
           ('周口' if pkg else region)))
    sys_prompt = ('你是农业经济分析师，读者是种玉米的农民。'
                  '所有文字都要用通俗易懂的大白话：句子短，不打官腔，不用专业术语'
                  '（实在绕不开的词，后面用括号一句话解释），多打比方，直接说对农民'
                  '种地、卖粮、挣钱有什么影响。分析必须自洽、保守，明确区分'
                  '"实测数据""公开事实"与"推断估算"，绝不编造精确数字的出处。')

    ok, res = s.llm.chat([{'role': 'system', 'content': sys_prompt},
                          {'role': 'user', 'content': prompt}],
                         temperature=0.4, timeout=120, max_tokens=4000)
    _ai_log('harvest', '%d 年收成预估（%s）' % (this_year, region), prompt, ok, res,
            {'region': region, 'has_pkg': bool(pkg)})
    if not ok:
        return jsonify({'ok': False, 'msg': str(res)}), 502
    parsed = LLMClient.extract_json(res['text'])
    if not isinstance(parsed, dict) or not isinstance(parsed.get('farm_yield'), dict):
        return jsonify({'ok': False,
                        'msg': '大模型未返回约定 JSON（不硬凑结果，请重试一次）',
                        'raw': res['text'][:2000]}), 502

    fy = parsed['farm_yield']
    est = _num(fy.get('est_yield_kg_per_mu'))
    if est is None:
        return jsonify({'ok': False, 'msg': '预估亩产字段不是数字',
                        'raw': res['text'][:2000]}), 502
    he = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
          'region': region, 'year': this_year, 'llm': parsed,
          'model': res.get('model') or '', 'has_pkg': bool(pkg),
          'est_yield_kg_per_mu': est, 'formula': formula}
    inc = parsed.get('income') if isinstance(parsed.get('income'), dict) else {}
    he['income'] = {k: _num(inc.get(k)) for k in ('gross_yuan', 'cost_yuan_est')}
    with s.lock:
        s.harvest_estimate = he
    s.push_state()
    return jsonify({'ok': True, 'estimate': {'ts': he['ts'], 'region': region,
                                             'year': this_year, 'llm': parsed,
                                             'model': he['model'], 'formula': formula,
                                             'forecast_link': ({
                                                 'year': pf['forecast_year'],
                                                 'low_yuan_per_ton': pf['low_yuan_per_ton'],
                                                 'high_yuan_per_ton': pf['high_yuan_per_ton'],
                                                 'low_yuan_per_jin': pf['low_yuan_per_ton'] / 2000,
                                                 'high_yuan_per_jin': pf['high_yuan_per_ton'] / 2000,
                                             } if pf else None)},
                    'elapsed_s': res.get('elapsed')})


@ai_bp.route('/market/forecast/push', methods=['POST'])
def market_forecast_push():
    """把最近一次价格预测推到 MQTT notify 通道（retain），并留痕。"""
    s = _s()
    with s.lock:
        fc = dict(s.price_forecast) if s.price_forecast else None
    if not fc:
        return jsonify({'ok': False, 'msg': '还没有生成过价格预测，请先生成一条'}), 400
    payload = {'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
               'type': 'price_forecast', 'kind': 'price_forecast',
               'suggest': fc['push_text'],
               'region': fc['region'], 'forecast_year': fc['forecast_year'],
               'low_yuan_per_ton': fc['low_yuan_per_ton'],
               'high_yuan_per_ton': fc['high_yuan_per_ton']}
    ok, info = s.bridge.publish(s.cfg['mqtt']['topics']['notify'], payload, qos=0, retain=True)
    s.store.add_mqtt({'ts': payload['timestamp'],
                      'topic': s.cfg['mqtt']['topics']['notify'], 'direction': 'out',
                      'qos': 0, 'retain': 1,
                      'payload': json.dumps(payload, ensure_ascii=False), 'parsed': True})
    s.store.add_ai_log({'ts': payload['timestamp'], 'kind': 'market_push',
                        'title': '价格预测已推送（%s %d 年）' % (fc['region'], fc['forecast_year']),
                        'prompt': '', 'response': fc['push_text'],
                        'status': 'ok' if ok else 'error',
                        'meta': {'region': fc['region'], 'topic': s.cfg['mqtt']['topics']['notify']}})
    s.push_state()
    return jsonify({'ok': bool(ok),
                    'msg': ('已推送到消息通道（%s）：%s' % (s.cfg['mqtt']['topics']['notify'], info))
                    if ok else '推送失败：%s' % info})


# ---------------- 处方：① 生成 ----------------
@ai_bp.route('/prescription', methods=['POST'])
def ai_prescription():
    """智能农情处方：大模型为主；不可用时规则引擎顶上（离线降级，流程不断）。"""
    s = _s()
    rule = s.build_prescription()
    safety = s.safety
    sys_prompt = (
        '你是玉米/小麦植保与农艺决策助手，负责把多源感知数据整理成结构化植保处方。必须遵守：'
        '① 分级 ≤1 优先物理诱杀，不推荐化学农药；② 土壤湿度 >75%% 禁止灌溉；'
        '③ 未来 6 小时有雨不喷药；④ 本周期用药上限 %d 次、两次喷药最小间隔 %d 小时；'
        '⑤ 只输出一个 JSON 处方，不要输出其它文字。'
        % (safety['spray_max_per_cycle'], safety['spray_min_interval_h']))
    user_prompt = (rule['prompt']
                   + '\n\n【规则引擎已算出的处方（供交叉校验）】\n'
                   + json.dumps(rule['prescription'], ensure_ascii=False, indent=2)
                   + '\n\n请输出一个 JSON 对象，包含 report（诊断报告）与 actions（可执行动作）两部分：\n'
                     '"report":{'
                     '"attention":"关注预防|常规管理|紧急处置 三选一",'
                     '"headline":{"crop":"作物名","stage":"生育期"},'
                     '"metrics":[{"label":"PDI","value":"31 分(低风险平稳)"}……],'
                     '"sections":[{"title":"墒情与水肥研判","tag":"精准补水","text":"……"},'
                     '{"title":"微气象×生育期耦合","tag":"","text":"……"},'
                     '{"title":"病虫害定量分流结论","tag":"","text":"……"}],'
                     '"guidance":"田间管理指导：一句话"}\n'
                     '"actions":[{"seq":1,"plan":"lamp|spray|water|none","target":"..",'
                     '"duration_s":0,"reason":".."}],"notes":[".."],"summary":"一句话结论"}\n'
                     '硬性要求：① metrics 5~6 条（PDI/墒情/空气湿度/气温/视觉分级等），数值一律取自上面'
                     '数据，绝不编造；② sections 3~4 节，每节 text 60~120 字，专业、可执行、结合生育期；'
                     '③ plan 只能取 lamp/spray/water/none，duration_s 为秒（可 null）。')
    ok, res = s.llm.chat([
        {'role': 'system', 'content': sys_prompt},
        {'role': 'user', 'content': user_prompt}], temperature=0.2)

    if not ok:
        shaped = rx_mod.rule_to_llm_shape(rule, s)
        _set_pending('rx', shaped, 'rule', 'rule-engine')
        _ai_log('rx', '智能农情处方（规则引擎降级）', user_prompt, True,
                {'text': '规则引擎已替代大模型生成处方（流程正常，可直接审批）。原因：%s' % res},
                {'degraded': True})
        return jsonify({'ok': True, 'degraded': True, 'source': 'rule',
                        'msg': '大模型不可用，已降级为规则引擎处方（可直接采纳）：%s' % res,
                        'prompt': user_prompt, 'rule': rule, 'llm': shaped,
                        'actions': _executable_actions(shaped),
                        'raw': '', 'json_ok': True, 'model': 'rule-engine', 'elapsed_s': 0})

    parsed = LLMClient.extract_json(res['text'])
    shaped = rx_mod.rule_to_llm_shape(rule, s)
    degraded = not isinstance(parsed, dict)
    if degraded:
        parsed = shaped
    else:
        parsed = dict(parsed)
        if not parsed.get('actions'):
            parsed['actions'] = shaped['actions']
        if not parsed.get('report'):
            parsed['report'] = shaped['report']
        parsed['source'] = 'llm'
    _set_pending('rx', parsed, 'llm' if not degraded else 'rule', res['model'], res['text'])
    _ai_log('rx', '智能农情处方', user_prompt, True, res, {'json_ok': not degraded})
    return jsonify({'ok': True, 'degraded': degraded, 'source': 'rule' if degraded else 'llm',
                    'msg': '大模型返回的 JSON 解析失败，已用规则引擎处方兜底（原文仍可查看）'
                    if degraded else '',
                    'prompt': user_prompt, 'rule': rule, 'llm': parsed,
                    'actions': _executable_actions(parsed),
                    'raw': res['text'], 'json_ok': not degraded,
                    'elapsed_s': res['elapsed'], 'model': res['model']})


# ---------------- 处方：② 采纳 / 不采纳（2026-11-17 替代原来的"LLM 审批 + 人工批准"） ----------------
@ai_bp.route('/decide', methods=['POST'])
def ai_decide():
    """对 AI 建议做最终决定。

    adopt：立即执行到仿真平台（红线仍由 execute_plan 兜底：感知异常、分级过低、
           雨窗喷药、用药次数与间隔），逐条返回执行结果；
    reject：只留档，不产生任何 MQTT 指令。
    原来的 LLM 审批（/review）与人工批准（/approve）已移除。
    """
    s = _s()
    body = request.get_json(silent=True) or {}
    decision = str(body.get('decision') or '').strip().lower()
    if decision not in ('adopt', 'reject'):
        return jsonify({'ok': False, 'code': 'BAD_DECISION',
                        'msg': 'decision 只能是 adopt（采纳）或 reject（不采纳）'}), 400

    note = str(body.get('note') or '')[:500]
    reviewer = str(body.get('reviewer') or '现场操作员')
    pend = _pending('rx')
    rx = body.get('prescription')
    if not isinstance(rx, dict):
        rx = pend.get('llm')
    if not isinstance(rx, dict):
        return jsonify({'ok': False, 'msg': '没有待决定的建议，请先生成一条'}), 400

    started = time.time()
    if decision == 'reject':
        s.store.add_ai_log({
            'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'kind': 'reject',
            'title': '建议不采纳', 'prompt': '',
            'response': json.dumps({'note': note, 'reviewer': reviewer,
                                    'rx_ts': pend.get('ts'), 'rx_source': pend.get('source')},
                                   ensure_ascii=False),
            'status': 'rejected',
            'meta': {'reviewer': reviewer, 'source': pend.get('source')}})
        with s.lock:
            s.ai_pending.pop('rx', None)
        s.push_state()
        s.log('[建议] 不采纳（%s）%s' % (reviewer, ('：' + note) if note else ''))
        return jsonify({'ok': True, 'decision': 'reject',
                        'msg': '已记录不采纳' + ('，理由：%s' % note if note else '')})

    # ---- 采纳：逐条执行 ----
    # 时长可由前端逐条覆盖：{"1": 300, "2": 900}（键是动作 seq）。
    # 用户"采用推荐"时前端把推荐值照样传过来，后端再按同一套区间钳一次。
    raw_ov = body.get('overrides')
    overrides = {}
    if isinstance(raw_ov, dict):
        for k, v in raw_ov.items():
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            if f > 0:
                overrides[str(k)] = f
    elif raw_ov not in (None, '', []):
        return jsonify({'ok': False, 'code': 'BAD_PARAM',
                        'msg': 'overrides 必须是 {seq: 秒} 的对象'}), 400

    results, ok_all = [], True
    for act in rx_mod.normalize_actions(rx):
        plan = str(act.get('plan') or 'none')
        seq = act.get('seq')
        if plan in ('', 'none'):
            results.append({'seq': seq, 'plan': plan, 'ok': True,
                            'msg': '不处置，无需执行', 'state': 'skip'})
            continue
        if plan not in ('lamp', 'spray', 'water'):
            results.append({'seq': seq, 'plan': plan, 'ok': False,
                            'msg': '未知方案 %s，已跳过' % plan, 'state': 'unknown'})
            ok_all = False
            continue
        # 优先级：前端覆盖值 > AI/规则给的值 > 该设备默认推荐值
        want = overrides.get(str(seq))
        if want is None:
            want = act.get('duration_s')
        dur, dur_note = _clamp_duration(plan, want, s)
        ok, info, _ = s.execute_plan(plan, dur, source='ai-adopt')
        if dur_note:
            info = '%s（%s）' % (info, dur_note)
        results.append({'seq': seq, 'plan': plan, 'ok': bool(ok), 'msg': info,
                        'duration_s': dur,
                        'requested_s': (int(round(float(want))) if want not in (None, '') else None),
                        'duration_note': dur_note,
                        'target': act.get('target'),
                        'state': 'sent' if ok else 'blocked'})
        if not ok:
            ok_all = False

    s.store.add_ai_log({
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'kind': 'adopt',
        'title': '建议采纳并执行', 'prompt': '',
        'response': json.dumps({'results': results, 'note': note, 'reviewer': reviewer,
                                'overrides': overrides}, ensure_ascii=False),
        'status': 'ok' if ok_all else 'partial',
        'meta': {'reviewer': reviewer, 'source': pend.get('source'),
                 'elapsed_s': round(time.time() - started, 2)}})
    with s.lock:
        s.ai_pending.pop('rx', None)
    s.push_state()

    sent = [r for r in results if r.get('state') == 'sent']
    failed = [r for r in results if not r.get('ok')]
    if failed and not sent:
        msg = '未执行：' + '；'.join(r['msg'] for r in failed)
    elif failed:
        msg = '已执行 %d 项，%d 项被拦截：%s' % (len(sent), len(failed),
                                              '；'.join(r['msg'] for r in failed))
    else:
        msg = '已采纳并下发 %d 项动作：%s' % (len(sent), '、'.join(
            '%s %s' % ({'water': '喷灌', 'lamp': '杀虫灯', 'spray': '喷药'}.get(r['plan'], r['plan']),
                       _hm(r.get('duration_s') or 0)) for r in sent))
    s.log('[建议] 采纳（%s）：%s' % (reviewer, msg))
    return jsonify({'ok': ok_all, 'decision': 'adopt', 'results': results, 'msg': msg}), (
        200 if ok_all else 409)


# ---------------- 处方：④ 下发 ----------------
@ai_bp.route('/execute', methods=['POST'])
def ai_execute():
    """把（已批准的）处方动作逐条经 MQTT 下发，规则 / 大模型处方共用同一执行链路。"""
    s = _s()
    body = request.get_json(silent=True) or {}
    rx = body.get('prescription')
    if not isinstance(rx, dict):
        rx = _pending('rx').get('llm')
    if not isinstance(rx, dict):
        return jsonify({'ok': False, 'msg': '没有可下发的处方'}), 400
    actions = rx_mod.normalize_actions(rx)
    if not actions:
        return jsonify({'ok': False, 'msg': '处方里没有动作项'}), 400
    results = []
    for act in actions:
        plan = str(act.get('plan') or '')
        if plan in ('', 'none'):
            results.append({'seq': act.get('seq'), 'ok': True, 'msg': '无需执行（none）'})
            continue
        if plan not in ('lamp', 'spray', 'water'):
            results.append({'seq': act.get('seq'), 'ok': False,
                            'msg': '未知方案 %s，已跳过' % plan})
            continue
        ok, info, _ = s.execute_plan(plan, act.get('duration_s'), source='ai-prescription')
        results.append({'seq': act.get('seq'), 'ok': bool(ok), 'msg': info})
    return jsonify({'ok': all(r['ok'] for r in results), 'results': results})


# ---------------- 留痕 / 待审批 ----------------
@ai_bp.route('/logs')
def ai_logs():
    s = _s()
    # 2026-11-17：带 page/size 走分页摘要（列表不再回 121KB 的完整 prompt）；
    # 不带参数保持旧结构，兼容已发布的前端。
    if 'page' in request.args or 'size' in request.args:
        try:
            page = int(request.args.get('page', 1))
            size = int(request.args.get('size', 20))
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'code': 'BAD_PARAM', 'msg': 'page/size 非法'}), 400
        return jsonify(dict(ok=True, **s.store.ai_logs_page(page, size)))
    return jsonify({'ok': True, 'logs': s.store.recent_ai(30)})


@ai_bp.route('/logs/<int:log_id>')
def ai_log_detail(log_id):
    row = _s().store.ai_log_detail(log_id)
    if not row:
        return jsonify({'ok': False, 'code': 'NOT_FOUND', 'msg': '记录不存在'}), 404
    return jsonify({'ok': True, 'log': row})


@ai_bp.route('/pending')
def ai_pending():
    pend = _pending('rx')
    if isinstance(pend.get('llm'), dict):
        pend = dict(pend, actions=_executable_actions(pend['llm']))
    return jsonify({'ok': True, 'rx': pend})


# ---------------- 拍照识别 → 针对性虫害处置方案（2026-11-24） ----------------
# 模型输出的 15 个英文类名 → 中文名 + 本地知识库（大模型不可用时兜底，前端也能直接用）
PEST_KB = {
    'grub': {
        'cn': '蛴螬（金龟子幼虫）', 'alias': '白土蚕、核桃虫',
        'damage': '体乳白弯曲呈「C」形，三对胸足发达，在土中啃食玉米种子与幼根，造成缺苗断垄。',
        'immediate': ['扒土查虫：在断苗周围 5~10 cm 深挖，找到幼虫确认虫口密度',
                      '缺苗率 >10% 的地块立即补种或点播补苗'],
        'chemical': ['播种前用辛硫磷颗粒剂或噻虫嗪种衣剂处理土壤',
                     '生长期可用辛硫磷乳油灌根，傍晚施药效果更好'],
        'agronomy': ['秋季深翻 25 cm 以上，把越冬幼虫翻到地表冻死',
                     '不施未腐熟有机肥（成虫喜在粪肥堆产卵），合理轮作'],
        'safety': ['辛硫磷见光易分解，必须傍晚或阴天施药', '地下害虫防治以播期处理为主，生长期用药成本高']},
    'mole cricket': {
        'cn': '蝼蛄', 'alias': '拉拉蛄、土狗子',
        'damage': '前足特化为开掘足，在表土钻隧道，咬食种子和根茎，地表常见虚土隧道。',
        'immediate': ['查看地表虚土隧道，确认活动区域', '结合灌水让蝼蛄上浮，集中处理'],
        'chemical': ['毒谷/毒饵诱杀：麦麸或谷子拌辛硫磷，傍晚撒于隧道口',
                     '种子用吡虫啉包衣'],
        'agronomy': ['秋季深翻破坏越冬虫道，清除田边杂草', '灯光诱杀成虫（蝼蛄趋光）'],
        'safety': ['毒饵要现配现用，注意人畜安全，施药后插警示牌']},
    'wireworm': {
        'cn': '金针虫', 'alias': '铁丝虫、黄针虫',
        'damage': '幼虫细长坚硬呈黄褐色针状，蛀入种子、根茎内部，造成枯心苗。',
        'immediate': ['拔枯心苗查虫，确认虫口密度', '重发田块准备补苗'],
        'chemical': ['种子包衣（吡虫啉/噻虫嗪）为主', '沟施辛硫磷颗粒剂'],
        'agronomy': ['避免连作，与双子叶作物轮作', '不施未腐熟有机肥，深翻晒垡'],
        'safety': ['包衣种子严禁人畜食用，播种时戴手套']},
    'white margined moth': {
        'cn': '白边地老虎', 'alias': '白边切根虫',
        'damage': '成虫前翅有明显白边，幼虫夜间出土咬断幼苗基部，白天潜伏土缝。',
        'immediate': ['清晨查断苗、扒土捕虫', '设置糖醋液或黑光灯诱杀成虫'],
        'chemical': ['低龄幼虫期用氯虫苯甲酰胺喷雾', '毒土法：药剂拌细土撒于根际'],
        'agronomy': ['清除田边杂草（成虫产卵场所）', '秋耕灭茬'],
        'safety': ['夜间施药注意个人防护', '药剂轮换使用，避免抗性']},
    'black cutworm': {
        'cn': '小地老虎', 'alias': '土蚕、地蚕、切根虫',
        'damage': '幼虫黑褐色，受惊卷缩成环，常将幼苗齐地面咬断拖入洞中。',
        'immediate': ['清晨查断苗、扒土捕虫', '糖醋液 + 黑光灯诱杀成虫'],
        'chemical': ['三龄前用氯虫苯甲酰胺或甲维盐喷雾', '毒饵诱杀（鲜草拌药）'],
        'agronomy': ['清除杂草、深翻晒垡压低越冬基数', '合理密植，避免徒长'],
        'safety': ['幼虫三龄后抗药性上升，要抓早期', '傍晚施药，兼顾人畜安全']},
    'large cutworm': {
        'cn': '大地老虎', 'alias': '大造桥虫',
        'damage': '体型较地老虎更大，食量大，一夜可咬断多株幼苗，多发生于低洼潮湿地块。',
        'immediate': ['清晨巡田，重点查低洼潮湿地块', '诱杀成虫（黑光灯、糖醋液）'],
        'chemical': ['幼龄期药剂防治（同小地老虎）', '根际撒毒土'],
        'agronomy': ['田间排水降湿，减少适生环境', '秋耕灭茬'],
        'safety': ['低洼地块施药注意排水作业安全']},
    'yellow cutworm': {
        'cn': '黄地老虎', 'alias': '黄地蚕',
        'damage': '幼虫黄褐色，危害方式与地老虎一致，春秋两季均有发生。',
        'immediate': ['苗期重点巡查，发现断苗立即处理', '诱杀成虫（黑光灯、糖醋液）'],
        'chemical': ['幼龄期药剂灌根或喷雾', '种子处理可减轻苗期危害'],
        'agronomy': ['秋耕灭茬压低越冬基数', '清除田边杂草'],
        'safety': ['春秋两季两次防治窗口不要错过']},
    'red spider': {
        'cn': '红蜘蛛（叶螨）', 'alias': '叶螨、火龙',
        'damage': '叶片出现密集黄白小点，翻叶背可见红色螨体与细丝网，高温干旱爆发快。',
        'immediate': ['翻查叶背确认螨量，点片发生时立即挑治', '清除田边虫源杂草'],
        'chemical': ['螺螨酯、联苯肼酯重点喷叶背', '严重时用阿维菌素轮换，避免连续同一种药'],
        'agronomy': ['适时灌溉降温增湿，抑制螨类繁殖', '避免偏施氮肥'],
        'safety': ['螨类易产生抗性，必须轮换药剂', '保护捕食螨等天敌，避免全田普杀']},
    'corn borer': {
        'cn': '玉米螟', 'alias': '钻心虫、玉米钻心虫',
        'damage': '幼虫钻蛀茎秆和穗轴，叶面排孔与蛀道明显，严重时折秆、穗腐。',
        'immediate': ['查心叶和穗部蛀孔、虫粪，统计百株虫量', '心叶末期是防治关键窗口'],
        'chemical': ['心叶末期撒颗粒剂（辛硫磷/毒死蜱颗粒）', '穗期防穗部钻蛀，用氯虫苯甲酰胺喷雾'],
        'agronomy': ['释放赤眼蜂（卵期寄生）', '秸秆粉碎或高温堆沤，灭越冬幼虫'],
        'safety': ['颗粒剂撒入心叶，避免扬撒到叶面', '赤眼蜂释放期禁用广谱杀虫剂']},
    'army worm': {
        'cn': '粘虫', 'alias': '行军虫、剃枝虫',
        'damage': '幼虫体侧有纵条纹，群集暴食叶片，可成群迁移，暴发时几天吃光叶片。',
        'immediate': ['三龄前是防治关键，立即查虫量', '挖沟阻断幼虫迁移（发虫带）'],
        'chemical': ['甲维盐或氯虫苯甲酰胺喷雾', '重点喷心叶和叶背'],
        'agronomy': ['糖醋液和黑光灯监测成虫迁入', '清除田间残株杂草，减少产卵场所'],
        'safety': ['粘虫迁飞性强，要联防联治', '三龄后耐药性明显增强']},
    'aphids': {
        'cn': '蚜虫', 'alias': '腻虫、蜜虫',
        'damage': '群集嫩叶和心叶吸汁，叶片卷曲发黄，分泌蜜露诱发煤污，还传播病毒病。',
        'immediate': ['查嫩叶背面蚜量，点片挑治', '剪除严重卷叶的植株'],
        'chemical': ['吡虫啉、噻虫嗪或啶虫脒喷雾，重点喷叶背', '有翅蚜迁飞期加密监测'],
        'agronomy': ['释放瓢虫、草蛉等天敌', '避免偏施氮肥造成徒长'],
        'safety': ['蚜虫抗性上升快，药剂要轮换', '花期避免喷药伤害授粉昆虫']},
    'Potosiabre vitarsis': {
        'cn': '白星花金龟', 'alias': '白星花金龟子',
        'damage': '成虫体表有白色星状斑点，啃食花丝、嫩穗和灌浆籽粒，造成缺粒秕粒。',
        'immediate': ['糖醋液诱杀成虫（趋甜性）', '查穗部啃食痕迹评估损失'],
        'chemical': ['成虫盛期喷高效氯氟氰菊酯', '避开授粉高峰时段施药'],
        'agronomy': ['清除腐烂果实、堆肥等成虫聚集源', '人工捕杀（成虫飞行慢）'],
        'safety': ['开花授粉期慎用杀虫剂，保护授粉']},
    'peach borer': {
        'cn': '桃蛀螟', 'alias': '桃蠹螟、豹纹蛾',
        'damage': '幼虫蛀入穗轴和籽粒，蛀孔外堆虫粪，常与玉米螟混发。',
        'immediate': ['查穗部蛀孔与虫粪', '清除田间残穗、秸秆'],
        'chemical': ['穗期喷药防蛀（与玉米螟同步）', '可用氯虫苯甲酰胺或甲维盐'],
        'agronomy': ['清除越冬场所（残穗、秸秆、落果）', '避免与桃、李等寄主作物邻作'],
        'safety': ['与玉米螟混发时按同一窗口防治，避免重复用药']},
    'bollworm': {
        'cn': '棉铃虫', 'alias': '钻桃虫、番茄蛀果夜蛾',
        'damage': '幼虫蛀食嫩穗、花丝和籽粒，蛀孔较大，一条幼虫可为害多个穗。',
        'immediate': ['性诱剂/黑光灯监测成虫，掌握产卵高峰', '查嫩穗蛀孔'],
        'chemical': ['卵孵化盛期至二龄前用药（氯虫苯甲酰胺、甲维盐）', '重点喷穗部和心叶'],
        'agronomy': ['清除残株、深翻灭蛹', '避免与棉花、番茄等寄主连片种植'],
        'safety': ['棉铃虫抗药性强，必须轮换机理不同的药剂', '严格遵守安全间隔期']},
    'fall armyworm': {
        'cn': '草地贪夜蛾', 'alias': '秋粘虫、贪夜蛾',
        'damage': '心叶被啃成窗孔状并堆积大量虫粪，头部有倒 Y 纹、末节四点呈方形排列。',
        'immediate': ['重点查心叶，掰开看幼虫和虫粪', '发现即报（迁飞性重大害虫）'],
        'chemical': ['低龄幼虫期用药最有效（甲维盐、氯虫苯甲酰胺、乙基多杀菌素）',
                     '心叶定向喷雾，傍晚施药'],
        'agronomy': ['性诱捕器监测迁入峰', '保护天敌（赤眼蜂、蠋蝽），轮作'],
        'safety': ['抗性风险高，同种药剂一季不超过 2 次', '按重大害虫要求上报，统一防治']},
}


@ai_bp.route('/pest-advice', methods=['POST'])
def ai_pest_advice():
    """针对「刚拍到的这只虫」生成处置方案。

    本机没有大模型接口时，仍返回本地知识库方案（source=kb），流程不断。
    """
    s = _s()
    body = request.get_json(silent=True) or {}
    cls = str(body.get('cls') or '').strip()
    cn = str(body.get('cn') or '').strip()
    kb = PEST_KB.get(cls) or {}
    if not cn:
        cn = kb.get('cn') or cls or '未知虫害'
    if not cls and not cn:
        return jsonify({'ok': False, 'code': 'BAD_PARAM', 'msg': '缺少虫害类别（cls/cn）'}), 400

    def _num(key, digits=1):
        v = body.get(key)
        try:
            return round(float(v), digits)
        except (TypeError, ValueError):
            return None

    conf = _num('conf', 3)
    area = _num('area_pct', 1)
    count = _num('count', 0)
    level = str(body.get('level') or '').strip()

    fact = ('虫害类别：%s（中文名：%s）' % (cls or cn, cn))
    if conf is not None:
        fact += '；置信度 %.1f%%' % (conf * 100 if conf <= 1 else conf)
    if count:
        fact += '；检出 %d 处' % count
    if area is not None:
        fact += '；叶面占比 %.1f%%' % area
    if level:
        fact += '；危害分级：%s' % level

    sys_prompt = ('你是玉米植保专家。用户从田间拍了一张照片，YOLO 模型识别出上述害虫，'
                  '请给出只针对这一种害虫的防治方案。必须遵守：① 只输出一个 JSON，不要输出其它文字；'
                  '② 药剂只写通用名并给出用量区间，不编造登记证号；③ 兼顾绿色防控，先物理/生物后化学；'
                  '④ 文字简洁可执行，每条不超过 40 字。')
    user_prompt = ('【识别结果】' + fact + '\n\n请输出 JSON：'
                   '{"name_cn":"该虫中文正名","alias":"别名（没有就空串）",'
                   '"damage":"危害特征一句话（40 字内）",'
                   '"immediate":["立即要做的 2~3 条"],'
                   '"chemical":["用药建议 1~3 条（药剂通用名 + 用量区间）"],'
                   '"agronomy":["农艺/生态措施 1~3 条"],'
                   '"safety":["安全与注意事项 1~2 条"]}')
    ok, res = s.llm.chat([{'role': 'system', 'content': sys_prompt},
                          {'role': 'user', 'content': user_prompt}], temperature=0.3)

    plan = None
    if ok:
        parsed = LLMClient.extract_json(res['text'])
        if isinstance(parsed, dict) and (parsed.get('chemical') or parsed.get('immediate')):
            plan = parsed
            plan['source'] = 'llm'
            plan['model'] = res.get('model')
            plan['elapsed_s'] = res.get('elapsed')
    if plan is None:
        plan = {
            'name_cn': kb.get('cn') or cn, 'alias': kb.get('alias') or '',
            'damage': kb.get('damage') or '该类别暂无本地知识库条目，请结合田间症状复核。',
            'immediate': kb.get('immediate') or ['人工复核识别结果，确认虫种与虫口密度'],
            'chemical': kb.get('chemical') or ['先物理防治，确认达防治指标后再用药'],
            'agronomy': kb.get('agronomy') or ['清除田边虫源，减少越冬基数'],
            'safety': kb.get('safety') or ['按农药标签用量与安全间隔期使用'],
            'source': 'kb', 'model': 'local-kb', 'elapsed_s': 0,
        }
        if ok:  # 大模型回了但 JSON 解析不了：保留原文供前端展开
            plan['raw'] = (res.get('text') or '')[:1500]
    for key in ('immediate', 'chemical', 'agronomy', 'safety'):
        v = plan.get(key)
        if isinstance(v, str):
            plan[key] = [v]
        elif not isinstance(v, list):
            plan[key] = []
    plan['cls'] = cls
    plan['conf'] = conf
    plan['area_pct'] = area
    plan['count'] = count
    plan['level'] = level
    _ai_log('pest', '虫害处置方案 · %s' % (plan.get('name_cn') or cn), fact, True,
            {'text': json.dumps(plan, ensure_ascii=False)}, {'cls': cls, 'source': plan.get('source')})
    return jsonify(dict(ok=True, **plan))

