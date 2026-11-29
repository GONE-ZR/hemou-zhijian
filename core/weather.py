# -*- coding: utf-8 -*-
"""天气接入（免费源，不需要 API Key）。

给谁用：
    - 网页「天气与农事」页：看未来几天天气、未来 24/48 小时雨量；
    - DeepSeek 农事建议：把天气预报 + 当前环境/虫情/生育期一起交给大模型，
      让它回答「明天能不能打药、什么时候浇地」。

数据源（都实测过，全部免费）：
    1. 中国天气网官方 d1 接口 —— 当前实况（温度/湿度/风/近 24 小时降水/AQI）；
    2. 中国天气网 7 天页面 —— 逐日天气类型/最高最低/风向风力；
    3. t.weather.itboy.net（中国天气网数据）—— 15 天逐日预报（被限流时自动跳过）；
    4. wttr.in —— 未来 3 天每 3 小时降水 mm，用来算 24/48 小时累计雨量。
       wttr 对中国小城市定位不够准，结果只作「参考雨量」并如实标注。

可靠性设计：
    - 三个源并行取，任何一个挂了都不影响其它；
    - 结果写 data/weather_cache.json，默认 30 分钟有效；
    - 全部取不到时回退上一次缓存，并标 stale=True（界面会显示「缓存」）；
    - 刷新走后台线程，页面请求不卡在网络上。
"""
import datetime
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if getattr(sys, 'frozen', False):
    # 打包态模块在 _internal 里，缓存必须落到 exe 同级的 data/
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
CACHE_PATH = os.path.join(BASE_DIR, 'data', 'weather_cache.json')

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120 Safari/537.36')

# 城市表：中国天气网城市码 + wttr.in 用的拼音（拼音只用来查参考雨量）。
# 城市码逐个用官方 d1 接口核对过（返回的 city 字段就是该市）。
HENAN_CITIES = [
    ('郑州', '101180101', 'Zhengzhou'),
    ('开封', '101180801', 'Kaifeng'),
    ('洛阳', '101180901', 'Luoyang'),
    ('平顶山', '101180501', 'Pingdingshan'),
    ('安阳', '101180201', 'Anyang'),
    ('鹤壁', '101181201', 'Hebi'),
    ('新乡', '101180301', 'Xinxiang'),
    ('焦作', '101181101', 'Jiaozuo'),
    ('濮阳', '101181301', 'Puyang'),
    ('许昌', '101180401', 'Xuchang'),
    ('漯河', '101181501', 'Luohe'),
    ('三门峡', '101181701', 'Sanmenxia'),
    ('南阳', '101180701', 'Nanyang'),
    ('商丘', '101181001', 'Shangqiu'),
    ('信阳', '101180601', 'Xinyang'),
    ('周口', '101181401', 'Zhoukou'),
    ('驻马店', '101181601', 'Zhumadian'),
    ('济源', '101181801', 'Jiyuan'),
]

CAPITAL_CITIES = [
    ('北京', '101010100', 'Beijing'),
    ('上海', '101020100', 'Shanghai'),
    ('天津', '101030100', 'Tianjin'),
    ('重庆', '101040100', 'Chongqing'),
    ('哈尔滨', '101050101', 'Harbin'),
    ('长春', '101060101', 'Changchun'),
    ('沈阳', '101070101', 'Shenyang'),
    ('呼和浩特', '101080101', 'Hohhot'),
    ('石家庄', '101090101', 'Shijiazhuang'),
    ('太原', '101100101', 'Taiyuan'),
    ('西安', '101110101', "Xi'an"),
    ('济南', '101120101', 'Jinan'),
    ('乌鲁木齐', '101130101', 'Urumqi'),
    ('拉萨', '101140101', 'Lhasa'),
    ('西宁', '101150101', 'Xining'),
    ('兰州', '101160101', 'Lanzhou'),
    ('银川', '101170101', 'Yinchuan'),
    ('南京', '101190101', 'Nanjing'),
    ('武汉', '101200101', 'Wuhan'),
    ('杭州', '101210101', 'Hangzhou'),
    ('合肥', '101220101', 'Hefei'),
    ('福州', '101230101', 'Fuzhou'),
    ('南昌', '101240101', 'Nanchang'),
    ('长沙', '101250101', 'Changsha'),
    ('贵阳', '101260101', 'Guiyang'),
    ('成都', '101270101', 'Chengdu'),
    ('广州', '101280101', 'Guangzhou'),
    ('昆明', '101290101', 'Kunming'),
    ('南宁', '101300101', 'Nanning'),
    ('海口', '101310101', 'Haikou'),
]

