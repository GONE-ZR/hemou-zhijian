"""Modbus TCP / RTU(RS485) -> MQTT 桥模板。

依赖（仅真实运行需要）：
    pip install -r requirements-hardware.txt

先用 dry-run 校验寄存器映射，不连接设备、不依赖 pymodbus：
    python examples/sensor_bridge/modbus_bridge.py \\
        --map examples/sensor_bridge/modbus_map.example.json --dry-run

真实运行：
    python examples/sensor_bridge/modbus_bridge.py \\
        --map examples/sensor_bridge/modbus_map.example.json
"""
import argparse
import json
import sys
import time


def load_map(path):
    """读取并校验寄存器映射，返回 (配置, 规范化点表)。"""
    with open(path, 'r', encoding='utf-8') as f:
        cfg = json.load(f)
    points = cfg.get('points')
    if not isinstance(points, list) or not points:
        raise ValueError('映射文件缺少 points 数组')

    norm = []
    for item in points:
        if not isinstance(item, dict):
            raise TypeError('points 里每一项必须是对象')
        field = str(item.get('field') or '').strip()
        if not field:
            raise ValueError('存在没有 field 的映射项')
        kind = str(item.get('type') or 'holding')
        if kind not in ('holding', 'input'):
            raise TypeError(f'{field}: type 只能是 holding 或 input')
        norm.append({
            'field': field,
            'type': kind,
            'register': int(item.get('register', 0)),
            'count': max(1, int(item.get('count', 1))),
            'scale': float(item.get('scale', 1.0)),
            'offset': float(item.get('offset', 0.0)),
            'unit': str(item.get('unit') or ''),
        })
    return cfg, norm


def _read(client, point, unit):
    """兼容 pymodbus 3.x 不同小版本的 slave/device_id 参数。"""
    fn = client.read_holding_registers if point['type'] == 'holding' else client.read_input_registers
    last = None
    for key in ('slave', 'device_id'):
        try:
            return fn(point['register'], count=point['count'], **{key: unit})
        except TypeError as exc:
            last = exc
    raise last


def read_values(client, points, unit):
    out = {}
    for point in points:
        resp = _read(client, point, unit)
        regs = getattr(resp, 'registers', None)
        if not regs:
            continue
        raw = regs[0]
        out[point['field']] = round(raw * point['scale'] + point['offset'], 3)
    return out


def build_env(values):
    payload = {'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
               'dev_id': 'modbus-bridge'}
    payload.update(values)
    return payload


def main():
    ap = argparse.ArgumentParser(description='Modbus -> 禾眸智鉴 MQTT 桥')
    ap.add_argument('--map', required=True, help='寄存器映射 JSON')
    ap.add_argument('--dry-run', action='store_true', help='只校验映射，不连设备')
    ap.add_argument('--once', action='store_true', help='只读一轮就退出')
    args = ap.parse_args()

    cfg, points = load_map(args.map)
    if args.dry_run:
        print(json.dumps({'mode': cfg.get('mode', 'tcp'), 'points': points},
                         ensure_ascii=False, indent=2))
        return 0

    try:
        import paho.mqtt.client as mqtt
        from pymodbus.client import ModbusSerialClient, ModbusTcpClient
    except ImportError as exc:
        print(f'缺少依赖：{exc}\n请先执行 pip install -r requirements-hardware.txt')
        return 2

    mode = str(cfg.get('mode') or 'tcp')
    if mode == 'rtu':
        client = ModbusSerialClient(
            port=str(cfg.get('serial_port') or 'COM3'),
            baudrate=int(cfg.get('baudrate', 9600)),
            timeout=float(cfg.get('timeout', 2)),
        )
    else:
        client = ModbusTcpClient(
            host=str(cfg.get('host') or '127.0.0.1'),
            port=int(cfg.get('port', 502)),
            timeout=float(cfg.get('timeout', 2)),
        )
    if not client.connect():
        print('Modbus 连接失败')
        return 1

    mqtt_cfg = cfg.get('mqtt') or {}
    mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    mq.connect(str(mqtt_cfg.get('host') or '127.0.0.1'),
               int(mqtt_cfg.get('port', 1883)), keepalive=30)
    mq.loop_start()
    topic = str(mqtt_cfg.get('topic') or 'testtopic/farm/sensor/env')
    unit = int(cfg.get('unit', 1))
    interval = max(0.5, float(cfg.get('interval', 3.0)))
    print(f'Modbus {mode} 已连接，发布到 {topic}，Ctrl+C 退出')

    try:
        while True:
            values = read_values(client, points, unit)
            mq.publish(topic, json.dumps(build_env(values), ensure_ascii=False), qos=0)
            if args.once:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        print('\n已停止')
    finally:
        mq.loop_stop()
        mq.disconnect()
        client.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
