# -*- coding: utf-8 -*-
"""config.json 里的密钥加密（Windows DPAPI）+ 明文扫描。

背景：config.json 是纯文本，MQTT 口令、大模型 API Key 直接躺在里面，
复制工程目录、截图、传网盘都会连带泄露。

做法：
- 只用标准库 ctypes 调 Windows 自带的 DPAPI（CryptProtectData），不新增依赖；
- 加密后的值写成 "dpapi:v1:<base64>"，仍然是 JSON 字符串，肉眼不可读；
- 绑当前 Windows 用户：同一台机器的同一账号能解，拷到别的机器解不开
  （解不开时**不破坏**文件，只告警并按原值使用，避免把系统锁死）；
- 非 Windows 或 API 不可用时降级为"只扫描告警、不加密"，绝不假装加密成功。
"""
import base64
import copy
import ctypes
import json
import os
import sys

PREFIX = 'dpapi:v1:'
CRYPTPROTECT_UI_FORBIDDEN = 0x1

# 需要保护的字段（dotted path）。password_hash 本身就是不可逆哈希，不加密，
# 否则换用户 / 重装机器后连"用口令登录"都进不去。
SECRET_PATHS = (
    ('llm', 'api_key'),
    ('mqtt', 'password'),
    ('market', 'api_key'),
    ('alerts', 'webhook_url'),
)


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [('cbData', ctypes.c_ulong),
                ('pbData', ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi(data, protect):
    """调用 CryptProtectData / CryptUnprotectData，返回 bytes 或抛异常。"""
    if os.name != 'nt':
        raise RuntimeError('DPAPI 仅 Windows 可用')
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in, _keep = _blob(data)
    blob_out = _DATA_BLOB()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    args = ([ctypes.byref(blob_in), None, None, None, None,
             CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)]
            if protect else
            [ctypes.byref(blob_in), None, None, None, None,
             CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)])
    if not fn(*args):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def available():
    """当前环境能不能真加密（Windows + 能调到 DPAPI）。"""
    if os.name != 'nt':
        return False, '非 Windows 环境，DPAPI 不可用'
    try:
        raw = b'hemou-probe'
        if _dpapi(_dpapi(raw, True), False) != raw:
            return False, 'DPAPI 往返校验失败'
        return True, ''
    except Exception as e:                                   # noqa: BLE001
        return False, 'DPAPI 不可用：%s' % e


def is_encrypted(value):
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(value):
    if not value:
        return value
    if is_encrypted(value):
        return value
    blob = _dpapi(str(value).encode('utf-8'), True)
    return PREFIX + base64.b64encode(blob).decode('ascii')


def decrypt(value):
    if not is_encrypted(value):
        return value
    blob = base64.b64decode(value[len(PREFIX):])
    return _dpapi(blob, False).decode('utf-8')


def _walk_get(node, path):
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return None, False
        node = node[key]
    return node, True


def _walk_set(node, path, value):
    for key in path[:-1]:
        if not isinstance(node.get(key), dict):
            return
        node = node[key]
    if isinstance(node, dict):
        node[path[-1]] = value


def scan(cfg):
    """列出仍是明文（非空、未加密）的密钥路径，用于界面告警。"""
    out = []
    for path in SECRET_PATHS:
        val, ok = _walk_get(cfg, path)
        if ok and isinstance(val, str) and val.strip() and not is_encrypted(val):
            out.append('.'.join(path))
    return out


def scan_file(path):
    """扫描磁盘上的 config.json 判断"落盘是否明文"。

    内存里的 cfg 是解密后的（运行期要用），拿它扫会永远报明文，
    所以这里必须读文件原文；读不到就返回 None 交给调用方兜底。
    """
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.loads(f.read())
    except (OSError, ValueError):
        return None
    return scan(data) if isinstance(data, dict) else None


def protect_tree(cfg):
    """返回加密后的深拷贝；不可加密的字段原样保留。"""
    out = copy.deepcopy(cfg)
    for path in SECRET_PATHS:
        val, ok = _walk_get(out, path)
        if ok and isinstance(val, str) and val.strip():
            _walk_set(out, path, encrypt(val))
    return out


def unprotect_tree(cfg):
    """就地解密；解不开的字段保持原样并记入 errors（不抛异常、不锁死系统）。"""
    errors = []
    for path in SECRET_PATHS:
        val, ok = _walk_get(cfg, path)
        if not ok or not is_encrypted(val):
            continue
        try:
            _walk_set(cfg, path, decrypt(val))
        except Exception as e:                               # noqa: BLE001
            errors.append('%s（%s）' % ('.'.join(path), e))
    return cfg, errors