_CITY_ROWS = [(n, c, p, '河南') for n, c, p in HENAN_CITIES] + \
             [(n, c, p, '省会/直辖市') for n, c, p in CAPITAL_CITIES]

CITY_BY_NAME = {}
CITY_BY_CODE = {}
for _n, _c, _p, _prov in _CITY_ROWS:
    CITY_BY_NAME.setdefault(_n, {'name': _n, 'code': _c, 'pinyin': _p, 'province': _prov,
                                 'parent_city': ''})
    CITY_BY_CODE[_c] = {'name': _n, 'code': _c, 'pinyin': _p, 'province': _prov,
                        'parent_city': ''}

# ---------------- 区县表（河南 18 地市） ----------------
# core/henan_districts.json 由 tools/gen_henan_districts.py 从中国天气网 city.js 生成：
#   {"周口": {"pinyin": "Zhoukou", "districts": [["周口","101181401"], ["商水","101181406"], ...]}}
# 区县用的是同一套 9 位城市码，官方 7 天页与 d1 实况都支持（商水 101181406 = 商水天气）。
# wttr.in 不认小地名，所以区县的参考雨量沿用所属地市的拼音，页面上会标“参考（所属市）”。
_DISTRICTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               'henan_districts.json')
CITY_DISTRICTS = {}          # 地市名 → [{'name','code'}]（第一项是“整个市”）
DISTRICT_ROWS = []           # [(区县名, 城市码, 地市名, 地市拼音)]
try:
    with open(_DISTRICTS_PATH, encoding='utf-8') as _f:
        for _city, _info in (json.load(_f) or {}).items():
            _rows = [{'name': n, 'code': c} for n, c in (_info.get('districts') or [])]
            if not _rows:
                continue
            CITY_DISTRICTS[_city] = _rows
            for _r in _rows:
                DISTRICT_ROWS.append((_r['name'], _r['code'], _city,
                                      _info.get('pinyin') or ''))
except Exception as _e:      # 表缺失不影响市级功能
    CITY_DISTRICTS, DISTRICT_ROWS = {}, []

_OWNER = {r[1]: r for r in DISTRICT_ROWS}      # code → (区县名, 码, 地市, 地市拼音)
_DISTRICT_NAME_INDEX = {}                      # 区县名 → [(名,码,地市,拼音)]，用于重名判断
for _r in DISTRICT_ROWS:
    _DISTRICT_NAME_INDEX.setdefault(_r[0], []).append(_r)
for _name, _code, _city, _py in DISTRICT_ROWS:
    CITY_BY_CODE.setdefault(_code, {'name': _name, 'code': _code, 'pinyin': _py,
                                    'province': '河南', 'parent_city': _city})
    # 区县名单独登记（重名的由 set_location 要求填城市码）
    CITY_BY_NAME.setdefault(_name, {'name': _name, 'code': _code, 'pinyin': _py,
                                    'province': '河南', 'parent_city': _city})

DEFAULTS = {
    'enabled': True,
    'city': '郑州',
    'city_code': '101180101',
    'pinyin': 'Zhengzhou',
    'province': '河南',
    'parent_city': '',        # 选了区县时填所属地市（如 商水 → 周口）
    'days': 7,               # 页面/提示词里展示几天（源最多给 15 天）
    'cache_min': 30,         # 缓存有效分钟数
    'timeout_s': 12,         # 单个源超时
    'use_wttr': True,        # 是否用 wttr.in 补参考雨量
    'feed_rain_forecast': True,   # 是否把未来 24h 雨量写进 env.rain_forecast
}

