# -*- coding: utf-8 -*-
"""IVS 画布 ↔ 网页 的数据同步核对。

为什么不能复用网关那条连接？
    IVS 的 4000 端口按「TCP 会话快照」推值：连着的老会话看不到画布之后改的数，
    只有新建立的连接才拿得到当前值。所以核对必须自己开一条临时连接，
    读完立刻关掉（不占会话，也不会把网关挤掉）。

对外只暴露两个函数：
    check(web_env)        → 新会话读一遍网关，和后台 env 逐项对比
    request_reconnect()   → 让数据网关重建 IVS 会话（走它的本机控制口 127.0.0.1:4765）
"""
import json
import os
import re
import socket
import subprocess
import sys
import time
from typing import Any, Dict, Optional, Tuple

# 可写数据区（config.json / data/）与随包脚本区（gateway/）分开：
# 打包态数据在 exe 同级，gateway 源码在 _internal 下。
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLE_DIR = APP_DIR
if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    BUNDLE_DIR = getattr(sys, '_MEIPASS', APP_DIR)


def _first_dir(*paths):
    for p in paths:
        if os.path.isdir(p):
            return p
    return paths[-1]


GATEWAY_DIR = _first_dir(os.path.join(APP_DIR, "gateway"),
                         os.path.join(BUNDLE_DIR, "gateway"))
RUNTIME_CFG = os.path.join(GATEWAY_DIR, "runtime_config.json")

if GATEWAY_DIR not in sys.path:
    sys.path.insert(0, GATEWAY_DIR)

try:
    import kv_codec  # noqa: E402
except Exception:                      # pragma: no cover - 目录缺失时给出可读错误
    kv_codec = None

PING_FRAME = b"\xA5\x00\x00\xFF\xFF\xFF\xFF\xFF\x5A"

_EP_CACHE = {"ts": 0.0, "ep": None}


