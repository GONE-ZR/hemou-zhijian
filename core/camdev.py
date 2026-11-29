# -*- coding: utf-8 -*-
"""摄像头设备枚举：给每个 cv2 index 配上「设备名 + 内置/USB 分类」。

为什么需要这个模块（2026-11-24）
--------------------------------
`cv2.VideoCapture(i)` 只能告诉我们 index 和分辨率，**拿不到设备名**。
网页要让用户「在内置摄像头和 USB 外接摄像头之间切换」，就必须知道
哪个 index 是内置、哪个是 USB。原来的前端代码是硬猜的：

    const kind = c.index === 0 ? '内置' : 'USB 外接';

一旦内置摄像头被禁用、USB 摄像头排到 index 0，标签就会反过来标错。

实现方式
--------
优先用 pygrabber（DirectShow 的 COM 枚举），它返回的设备顺序与
`cv2.VideoCapture(i, cv2.CAP_DSHOW)` 的 index 一一对应，名字是真实的
Windows 设备名。没装 pygrabber 或枚举失败时返回空列表，调用方自己回落
（此时前端只显示 index，不猜类型——宁可不标，也不要标错）。

枚举一次约 30~80ms（要建 COM 对象），所以带 5 秒缓存：
网页每 2 秒拉一次 /api/state，不至于每次状态更新都去建 COM。
"""

import threading
import time

# 笔记本内置摄像头的常见命名特征（不区分大小写）
BUILTIN_HINTS = (
    'asus', 'integrated', '内置', 'thinkpad', 'truevision',
    'lenovo', 'ideapad', 'hp wide vision', 'hp hd camera',
    'microsoft lifecycle controller',
)
# 红外 / Windows Hello 摄像头：能出图但不能当彩色画面用，单独标出来
IR_HINTS = ('ir camera', 'infrared', 'windows hello')

_CACHE_TTL = 5.0
_cache_lock = threading.Lock()
_cache_ts = 0.0
_cache_names = None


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


def _dshow_names():
    """DirectShow 视频输入设备名列表（顺序即 cv2 index）。失败返回 None。"""
    try:
        import comtypes  # noqa: F401  （pygrabber 依赖它）
    except Exception:
        return None
    try:
        # 兜底：有些线程（如 Flask 工作线程）还没初始化 COM，
        # 重复初始化会抛 RPC_E_CHANGED_MODE，这里忽略即可。
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception as exc:
            _log_swallowed(None, 'core/camdev.py:83', exc)
        from pygrabber.dshow_graph import FilterGraph
        return list(FilterGraph().get_input_devices())
    except Exception:
        return None


def list_devices():
    """返回 [{'index':int, 'name':str, 'kind':str}, ...]，带 5 秒缓存。

    kind 取值：'builtin'（电脑自带）/ 'usb'（USB 外接）/ 'ir'（红外）/ 'unknown'。
    拿不到设备名时返回空列表 —— 宁可空，也不要猜错。
    """
    global _cache_ts, _cache_names
    now = time.time()
    with _cache_lock:
        if _cache_names is not None and now - _cache_ts < _CACHE_TTL:
            return [dict(d) for d in _cache_names]
    names = _dshow_names()
    if names is None:
        out = []
    else:
        out = [{'index': i, 'name': n, 'kind': classify(n)}
               for i, n in enumerate(names)]
    with _cache_lock:
        _cache_names = out
        _cache_ts = time.time()
    return [dict(d) for d in out]


def invalidate():
    """拔插设备后强制重新枚举（网页点「↻ 重扫」时调用）。"""
    global _cache_names, _cache_ts
    with _cache_lock:
        _cache_names = None
        _cache_ts = 0.0


def classify(name):
    """按设备名判断类型。"""
    n = (name or '').strip().lower()
    if not n:
        return 'unknown'
    if any(k in n for k in IR_HINTS):
        return 'ir'
    if any(k in n for k in BUILTIN_HINTS):
        return 'builtin'
    return 'usb'


def name_for(index):
    for d in list_devices():
        if d['index'] == index:
            return d['name']
    return ''


def kind_for(index):
    for d in list_devices():
        if d['index'] == index:
            return d['kind']
    return 'unknown'


KIND_CN = {'builtin': '内置', 'usb': 'USB 外接', 'ir': '红外', 'unknown': '未知'}


def kind_cn(kind):
    return KIND_CN.get(kind or 'unknown', '未知')