# 天气类型 → 雨量估算（mm）。没有 wttr 实际雨量时的兜底，界面会标“估算”。
_RAIN_EST = [
    ('特大暴雨', 120), ('大暴雨到特大暴雨', 100), ('暴雨到大暴雨', 60),
    ('大到暴雨', 35), ('中到大雨', 15), ('小到中雨', 6),
    ('大暴雨', 80), ('暴雨', 50), ('大雨', 25), ('中雨', 10), ('小雨', 2),
    ('雷阵雨', 8), ('阵雨', 2), ('冻雨', 5), ('雨夹雪', 5),
    ('暴雪', 10), ('大到暴雪', 8), ('中到大雪', 4), ('小到中雪', 2),
    ('大雪', 6), ('中雪', 3), ('小雪', 1), ('阵雪', 2),
]
_RAIN_HINT = ('雨', '雪', '雷', '冰雹')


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
        f = float(v)
        return f if f == f else None      # 排除 NaN
    except (TypeError, ValueError):
        return None


def _int_in(text):
    """从「高温 11℃」「3-4级」这类文本里取第一个整数。"""
    m = re.search(r'-?\d+', str(text or ''))
    return int(m.group(0)) if m else None


def _wind_max(text):
    """「3-4级」→ 4；「<3级」→ 3；拿不到返回 None。"""
    nums = re.findall(r'\d+', str(text or ''))
    return max(int(x) for x in nums) if nums else None


def rain_estimate(weather_type):
    """按天气类型估雨量（mm）。只用于没有实际雨量时的兜底。"""
    t = str(weather_type or '')
    if not any(h in t for h in _RAIN_HINT):
        return 0.0
    for key, mm in _RAIN_EST:
        if key in t:
            return float(mm)
    return 1.0


def _http(url, timeout=12, referer=None):
    headers = {'User-Agent': UA, 'Accept': '*/*'}
    if referer:
        headers['Referer'] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    for enc in ('utf-8', 'gbk', 'latin-1'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'replace')


def _extract_code(text):
    """从城市码或天气网链接里抠出 9 位城市码。"""
    m = re.search(r'(10\d{7})', str(text or ''))
    return m.group(1) if m else None


def city_options():
    """界面城市选择列表（河南在前，且带区县；省会/直辖市只到市级）。"""
    groups = [{'group': '河南', 'items': []}, {'group': '省会/直辖市', 'items': []}]
    seen = set()
    for name, code, pinyin, prov in _CITY_ROWS:
        if code in seen:
            continue
        seen.add(code)
        item = {'name': name, 'code': code, 'pinyin': pinyin, 'province': prov}
        if prov == '河南':
            # districts 第一项就是“整个市”（码相同），前端据此做两级下拉
            item['districts'] = CITY_DISTRICTS.get(name) or [
                {'name': name, 'code': code}]
            groups[0]['items'].append(item)
        else:
            groups[1]['items'].append(item)
    return groups


