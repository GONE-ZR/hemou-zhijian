"""
禾眸智鉴 — 全局配置与动态设备/模拟注册中心
负责：
  1. 环境变量 (.env) 与运行时连接配置持久化 (runtime_config.json)
  2. 动态设备与虚拟模拟配置持久化 (devices_config.json)
  3. 作物 × 生长期动态农艺阈值
  4. MQTT 主题定义与本机 IVS 端口探测
"""
import copy
import json
import math
import os
import re
import socket
import subprocess
import threading
import uuid
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

import kv_codec

from config_devices import _normalize_actuator_item, _normalize_interlock_item, _normalize_registry, _normalize_sensor_item, build_default_device_registry, load_device_registry, save_device_registry  # noqa: F401  （再导出：搬去 gateway/config_devices.py）
from config_devices import BASE_DIR, CHART_PALETTE, DEVICES_CONFIG_PATH, _CONFIG_LOCK  # noqa: F401
load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)
# 项目根 .env 与后台共用一份（模板见仓库根 .env.example）；已加载的变量不覆盖
load_dotenv(os.path.join(os.path.dirname(BASE_DIR), ".env"), override=False)

RUNTIME_CONFIG_PATH = os.path.join(BASE_DIR, "runtime_config.json")
DB_PATH = os.path.join(BASE_DIR, "hemou.db")

# ──────────────── MQTT 主题与客户端标识 ────────────────
MQTT_CLIENT_EDGE = "hemou-edge-gateway"
MQTT_CLIENT_BACK = "hemou-backend"

TOPIC_TELEMETRY = "hemou/field01/telemetry"
TOPIC_RELAY_CMD = "hemou/field01/relay/cmd"
TOPIC_RELAY_STATUS = "hemou/field01/relay/status"
TOPIC_DEVICE_CMD = "hemou/field01/device/cmd"
TOPIC_DEVICE_STATUS = "hemou/field01/device/status"
TOPIC_ALERT = "hemou/field01/alert"
TOPIC_GATEWAY_STATUS = "hemou/field01/gateway/status"
TOPIC_GATEWAY_CTRL = "hemou/field01/gateway/ctrl"

BACKEND_HOST = "0.0.0.0"
BACKEND_PORT = 8000

# ──────────────── 兼容性常量 ────────────────
INTERLOCK_SOIL_HUM_MAX = 75.0

