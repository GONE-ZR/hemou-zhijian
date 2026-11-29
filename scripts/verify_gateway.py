"""网关金样本尺子（网关没有测试、也没有设备可依赖，用它锁住纯函数行为）。

覆盖范围：`gateway/kv_codec.py`、`gateway/config.py`、`gateway/edge_gateway.py` 里
**不碰硬件、不碰网络**的纯函数。含错误分支（非法地址、坏帧、超范围数值）。

用法：
    python scripts/verify_gateway.py record     # 录制（只在确认行为没变时用）
    python scripts/verify_gateway.py check      # 对账（默认）

归一化（与 tests/contracts/NORMALIZE.md 同口径）：
    uuid / 时间戳 / 绝对路径 / 浮点精度 一律抹平，否则每次都假红。
退出码：0 = 零差异；1 = 有差异或基线缺失。
"""
import io
import json
import os
import re
import sys
import uuid

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 网关自己的模块用的是扁平导入（`import kv_codec`），因为它平时以 gateway/ 为工作目录跑。
# 尺子必须复现这个环境，否则会假红成 ModuleNotFoundError。
GW_DIR = os.path.join(BASE_DIR, 'gateway')
sys.path.insert(0, GW_DIR)
sys.path.insert(0, BASE_DIR)
GOLDEN = os.path.join(BASE_DIR, 'tests', 'golden', 'gateway_golden.json')

RE_UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.I)
# 设备/规则 id 里的短哈希后缀：relay_group_0_a4c8 / rule_0_1e20（由 uuid4 截断而来，每次不同）
RE_ID_SUFFIX = re.compile(r'_[0-9a-f]{4,}\b', re.I)
RE_TS = re.compile(r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}')
RE_PATH = re.compile(r'[A-Za-z]:\\[^\s"\']*')


def norm(obj):
    """递归归一化：uuid / 时间 / 路径 / 浮点。"""
    if isinstance(obj, dict):
        return {k: norm(v) for k, v in sorted(obj.items())}
    if isinstance(obj, (list, tuple)):
        return [norm(v) for v in obj]
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, (int, float)):
        return round(obj, 4) if isinstance(obj, float) else obj
    if isinstance(obj, (bytes, bytearray)):
        return {'bytes_hex': bytes(obj).hex()}
    if isinstance(obj, str):
        s = RE_PATH.sub('<PATH>', obj)
        s = RE_TS.sub('<TS>', s)
        s = RE_UUID.sub('<UUID>', s)
        s = RE_ID_SUFFIX.sub('_<SFX>', s)
        return s
    return '<%s>' % type(obj).__name__


