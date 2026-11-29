# -*- coding: utf-8 -*-
"""冒烟 1：主业务闭环（在沙箱里跑，cwd 必须是 .testsandbox）。

覆盖：健康检查 → 状态聚合 → 决策模拟 → 下发确认 → 抓帧端点 → 时间线。
这几条串起来就是"后台活着且主链路通"的最小证据。

用法：
    python tests/sandbox.py                 # 在项目根重建沙箱
    cd .testsandbox
    python ..\\tests\\smoke\\test_main_flow.py
"""
import os
import sys

FAILS = []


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


def ck(name, cond, detail=''):
    print('%s  %s  %s' % ('[PASS]' if cond else '[FAIL]', name, detail))
    if not cond:
        FAILS.append(name)


def main():
    if not os.path.isfile('app.py'):
        print('[FAIL] cwd 不在沙箱：%s' % os.getcwd())
        return 1
    sys.path.insert(0, os.getcwd())
    import app as app_mod

    cfg, _ = app_mod.load_config()
    state = app_mod.App(cfg)
    state._secret_errors = []
    client = app_mod.create_app(state).test_client()

    r = client.get('/api/health')
    ck('健康检查 /api/health', r.status_code == 200 and (r.get_json() or {}).get('ok') is True,
       'status=%d' % r.status_code)

    r = client.get('/api/state')
    js = r.get_json() or {}
    need = {'env', 'pest', 'camera', 'decision'}
    ck('状态聚合 /api/state', r.status_code == 200 and need.issubset(js.keys()),
       '缺少字段=%s' % (need - set(js.keys())) or '')

    r = client.post('/api/simulate', json={})
    ck('决策模拟 /api/simulate', r.status_code == 200 and 'decision' in (r.get_json() or {}),
       'status=%d' % r.status_code)

    r = client.post('/api/confirm', json={'plan': 'lamp'})
    ck('下发确认 /api/confirm', r.status_code in (200, 409), 'status=%d' % r.status_code)

    r = client.get('/api/frame.jpg')
    ck('抓帧端点 /api/frame.jpg', r.status_code in (200, 503),
       'status=%d（沙箱无摄像头，503 为预期）' % r.status_code)

    r = client.get('/api/timeline')
    ck('时间线 /api/timeline', r.status_code == 200 and 'items' in (r.get_json() or {}),
       'status=%d' % r.status_code)

    r = client.get('/')
    ck('首页可达 /', r.status_code == 200 and len(r.get_data()) > 1000,
       'len=%d' % len(r.get_data()))

    try:
        state.shutdown()
    except Exception as exc:
        _log_swallowed(None, 'tests/smoke/test_main_flow.py:95', exc)

    print('== 结论：%s ==' % ('PASS' if not FAILS else 'FAIL ' + ', '.join(FAILS)))
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(main())
