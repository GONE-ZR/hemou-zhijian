# -*- coding: utf-8 -*-
"""操作员口令 + Cookie 会话（P1：看板与审批鉴权）。

设计取舍（演示系统，够用且不添依赖）：
- 口令用 PBKDF2-HMAC-SHA256（12 万轮）+ 每用户随机盐，只存哈希；
- 会话是一个自签名的 Cookie：`过期时间戳.HMAC(secret, 'op:<过期时间戳>')`，
  服务端不存 session 表，重启后只要 secret 不变依旧有效；
- **默认只绑 127.0.0.1 时不强制登录**（本地单机演示不打断操作）；
  一旦 host 绑到 0.0.0.0 / 局域网 IP，自动强制登录 —— 这是本次要堵的洞；
- 首次强制登录且没有口令时：用 HEMOU_OP_PASSWORD 环境变量，或随机生成一个，
  写进 data/操作员口令.txt 并在控制台打印，绝不"空口令放行"；
- 登录失败按 IP 限流，防在线暴力猜。
"""
import hashlib
import hmac
import os
import secrets
import threading
import time

COOKIE_NAME = 'hemou_op'
PBKDF2_ROUNDS = 120000
LOCAL_HOSTS = ('127.0.0.1', 'localhost', '::1')
ROLE_ORDER = {'viewer': 1, 'operator': 2, 'admin': 3}


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac('sha256', str(password).encode('utf-8'),
                            bytes.fromhex(salt), PBKDF2_ROUNDS)
    return 'pbkdf2$%d$%s$%s' % (PBKDF2_ROUNDS, salt, dk.hex())


