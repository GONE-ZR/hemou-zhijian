"""
禾眸智鉴 — kv_wsn 9字节协议编解码与设备能力注册表
封装官方 kv_wsn SDK 的全部传感解析与执行指令生成，支持动态发现与自定义设备扩展。
"""
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from kv_wsn.src import data_conversion as dc
from kv_wsn.src.link_base import DeviceType
from kv_wsn.src.make_command import (
    make_door_magnetic_alarm_command,
    make_electric_curtain_command,
    make_led_command,
    make_relay_command,
    make_smart_socket_command,
)

PING_FRAME = b"\xA5\x00\x00\xFF\xFF\xFF\xFF\xFF\x5A"

from kv_decode import SensorCodecSpec, _decode_air_th, _decode_digital_tube, _decode_door_alarm, _decode_soil_th, _decode_std_th, default_ivs_addr_str, format_type_hex, parse_ivs_address, sanitize_digital_tube_text  # noqa: F401  （再导出：搬去 gateway/kv_decode.py）

SENSOR_CODECS: Dict[int, SensorCodecSpec] = {
    DeviceType.CollectorAirTemperatureHumidity.value: SensorCodecSpec(
        type_int=DeviceType.CollectorAirTemperatureHumidity.value,
        label="农业采集器 · 空气温湿度",
        category="农业气象",
        fields=[
            {"field": "air_temp", "label": "空气温度", "unit": "°C", "type": "number", "icon": "🌡️"},
            {"field": "air_hum", "label": "空气湿度", "unit": "%", "type": "number", "icon": "💧"},
        ],
        decoder=_decode_air_th,
    ),
    DeviceType.CollectorSoilTemperatureHumidity.value: SensorCodecSpec(
        type_int=DeviceType.CollectorSoilTemperatureHumidity.value,
        label="农业采集器 · 土壤温湿度",
        category="土壤墒情",
        fields=[
            {"field": "soil_temp", "label": "土壤温度", "unit": "°C", "type": "number", "icon": "🌱"},
            {"field": "soil_hum", "label": "土壤湿度", "unit": "%", "type": "number", "icon": "🏜️"},
        ],
        decoder=_decode_soil_th,
    ),
    DeviceType.CollectorCO2.value: SensorCodecSpec(
        type_int=DeviceType.CollectorCO2.value,
        label="农业采集器 · CO₂浓度",
        category="农业气象",
        fields=[{"field": "value", "label": "CO₂浓度", "unit": "ppm", "type": "number", "icon": "🌫️"}],
        decoder=lambda d: {"value": int(dc.get_collector_co2(d))},
    ),
    DeviceType.CollectorLight.value: SensorCodecSpec(
        type_int=DeviceType.CollectorLight.value,
        label="农业采集器 · 光照强度",
        category="农业气象",
        fields=[{"field": "value", "label": "光照强度", "unit": "Lux", "type": "number", "icon": "☀️"}],
        decoder=lambda d: {"value": int(dc.get_collector_light(d))},
    ),
    DeviceType.TemperatureHumidity.value: SensorCodecSpec(
        type_int=DeviceType.TemperatureHumidity.value,
        label="通用温湿度传感器 (0x30)",
        category="环境监测",
        fields=[
            {"field": "temp", "label": "环境温度", "unit": "°C", "type": "number", "icon": "🌡️"},
            {"field": "hum", "label": "环境湿度", "unit": "%", "type": "number", "icon": "💧"},
        ],
        decoder=_decode_std_th,
    ),
    DeviceType.BarometricPressure.value: SensorCodecSpec(
        type_int=DeviceType.BarometricPressure.value,
        label="大气压力传感器 (0x43)",
        category="环境监测",
        fields=[{"field": "value", "label": "大气压力", "unit": "kPa", "type": "number", "icon": "🧭"}],
        decoder=lambda d: {"value": round(float(dc.get_barometric_pressure(d)), 2)},
    ),
    # IVS 私有类型 0x3C/0x3D（2026-11-21 实测画布：PH=7 发 0x02BC=700、氨氮=100ppm 发
    # 0x2710=10000，均为 2 字节大端 ×100 编码），原枚举表没有，按 unknown 丢弃导致网页无值。
    0x3C: SensorCodecSpec(
        type_int=0x3C,
        label="氨氮传感器 (0x3C)",
        category="水质监测",
        fields=[{"field": "value", "label": "氨氮", "unit": "ppm", "type": "number", "icon": "🧫"}],
        decoder=lambda d: {"value": round(float(dc.get_nh3_nitrogen(d)), 2)},
    ),
    0x3D: SensorCodecSpec(
        type_int=0x3D,
        label="PH值传感器 (0x3D)",
        category="水质监测",
        fields=[{"field": "value", "label": "PH值", "unit": "pH", "type": "number", "icon": "🧪"}],
        decoder=lambda d: {"value": round(float(dc.get_ph_value(d)), 2)},
    ),
    # 2026-11-24：v4.0 画布新增 7 类（实测帧已确认）
    0x3A: SensorCodecSpec(
        type_int=0x3A,
        label="水温传感器 (0x3A)",
        category="水质监测",
        fields=[{"field": "value", "label": "水温", "unit": "°C", "type": "number", "icon": "🌡️"}],
        decoder=lambda d: {"value": round(int.from_bytes(d[:2], "big") / 100.0, 2)},
    ),
    0x45: SensorCodecSpec(
        type_int=0x45,
        label="角度传感器 (0x45)",
        category="植株状态",
        fields=[{"field": "value", "label": "倒伏角度", "unit": "°", "type": "number", "icon": "📐"}],
        decoder=lambda d: {"value": int.from_bytes(d[:4], "big")},
    ),
    0x46: SensorCodecSpec(
        type_int=0x46,
        label="位移传感器 (0x46)",
        category="工程测控",
        fields=[{"field": "value", "label": "闸门开度", "unit": "mm", "type": "number", "icon": "🚪"}],
        decoder=lambda d: {"value": int.from_bytes(d[:4], "big")},
    ),
    0x48: SensorCodecSpec(
        type_int=0x48,
        label="拉压力传感器 (0x48)",
        category="工程测控",
        fields=[{"field": "value", "label": "肥桶余量", "unit": "g", "type": "number", "icon": "⚖️"}],
        decoder=lambda d: {"value": int.from_bytes(d[:4], "big")},
    ),
    0x62: SensorCodecSpec(
        type_int=0x62,
        label="光电编码器转速 (0x62)",
        category="泵工况",
        fields=[{"field": "value", "label": "转速", "unit": "rpm", "type": "number", "icon": "🌀"}],
        # 实测帧 01 00 04 0F：后两字节才是 rpm（1039）
        decoder=lambda d: {"value": int.from_bytes(d[2:4], "big")},
    ),
    0x70: SensorCodecSpec(
        type_int=0x70,
        label="红外对射光栅 (0x70)",
        category="边界安防",
        fields=[{"field": "value", "label": "光栅", "unit": "", "type": "boolean", "icon": "🚧"}],
        # 画布无警戒时发 FF FF FF FF，统一归 0，避免越界被丢
        decoder=lambda d: {"value": 1 if d[0] == 0x01 else 0},
    ),
    0xCA: SensorCodecSpec(
        type_int=0xCA,
        label="紧急停泵按钮 (0xCA)",
        category="安全",
        fields=[{"field": "value", "label": "急停", "unit": "", "type": "boolean", "icon": "🛑"}],
        decoder=lambda d: {"value": 1 if d[0] == 0x01 else 0},
    ),
    DeviceType.Pm25.value: SensorCodecSpec(
        type_int=DeviceType.Pm25.value,
        label="PM2.5 空气质量传感器 (0x44)",
        category="环境监测",
        fields=[{"field": "value", "label": "PM2.5", "unit": "ug/m³", "type": "number", "icon": "💨"}],
        decoder=lambda d: {"value": int(dc.get_pm_2_5(d))},
    ),
    DeviceType.UltrasonicLiquidLevel.value: SensorCodecSpec(
        type_int=DeviceType.UltrasonicLiquidLevel.value,
        label="超声波液位传感器 (0x49)",
        category="灌溉水箱",
        fields=[{"field": "value", "label": "液位高度", "unit": "mm", "type": "number", "icon": "🌊"}],
        decoder=lambda d: {"value": int(dc.get_ultrasonic_liquid_level(d))},
    ),
    DeviceType.Thermocouple.value: SensorCodecSpec(
        type_int=DeviceType.Thermocouple.value,
        label="热偶温度传感器 (0x4A)",
        category="环境监测",
        fields=[{"field": "value", "label": "热偶温度", "unit": "°C", "type": "number", "icon": "🔥"}],
        decoder=lambda d: {"value": round(float(dc.get_thermocouple(d)), 2)},
    ),
    DeviceType.PhotosensitiveResistor.value: SensorCodecSpec(
        type_int=DeviceType.PhotosensitiveResistor.value,
        label="光敏电阻传感器 (0x55)",
        category="环境监测",
        fields=[{"field": "value", "label": "光照度", "unit": "Lux", "type": "number", "icon": "🔆"}],
        decoder=lambda d: {"value": int(dc.get_photoresistance(d))},
    ),
    DeviceType.LaserRanging.value: SensorCodecSpec(
        type_int=DeviceType.LaserRanging.value,
        label="激光测距传感器 (0x41)",
        category="工程测控",
        fields=[{"field": "value", "label": "测距值", "unit": "mm", "type": "number", "icon": "📏"}],
        decoder=lambda d: {"value": int(dc.get_laser_ranging(d))},
    ),
    DeviceType.Smoke.value: SensorCodecSpec(
        type_int=DeviceType.Smoke.value,
        label="烟雾传感器 (0x40)",
        category="安防预警",
        fields=[{"field": "value", "label": "烟雾告警", "unit": "", "type": "boolean", "icon": "🚨"}],
        decoder=lambda d: {"value": 1 if dc.get_bool_sensor_status(d) else 0},
    ),
    DeviceType.Fire.value: SensorCodecSpec(
        type_int=DeviceType.Fire.value,
        label="火焰传感器 (0x51)",
        category="安防预警",
        fields=[{"field": "value", "label": "火焰告警", "unit": "", "type": "boolean", "icon": "🔥"}],
        decoder=lambda d: {"value": 1 if dc.get_bool_sensor_status(d) else 0},
    ),
    DeviceType.Infrared.value: SensorCodecSpec(
        type_int=DeviceType.Infrared.value,
        label="人体红外传感器 (0x50)",
        category="安防预警",
        fields=[{"field": "value", "label": "红外触发", "unit": "", "type": "boolean", "icon": "👁️"}],
        decoder=lambda d: {"value": 1 if dc.get_bool_sensor_status(d) else 0},
    ),
    DeviceType.Sound.value: SensorCodecSpec(
        type_int=DeviceType.Sound.value,
        label="声音传感器 (0x63)",
        category="安防预警",
        fields=[{"field": "value", "label": "声音触发", "unit": "", "type": "boolean", "icon": "🔊"}],
        decoder=lambda d: {"value": 1 if dc.get_bool_sensor_status(d) else 0},
    ),
    DeviceType.Shake.value: SensorCodecSpec(
        type_int=DeviceType.Shake.value,
        label="震动传感器 (0x60)",
        category="安防预警",
        fields=[{"field": "value", "label": "震动触发", "unit": "", "type": "boolean", "icon": "📳"}],
        decoder=lambda d: {"value": 1 if dc.get_bool_sensor_status(d) else 0},
    ),
}

