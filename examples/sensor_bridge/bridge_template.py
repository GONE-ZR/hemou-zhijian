"""最小传感器桥模板：把任意数据源映射成禾眸智鉴的 MQTT 话题。

用法：
    python examples/sensor_bridge/bridge_template.py --host 127.0.0.1 --port 1883

把它当作起点：把 gen_env() / gen_pest() 换成你的串口、Modbus、PLC 或 HTTP 数据源，
其余发布逻辑不用改。
"""
import argparse
import json
import random
import time

import paho.mqtt.client as mqtt


def gen_env(i):
    """生成一帧环境数据；真实项目里换成传感器读数。"""
    return {
        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
        'dev_id': 'sensor-001',
        'temp': round(24 + random.uniform(-2, 4), 1),
        'humidity': round(70 + random.uniform(-8, 12), 1),
        'soil_temp': round(22 + random.uniform(-1, 2), 1),
        'soil_moisture': round(60 + random.uniform(-5, 5), 1),
        'light': round(20000 + random.uniform(-5000, 8000)),
        'co2': round(520 + random.uniform(-60, 80)),
        'rain': 0,
        'rain_forecast': 0,
    }


def gen_pest(i):
    """生成一帧虫情数据；真实项目里换成视觉识别结果。"""
    count = max(0, int(4 + random.uniform(-3, 4)))
    return {
        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
        'dev_id': 'cam-001',
        'count': count,
        'count_low': max(0, int(count * 0.75)),
        'count_high': int(count * 1.25),
        'classes': {'Corn Borers': count},
    }


def main():
    ap = argparse.ArgumentParser(description='禾眸智鉴传感器桥模板')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=1883)
    ap.add_argument('--prefix', default='testtopic/farm')
    ap.add_argument('--env-topic', default='sensor/env')
    ap.add_argument('--pest-topic', default='vision/pest')
    ap.add_argument('--interval', type=float, default=3.0)
    args = ap.parse_args()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()
    print(f'已连接 {args.host}:{args.port}，前缀 {args.prefix}，Ctrl+C 退出')

    i = 0
    try:
        while True:
            env = gen_env(i)
            client.publish(f'{args.prefix}/{args.env_topic}',
                           json.dumps(env, ensure_ascii=False), qos=0)
            if i % 2 == 0:
                pest = gen_pest(i)
                client.publish(f'{args.prefix}/{args.pest_topic}',
                               json.dumps(pest, ensure_ascii=False), qos=0)
            i += 1
            time.sleep(max(0.5, args.interval))
    except KeyboardInterrupt:
        print('\n已停止')
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == '__main__':
    main()