class WeatherService:
    def __init__(self, cfg=None, log=None):
        self.cfg = dict(DEFAULTS)
        self.cfg.update({k: v for k, v in (cfg or {}).items() if v is not None})
        self.log = log or (lambda msg: None)
        self._lock = threading.RLock()
        self._fetch_lock = threading.Lock()
        self._inflight = False
        self._payload = None
        self._fetched_at = 0.0
        self._last_error = ''
        self._last_attempt = 0.0
        self._load_cache()

    # ---------------- 位置 ----------------
    def location(self):
        return {
            'city': self.cfg.get('city'),
            'city_code': self.cfg.get('city_code'),
            'pinyin': self.cfg.get('pinyin') or '',
            'province': self.cfg.get('province') or '',
            'parent_city': self.cfg.get('parent_city') or '',
            'enabled': bool(self.cfg.get('enabled', True)),
        }

    def set_location(self, city=None, code=None, pinyin=None):
        """用户选城市/区县。返回 (ok, msg, location)。

        优先级：城市码 > 城市名 > 区县名。
        区县名有重名（比如多个市都有「城关」），重名时要求填城市码，不瞎猜。
        """
        raw_city = str(city or '').strip()
        raw_code = _extract_code(code) or _extract_code(raw_city)
        if not raw_city and not raw_code:
            return False, '请填城市名，或贴中国天气网的城市码 / 链接', self.location()

        name = re.sub(r'(市|地区|自治州|盟|县|区)$', '', raw_city) if raw_city else ''
        hit = None
        ambiguous = []
        if raw_code:
            hit = CITY_BY_CODE.get(raw_code)
        if not hit and name:
            hit = CITY_BY_NAME.get(name)
            # 区县重名（多个市都有同名区县）：只接受城市码，不瞎猜
            if hit and hit.get('parent_city'):
                same = _DISTRICT_NAME_INDEX.get(name) or []
                if len(same) > 1:
                    ambiguous, hit = same, None
        if hit:
            parent = hit.get('parent_city') or ''
            self.cfg.update({'city': hit['name'], 'city_code': hit['code'],
                             'pinyin': hit['pinyin'], 'province': hit['province'],
                             'parent_city': parent})
            changed = True
            msg = '已切换天气城市：%s' % self.cfg['city']
            if parent:
                msg = '已切换到区县：%s · %s' % (parent, self.cfg['city'])
        else:
            if not raw_code:
                if ambiguous:
                    return False, ('「%s」有重名，请填城市码区分：%s'
                                   % (name, '；'.join('%s %s' % (r[2], r[1])
                                                      for r in ambiguous))), self.location()
                return False, ('没在常用城市表里找到「%s」。请再填一个中国天气网城市码'
                               '（在 weather.com.cn 搜城市/区县，地址栏里的 9 位数字，'
                               '如商水 101181406）'
                               % (name or raw_city)), self.location()
            self.cfg.update({'city': name or ('城市码 ' + raw_code),
                             'city_code': raw_code,
                             'pinyin': str(pinyin or '').strip(),
                             'province': '自定义', 'parent_city': ''})
            changed = True
            msg = '已切换天气城市：%s' % self.cfg['city']
        if changed:
            # 换城市后旧缓存不能顶着新城市名显示（会张冠李戴）
            with self._lock:
                self._payload = None
                self._fetched_at = 0.0
                self._last_error = ''
        return True, msg, self.location()

    # ---------------- 缓存 ----------------
    def _load_cache(self):
        try:
            with open(CACHE_PATH, encoding='utf-8') as f:
                obj = json.load(f) or {}
        except Exception:
            return
        payload = obj.get('payload') or {}
        if not isinstance(payload, dict):
            return
        if payload.get('city_code') != self.cfg.get('city_code'):
            return          # 换了城市，旧缓存不能冒充新城市
        self._payload = payload
        self._fetched_at = float(obj.get('fetched_at') or 0)

    def _save_cache(self):
        try:
            os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
            tmp = CACHE_PATH + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'fetched_at': self._fetched_at, 'payload': self._payload},
                          f, ensure_ascii=False, indent=1)
            os.replace(tmp, CACHE_PATH)
        except Exception as e:
            self.log('[天气] 缓存写入失败: %s' % e)

    # ---------------- 取数 ----------------
    def _d1(self, code, timeout):
        """官方实况 + 今日高低温。两次小请求，任一成功都有用。"""
        base = 'http://d1.weather.com.cn/weather_index/%s.html' % code
        now, today = {}, {}
        try:
            text = _http(base, timeout, referer='http://www.weather.com.cn/')
            m = re.search(r'var dataSK\s*=\s*(\{.*?\});', text, re.S)
            if m:
                sk = json.loads(m.group(1))
                now = {
                    'temp': _num(sk.get('temp')),
                    'humidity': _num(str(sk.get('SD') or sk.get('sd') or '').replace('%', '')),
                    'weather': sk.get('weather') or '',
                    'wind': '%s %s' % (sk.get('WD') or '', sk.get('WS') or ''),
                    'rain': _num(sk.get('rain')),
                    'rain_24h': _num(sk.get('rain24h')),
                    'aqi': _int_in(sk.get('aqi')),
                    'obs_time': sk.get('time') or '',
                }
            dz = re.search(r'var cityDZ\s*=\s*(\{.*?\});', text, re.S)
            if dz:
                wi = (json.loads(dz.group(1)) or {}).get('weatherinfo') or {}
                t, tn = _int_in(wi.get('temp')), _int_in(wi.get('tempn'))
                # 官方 cityDZ 的 temp 有时是占位 999，不当真
                if t is not None and t >= 900:
                    t = None
                today = {'high': t, 'low': tn, 'type': wi.get('weather') or '',
                         'wind': '%s %s' % (wi.get('wd') or '', wi.get('ws') or '')}
        except Exception as e:
            self._last_error = '实况源: %s' % str(e)[:120]
        try:
            text = _http('http://d1.weather.com.cn/dingzhi/%s.html' % code, timeout,
                         referer='http://www.weather.com.cn/')
            m = re.search(r'=\s*(\{.*?\});', text, re.S)
            if m:
                wi = (json.loads(m.group(1)) or {}).get('weatherinfo') or {}
                hi, lo = _int_in(wi.get('temp')), _int_in(wi.get('tempn'))
                if hi is not None:
                    today['high'] = hi
                if lo is not None:
                    today['low'] = lo
                if wi.get('weather'):
                    today['type'] = wi.get('weather')
                if wi.get('wd') or wi.get('ws'):
                    today['wind'] = '%s %s' % (wi.get('wd') or '', wi.get('ws') or '')
        except Exception as exc:
            _log_swallowed(self, 'core/weather.py:420', exc)
        return now, today

    def _official_7d(self, code, timeout):
        """中国天气网 7 天页面。返回 [{date, week, type, high, low, wind}]。"""
        text = _http('http://www.weather.com.cn/weather/%s.shtml' % code, timeout)
        m = re.search(r'<ul class="t clearfix">(.*?)</ul>', text, re.S)
        if not m:
            raise RuntimeError('7 天页面结构变了（找不到逐日列表）')
        items = re.findall(r'<li[^>]*>(.*?)</li>', m.group(1), re.S)
        today = datetime.date.today()
        out = []
        for i, it in enumerate(items[:7]):
            wea = re.search(r'<p[^>]*class="wea"[^>]*>([^<]*)</p>', it)
            title = re.search(r'<p[^>]*title="([^"]*)"[^>]*class="wea"', it)
            tem = re.search(r'<p class="tem">(.*?)</p>', it, re.S)
            win = re.search(r'<p class="win">(.*?)</p>', it, re.S)
            h1 = re.search(r'<h1>(.*?)</h1>', it, re.S)
            temps = re.findall(r'(-?\d+)\s*℃', tem.group(1) if tem else '')
            highs = [int(x) for x in temps]
            direction = ''
            if win:
                raw = win.group(1)
                dirs = re.findall(r'title="([^"]*风)"', raw)
                direction = '/'.join(dict.fromkeys(dirs))
                # 「<3级」里的尖括号会被标签正则误吞，这里直接在原文里找“x级 / x-y级”
                lvls = re.findall(r'(?:<\s*)?\d+(?:\s*-\s*\d+)?\s*级', raw)
                lvls = [re.sub(r'\s+', '', x) for x in lvls]
                level = '转'.join(dict.fromkeys(lvls))
                wind = ('%s %s' % (direction, level)).strip()
            else:
                wind = ''
            d = today + datetime.timedelta(days=i)
            label = re.sub(r'<[^>]+>', '', h1.group(1)).strip() if h1 else ''
            out.append({
                'date': d.strftime('%Y-%m-%d'),
                'week': label or ('今天' if i == 0 else d.strftime('%m-%d')),
                'type': (wea.group(1).strip() if wea else '') or (title.group(1) if title else ''),
                'high': max(highs) if highs else None,
                'low': min(highs) if len(highs) > 1 else (None if i == 0 else (highs[0] if highs else None)),
                'wind': wind,
            })
        # 今天这条只有低温（页面就这么写的），高低温交给 _d1 的 dingzhi 补
        return out

    def _itboy(self, code, timeout):
        """itboy 15 天 JSON。返回 [{date, week, type, high, low, wind, sunrise, sunset}]。"""
        j = json.loads(_http('http://t.weather.itboy.net/api/weather/city/%s' % code, timeout))
        data = j.get('data') or {}
        out = []
        for x in data.get('forecast') or []:
            out.append({
                'date': x.get('ymd') or '',
                'week': x.get('week') or '',
                'type': x.get('type') or '',
                'high': _int_in(x.get('high')),
                'low': _int_in(x.get('low')),
                'wind': '%s %s' % (x.get('fx') or '', x.get('fl') or ''),
                'sunrise': x.get('sunrise') or '',
                'sunset': x.get('sunset') or '',
                'aqi': _int_in(x.get('aqi')),
                'notice': x.get('notice') or '',
            })
        if not out:
            raise RuntimeError('itboy 没返回逐日预报')
        return out, (j.get('cityInfo') or {}).get('city') or ''

    def _wttr(self, pinyin, timeout):
        """wttr.in 3 天、每 3 小时降水。返回 {date: {rain_mm, blocks:[(dt,mm,pop)]}}。"""
        if not pinyin:
            raise RuntimeError('这个城市没有拼音，跳过参考雨量')
        url = 'https://wttr.in/%s?format=j1' % urllib.parse.quote(pinyin)
        j = json.loads(_http(url, timeout))
        days = {}
        for d in j.get('weather') or []:
            date = d.get('date') or ''
            blocks = []
            for h in d.get('hourly') or []:
                hh = _int_in(h.get('time'))
                if hh is None:
                    continue
                dt = datetime.datetime.strptime(date, '%Y-%m-%d') + datetime.timedelta(
                    hours=int(hh) // 100)
                blocks.append((dt, _num(h.get('precipMM')) or 0.0,
                               _num(h.get('chanceofrain'))))
            days[date] = {'rain_mm': round(sum(b[1] for b in blocks), 1), 'blocks': blocks}
        area = (j.get('nearest_area') or [{}])[0]
        area_name = ((area.get('areaName') or [{}])[0].get('value') or '')
        if not days:
            raise RuntimeError('wttr 没返回逐日预报')
        return days, area_name

    # ---------------- 刷新 ----------------
    def refresh(self, force=False):
        """真正去网上取一遍。并发三路，失败互不影响。"""
        if not self.cfg.get('enabled', True):
            return self.snapshot(fetch=False)
        now = time.time()
        if not force and self._payload is not None and \
                now - self._fetched_at < self._fresh_s():
            return self.snapshot(fetch=False)
        if not self._fetch_lock.acquire(blocking=False):
            return self.snapshot(fetch=False)     # 已有线程在取，直接用现有的
        try:
            timeout = float(self.cfg.get('timeout_s') or 12)
            code = str(self.cfg.get('city_code') or '')
            pinyin = str(self.cfg.get('pinyin') or '')
            notes = []
            d1_now, d1_today, off7, it15, it_city, wttr_days, wttr_area = {}, {}, [], [], '', {}, ''
            with ThreadPoolExecutor(max_workers=4) as ex:
                f_d1 = ex.submit(self._d1, code, timeout)
                f_off = ex.submit(self._official_7d, code, timeout)
                f_it = ex.submit(self._itboy, code, min(timeout, 10))
                f_wt = ex.submit(self._wttr, pinyin, max(timeout, 15)) \
                    if self.cfg.get('use_wttr', True) else None
                try:
                    d1_now, d1_today = f_d1.result()
                except Exception as e:
                    notes.append('实况源失败：%s' % str(e)[:100])
                try:
                    off7 = f_off.result()
                except Exception as e:
                    notes.append('官方 7 天失败：%s' % str(e)[:100])
                try:
                    it15, it_city = f_it.result()
                except Exception as e:
                    notes.append('15 天源失败：%s' % str(e)[:100])
                if f_wt is not None:
                    try:
                        wttr_days, wttr_area = f_wt.result()
                    except Exception as e:
                        notes.append('参考雨量失败：%s' % str(e)[:100])

            payload = self._merge(now, d1_now, d1_today, off7, it15, it_city,
                                  wttr_days, wttr_area, notes)
            with self._lock:
                self._payload = payload
                self._fetched_at = now
                self._last_error = ''
                self._save_cache()
            self.log('[天气] %s：%d 天预报（%s）' % (
                payload.get('city'), len(payload.get('days') or []),
                '缓存回退' if payload.get('stale') else '已更新'))
            return self.snapshot(fetch=False)
        finally:
            self._fetch_lock.release()

    def _merge(self, now_ts, d1_now, d1_today, off7, it15, it_city,
               wttr_days, wttr_area, notes):
        official_ok = bool(off7)
        itboy_ok = bool(it15)
        daily = []
        if official_ok:
            daily = [dict(x) for x in off7]
            # 官方 7 天管近 7 天，itboy 补后面的日期
            have = {x['date'] for x in daily}
            for x in it15:
                if x.get('date') and x['date'] not in have:
                    daily.append(dict(x))
        elif itboy_ok:
            daily = [dict(x) for x in it15]

        # 今天的类型/风/高低温：官方今日块 + d1 实况校准
        if daily:
            d0 = daily[0]
            if d1_today.get('type'):
                d0['type'] = d1_today['type']
            if d1_today.get('wind'):
                d0['wind'] = d1_today['wind']
            if d1_today.get('high') is not None:
                d0['high'] = d1_today['high']
            if d1_today.get('low') is not None:
                d0['low'] = d1_today['low']

        # 雨量：wttr 有就用实际值，没有就按天气类型估算
        daily_est_used = False
        rain_days = wttr_days or {}
        for d in daily:
            w = rain_days.get(d.get('date') or '')
            if w is not None:
                d['rain_mm'] = round(float(w.get('rain_mm') or 0), 1)
                d['rain_est'] = False
            else:
                d['rain_mm'] = rain_estimate(d.get('type'))
                d['rain_est'] = True
                daily_est_used = True

        # 未来 6/24/48/72 小时雨量
        now = datetime.datetime.now()
        rain_win = self._rain_windows(now, rain_days) if rain_days else None
        win_est = rain_win is None
        if win_est:
            base = [d['rain_mm'] for d in daily]
            rain_win = {
                'rain_6h': round(base[0] if base else 0.0, 1),
                'rain_24h': round(sum(base[:1]), 1),
                'rain_48h': round(sum(base[:2]), 1),
                'rain_72h': round(sum(base[:3]), 1),
            }

        today_rain = None
        if daily:
            today_rain = (daily[0].get('rain_mm') if not daily[0].get('rain_est') else None)

        now_info = dict(d1_now or {})
        if not now_info.get('temp') and daily:
            now_info['temp_high_today'] = daily[0].get('high')
        now_info.setdefault('rain_24h', None)
        if now_info.get('rain_24h') is None and daily and not daily[0].get('rain_est'):
            now_info['rain_24h'] = today_rain

        used_daily = '官方 7 天' if official_ok else ('15 天' if itboy_ok else '无')
        if official_ok and itboy_ok:
            used_daily = '官方 7 天 + 15 天'
        if not daily:
            notes.append('逐日预报一条都没取到（两个源都不可用）')

        days_out = daily[:max(1, int(self.cfg.get('days') or 7))]
        parent = self.cfg.get('parent_city') or ''
        # 区县的逐日/实况都来自官方区县页；参考雨量仍用所属地市的拼音（wttr 不认小地名），
        # 所以这里如实写进 sources / rain_location，页面据此标“参考（所属市）”。
        rain_src = ('wttr.in 参考' if rain_days and not win_est
                    else ('wttr.in + 类型估算' if rain_days else '按天气类型估算'))
        if parent:
            rain_src = ('所属市参考' if rain_days and not win_est
                        else ('所属市参考 + 类型估算' if rain_days else '按天气类型估算'))
        payload = {
            'ok': bool(daily or d1_now),
            'city': self.cfg.get('city'),
            'city_code': self.cfg.get('city_code'),
            'parent_city': parent,
            'province': self.cfg.get('province') or '',
            'fetched_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now_ts)),
            'fetched_ts': now_ts,
            'now': now_info,
            'days': days_out,
            'rain_6h': rain_win.get('rain_6h'),
            'rain_24h': rain_win.get('rain_24h'),
            'rain_48h': rain_win.get('rain_48h'),
            'rain_72h': rain_win.get('rain_72h'),
            # 24/48 小时窗口是不是估算的（页面据此标“估算”）
            'rain_estimated': bool(win_est),
            # 逐日表里有没有估算值（前 3 天之外通常是估算）
            'daily_rain_estimated': bool(daily_est_used),
            'rain_location': wttr_area or '',
            'sources': {'daily': used_daily,
                        'now': '官方实况' if d1_now else '无',
                        'rain': rain_src},
            'notes': notes,
            'msg': '' if daily else '天气源暂时都不可用，稍后点【刷新】再试',
            'stale': False,
        }
        return payload

    @staticmethod
    def _rain_windows(now, rain_days):
        """按 3 小时块累加未来 6/24/48/72 小时雨量。

        块的时间是区间起点，取 [now-1h, now+Nh) 之间的块。
        """
        blocks = []
        for date, d in (rain_days or {}).items():
            for dt, mm, _pop in d.get('blocks') or []:
                blocks.append((dt, float(mm or 0)))
        if not blocks:
            return None
        out = {}
        for h in (6, 24, 48, 72):
            hi = now + datetime.timedelta(hours=h)
            lo = now - datetime.timedelta(hours=1)
            out['rain_%dh' % h] = round(sum(mm for dt, mm in blocks if lo <= dt < hi), 1)
        return out

    # ---------------- 对外 ----------------
    def _fresh_s(self):
        try:
            return max(300.0, float(self.cfg.get('cache_min') or 30) * 60.0)
        except (TypeError, ValueError):
            return 1800.0

    def snapshot(self, fetch=True):
        """页面/接口用。缓存过期时后台刷新，本次请求不卡网络。"""
        if not self.cfg.get('enabled', True):
            return {'ok': False, 'enabled': False, 'city': self.cfg.get('city'),
                    'city_code': self.cfg.get('city_code'), 'days': [],
                    'msg': '天气模块已在配置里关闭（weather.enabled=false）'}
        # 城市换过但缓存还是旧的 → 当作没有缓存，重新取
        if self._payload and self._payload.get('city_code') != self.cfg.get('city_code'):
            with self._lock:
                self._payload = None
                self._fetched_at = 0.0
        if self._payload is None:
            if fetch:
                self.refresh(force=True)
        elif fetch and time.time() - self._fetched_at > self._fresh_s():
            self._spawn_refresh()

        with self._lock:
            p = dict(self._payload or {})
        if not p:
            return {'ok': False, 'enabled': True, 'city': self.cfg.get('city'),
                    'city_code': self.cfg.get('city_code'), 'days': [],
                    'msg': '还没取到天气数据：%s' % (self._last_error or '请检查网络后刷新'),
                    'notes': []}
        age = max(0, int(time.time() - self._fetched_at))
        p['age_s'] = age
        p['stale'] = age > self._fresh_s()
        if p['stale']:
            p['msg'] = '当前显示的是 %d 分钟前的缓存，网络恢复后会自动更新' % (age // 60)
        return p

    def _spawn_refresh(self):
        with self._lock:
            if self._inflight:
                return
            self._inflight = True

        def run():
            try:
                self.refresh(force=True)
            except Exception as e:
                self._last_error = str(e)[:160]
                self.log('[天气] 后台刷新失败: %s' % e)
            finally:
                with self._lock:
                    self._inflight = False

        threading.Thread(target=run, daemon=True, name='weather-refresh').start()

    def compact(self):
        """塞进 /api/state 的精简版（2 秒推一次，必须小）。"""
        p = self.snapshot(fetch=False)
        if not p.get('ok'):
            return {'enabled': self.cfg.get('enabled', True),
                    'city': self.cfg.get('city'), 'ok': False,
                    'msg': p.get('msg') or '', 'updated_at': ''}
        return {
            'enabled': True, 'ok': True,
            'city': p.get('city'), 'city_code': p.get('city_code'),
            'parent_city': p.get('parent_city') or '',
            'updated_at': p.get('fetched_at'), 'age_s': p.get('age_s'),
            'stale': p.get('stale'),
            'now': p.get('now') or {},
            'days': (p.get('days') or [])[:3],
            'rain_24h': p.get('rain_24h'), 'rain_48h': p.get('rain_48h'),
            'rain_estimated': p.get('rain_estimated'),
            'msg': p.get('msg') or '',
        }

    def rain_for_env(self):
        """给 env.rain_forecast 用的未来 24h 雨量；数据太旧就不用。"""
        if not self.cfg.get('enabled', True) or not self.cfg.get('feed_rain_forecast', True):
            return None
        if self._payload is None or time.time() - self._fetched_at > 2 * 3600:
            return None
        val = self._payload.get('rain_24h')
        if val is None:
            return None
        try:
            return round(float(val), 1)
        except (TypeError, ValueError):
            return None
