"""实况 A/B 对账：旧码(5001) vs 重构码(5099)，两边都吃真实 IVS/MQTT 数据。

为什么这样测：单元快照只能证明"代码内部自洽"，证明不了"接真实数据还行不行"。
把重构版单独起在 5099、连同一个 broker，两边同时打同一批 GET 端点，
用同一套归一化规则逐条比对 —— 这才是"功能有没有改坏"的实测。

分类（决定比对强度）：
    STRUCT  结构签名比对（列表条数/内容随真实数据变）：/api/state、/api/alarms、/api/timeline…
    VALUE   逐值比对（配置类，两边应当完全一致）：/api/auth/status、/api/security/status…
    SHAPE   只比字段路径（外网/模型数据）：/api/weather、/api/market/*

刻意不测（会改状态或拉进程，A/B 阶段禁止）：
    POST 全部、/api/relay*、/api/confirm、/api/link/ensure、/api/gateway/auto_match、
    /api/camera*（抢设备）、/api/sync/reconnect

用法：
    python tests/live_ab_test.py                 # 默认 5001 vs 5099
    python tests/live_ab_test.py --report docs/LIVE_TEST_REPORT.md
"""
import argparse
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

OLD = 'http://127.0.0.1:5001'
NEW = 'http://127.0.0.1:5099'
STRUCT = ['/api/state', '/api/alarms', '/api/timeline', '/api/history', '/api/logs',
          '/api/detection/latest', '/api/platform/devices', '/api/ai/logs', '/api/ai/pending']
VALUE = ['/api/health', '/api/auth/status', '/api/security/status', '/api/model/versions',
         '/api/ai/config', '/api/dataset', '/api/dataset/samples', '/api/custody',
         '/api/autopilot', '/api/advice/push']
SHAPE = ['/api/weather', '/api/weather/cities', '/api/market/quote', '/api/ai/market/forecast/baseline']

RESULTS = []

# 绝对路径归一化：两个沙箱根目录不同（.testsandbox_old / .testsandbox_live），
# 不抹掉的话 /api/model/versions 的 dir 字段每次都会假红。
RE_WINPATH = re.compile(r'[A-Za-z]:\\[^\s"\']*')


