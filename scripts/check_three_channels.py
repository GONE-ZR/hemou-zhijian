# -*- coding: utf-8 -*-
"""查画布三路：大气压 0x43 / 倒伏角度 0x45 / 红外热感 0x50 到底推没推上来。

为什么单独写这个：
    网页「感知 12 路」里这三张卡显示 "-- / 画布未推送"，另 9 路正常。
    三张卡同时空，可能是三段里任意一段断了，必须分开量：
        ① 画布帧   —— 新开一条 IVS TCP 临时会话收帧（不占网关那条长连接），看平台发不发
        ② 网关     —— 数据网关控制口 status：metrics 解出值没有、discovered_devices 有没有这类型
        ③ 网页字段 —— 后台 env 里同名字段是否为 null（前端 raw==null 就写「画布未推送」）

用法：
    python scripts\\check_three_channels.py         # 默认收 12 秒
    python scripts\\check_three_channels.py 20      # 收 20 秒
退出码：三路全通 0，否则 1（方便以后挂进 verify_all）。
"""
import os
import socket
import sys
import time

# Windows 控制台默认 GBK，打卡"/X"这类符号会 UnicodeEncodeError；先切 UTF-8
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:                     # pragma: no cover - 老 Python 没有 reconfigure
    pass

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATEWAY = os.path.join(BASE, "gateway")
for p in (BASE, GATEWAY):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import ivs_sync          # noqa: E402  （复用端点发现 + 网关状态）
import kv_codec                    # noqa: E402

PING_FRAME = b"\xA5\x00\x00\xFF\xFF\xFF\xFF\xFF\x5A"

# (显示名, 后台 env 字段, 帧类型, 画布上的器件名)
TARGETS = [
    ("大气压", "pressure", 0x43, "农田气压前兆传感器"),
    ("红外热感", "infrared", 0x50, "红外热感传感器"),
    ("倒伏角度", "angle", 0x45, "茎秆倒伏倾角传感器"),
]

# 后台 quality.py 的 RANGES 下限/上限，用来提前判断「解码出来也没人收」
RANGE_HINT = {"pressure": (0.0, 200.0), "infrared": None, "angle": (0.0, 360.0)}


def collect_frames(seconds):
    """开一条临时会话收帧，返回 (类型→解码结果, 帧总数, 错误信息)。"""
    cfg = ivs_sync.load_cfg()
    host, port = cfg["ivs_ip"], int(cfg["ivs_port"])
    got, frames = {}, 0
    try:
        sock = socket.create_connection((host, port), timeout=3)
    except OSError as exc:
        return got, frames, "连不上 IVS %s:%s —— %s" % (host, port, exc)
    sock.settimeout(0.2)
    buf = b""
    t0 = time.time()
    last_ping = 0.0
    try:
        while time.time() - t0 < seconds:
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
                    dec = kv_codec.decode_frame(frame)
                    if dec and dec.get("kind") == "sensor":
                        got[dec["type_int"]] = {"data": dec.get("data") or {},
                                                "raw": frame.hex().upper()}
                else:
                    buf = buf[1:]
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return got, frames, ""


def main(argv):
    seconds = float(argv[1]) if len(argv) > 1 else 12.0

    print("=" * 78)
    print("画布三路自检：大气压(0x43) / 红外热感(0x50) / 倒伏角度(0x45)")
    print("=" * 78)

    got, frames, err = collect_frames(seconds)
    cfg = ivs_sync.load_cfg()
    print("\n【① 画布帧】临时会话 %s:%s，收 %.1f 秒，共 %d 帧"
          % (cfg["ivs_ip"], cfg["ivs_port"], seconds, frames))
    if err:
        print("    " + err)
    elif frames == 0:
        print("    一条帧都没回：画布没运行/没通电，或端口被别的程序占了")
    else:
        types = " ".join("0x%02X" % t for t in sorted(got))
        print("    收到类型：" + (types or "（无传感器帧）"))
        for name, key, t, dev in TARGETS:
            if t in got:
                print("    [OK] %-8s 0x%02X  data=%s  raw=%s"
                      % (name, t, got[t]["data"], got[t]["raw"]))
            else:
                print("    [缺] %-8s 0x%02X  没有这一路帧（画布上「%s」没在发）"
                      % (name, t, dev))

    gw = ivs_sync.gateway_status()
    metrics = gw.get("metrics") or {}
    dev_types = set()
    for d in (gw.get("devices") or []):
        try:
            dev_types.add(int(d.get("type_int")))
        except (TypeError, ValueError):
            pass
    print("\n【② 数据网关】控制口=%s IVS=%s MQTT=%s  metrics %d 项 / 设备 %d 个"
          % ("通" if gw.get("control") else "不通",
             "通" if gw.get("ivs_connected") else "断",
             "通" if gw.get("mqtt_connected") else "断",
             len(metrics), len(dev_types)))
    if not gw.get("control"):
        print("    %s" % gw.get("error", "网关没在运行"))
    else:
        for name, key, t, dev in TARGETS:
            hit = "0x%02X 已收到" % t if t in dev_types else "0x%02X 未收到" % t
            val = metrics.get(key, "（metrics 无此键）")
            print("    %-8s %-14s metrics[%s]=%s" % (name, hit, key, val))

    print("\n【③ 网页字段】前端判定：env[key] == null → 卡片写「-- / 画布未推送」")
    ok_all = True
    for name, key, t, dev in TARGETS:
        has_frame = t in got
        in_gw = t in dev_types
        val = metrics.get(key)
        usable = has_frame and in_gw and val is not None
        if usable and RANGE_HINT.get(key):
            lo, hi = RANGE_HINT[key]
            try:
                if not (lo <= float(val) <= hi):
                    print("    ! %-8s 值 %s 超出后台量程 %s~%s，会被质量门丢" % (name, val, lo, hi))
                    usable = False
            except (TypeError, ValueError):
                usable = False
        # 断点定位
        if not has_frame:
            where = "断在①：画布没发这一路（传感器没入网/没运行，或画布没这器件）"
        elif not in_gw:
            usable = False
            where = "断在②：画布发了但网关没解出来（类型未注册/解码异常）"
        elif val is None:
            usable = False
            where = "断在②→③：网关收到了但 metrics 没这个键（字段映射缺）"
        else:
            where = "通：画布 → 网关 → 网页字段都有值"
        print("    %s %-8s %s" % ("[OK]" if usable else "[缺]", name, where))
        ok_all = ok_all and usable

    print("\n" + "-" * 78)
    print("结论：" + ("三路全通，网页 5 秒内应该出数（刷新一下）"
                    if ok_all else "还有路没通，按上面「断在①/②」分别处理"))
    print("-" * 78)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