ACTUATOR_TYPES: Dict[str, Dict[str, Any]] = {
    "relay_group": {
        "label": "四路继电器控制组 (0x20)",
        "type_int": DeviceType.Relay.value,
        "default_addr": "2001",
        "supports_ivs": True,
        "description": "对应 IVS 4路继电器，支持独立控制 CH1~CH4 开关并保持其余通道状态",
    },
    "smart_socket": {
        "label": "智能插座开关 (0x80)",
        "type_int": DeviceType.SmartSocket.value,
        "default_addr": "8001",
        "supports_ivs": True,
        "description": "单路开关控制（ON/OFF）",
    },
    "digital_tube": {
        "label": "数码管显示牌 (0x10)",
        "type_int": DeviceType.DigitalTube.value,
        "default_addr": "1001",
        "supports_ivs": True,
        "description": "显示 4 位数字（0000~9999）与指示灯，可绑定实时传感器自动同步数值",
    },
    "electric_curtain": {
        "label": "通用三态电动执行机构 (0xB0)",
        "type_int": DeviceType.ElectricCurtain.value,
        "default_addr": "B001",
        "supports_ivs": True,
        "description": "支持开 (OPEN)、停 (STOP)、关 (CLOSE) 三态控制",
    },
    "door_alarm": {
        "label": "门磁报警器 (0xA0)",
        "type_int": DeviceType.DoorMagneticAlarm.value,
        "default_addr": "A001",
        "supports_ivs": True,
        "description": "支持布防 (ARM) / 撤防 (DISARM)",
    },
    "virtual_switch": {
        "label": "虚拟仿真执行器 (软件模拟)",
        "type_int": None,
        "default_addr": "",
        "supports_ivs": False,
        "description": "无需 IVS 硬件节点，通过 MQTT 实时同步状态，用于新设备原型验证",
    },
}

