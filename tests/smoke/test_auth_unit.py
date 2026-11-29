# -*- coding: utf-8 -*-
"""冒烟 2：鉴权原语（口令哈希 + 会话签名）。

为什么不用 HTTP 打 401：沙箱 `server.auth.enabled=false`、绑 127.0.0.1 → `Auth.required=False`，
按指令包 4.1-5 这条分支**构造不出来**，只能记为 skipped，禁止伪造一条假 401。
这里改为直接验证鉴权原语，保证"改坏了会红"。

用法：cd .testsandbox && python ..\\tests\\smoke\\test_auth_unit.py
"""
import os
import sys
import tempfile

FAILS = []


def ck(name, cond, detail=''):
    print('%s  %s  %s' % ('[PASS]' if cond else '[FAIL]', name, detail))
    if not cond:
        FAILS.append(name)


def main():
    if not os.path.isfile('app.py'):
        print('[FAIL] cwd 不在沙箱：%s' % os.getcwd())
        return 1
    sys.path.insert(0, os.getcwd())
    from core import auth as auth_mod

    stored = auth_mod.hash_password('demo-1234')
    ck('口令哈希格式', stored.startswith('pbkdf2$'), stored.split('$')[0])
    ck('正确口令通过', auth_mod.verify_password('demo-1234', stored) is True)
    ck('错误口令拒绝', auth_mod.verify_password('demo-1235', stored) is False)
    ck('坏哈希不抛异常', auth_mod.verify_password('x', 'garbage') is False)

    tmp = tempfile.mkdtemp(prefix='hemou_auth_')
    cfg = {'server': {'host': '127.0.0.1',
                      'auth': {'enabled': False, 'password_hash': stored,
                               'session_hours': 12, 'secret': ''}}}
    a = auth_mod.Auth(cfg, tmp, '127.0.0.1')
    ck('绑 127.0.0.1 且未启用 → 不强制登录', a.required is False)
    ck('识别已设口令', a.has_password() is True)

    tok = a.issue()
    ck('会话令牌自洽', a.verify_token(tok) is True, tok[:12] + '…')
    ck('篡改令牌被拒', a.verify_token(tok[:-2] + 'ff') is False)
    ck('乱码令牌被拒', a.verify_token('not-a-token') is False)

    ok, msg = a.login('demo-1234', ip='127.0.0.1')
    ck('登录成功分支', ok is True, msg)
    ok, msg = a.login('wrong-pass', ip='127.0.0.1')
    ck('登录失败分支', ok is False, msg)
    for _ in range(6):
        a.login('wrong-pass', ip='9.9.9.9')
    ck('失败 5 次后限流', a.too_many('9.9.9.9') is True)

    print('== 结论：%s ==' % ('PASS' if not FAILS else 'FAIL ' + ', '.join(FAILS)))
    print('== 说明：HTTP 401 分支 skipped（沙箱未启用鉴权，按 NORMALIZE.md 三节）==')
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(main())