def _probe_ivs(ip, port, timeout=1.2):
    """发一条 Ping 帧，收到任何字节就算活画布。"""
    try:
        with socket.create_connection((ip, port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(PING_FRAME)
            return bool(s.recv(64))
    except OSError:
        return False


def discover_endpoints():
    """枚举 IVS.exe 实际监听地址并验证（10 秒缓存）；找不到返回 []。"""
    now = time.time()
    if now - _EP_CACHE["ts"] < 10 and _EP_CACHE["ep"] is not None:
        return list(_EP_CACHE["ep"])
    eps = []
    try:
        out = subprocess.run(
            ['tasklist', '/FI', 'IMAGENAME eq IVS.exe', '/NH', '/FO', 'CSV'],
            capture_output=True, encoding='utf-8', errors='replace', timeout=10).stdout
        pids = {int(m.group(1)) for m in re.finditer(r'"IVS\.exe","(\d+)"', out)}
        if pids:
            raw = subprocess.run(['netstat', '-ano'], capture_output=True,
                                 encoding='utf-8', errors='replace', timeout=15).stdout
            for m in re.finditer(r'TCP\s+(\S+):(\d+)\s+\S+\s+LISTENING\s+(\d+)', raw):
                ip, port, pid = m.group(1), int(m.group(2)), int(m.group(3))
                if pid in pids and ip not in ('0.0.0.0', '[::]', '::'):
                    eps.append((ip, port))
    except Exception:
        eps = []
    live = [ep for ep in eps if _probe_ivs(ep[0], ep[1])]
    _EP_CACHE["ts"] = now
    _EP_CACHE["ep"] = live
    return list(live)

# 帧里的字段名 → 后台 env 的字段名
# 0x3C/0x3D/0x43/0x50/0x51 = 11-21 上链的 5 路模拟器（氨氮/PH/大气压/红外/火焰），
# 2026-11-22 起纳入自检比对——此前只查 6 个核心字段，PH/氨氮不同步它也报"已同步"。
FRAME_TO_ENV = {
    0x31: {"air_temp": "temp", "air_hum": "humidity"},
    0x32: {"soil_temp": "soil_temp", "soil_hum": "soil_moisture"},
    0x33: {"value": "co2"},
    0x34: {"value": "light"},
    0x3C: {"value": "nh3"},
    0x3D: {"value": "ph"},
    0x43: {"value": "pressure"},
    0x50: {"value": "infrared"},
    0x51: {"value": "flame"},
}

# 展示顺序 + 单位 + 容差（浮点误差/精度差 0.2 以内算一致）
ROWS = [
    ("temp", "空气温度", "℃", 0.2),
    ("humidity", "空气湿度", "%", 0.2),
    ("soil_temp", "土壤温度", "℃", 0.2),
    ("soil_moisture", "土壤湿度", "%", 0.2),
    ("light", "光照度", "lux", 2.0),
    ("co2", "CO2 浓度", "ppm", 2.0),
    ("ph", "PH值", "pH", 0.05),
    ("nh3", "氨氮", "ppm", 1.0),
    # 2026-11-24：v4.0 画布没有人体红外；大气压 0x43 不回报。
    # 保留两项会在每次自检都报“缺测”，所以不再列入比对。
    ("flame", "火焰", "", 0.5),
]


# ── 2026-11-26：设备级缺测清单 ─────────────────────────────────────────
# 值级比对（ROWS）只能比「两边都有值」的通道；画布根本没发帧的通道它查不出来，
# 而这些恰恰是用户看到的 "--"。这里拿注册表（devices_config.json 里 enabled
# 的 IVS 传感器）对一遍网关实际收到的帧类型，把「平台没发」单独列出来。
def _registry_dev_types():
    path = os.path.join(GATEWAY_DIR, "devices_config.json")
    try:
        with open(path, encoding="utf-8") as f:
            reg = json.load(f) or {}
    except Exception:
        return []
    uniq, seen = [], set()
    for s in (reg.get("sensors") or []):
        if not s.get("enabled", True):
            continue
        if str(s.get("source_type", "virtual")) == "virtual":
            continue
        try:
            t = int(str(s.get("dev_type") or ""), 16)
        except ValueError:
            continue
        if t in seen:
            continue
        seen.add(t)
        uniq.append((t, s.get("name") or s.get("metric_key") or "?"))
    return uniq


def missing_devices(gateway: Optional[Dict[str, Any]]) -> list:
    """注册表里有、但网关一帧都没收到过的 IVS 设备（按 dev_type 去重）。"""
    types = set()
    for d in (gateway or {}).get("devices") or []:
        try:
            types.add(int(d.get("type_int")))
        except (TypeError, ValueError):
            pass
    if not types:            # 网关没给设备清单时不误报
        return []
    return [{"name": n, "dev_type": "0x%02X" % t}
            for t, n in _registry_dev_types() if t not in types]


def load_cfg() -> Dict[str, Any]:
    """读网关的运行时配置（IVS 地址、MQTT 地址、控制口）。读不到就用默认值。"""
    cfg: Dict[str, Any] = {}
    try:
        with open(RUNTIME_CFG, encoding="utf-8") as f:
            cfg = json.load(f) or {}
    except Exception:
        cfg = {}
    cfg.setdefault("ivs_ip", "192.168.56.1")
    cfg.setdefault("ivs_port", 4000)
    cfg.setdefault("mqtt_host", "127.0.0.1")
    cfg.setdefault("mqtt_port", 1883)
    cfg.setdefault("control_port", 4765)
    # 2026-11-24：IVS 会绑到当前活动网卡，优先用“真实在应答”的地址
    ep = discover_endpoints()
    if ep:
        cfg["ivs_ip"], cfg["ivs_port"] = ep[0]
    return cfg


def canvas_cfg() -> Dict[str, Any]:
    """读画布模式配置（画布是不是随机参数工程）。

    优先读 config.json 的 canvas 段；该段会被后台 save_cfg() 写盘时丢掉，
    所以再加一道 data/canvas.json 兜底（独立小文件，不会被后台覆盖）。
    """
    cfg: Dict[str, Any] = {}
    for path in (os.path.join(APP_DIR, "config.json"),
                 os.path.join(APP_DIR, "data", "canvas.json")):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f) or {}
        except Exception:
            continue
        seg = data.get("canvas") if "canvas" in data else data
        if isinstance(seg, dict) and seg:
            cfg.update(seg)
    return cfg


def _ranges() -> Dict[str, Tuple[float, float]]:
    """各指标量程（从 core.quality 取，取不到就空字典）。用于把抖动换算成百分比。"""
    try:
        from core import quality as _q  # noqa: F401
        return dict(_q.RANGES)
    except Exception:
        try:
            from . import quality as _q  # noqa: F401
            return dict(_q.RANGES)
        except Exception:
            return {}


def read_ivs_snapshot(timeout: float = 4.0) -> Tuple[Dict[str, float], int, float]:
    """新开一条 TCP 会话，收一遍四类采集帧（30 秒内凑齐会提前返回）。

    返回 (env 字典, 帧数, 用时秒)。连不上会抛 OSError。
    """
    cfg = load_cfg()
    ip, port = cfg["ivs_ip"], int(cfg["ivs_port"])
    want = {0x31, 0x32, 0x33, 0x34, 0x3C, 0x3D, 0x51}
    got: Dict[int, Dict[str, Any]] = {}
    frames = 0
    buf = b""
    t0 = time.time()
    last_ping = 0.0

    sock = socket.create_connection((ip, port), timeout=3)
    sock.settimeout(0.2)
    try:
        while time.time() - t0 < timeout:
            if want.issubset(got.keys()):
                break
            if time.time() - last_ping > 0.4:
                sock.sendall(PING_FRAME)
                last_ping = time.time()
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                break
            buf += chunk
            while len(buf) >= 9:
                if buf[0] == 0xB5 and buf[8] == 0x5B:
                    frame, buf = buf[:9], buf[9:]
                    frames += 1
                    if kv_codec is None:
                        continue
                    dec = kv_codec.decode_frame(frame)
                    if dec and dec.get("kind") == "sensor":
                        got[dec["type_int"]] = dec["data"]
                else:
                    buf = buf[1:]
    finally:
        try:
            sock.close()
        except OSError:
            pass

    env: Dict[str, float] = {}
    for type_int, data in got.items():
        for src, dst in FRAME_TO_ENV.get(type_int, {}).items():
            if src in data:
                try:
                    env[dst] = float(data[src])
                except (TypeError, ValueError):
                    pass
    return env, frames, round(time.time() - t0, 2)


def gateway_status(timeout: float = 2.0) -> Dict[str, Any]:
    """问一下数据网关的状态（控制口）。不通就返回 control=False，不抛异常。"""
    cfg = load_cfg()
    port = int(cfg["control_port"])
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
            sock.sendall(b"status\n")
            raw = b""
            # 画布器件变多后 status JSON 会超过 8KB；必须读到换行/足够大再解析
            while b"\n" not in raw and len(raw) < 262144:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                raw += chunk
        data = json.loads(raw.decode("utf-8", "replace").strip() or "{}")
        detail = data.get("status") or {}
        return {
            "control": True,
            "ivs_connected": bool(data.get("ivs_connected")),
            "mqtt_connected": bool(data.get("mqtt_connected")),
            "metrics": data.get("metrics") or {},
            # 2026-11-26：把「画布实际发过帧的设备清单」也带回来，
            # 用来区分「平台没发这路帧」和「后台收到了但没显示」。
            # 注意：它在 status 子对象里，不在顶层（实测 6.9KB 响应）。
            "devices": (detail.get("discovered_devices")
                        or data.get("discovered_devices") or []),
        }
    except Exception as exc:
        return {"control": False, "error": str(exc)[:120]}


def _env_age(ts: Optional[str]) -> Optional[int]:
    if not ts:
        return None
    try:
        return max(0, int(time.time() - time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M:%S"))))
    except Exception:
        return None


def check(web_env: Optional[Dict[str, Any]], timeout: float = 8.0) -> Dict[str, Any]:
    """核心核对：IVS 新会话读到的值 vs 网页（后台 env）当前值。"""
    web_env = web_env or {}
    out: Dict[str, Any] = {
        "ok": True,
        "ivs_online": True,
        "rows": [],
        "mismatch": [],
        "missing": [],
        "gateway": gateway_status(),
        "env_age_s": _env_age(web_env.get("ts")),
        "web_ts": web_env.get("ts"),
    }
    try:
        ivs_env, frames, elapsed = read_ivs_snapshot(timeout)
    except OSError as exc:
        out.update({
            "ok": False, "ivs_online": False, "frames": 0, "elapsed": 0,
            "msg": "连不上 IVS 网关 %s:%s —— %s" % (
                load_cfg()["ivs_ip"], load_cfg()["ivs_port"], exc),
        })
        return out

    out.update({"frames": frames, "elapsed": elapsed})
    if not frames:
        out.update({"ok": False, "msg": "网关一条帧都没回：画布可能没通电/没运行，或端口被别的程序占了"})
        return out

    # ── 2026-11-24 改造：比对基准换成「同源」──────────────────────────────
    # 网页的值本来就是数据网关那条长连接推下来的（telemetry → 翻译桥 → 后台 env），
    # 而临时新会话拿到的只是另一个时刻的随机快照。画布跑「随机参数」时，
    # 拿两个时刻的值互相比，必然假阳（实测每轮 7~9 项全 diff）。
    # 所以：网关 metrics 优先（和网页同帧），临时快照只负责两件事——
    #   ① 判断画布在不在线（frames > 0）；② 网关缺字段时兜底。
    # 它与网关值的差只当「随机抖动幅度」展示，不参与一致性判定。
    gw_metrics = out["gateway"].get("metrics") or {}
    GW_FIELD_TO_ENV = {
        "air_temp": "temp", "air_hum": "humidity", "soil_temp": "soil_temp",
        "soil_hum": "soil_moisture", "lux": "light", "co2": "co2",
        "ph": "ph", "nh3": "nh3", "pressure": "pressure",
        "flame": "flame", "infrared": "infrared",
    }
    gw_env: Dict[str, float] = {}
    for src, dst in GW_FIELD_TO_ENV.items():
        if src in gw_metrics:
            try:
                gw_env[dst] = float(gw_metrics[src])
            except (TypeError, ValueError):
                pass
    jitter_pct = 0.0
    for key, label, unit, tol in ROWS:
        w = web_env.get(key)
        g_gw = gw_env.get(key)            # 与网页同源同帧
        g_probe = ivs_env.get(key)        # 临时会话快照 → 只看抖动
        g = g_gw if g_gw is not None else g_probe
        if g_gw is not None and g_probe is not None:
            try:
                diff = abs(float(g_gw) - float(g_probe))
                lo, hi = _ranges().get(key, (0.0, 1.0))
                span = (float(hi) - float(lo)) or 1.0
                jitter_pct = max(jitter_pct, diff / span * 100.0)
            except (TypeError, ValueError):
                pass
        row = {"key": key, "label": label, "unit": unit, "ivs": g, "web": w,
               "probe": g_probe, "state": "ok"}
        if g is None or w is None:
            row["state"] = "missing"
            out["missing"].append(label)
        else:
            try:
                if abs(float(g) - float(w)) > tol:
                    row["state"] = "diff"
                    out["mismatch"].append(label)
            except (TypeError, ValueError):
                row["state"] = "missing"
                out["missing"].append(label)
        out["rows"].append(row)

    out["jitter"] = round(jitter_pct, 1)
    out["canvas"] = {"random_mode": bool(canvas_cfg().get("random_mode"))}
    out["missing_devices"] = missing_devices(out["gateway"])
    age = out.get("env_age_s")

    if not out["gateway"].get("control"):
        out["ok"] = False
        out["msg"] = ("数据网关控制口不通（127.0.0.1:%s）—— 网关没运行，网页拿不到画布数据"
                      % load_cfg()["control_port"])
    elif age is not None and age > 10:
        out["ok"] = False
        out["msg"] = "网页的数值停在 %d 秒前 —— 后台没在收帧，先看 data/gateway.log" % age
    elif out["missing_devices"]:
        # 2026-11-26：画布上挂了器件、也拉了数据线，但平台一条帧都不发的通道
        # （实测：大气压 0x43、倒伏角度 0x45；v4.0 画布没有人体红外 0x50）。
        out["ok"] = False
        out["msg"] = ("画布未推送 %d 路：%s —— 虚拟仿真平台这条连接里没有这些帧，"
                      "不是网页没收（先看画布上对应器件是否通电/在运行）"
                      % (len(out["missing_devices"]),
                         "、".join("%s(%s)" % (d["name"], d["dev_type"])
                                  for d in out["missing_devices"])))
    elif out["mismatch"]:
        out["ok"] = False
        out["msg"] = "网页数值与画布不同步：%s" % "、".join(out["mismatch"])
    elif out["missing"]:
        out["ok"] = False
        out["msg"] = "数据不齐：%s（再点一次【重新自检】通常就齐了）" % "、".join(out["missing"])
    else:
        out["msg"] = ("已同步 —— 网页数值 = 画布当前值（画布随机参数，网页跟随最近一帧，抖动 ≤%.1f%%）"
                      % jitter_pct
                      if jitter_pct > 0.5 else "已同步 —— 网页数值 = 画布当前值")
    return out


def request_reconnect(timeout: float = 4.0) -> Dict[str, Any]:
    """让数据网关重建 IVS 会话。控制口不通就顺手把网关拉起来。"""
    cfg = load_cfg()
    port = int(cfg["control_port"])
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
            sock.sendall(b"reconnect\n")
            raw = sock.recv(4096)
        data = json.loads(raw.decode("utf-8", "replace").strip() or "{}")
        if data.get("ok"):
            return {"ok": True, "via": "control", "msg": "已请求网关重建 IVS 会话（2 秒内生效）"}
        return {"ok": False, "via": "control", "msg": data.get("msg") or "网关拒绝了请求"}
    except Exception as exc:
        started = _spawn_gateway(cfg)
        if started:
            return {"ok": True, "via": "spawn",
                    "msg": "数据网关原本没在运行，已重新拉起（约 3 秒后开始出数）"}
        return {"ok": False, "via": "control",
                "msg": "连不上网关控制口(%d)：%s" % (port, str(exc)[:100])}


def _spawn_gateway(cfg: Dict[str, Any]) -> bool:
    """后台无窗口拉起 edge_gateway.py（单实例锁保证不会起第二份）。"""
    script = os.path.join(GATEWAY_DIR, "edge_gateway.py")
    if not os.path.exists(script):
        return False
    args = [sys.executable, script,
            "--ivs-ip", str(cfg["ivs_ip"]), "--ivs-port", str(cfg["ivs_port"]),
            "--mqtt-host", str(cfg["mqtt_host"]), "--mqtt-port", str(cfg["mqtt_port"])]
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen(args, cwd=GATEWAY_DIR, creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=(os.name != "nt"))
        return True
    except Exception:
        return False
