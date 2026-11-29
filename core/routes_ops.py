"""routes_ops.py 路由（整段搬移自 app.py::create_app 行 3455-3581）。

搬移纪律（对应指令包 8.4）：
- 装饰器仍是 `@flask_app.route(...)`，register() 收到的就是同一个 Flask 实例，
  所以 url_map 的 rule / methods 与搬家前逐条一致（verify_all 第 4 步断）。
- 函数体逐字未改；`cfg` 与 app.py 的模块级名字在 register() 里绑定，
  函数体看到的仍是同名闭包变量。
- 模块级只 `import app as _app`，**不读它的属性**（避免 app.py 初始化期循环导入炸掉）。
"""

import time

from flask import jsonify

from core import ivs_sync
from core.version import __version__


def register(flask_app, app_state):
    """把下列路由注册到 flask_app（搬移自 app.py::create_app）。"""

    @flask_app.route('/api/health')
    def health():
        return jsonify({'ok': True, 'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                        'version': __version__,
                        'schema_version': app_state.store.schema_version(),
                        'mqtt': app_state.bridge.connected,
                        'camera': app_state.vision.online,
                        'model': app_state.vision.model is not None,
                        'relays_online': sum(1 for r in app_state.relays if r.get('on'))})


    @flask_app.route('/api/metrics')
    def metrics():
        """给运维/监控用的轻量指标（JSON，不依赖额外组件）。"""
        with app_state.lock:
            pest = dict(app_state.pest or {})
        age = app_state.env_age_s()
        mqtt = app_state.mqtt_status or {}
        return jsonify({
            'ok': True,
            'version': __version__,
            'schema_version': app_state.store.schema_version(),
            'uptime_s': round(time.time() - app_state.started_at, 1),
            'mqtt': {
                'connected': bool(app_state.bridge.connected),
                'msgs': int(mqtt.get('msgs') or 0),
                'pkts': int(getattr(app_state.bridge, 'msg_count', 0) or 0),
            },
            'camera': {'online': bool(app_state.vision.online)},
            'model': app_state.vision.model is not None,
            'relays_on': sum(1 for r in app_state.relays if r.get('on')),
            'env_age_s': None if age is None else round(age, 1),
            'pest_count': pest.get('count'),
            'audit_rows': app_state.store.audit_count(),
        })


    @flask_app.route('/api/alerts/test', methods=['POST'])
    def alerts_test():
        ok, msg = app_state.alerts.send_test()
        return jsonify({'ok': ok, 'msg': msg}), (200 if ok else 400)


    @flask_app.route('/api/sync/check')
    def sync_check():
        """新开一条 IVS 连接读画布当前值，和网页 env 逐项对比。

        注意：绝不能复用数据网关那条连接 —— IVS 按 TCP 会话快照推值，
        老会话看到的永远是连上那一刻的数。
        """
        with app_state.lock:
            env = dict(app_state.env or {})
        return jsonify(ivs_sync.check(env))


    @flask_app.route('/api/sync/reconnect', methods=['POST'])
    def sync_reconnect():
        """让数据网关重建 IVS 会话（网页【重连数据网关】按钮）。"""
        res = ivs_sync.request_reconnect()
        return jsonify(res), (200 if res.get('ok') else 503)
