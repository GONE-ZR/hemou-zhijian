"""
禾眸智鉴 — 边缘网关 (Edge Gateway)
基于官方 kv_wsn 9字节协议与 paho-mqtt，桥接 IVS 虚拟仿真平台 (TCP Socket) 与 MQTT Broker。
支持：
  1. 全类型 kv_wsn 传感器/执行器解析与指令下发（0x31/0x32/0x33/0x34/0x20/0x10/0x80/0xB0/0x43/0x44/0x49...）
  2. 动态设备注册表热加载 (sensors / actuators / interlocks)
  3. 真实 IVS 实机数据 + 自定义虚拟环境模拟同步流式采集
  4. 通用 L1 边缘安全联锁拦截
  5. 运行时热重连 (reconfigure) 与 Ping 扫描节点自动发现
"""
import argparse
import copy
import json
import logging
import math
import os
import random
import signal
import socket
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import paho.mqtt.client as mqtt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import config
import kv_codec

if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
from ivs_client import RealIvsClient  # noqa: F401  （再导出：搬去 gateway/ivs_client.py）
from ivs_client import log  # noqa: F401

# =========================================================================
#  共享辅助：MQTT 客户端创建 & L1 联锁评估
# =========================================================================

from mqtt_util import create_mqtt_client, mqtt_reason_text  # noqa: F401  （再导出：搬去 gateway/mqtt_util.py）

from interlock import _is_relay_channel_on, evaluate_interlocks  # noqa: F401  （再导出：搬去 gateway/interlock.py）

# =========================================================================
#  RealIvsClient —— 官方 kv_wsn 9 字节协议 TCP Socket 驱动
# =========================================================================

# =========================================================================
#  EdgeGateway —— 主边缘网关（IVS Socket + 虚拟模拟 ⇄ MQTT Broker）
# =========================================================================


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


