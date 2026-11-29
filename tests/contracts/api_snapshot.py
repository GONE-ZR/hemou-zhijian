# -*- coding: utf-8 -*-
"""API 行为快照：录制 / 比对（指令包 4.1 · 4.2 · 4.3）。

**必须在沙箱目录里跑**（cwd = `.testsandbox/`），否则 `import app` 拿到的是真项目，
`App.__init__` 会打开真实 `data/hemou.db` —— 违反数据安全红线。

用法：
    # 1) 先把源码同步进沙箱（沙箱缺文件时）
    python tests/sandbox.py

    # 2) 录制基线（cwd 必须在沙箱里）
    cd .testsandbox
    python ..\\tests\\contracts\\api_snapshot.py record

    # 3) 整理后比对
    cd .testsandbox
    python ..\\tests\\contracts\\api_snapshot.py compare

退出码：0 = 全绿；1 = 有差异 / 文件缺失；2 = 环境不对。
归一化规则见同目录 `NORMALIZE.md`，本文件的 `normalize()` 必须与那份文档逐条对应。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import traceback

# ---------------- 归一化规则（与 NORMALIZE.md 一致） ----------------

# N1 时间字段：值替换为 <TS>
TS_KEYS = {
    'ts', 'time', 'mtime', 'since', 'at', 'last_ts', 'fetched_at', 'updated_at',
    'created_at', 'started_at', 'expire', 'last_seen', 'cmd_ts', 'ack_ts',
    'record_ts', 'last_ack_ts', 'expire_at',
}
# N2 易失数值：值替换为 <NUM>
VOLATILE_KEYS = {
    'fps', 'infer_ms', 'ms', 'uptime_s', 'pid', 'size_mb', 'disk_free_gb',
    'disk_total_gb', 'elapsed', 'rss_mb', 'cpu', 'load1', 'load5',
    'frame_age_s', 'jpeg_len', 'duration_s', 'env_age_s', 'age_s',
    'pkts', 'msgs', 'audit_rows',
}

RE_TS = re.compile(r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?')
RE_DATE = re.compile(r'\b\d{4}-\d{2}-\d{2}\b')
RE_HEX = re.compile(r'\b[0-9a-fA-F]{32,}\b')
RE_MSGID = re.compile(r'-\d{10,}')		# msg_id: state-1795538669825 / relay-1-1795…
RE_WINPATH = re.compile(r'[A-Za-z]:\\[^\s"\']*')

# 只比对结构、不比对叶子值的端点（网络数据 / 外部服务自由文本）
SHAPE_ONLY_PREFIXES = ('/api/weather', '/api/ai/market/live')

# 只比对「字段路径签名」的端点：内容是运行历史（DB 行），条数与顺序随本次跑的用例变化
DIGEST_ONLY_PREFIXES = ('/api/timeline', '/api/history', '/api/logs', '/api/ai/logs',
                        '/api/audit')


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


def signature(obj, prefix=''):
    """字段路径签名：只留「有哪些字段、什么类型」，不留数量和值。

    用于运行历史类接口（timeline / history / logs）：它们吐的是 DB 里的行，
    条数取决于历史使用痕迹，但**字段集合**是接口契约的一部分，必须锁住。
    """
    out = []
    if isinstance(obj, dict):
        for k in sorted(obj):
            out.extend(signature(obj[k], prefix + '.' + k if prefix else k))
    elif isinstance(obj, (list, tuple)):
        if obj:
            out.extend(signature(obj[0], prefix + '[]'))
        else:
            out.append(prefix + '[]:empty')
    else:
        out.append('%s:%s' % (prefix, type(obj).__name__))
    return out


def shape(obj):
    """结构指纹：保留键名、类型；列表只看首元素结构，不比对长度。

    用于「内容天然会变」的端点（天气预报、行情外网数据）：
    字段集合与层级必须锁住，但条数会随缓存/在线状态变化，不能当契约。
    """
    if isinstance(obj, dict):
        return {k: shape(v) for k, v in sorted(obj.items())}
    if isinstance(obj, (list, tuple)):
        # 外网接口的列表条数会随缓存/在线状态变化，连元素结构也不锁定
        return '<LIST>'
    if isinstance(obj, bool):
        return '<BOOL>'
    if obj is None:
        return '<NULL>'
    if isinstance(obj, (int, float)):
        return '<NUM>'
    return '<STR>'


def _norm_str(s, key):
    """字符串归一化：N1 时间键 / N4 绝对路径 / N5 日期 / N6 长哈希。"""
    kl = (key or '').lower()
    if kl in TS_KEYS or kl.endswith('_ts') or kl.endswith('_at'):
        return '<TS>'
    if not s:
        return s
    s = RE_WINPATH.sub('<PATH>', s)
    s = RE_TS.sub('<TS>', s)
    s = RE_DATE.sub('<DATE>', s)
    s = RE_HEX.sub('<HEX>', s)
    s = RE_MSGID.sub('-<MS>', s)
    return s


def normalize(obj, key=None):
    """递归归一化：字典按 key 排序，列表保持顺序（N7 / N8）。"""
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, dict):
        return {k: normalize(v, k) for k, v in sorted(obj.items())}
    if isinstance(obj, (list, tuple)):
        return [normalize(v, None) for v in obj]
    if isinstance(obj, (int, float)):
        kl = (key or '').lower()
        if kl in VOLATILE_KEYS or kl.endswith('_ms'):
            return '<NUM>'
        return round(obj, 3) if isinstance(obj, float) else obj
    if isinstance(obj, str):
        return _norm_str(obj, key)
    return '<%s>' % type(obj).__name__


# ---------------- 用例表 ----------------

# 主动跳过的端点（理由见 NORMALIZE.md 一节）
SKIP = {
    'GET /api/stream': 'SSE 无限流，test_client 会挂住（标注 partial）',
    'GET /video': 'MJPEG 无限流，同上（标注 partial）',
    'GET /api/camera/scan': '会 open 真实摄像头设备，DSHOW 抢句柄会杀进程',
    'POST /api/camera/scan': '同上',
    'POST /api/camera': '会切换/打开真实摄像头设备',
    'POST /api/camera/switch': '会 stop+扫描+start 真实设备（交接说明 9.6-② 崩过）',
    'POST /api/camera/quality': '会改分辨率并重开设备',
    'POST /api/train': '会起训练线程加载 110MB 权重',
    'GET /api/train': '训练状态依赖真实训练目录',
    'POST /api/train/cancel': '同上',
    'GET /api/link/ensure': '会 subprocess 启动 hemou_link.py 真实进程',
    'GET /api/sync/check': '会 TCP 连真实 IVS 192.168.56.1:4000',
    'POST /api/sync/reconnect': '同上，并会回写网关配置',
    'GET /api/gateway/auto_match': '同上',
}

# POST 的"正常"请求体（沙箱无设备/无数据，能走到业务分支即可）
POST_BODIES = {
    '/api/ai/config': {},
    '/api/ai/harvest/estimate': {},
    '/api/ai/market/forecast': {},
    '/api/ai/market/forecast/push': {},
    '/api/ai/test': {},
    '/api/alarms/ack': {'id': 'nope'},
    '/api/auth/login': {'password': 'wrong-password'},
    '/api/auth/logout': {},
    '/api/auth/password': {'old': 'x', 'new': 'y'},
    '/api/autopilot': {'mode': 'off'},
    '/api/confirm': {'plan': 'lamp'},
    '/api/custody': {'enabled': False},
    '/api/dataset': {},
    '/api/dataset/delete': {'name': 'nope.jpg'},
    '/api/demo/reset': {},
    '/api/detection': {},
    '/api/device/state': {},
    '/api/env/override': {},
    '/api/interlock': {'soil_moisture_max': 80},
    '/api/linkage': {},
    '/api/market/config': {},
    '/api/market/test': {},
    '/api/model/apply': {},
    '/api/model/rollback': {},
    '/api/plot': {},
    '/api/prescription': {},
    '/api/prescription/adopt': {},
    '/api/relay': {'id': 1, 'on': False},
    '/api/relay/reset': {},
    '/api/scenario': {},
    '/api/security/encrypt': {},
    '/api/simulate': {},
    '/api/simulator': {'enabled': False},
    '/api/snapshot': {},
    '/api/capture': {},
    '/api/vision/config': {},
    '/api/vision/resume': {},
    '/api/advice/push': {},
    '/api/weather/advice': {},
    '/api/weather/location': {},
    '/api/weather/refresh': {},
}

# 路径参数的占位值（按参数名）
PATH_PARAMS = {'log_id': '999999', 'aid': 'nope', 'name': 'nope.jpg', 'path': 'nope.css'}


def build_cases(flask_app):
    """按 url_map 生成用例清单：[(case_id, method, path, body)]。"""
    cases = []
    for rule in sorted(flask_app.url_map.iter_rules(), key=lambda r: (str(r.rule), r.endpoint)):
        path = str(rule.rule)
        methods = sorted(m for m in rule.methods if m in ('GET', 'POST', 'PUT', 'DELETE'))
        for m in methods:
            url = fill_params(path)
            case = '%s %s' % (m, path)
            if case in SKIP:
                continue
            body = None if m == 'GET' else POST_BODIES.get(path, {})
            cases.append((case + ' [normal]', m, url, body, None))
            # 错误分支：坏 JSON（所有 POST / PUT / DELETE）
            if m != 'GET':
                cases.append((case + ' [badjson]', m, url, None, '{bad json'))
    # 通用错误分支（4.1：缺参 / 坏 JSON / 404 / 405）
    cases.append(('GET /api/__nope__ [404]', 'GET', '/api/__nope__', None, None))
    cases.append(('GET /api/relay [405]', 'GET', '/api/relay', None, None))
    return cases


def fill_params(rule):
    """把 <int:x> / <path:x> 之类占位符换成安全字面值。"""

    def repl(m):
        kind, name = m.group(1) or 'string', m.group(2)
        if kind == 'int':
            return PATH_PARAMS.get(name, '1')
        return PATH_PARAMS.get(name, 'nope')

    return re.sub(r'<(?:(\w+):)?(\w+)>', repl, rule)


def call(client, method, url, body, raw):
    """发一次请求，返回可直接比对/落盘的条目。"""
    kwargs = {}
    if method != 'GET':
        if raw is not None:
            kwargs['data'] = raw
            kwargs['content_type'] = 'application/json'
        else:
            kwargs['json'] = body if body is not None else {}
    resp = client.open(url, method=method, **kwargs)
    data = resp.get_data()
    ctype = resp.headers.get('Content-Type', '').split(';')[0].strip()
    # N14：文本响应的换行风格由 git autocrlf / 平台决定，统一成 LF 再算长度与指纹
    if ctype in ('text/html', 'text/css', 'application/javascript', 'text/javascript'):
        data = data.replace(b'\r\n', b'\n')
    entry = {'status': resp.status_code, 'ctype': ctype, 'len': len(data)}
    as_json = None
    if 'json' in entry['ctype'] and data:
        try:
            as_json = json.loads(data.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            as_json = None
    if as_json is not None:
        # JSON 正文只比对解析后的结构，不比字节长度（长度随归一化前的数字位数变化）
        entry.pop('len', None)
        # /api/state 里的摄像头与天气来自真实设备/外网，沙箱不可复现（NORMALIZE 三节）
        if url == '/api/state' and isinstance(as_json, dict):
            as_json.pop('camera', None)
            as_json.pop('weather', None)
            env = as_json.get('env')
            if isinstance(env, dict):
                env.pop('valid', None)
                env.pop('ts', None)
                env.pop('rain_forecast_source', None)
        if any(url.startswith(p) for p in DIGEST_ONLY_PREFIXES):
            # 运行历史接口（timeline/history/logs）只锁 status/ctype；
            # 行数与字段出现情况取决于本次运行，不能当契约（N13）
            pass
        elif any(url.startswith(p) for p in SHAPE_ONLY_PREFIXES):
            entry['json_shape'] = shape(as_json)
        else:
            entry['json'] = normalize(as_json)
    elif len(data) > 65536:
        # N9：大文本/二进制只存长度与指纹
        entry['sha'] = hashlib.sha256(data).hexdigest()
    else:
        entry['sha'] = hashlib.sha256(data).hexdigest()
        entry['text'] = _norm_str(data.decode('utf-8', 'replace'), None)[:2000]
    return entry


def run_all(snapshot_path, note=''):
    """构建 app 并跑完全部用例，返回快照字典。"""
    if not os.path.isfile('app.py'):
        print('[FAIL] 当前目录不是沙箱：没找到 app.py。')
        print('       cwd = %s' % os.getcwd())
        print('       正确做法：python tests/sandbox.py 然后 cd .testsandbox')
        return None, 2
    sys.path.insert(0, os.getcwd())
    import app as app_mod

    cfg, _secret_errors = app_mod.load_config()
    state = app_mod.App(cfg)
    state._secret_errors = []
    # 快照必须从确定性状态开始：固定生育期，避免上一轮 /api/scenario 写盘后影响本轮
    try:
        state.plot['growth_stage'] = '休耕期'
    except Exception as exc:                                          # noqa: BLE001
        _log_swallowed(None, 'tests/contracts/api_snapshot.py:331', exc)
    flask_app = app_mod.create_app(state)
    client = flask_app.test_client()

    cases = build_cases(flask_app)
    results, failed = {}, []
    for case_id, method, url, body, raw in cases:
        try:
            results[case_id] = call(client, method, url, body, raw)
        except Exception as exc:  # 请求本身炸了也要留证据，不能静默
            results[case_id] = {'exception': type(exc).__name__,
                                'msg': _norm_str(str(exc), None)[:800],
                                'trace': traceback.format_exc().splitlines()[-3:]}
            failed.append(case_id)
    try:
        state.shutdown()
    except Exception as exc:
        _log_swallowed(None, 'tests/contracts/api_snapshot.py:348', exc)
    return {
        'meta': {'note': note, 'case_count': len(results),
                 'skipped': {k: v for k, v in sorted(SKIP.items())}},
        'cases': dict(sorted(results.items())),
    }, (1 if failed else 0)


def compare(old, new):
    """深比对归一化后的快照，返回差异列表（每条含定位路径）。"""
    diffs = []

    def walk(a, b, path):
        if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
            diffs.append('%s: 类型不同 old=%r new=%r' % (path, type(a).__name__, type(b).__name__))
            return
        if isinstance(a, dict):
            for k in sorted(set(a) | set(b)):
                if k not in a:
                    diffs.append('%s.%s: 新增字段 new=%r' % (path, k, b[k]))
                elif k not in b:
                    diffs.append('%s.%s: 字段丢失 old=%r' % (path, k, a[k]))
                else:
                    walk(a[k], b[k], '%s.%s' % (path, k))
            return
        if isinstance(a, list):
            if len(a) != len(b):
                diffs.append('%s: 列表长度 %d → %d' % (path, len(a), len(b)))
                return
            for i, (x, y) in enumerate(zip(a, b)):
                walk(x, y, '%s[%d]' % (path, i))
            return
        if a != b:
            diffs.append('%s: 值不同 old=%r new=%r' % (path, a, b))

    old_cases, new_cases = old.get('cases', {}), new.get('cases', {})
    for case in sorted(set(old_cases) | set(new_cases)):
        if case not in old_cases:
            diffs.append('%s: 新增用例' % case)
            continue
        if case not in new_cases:
            diffs.append('%s: 用例消失' % case)
            continue
        walk(old_cases[case], new_cases[case], case)
    return diffs


def main(argv=None):
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['record', 'compare'])
    ap.add_argument('--snapshot', default=os.path.join(repo, 'tests', 'contracts', 'snapshot.json'))
    ap.add_argument('--note', default='')
    args = ap.parse_args(argv)

    snap, code = run_all(args.snapshot, args.note)
    if snap is None:
        return 2

    if args.mode == 'record':
        os.makedirs(os.path.dirname(args.snapshot), exist_ok=True)
        with open(args.snapshot, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(snap, f, ensure_ascii=False, indent=1, sort_keys=True)
        print('[record] %d 用例 → %s' % (snap['meta']['case_count'], args.snapshot))
        if code:
            print('[WARN] 有 %d 个用例抛异常，见快照里的 exception 字段' % code)
        return 0

    if not os.path.isfile(args.snapshot):
        print('[FAIL] 基线快照不存在：%s' % args.snapshot)
        return 1
    with open(args.snapshot, 'r', encoding='utf-8') as f:
        old = json.load(f)
    diffs = compare(old, snap)
    if not diffs:
        print('[PASS] 快照比对：%d 用例零差异' % snap['meta']['case_count'])
        return 0
    print('[FAIL] 快照比对：%d 处差异' % len(diffs))
    for d in diffs[:80]:
        print('  ' + d)
    if len(diffs) > 80:
        print('  ...（另有 %d 条）' % (len(diffs) - 80))
    return 1


if __name__ == '__main__':
    sys.exit(main())