def get(base, path, timeout=25):
    req = urllib.request.Request(base + path, headers={'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.getcode(), json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'replace')
        try:
            return e.code, json.loads(body)
        except ValueError:
            return e.code, {'_raw': body[:200]}
    except Exception as exc:
        return None, {'_error': '%s: %s' % (type(exc).__name__, str(exc)[:120])}


def sig(obj, prefix=''):
    """字段路径签名（结构比对）。"""
    out = []
    if isinstance(obj, dict):
        for k in sorted(obj):
            out.extend(sig(obj[k], prefix + '.' + k if prefix else k))
    elif isinstance(obj, (list, tuple)):
        out.append('%s[]:len>0' % prefix if obj else '%s[]:empty' % prefix)
        if obj:
            out.extend(sig(obj[0], prefix + '[]'))
    else:
        out.append('%s:%s' % (prefix, type(obj).__name__))
    return out


def shape(obj):
    if isinstance(obj, dict):
        return {k: shape(v) for k, v in sorted(obj.items())}
    if isinstance(obj, (list, tuple)):
        return [shape(v) for v in obj]
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, (int, float)):
        return '<NUM>'
    return '<STR>'


def plain(obj):
    """逐值比对前的清洗：只抹掉时间/运行时长/本机绝对路径这类必然不同的东西。"""
    if isinstance(obj, dict):
        return {k: plain(v) for k, v in sorted(obj.items())
                if k not in ('ts', 'uptime_s', 'pid', 'time', 'now')}
    if isinstance(obj, (list, tuple)):
        return [plain(v) for v in obj]
    if isinstance(obj, str):
        return RE_WINPATH.sub('<PATH>', obj)
    return obj


def ck(name, ok, detail=''):
    RESULTS.append((name, bool(ok), detail))
    print(('%s  %-46s %s' % ('[PASS]' if ok else '[FAIL]', name, detail)).rstrip())


def diff_struct(a, b):
    sa, sb = sig(a), sig(b)
    only_old = [x for x in sa if x not in sb]
    only_new = [x for x in sb if x not in sa]
    return only_old, only_new


def main(argv=None):
    global OLD, NEW              # 必须在任何使用 OLD/NEW 的语句之前声明
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', default='')
    ap.add_argument('--old', default=OLD)
    ap.add_argument('--new', default=NEW)
    args = ap.parse_args(argv)
    OLD, NEW = args.old.rstrip('/'), args.new.rstrip('/')

    lines = ['# 实况 A/B 测试报告（旧码 5001 vs 重构码 5099）', '']

    def emit(s):
        lines.append(s)
        print(s)

    # 0) 两个实例都活着
    c_old, j_old = get(OLD, '/api/health', 5)
    c_new, j_new = get(NEW, '/api/health', 5)
    ck('0 旧实例 5001 在线', c_old == 200, 'code=%s' % c_old)
    ck('0 重构实例 5099 在线', c_new == 200, 'code=%s' % c_new)
    if c_new != 200:
        print('\n重构实例没起来，后面的比对没意义。')
        return 1

    # 1) 真实数据是否进来了（重构版能不能吃真实 MQTT）
    _, st_new = get(NEW, '/api/state')
    env = (st_new or {}).get('env') or {}
    ck('1 重构版收到真实环境数据', bool(env.get('valid')) or env.get('temp') is not None,
       'temp=%s humidity=%s source=%s' % (env.get('temp'), env.get('humidity'), env.get('source')))
    _, st_old = get(OLD, '/api/state')
    eo = (st_old or {}).get('env') or {}
    ck('1 旧版也在收数据（对照）', bool(eo.get('valid')) or eo.get('temp') is not None,
       'temp=%s' % eo.get('temp'))

    # 2) 值比对
    for p in VALUE:
        co, jo = get(OLD, p)
        cn, jn = get(NEW, p)
        if co != cn:
            ck('2 值 %s' % p, False, '状态码不同 %s vs %s' % (co, cn))
            continue
        a, b = plain(jo), plain(jn)
        same = json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)
        detail = '' if same else '内容不同'
        if not same:
            ka = set(a.keys()) if isinstance(a, dict) else set()
            kb = set(b.keys()) if isinstance(b, dict) else set()
            if ka != kb:
                detail += '（键差：旧多 %s / 新多 %s）' % (sorted(ka - kb)[:4], sorted(kb - ka)[:4])
        ck('2 值 %s' % p, same, detail)

    # 3) 结构比对
    for p in STRUCT:
        co, jo = get(OLD, p)
        cn, jn = get(NEW, p)
        if co != cn:
            ck('3 结构 %s' % p, False, '状态码不同 %s vs %s' % (co, cn))
            continue
        only_old, only_new = diff_struct(jo, jn)
        ok = not only_old and not only_new
        ck('3 结构 %s' % p, ok,
           '' if ok else '旧独有 %d 项 / 新独有 %d 项' % (len(only_old), len(only_new)))

    # 4) 形状比对（外网数据）
    for p in SHAPE:
        co, jo = get(OLD, p)
        cn, jn = get(NEW, p)
        ok = co == cn and json.dumps(shape(jo), sort_keys=True) == json.dumps(shape(jn), sort_keys=True)
        ck('4 形状 %s' % p, ok, '' if ok else 'code %s/%s 或字段不同' % (co, cn))

    # 5) IVS 实时交互（用户刚打开仿真平台，这是关键验证）：两边必须给出同一套键与同一个在线状态
    co, jo = get(OLD, '/api/sync/check', 40)
    cn, jn = get(NEW, '/api/sync/check', 40)
    ok = (co == cn and isinstance(jo, dict) and isinstance(jn, dict)
          and sorted(jo.keys()) == sorted(jn.keys())
          and jo.get('ivs_online') == jn.get('ivs_online'))
    ck('5 IVS 同步核对 /api/sync/check', ok,
       'code=%s/%s ivs_online=%s/%s keys差=%s'
       % (co, cn, jo.get('ivs_online') if isinstance(jo, dict) else '?',
          jn.get('ivs_online') if isinstance(jn, dict) else '?',
          (sorted(set(jo) ^ set(jn)) if isinstance(jo, dict) and isinstance(jn, dict) else '?')))

    # 6) 前端静态资源（中文文件名必须 URL 编码后再取）
    for p, must in (('/总览-单页版.html', b'css/app.css'), ('/css/app.css', b''),
                    ('/js/functions.js', b''), ('/js/app.js', b'')):
        url = NEW + urllib.parse.quote(p)
        req = urllib.request.Request(url)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                body = r.read()
            ok = r.getcode() == 200 and len(body) > 500 and (must in body if must else True)
            ck('6 前端 %s' % p, ok, 'len=%d' % len(body))
        except Exception as exc:
            ck('6 前端 %s' % p, False, str(exc)[:80])

    bad = [n for n, ok, _ in RESULTS if not ok]
    emit('')
    emit('== 结论：%s（%d/%d 通过）==' % ('PASS' if not bad else 'FAIL ' + ', '.join(bad),
                                        len(RESULTS) - len(bad), len(RESULTS)))

    if args.report:
        os.makedirs(os.path.dirname(args.report), exist_ok=True)
        with io.open(args.report, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(lines) + '\n')
        print('[report] %s' % args.report)
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
