# -*- coding: utf-8 -*-
"""KPC 实验台 .ivms → 网页「平台设备清单」

.ivms 其实就是一个 JSON：{"name": ..., "devices": "<再套一层 JSON 的字符串>", ...}
这里只读不写，把画布上的器件按 deviceType 合并成「一行一条」，顺手把量程 / 供电
/ 组网角色翻译成人话，网页直接拿去渲染。

配置（config.json → platform）：
    "source_file": "auto"     # auto = 取 ivms_dir 里最新的 .ivms；也可写绝对路径
    "ivms_dir":    "C:\\...\\KPC1123"
"""
import json
import os
import re
import sys
import time

_CACHE = {}          # path -> (mtime, size, payload)


def _app_dir():
    """可写数据/配置所在的根目录：打包态是 exe 同级，源码态是仓库根。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_TYPES = [
    (('采集器',), '采集器'),
    (('模拟器', '传感器', '变送器'), '传感器'),
    (('协调器', '网关', '路由器', '交换机'), '网络'),
    (('继电器', '喷灌', '水帘', '天窗', '遮阳', '风扇', '水泵', '阀',
      '灯', '蜂鸣器', '加湿器', '加热', '空调', '报警'), '执行器'),
    (('电源', '电池'), '电源'),
]

_ROLE = {
    '采集器': '汇聚多路传感器，经协调器上报',
    '协调器': 'ZigBee/LoRa 组网协调',
    '网关': '边缘网关，MQTT 上云',
}


def _classify(dev_type):
    for keys, cls in _TYPES:
        for k in keys:
            if k in dev_type:
                return cls
    return '设备'


def _num(v):
    try:
        return '%g' % float(v)
    except (TypeError, ValueError):
        return ''


def _role(obj, cls, name=''):
    """把一个器件的 deviceObject 翻成一句中文说明"""
    if '采集器' in name:
        return _ROLE['采集器']
    if '协调器' in name:
        return _ROLE['协调器']
    if '网关' in name:
        return _ROLE['网关']
    if cls == '电源':
        v, a = _num(obj.get('voltage')), _num(obj.get('current'))
        if v and a:
            return '%sV %sA' % (v, a)
        return '直流供电'
    if cls == '传感器':
        unit = (obj.get('unit') or '').strip()
        lo, hi = _num(obj.get('rangeMin')), _num(obj.get('rangeMax'))
        if lo and hi:
            return '量程 %s~%s%s' % (lo, hi, (' ' + unit) if unit else '')
        return ('量程 / 单位 ' + unit) if unit else '模拟量传感器'
    if cls == '执行器':
        v = _num(obj.get('workVoltage'))
        return ('%sV 供电' % v) if v else '受控执行器'
    return ''


def _norm(t):
    return ' '.join((t or '').split())


def load(path):
    """解析单个 .ivms；按 mtime+size 缓存，画布改了才重读"""
    try:
        st = os.stat(path)
    except OSError as exc:
        return {'ok': False, 'devices': [], 'error': '读不到文件：%s' % exc}

    hit = _CACHE.get(path)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]

    try:
        with open(path, encoding='utf-8-sig') as fh:
            data = json.load(fh)
        raw = data.get('devices') or '[]'
        devs = json.loads(raw) if isinstance(raw, str) else raw
    except Exception as exc:                      # 文件被 KPC 改写到一半也会走到这
        return {'ok': False, 'devices': [],
                'source_file': os.path.basename(path),
                'error': '解析失败：%s' % str(exc)[:120]}

    order, index = [], {}
    for d in devs:
        t = _norm(d.get('deviceType'))
        if not t:
            continue
        # 2026-11-21：按画布器件名分组（去掉自动编号尾巴「(N)」）。
        # 定制名（土壤喷灌/农药喷灌/照明灯/杀虫灯）各成一卡，与画布逐字一致；
        # 同类多实例（电源 12V 1A (1)~(4)）仍按基名合并成 ×N。
        raw_name = _norm(d.get('deviceName')) or t
        base = re.sub(r'\s*\(\s*\d+\s*\)\s*$', '', raw_name).strip() or t
        if base in index:
            index[base]['n'] += 1
            continue
        cls = _classify(t)
        obj = d.get('deviceObject') or {}
        item = {'name': base, 'type': cls, 'role': _role(obj, cls, t), 'n': 1}
        index[base] = item
        order.append(item)

    devices = [{'name': g['name'] + ((' ×%d' % g['n']) if g['n'] > 1 else ''),
                'type': g['type'], 'role': g['role']} for g in order]

    payload = {
        'ok': True,
        'devices': devices,
        'count': len(devices),
        'raw_count': len(devs),
        'source_file': os.path.basename(path),
        'source_path': path,
        'mtime': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime)),
        'error': '',
    }
    _CACHE[path] = (st.st_mtime, st.st_size, payload)
    return payload


def pick_file(cfg):
    """auto → ivms_dir 里最新的 .ivms；也接受绝对路径 / ivms_dir 下的文件名"""
    src = (cfg.get('source_file') or 'auto').strip()
    folder = (cfg.get('ivms_dir') or '').strip()
    if src and src.lower() != 'auto':
        if os.path.isabs(src):
            return src
        return os.path.join(folder, src) if folder else src

    roots = [folder] if folder else [
        os.path.join(_app_dir(),
                     '物联网大赛-赛项三-智慧农业病虫害AI预警', 'KPC1123')
    ]
    best = None
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                if not fn.lower().endswith('.ivms'):
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    m = os.stat(p).st_mtime
                except OSError:
                    continue
                if best is None or m > best[0]:
                    best = (m, p)
    return best[1] if best else ''


def devices_for(cfg):
    """给 app.py 用：拿到设备清单 + 来源信息，文件不可用时返回 error 而不抛"""
    path = pick_file(cfg or {})
    if not path:
        return {'ok': False, 'devices': [], 'error': '没找到 .ivms：检查 config.json 的 platform.ivms_dir'}
    return load(path)
