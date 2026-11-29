"""操作审计、安全响应头与审计查询接口。

只记录会改变状态的请求（POST/PUT/DELETE/PATCH）和登录尝试，不记录 GET，
避免把看板轮询写满数据库。请求体一律不落库，防止口令 / API Key 泄露。
"""
import time

from flask import jsonify, request

# 这些路径只记录“发生过”，不记录请求体（本来也不记），方便检索时识别
SENSITIVE_PREFIXES = (
    '/api/auth/', '/api/security/', '/api/llm', '/api/ai/config', '/api/market/config',
)
WRITE_METHODS = {'POST', 'PUT', 'DELETE', 'PATCH'}


def _actor(app_state):
    """返回 (操作者, 角色)。本机未启用鉴权时按 local/admin 记录。"""
    try:
        if not app_state.auth.required:
            return 'local', 'admin'
        role = app_state.auth.role(request)
        return (role or 'anonymous'), (role or '-')
    except Exception:                                          # noqa: BLE001
        return '-', '-'


def register(flask_app, app_state):
    """挂上审计钩子与 /api/audit 查询接口。"""

    @flask_app.before_request
    def _audit_start():
        request._audit_t0 = time.time()

    @flask_app.after_request
    def _audit_after(resp):
        # ---- 安全响应头（不改业务响应体）----
        headers = {
            'X-Content-Type-Options': 'nosniff',
            'X-Frame-Options': 'SAMEORIGIN',
            'Referrer-Policy': 'no-referrer',
            'Permissions-Policy': 'camera=(self), microphone=(), geolocation=()',
        }
        for key, val in headers.items():
            if key not in resp.headers:
                resp.headers[key] = val
        if request.is_secure and 'Strict-Transport-Security' not in resp.headers:
            resp.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'

        # ---- 写操作审计 ----
        if request.path.startswith('/api/') and request.method in WRITE_METHODS:
            try:
                t0 = getattr(request, '_audit_t0', time.time())
                sensitive = any(request.path.startswith(p) for p in SENSITIVE_PREFIXES)
                actor, role = _actor(app_state)
                app_state.store.add_audit({
                    'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                    'ip': request.remote_addr or '-',
                    'method': request.method,
                    'path': request.path[:200],
                    'status': resp.status_code,
                    'operator': actor,
                    'role': role,
                    'duration_ms': round((time.time() - t0) * 1000.0, 1),
                    'note': 'sensitive' if sensitive else '',
                })
            except Exception as exc:                           # noqa: BLE001
                app_state.log(f'[审计] 写入失败：{exc}')
        return resp

    @flask_app.route('/api/audit')
    def audit_list():
        """最近的写操作审计（默认 100 条，最多 500 条）。"""
        try:
            limit = max(1, min(int(request.args.get('limit', 100)), 500))
        except (TypeError, ValueError):
            limit = 100
        return jsonify({'ok': True, 'items': app_state.store.audit(limit)})