CROP_THRESHOLDS: Dict[str, Dict[str, Dict[str, Any]]] = {
    "夏玉米": {
        "苗期": {
            "stage_subtitle": "蹲苗促根期",
            "soil_hum_min": 55, "soil_hum_max": 70,
            "air_hum_max": 80, "air_temp_min": 15, "air_temp_max": 34,
            "pests": ["地老虎", "玉米蓟马", "玉米蚜虫"],
            "diseases": ["玉米苗枯病", "根腐病"],
            "rule_text": "苗期控水蹲苗促深根（适墒 55%–70%），切忌大水漫灌；重点排查地老虎与蓟马危害心叶。",
        },
        "拔节期": {
            "stage_subtitle": "攻秆壮根期",
            "soil_hum_min": 60, "soil_hum_max": 75,
            "air_hum_max": 80, "air_temp_min": 18, "air_temp_max": 35,
            "pests": ["玉米螟", "草地贪夜蛾", "玉米蚜虫"],
            "diseases": ["玉米褐斑病", "玉米小斑病"],
            "rule_text": "拔节期需水需肥激增（适墒 60%–75%），遇夏旱缺水应联动精准滴灌与水肥追肥泵协同攻秆。",
        },
        "大喇叭口期": {
            "stage_subtitle": "水肥猛攻/防螟关键期",
            "soil_hum_min": 65, "soil_hum_max": 80,
            "air_hum_max": 78, "air_temp_min": 20, "air_temp_max": 35,
            "pests": ["玉米螟", "草地贪夜蛾", "玉米蚜虫"],
            "diseases": ["玉米大斑病", "玉米小斑病", "弯孢叶斑病"],
            "rule_text": "大喇叭口期是夏玉米防螟防斑与攻穗核心期（适墒 65%–80%）：轻度虫害优先频振灯物理诱杀，高湿严防大斑病并锁止滴灌。",
        },
        "抽雄吐丝期": {
            "stage_subtitle": "授粉保粒/防高温热害期",
            "soil_hum_min": 70, "soil_hum_max": 80,
            "air_hum_max": 78, "air_temp_min": 20, "air_temp_max": 35,
            "pests": ["玉米蚜虫", "棉铃虫", "玉米螟"],
            "diseases": ["玉米南方锈病", "玉米大斑病"],
            "rule_text": "抽雄吐丝期对‘卡脖旱’与 >35°C 高温极度敏感：高温低湿开启冠层微喷护粉降温；连阴高湿严防南方锈病与大斑病。",
        },
        "灌浆成熟期": {
            "stage_subtitle": "促粒增重/控水防倒期",
            "soil_hum_min": 60, "soil_hum_max": 72,
            "air_hum_max": 80, "air_temp_min": 16, "air_temp_max": 34,
            "pests": ["玉米穗虫", "玉米蚜虫"],
            "diseases": ["玉米茎基腐病(青枯)", "穗腐病"],
            "rule_text": "灌浆成熟期养根保叶促粒重（适墒 60%–72%），严禁积水沤根诱发茎基腐与倒伏；土壤过湿须立即强排散墒。",
        },
    },
    "冬小麦": {
        "返青拔节期": {
            "stage_subtitle": "促弱控旺期",
            "soil_hum_min": 60, "soil_hum_max": 75,
            "air_hum_max": 80, "air_temp_min": 5, "air_temp_max": 28,
            "pests": ["麦蚜", "红蜘蛛"],
            "diseases": ["纹枯病", "白粉病"],
            "rule_text": "返青拔节期适墒 60%–75%，促根蘖稳健生长，防范纹枯病高湿蔓延。",
        },
        "抽穗扬花期": {
            "stage_subtitle": "防赤霉保穗期",
            "soil_hum_min": 65, "soil_hum_max": 80,
            "air_hum_max": 75, "air_temp_min": 10, "air_temp_max": 30,
            "pests": ["蚜虫", "吸浆虫"],
            "diseases": ["赤霉病"],
            "rule_text": "抽穗扬花期若遇高湿严禁喷灌防诱发赤霉病，以强排散墒为主。",
        },
        "灌浆成熟期": {
            "stage_subtitle": "保粒防干热风期",
            "soil_hum_min": 55, "soil_hum_max": 70,
            "air_hum_max": 85, "air_temp_min": 15, "air_temp_max": 32,
            "pests": ["穗蚜"],
            "diseases": ["叶锈病"],
            "rule_text": "灌浆成熟期防范高温干热风，高温低湿时可启动冠层微喷护粒。",
        },
    },
}

DEFAULT_CROP = "夏玉米"
DEFAULT_STAGE = "大喇叭口期"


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