def decode_frame(frame: bytes) -> Optional[Dict[str, Any]]:
    """
    解析单个 9 字节 kv_wsn 上行帧 (B5 [Type] [Addr] [Data 5B] 5B)。
    返回统一结构: kind ('sensor'|'relay'|'actuator'|'unknown'), type_int, type_hex,
    type_name, addr_int, addr_hex, ivs_addr, data (dict).
    """
    if not isinstance(frame, (bytes, bytearray)) or len(frame) != 9:
        return None
    if frame[0] != 0xB5 or frame[8] != 0x5B:
        return None

    type_int = frame[1]
    addr_int = frame[2]
    data = bytes(frame[3:8])
    base = {
        "type_int": type_int,
        "type_hex": format_type_hex(type_int),
        "addr_int": addr_int,
        "addr_hex": f"{addr_int:02X}",
        "ivs_addr": default_ivs_addr_str(type_int, addr_int),
        "raw_hex": frame.hex(" ").upper(),
    }

    if type_int == DeviceType.Relay.value:
        channels = list(dc.get_relay_status(data))
        return {
            **base,
            "kind": "relay",
            "type_name": "四路继电器 (0x20)",
            "data": {"channels": channels},
        }

    if type_int == DeviceType.DigitalTube.value:
        return {
            **base,
            "kind": "actuator",
            "actuator_kind": "digital_tube",
            "type_name": "数码管显示牌 (0x10)",
            "data": _decode_digital_tube(data),
        }

    if type_int == DeviceType.SmartSocket.value:
        return {
            **base,
            "kind": "actuator",
            "actuator_kind": "smart_socket",
            "type_name": "智能插座 (0x80)",
            "data": {"on": bool(dc.get_smart_socket_status(data))},
        }

    if type_int == DeviceType.ElectricCurtain.value:
        st = int(dc.get_electric_curtain_status(data))
        st_name = {1: "OPEN", 2: "CLOSE", 0: "STOP"}.get(st, "STOP")
        return {
            **base,
            "kind": "actuator",
            "actuator_kind": "electric_curtain",
            "type_name": "电动窗帘 (0xB0)",
            "data": {"state_code": st, "state": st_name},
        }

    if type_int == DeviceType.DoorMagneticAlarm.value:
        return {
            **base,
            "kind": "actuator",
            "actuator_kind": "door_alarm",
            "type_name": "门磁报警器 (0xA0)",
            "data": _decode_door_alarm(data),
        }

    spec = SENSOR_CODECS.get(type_int)
    if spec is not None:
        return {
            **base,
            "kind": "sensor",
            "type_name": spec.label,
            "data": spec.decoder(data),
        }

    return {
        **base,
        "kind": "unknown",
        "type_name": f"未知设备 ({format_type_hex(type_int)})",
        "data": {"raw_data_hex": data.hex(" ").upper()},
    }

