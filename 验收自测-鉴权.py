# -*- coding: utf-8 -*-
"""强制鉴权 + DPAPI 加密自测。

前置：服务以 HEMOU_FORCE_AUTH=1、HEMOU_OP_PASSWORD=selftest1234 启动。
用法：python 验收自测-鉴权.py
"""
import json
import sys
import urllib.error
import urllib.request
import http.cookiejar

BASE = 'http://127.0.0.1:5001'
PW = 'selftest1234'
FAIL = []
OK = []

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_raw_opener = urllib.request.build_opener(_NoRedirect)


def call(path, method='GET', body=None, use_cookie=True, raw=False, follow=True):
    data = None if body is None else json.dumps(body).encode('utf-8')
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    if not follow:
        op = _raw_opener
    else:
        op = opener if use_cookie else urllib.request.build_opener()
    try:
        with op.open(req, timeout=30) as r:
            text = r.read().decode('utf-8', 'replace')
            return r.status, (text if raw else json.loads(text)), dict(r.headers)
    except urllib.error.HTTPError as e:
        text = e.read().decode('utf-8', 'replace')
        try:
            return e.code, (text if raw else json.loads(text)), dict(e.headers)
        except ValueError:
            return e.code, text, dict(e.headers)


def check(name, cond, extra=''):
    (OK if cond else FAIL).append(name + ('' if cond else (' | ' + str(extra))))
    print(('  PASS  ' if cond else '  FAIL  ') + name + ('' if cond else (' | ' + str(extra))))


def main():
    print('== 1. 未登录拦截 ==')
    st, body, _ = call('/api/state', use_cookie=False)
    check('未登录访问 /api/state -> 401', st == 401, st)
    check('401 带 need_login', isinstance(body, dict) and body.get('need_login') is True, body)

    st, body, hdrs = call('/', use_cookie=False, raw=True, follow=False)
    check('未登录访问 / -> 跳转登录', st in (301, 302) and '/login' in (hdrs.get('Location') or ''), (st, hdrs.get('Location')))

    st, page, _ = call('/login', use_cookie=False, raw=True)
    check('/login 本身可访问', st == 200 and '口令' in page, st)

    st, body, _ = call('/api/auth/status', use_cookie=False)
    check('status 报告需要登录且未登录',
          st == 200 and body['auth']['required'] is True and body['auth']['logged_in'] is False, body)

    print('== 2. 登录失败与限流前置 ==')
    st, body, _ = call('/api/auth/login', 'POST', {'password': 'wrong-pw'}, use_cookie=False)
    check('错误口令 -> 401', st == 401 and body.get('ok') is False, (st, body))

    print('== 3. 登录成功 ==')
    st, body, hdrs = call('/api/auth/login', 'POST', {'password': PW}, use_cookie=False)
    check('正确口令 -> 200', st == 200 and body.get('ok') is True, (st, body))
    set_cookie = hdrs.get('Set-Cookie') or ''
    check('下发会话 Cookie', 'hemou_op=' in set_cookie and 'HttpOnly' in set_cookie, set_cookie)
    check('Cookie 带 SameSite', 'SameSite=Lax' in set_cookie, set_cookie)

    # 把 cookie 塞进 jar 后再访问
    parts = set_cookie.split(';')[0].split('=', 1)
    from urllib.parse import urlparse
    jar.set_cookie(http.cookiejar.Cookie(
        version=0, name=parts[0], value=parts[1], port=None, port_specified=False,
        domain='127.0.0.1', domain_specified=False, domain_initial_dot=False,
        path='/', path_specified=True, secure=False, expires=None, discard=True,
        comment=None, comment_url=None, rest={}, rfc2109=False))

    st, body, _ = call('/api/state')
    check('登录后 /api/state 200', st == 200 and 'decision' in body, st)

    st, body, _ = call('/api/auth/status')
    check('status 显示已登录', body['auth']['logged_in'] is True, body)

    print('== 4. 密钥加密（DPAPI）==')
    st, body, _ = call('/api/security/status')
    check('security/status 200', st == 200 and body['security']['dpapi'] is True, body)
    st, body, _ = call('/api/security/encrypt', 'POST', {'enabled': True})
    check('开启加密 200', st == 200 and body.get('ok') is True, (st, body))

    st, body, _ = call('/api/auth/logout', 'POST', {})
    check('退出登录 200', st == 200, st)

    print('\n结果：%d 通过 / %d 失败' % (len(OK), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print('  - ' + f)
        sys.exit(1)


if __name__ == '__main__':
    main()
