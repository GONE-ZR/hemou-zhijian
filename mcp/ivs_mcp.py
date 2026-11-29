# -*- coding: utf-8 -*-
"""禾眸智鉴 · 仿真平台 MCP 服务器（stdio, 零第三方依赖，paho 可选）

工具清单：
  ivs_read_frames        连 IVS TCP 采集原始帧并用 kv_codec 解码，返回各类传感器最新值
  ivs_collector_config   读取 ivms.ivms 画布存档里采集器的配置数据（base64 解码）
  backend_health         后台 /api/health
  backend_state          后台 /api/state 关键摘要（环境/决策/链路）
  send_relay             向画布继电器下发 4 通道开关指令（kv_wsn 协议）
  mqtt_publish           向本机 mosquitto 发布任意主题消息

注册（ZCode config.json → mcp.servers）：
  "ivs": {"command": "python", "args": ["...\\禾眸智鉴-后台\\mcp\\ivs_mcp.py"]}
"""
import sys
import os
import json
import socket
import time
import http.client
import base64
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                            # 禾眸智鉴-后台
GATEWAY = os.path.join(ROOT, "gateway")                 # gateway 目录（含 kv_codec / kv_wsn）
sys.path.insert(0, GATEWAY)

# 全部走环境变量（见项目根 .env.example）；空值按默认处理，不在代码里写死任何口令。
IVS_IP = os.environ.get("IVS_IP") or "192.168.56.1"
IVS_PORT = int(os.environ.get("IVS_PORT") or "4000")
MQTT_HOST = os.environ.get("MQTT_HOST") or "127.0.0.1"
MQTT_PORT = int(os.environ.get("MQTT_PORT") or "1883")
MQTT_USER = os.environ.get("MQTT_USER") or ""
MQTT_PASS = os.environ.get("MQTT_PASS") or ""
IVMS_FILE = (os.environ.get("IVMS_FILE")
             or os.path.join(os.path.expanduser("~"), "Desktop", "ivms.ivms"))

try:
    import kv_codec  # noqa: E402
except Exception:
    kv_codec = None

TOOLS = [
    {"name": "ivs_read_frames", "description": "连接 IVS 仿真平台 TCP(192.168.56.1:4000)，监听数秒并用 kv_wsn 协议解码广播帧，返回各类传感器最新值。用于核对画布实际推流值。",
     "inputSchema": {"type": "object", "properties": {"seconds": {"type": "number", "description": "监听秒数，默认 6", "default": 6}}, "type": "object"}},
    {"name": "ivs_collector_config", "description": "读取画布存档 ivms.ivms 中智能农业数据采集器的配置数据（温湿度/CO2/光照，base64 解码为十六进制与数值）。",
     "inputSchema": {"type": "object", "properties": {}, "type": "object"}},
    {"name": "backend_health", "description": "查询禾眸后台 /api/health（MQTT/摄像头/模型状态）。",
     "inputSchema": {"type": "object", "properties": {}, "type": "object"}},
    {"name": "backend_state", "description": "查询禾眸后台 /api/state 摘要：环境六维值与数据龄、当前决策建议、链路状态。",
     "inputSchema": {"type": "object", "properties": {}, "type": "object"}},
    {"name": "send_relay", "description": "向画布中的继电器(地址默认03)下发 4 通道开关指令（kv_wsn 协议 A5..5A 帧）。channels 是 [bool,bool,bool,bool]。",
     "inputSchema": {"type": "object", "properties": {"address": {"type": "integer", "default": 3}, "channels": {"type": "array", "items": {"type": "boolean"}, "minItems": 4, "maxItems": 4}}, "required": ["channels"], "type": "object"}},
    {"name": "mqtt_publish", "description": "向本机 mosquitto(1883) 发布消息。topic 如 testtopic/farm/sensor/env。",
     "inputSchema": {"type": "object", "properties": {"topic": {"type": "string"}, "payload": {"type": "string"}, "retain": {"type": "boolean", "default": False}}, "required": ["topic", "payload"], "type": "object"}},
]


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


def http_get(path, timeout=6):
    # 本机后台固定 127.0.0.1:5001（禾眸智鉴后台 API），不经外网
    conn = http.client.HTTPConnection("127.0.0.1", 5001, timeout=timeout)
    conn.request("GET", path)
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return json.loads(data.decode("utf-8", "replace"))


def tool_ivs_read_frames(args):
    secs = float((args or {}).get("seconds") or 6)
    if kv_codec is None:
        return {"ok": False, "msg": "kv_codec 导入失败（检查 gateway 目录）"}
    s = socket.socket()
    s.settimeout(2)
    s.connect((IVS_IP, IVS_PORT))
    buf = b""
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            c = s.recv(4096)
            if not c:
                break
            buf += c
        except socket.timeout:
            pass
    s.close()
    latest, n = {}, 0
    for off in range(0, len(buf) - 8):
        f = buf[off:off + 9]
        if f[0] == 0xB5 and f[8] == 0x5B:
            d = kv_codec.decode_frame(f)
            if d:
                n += 1
                latest[d.get("type_name") or d.get("type_hex", "?")] = d.get("data")
    return {"ok": True, "ivs": "%s:%d" % (IVS_IP, IVS_PORT), "seconds": secs,
            "frames": n, "latest": latest}