def encode_actuator_command(
    kind: str,
    addr_int: int,
    action: str,
    channel: int = 1,
    value: Any = None,
    current_relay_states: Optional[List[bool]] = None,
) -> Dict[str, Any]:
    """
    为指定类型的 kv_wsn 执行器生成 9 字节控制指令与回读状态摘要。
    """
    act = str(action or "").strip().upper()
    if kind == "relay_group":
        if channel not in (1, 2, 3, 4):
            raise ValueError(f"继电器通道必须为 1~4，当前为 {channel}")
        turn_on = act in ("ON", "1", "TRUE", "OPEN", "开启")
        states = list(current_relay_states or [False, False, False, False])
        if len(states) != 4:
            states = [False, False, False, False]
        states[channel - 1] = turn_on
        frame = make_relay_command(addr_int, states)
        return {
            "frame": frame,
            "state": "ON" if turn_on else "OFF",
            "channels": states,
        }

    if kind == "smart_socket":
        turn_on = act in ("ON", "1", "TRUE", "OPEN", "开启")
        frame = make_smart_socket_command(addr_int, turn_on)
        return {"frame": frame, "state": "ON" if turn_on else "OFF"}

    if kind == "digital_tube":
        num_str = sanitize_digital_tube_text(value if value is not None else "0000")
        turn_on = act not in ("OFF", "0", "FALSE", "CLOSE", "关闭")
        frame = make_led_command(addr_int, num_str, turn_on)
        return {"frame": frame, "state": "ON" if turn_on else "OFF", "value": num_str}

    if kind == "electric_curtain":
        if act in ("OPEN", "ON", "1", "开"):
            code, label = 1, "OPEN"
        elif act in ("CLOSE", "OFF", "2", "关"):
            code, label = 2, "CLOSE"
        else:
            code, label = 0, "STOP"
        frame = make_electric_curtain_command(addr_int, code)
        return {"frame": frame, "state": label, "state_code": code}

    if kind == "door_alarm":
        armed = 1 if act in ("ARM", "ON", "1", "TRUE", "布防") else 0
        frame = make_door_magnetic_alarm_command(addr_int, armed)
        return {"frame": frame, "state": "ARMED" if armed else "DISARMED"}

    raise ValueError(f"不支持的 IVS 执行器类型: {kind}")

