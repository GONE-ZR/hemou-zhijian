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
        self.required = bool(self.cfg.get('enabled')) or self.lan_bind \
            or os.environ.get('HEMOU_FORCE_AUTH') == '1'

    # ---------- 口令 ----------
    def has_password(self):
        return bool(self.cfg.get('password_hash'))

    def set_password(self, password):
        password = str(password or '')
        if len(password) < 4:
            return False, '口令至少 4 位'
        self.cfg['password_hash'] = hash_password(password)
        self.bootstrap_password = None
        self.log('[安全] 操作员口令已更新')
        return True, '口令已更新'

    def bootstrap(self):
        """强制登录但还没有口令时，生成一个并落到 data/操作员口令.txt。"""
        if not self.required or self.has_password():
            return None
        env_pw = os.environ.get('HEMOU_OP_PASSWORD')
        pw = env_pw or secrets.token_urlsafe(9)
        self.set_password(pw)
        self.bootstrap_password = pw
        try:
            os.makedirs(os.path.dirname(self._pw_file), exist_ok=True)
            with open(self._pw_file, 'w', encoding='utf-8') as f:
                f.write('禾眸智鉴 · 操作员口令（首次启动自动生成，登录后可在「系统安全」里修改）\n')
                f.write('口令：%s\n' % pw)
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

    def issue(self):
        exp = int(time.time() + self.session_hours * 3600)
        sig = hmac.new(self._secret(), ('op:%d' % exp).encode('ascii'),
                       hashlib.sha256).hexdigest()
        return '%d.%s' % (exp, sig)

    def verify_token(self, token):
        try:
            exp_s, sig = str(token).split('.', 1)
            exp = int(exp_s)
        except (ValueError, TypeError):
            return False
        if exp < time.time():
            return False
        want = hmac.new(self._secret(), ('op:%d' % exp).encode('ascii'),
                        hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, sig)

    def check(self, request):
        if not self.required:
            return True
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
        if self.too_many(ip):
            return False, '尝试次数过多，请 5 分钟后再试'
        if not self.has_password():
            return False, '服务端未设置口令，请重启后台以自动生成'
        if not verify_password(password, self.cfg.get('password_hash')):
            self.note_fail(ip)
            self.log('[安全] 登录失败（来自 %s）' % ip)
            return False, '口令错误'
        self.clear_fails(ip)
        return True, '登录成功'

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