def compute_agronomic_indices(metrics: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """根据微气象与土壤墒情实时计算夏玉米温湿耦合植保风险指数 (PDI 0~100) 与冠层水汽压差 (VPD kPa)。"""
    m = metrics if isinstance(metrics, dict) else {}
    air_temp = m.get("air_temp")
    air_hum = m.get("air_hum")
    soil_hum = m.get("soil_hum")
    lux = m.get("lux")

    vpd_kpa: Optional[float] = None
    if isinstance(air_temp, (int, float)) and not isinstance(air_temp, bool) and isinstance(air_hum, (int, float)) and not isinstance(air_hum, bool):
        t_val = float(air_temp)
        rh_val = max(0.0, min(100.0, float(air_hum)))
        es = 0.61078 * math.exp((17.27 * t_val) / (t_val + 237.3))
        vpd_kpa = round(max(0.0, es * (1.0 - rh_val / 100.0)), 2)

    # 温度因子 (夏玉米常见叶斑/虫害适温 24~31°C 高发)
    if isinstance(air_temp, (int, float)) and not isinstance(air_temp, bool):
        t = float(air_temp)
        if 24.0 <= t <= 31.0:
            temp_score = 35.0
        elif (20.0 <= t < 24.0) or (31.0 < t <= 35.0):
            temp_score = 25.0
        elif t > 35.0:
            temp_score = 26.0
        else:
            temp_score = 12.0
    else:
        temp_score = 18.0

    # 空气湿度因子
    if isinstance(air_hum, (int, float)) and not isinstance(air_hum, bool):
        hum_score = max(0.0, min(42.0, (float(air_hum) - 45.0) * 0.95))
    else:
        hum_score = 15.0

    # 土壤过湿/干旱高温复合胁迫因子
    soil_score = 0.0
    if isinstance(soil_hum, (int, float)) and not isinstance(soil_hum, bool):
        sh = float(soil_hum)
        soil_score = max(0.0, min(13.0, (sh - 62.0) * 0.55))
        if sh < 45.0 and isinstance(air_temp, (int, float)) and float(air_temp) > 33.0:
            soil_score += 10.0

    # 寡照高湿冠层郁闭因子
    lux_score = 0.0
    if isinstance(lux, (int, float)) and not isinstance(lux, bool) and isinstance(air_hum, (int, float)) and not isinstance(air_hum, bool):
        if float(lux) < 8000.0 and float(air_hum) > 78.0:
            lux_score = 10.0
        elif float(lux) < 15000.0 and float(air_hum) > 72.0:
            lux_score = 5.0

    pdi_risk = int(round(max(5.0, min(100.0, temp_score + hum_score + soil_score + lux_score))))
    if pdi_risk >= 75:
        pdi_status = "高危预警"
    elif pdi_risk >= 55:
        pdi_status = "关注预防"
    else:
        pdi_status = "低风险平稳"

    return {
        "pdi_risk": pdi_risk,
        "pdi_status": pdi_status,
        "vpd_kpa": vpd_kpa,
    }

CORN_VISION_SAMPLES: Dict[str, Dict[str, Any]] = {
    "healthy": {
        "sample_key": "healthy",
        "title": "0级 · 健康夏玉米功能叶",
        "category": "healthy",
        "category_label": "健康无病虫",
        "target_name": "健康夏玉米叶片 (Healthy Corn Leaf)",
        "pdi_level": 0,
        "grade_text": "0级 · 健康 (0.0%)",
        "area_ratio": 0.0,
        "detections": [],
        "ipm_hint": "叶片叶绿素分布均匀，未检出虫蚀孔或病斑，保持常态化微气象监测，零农药投入。",
    },
    "mild_pest": {
        "sample_key": "mild_pest",
        "title": "1级 · 玉米蚜虫/初孵玉米螟",
        "category": "pest",
        "category_label": "虫害 · 绿色物理优先",
        "target_name": "玉米蚜虫 / 初孵玉米螟 (Corn Aphid & Borer)",
        "pdi_level": 1,
        "grade_text": "1级 · 轻度虫害 (<5%)",
        "area_ratio": 3.2,
        "detections": [
            {"label": "corn_aphid", "label_zh": "玉米蚜虫", "conf": 0.93, "x": 0.28, "y": 0.34, "w": 0.14, "h": 0.12, "color": "#f59e0b"},
            {"label": "corn_aphid", "label_zh": "玉米蚜虫", "conf": 0.89, "x": 0.56, "y": 0.51, "w": 0.13, "h": 0.11, "color": "#f59e0b"},
        ],
        "ipm_hint": "轻度虫害 (<5%)：严格遵循绿色植保铁律，严禁喷洒化学农药！优先开启【R02·CH1 太阳能频振杀虫灯】物理诱杀（0 农药）。",
    },
    "moderate_disease": {
        "sample_key": "moderate_disease",
        "title": "2级 · 玉米大斑病 (真菌病害)",
        "category": "disease",
        "category_label": "真菌病害 · 严禁开杀虫灯",
        "target_name": "玉米大斑病 (Northern Corn Leaf Blight)",
        "pdi_level": 2,
        "grade_text": "2级 · 中度病害 (5~15%)",
        "area_ratio": 11.8,
        "detections": [
            {"label": "northern_leaf_blight", "label_zh": "玉米大斑病", "conf": 0.95, "x": 0.18, "y": 0.28, "w": 0.24, "h": 0.15, "color": "#fb923c"},
            {"label": "northern_leaf_blight", "label_zh": "玉米大斑病", "conf": 0.92, "x": 0.46, "y": 0.44, "w": 0.27, "h": 0.16, "color": "#fb923c"},
            {"label": "northern_leaf_blight", "label_zh": "玉米大斑病", "conf": 0.88, "x": 0.62, "y": 0.25, "w": 0.21, "h": 0.14, "color": "#fb923c"},
        ],
        "ipm_hint": "病虫精准分流：玉米大斑病属于真菌病害，频振杀虫灯完全无效！严禁开启杀虫灯，应立即排涝降湿并启用【R02·CH3 靶向杀菌抑霉阀】。",
    },
    "severe_pest": {
        "sample_key": "severe_pest",
        "title": "3级 · 草地贪夜蛾/玉米螟重度爆发",
        "category": "pest",
        "category_label": "虫害 · 应急联防",
        "target_name": "玉米螟 / 草地贪夜蛾 (Fall Armyworm & Borer)",
        "pdi_level": 3,
        "grade_text": "3级 · 重度虫害 (>15%)",
        "area_ratio": 24.6,
        "detections": [
            {"label": "corn_borer", "label_zh": "玉米螟蛀孔", "conf": 0.96, "x": 0.14, "y": 0.24, "w": 0.24, "h": 0.22, "color": "#f43f5e"},
            {"label": "armyworm", "label_zh": "草地贪夜蛾", "conf": 0.94, "x": 0.41, "y": 0.30, "w": 0.25, "h": 0.25, "color": "#f43f5e"},
            {"label": "corn_borer", "label_zh": "虫粪与蛀伤", "conf": 0.91, "x": 0.67, "y": 0.42, "w": 0.22, "h": 0.24, "color": "#f43f5e"},
            {"label": "armyworm", "label_zh": "心叶取食窗", "conf": 0.89, "x": 0.26, "y": 0.56, "w": 0.24, "h": 0.22, "color": "#f43f5e"},
        ],
        "ipm_hint": "3级重度害虫 (>15%)：已突破防治指标！建议协同开启【R02·CH1 频振灯 + R02·CH2 生物杀虫阀 + R02·CH4 声光报警】应急压制，同时锁定冠层微喷防冲刷。",
    },
}

CORN_DEMO_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "preset_a",
        "label": "剧本A · 轻度玉米蚜(0农药诱杀)",
        "desc": "大喇叭口期阴天高湿，诱发 PDI≥75 微气象前哨预警 + 1级轻度蚜虫，仅开频振灯物理灭虫并触发土壤防涝联锁。",
        "crop": "夏玉米",
        "stage": "大喇叭口期",
        "sample_key": "mild_pest",
        "metrics": {
            "air_temp": 26.8,
            "air_hum": 88.0,
            "soil_temp": 23.5,
            "soil_hum": 78.0,
            "lux": 6800,
            "co2": 460,
        },
    },
    {
        "id": "preset_b",
        "label": "剧本B · 拔节期夏旱(水肥协同)",
        "desc": "拔节期高温晴旱、土壤偏干 (42%) 且叶片健康，触发精准滴灌与水肥一体化追肥泵协同攻秆。",
        "crop": "夏玉米",
        "stage": "拔节期",
        "sample_key": "healthy",
        "metrics": {
            "air_temp": 33.5,
            "air_hum": 40.0,
            "soil_temp": 26.2,
            "soil_hum": 42.0,
            "lux": 58000,
            "co2": 410,
        },
    },
    {
        "id": "preset_c",
        "label": "剧本C · 高湿大斑病(病虫分流)",
        "desc": "抽雄吐丝期连阴高湿 + 2级玉米大斑病（真菌），验证绝不开杀虫灯、联动强排涝+靶向杀菌并锁止冠层微喷防冲刷。",
        "crop": "夏玉米",
        "stage": "抽雄吐丝期",
        "sample_key": "moderate_disease",
        "metrics": {
            "air_temp": 27.8,
            "air_hum": 90.0,
            "soil_temp": 24.4,
            "soil_hum": 82.0,
            "lux": 5200,
            "co2": 485,
        },
    },
]