class EdgeGateway:
    """
    核心边缘网关：
      - 支持真实 IVS (mode='real') 与离线模拟 (mode='mock')
      - 任何模式下都支持用户自定义的虚拟模拟传感器/执行器实时流式上报
      - 独立 MQTT 客户端收发 telemetry / relay / device / gateway 主题
      - 支持动态设备注册表热重载 update_registry() 与连接热重连 reconfigure()
    """

    def __init__(
        self,
        cfg: Optional[dict] = None,
        registry: Optional[dict] = None,
    ):
        self.cfg = copy.deepcopy(cfg or config.load_runtime_config())
        self.registry = copy.deepcopy(registry or config.load_device_registry())
        self._lock = threading.Lock()
        self._running = False
        self._ping_event = threading.Event()
        # 网页点【重连数据网关】时置位：下一轮循环立刻断开并重建 IVS 会话，
        # 因为 IVS 的 4000 端口按「TCP 会话快照」推值，只有新会话才看得到画布最新值。
        self._force_reconnect = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None

        self._mqtt_connected = False
        self._mqtt_error = ""
        self._latest_metrics: Dict[str, Any] = {}

        # 运行时虚拟传感值 & 模拟态
        self._virtual_values: Dict[str, float] = {}
        self._mock_values: Dict[str, float] = {}
        self._actuator_states: Dict[str, Dict[str, Any]] = {}
        self._last_tube_sent: Dict[str, str] = {}

        self._sync_state_from_registry()

        self.ivs = RealIvsClient(
            ip=self.cfg.get("ivs_ip", ""),
            port=self.cfg.get("ivs_port", 4000),
            on_actuator_frame=self._on_ivs_actuator_frame,
        )

        self.mqtt_client: Optional[mqtt.Client] = None
        self._init_mqtt_client()

    # ── 注册表同步与状态初始化 ──

    def _sync_state_from_registry(self) -> None:
        with self._lock:
            for s in self.registry.get("sensors", []):
                sid = s["id"]
                val = float(s.get("sim_value", 0.0))
                self._virtual_values.setdefault(sid, val)
                self._mock_values.setdefault(sid, val)

            for a in self.registry.get("actuators", []):
                aid = a["id"]
                kind = a["kind"]
                if aid not in self._actuator_states:
                    if kind == "relay_group":
                        self._actuator_states[aid] = {"kind": kind, "channels": [False, False, False, False]}
                    elif kind == "digital_tube":
                        self._actuator_states[aid] = {"kind": kind, "state": "OFF", "value": "0000"}
                    elif kind == "electric_curtain":
                        self._actuator_states[aid] = {"kind": kind, "state": "STOP"}
                    elif kind == "door_alarm":
                        self._actuator_states[aid] = {"kind": kind, "state": "DISARMED", "alarm": False}
                    else:
                        self._actuator_states[aid] = {"kind": kind, "state": "OFF"}

    def update_registry(self, new_registry: dict) -> None:
        with self._lock:
            self.registry = copy.deepcopy(new_registry)
        self._sync_state_from_registry()
        self.trigger_ping()

    def set_virtual_sensor_value(
        self,
        sensor_id: str,
        value: float,
        sim_mode: Optional[str] = None,
    ) -> Optional[float]:
        with self._lock:
            target = next((s for s in self.registry.get("sensors", []) if s["id"] == sensor_id), None)
            if not target:
                return None
            lo = float(target.get("sim_min", -1e6))
            hi = float(target.get("sim_max", 1e6))
            clamped = round(max(lo, min(hi, float(value))), 2)
            target["sim_value"] = clamped
            if sim_mode in ("manual", "random_walk", "sine"):
                target["sim_mode"] = sim_mode
            self._virtual_values[sensor_id] = clamped
            self._mock_values[sensor_id] = clamped
        self.trigger_ping()
        return clamped

    # ── MQTT 客户端管理 ──

    def _init_mqtt_client(self) -> None:
        client_id = f"{config.MQTT_CLIENT_EDGE}-{os.getpid()}-{int(time.time() * 1000) % 10000}"
        self.mqtt_client = create_mqtt_client(
            client_id=client_id,
            username=(self.cfg.get("mqtt_username") or "").strip(),
            password=self.cfg.get("mqtt_password") or "",
            on_connect=self._on_mqtt_connect,
            on_message=self._on_mqtt_message,
            on_disconnect=self._on_mqtt_disconnect,
        )

    def _connect_mqtt(self) -> None:
        host = self.cfg.get("mqtt_host", "127.0.0.1")
        port = int(self.cfg.get("mqtt_port", 1883))
        try:
            self.mqtt_client.connect_async(host, port, keepalive=60)
            self.mqtt_client.loop_start()
        except Exception as exc:
            self._mqtt_error = str(exc)
            log.error("Edge MQTT 启动异常: %s", exc)

    def _on_mqtt_connect(self, client, userdata, flags, rc) -> None:
        if rc == 0:
            self._mqtt_connected = True
            self._mqtt_error = ""
            log.info("Edge MQTT 已连接 → %s:%s", self.cfg.get("mqtt_host"), self.cfg.get("mqtt_port"))
            client.subscribe(config.TOPIC_RELAY_CMD, qos=1)
            client.subscribe(config.TOPIC_DEVICE_CMD, qos=1)
            client.subscribe(config.TOPIC_GATEWAY_CTRL, qos=1)
        else:
            self._mqtt_connected = False
            self._mqtt_error = f"MQTT 连接失败: {mqtt_reason_text(rc)}"
            log.error(self._mqtt_error)

    def _on_mqtt_disconnect(self, client, userdata, rc) -> None:
        self._mqtt_connected = False
        if rc != 0:
            self._mqtt_error = f"MQTT 断开: {mqtt_reason_text(rc)}"
            log.warning("Edge MQTT 意外断开 (%s)，将自动重连…", mqtt_reason_text(rc))

    def _publish_mqtt(self, topic: str, payload: dict, qos: int = 0) -> None:
        if self.mqtt_client and self._mqtt_connected:
            try:
                self.mqtt_client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=qos)
            except Exception as exc:
                log.debug("Edge MQTT 发布失败 (%s): %s", topic, exc)

    # ── 执行器查找与回传同步 ──

    def _find_actuator(
        self,
        actuator_id: Optional[str] = None,
        relay_alias: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            actuators = list(self.registry.get("actuators", []))

        if actuator_id:
            for a in actuators:
                if a["id"] == actuator_id:
                    return a
        if relay_alias:
            alias = str(relay_alias).strip()
            alias_pad = alias.zfill(2) if alias.isdigit() else alias
            for a in actuators:
                if a.get("relay_alias") in (alias, alias_pad) or a["id"] == f"relay_{alias_pad}":
                    return a
        return None

    def _find_actuators_by_hw(self, kind: str, addr_int: int) -> List[Dict[str, Any]]:
        matched = []
        with self._lock:
            actuators = list(self.registry.get("actuators", []))
        for a in actuators:
            if a.get("kind") != kind or not a.get("enabled", True):
                continue
            try:
                if kv_codec.parse_ivs_address(a.get("ivs_addr", "")) == addr_int:
                    matched.append(a)
            except ValueError:
                pass
        return matched

    def _on_ivs_actuator_frame(self, decoded: Dict[str, Any]) -> None:
        """收到 IVS 主动/Ping 回传的继电器或执行器帧时，同步到 MQTT"""
        addr_int = decoded["addr_int"]
        if decoded["kind"] == "relay":
            channels = decoded["data"]["channels"]
            for act in self._find_actuators_by_hw("relay_group", addr_int):
                with self._lock:
                    self._actuator_states[act["id"]] = {"kind": "relay_group", "channels": list(channels)}
                alias = act.get("relay_alias") or act["id"]
                status_payload = {
                    "actuator_id": act["id"],
                    "relay": alias,
                    "kind": "relay_group",
                    "channels": channels,
                    "addr_hex": decoded["addr_hex"],
                    "ivs_addr": decoded["ivs_addr"],
                    "result": "SYNC",
                    "ts": round(time.time(), 1),
                }
                self._publish_mqtt(config.TOPIC_RELAY_STATUS, status_payload, qos=0)
                self._publish_mqtt(config.TOPIC_DEVICE_STATUS, status_payload, qos=0)

        elif decoded["kind"] == "actuator":
            akind = decoded.get("actuator_kind", "")
            for act in self._find_actuators_by_hw(akind, addr_int):
                with self._lock:
                    self._actuator_states[act["id"]] = {"kind": akind, **decoded["data"]}
                self._publish_mqtt(
                    config.TOPIC_DEVICE_STATUS,
                    {
                        "actuator_id": act["id"],
                        "kind": akind,
                        "addr_hex": decoded["addr_hex"],
                        "ivs_addr": decoded["ivs_addr"],
                        **decoded["data"],
                        "result": "SYNC",
                        "ts": round(time.time(), 1),
                    },
                    qos=0,
                )

    # ── MQTT 下行控制与事件处理 ──

    def _on_mqtt_message(self, client, userdata, msg: mqtt.MQTTMessage) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as exc:
            log.error("MQTT 消息 JSON 解析失败: %s", exc)
            return

        if msg.topic == config.TOPIC_GATEWAY_CTRL:
            cmd = str(payload.get("cmd", "")).lower()
            if cmd == "ping":
                self.trigger_ping()
            elif cmd == "reload_registry" and isinstance(payload.get("registry"), dict):
                self.update_registry(payload["registry"])
            elif cmd == "reconfigure" and isinstance(payload.get("config"), dict):
                self.reconfigure(payload["config"])
            elif cmd == "set_virtual":
                self.set_virtual_sensor_value(
                    str(payload.get("sensor_id", "")),
                    float(payload.get("value", 0.0)),
                    payload.get("sim_mode"),
                )
            return

        if msg.topic not in (config.TOPIC_RELAY_CMD, config.TOPIC_DEVICE_CMD):
            return

        actuator_id = payload.get("actuator_id")
        relay_alias = payload.get("relay") or payload.get("relay_id")
        act = self._find_actuator(actuator_id=actuator_id, relay_alias=relay_alias)
        if not act:
            log.warning("未找到目标执行器: actuator_id=%s relay=%s", actuator_id, relay_alias)
            return

        aid = act["id"]
        kind = act["kind"]
        channel = int(payload.get("ch") or payload.get("channel") or 1)
        raw_action = str(payload.get("action", "OFF")).strip().upper()
        value = payload.get("value")

        if kind == "relay_group":
            action_bool = raw_action in ("ON", "1", "TRUE", "OPEN", "开启")
            action_norm = "ON" if action_bool else "OFF"
        else:
            action_norm = raw_action

        # ── 通用 L1 边缘安全联锁拦截（含状态互斥） ──
        with self._lock:
            interlocks = list(self.registry.get("interlocks", []))
            metrics_snap = dict(self._latest_metrics)
            states_snap = copy.deepcopy(self._actuator_states)
            current_state = copy.deepcopy(self._actuator_states.get(aid, {}))

        blocked, reason, _ = evaluate_interlocks(
            interlocks, metrics_snap, aid, channel, action_norm, actuator_states=states_snap
        )
        if blocked:
            log.warning("⚠ %s", reason)
            reject_payload = {
                "actuator_id": aid,
                "relay": act.get("relay_alias", aid),
                "kind": kind,
                "ch": channel,
                "state": "OFF",
                "channels": current_state.get("channels"),
                "label": act.get("name", aid),
                "result": "REJECTED_INTERLOCK",
                "reason": reason,
                "message": reason,
                "ts": round(time.time(), 1),
            }
            if kind == "relay_group":
                self._publish_mqtt(config.TOPIC_RELAY_STATUS, reject_payload, qos=1)
            self._publish_mqtt(config.TOPIC_DEVICE_STATUS, reject_payload, qos=1)
            return

        # ── 执行控制 ──
        with self._lock:
            mode = self.cfg.get("mode", "real")

        if kind == "virtual_switch" or mode == "mock":
            self._execute_simulated_actuator(act, channel, action_norm, value)
            return

        try:
            addr_int = kv_codec.parse_ivs_address(act.get("ivs_addr", ""))
            res = self.ivs.send_actuator_command(
                kind=kind,
                addr_int=addr_int,
                action=action_norm,
                channel=channel,
                value=value,
            )
            with self._lock:
                if kind == "relay_group":
                    self._actuator_states[aid] = {"kind": kind, "channels": list(res["channels"])}
                else:
                    self._actuator_states[aid] = {"kind": kind, **{k: v for k, v in res.items() if k != "frame"}}

            out_payload = {
                "actuator_id": aid,
                "relay": act.get("relay_alias", aid),
                "kind": kind,
                "ch": channel,
                "state": res.get("state", action_norm),
                "channels": res.get("channels"),
                "value": res.get("value"),
                "addr_hex": f"{addr_int:02X}",
                "ivs_addr": kv_codec.default_ivs_addr_str(kv_codec.ACTUATOR_TYPES[kind]["type_int"], addr_int),
                "label": act.get("name", aid),
                "result": "OK",
                "ts": round(time.time(), 1),
            }
            if kind == "relay_group":
                self._publish_mqtt(config.TOPIC_RELAY_STATUS, out_payload, qos=1)
            self._publish_mqtt(config.TOPIC_DEVICE_STATUS, out_payload, qos=1)

        except Exception as exc:
            log.error("IVS 执行器下发失败 (%s): %s", aid, exc)
            err_payload = {
                "actuator_id": aid,
                "relay": act.get("relay_alias", aid),
                "kind": kind,
                "ch": channel,
                "state": current_state.get("state", "OFF"),
                "channels": current_state.get("channels"),
                "label": act.get("name", aid),
                "result": "ERROR",
                "reason": str(exc),
                "ts": round(time.time(), 1),
            }
            if kind == "relay_group":
                self._publish_mqtt(config.TOPIC_RELAY_STATUS, err_payload, qos=1)
            self._publish_mqtt(config.TOPIC_DEVICE_STATUS, err_payload, qos=1)

    def _execute_simulated_actuator(self, act: Dict[str, Any], channel: int, action: str, value: Any) -> None:
        aid = act["id"]
        kind = act["kind"]
        with self._lock:
            st = self._actuator_states.setdefault(aid, {"kind": kind})
            if kind == "relay_group":
                chs = list(st.get("channels") or [False, False, False, False])
                chs[channel - 1] = action in ("ON", "1", "TRUE", "OPEN")
                st["channels"] = chs
                state_str = "ON" if chs[channel - 1] else "OFF"
            elif kind == "digital_tube":
                val_str = kv_codec.sanitize_digital_tube_text(value if value is not None else st.get("value", "0000"))
                state_str = "OFF" if action in ("OFF", "0", "FALSE", "CLOSE") else "ON"
                st["state"] = state_str
                st["value"] = val_str
            elif kind == "electric_curtain":
                state_str = "OPEN" if action in ("OPEN", "ON", "1") else ("CLOSE" if action in ("CLOSE", "OFF", "2") else "STOP")
                st["state"] = state_str
            elif kind == "door_alarm":
                state_str = "ARMED" if action in ("ARM", "ON", "1") else "DISARMED"
                st["state"] = state_str
            else:
                state_str = "ON" if action in ("ON", "1", "TRUE", "OPEN") else "OFF"
                st["state"] = state_str
            st_copy = copy.deepcopy(st)

        payload = {
            "actuator_id": aid,
            "relay": act.get("relay_alias", aid),
            "kind": kind,
            "ch": channel,
            "state": state_str,
            "channels": st_copy.get("channels"),
            "value": st_copy.get("value"),
            "label": act.get("name", aid),
            "result": "OK",
            "ts": round(time.time(), 1),
        }
        if kind == "relay_group":
            self._publish_mqtt(config.TOPIC_RELAY_STATUS, payload, qos=1)
        self._publish_mqtt(config.TOPIC_DEVICE_STATUS, payload, qos=1)

    # ── 传感与虚拟模拟采集 ──

    def _step_simulated_value(self, sensor: Dict[str, Any], store: Dict[str, float]) -> Any:
        sid = sensor["id"]
        lo = float(sensor.get("sim_min", 0.0))
        hi = float(sensor.get("sim_max", 100.0))
        step = float(sensor.get("sim_step", 1.0))
        sim_mode = sensor.get("sim_mode", "manual")
        cur = float(store.get(sid, sensor.get("sim_value", (lo + hi) / 2.0)))

        if sim_mode == "sine":
            mid = (lo + hi) / 2.0
            amp = (hi - lo) / 2.0
            nxt = mid + amp * math.sin(time.time() * 0.25)
        elif sim_mode == "random_walk":
            nxt = max(lo, min(hi, cur + random.uniform(-step, step)))
        else:
            nxt = max(lo, min(hi, cur))

        store[sid] = nxt
        if sensor.get("value_type") == "boolean":
            return 1 if nxt >= (lo + hi) / 2.0 else 0
        if sensor.get("metric_key") in ("lux", "co2", "pm25", "liquid_level", "distance"):
            return int(round(nxt))
        return round(nxt, 1)

    def _collect_metrics(self, mode: str) -> Tuple[Dict[str, Any], str]:
        with self._lock:
            sensors = [copy.deepcopy(s) for s in self.registry.get("sensors", []) if s.get("enabled", True)]

        metrics: Dict[str, Any] = {}
        has_ivs = False
        has_virtual = False

        for s in sensors:
            mkey = s["metric_key"]
            stype = s.get("source_type", "virtual")

            if stype == "virtual":
                has_virtual = True
                metrics[mkey] = self._step_simulated_value(s, self._virtual_values)
            else:
                if mode == "mock":
                    # mock 模式下对 IVS 传感器按 random_walk 仿真
                    sim_sensor = dict(s)
                    if sim_sensor.get("sim_mode") == "manual":
                        sim_sensor["sim_mode"] = "random_walk"
                    metrics[mkey] = self._step_simulated_value(sim_sensor, self._mock_values)
                else:
                    val = self.ivs.get_sensor_field(
                        s.get("dev_type", "0x31"),
                        s.get("ivs_addr", "*"),
                        s.get("field", "value"),
                    )
                    if val is not None:
                        has_ivs = True
                        metrics[mkey] = val

        if mode == "mock":
            source = "mock"
        elif has_ivs and has_virtual:
            source = "ivs+virtual"
        elif has_ivs:
            source = "ivs"
        elif has_virtual:
            source = "virtual"
        else:
            source = "ivs"

        return metrics, source

    def _sync_bound_digital_tubes(self, metrics: Dict[str, Any]) -> None:
        """若用户添加了绑定某传感指标的数码管 (0x10)，自动将实时值刷新到 IVS 数码管"""
        with self._lock:
            mode = self.cfg.get("mode", "real")
            tubes = [
                copy.deepcopy(a)
                for a in self.registry.get("actuators", [])
                if a.get("kind") == "digital_tube" and a.get("enabled", True) and a.get("bind_metric")
            ]
        if mode != "real" or not self.ivs.connected or not tubes:
            return

        for tube in tubes:
            mkey = tube["bind_metric"]
            if mkey not in metrics:
                continue
            formatted = kv_codec.sanitize_digital_tube_text(metrics[mkey])
            if self._last_tube_sent.get(tube["id"]) == formatted:
                continue
            try:
                addr_int = kv_codec.parse_ivs_address(tube.get("ivs_addr", "1001"))
                self.ivs.send_actuator_command("digital_tube", addr_int, "ON", value=formatted)
                self._last_tube_sent[tube["id"]] = formatted
            except Exception as exc:
                log.debug("数码管自动刷新失败 (%s): %s", tube["id"], exc)

    # ── 状态构造与节点发现标注 ──

    def get_status(self) -> dict:
        with self._lock:
            mode = self.cfg.get("mode", "real")
            ivs_ip = self.cfg.get("ivs_ip", "")
            ivs_port = self.cfg.get("ivs_port", 4000)
            mqtt_host = self.cfg.get("mqtt_host", "127.0.0.1")
            mqtt_port = self.cfg.get("mqtt_port", 1883)
            actuators = list(self.registry.get("actuators", []))
            sensors = list(self.registry.get("sensors", []))

        now = time.time()
        collector_online = (
            mode == "mock"
            or (self.ivs.connected and self.ivs.last_sensor_rx_ts > 0 and (now - self.ivs.last_sensor_rx_ts) < 15.0)
        )

        diagnostic = ""
        if mode == "real":
            if not ivs_ip:
                diagnostic = "未填写 IVS 网关 IP，请在网页右上角【连接与 AI 配置】中填写或检测本机 4000 端口。"
            elif not self.ivs.connected:
                diagnostic = self.ivs.last_error or f"正在尝试连接 {ivs_ip}:{ivs_port}，请确认 IVS 仿真软件已运行。"
            elif self.ivs.ping_count >= 2 and self.ivs.rx_frame_count == 0:
                diagnostic = (
                    "TCP 已连上 IVS 网关，但暂未收到节点回传。"
                    "请检查 IVS 画布：1) 协调器是否已配置虚拟串口并与网关连接；"
                    "2) 各设备电源(5V/12V)是否接通；3) PanID 是否一致。"
                )

        discovered_devices = []
        if mode == "real":
            bound_act_keys = set()
            for a in actuators:
                if a.get("kind") in kv_codec.ACTUATOR_TYPES and a.get("ivs_addr"):
                    t_int = kv_codec.ACTUATOR_TYPES[a["kind"]].get("type_int")
                    if t_int is not None:
                        try:
                            bound_act_keys.add((t_int, kv_codec.parse_ivs_address(a["ivs_addr"])))
                        except ValueError:
                            pass

            bound_sensor_keys = set()
            wildcard_types = set()
            for s in sensors:
                if s.get("source_type") == "ivs":
                    try:
                        t_int = int(s["dev_type"], 16)
                        if s.get("ivs_addr") == "*":
                            wildcard_types.add(t_int)
                        else:
                            bound_sensor_keys.add((t_int, kv_codec.parse_ivs_address(s["ivs_addr"])))
                    except ValueError:
                        pass

            for dev in self.ivs.get_discovered_devices():
                k = (dev["type_int"], dev["addr_int"])
                is_bound = (
                    k in bound_act_keys
                    or k in bound_sensor_keys
                    or dev["type_int"] in wildcard_types
                )
                discovered_devices.append({**dev, "already_registered": is_bound})

        return {
            "mode": mode,
            "ivs_ip": ivs_ip,
            "ivs_port": ivs_port,
            "ivs_connected": True if mode == "mock" else self.ivs.connected,
            "ivs_error": "" if mode == "mock" else self.ivs.last_error,
            "mqtt_host": mqtt_host,
            "mqtt_port": mqtt_port,
            "mqtt_connected": self._mqtt_connected,
            "mqtt_error": self._mqtt_error,
            "collector_online": collector_online,
            "discovered_relays": self.ivs.get_discovered_relays() if mode == "real" else [],
            "discovered_devices": discovered_devices,
            "rx_frame_count": self.ivs.rx_frame_count if mode == "real" else 0,
            "ping_count": self.ivs.ping_count if mode == "real" else 0,
            "diagnostic": diagnostic,
            "ts": round(now, 1),
        }

    # ── 采集轮询主循环 ──

    def _poll_loop(self) -> None:
        last_reconnect_attempt = 0.0
        pinged_once = False          # 首次连接后等一次 IVS 就绪，之后不再固定阻塞
        last_tube_sync = 0.0         # 数码管回写限频：以前每轮都写，单次带 150ms 等待，把遥测周期拖到 500ms+
        # 2026-11-24 实测推翻旧结论：单条会话 12 秒收到 869 帧、0x31 的值变了 5 次，
        # 说明长连接本身就会持续收到画布的更新值；之前每 3 秒无条件重建会话，
        # 反而每次都换到一份新的随机快照，导致「网页值」永远对不上「画布当前值」。
        # 现在：默认不重建（ivs_session_refresh_sec=0），只在连续 N 秒收不到帧时才重建。
        ivs_session_refresh = float(self.cfg.get("ivs_session_refresh_sec", 0.0) or 0)
        ivs_freeze_sec = float(self.cfg.get("ivs_freeze_reconnect_sec", 8.0) or 0)
        last_ivs_session = time.time()
        while self._running:
            with self._lock:
                mode = self.cfg.get("mode", "real")
                ivs_ip = self.cfg.get("ivs_ip", "")
                interval = float(self.cfg.get("poll_interval_sec", 2.0))

            try:
                if mode == "real":
                    now = time.time()
                    # 网页 / 自检工具请求「重连」：必须在会话仍然连通时也强行重建，
                    # 否则拿到的还是连上那一刻的旧快照。
                    if self._force_reconnect.is_set():
                        self._force_reconnect.clear()
                        last_ivs_session = now
                        try:
                            self.ivs.disconnect()
                            self.ivs.connect()
                            log.info("已按请求重建 IVS 会话（重新读取画布当前值）")
                        except Exception as exc:
                            log.warning("重建 IVS 会话失败: %s", exc)
                    if ivs_ip and not self.ivs.connected:
                        if now - last_reconnect_attempt >= 3.0 or self._ping_event.is_set():
                            last_reconnect_attempt = now
                            self.ivs.connect()
                    elif self.ivs.connected and ivs_session_refresh > 0 and now - last_ivs_session >= ivs_session_refresh:
                        # 快照过期：重建 TCP 会话拿最新值（断开期间缓存保留，页面不闪旧值）
                        last_ivs_session = now
                        self.ivs.disconnect()
                        self.ivs.connect()
                    elif (self.ivs.connected and ivs_freeze_sec > 0
                          and self.ivs.last_rx_ts > 0
                          and now - self.ivs.last_rx_ts >= ivs_freeze_sec):
                        # 会话冻结兜底：真的连续 N 秒一帧都没有才重建（不是定期无条件重建）
                        last_ivs_session = now
                        log.info("IVS 会话 %.1fs 未收到任何帧，重建会话", now - self.ivs.last_rx_ts)
                        self.ivs.disconnect()
                        self.ivs.connect()

                    if self.ivs.connected:
                        self.ivs.send_ping()
                        # 2026-11-17：原来固定等 0.35s 才采集，直接叠加到每次刷新的延迟里。
                        # 改成只在首次连接后短暂等待，之后几乎不阻塞（ping 与采集各自独立）。
                        if not pinged_once:
                            time.sleep(0.20)
                            pinged_once = True

                metrics, source = self._collect_metrics(mode)
                if metrics:
                    with self._lock:
                        self._latest_metrics = dict(metrics)
                    payload = {
                        "ts": round(time.time(), 1),
                        "source": source,
                        "metrics": metrics,
                        "derived": config.compute_agronomic_indices(metrics),
                        **metrics,
                    }
                    self._publish_mqtt(config.TOPIC_TELEMETRY, payload, qos=0)
                    # 2026-11-17：数码管回写挪出关键路径，最多 1 秒一次（遥测本身不受它拖累）
                    if time.time() - last_tube_sync >= 1.0:
                        last_tube_sync = time.time()
                        self._sync_bound_digital_tubes(metrics)

                self._publish_mqtt(config.TOPIC_GATEWAY_STATUS, self.get_status(), qos=0)

            except Exception as exc:
                log.error("网关轮询循环异常: %s", exc)

            self._ping_event.clear()
            self._ping_event.wait(timeout=interval)

    def trigger_ping(self) -> None:
        self._ping_event.set()

    def force_ivs_reconnect(self) -> None:
        """请求下一轮循环重建 IVS 会话（网页【重连数据网关】/自检工具用）。"""
        self._force_reconnect.set()
        self._ping_event.set()          # 立刻唤醒轮询线程，不用等下一个周期

    def _start_control_server(self) -> None:
        """本机控制口（默认 127.0.0.1:4765），给网页【重连数据网关】用。

        只监听回环，命令只有三个：reconnect / ping / status。
        起不来（被占/无权限）只告警，不影响采集主流程。
        """
        port = int(self.cfg.get("control_port") or 4765)

        def _reply(conn: socket.socket, data: dict) -> None:
            try:
                conn.sendall((json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                pass

        def _handle(conn: socket.socket) -> None:
            try:
                conn.settimeout(3.0)
                raw = b""
                while b"\n" not in raw and len(raw) < 4096:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    raw += chunk
                cmd = raw.decode("utf-8", "replace").strip().lower()
                if cmd in ("reconnect", "refresh"):
                    self.force_ivs_reconnect()
                    _reply(conn, {"ok": True, "cmd": "reconnect",
                                  "msg": "已请求重建 IVS 会话"})
                elif cmd == "ping":
                    self._ping_event.set()
                    _reply(conn, {"ok": True, "cmd": "ping"})
                elif cmd in ("status", ""):
                    st = self.get_status()
                    _reply(conn, {"ok": True, "cmd": "status",
                                  "ivs_connected": bool(getattr(self.ivs, "connected", False)),
                                  "mqtt_connected": bool(self._mqtt_connected),
                                  "metrics": self._latest_metrics, "status": st})
                else:
                    _reply(conn, {"ok": False, "msg": "未知命令: %s" % cmd})
            except Exception as exc:                 # 控制口出错绝不能带崩网关
                log.warning("控制口处理异常: %s", exc)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

        def _serve() -> None:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", port))
                srv.listen(4)
                srv.settimeout(1.0)
            except OSError as exc:
                log.warning("控制口 127.0.0.1:%d 启动失败(不影响采集): %s", port, exc)
                try:
                    srv.close()
                except OSError:
                    pass
                return
            log.info("本机控制口已就绪: 127.0.0.1:%d（网页可请求重连）", port)
            while self._running:
                try:
                    conn, _peer = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=_handle, args=(conn,), daemon=True,
                                 name="edge-ctl").start()
            try:
                srv.close()
            except OSError:
                pass

        threading.Thread(target=_serve, daemon=True, name="edge-ctl-srv").start()

    def reconfigure(self, new_cfg: dict) -> None:
        new_cfg = copy.deepcopy(new_cfg)
        with self._lock:
            old_cfg = self.cfg
            # 2026-11-24：合并而不是替换。看门狗只发 ivs_ip/ivs_port/mode，
            # 整体替换会把 mqtt_host/轮询间隔等键清空（实测会导致网关永不再连 IVS）。
            merged = {**old_cfg, **new_cfg}
            mqtt_changed = (
                old_cfg.get("mqtt_host") != merged.get("mqtt_host")
                or int(old_cfg.get("mqtt_port", 1883)) != int(merged.get("mqtt_port", 1883))
                or old_cfg.get("mqtt_username", "") != merged.get("mqtt_username", "")
                or old_cfg.get("mqtt_password", "") != merged.get("mqtt_password", "")
            )
            ivs_changed = (
                old_cfg.get("mode") != merged.get("mode")
                or old_cfg.get("ivs_ip") != merged.get("ivs_ip")
                or int(old_cfg.get("ivs_port", 4000)) != int(merged.get("ivs_port", 4000))
            )
            self.cfg = merged

        if mqtt_changed:
            log.info("检测到 MQTT 配置变更，正在重连 Edge MQTT...")
            try:
                self.mqtt_client.disconnect()
                self.mqtt_client.loop_stop()
            except Exception as exc:
                _log_swallowed(self, 'gateway/edge_gateway.py:865', exc)
            self._mqtt_connected = False
            self._init_mqtt_client()
            self._connect_mqtt()

        if ivs_changed or merged.get("mode") == "real":
            log.info(
                "应用新网关配置: mode=%s ivs=%s:%s",
                merged.get("mode"), merged.get("ivs_ip"), merged.get("ivs_port"),
            )
            self.ivs.disconnect()
            self.ivs.ip = (merged.get("ivs_ip") or "").strip()
            self.ivs.port = int(merged.get("ivs_port") or 4000)
            self.ivs.clear_caches()
            if merged.get("mode") == "real" and self.ivs.ip:
                self.ivs.connect()

        self._publish_mqtt(config.TOPIC_GATEWAY_STATUS, self.get_status(), qos=0)
        self.trigger_ping()

    def start(self) -> None:
        log.info("=" * 56)
        log.info("禾眸智鉴 · 边缘网关启动 (kv_wsn 9字节协议 + 动态设备)")
        log.info(
            "运行模式: %s | IVS: %s:%s | MQTT: %s:%s",
            self.cfg.get("mode"),
            self.cfg.get("ivs_ip") or "(待网页手动填写)",
            self.cfg.get("ivs_port"),
            self.cfg.get("mqtt_host"),
            self.cfg.get("mqtt_port"),
        )
        log.info("=" * 56)

        self._connect_mqtt()
        if self.cfg.get("mode") == "real" and self.cfg.get("ivs_ip"):
            self.ivs.connect()

        self._running = True
        self._start_control_server()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True, name="edge-poll")
        self._poll_thread.start()

    def stop(self) -> None:
        log.info("正在关闭边缘网关…")
        self._running = False
        self._ping_event.set()
        if self._poll_thread and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=3.0)
        try:
            self.mqtt_client.disconnect()
            self.mqtt_client.loop_stop()
        except Exception as exc:
            _log_swallowed(self, 'gateway/edge_gateway.py:917', exc)
        self.ivs.disconnect()
        log.info("边缘网关已停止")