def tool_ivs_collector_config(_args):
    if not os.path.exists(IVMS_FILE):
        return {"ok": False, "msg": "画布存档不存在: %s" % IVMS_FILE}
    doc = json.load(open(IVMS_FILE, encoding="utf-8"))
    devs = json.loads(doc.get("devices", "[]"))
    out = []
    for dev in devs:
        obj = dev.get("deviceObject") or {}
        if dev.get("deviceType") != "智能农业数据采集器":
            continue

        def dec(k):
            v = obj.get(k)
            if not isinstance(v, str):
                return None
            raw = base64.b64decode(v).hex().upper()
            vals = {}
            try:
                if len(raw) >= 4:
                    vals["v1"] = int(raw[0:4], 16) / 100.0
                if len(raw) >= 8:
                    vals["v2"] = int(raw[4:8], 16) / 100.0
            except ValueError:
                pass
            return {"hex": raw, "decoded": vals}

        out.append({"name": dev.get("deviceName"), "address": dec("address"),
                    "panId": dec("panId"),
                    "空气温湿度数据": dec("dataTH"), "土壤温湿度数据": dec("dataSTH"),
                    "CO2浓度数据": dec("dataCo2"), "光照度数据": dec("dataLight")})
    return {"ok": True, "file": IVMS_FILE, "collectors": out}


def tool_backend_health(_args):
    return http_get("/api/health")


def tool_backend_state(_args):
    d = http_get("/api/state")
    env = d.get("env") or {}
    return {"env": {k: env.get(k) for k in ("temp", "humidity", "soil_temp", "soil_moisture", "light", "co2", "ts", "source")},
            "env_age_s": d.get("env_age_s"), "env_valid": env.get("valid"),
            "decision_best": (d.get("decision") or {}).get("best_name"),
            "pdi": (d.get("decision") or {}).get("pdi", {}).get("score"),
            "mqtt": d.get("mqtt"), "simulator": d.get("simulator")}


def tool_send_relay(args):
    import io
    import contextlib
    from kv_wsn.src.make_command import make_relay_command
    ch = [bool(x) for x in (args or {}).get("channels", [False] * 4)]
    addr = int((args or {}).get("address") or 3)
    # make_command.py 内部有 print(command) 调试输出，会污染 MCP stdio 协议，须静默
    with contextlib.redirect_stdout(io.StringIO()):
        frame = make_relay_command(addr, ch)
    s = socket.socket()
    s.settimeout(3)
    s.connect((IVS_IP, IVS_PORT))
    time.sleep(0.1)
    s.send(frame)
    time.sleep(0.5)
    try:
        echo = s.recv(1024).hex()
    except socket.timeout:
        echo = ""
    s.close()
    return {"ok": True, "sent": frame.hex().upper(), "addr": addr, "channels": ch, "echo_hex": echo[:120]}


def tool_mqtt_publish(args):
    import paho.mqtt.client as mqtt
    topic = (args or {}).get("topic")
    payload = str((args or {}).get("payload", ""))
    retain = bool((args or {}).get("retain"))
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if MQTT_USER:
        c.username_pw_set(MQTT_USER, MQTT_PASS)
    c.connect(MQTT_HOST, MQTT_PORT, 60)
    c.loop_start()
    info = c.publish(topic, payload, retain=retain, qos=1)
    time.sleep(0.4)
    c.loop_stop()
    c.disconnect()
    return {"ok": bool(getattr(info, "is_published", True)), "topic": topic, "qos": 1, "mid": getattr(info, "mid", None)}


DISPATCH = {
    "ivs_read_frames": tool_ivs_read_frames,
    "ivs_collector_config": tool_ivs_collector_config,
    "backend_health": tool_backend_health,
    "backend_state": tool_backend_state,
    "send_relay": tool_send_relay,
    "mqtt_publish": tool_mqtt_publish,
}


def send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    # MCP stdio 传输固定 UTF-8（CO₂ 下标等字符在 GBK 管道下会炸）
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception as exc:
        _log_swallowed(None, 'mcp/ivs_mcp.py:232', exc)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        method = req.get("method", "")
        rid = req.get("id")
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": req.get("params", {}).get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "ivs-sim", "version": "1.0.0"}}})
        elif method == "notifications/initialized":
            pass
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": rid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            params = req.get("params") or {}
            name = params.get("name", "")
            args = params.get("arguments") or {}
            fn = DISPATCH.get(name)
            if fn is None:
                send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": "未知工具: " + name}], "isError": True}})
                continue
            try:
                out = fn(args)
                send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}})
            except Exception as exc:
                send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": "%s: %s" % (type(exc).__name__, exc)}], "isError": True}})
        elif rid is not None:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found: " + method}})


if __name__ == "__main__":
    main()
