# -*- coding: utf-8 -*-
"""MQTT 桥：订阅仿真平台/ MQTTX 的数据，发布控制指令与农事提醒。

- 断线自动重连（paho 自带 + 外层 backoff）
- 消息去重（同一 topic 相同 payload 在 1 秒内只处理一次）
- 兼容 paho-mqtt 1.x / 2.x 回调签名
"""
import json
import threading
import time
import uuid

import paho.mqtt.client as mqtt

try:  # paho-mqtt >= 2.0
    from paho.mqtt.client import CallbackAPIVersion
    _HAS_V2 = True
except Exception:  # pragma: no cover
    _HAS_V2 = False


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


class MqttBridge:
    def __init__(self, cfg, on_message, on_status, log=None):
        self.cfg = cfg
        self.topics = cfg['topics']
        self.on_message = on_message      # (topic, payload_str, qos, retain, parsed) -> None
        self.on_status = on_status        # (connected: bool, text: str) -> None
        self.log = log or (lambda m: None)
        self.connected = False
        self.msg_count = 0
        self.last_ts = None
        self.last_error = ''
        self.error_count = 0
        self._dedup = {}
        self._lock = threading.Lock()
        self._client = self._build()

    # ---------- 内部 ----------
    def _build(self):
        cid = '%s-%s' % (self.cfg.get('client_id', 'hemou-backend'), uuid.uuid4().hex[:6])
        if _HAS_V2:
            client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=cid, protocol=mqtt.MQTTv311)
        else:  # pragma: no cover
            client = mqtt.Client(client_id=cid, protocol=mqtt.MQTTv311)
        if self.cfg.get('username'):
            client.username_pw_set(self.cfg['username'], self.cfg.get('password') or None)
        tls = self.cfg.get('tls') or {}
        if tls.get('enabled') and tls.get('ca_cert'):
            client.tls_set(ca_certs=tls['ca_cert'])
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.on_publish = self._on_publish
        return client

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        ok = (getattr(rc, 'value', rc) == 0) or rc == 0
        self.connected = bool(ok)
        if ok:
            try:
                for key, base in self.topics.items():
                    client.subscribe(base + '/#', qos=1 if key == 'cmd' else 0)
                    client.subscribe(base, qos=1 if key == 'cmd' else 0)
                # 2026-11-17：边缘网关状态与执行通道状态 —— 让后台/大屏实时同步
                # IVS 仿真平台上实际连接的设备（发现清单 + 通道开关）
                client.subscribe('hemou/field01/gateway/status', qos=0)
                client.subscribe('hemou/field01/relay/status', qos=0)
            except Exception as e:                            # 订阅失败不能拖垮连接
                self.last_error = '订阅失败: %s' % e
                self.log('[MQTT] ' + self.last_error)
            self._notify(True, '已连接 %s:%s，已订阅 %s/*' %
                         (self.cfg['host'], self.cfg['port'], ','.join(self.topics.values())))
        else:
            self.last_error = '连接被拒绝 rc=%s（检查账号密码）' % rc
            self._notify(False, self.last_error)

    def _on_disconnect(self, client, userdata, *args):
        self.connected = False
        self._notify(False, '连接断开，正在自动重连…')

    def _on_publish(self, *args):
        pass

    def _on_message(self, client, userdata, msg):
        try:
            payload = msg.payload.decode('utf-8', errors='replace').strip()
        except Exception:
            payload = repr(msg.payload)
        key = (msg.topic, payload)
        now = time.time()
        with self._lock:
            last = self._dedup.get(key)
            if last and now - last < 1.0:
                return
            self._dedup[key] = now
            if len(self._dedup) > 500:
                self._dedup = {k: v for k, v in self._dedup.items() if now - v < 60}
            self.msg_count += 1
            self.last_ts = time.strftime('%Y-%m-%d %H:%M:%S')
        parsed = None
        try:
            parsed = json.loads(payload)
        except Exception as exc:
            _log_swallowed(self, 'core/mqtt_bridge.py:132', exc)
        # 回调里的异常绝不能穿回 paho 的网络线程：一旦穿出去，loop 会退出，
        # 而 connected 仍为 True（界面显示“在线”却再也收不到数据）。
        try:
            self.on_message(msg.topic, payload, msg.qos, msg.retain, parsed)
        except Exception as e:                                # noqa: BLE001
            self.error_count += 1
            self.last_error = '%s 处理失败: %s' % (msg.topic, e)
            self.log('[MQTT] 报文处理失败（已跳过，连接保持）：%s' % self.last_error)

    def _notify(self, ok, text):
        try:
            self.on_status(ok, text)
        except Exception as exc:
            _log_swallowed(self, 'core/mqtt_bridge.py:146', exc)

    # ---------- 对外 ----------
    def start(self):
        try:
            self._client.connect_async(self.cfg['host'], int(self.cfg['port']),
                                       keepalive=int(self.cfg.get('keepalive', 30)))
            self._client.loop_start()
        except Exception as e:
            self.last_error = str(e)
            self._notify(False, 'MQTT 启动失败: %s' % e)

    def publish(self, topic, payload, qos=1, retain=False):
        data = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        if not self.connected:
            return False, 'MQTT 未连接，指令未发出'
        info = self._client.publish(topic, data, qos=qos, retain=retain)
        return (info.rc == 0), ('已发布 QoS%d → %s' % (qos, topic) if info.rc == 0 else '发布失败 rc=%s' % info.rc)

    def stop(self):
        try:
            self._client.loop_stop()
            self._client.disconnect()
        except Exception as exc:
            _log_swallowed(self, 'core/mqtt_bridge.py:170', exc)
