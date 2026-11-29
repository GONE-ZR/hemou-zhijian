# -*- coding: utf-8 -*-
"""行情数据源适配槽（P2）。

目前行情分析靠人工粘贴资料。这里预留一个**真实数据源插槽**：
- provider = "manual"（默认）：不联网，界面继续粘贴资料；
- provider = "http"：GET 一个返回 JSON 的行情接口，把结果交给大模型研判。
  接口地址同样过 LLM 模块的 SSRF 白名单（http/https、禁止内网/环回）。

绝不编造价格：拿不到就返回 ok=False + 原因，由界面如实显示。
"""
import json
import re
import time
import urllib.request

from core.llm import _guard_url

MAX_BYTES = 200 * 1024          # 行情资料上限 200KB，防止把大文件塞进提示词


def configured(cfg):
    cfg = cfg or {}
    return str(cfg.get('provider') or 'manual') != 'manual' and bool(cfg.get('api_url'))


def describe(cfg):
    cfg = cfg or {}
    return {
        'provider': cfg.get('provider') or 'manual',
        'api_url': cfg.get('api_url') or '',
        'has_key': bool(cfg.get('api_key')),
        'crop': cfg.get('crop') or '玉米',
        'configured': configured(cfg),
        'timeout_s': int(cfg.get('timeout_s') or 10),
    }


