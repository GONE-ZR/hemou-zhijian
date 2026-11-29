"""角色权限策略（viewer / operator / admin）。

集中在一处判断，避免在 90 多条路由里散落装饰器。默认原则：
- 读接口：viewer
- 执行/控制/摄像头/数据集：operator
- 密钥、模型、训练、审计、告警测试：admin
"""

ROLE_ORDER = {'viewer': 1, 'operator': 2, 'admin': 3}
WRITE_METHODS = {'POST', 'PUT', 'DELETE', 'PATCH'}

ADMIN_PREFIXES = (
    '/api/security', '/api/auth/password', '/api/llm', '/api/ai/config',
    '/api/market/config', '/api/model', '/api/train', '/api/dataset/delete',
    '/api/audit', '/api/alerts/test',
)

OPERATOR_PREFIXES = (
    '/api/relay', '/api/confirm', '/api/interlock', '/api/prescription/adopt',
    '/api/scenario', '/api/demo/reset', '/api/env/override', '/api/detection',
    '/api/custody', '/api/autopilot', '/api/simulator', '/api/vision',
    '/api/camera', '/api/dataset', '/api/plot', '/api/ai/prescription',
    '/api/ai/harvest', '/api/ai/test', '/api/advice/push', '/api/snapshot',
    '/api/capture', '/api/link', '/api/gateway',
)


def required_role(method, path):
    """返回访问该请求所需的最低角色。"""
    for prefix in ADMIN_PREFIXES:
        if path.startswith(prefix):
            return 'admin'
    for prefix in OPERATOR_PREFIXES:
        if path.startswith(prefix):
            return 'operator'
    if method in WRITE_METHODS:
        return 'operator'
    return 'viewer'


def allows(role, method, path):
    if role not in ROLE_ORDER:
        return False
    return ROLE_ORDER[role] >= ROLE_ORDER[required_role(method, path)]
