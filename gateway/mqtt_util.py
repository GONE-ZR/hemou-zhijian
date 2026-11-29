"""MQTT 客户端与错误文案（自 gateway/edge_gateway.py 整段搬移）

搬移纪律（指令包 8.4）：函数/类体 token 级未改；import 按源文件原样复制；
源文件保留 `from <本模块> import ...` 再导出，老调用点零改动。
"""
from typing import Any, Callable, Optional

import paho.mqtt.client as mqtt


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


def mqtt_reason_text(code: Any) -> str:
    """把 paho 2.x 的 ReasonCode（或 1.x 的 int rc）转成人类可读文本。

    paho 2.x 的 reason_code 直接 str() 就是 'Not authorized' 这类说明；
    以前统一压成 rc=0/1，日志里只剩 'rc=1'，看不出是密码错、版本不对还是未授权。
    """
    if code is None:
        return "unknown"
    text = str(code).strip() or "unknown"
    value = getattr(code, "value", None)
    if isinstance(value, int):
        return f"{text} (code={value})"
    return text


def create_mqtt_client(
    client_id: str,
    username: str = "",
    password: str = "",
    on_connect: Optional[Callable] = None,
    on_message: Optional[Callable] = None,
    on_disconnect: Optional[Callable] = None,
) -> mqtt.Client:
    """兼容 paho-mqtt 2.x (CallbackAPIVersion.VERSION2) 与 1.x 的统一创建函数

    2.x 分支把原始 reason_code 原样透传给回调（它支持 == 0 比较，str() 可读），
    回调里请用 mqtt_reason_text() 格式化，不要再用 %d。
    """
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=mqtt.MQTTv311,
        )
        if on_connect:
            def _v2_connect(cl, ud, flags, reason_code, props=None):
                try:
                    setattr(cl, "_hemou_reason_text", mqtt_reason_text(reason_code))
                except Exception as exc:
                    _log_swallowed(None, 'gateway/mqtt_util.py:77', exc)
                on_connect(cl, ud, flags, reason_code)
            client.on_connect = _v2_connect
        if on_disconnect:
            def _v2_disconnect(cl, ud, disp_flags, reason_code, props=None):
                try:
                    setattr(cl, "_hemou_reason_text", mqtt_reason_text(reason_code))
                except Exception as exc:
                    _log_swallowed(None, 'gateway/mqtt_util.py:85', exc)
                on_disconnect(cl, ud, reason_code)
            client.on_disconnect = _v2_disconnect
    else:
        client = mqtt.Client(client_id=client_id, protocol=mqtt.MQTTv311)
        if on_connect:
            client.on_connect = on_connect
        if on_disconnect:
            client.on_disconnect = on_disconnect

    if on_message:
        client.on_message = on_message
    if username:
        client.username_pw_set(username, password)
    return client
