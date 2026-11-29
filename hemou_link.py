# -*- coding: utf-8 -*-
"""禾眸智鉴 · 数据链路翻译桥 v2（hemou-link）

桥接 边缘网关(hemou/field01 主题组) 与 禾眸决策后台(testtopic/farm 主题组)，两边代码都不用改：
上行：网关遥测重命名后转后台环境数据；下行：后台继电器指令翻译成网关继电器命令；
回执：网关继电器状态转后台平台回执。只翻译 wired 为真的真实接线通道。

v2 新增 IVS 端口看门狗：IVS 每次打开或重载画布，网关 TCP 监听端口都会漂移，
静态配置必断。看门狗线程每 10 秒枚举 IVS 进程监听端口并用 Ping 帧探测，
有应答的端口即活画布；与网关当前端口不同时自动发 MQTT 热重配，链路自愈。
"""
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time

import paho.mqtt.client as mqtt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, 'frozen', False):
    # 随 exe 一起打包运行时，脚本在 _internal；日志/端口状态要写到 exe 同级 data/
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
LOG_PATH = os.path.join(BASE_DIR, 'data', 'link.log')
LOG_MAX_BYTES = 1 * 1024 * 1024          # 日志超过 1MB 轮转
PORT_STATE = os.path.join(BASE_DIR, 'data', 'ivs_port.json')
IVS_HOST = '192.168.56.1'
PING_FRAME = bytes.fromhex('A50000FFFFFFFFFF5A')
WATCH_INTERVAL_S = 10

# 后台继电器编号 → (网关 relay_alias, 通道)
# 2026-11-21 对齐当前画布（ivms.ivms）：单继电器组 03（节点地址 2003），
# 接线 ch1=土壤喷灌 ch2=农药喷灌 ch3=杀虫灯 ch4=照明灯（画布连线逐字对应）
# 2026-11-24 对齐 v4.0.ivms：画布只有 0x2019 / 0x201A + 两个智能插座。
# 1 号 = 深井主抽水泵 → relay_04 ch1；2/3/4 号（旧 0x2003 节点）已未接线，不再映射。
CMD_MAP = {1: ('04', 1),
           9: ('04', 2), 10: ('04', 3), 11: ('04', 4),
           12: ('05', 1), 13: ('05', 2),
           14: ('06', 1), 15: ('07', 1)}
# 网关 (relay_alias, 通道) → 后台继电器编号
ACK_MAP = {('04', 1): 1,
           ('04', 2): 9, ('04', 3): 10, ('04', 4): 11,
           ('05', 1): 12, ('05', 2): 13,
           ('06', 1): 14, ('07', 1): 15}
# 网关 metrics 键 → 后台标准字段
# 2026-11-21：补 5 路画布模拟器（PH/氨氮/大气压/火焰/红外热感），原来只放行 6 个环境字段
FIELD_MAP = {'air_temp': 'temp', 'air_hum': 'humidity', 'soil_temp': 'soil_temp',
             'soil_hum': 'soil_moisture', 'lux': 'light', 'co2': 'co2',
             'ph': 'ph', 'nh3': 'nh3', 'pressure': 'pressure',
             'flame': 'flame', 'infrared': 'infrared',
             'pm25': 'pm25', 'smoke': 'smoke', 'angle': 'angle',
             'vibration': 'vibration', 'level': 'level', 'sound': 'sound',
             'beam': 'beam',
             # 2026-11-24：v4.0 画布新增 6 路（水温/株高/闸门/拉力/转速/急停）
             'water_temp': 'water_temp', 'height': 'height',
             'gate_pos': 'gate_pos', 'fert_weight': 'fert_weight',
             'pump_rpm': 'pump_rpm', 'estop': 'estop'}