def get_device_catalog() -> Dict[str, Any]:
    """返回前端【添加自定义设备】所需的全部 kv_wsn 传感/执行/虚拟模拟能力目录"""
    sensors = []
    for type_int, spec in SENSOR_CODECS.items():
        sensors.append({
            "dev_type": format_type_hex(type_int),
            "label": spec.label,
            "category": spec.category,
            "default_addr": default_ivs_addr_str(type_int, 6 if type_int in (0x31, 0x32, 0x33, 0x34) else 1),
            "fields": spec.fields,
        })
    actuators = [
        {"kind": kind, **meta}
        for kind, meta in ACTUATOR_TYPES.items()
    ]
    virtual_templates = [
        {
            "name": "模拟降雨强度",
            "metric_key": "sim_rain_mm",
            "unit": "mm/h",
            "icon": "🌧️",
            "sim_mode": "manual",
            "sim_value": 0.0,
            "sim_min": 0.0,
            "sim_max": 50.0,
            "sim_step": 1.0,
            "zone": "气象模拟",
        },
        {
            "name": "模拟土壤酸碱度 (pH)",
            "metric_key": "sim_soil_ph",
            "unit": "pH",
            "icon": "🧪",
            "sim_mode": "random_walk",
            "sim_value": 6.8,
            "sim_min": 4.5,
            "sim_max": 8.5,
            "sim_step": 0.1,
            "zone": "土壤模拟",
        },
        {
            "name": "模拟储水罐液位",
            "metric_key": "sim_tank_pct",
            "unit": "%",
            "icon": "🚰",
            "sim_mode": "manual",
            "sim_value": 80.0,
            "sim_min": 0.0,
            "sim_max": 100.0,
            "sim_step": 2.0,
            "zone": "灌溉模拟",
        },
        {
            "name": "模拟田间风速",
            "metric_key": "sim_wind_ms",
            "unit": "m/s",
            "icon": "🍃",
            "sim_mode": "sine",
            "sim_value": 2.5,
            "sim_min": 0.0,
            "sim_max": 15.0,
            "sim_step": 1.5,
            "zone": "气象模拟",
        },
    ]
    return {
        "ivs_sensors": sensors,
        "actuators": actuators,
        "virtual_templates": virtual_templates,
    }
