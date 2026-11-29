"""IVS 实时客户端（自 gateway/edge_gateway.py 整段搬移）

搬移纪律（指令包 8.4）：函数/类体 token 级未改；import 按源文件原样复制；
源文件保留 `from <本模块> import ...` 再导出，老调用点零改动。
"""
import logging
import socket
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import kv_codec

log = logging.getLogger("EdgeGateway")


class RealIvsClient:
    """
    真实 IVS 虚拟仿真网关通信客户端：
      - 发送 Ping 帧: A5 00 00 FF FF FF FF FF 5A
      - 滑窗解析回传帧: B5 [Type 1B] [Addr 1B] [Data 5B] 5B
      - 下发执行器帧 (0x20/0x10/0x80/0xB0/0xA0)
    """

    def __init__(
        self,
        ip: str,
        port: int,
        on_actuator_frame: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.ip = (ip or "").strip()
        self.port = int(port or 4000)
        self._on_actuator_frame = on_actuator_frame

        self._sock: Optional[socket.socket] = None
        self._sock_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._rx_buf = bytearray()
        self._rx_thread: Optional[threading.Thread] = None
        self._running = False

        self.connected: bool = False
        self.last_error: str = ""
        self.rx_frame_count: int = 0
        self.ping_count: int = 0
        self.last_rx_ts: float = 0.0
        self.last_sensor_rx_ts: float = 0.0

        # 传感帧缓存: {(type_int, addr_int): fields_dict} 与 {type_int: fields_dict}
        self.sensor_frames: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self.sensor_by_type: Dict[int, Dict[str, Any]] = {}
        # 硬件执行器状态缓存
        self.hw_relay_states: Dict[int, List[bool]] = {}
        self.hw_actuator_states: Dict[Tuple[int, int], Dict[str, Any]] = {}
        # 在线发现全部设备 {(type_int, addr_int): info}
        self.discovered_devices: Dict[Tuple[int, int], Dict[str, Any]] = {}

    def connect(self) -> bool:
        self.disconnect()
        if not self.ip:
            self.last_error = "未配置 IVS 网关 IP，请在网页右上角【连接与 AI 配置】中填写"
            self.connected = False
            return False

        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(3.0)
            sock.connect((self.ip, self.port))
            sock.settimeout(0.5)
            with self._sock_lock:
                self._sock = sock
            self._rx_buf.clear()
            self.connected = True
            self.last_error = ""
            self.ping_count = 0
            self.rx_frame_count = 0

            self._running = True
            self._rx_thread = threading.Thread(
                target=self._recv_loop, daemon=True, name="ivs-rx-thread"
            )
            self._rx_thread.start()
            log.info("IVS TCP 网关已连接 → %s:%d", self.ip, self.port)
            return True
        except Exception as exc:
            self.connected = False
            self.last_error = f"连接 IVS 网关 ({self.ip}:{self.port}) 失败: {exc}"
            log.warning(self.last_error)
            return False

    def disconnect(self) -> None:
        self._running = False
        with self._sock_lock:
            sock = self._sock
            self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if self._rx_thread and self._rx_thread.is_alive():
            self._rx_thread.join(timeout=1.0)
        self._rx_thread = None
        self.connected = False

    def clear_caches(self) -> None:
        with self._state_lock:
            self.sensor_frames.clear()
            self.sensor_by_type.clear()
            self.hw_relay_states.clear()
            self.hw_actuator_states.clear()
            self.discovered_devices.clear()

    def _send_bytes(self, data: bytes) -> bool:
        with self._sock_lock:
            if not self._sock or not self.connected:
                return False
            try:
                self._sock.sendall(data)
                return True
            except OSError as exc:
                self.last_error = f"发送数据失败: {exc}"
                log.error(self.last_error)
                self.connected = False
                return False

    def send_ping(self) -> bool:
        ok = self._send_bytes(kv_codec.PING_FRAME)
        if ok:
            self.ping_count += 1
        return ok

    def send_actuator_command(
        self,
        kind: str,
        addr_int: int,
        action: str,
        channel: int = 1,
        value: Any = None,
    ) -> Dict[str, Any]:
        if not self.connected:
            raise RuntimeError("IVS 网关未连接，请先在【连接与 AI 配置】中连接 IVS")

        with self._state_lock:
            cur_relay = list(self.hw_relay_states.get(addr_int, [False, False, False, False]))

        encoded = kv_codec.encode_actuator_command(
            kind=kind,
            addr_int=addr_int,
            action=action,
            channel=channel,
            value=value,
            current_relay_states=cur_relay,
        )
        frame = encoded["frame"]

        if kind == "relay_group":
            with self._state_lock:
                self.hw_relay_states[addr_int] = list(encoded["channels"])

        log.info(
            "下发 IVS 指令: kind=%s addr=0x%02X ch=%s action=%s → [%s]",
            kind, addr_int, channel, action, frame.hex(" ").upper(),
        )
        if not self._send_bytes(frame):
            raise RuntimeError(self.last_error or "发送设备指令失败")

        # 2026-11-17：原来每发一条指令固定等 150ms，数码管/继电器一多就把采集周期顶到 500ms+。
        # 缩短到 20ms（足够 IVS 处理一帧），采集循环不再被它拖慢。
        time.sleep(0.02)
        self.send_ping()
        return encoded

    def feed_bytes(self, chunk: bytes) -> List[Dict[str, Any]]:
        """将字节流送入滑动窗口解析器并处理有效 9 字节帧（便于单测直接驱动）"""
        decoded_list: List[Dict[str, Any]] = []
        if not chunk:
            return decoded_list
        self._rx_buf.extend(chunk)
        while len(self._rx_buf) >= 9:
            if self._rx_buf[0] == 0xB5 and self._rx_buf[8] == 0x5B:
                frame = bytes(self._rx_buf[:9])
                del self._rx_buf[:9]
                decoded = self._handle_frame(frame)
                if decoded:
                    decoded_list.append(decoded)
            else:
                del self._rx_buf[:1]
        return decoded_list

    def _recv_loop(self) -> None:
        while self._running:
            with self._sock_lock:
                sock = self._sock
            if sock is None:
                break
            try:
                chunk = sock.recv(1024)
                if not chunk:
                    log.warning("IVS TCP 网关主动断开连接")
                    self.connected = False
                    self.last_error = "IVS 网关连接已断开"
                    break
                self.feed_bytes(chunk)
            except socket.timeout:
                continue
            except OSError as exc:
                if self._running:
                    self.last_error = f"IVS TCP 接收异常: {exc}"
                    log.warning(self.last_error)
                    self.connected = False
                break

    def _handle_frame(self, frame: bytes) -> Optional[Dict[str, Any]]:
        decoded = kv_codec.decode_frame(frame)
        if not decoded:
            return None

        now = time.time()
        type_int = decoded["type_int"]
        addr_int = decoded["addr_int"]
        key = (type_int, addr_int)

        self.rx_frame_count += 1
        self.last_rx_ts = now

        with self._state_lock:
            self.discovered_devices[key] = {
                "type_int": type_int,
                "type_hex": decoded["type_hex"],
                "type_name": decoded["type_name"],
                "kind": decoded["kind"],
                "actuator_kind": decoded.get("actuator_kind"),
                "addr_int": addr_int,
                "addr_hex": decoded["addr_hex"],
                "ivs_addr": decoded["ivs_addr"],
                "data": decoded["data"],
                "last_seen": round(now, 1),
            }

            if decoded["kind"] == "sensor":
                self.sensor_frames[key] = dict(decoded["data"])
                self.sensor_by_type[type_int] = dict(decoded["data"])
                self.last_sensor_rx_ts = now

            elif decoded["kind"] == "relay":
                channels = list(decoded["data"]["channels"])
                self.hw_relay_states[addr_int] = channels
                self.hw_actuator_states[key] = {"channels": channels}

            elif decoded["kind"] == "actuator":
                self.hw_actuator_states[key] = dict(decoded["data"])

        if decoded["kind"] in ("relay", "actuator") and self._on_actuator_frame:
            try:
                self._on_actuator_frame(decoded)
            except Exception as exc:
                log.debug("处理执行器回传回调异常: %s", exc)

        return decoded

    def get_sensor_field(self, dev_type_hex: str, ivs_addr: str, field: str) -> Optional[Any]:
        try:
            type_int = int(str(dev_type_hex), 16)
        except ValueError:
            return None

        with self._state_lock:
            if not ivs_addr or ivs_addr == "*":
                fields = self.sensor_by_type.get(type_int)
            else:
                try:
                    addr_int = kv_codec.parse_ivs_address(ivs_addr)
                except ValueError:
                    return None
                fields = self.sensor_frames.get((type_int, addr_int))

            if not fields:
                return None
            if field in fields:
                return fields[field]
            if "value" in fields:
                return fields["value"]
            return next(iter(fields.values()), None)

    def get_discovered_devices(self) -> List[Dict[str, Any]]:
        with self._state_lock:
            items = list(self.discovered_devices.values())
        items.sort(key=lambda x: (x["kind"], x["type_int"], x["addr_int"]))
        return items

    def get_discovered_relays(self) -> List[Dict[str, Any]]:
        with self._state_lock:
            relays = [
                {
                    "addr_int": d["addr_int"],
                    "addr_hex": d["addr_hex"],
                    "ivs_addr": d["ivs_addr"],
                    "channels": d["data"].get("channels", [False] * 4),
                    "last_seen": d["last_seen"],
                }
                for d in self.discovered_devices.values()
                if d["kind"] == "relay"
            ]
        relays.sort(key=lambda x: x["addr_int"])
        return relays