TOPIC_TELEMETRY = 'hemou/field01/telemetry'
TOPIC_RELAY_STATUS = 'hemou/field01/relay/status'
TOPIC_RELAY_CMD = 'hemou/field01/relay/cmd'
TOPIC_BACKEND_CMD = 'testtopic/farm/cmd/device'
TOPIC_BACKEND_ENV = 'testtopic/farm/sensor/env'
TOPIC_BACKEND_ACK = 'testtopic/farm/device/ack'
TOPIC_BACKEND_NOTIFY = 'testtopic/farm/notify/water_fertilizer'
TELEMETRY_STALE_S = 300          # 超过这么久没有遥测 → 判链路失联
TELEMETRY_REALERT_S = 600        # 失联期间每 10 分钟再提醒一次（不刷屏）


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


def load_mqtt_cfg():
    with open(os.path.join(BASE_DIR, 'config.json'), 'r', encoding='utf-8') as f:
        cfg = json.load(f)
    # 2026-11-17 修复：config.json 里的 mqtt.password 是 DPAPI 密文（dpapi:v1:...），
    # 之前原样当口令发给 broker → 被拒（Not authorized），整条链路静默断掉，
    # 表现出来就是"仿真平台改了数据，后台很久/永远不同步"。这里与 app.py 同样先解密。
    try:
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        from core import secrets as secrets_mod
        cfg, errs = secrets_mod.unprotect_tree(cfg)
        if errs:
            log.warning('MQTT 口令解密失败：%s', errs)
    except Exception as e:                                    # noqa: BLE001
        log.warning('MQTT 口令解密不可用（%s），按原值尝试连接', e)
    m = cfg['mqtt']
    return {'host': m['host'], 'port': int(m.get('port', 1883)),
            'username': m.get('username', ''), 'password': m.get('password', '')}


def make_client():
    """paho 1.x / 2.x 兼容创建。"""
    if hasattr(mqtt, 'CallbackAPIVersion'):
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                           client_id='hemou-link-%d' % (int(time.time()) % 100000),
                           protocol=mqtt.MQTTv311)
    return mqtt.Client(client_id='hemou-link-%d' % (int(time.time()) % 100000),
                       protocol=mqtt.MQTTv311)


log = logging.getLogger('hemou-link')


def setup_log():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    from logging.handlers import RotatingFileHandler
    handler = RotatingFileHandler(LOG_PATH, maxBytes=LOG_MAX_BYTES,
                                  backupCount=1, encoding='utf-8')
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s [%(levelname)s] %(message)s',
                        datefmt='%Y-%m-%d %H:%M:%S',
                        handlers=[handler, logging.StreamHandler(sys.stdout)])



# ---------------- IVS 端口看门狗 ----------------
def ivs_pids():
    """IVS.exe 的 PID 集合（tasklist 解析，不引入 psutil 依赖）。"""
    try:
        out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq IVS.exe', '/NH', '/FO', 'CSV'],
                             capture_output=True, encoding='utf-8', errors='replace', timeout=10).stdout
        return set(int(m.group(1)) for m in re.finditer(r'"IVS\.exe","(\d+)"', out))
    except Exception:
        return set()


def ivs_endpoints():
    """IVS.exe 实际监听的所有 (ip, port)。

    2026-11-24 实测：IVS 重新打开后会绑到当前活动网卡（例如 10.x），
    写死 192.168.56.1 会让看门狗、重连、自检全部失效。
    """
    pids = ivs_pids()
    if not pids:
        return []
    out = []
    try:
        raw = subprocess.run(['netstat', '-ano'], capture_output=True,
                             encoding='utf-8', errors='replace', timeout=15).stdout
        for m in re.finditer(r'TCP\s+(\S+):(\d+)\s+\S+\s+LISTENING\s+(\d+)', raw):
            ip, port, pid = m.group(1), int(m.group(2)), int(m.group(3))
            if pid in pids and ip not in ('0.0.0.0', '[::]', '::'):
                ep = (ip, port)
                if ep not in out:
                    out.append(ep)
    except Exception as exc:
        _log_swallowed(None, 'hemou_link.py:177', exc)
    return out