def parse_relay_address(addr_str: str) -> int:
    return kv_codec.parse_ivs_address(addr_str)

# =====================================================================
#  运行时连接与 AI 配置 (runtime_config.json)
# =====================================================================

DEFAULT_RUNTIME_CONFIG: Dict[str, Any] = {
    "mode": "real",  # "real" | "mock"
    "ivs_ip": "",
    "ivs_port": 4000,
    "mqtt_host": os.getenv("MQTT_HOST", "127.0.0.1"),
    "mqtt_port": int(os.getenv("MQTT_PORT", "1883")),
    "mqtt_username": "",
    "mqtt_password": "",
    "poll_interval_sec": 2.0,
    "llm": {
        "provider": "deepseek",
        "api_base": os.getenv("LLM_API_BASE", "https://api.deepseek.com/v1"),
        "model": os.getenv("LLM_MODEL", "deepseek-chat"),
        "api_key": "",
    },
    "vision": {
        "mode": "stub",  # "stub" | "remote_api" | "local_yolo"
        "remote_url": "",
        "model_path": "best.pt",
        "confidence": 0.25,
    },
}

def _merge_runtime_config(raw: Any) -> Dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_RUNTIME_CONFIG)
    if not isinstance(raw, dict):
        return cfg

    if str(raw.get("mode", "")).lower() in ("real", "mock"):
        cfg["mode"] = str(raw["mode"]).lower()
    if raw.get("ivs_ip") is not None:
        cfg["ivs_ip"] = str(raw["ivs_ip"]).strip()
    if raw.get("ivs_port") not in (None, ""):
        cfg["ivs_port"] = max(1, min(65535, int(raw["ivs_port"])))
    if raw.get("mqtt_host"):
        cfg["mqtt_host"] = str(raw["mqtt_host"]).strip()
    if raw.get("mqtt_port") not in (None, ""):
        cfg["mqtt_port"] = max(1, min(65535, int(raw["mqtt_port"])))
    if raw.get("mqtt_username") is not None:
        cfg["mqtt_username"] = str(raw["mqtt_username"]).strip()
    if raw.get("mqtt_password") is not None:
        cfg["mqtt_password"] = str(raw["mqtt_password"])
    if raw.get("poll_interval_sec") not in (None, ""):
        # 2026-11-17：下限从 0.5s 放到 0.05s。原来这里把周期钳死在 500ms，
        # 界面无论怎么改都不可能更快；现在按配置真正生效（实测可到 ~100ms）。
        cfg["poll_interval_sec"] = max(0.05, min(60.0, float(raw["poll_interval_sec"])))

    if isinstance(raw.get("llm"), dict):
        llm_in = raw["llm"]
        if llm_in.get("provider"):
            cfg["llm"]["provider"] = str(llm_in["provider"]).strip()
        if llm_in.get("api_base"):
            cfg["llm"]["api_base"] = str(llm_in["api_base"]).strip().rstrip("/")
        if llm_in.get("model"):
            cfg["llm"]["model"] = str(llm_in["model"]).strip()
        if llm_in.get("api_key") is not None:
            cfg["llm"]["api_key"] = str(llm_in["api_key"]).strip()

    if isinstance(raw.get("vision"), dict):
        vis_in = raw["vision"]
        if vis_in.get("mode") in ("stub", "remote_api", "local_yolo"):
            cfg["vision"]["mode"] = vis_in["mode"]
        if vis_in.get("remote_url") is not None:
            cfg["vision"]["remote_url"] = str(vis_in["remote_url"]).strip()
        if vis_in.get("model_path"):
            cfg["vision"]["model_path"] = str(vis_in["model_path"]).strip()
        if vis_in.get("confidence") not in (None, ""):
            cfg["vision"]["confidence"] = max(0.05, min(0.95, float(vis_in["confidence"])))

    return cfg

