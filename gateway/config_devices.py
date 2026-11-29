"""网关设备注册表（自 gateway/config.py 整段搬移；BASE_DIR 一并搬来，两文件同目录故取值不变）

搬移纪律（指令包 8.4）：函数/类体 token 级未改；import 按源文件原样复制；
源文件保留 `from <本模块> import ...` 再导出，老调用点零改动。
"""
import json
import os
import re
import threading
import uuid
from typing import Any, Dict, Optional

import kv_codec

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


DEVICES_CONFIG_PATH = os.path.join(BASE_DIR, "devices_config.json")


_CONFIG_LOCK = threading.Lock()


CHART_PALETTE = [
    "#f59e0b", "#38bdf8", "#10b981", "#a78bfa",
    "#f43f5e", "#22d3ee", "#fb923c", "#e879f9",
]


def build_default_device_registry() -> Dict[str, Any]:
    return {
        "sensors": [
            {
                "id": "ivs_air_temp",
                "name": "空气温度",
                "metric_key": "air_temp",
                "source_type": "ivs",
                "dev_type": "0x31",
                "ivs_addr": "*",
                "field": "air_temp",
                "unit": "°C",
                "icon": "🌡️",
                "value_type": "number",
                "min_threshold": 15.0,
                "max_threshold": 35.0,
                "sim_mode": "random_walk",
                "sim_value": 27.5,
                "sim_min": 5.0,
                "sim_max": 45.0,
                "sim_step": 0.5,
                "chart_visible": True,
                "chart_color": "#f59e0b",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_air_hum",
                "name": "空气湿度",
                "metric_key": "air_hum",
                "source_type": "ivs",
                "dev_type": "0x31",
                "ivs_addr": "*",
                "field": "air_hum",
                "unit": "%",
                "icon": "💧",
                "value_type": "number",
                "min_threshold": 35.0,
                "max_threshold": 78.0,
                "sim_mode": "random_walk",
                "sim_value": 64.0,
                "sim_min": 15.0,
                "sim_max": 98.0,
                "sim_step": 1.4,
                "chart_visible": True,
                "chart_color": "#38bdf8",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_soil_temp",
                "name": "土壤温度",
                "metric_key": "soil_temp",
                "source_type": "ivs",
                "dev_type": "0x32",
                "ivs_addr": "*",
                "field": "soil_temp",
                "unit": "°C",
                "icon": "🌱",
                "value_type": "number",
                "min_threshold": 12.0,
                "max_threshold": 34.0,
                "sim_mode": "random_walk",
                "sim_value": 24.0,
                "sim_min": 5.0,
                "sim_max": 40.0,
                "sim_step": 0.3,
                "chart_visible": False,
                "chart_color": "#fb923c",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_soil_hum",
                "name": "土壤湿度",
                "metric_key": "soil_hum",
                "source_type": "ivs",
                "dev_type": "0x32",
                "ivs_addr": "*",
                "field": "soil_hum",
                "unit": "%",
                "icon": "🏜️",
                "value_type": "number",
                "min_threshold": 65.0,
                "max_threshold": 80.0,
                "sim_mode": "random_walk",
                "sim_value": 68.0,
                "sim_min": 10.0,
                "sim_max": 95.0,
                "sim_step": 1.1,
                "chart_visible": True,
                "chart_color": "#10b981",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_lux",
                "name": "光照强度",
                "metric_key": "lux",
                "source_type": "ivs",
                "dev_type": "0x34",
                "ivs_addr": "*",
                "field": "value",
                "unit": "Lux",
                "icon": "☀️",
                "value_type": "number",
                "min_threshold": None,
                "max_threshold": None,
                "sim_mode": "random_walk",
                "sim_value": 32000.0,
                "sim_min": 200.0,
                "sim_max": 100000.0,
                "sim_step": 1200.0,
                "chart_visible": False,
                "chart_color": "#facc15",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_co2",
                "name": "CO₂浓度",
                "metric_key": "co2",
                "source_type": "ivs",
                "dev_type": "0x33",
                "ivs_addr": "*",
                "field": "value",
                "unit": "ppm",
                "icon": "🌫️",
                "value_type": "number",
                "min_threshold": 300.0,
                "max_threshold": 1500.0,
                "sim_mode": "random_walk",
                "sim_value": 435.0,
                "sim_min": 300.0,
                "sim_max": 2000.0,
                "sim_step": 15.0,
                "chart_visible": False,
                "chart_color": "#a78bfa",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            # ── 2026-11-21：画布上另外 5 路模拟器的传感节点（帧一直在发，原来没登记不上链）──
            {
                "id": "ivs_ph",
                "name": "PH值",
                "metric_key": "ph",
                "source_type": "ivs",
                "dev_type": "0x3D",
                "ivs_addr": "*",
                "field": "value",
                "unit": "pH",
                "icon": "🧪",
                "value_type": "number",
                "min_threshold": 5.5,
                "max_threshold": 7.8,
                "sim_mode": "random_walk",
                "sim_value": 7.0,
                "sim_min": 4.0,
                "sim_max": 10.0,
                "sim_step": 0.1,
                "chart_visible": False,
                "chart_color": "#60a5fa",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_nh3",
                "name": "氨氮",
                "metric_key": "nh3",
                "source_type": "ivs",
                "dev_type": "0x3C",
                "ivs_addr": "*",
                "field": "value",
                "unit": "ppm",
                "icon": "🧫",
                "value_type": "number",
                "min_threshold": 0.0,
                "max_threshold": 500.0,
                "sim_mode": "random_walk",
                "sim_value": 100.0,
                "sim_min": 0.0,
                "sim_max": 500.0,
                "sim_step": 2.0,
                "chart_visible": False,
                "chart_color": "#34d399",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_pressure",
                "name": "大气压力",
                "metric_key": "pressure",
                "source_type": "ivs",
                "dev_type": "0x43",
                "ivs_addr": "*",
                "field": "value",
                "unit": "kPa",
                "icon": "🧭",
                "value_type": "number",
                "min_threshold": 80.0,
                "max_threshold": 110.0,
                "sim_mode": "random_walk",
                "sim_value": 10.0,
                "sim_min": 0.0,
                "sim_max": 120.0,
                "sim_step": 0.5,
                "chart_visible": False,
                "chart_color": "#fbbf24",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_flame",
                "name": "火焰",
                "metric_key": "flame",
                "source_type": "ivs",
                "dev_type": "0x51",
                "ivs_addr": "*",
                "field": "value",
                "unit": "",
                "icon": "🔥",
                "value_type": "boolean",
                "min_threshold": 0.0,
                "max_threshold": 1.0,
                "sim_mode": "manual",
                "sim_value": 0,
                "sim_min": 0,
                "sim_max": 1,
                "sim_step": 1,
                "chart_visible": False,
                "chart_color": "#f87171",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "ivs_infrared",
                "name": "红外热感",
                "metric_key": "infrared",
                "source_type": "ivs",
                "dev_type": "0x50",
                "ivs_addr": "*",
                "field": "value",
                "unit": "",
                "icon": "👁️",
                "value_type": "boolean",
                "min_threshold": 0.0,
                "max_threshold": 1.0,
                "sim_mode": "manual",
                "sim_value": 0,
                "sim_min": 0,
                "sim_max": 1,
                "sim_step": 1,
                "chart_visible": False,
                "chart_color": "#c084fc",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
            },
        ],
        "actuators": [
            {
                # 2026-11-21 对齐当前画布（ivms.ivms）：只有一个四路继电器，节点地址 2003，
                # 通道接线 ch1=土壤喷灌 ch2=农药喷灌 ch3=杀虫灯 ch4=照明灯（按画布连线逐字命名）。
                "id": "relay_03",
                "relay_alias": "03",
                "name": "继电器组 03 · 田间四路执行器",
                "kind": "relay_group",
                "ivs_addr": "2003",
                "zone": "夏玉米核心示范田",
                "enabled": True,
                "builtin": True,
                "channels": [
                    {"ch": 1, "name": "土壤喷灌", "desc": "低土壤墒情根区精准补水", "icon": "💧", "ivs_widget": "土壤喷灌"},
                    {"ch": 2, "name": "农药喷灌", "desc": "玉米螟/蚜虫等靶向喷药处置", "icon": "🧪", "ivs_widget": "农药喷灌"},
                    {"ch": 3, "name": "杀虫灯", "desc": "1级轻度虫害物理诱杀(0化学农药)", "icon": "💡", "ivs_widget": "杀虫灯"},
                    {"ch": 4, "name": "照明灯", "desc": "田间补光/夜间作业照明", "icon": "🔆", "ivs_widget": "照明灯"},
                ],
            },
        ],
        "interlocks": [
            {
                "id": "soil_hum_irrigation_lock",
                "name": "土壤高湿防涝灌溉联锁 (L1)",
                "metric_key": "soil_hum",
                "operator": ">",
                "threshold": 75.0,
                "actuator_id": "relay_03",
                "channel": 1,
                "blocked_action": "ON",
                "message": "土壤湿度 > 75%，L1 边缘安全联锁拦截开启土壤喷灌防沤根",
                "enabled": True,
            },
            {
                "id": "soil_hum_spray_lock",
                "name": "土壤高湿防涝喷药联锁 (L1)",
                "metric_key": "soil_hum",
                "operator": ">",
                "threshold": 75.0,
                "actuator_id": "relay_03",
                "channel": 2,
                "blocked_action": "ON",
                "message": "土壤湿度 > 75%，L1 边缘安全联锁拦截开启农药喷灌防涝害",
                "enabled": True,
            },
        ],
    }


def _normalize_sensor_item(raw: dict, idx: int) -> dict:
    source_type = str(raw.get("source_type") or "virtual").lower()
    if source_type not in ("ivs", "virtual"):
        source_type = "virtual"

    metric_key = re.sub(r"[^a-zA-Z0-9_]", "_", str(raw.get("metric_key") or f"custom_{idx}")).strip("_")
    if not metric_key:
        metric_key = f"metric_{uuid.uuid4().hex[:6]}"

    sid = str(raw.get("id") or f"{source_type}_{metric_key}").strip()
    sim_min = float(raw.get("sim_min") if raw.get("sim_min") is not None else 0.0)
    sim_max = float(raw.get("sim_max") if raw.get("sim_max") is not None else 100.0)
    if sim_max < sim_min:
        sim_min, sim_max = sim_max, sim_min
    sim_val = float(raw.get("sim_value") if raw.get("sim_value") is not None else (sim_min + sim_max) / 2.0)

    def _opt_float(val: Any) -> Optional[float]:
        if val in (None, ""):
            return None
        return float(val)

    dev_type_raw = str(raw.get("dev_type") or "0x31").strip()
    if dev_type_raw and not dev_type_raw.lower().startswith("0x"):
        try:
            dev_type_raw = kv_codec.format_type_hex(int(dev_type_raw, 16))
        except ValueError:
            dev_type_raw = "0x31"

    return {
        "id": sid,
        "name": str(raw.get("name") or metric_key).strip(),
        "metric_key": metric_key,
        "source_type": source_type,
        "dev_type": dev_type_raw.upper().replace("0X", "0x"),
        "ivs_addr": str(raw.get("ivs_addr") or "*").strip().upper() or "*",
        "field": str(raw.get("field") or "value").strip(),
        "unit": str(raw.get("unit") or "").strip(),
        "icon": str(raw.get("icon") or ("🔌" if source_type == "ivs" else "🧪")).strip(),
        "value_type": "boolean" if raw.get("value_type") == "boolean" else "number",
        "min_threshold": _opt_float(raw.get("min_threshold")),
        "max_threshold": _opt_float(raw.get("max_threshold")),
        "sim_mode": raw.get("sim_mode") if raw.get("sim_mode") in ("manual", "random_walk", "sine") else "manual",
        "sim_value": sim_val,
        "sim_min": sim_min,
        "sim_max": sim_max,
        "sim_step": max(0.01, float(raw.get("sim_step") if raw.get("sim_step") is not None else 1.0)),
        "chart_visible": bool(raw.get("chart_visible", True)),
        "chart_color": str(raw.get("chart_color") or CHART_PALETTE[idx % len(CHART_PALETTE)]),
        "zone": str(raw.get("zone") or "自定义区").strip(),
        "enabled": bool(raw.get("enabled", True)),
        "builtin": bool(raw.get("builtin", False)),
    }


def _normalize_actuator_item(raw: dict, idx: int) -> dict:
    kind = str(raw.get("kind") or "relay_group").strip()
    if kind not in kv_codec.ACTUATOR_TYPES:
        kind = "virtual_switch"

    aid = str(raw.get("id") or f"{kind}_{idx}_{uuid.uuid4().hex[:4]}").strip()
    ivs_addr = str(raw.get("ivs_addr") or "").strip().upper()
    if kind != "virtual_switch":
        if not ivs_addr:
            ivs_addr = kv_codec.ACTUATOR_TYPES[kind]["default_addr"]
        # 验证十六进制地址格式
        kv_codec.parse_ivs_address(ivs_addr)

    item: Dict[str, Any] = {
        "id": aid,
        "name": str(raw.get("name") or aid).strip(),
        "kind": kind,
        "ivs_addr": ivs_addr,
        "zone": str(raw.get("zone") or "自定义区").strip(),
        "enabled": bool(raw.get("enabled", True)),
        "builtin": bool(raw.get("builtin", False)),
    }
    if raw.get("relay_alias"):
        item["relay_alias"] = str(raw["relay_alias"]).strip()
    elif kind == "relay_group" and aid.startswith("relay_"):
        item["relay_alias"] = aid.split("relay_", 1)[1]

    if kind == "relay_group":
        raw_chs = raw.get("channels") or []
        by_ch = {int(c["ch"]): c for c in raw_chs if isinstance(c, dict) and "ch" in c}
        channels = []
        for ch_num in (1, 2, 3, 4):
            c = by_ch.get(ch_num, {})
            channels.append({
                "ch": ch_num,
                "name": str(c.get("name") or f"通道 {ch_num}").strip(),
                "desc": str(c.get("desc") or "自定义继电器通道").strip(),
                "icon": str(c.get("icon") or "⚡").strip(),
                "ivs_widget": str(c.get("ivs_widget") or "").strip(),
            })
        item["channels"] = channels
    elif kind == "digital_tube":
        item["bind_metric"] = str(raw.get("bind_metric") or "").strip()

    return item


def _normalize_interlock_item(raw: dict, idx: int) -> dict:
    op = str(raw.get("operator") or ">").strip()
    if op not in (">", ">=", "<", "<=", "=="):
        op = ">"
    rid = str(raw.get("id") or f"rule_{idx}_{uuid.uuid4().hex[:4]}").strip()
    return {
        "id": rid,
        "name": str(raw.get("name") or rid).strip(),
        "metric_key": str(raw.get("metric_key") or "").strip(),
        "operator": op,
        "threshold": float(raw.get("threshold") if raw.get("threshold") is not None else 0.0),
        "actuator_id": str(raw.get("actuator_id") or "").strip(),
        "channel": int(raw.get("channel") or 1),
        "blocked_action": str(raw.get("blocked_action") or "ON").strip().upper(),
        "message": str(raw.get("message") or "触发 L1 边缘安全联锁拦截").strip(),
        "enabled": bool(raw.get("enabled", True)),
    }


def _normalize_registry(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return build_default_device_registry()
    sensors = [_normalize_sensor_item(s, i) for i, s in enumerate(raw.get("sensors") or []) if isinstance(s, dict)]
    actuators = [_normalize_actuator_item(a, i) for i, a in enumerate(raw.get("actuators") or []) if isinstance(a, dict)]
    interlocks = [_normalize_interlock_item(r, i) for i, r in enumerate(raw.get("interlocks") or []) if isinstance(r, dict)]
    return {
        "sensors": sensors,
        "actuators": actuators,
        "interlocks": interlocks,
    }


def load_device_registry() -> Dict[str, Any]:
    with _CONFIG_LOCK:
        if not os.path.isfile(DEVICES_CONFIG_PATH):
            return build_default_device_registry()
        try:
            with open(DEVICES_CONFIG_PATH, "r", encoding="utf-8") as f:
                return _normalize_registry(json.load(f))
        except Exception:
            return build_default_device_registry()


def save_device_registry(reg: Dict[str, Any]) -> Dict[str, Any]:
    normalized = _normalize_registry(reg)
    # 校验 metric_key 唯一性（针对已启用的传感项）
    seen_keys = set()
    for s in normalized["sensors"]:
        if s["metric_key"] in seen_keys:
            raise ValueError(f"传感器指标键 '{s['metric_key']}' 重复，请使用唯一的 metric_key")
        seen_keys.add(s["metric_key"])
    with _CONFIG_LOCK:
        with open(DEVICES_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(normalized, f, ensure_ascii=False, indent=2)
    return normalized
