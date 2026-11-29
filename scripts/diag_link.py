# -*- coding: utf-8 -*-
"""链路体检：MQTT 认证 / 主题流量 / IVS 画布推流 一次性取证。

用法：python scripts/diag_link.py
输出全部 UTF-8，仅只读探测，不发任何控制指令。
"""
import json
import os
import socket
import sys
import time

import paho.mqtt.client as mqtt

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "gateway"))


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


def load_cfg():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    pwd_src = "plain"
    try:
        from core import secrets as secrets_mod
        cfg, errs = secrets_mod.unprotect_tree(cfg)
        if errs:
            pwd_src = "dpapi-fail:%s" % errs
    except Exception as e:  # noqa: BLE001
        pwd_src = "dpapi-unavailable:%s" % e
    return cfg, pwd_src


def try_connect(user, pwd, label, seconds=0):
    res = {"label": label, "rc": None, "connected": False, "msgs": {}}

    def on_connect(c, u, flags, rc, props=None):
        res["rc"] = int(getattr(rc, "value", rc))
        res["connected"] = res["rc"] == 0
        if res["connected"]:
            c.subscribe([("hemou/field01/telemetry", 0),
                         ("testtopic/farm/sensor/env", 0),
                         ("hemou/field01/relay/status", 0),
                         ("testtopic/farm/notify/water_fertilizer", 0)])

    def on_message(c, u, m):
        res["msgs"][m.topic] = res["msgs"].get(m.topic, 0) + 1
        if m.topic in ("hemou/field01/telemetry", "testtopic/farm/sensor/env"):
            res.setdefault("sample", {})[m.topic] = m.payload.decode("utf-8", "replace")[:300]

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id="diag-%s-%d" % (label, int(time.time()) % 10000),
                    protocol=mqtt.MQTTv311)
    c.on_connect = on_connect
    c.on_message = on_message
    if user:
        c.username_pw_set(user, pwd)
    c.connect_async("127.0.0.1", 1883, 10)
    c.loop_start()
    time.sleep(max(seconds, 1.2))
    c.loop_stop()
    c.disconnect()
    return res


def ivs_probe(ip, port, secs=5):
    out = {"endpoint": "%s:%d" % (ip, port)}
    try:
        s = socket.create_connection((ip, port), timeout=2)
    except OSError as e:
        out["connect"] = "FAIL %s" % e
        return out
    out["connect"] = "OK"
    s.settimeout(1.0)
    buf = b""
    t0 = time.time()
    try:
        s.sendall(bytes.fromhex("A50000FFFFFFFFFF5A"))
    except OSError:
        pass
    while time.time() - t0 < secs:
        try:
            d = s.recv(4096)
            if not d:
                break
            buf += d
        except socket.timeout:
            pass
    s.close()
    out["bytes"] = len(buf)
    try:
        import kv_codec
        latest, n = {}, 0
        for off in range(0, max(0, len(buf) - 8)):
            f = buf[off:off + 9]
            if f[0] == 0xB5 and f[8] == 0x5B:
                d = kv_codec.decode_frame(f)
                if d:
                    n += 1
                    latest[d.get("type_name") or d.get("type_hex", "?")] = d.get("data")
        out["frames"] = n
        out["latest"] = latest
    except Exception as e:  # noqa: BLE001
        out["decode_err"] = "%s: %s" % (type(e).__name__, e)
    return out


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception as exc:
        _log_swallowed(None, 'scripts/diag_link.py:139', exc)
    cfg, pwd_src = load_cfg()
    m = cfg.get("mqtt") or {}
    print("==== 1. 后台 config.json 的 MQTT 凭据 ====")
    print("   host=%s port=%s user=%r pwd_len=%d (%s)"
          % (m.get("host"), m.get("port"), m.get("username"), len(str(m.get("password") or "")), pwd_src))

    print("\n==== 2. MQTT 认证探测 ====")
    tests = [try_connect(None, None, "anon", 3.0)]
    if os.environ.get("MQTT_USER"):
        tests.append(try_connect(os.environ["MQTT_USER"], os.environ.get("MQTT_PASS") or "",
                                 "env", 3.0))
    tests.append(try_connect(m.get("username"), str(m.get("password") or ""), "cfg", 6.0))
    for t in tests:
        print("   [%s] connected=%s rc=%s msgs=%s" % (t["label"], t["connected"], t["rc"], t["msgs"] or "{}"))
        if t.get("sample"):
            for k, v in t["sample"].items():
                print("       %s -> %s" % (k, v))

    print("\n==== 3. IVS 画布推流探测 ====")
    for ip, port in (("192.168.137.1", 4000), ("192.168.56.1", 4000), ("127.0.0.1", 4000)):
        r = ivs_probe(ip, port, 5 if ip != "192.168.56.1" else 2)
        print("   %s" % json.dumps(r, ensure_ascii=False)[:800])

    print("\n==== 4. 网关进程 ====")
    import subprocess
    ps = ["powershell", "-NoProfile", "-Command",
          "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'edge_gateway|hemou_link|hemou_ivs_bridge' }"
          " | ForEach-Object { \"{0} {1}\" -f $_.ProcessId, $_.Name }"]
    try:
        out = subprocess.run(ps, capture_output=True, encoding="utf-8", errors="replace", timeout=30).stdout
        hits = [ln.strip() for ln in out.splitlines() if ln.strip()]
    except Exception as e:  # noqa: BLE001
        hits = ["查询失败 %s" % e]
    print("   匹配 edge_gateway/hemou_link/hemou_ivs_bridge 的进程: %s" % (hits or "无"))
    print("\n   网关运行配置 gateway/runtime_config.json:")
    try:
        print("   " + json.load(open(os.path.join(BASE, "gateway", "runtime_config.json"), encoding="utf-8")).__str__())
    except Exception as e:  # noqa: BLE001
        print("   读取失败 %s" % e)


if __name__ == "__main__":
    main()