def cases():
    """返回 [(用例名, 可调用的执行体)]。执行体必须无副作用、不联网。"""
    import config
    import kv_codec

    out = []

    # ---- kv_codec：地址解析 / 类型码 ----
    for addr in ('', '192.168.56.1:4000', 'localhost:4000', 'bad', '10.0.0.5'):
        out.append(('parse_ivs_address(%r)' % addr, lambda a=addr: kv_codec.parse_ivs_address(a)))

    # ---- kv_codec：decode_frame 的正常与异常分支 ----
    frames = [
        b'',
        b'\x00',
        bytes(range(24)),
        b'\x01\x00\x04\x00' + b'\x00' * 40,
        bytes([0xFF] * 64),
    ]
    for i, fr in enumerate(frames):
        out.append(('decode_frame#%d' % i,
                    lambda f=fr: kv_codec.decode_frame(f, 1)))

    # ---- kv_codec：执行器命令编码（继电器 / LED / 插座 / 窗帘 / 门磁）----
    cmds = [
        {'device': 'relay', 'channel': 1, 'on': True},
        {'device': 'relay', 'channel': 4, 'on': False},
        {'device': 'led', 'channel': 2, 'on': True},
        {'device': 'socket', 'channel': 1, 'on': True},
        {'device': 'curtain', 'channel': 1, 'on': True},
        {'device': 'door', 'channel': 1, 'on': False},
        {},
    ]
    for i, c in enumerate(cmds):
        out.append(('encode_actuator_command#%d' % i,
                    lambda cc=c: kv_codec.encode_actuator_command(cc)))

    out.append(('sanitize_digital_tube_text', lambda: kv_codec.sanitize_digital_tube_text('AB\x00\xff12  ')))
    out.append(('get_device_catalog', lambda: kv_codec.get_device_catalog()))
    out.append(('format_type_hex', lambda: [kv_codec.format_type_hex(v) for v in (0, 1, 255, -1)]))

    # ---- config：农艺指标（纯计算）----
    envs = [
        {'temp': 28.4, 'humidity': 76.2, 'soil_temp': 24.1, 'soil_moisture': 61.3,
         'light': 7420, 'co2': 512},
        {'temp': -5, 'humidity': 5, 'soil_temp': 60, 'soil_moisture': 100,
         'light': 0, 'co2': 0},
        {},
    ]
    for i, e in enumerate(envs):
        out.append(('compute_agronomic_indices#%d' % i,
                    lambda ee=e: config.compute_agronomic_indices(ee)))

    out.append(('parse_relay_address', lambda: [config.parse_relay_address('2003:0x1234'),
                                                config.parse_relay_address('bad')]))
    out.append(('_merge_runtime_config', lambda: config._merge_runtime_config(
        {'mqtt': {'host': 'a', 'port': 1883}, 'ivs': {'port': 4000}},
        {'mqtt': {'port': 1884}})))
    out.append(('mask_runtime_config', lambda: config.mask_runtime_config(
        {'llm': {'api_key': 'test-key', 'base_url': 'https://x'},
         'mqtt': {'password': 'secret'}})))
    out.append(('build_default_device_registry', lambda: config.build_default_device_registry()))
    out.append(('_normalize_registry', lambda: config._normalize_registry({
        'sensors': [{'name': '温度', 'metric_key': 'temp', 'ivs_addr': '1'}],
        'actuators': [{'name': '继电器1', 'device': 'relay', 'channel': 1}],
        'interlocks': [{'name': '防淹', 'when': {'soil_moisture_gt': 90}}],
    })))

    # ---- edge_gateway：联锁判定 / MQTT 文案 / 通道状态 ----
    import edge_gateway

    out.append(('_is_relay_channel_on', lambda: [
        edge_gateway._is_relay_channel_on({'01': [1, 0, 0, 0]}, '01', 1),
        edge_gateway._is_relay_channel_on({'01': [False, True, False, False]}, '01', 2),
        edge_gateway._is_relay_channel_on({}, '01', 1),
    ]))
    out.append(('evaluate_interlocks', lambda: edge_gateway.evaluate_interlocks(
        {'soil_moisture': 95, 'light': 5},
        [{'name': '防淹田', 'when': {'soil_moisture_gt': 90}},
         {'name': '夜间关灯', 'when': {'light_lt': 10}}],
        'water')))
    out.append(('mqtt_reason_text', lambda: [edge_gateway.mqtt_reason_text(0),
                                              edge_gateway.mqtt_reason_text(5),
                                              edge_gateway.mqtt_reason_text(None)]))
    return out


def run():
    data = {}
    for name, fn in cases():
        try:
            data[name] = {'ok': norm(fn())}
        except Exception as exc:
            data[name] = {'error': '%s: %s' % (type(exc).__name__, str(exc)[:200])}
    return data


def main(argv):
    mode = argv[1] if len(argv) > 1 else 'check'
    now = run()
    if mode == 'record':
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        with io.open(GOLDEN, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(now, f, ensure_ascii=False, indent=1, sort_keys=True)
        print('[record] %d 组金样本 → %s' % (len(now), GOLDEN))
        return 0
    if not os.path.isfile(GOLDEN):
        print('[FAIL] 金样本不存在，先跑 record')
        return 1
    with io.open(GOLDEN, encoding='utf-8') as f:
        old = json.load(f)

    diffs = []
    for k in sorted(set(old) | set(now)):
        if old.get(k) != now.get(k):
            diffs.append('%s: old=%r new=%r' % (k, old.get(k), now.get(k)))
    if diffs:
        print('[FAIL] 网关金样本 %d 处差异' % len(diffs))
        for d in diffs[:20]:
            print('   ' + d)
        return 1
    print('[PASS] 网关金样本 %d 组零差异' % len(now))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
