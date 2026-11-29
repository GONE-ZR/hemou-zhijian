"""routes_auth.py 路由（整段搬移自 app.py::create_app 行 2311-2430）。

搬移纪律（对应指令包 8.4）：
- 装饰器仍是 `@flask_app.route(...)`，register() 收到的就是同一个 Flask 实例，
  所以 url_map 的 rule / methods 与搬家前逐条一致（verify_all 第 4 步断）。
- 函数体逐字未改；`cfg` 与 app.py 的模块级名字在 register() 里绑定，
  函数体看到的仍是同名闭包变量。
- 模块级只 `import app as _app`，**不读它的属性**（避免 app.py 初始化期循环导入炸掉）。
"""

from flask import jsonify, request

import app as _app
from core import auth as auth_mod
from core import market as market_mod
from core import secrets as secrets_mod


def register(flask_app, app_state):
    """把下列路由注册到 flask_app（搬移自 app.py::create_app）。"""
    clamp = _app.clamp

    @flask_app.route('/api/auth/status')
    def auth_status():
        st = app_state.auth.status()
        logged = app_state.auth.check(request)
        if not (app_state.auth.required and logged):
            # 这个接口是公开的（登录页要用），绝不能把首次生成的口令/口令文件路径吐出去：
            # 否则开了鉴权的第一分钟，任何能访问端口的人都能直接读到初始口令。
            st.pop('bootstrap_password', None)
            st.pop('password_file', None)
        st['logged_in'] = (not app_state.auth.required) or logged
        return jsonify({'ok': True, 'auth': st})


    @flask_app.route('/api/auth/login', methods=['POST'])
    def auth_login():
        body = request.get_json(silent=True) or {}
        ip = request.remote_addr or '-'
        ok, msg, role = app_state.auth.login(str(body.get('password') or ''), ip)
        resp = jsonify({'ok': ok, 'msg': msg, 'role': role})
        if ok:
            hours = app_state.auth.session_hours
            had_secret = bool(app_state.auth.cfg.get('secret'))
            tls_on = bool(((app_state.cfg.get('server') or {}).get('tls') or {}).get('enabled'))
            resp.set_cookie(auth_mod.COOKIE_NAME, app_state.auth.issue(role),
                            max_age=int(hours * 3600), httponly=True, samesite='Lax',
                            secure=bool(request.is_secure or tls_on))
            if not had_secret:
                # 首次登录会生成会话密钥；不落盘的话重启后所有 Cookie 立刻失效
                app_state.save_cfg()
            app_state.log(f'[安全] {role} 登录成功（来自 {ip}）')
        return resp, (200 if ok else 401)


    @flask_app.route('/api/auth/logout', methods=['POST'])
    def auth_logout():
        resp = jsonify({'ok': True, 'msg': '已退出登录'})
        resp.delete_cookie(auth_mod.COOKIE_NAME)
        return resp


    @flask_app.route('/api/auth/password', methods=['POST'])
    def auth_password():
        body = request.get_json(silent=True) or {}
        old = str(body.get('old') or '')
        new = str(body.get('new') or '')
        if app_state.auth.has_password():
            ok, why, _role = app_state.auth.login(old, request.remote_addr or '-')
            if not ok:
                return jsonify({'ok': False, 'msg': '原口令校验失败：%s' % why}), 401
        ok, msg = app_state.auth.set_password(new)
        if ok:
            app_state.save_cfg()
            app_state.push_state()
        return jsonify({'ok': ok, 'msg': msg}), (200 if ok else 400)


    @flask_app.route('/api/security/status')
    def security_status():
        return jsonify({'ok': True, 'auth': app_state.auth.status(),
                        'security': app_state.security_status()})


    @flask_app.route('/api/security/encrypt', methods=['POST'])
    def security_encrypt():
        """一键把 config.json 里的密钥改成 DPAPI 密文；enabled=false 可退回明文。"""
        body = request.get_json(silent=True) or {}
        enable = body.get('enabled')
        enable = True if enable is None else bool(enable)
        sec = app_state.cfg.setdefault('security', {})
        if enable:
            avail, why = secrets_mod.available()
            if not avail:
                return jsonify({'ok': False, 'msg': '当前环境无法加密：%s' % why}), 400
            sec['encrypt_secrets'] = True
            app_state.save_cfg()
            msg = '已用 Windows DPAPI 加密密钥（只有当前 Windows 用户能解密）'
        else:
            sec['encrypt_secrets'] = False
            app_state.save_cfg()
            msg = '已改回明文存储（config.json 里密钥可被直接读到）'
        app_state.push_state()
        return jsonify({'ok': True, 'msg': msg,
                        'security': app_state.security_status()})


    @flask_app.route('/api/market/quote')
    def market_quote():
        return jsonify(market_mod.fetch(app_state.cfg.get('market') or {}))


    @flask_app.route('/api/market/config', methods=['POST'])
    def market_config():
        body = request.get_json(silent=True) or {}
        m = app_state.cfg.setdefault('market', {})
        if body.get('provider') in ('manual', 'http'):
            m['provider'] = body['provider']
        if body.get('api_url') is not None:
            m['api_url'] = str(body['api_url']).strip()
        key = body.get('api_key')
        if key is not None and '****' not in str(key) and str(key).strip():
            m['api_key'] = str(key).strip()
        if body.get('crop') is not None:
            m['crop'] = str(body['crop']).strip() or '玉米'
        if body.get('timeout_s') is not None:
            try:
                m['timeout_s'] = int(clamp(int(body['timeout_s']), 3, 60))
            except (TypeError, ValueError):
                pass
        app_state.save_cfg()
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '行情数据源已保存', 'market': market_mod.describe(m)})


    @flask_app.route('/api/market/test', methods=['POST'])
    def market_test():
        """用表单里尚未保存的参数试拉一次行情；不写入 config.json。"""
        body = request.get_json(silent=True) or {}
        cfg = dict(app_state.cfg.get('market') or {})
        if body.get('provider') in ('manual', 'http'):
            cfg['provider'] = body['provider']
        if body.get('api_url') is not None:
            cfg['api_url'] = str(body['api_url']).strip()
        key = body.get('api_key')
        if key is not None and str(key).strip() and '****' not in str(key):
            cfg['api_key'] = str(key).strip()
        if body.get('crop') is not None:
            cfg['crop'] = str(body['crop']).strip() or '玉米'
        res = market_mod.fetch(cfg)
        return jsonify(res)