def verify_password(password, stored):
    try:
        algo, rounds, salt, want = str(stored).split('$')
        if algo != 'pbkdf2':
            return False
        dk = hashlib.pbkdf2_hmac('sha256', str(password).encode('utf-8'),
                                bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(dk.hex(), want)
    except (ValueError, TypeError):
        return False


class Auth:
    def __init__(self, cfg, base_dir, host, logger=None):
        self.cfg = cfg.setdefault('server', {}).setdefault('auth', {})
        self.base_dir = base_dir
        self.log = logger or (lambda m: None)
        self.bound_host = host
        self.session_hours = float(self.cfg.get('session_hours', 12) or 12)
        self._fails = {}                     # ip -> [时间戳]
        self._lock = threading.Lock()
        self._pw_file = os.path.join(base_dir, 'data', '操作员口令.txt')
        self.bootstrap_password = None       # 本次启动生成的口令（仅用于提示）
        self.lan_bind = str(host or '') not in LOCAL_HOSTS and str(host or '') != ''
        # 反向代理通常意味着对外暴露：即使绑 127.0.0.1 也必须登录
        self.behind_proxy = bool((cfg.get('server') or {}).get('behind_proxy'))
        self.required = bool(self.cfg.get('enabled')) or self.lan_bind \
            or self.behind_proxy or os.environ.get('HEMOU_FORCE_AUTH') == '1'

    # ---------- 口令 ----------
    def _users(self):
        """返回规范化用户列表；兼容旧的单口令配置。"""
        raw = self.cfg.get('users')
        out = []
        if isinstance(raw, list):
            for u in raw:
                if not isinstance(u, dict):
                    continue
                role = str(u.get('role') or 'viewer')
                hashed = str(u.get('password_hash') or '')
                if role in ROLE_ORDER and hashed:
                    out.append({'name': str(u.get('name') or role), 'role': role,
                                'password_hash': hashed})
        if out:
            return out
        if self.cfg.get('password_hash'):
            return [{'name': 'admin', 'role': 'admin',
                     'password_hash': self.cfg['password_hash']}]
        return []

    def has_password(self):
        return bool(self._users())

    def set_password(self, password):
        """修改 admin 口令；没有用户列表时按旧的单口令写入。"""
        password = str(password or '')
        if len(password) < 4:
            return False, '口令至少 4 位'
        users = self._users()
        if users:
            admin = next((u for u in users if u['role'] == 'admin'), users[0])
            admin['password_hash'] = hash_password(password)
            self.cfg['users'] = users
        else:
            self.cfg['password_hash'] = hash_password(password)
        self.bootstrap_password = None
        self.log('[安全] 管理员口令已更新')
        return True, '口令已更新'

    def bootstrap(self):
        """强制登录但还没有口令时，生成一个并落到 data/操作员口令.txt。"""
        if not self.required or self.has_password():
            return None
        env_pw = os.environ.get('HEMOU_OP_PASSWORD')
        pw = env_pw or secrets.token_urlsafe(9)
        self.cfg['users'] = [{'name': 'admin', 'role': 'admin',
                              'password_hash': hash_password(pw)}]
        self.cfg.pop('password_hash', None)
        self.bootstrap_password = pw
        try:
            os.makedirs(os.path.dirname(self._pw_file), exist_ok=True)
            with open(self._pw_file, 'w', encoding='utf-8') as f:
                f.write('禾眸智鉴 · 管理员口令（首次启动自动生成，登录后可在「系统安全」里修改）\n')
                f.write('角色：admin\n')
                f.write(f'口令：{pw}\n')
                f.write('生成时间：%s\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
        except OSError as e:
            self.log('[安全] 口令文件写入失败：%s' % e)
        self.log('=' * 62)
        self.log('[安全] 看板已开启口令登录（绑定 %s），初始口令：%s' % (self.bound_host, pw))
        self.log('[安全] 口令同时写入 data/操作员口令.txt，登录后请到「系统安全」修改')
        self.log('=' * 62)
        return pw

    # ---------- 会话 ----------
    def _secret(self):
        sec = str(self.cfg.get('secret') or '')
        if len(sec) < 32:
            sec = secrets.token_hex(32)
            self.cfg['secret'] = sec
        return sec.encode('utf-8')

    def issue(self, role='admin'):
        role = role if role in ROLE_ORDER else 'viewer'
        exp = int(time.time() + self.session_hours * 3600)
        sig = hmac.new(self._secret(), f'op:{role}:{exp}'.encode('ascii'),
                       hashlib.sha256).hexdigest()
        return f'{exp}.{role}.{sig}'

    def verify_token(self, token):
        """返回角色名；令牌无效/过期返回 None。"""
        try:
            exp_s, role, sig = str(token).split('.', 2)
            exp = int(exp_s)
        except (ValueError, TypeError):
            return None
        if role not in ROLE_ORDER or exp < time.time():
            return None
        want = hmac.new(self._secret(), f'op:{role}:{exp}'.encode('ascii'),
                        hashlib.sha256).hexdigest()
        return role if hmac.compare_digest(want, sig) else None

    def check(self, request):
        if not self.required:
            return True
        return self.verify_token(request.cookies.get(COOKIE_NAME, '')) is not None

    def role(self, request):
        """当前请求的角色；未登录返回 None；本机未启用鉴权时按 admin。"""
        if not self.required:
            return 'admin'
        return self.verify_token(request.cookies.get(COOKIE_NAME, ''))

    # ---------- 登录限流 ----------
    def too_many(self, ip):
        now = time.time()
        with self._lock:
            hits = [t for t in self._fails.get(ip, []) if now - t < 300]
            self._fails[ip] = hits
            return len(hits) >= 5

    def note_fail(self, ip):
        with self._lock:
            self._fails.setdefault(ip, []).append(time.time())

    def clear_fails(self, ip):
        with self._lock:
            self._fails.pop(ip, None)

    def login(self, password, ip='-'):
        """返回 (ok, msg, role)。"""
        if self.too_many(ip):
            return False, '尝试次数过多，请 5 分钟后再试', None
        users = self._users()
        if not users:
            return False, '服务端未设置口令，请重启后台以自动生成', None
        for user in users:
            if verify_password(password, user['password_hash']):
                self.clear_fails(ip)
                return True, '登录成功', user['role']
        self.note_fail(ip)
        self.log(f'[安全] 登录失败（来自 {ip}）')
        return False, '口令错误', None

    # ---------- 状态（给界面用） ----------
    def status(self):
        return {
            'required': self.required,
            'enabled': bool(self.cfg.get('enabled')),
            'lan_bind': self.lan_bind,
            'has_password': self.has_password(),
            'session_hours': self.session_hours,
            'bound_host': self.bound_host,
            'bootstrap_password': self.bootstrap_password,
            'password_file': self._pw_file if self.bootstrap_password else None,
        }