def ivs_listen_ports():
    """兼容旧接口：只返回端口集合。"""
    return {port for _, port in ivs_endpoints()}


def probe_endpoint(ip, port, timeout=2.0):
    """向指定 (ip, port) 发一条 Ping 帧；收到字节 = 活画布。"""
    try:
        s = socket.create_connection((ip, port), timeout=timeout)
        s.settimeout(timeout)
        s.sendall(PING_FRAME)
        buf = b''
        dl = time.time() + timeout
        while time.time() < dl and not buf:
            try:
                d = s.recv(256)
                if not d:
                    break
                buf += d
            except socket.timeout:
                break
        s.close()
        return len(buf) > 0
    except OSError:
        return False


def probe_port(port, timeout=2.0):
    """兼容旧接口：在已发现的端点上探测该端口。"""
    for ip, p in ivs_endpoints():
        if p == port and probe_endpoint(ip, port, timeout):
            return True
    return False


def _read_tracked_port():
    try:
        with open(PORT_STATE, 'r', encoding='utf-8') as f:
            return int(json.load(f).get('ivs_port'))
    except Exception:
        return 4000


def _write_tracked_port(port, ip=None):
    try:
        with open(PORT_STATE, 'r', encoding='utf-8') as f:
            state = json.load(f)
    except Exception:
        state = {}
    state['ivs_port'] = port
    if ip:
        state['ivs_ip'] = ip
    state['ts'] = time.strftime('%Y-%m-%d %H:%M:%S')
    with open(PORT_STATE, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _read_tracked_endpoint():
    """读上次记录的 (ip, port)；没记录就退回 IVS_HOST:4000。"""
    try:
        with open(PORT_STATE, 'r', encoding='utf-8') as f:
            st = json.load(f)
        return str(st.get('ivs_ip') or IVS_HOST), int(st.get('ivs_port') or 4000)
    except Exception:
        return IVS_HOST, 4000


class PortWatchdog(threading.Thread):
    """自动追踪活画布端口：漂移时记录新端口并经 MQTT 热重配网关。"""

    def __init__(self, client, cfg):
        super().__init__(daemon=True, name='ivs-port-watchdog')
        self.client = client
        self.cfg = cfg
        self.tracked_ip, self.tracked = _read_tracked_endpoint()
        self.last_report = 0.0

    def reconfigure_gateway(self, ip, port):
        # 只发改动项：edge_gateway.reconfigure() 现在是合并，不会再清空 mode/轮询间隔
        payload = {'cmd': 'reconfigure',
                   'config': {'mode': 'real', 'ivs_ip': ip, 'ivs_port': port}}
        self.client.publish('hemou/field01/gateway/ctrl',
                            json.dumps(payload, ensure_ascii=False), qos=1)
        log.info('看门狗：IVS 活画布漂移 → 已热重配网关到 %s:%d', ip, port)

    def run(self):
        time.sleep(3)
        while True:
            try:
                live = None
                for ip, p in ivs_endpoints():
                    if probe_endpoint(ip, p):
                        live = (ip, p)
                        break
                now = time.time()
                if live is None:
                    if now - self.last_report > 300:
                        log.info('看门狗：IVS 未运行或所有画布均无应答（等待画布通电/串口连接）')
                        self.last_report = now
                elif live != (self.tracked_ip, self.tracked):
                    self.tracked_ip, self.tracked = live
                    _write_tracked_port(live[1], live[0])
                    self.reconfigure_gateway(live[0], live[1])
                elif now - self.last_report > 300:
                    log.info('看门狗：画布 %s:%d 应答正常', live[0], live[1])
                    self.last_report = now
            except Exception as e:
                log.error('看门狗轮询异常: %s', e)
            time.sleep(WATCH_INTERVAL_S)


class TelemetryWatchdog(threading.Thread):
    """遥测新鲜度看门狗（P2）。

    PortWatchdog 只证明"IVS 画布端口有应答"，不代表数据在流动：
    画布开着、网关掉线、串口没数据，后台照样显示"实时"。这里按最近一次
    遥测时间判断，失联就经 notify 主题推给后台显示提示条。
    """

    def __init__(self, link, stale_s=TELEMETRY_STALE_S):
        super().__init__(daemon=True, name='telemetry-watchdog')
        self.link = link
        self.stale_s = float(stale_s)
        self.last_alert = 0.0
        self.alerted = False
        self.started_at = time.time()

    def _notify(self, kind, msg, extra=None):
        payload = {'kind': kind, 'msg': msg, 'source': 'hemou-link',
                  'ts': time.strftime('%Y-%m-%d %H:%M:%S')}
        if extra:
            payload.update(extra)
        self.link._pub(TOPIC_BACKEND_NOTIFY, payload, qos=0)

    def run(self):
        time.sleep(5)
        while True:
            try:
                now = time.time()
                last = self.link.last_telemetry_at
                stale = (now - last) if last else (now - self.started_at)
                if stale > self.stale_s:
                    if not self.alerted or now - self.last_alert > TELEMETRY_REALERT_S:
                        self.alerted = True
                        self.last_alert = now
                        msg = ('网关尚未上报任何遥测（已等待 %.0f 秒）' % stale
                               if not last else '已 %.0f 秒没有收到网关遥测，请检查画布/串口/网关' % stale)
                        self._notify('link_stale', msg, {'stale_s': int(stale)})
                        log.warning('遥测看门狗：%s', msg)
                elif self.alerted:
                    self.alerted = False
                    self._notify('link_ok', '网关遥测已恢复（最近一次 %.0f 秒前）'
                                 % (now - last), {'stale_s': int(now - last)})
                    log.info('遥测看门狗：遥测已恢复')
            except Exception as e:
                log.error('遥测看门狗异常: %s', e)
            time.sleep(15)


class Link:
    def __init__(self):
        self.cfg = load_mqtt_cfg()
        self.client = make_client()
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.last_telemetry_at = None      # 最近一次收到有效遥测的本地时间
        self.telemetry_count = 0
        if self.cfg.get('username'):
            self.client.username_pw_set(self.cfg['username'], self.cfg['password'])

    # ---------- 连接 ----------
    def start(self):
        self.client.connect_async(self.cfg['host'], self.cfg['port'], keepalive=60)
        self.client.loop_start()

    def _on_connect(self, client, userdata, flags, rc, props=None):
        if hasattr(rc, 'is_failure'):
            rc = 0 if not rc.is_failure else 1
        if rc == 0:
            log.info('翻译桥已连接 %s:%s，订阅双方向主题', self.cfg['host'], self.cfg['port'])
            client.subscribe([
                (TOPIC_TELEMETRY, 0), (TOPIC_RELAY_STATUS, 0),
                (TOPIC_BACKEND_CMD, 1)])
        else:
            log.error('MQTT 连接失败 rc=%s', rc)

    def _on_disconnect(self, client, userdata, rc, *args):
        log.warning('MQTT 断开 rc=%s，将自动重连', rc)

    def _pub(self, topic, payload, retain=False, qos=0):
        try:
            self.client.publish(topic, json.dumps(payload, ensure_ascii=False),
                                qos=qos, retain=retain)
            return True
        except Exception as e:
            log.error('发布 %s 失败: %s', topic, e)
            return False

    # ---------- 上行：遥测 → 环境感知 ----------
    def _on_telemetry(self, payload):
        self.last_telemetry_at = time.time()
        self.telemetry_count += 1
        metrics = payload.get('metrics') if isinstance(payload.get('metrics'), dict) else payload
        env = {}
        for src, dst in FIELD_MAP.items():
            v = metrics.get(src)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                env[dst] = round(float(v), 2)
        if not env:
            return
        env.update({
            'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
            'source': 'gateway(%s)' % payload.get('source', 'ivs'),
            'origin': 'hemou-link',
        })
        self._pub(TOPIC_BACKEND_ENV, env, retain=True)

    # ---------- 下行：后台指令 → 网关继电器 ----------
    def _on_backend_cmd(self, payload):
        # 后台未接线通道发的是"记录型"指令（wired=false），如实跳过，不假装能驱动
        if payload.get('wired') is False:
            return
        rid = payload.get('relay', payload.get('id'))
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            return
        mapped = CMD_MAP.get(rid)
        if not mapped:
            return
        alias, ch = mapped
        state = payload.get('state')
        token = payload.get('token')
        cmd = str(payload.get('cmd') or '')
        on = (state == 1 or token == 1 or cmd.endswith('on')
              or str(payload.get('action', '')).upper() == 'ON')
        if not (on or state == 0 or token == 0 or cmd.endswith('off')):
            return          # 既不是明确的 on 也不是 off，宁可不发
        out = {
            'relay': alias, 'ch': ch,
            'action': 'ON' if on else 'OFF',
            'source': 'hemou-backend',
            'reason': payload.get('reason', ''),
            'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
        }
        if payload.get('duration_s'):
            out['duration_s'] = payload['duration_s']
        log.info('下行指令: 后台继电器%d → 网关 %s ch%d %s', rid, alias, ch, out['action'])
        self._pub(TOPIC_RELAY_CMD, out, qos=1)

    # ---------- 上行：网关回执 → 后台平台回执 ----------
    def _on_relay_status(self, payload):
        result = str(payload.get('result') or '').upper()
        if result == 'SYNC':
            return          # 每 2 秒的状态同步不算执行回执，否则刷掉真实回执
        alias = str(payload.get('relay') or '')
        try:
            ch = int(payload.get('ch') or 1)
        except (TypeError, ValueError):
            ch = 1
        rid = ACK_MAP.get((alias, ch))
        if rid is None:
            return
        ok = result in ('OK',)
        reason = payload.get('reason') or payload.get('message') or ''
        state = payload.get('state') or ('ON' if payload.get('channels') else 'OFF')
        msg = ('继电器%02d 通道%d %s' % (rid, ch, state)) if not reason else str(reason)[:120]
        ack = {
            'relay': rid, 'result': 'ok' if ok else 'fail',
            'msg': msg, 'action': state,
            'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
            'origin': 'hemou-link',
        }
        self._pub(TOPIC_BACKEND_ACK, ack, qos=0)
        log.info('回执: %s → 后台继电器%d %s %s', alias, rid, ack['result'], msg)

    # ---------- 分发 ----------
    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode('utf-8'))
        except Exception:
            return
        try:
            if msg.topic == TOPIC_TELEMETRY:
                self._on_telemetry(payload)
            elif msg.topic == TOPIC_BACKEND_CMD:
                self._on_backend_cmd(payload)
            elif msg.topic == TOPIC_RELAY_STATUS:
                self._on_relay_status(payload)
        except Exception as e:
            log.error('处理 %s 异常: %s', msg.topic, e)


def main():
    setup_log()
    link = Link()
    link.start()
    PortWatchdog(link.client, load_mqtt_cfg()).start()
    stale_s = TELEMETRY_STALE_S
    try:
        with open(os.path.join(BASE_DIR, 'config.json'), 'r', encoding='utf-8') as f:
            stale_s = int((json.load(f).get('link') or {}).get('telemetry_stale_s') or stale_s)
    except Exception as exc:
        _log_swallowed(None, 'hemou_link.py:485', exc)
    TelemetryWatchdog(link, stale_s).start()
    log.info('禾眸数据链路翻译桥 v2 启动（IVS网关 ⇄ 禾眸后台，含端口看门狗 + 遥测看门狗）')
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