def fetch(cfg, crop=None):
    """拉一次行情。返回 {ok, provider, data|msg, fetched_at}，失败不抛异常。"""
    cfg = cfg or {}
    provider = str(cfg.get('provider') or 'manual')
    if provider == 'manual':
        return {'ok': False, 'provider': 'manual', 'configured': False,
                'msg': '当前是手动粘贴模式：把行情资料贴到下面文本框即可'}
    url = str(cfg.get('api_url') or '').strip()
    if not url:
        return {'ok': False, 'provider': provider, 'configured': False,
                'msg': '未填写行情接口地址（config.json → market.api_url）'}
    ok, why = _guard_url(url, allow_local=False)
    if not ok:
        return {'ok': False, 'provider': provider, 'configured': True, 'msg': why}

    import urllib.request
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    key = str(cfg.get('api_key') or '')
    if key:
        req.add_header('Authorization', 'Bearer ' + key)
    try:
        with urllib.request.urlopen(req, timeout=float(cfg.get('timeout_s') or 10)) as resp:
            raw = resp.read(MAX_BYTES + 1)
    except Exception as e:                                   # noqa: BLE001
        return {'ok': False, 'provider': provider, 'configured': True,
                'msg': '行情接口请求失败：%s' % e}
    if len(raw) > MAX_BYTES:
        return {'ok': False, 'provider': provider, 'configured': True,
                'msg': '行情接口返回超过 %d KB，已拒绝（避免撑爆提示词）' % (MAX_BYTES // 1024)}
    text = raw.decode('utf-8', 'ignore')
    try:
        data = json.loads(text)
    except ValueError:
        data = text[:4000]
    return {'ok': True, 'provider': provider, 'configured': True,
            'crop': crop or cfg.get('crop') or '玉米',
            'data': data,
            'text': _to_text(data)[:6000],
            'fetched_at': time.strftime('%Y-%m-%d %H:%M:%S')}


def _to_text(data):
    if isinstance(data, str):
        return data
    try:
        return json.dumps(data, ensure_ascii=False, indent=1)
    except (TypeError, ValueError):
        return str(data)


# ---------------- 近三年基准（价格 / 产量 / 灾害与供需事件） ----------------
# 全部为**公开资料整理的概况值**：产量取国家统计局年度公告，价格取公开行情
# 报告（Mysteel 年报 / 农业农村部市场月报 / 地方粮食局季报 / 行业每日报价），
# 灾害与供需事件取当年公开报道。定位是给大模型做供需→价格研判的事实底座，
# 不是实时行情；界面须如实标注来源与局限，绝不冒充实测报价。
# 年份 key 固定收录，history_baseline() 按"今年-3 ~ 今年-1"动态取三年，
# 未收录的年份如实标 missing，不编造。
BASELINE_META = {
    2023: {
        'price': {'avg_t': 2700, 'low_t': 2507, 'high_t': 2884,
                  'trend': '高位回落：年初约 2884 元/吨，年末跌至约 2507 元/吨，全年累计跌约 13%'},
        'output_wan_t': 28884,
        'output_note': '国家统计局公告：玉米产量 28884 万吨，同比 +4.2%',
        'events': ('自然：7-8 月台风"杜苏芮"+"卡努"北上，东北低洼玉米田受淹，'
                   '海河流域特大洪水波及华北（河北受灾约 89 万公顷）；'
                   '人为：畜禽养殖盈利收缩、饲用需求偏弱，进口粮源维持高位。'),
    },
    2024: {
        'price': {'avg_t': 2300, 'low_t': 2090, 'high_t': 2500,
                  'trend': '全年弱势下行：开局约 2500 元/吨，年末跌至约 2090 元/吨，'
                           '累计跌约 8.8%，11 月曾至约 1996 元/吨（近四年低点）'},
        'output_wan_t': 29492,
        'output_note': '国家统计局公告：玉米产量 29492 万吨，同比 +2.1%，再创历史新高',
        'events': ('自然：7 月黄淮"旱涝急转"（6 月干旱→7 月暴雨），河南旱涝灾害'
                   '约占农作物受灾面积 70%，局部减产但全国整体丰产；'
                   '人为：生猪去产能、饲料需求疲软，进口玉米及替代谷物高位，'
                   '深加工开工不足——丰产叠加需求弱，价格承压全年。'),
    },
    2025: {
        'price': {'avg_t': 2250, 'low_t': 2100, 'high_t': 2320,
                  'trend': '先涨后落、年末企稳回升：一季度回升（2123→2263 元/吨），'
                           '7 月后回落，8 月产区约 2260 元/吨，11 月中旬全国均价约 2318 元/吨稳中偏强'},
        'output_wan_t': 30124,
        'output_note': '国家统计局公告（2025-12-12）：玉米产量 30124 万吨，同比 +2.1%',
        'events': ('自然：7 月湖北至河南驻马店一带极端高温干旱，北方主汛期汛情偏重、'
                   '台风生成与登陆个数偏多；'
                   '人为：玉米及替代谷物进口大幅下降，深加工效益改善、饲用需求企稳，'
                   '价格筑底回升。'),
    },
}
BASELINE_SOURCE = ('价格与事件为公开行情报告/当年公开报道整理的全国概况；产量为国家统计局'
                   '年度公告。均非实时行情，仅供趋势与供需研判参考。')
BASELINE_LATEST = {'date': '2025-11-19', 'avg_t': 2318,
                   'note': '全国玉米（饲料原料）均价约 2318 元/吨，稳中偏强'}


def history_baseline(now=None):
    """近三年（今年-3 ~ 今年-1）玉米基准：价格 / 产量 / 灾害与供需事件。

    返回 {years: [...], source_note, latest, forecast_year}；
    未收录年份如实标 missing，不编造。价格单位统一为元/吨。
    """
    now = now or time.localtime()
    this_year = now.tm_year
    years = []
    for y in range(this_year - 3, this_year):
        m = BASELINE_META.get(y)
        if not m:
            years.append({'year': y, 'missing': True,
                          'note': '暂未收录该年度基准（待官方数据发布后补入 market.py）'})
            continue
        p = m['price']
        years.append({'year': y, 'missing': False,
                      'avg_t': p['avg_t'], 'low_t': p['low_t'], 'high_t': p['high_t'],
                      'trend': p['trend'],
                      'output_wan_t': m['output_wan_t'], 'output_note': m['output_note'],
                      'events': m['events']})
    return {'years': years,
            'source_note': BASELINE_SOURCE,
            'latest': BASELINE_LATEST,
            'forecast_year': this_year + 1}


# ---------------- 周口市精细化数据包（预测主场景） ----------------
# 用户明确"主要针对河南省周口市这一片，其他地区也可以选，但周口要精细"：
# 所选地区落在周口市域内时，预测自动附加这份本地事实包（区县清单 / 秋粮与
# 玉米面积产量 / 本地深加工与港口物流），并要求大模型把判断修正到周口本地
# 视角。数字全部来自公开资料（周口市统计公报 / 官方报道），产区价格特征
# 只做定性描述，不编造区县级具体报价。
ZHOUKOU_DISTRICTS = ['川汇', '淮阳', '项城', '扶沟', '西华',
                     '商水', '沈丘', '郸城', '太康', '鹿邑']
ZHOUKOU_PACKAGE = {
    'city': '周口',
    'title': '周口市域精细化数据（公开资料整理）',
    'facts': [
        '地位：河南第一产粮大市，粮食总产连续 7 年稳定在 180 亿斤以上、稳居全省第一；秋粮以玉米为主体（约占 8 成）',
        '面积与产量：2025 年秋粮 963.53 万亩、总产 381.80 万吨（同比 +4.0%）；2024 年秋粮 966.45 万亩、总产 367.03 万吨（同比 -6.8%，其中玉米比上年减产 5.4%，主要受灾害影响）；2025 年玉米收获面积约 796 万亩',
        '本地深加工：益海嘉里（周口）生物科技年加工 100 万吨玉米项目 2024 年 9 月投产（果糖等），本地玉米需求显著增加；金丹乳酸（郸城，创业板上市）形成玉米—淀粉—乳酸—聚乳酸全产业链，玉米占其成本 30% 以上、本地采购',
        '物流：周口港为全国内河主要港口（约占全省港口货物吞吐量 85%），沙颍河航线直达长三角并可出海，粮食外运通道成熟',
        '单产提升：商水、淮阳、郸城等地建有玉米单产提升示范区（万亩示范方、滴灌设施）',
        '价格特征：周口为产区，本地收购价贴近本地深加工与贸易商挂牌价，通常略低于全国均价（产区贴水为定性常识，具体以当日当地挂牌为准）',
    ],
    'districts': ZHOUKOU_DISTRICTS,
    'source_note': '周口市 2024/2025 年国民经济和社会发展统计公报与公开报道整理',
}


def regional_package(province, parent_city, city):
    """所选地区落在周口市域内 → 返回周口精细包；其他地区返回 None。

    判定：上级市=周口，或（省份=河南/空 且 区县名在周口清单内）。
    重名区县靠省份约束规避，绝不给非周口地区套周口数据。
    """
    prov = str(province or '').strip()
    pc = str(parent_city or '').strip()
    ct = str(city or '').strip()
    if pc == '周口':
        return ZHOUKOU_PACKAGE
    if prov in ('河南', '') and ct in ZHOUKOU_DISTRICTS:
        return ZHOUKOU_PACKAGE
    return None


# ---------------- 玉米期货行情（公开接口，自动抓取） ----------------
# 说明：这是大商所玉米期货连续合约（C0），**不是现货收购价**；
# 用途是给价格预测补一个“当前市场温度 + 近三年真实走势”，不冒充现货。
SINA_FUT_QUOTE = 'https://hq.sinajs.cn/list=nf_C0'
SINA_FUT_KLINE = ('https://stock2.finance.sina.com.cn/futures/api/jsonp.php/'
                  'var%20_C0=/InnerFuturesNewService.getDailyKLine?symbol=C0')
_FUT_CACHE = {'ts': 0.0, 'data': None}
_FUT_TTL = 600


def _sina_get(url, timeout=10):
    req = urllib.request.Request(url, headers={
        'Referer': 'https://finance.sina.com.cn',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Accept': '*/*',
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def futures_snapshot(timeout=10):
    """自动抓取玉米期货连续合约：最新价 + 近三年年度均价/区间。

    失败时返回 ok=False 与原因，绝不编造；成功结果缓存 10 分钟。
    """
    now = time.time()
    if _FUT_CACHE['data'] and now - _FUT_CACHE['ts'] < _FUT_TTL:
        return _FUT_CACHE['data']
    out = {
        'ok': False,
        'source': '新浪财经 · 大商所玉米期货连续（C0）',
        'unit': '元/吨',
        'note': '期货价格不是现货收购价，仅作市场趋势参考',
        'latest': None,
        'years': [],
    }
    try:
        raw = _sina_get(SINA_FUT_QUOTE, timeout).decode('gbk', 'ignore')
        m = re.search(r'"(.*?)"', raw)
        parts = m.group(1).split(',') if m else []
        if len(parts) >= 18 and parts[8]:
            close = float(parts[8])
            prev = float(parts[10]) if parts[10] else None
            out['latest'] = {
                'date': parts[17],
                'close': close,
                'prev_close': prev,
                'change_pct': round((close - prev) / prev * 100, 2) if prev else None,
            }
            out['ok'] = True
    except Exception as e:                                   # noqa: BLE001
        out['msg'] = '期货最新价获取失败：%s' % str(e)[:120]
    try:
        text = _sina_get(SINA_FUT_KLINE, timeout).decode('utf-8', 'ignore')
        m = re.search(r'=\((.*)\);', text, re.S)
        rows = json.loads(m.group(1)) if m else []
        this_year = time.localtime().tm_year
        years = []
        for y in range(this_year - 2, this_year + 1):
            vals = [float(x['c']) for x in rows
                    if str(x.get('d') or '').startswith(str(y)) and x.get('c')]
            if vals:
                years.append({'year': y, 'avg_t': round(sum(vals) / len(vals), 1),
                              'low_t': round(min(vals), 1), 'high_t': round(max(vals), 1),
                              'days': len(vals)})
        out['years'] = years
        if years and not out['latest']:
            last = next((x for x in reversed(rows) if x.get('c')), None)
            if last:
                out['latest'] = {'date': last.get('d'), 'close': float(last['c']),
                                 'prev_close': None, 'change_pct': None}
        if years:
            out['ok'] = True
    except Exception as e:                                   # noqa: BLE001
        out.setdefault('msg', '期货历史获取失败：%s' % str(e)[:120])
    out['fetched_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
    if out['ok']:
        _FUT_CACHE['ts'] = now
        _FUT_CACHE['data'] = out
    return out