def load_runtime_config() -> Dict[str, Any]:
    with _CONFIG_LOCK:
        if not os.path.isfile(RUNTIME_CONFIG_PATH):
            return copy.deepcopy(DEFAULT_RUNTIME_CONFIG)
        try:
            with open(RUNTIME_CONFIG_PATH, "r", encoding="utf-8") as f:
                return _merge_runtime_config(json.load(f))
        except Exception:
            return copy.deepcopy(DEFAULT_RUNTIME_CONFIG)

def save_runtime_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _CONFIG_LOCK:
        current = copy.deepcopy(DEFAULT_RUNTIME_CONFIG)
        if os.path.isfile(RUNTIME_CONFIG_PATH):
            try:
                with open(RUNTIME_CONFIG_PATH, "r", encoding="utf-8") as f:
                    current = _merge_runtime_config(json.load(f))
            except Exception as exc:
                _log_swallowed(None, 'gateway/config.py:427', exc)

        for k, v in (patch or {}).items():
            if k == "llm" and isinstance(v, dict):
                merged_llm = dict(current["llm"])
                for lk, lv in v.items():
                    if lk == "api_key" and lv == "__KEEP__":
                        continue
                    merged_llm[lk] = lv
                current["llm"] = merged_llm
            elif k == "vision" and isinstance(v, dict):
                merged_vis = dict(current["vision"])
                merged_vis.update(v)
                current["vision"] = merged_vis
            else:
                current[k] = v

        cfg = _merge_runtime_config(current)
        with open(RUNTIME_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return cfg

def get_effective_llm_config(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    c = cfg or load_runtime_config()
    llm = c.get("llm", {})
    key = (llm.get("api_key") or os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or "").strip()
    return {
        "provider": llm.get("provider", "deepseek"),
        "api_base": (llm.get("api_base") or os.getenv("LLM_API_BASE") or "https://api.deepseek.com/v1").rstrip("/"),
        "model": llm.get("model") or os.getenv("LLM_MODEL") or "deepseek-chat",
        "api_key": key,
    }

def mask_runtime_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """返回前端展示用的安全配置（隐藏真实 API Key 与密码明文）"""
    safe = copy.deepcopy(cfg)
    effective_key = get_effective_llm_config(cfg)["api_key"]
    masked = ""
    if effective_key:
        masked = effective_key[:4] + "****" + effective_key[-4:] if len(effective_key) > 8 else "****"
    safe["llm"] = {
        "provider": cfg.get("llm", {}).get("provider", "deepseek"),
        "api_base": cfg.get("llm", {}).get("api_base", "https://api.deepseek.com/v1"),
        "model": cfg.get("llm", {}).get("model", "deepseek-chat"),
        "has_api_key": bool(effective_key),
        "api_key_masked": masked,
    }
    return safe

# =====================================================================
#  动态设备与环境模拟注册表 (devices_config.json)
# =====================================================================

# =====================================================================
#  本机 IVS 端口候选 IP 探测
# =====================================================================

def detect_local_ivs_candidates(port: int = 4000) -> List[str]:
    """扫描本机 TCP 正在监听指定端口 (默认 4000) 的候选 IPv4 地址"""
    specific_ips: List[str] = []
    wildcard_found = False
    try:
        out = subprocess.check_output(
            ["netstat", "-an", "-p", "tcp"],
            text=True,
            errors="ignore",
            timeout=5,
        )
        pattern = re.compile(
            rf"^\s*TCP\s+(\d+\.\d+\.\d+\.\d+):{int(port)}\s+\S+\s+(LISTENING|侦听)",
            re.IGNORECASE,
        )
        for line in out.splitlines():
            m = pattern.search(line)
            if not m:
                continue
            ip = m.group(1)
            if ip == "0.0.0.0":
                wildcard_found = True
            elif ip not in specific_ips:
                specific_ips.append(ip)
    except Exception as exc:
        _log_swallowed(None, 'gateway/config.py:509', exc)

    result = list(specific_ips)
    if wildcard_found:
        if "127.0.0.1" not in result:
            result.append("127.0.0.1")
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip not in result and not ip.startswith("169.254."):
                    result.append(ip)
        except Exception as exc:
            _log_swallowed(None, 'gateway/config.py:521', exc)
    return result
