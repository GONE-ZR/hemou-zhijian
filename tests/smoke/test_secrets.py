"""冒烟：DPAPI 密钥加密（非 Windows 环境自动跳过）。"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE_DIR)

from core import secrets

FAILS = []


def ck(name, cond, detail=''):
    print(f"{'[PASS]' if cond else '[FAIL]'}  {name}  {detail}")
    if not cond:
        FAILS.append(name)


def main():
    ok, why = secrets.available()
    if not ok:
        print(f'[SKIP] 当前环境不支持 DPAPI：{why}')
        return 0

    url = 'https://open.feishu.cn/open-apis/bot/v2/hook/test-token'
    cfg = {'alerts': {'webhook_url': url}, 'mqtt': {'password': 'secret'}}
    enc = secrets.protect_tree(cfg)
    ck('webhook 已加密', str(enc['alerts']['webhook_url']).startswith('dpapi:v1:'))
    ck('MQTT 口令已加密', str(enc['mqtt']['password']).startswith('dpapi:v1:'))

    dec, errs = secrets.unprotect_tree(enc)
    ck('解密无错误', not errs, str(errs))
    ck('webhook 解密还原', dec['alerts']['webhook_url'] == url)

    print(f"== 结论：{'PASS' if not FAILS else 'FAIL ' + ', '.join(FAILS)} ==")
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(main())