_INSTANCE_MUTEX = None      # 命名互斥量句柄：必须活到进程结束，别让 GC 关掉

def acquire_single_instance() -> bool:
    """
    单实例锁：同一台机器只允许一个 edge_gateway 在跑。

    以前启动脚本先查进程再拉起，两次启动挨得近（比如一键启动点两下）就会各自通过检查，
    结果两个实例同时 ping 网关、同一条遥测发两遍、数据库每秒写两行。
    这里用 Windows 命名互斥量，进程一死句柄自动释放，不需要手工清锁文件。
    """
    global _INSTANCE_MUTEX
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, r"Global\HemouEdgeGateway")
        if not handle:
            log.warning("单实例锁创建失败，按无锁方式继续")
            return True
        if ctypes.get_last_error() == 183:          # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _INSTANCE_MUTEX = handle                    # 持有到进程退出
        return True
    except Exception as exc:                        # 非 Windows / 权限受限都不拦
        log.warning("单实例锁不可用（%s），按无锁方式继续", exc)
        return True

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="禾眸智鉴 边缘网关 — 桥接 IVS 与 MQTT")
    parser.add_argument("--mock", action="store_true", help="强制使用离线模拟模式")
    parser.add_argument("--ivs-ip", default=None, help="覆盖 IVS 网关 IP")
    parser.add_argument("--ivs-port", type=int, default=None, help="覆盖 IVS 网关端口")
    parser.add_argument("--mqtt-host", default=None, help="覆盖 MQTT Broker IP")
    parser.add_argument("--mqtt-port", type=int, default=None, help="覆盖 MQTT Broker 端口")
    return parser.parse_args()

def main() -> None:
    args = parse_args()
    if not acquire_single_instance():
        log.warning("已有 edge_gateway 在运行，本实例直接退出（避免重复采集/重复写库）")
        print("[i] 数据网关已经在运行，本次启动已跳过。")
        return
    cfg = config.load_runtime_config()
    if args.mock:
        cfg["mode"] = "mock"
    if args.ivs_ip is not None:
        cfg["ivs_ip"] = args.ivs_ip
    if args.ivs_port is not None:
        cfg["ivs_port"] = args.ivs_port
    if args.mqtt_host is not None:
        cfg["mqtt_host"] = args.mqtt_host
    if args.mqtt_port is not None:
        cfg["mqtt_port"] = args.mqtt_port

    gateway = EdgeGateway(cfg, config.load_device_registry())

    def _signal_handler(signum, frame):
        gateway.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    try:
        gateway.start()
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        gateway.stop()

if __name__ == "__main__":
    main()
