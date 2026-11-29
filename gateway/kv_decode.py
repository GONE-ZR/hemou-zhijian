"""KPC 报文解码原语（自 gateway/kv_codec.py 整段搬移）

搬移纪律（指令包 8.4）：函数/类体 token 级未改；import 按源文件原样复制；
源文件保留 `from <本模块> import ...` 再导出，老调用点零改动。
"""
from dataclasses import dataclass
from typing import Any, Callable, Dict, List

from kv_wsn.src import data_conversion as dc
from kv_wsn.src.link_base import DeviceType


def parse_ivs_address(addr_str: str) -> int:
    """
    将 IVS 属性栏地址（如 '2001', '2003', '0006', '01', '0x03'）解析为单字节整数 (0x00~0xFF)。
    """
    s = str(addr_str or "").strip()
    if s.lower().startswith("0x"):
        s = s[2:]
    if not s:
        raise ValueError("设备地址不能为空")
    val = int(s, 16)
    return val & 0xFF


def format_type_hex(type_int: int) -> str:
    return f"0x{int(type_int) & 0xFF:02X}"


def default_ivs_addr_str(type_int: int, addr_int: int) -> str:
    """根据设备类型生成与 IVS 画布一致的推荐显示地址（如继电器 2001、采集器 0006）"""
    prefix = (int(type_int) & 0xF0) >> 4
    if type_int == DeviceType.Relay.value:
        return f"20{addr_int:02X}"
    if type_int == DeviceType.DigitalTube.value:
        return f"10{addr_int:02X}"
    if prefix in (0x1, 0x2, 0x8, 0xA, 0xB):
        return f"{prefix}0{addr_int:02X}"
    return f"{addr_int:02X}"


@dataclass(frozen=True)
class SensorCodecSpec:
    type_int: int
    label: str
    category: str
    fields: List[Dict[str, str]]
    decoder: Callable[[bytes], Dict[str, Any]]


def _decode_air_th(data: bytes) -> Dict[str, Any]:
    t, h = dc.get_collector_air_th(data)
    return {"air_temp": round(float(t), 1), "air_hum": round(float(h), 1)}


def _decode_soil_th(data: bytes) -> Dict[str, Any]:
    t, h = dc.get_collector_soil_th(data)
    return {"soil_temp": round(float(t), 1), "soil_hum": round(float(h), 1)}


def _decode_std_th(data: bytes) -> Dict[str, Any]:
    t, h = dc.get_temperature_humidity(data)
    return {"temp": round(float(t), 1), "hum": round(float(h), 1)}


def _decode_digital_tube(data: bytes) -> Dict[str, Any]:
    return {
        "display": dc.get_digital_tube_num(data),
        "indicator": dc.get_digital_tube_status(data) == "开",
    }


def _decode_door_alarm(data: bytes) -> Dict[str, Any]:
    alarm, armed = dc.get_door_magnetic_alarm_status(data)
    return {"alarm": bool(alarm), "armed": bool(armed)}


def sanitize_digital_tube_text(value: Any) -> str:
    """将任意数字或字符串规整为 4 位十进制字符串 ('0000'~'9999')"""
    s = str(value if value is not None else "0").strip()
    try:
        num = abs(int(round(float(s)))) % 10000
        return f"{num:04d}"
    except ValueError:
        digits = "".join(ch for ch in s if ch.isdigit())
        return (digits[-4:] if digits else "0").zfill(4)
