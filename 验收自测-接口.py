# -*- coding: utf-8 -*-
"""优化落地自测（P1/P2/P3）：真起服务后跑一遍关键接口。

用法：先 python app.py，再 python 验收自测.py
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = 'http://127.0.0.1:5001'
FAIL = []
OK = []


def call(path, method='GET', body=None, raw=False, timeout=30):
    data = None if body is None else json.dumps(body).encode('utf-8')
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read().decode('utf-8', 'replace')
            return r.status, (text if raw else json.loads(text))
    except urllib.error.HTTPError as e:
        text = e.read().decode('utf-8', 'replace')
        try:
            return e.code, (text if raw else json.loads(text))
        except ValueError:
            return e.code, text


def check(name, cond, extra=''):
    (OK if cond else FAIL).append(name + ('' if cond else (' | ' + str(extra))))
    print(('  PASS  ' if cond else '  FAIL  ') + name + ('' if cond else (' | ' + str(extra))))


def main():
    print('== 1. 状态与安全段 ==')
    st, s = call('/api/state')
    check('/api/state 200', st == 200, st)
    for k in ('security', 'market', 'notify', 'auth', 'effects', 'decision'):
        check('state 含 %s' % k, isinstance(s, dict) and k in s)
    check('auth.session_hours 下发', isinstance(s.get('auth'), dict) and s['auth'].get('session_hours') is not None, s.get('auth'))
    check('security.dpapi 布尔', isinstance(s.get('security', {}).get('dpapi'), bool), s.get('security'))
    check('security.plaintext_paths 列表', isinstance(s.get('security', {}).get('plaintext_paths'), list))
    check('stream 差分字段存在', 'ts' in s and 'env_age_s' in s)

    print('== 2. 统一留痕时间线 ==')
    st, tl = call('/api/timeline?limit=30')
    check('/api/timeline 200', st == 200, st)
    check('timeline ok', isinstance(tl, dict) and tl.get('ok') is True, tl)
    check('timeline items 列表', isinstance(tl.get('items'), list))
    if tl.get('items'):
        one = tl['items'][0]
        check('时间线条目字段齐', all(k in one for k in ('ts', 'stage', 'title', 'status', 'group')), one)
    st, bad = call('/api/timeline?limit=abc')
    check('非法 limit 返回 400', st == 400, st)

    print('== 3. 行情适配 ==')
    st, q = call('/api/market/quote')
    check('/api/market/quote 200', st == 200, st)
    check('行情返回 provider + configured', isinstance(q, dict) and 'provider' in q and 'configured' in q, q)
    check('默认 manual 不联网', q.get('provider') == 'manual', q.get('provider'))
    check('manual 无数据时给提示而非编价', q.get('ok') is False and bool(q.get('msg')), q)

    print('== 4. 鉴权状态 ==')
    st, a = call('/api/auth/status')
    check('/api/auth/status 200', st == 200, st)
    auth = a.get('auth', {})
    check('本地默认不强制登录', auth.get('required') is False, auth)
    check('auth 含 logged_in', 'logged_in' in auth, auth)

    print('== 5. 安全响应头 ==')
    req = urllib.request.Request(BASE + '/api/state')
    with urllib.request.urlopen(req, timeout=10) as r:
        hdrs = dict(r.headers)
    check('X-Content-Type-Options', hdrs.get('X-Content-Type-Options') == 'nosniff', hdrs.get('X-Content-Type-Options'))
    check('X-Frame-Options', hdrs.get('X-Frame-Options') == 'SAMEORIGIN', hdrs.get('X-Frame-Options'))

    print('== 6. 处方两步（生成 → 采纳/不采纳；有 Key 走 LLM，无 Key 自动降级规则）==')
    st, rx = call('/api/ai/prescription', 'POST', {}, timeout=120)
    check('处方接口 200', st == 200, st)
    check('处方来源为 llm 或 rule', isinstance(rx, dict) and rx.get('source') in ('llm', 'rule'),
          rx.get('source') if isinstance(rx, dict) else rx)
    check('处方带 rule/llm 两份', isinstance(rx, dict) and isinstance(rx.get('rule'), dict) and isinstance(rx.get('llm'), dict))
    if isinstance(rx, dict) and rx.get('source') == 'rule':
        check('降级有提示文案', rx.get('degraded') is True and bool(rx.get('msg')), rx.get('msg'))
    elif isinstance(rx, dict):
        check('LLM 处方 JSON 可解析', rx.get('json_ok') is True, rx.get('msg'))

    # 2026-11-17 起为两步流程：/api/ai/decide 承载采纳/不采纳（/review /approve 已移除）。
    # 自测走 reject：只留档，不产生任何 MQTT 指令（adopt 会真往继电器下发）。
    st, dc = call('/api/ai/decide', 'POST', {'decision': 'reject',
                                             'prescription': (rx or {}).get('llm') or (rx or {}).get('rule') or {},
                                             'note': '接口自测', 'reviewer': '自测脚本'})
    check('decide(reject) 200', st == 200, (st, dc))
    check('decide 返回 ok', isinstance(dc, dict) and dc.get('ok') is True, dc)
    st, bad = call('/api/ai/decide', 'POST', {'decision': 'x'})
    check('非法 decision 返回 400', st == 400, st)

    st, pd = call('/api/ai/pending')
    check('/api/ai/pending 200', st == 200 and isinstance(pd, dict) and pd.get('ok') is True, (st, pd))
    st, lg = call('/api/ai/logs')
    check('/api/ai/logs 200', st == 200 and isinstance(lg, dict) and lg.get('ok') is True, (st, lg))
    check('AI 留痕 logs 列表', isinstance(lg.get('logs'), list), type(lg.get('logs')))

    print('== 7. 登录页 ==')
    st, page = call('/login', raw=True)
    # 2026-11-24：无 Vue dist 时 /login 回落独立登录页 web/login.html
    check('/login 可打开', st == 200 and '<html' in page.lower(), st)

    print('== 8. 页面形态（2026-11-24：唯一界面 = 总览-单页版.html，旧看板已删除）==')
    MARK = '一屏总览（单页版）'
    st, page = call('/', raw=True)
    check('/ 落到单页版总览', st == 200 and MARK in page, st)
    st, deep = call('/live', raw=True)
    check('未知深链 /live 回落单页版', st == 200 and MARK in deep, st)
    st, api404 = call('/api/not_exist_at_all')
    check('/api 未知路径如实 404', st == 404, st)
    st, legacy = call('/legacy', raw=True)
    check('/legacy 回到单页版', st == 200 and MARK in legacy, st)
    st, one = call(urllib.parse.quote('/总览-单页版.html'), raw=True)
    check('单页版可直接访问', st == 200 and MARK in one, st)
    st, old = call('/style.css', raw=True)
    # 旧看板样式文件已删除；未命中路径会回落到单页版，所以判据是"拿不到旧样式"而不是 404
    check('旧看板样式已下线', '.tl-item' not in old and '.rx-steps' not in old, st)

    print('\n结果：%d 通过 / %d 失败' % (len(OK), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print('  - ' + f)
        sys.exit(1)


if __name__ == '__main__':
    main()
