"""L1 边缘联锁判定（自 gateway/edge_gateway.py 整段搬移）

搬移纪律（指令包 8.4）：函数/类体 token 级未改；import 按源文件原样复制；
源文件保留 `from <本模块> import ...` 再导出，老调用点零改动。
"""
from typing import Any, Dict, List, Optional, Tuple


def _is_relay_channel_on(actuator_states: Optional[Dict[str, Any]], aid: str, ch: int) -> bool:
    if not isinstance(actuator_states, dict):
        return False
    entry = actuator_states.get(aid)
    if not isinstance(entry, dict):
        return False
    chs = entry.get("channels")
    if isinstance(chs, list) and 1 <= ch <= len(chs):
        return bool(chs[ch - 1])
    return False


def evaluate_interlocks(
    interlocks: List[Dict[str, Any]],
    metrics: Dict[str, Any],
    actuator_id: str,
    channel: int,
    action: str,
    actuator_states: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    评估 L1 边缘安全联锁规则（含传感越限保护与叶面施药防冲刷状态互斥保护）。
    返回 (blocked, reason, matched_rule)。
    """
    act_upper = str(action or "").strip().upper()
    ch_int = int(channel or 0)

    # 1. 状态互斥保护：已按用户要求移除（2026-11-21）——原 CH1↔CH2 互斥会静默拦截
    #    操作员的开启动作，演示/实战场景下以操作员意图为准；墒情联锁（下方规则表）仍生效。

    if not isinstance(metrics, dict):
        return False, "", None

    for rule in interlocks or []:
        if not rule.get("enabled", True):
            continue
        if rule.get("actuator_id") != actuator_id:
            continue
        rule_ch = int(rule.get("channel") or 0)
        if rule_ch != 0 and rule_ch != ch_int:
            continue
        if str(rule.get("blocked_action") or "ON").upper() != act_upper:
            continue

        metric_key = rule.get("metric_key", "")
        val = metrics.get(metric_key)
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            continue

        thresh = float(rule.get("threshold", 0.0))
        op = rule.get("operator", ">")
        triggered = (
            (op == ">" and val > thresh)
            or (op == ">=" and val >= thresh)
            or (op == "<" and val < thresh)
            or (op == "<=" and val <= thresh)
            or (op == "==" and val == thresh)
        )
        if triggered:
            reason = rule.get("message") or f"{metric_key}={val} {op} {thresh}，触发 L1 安全联锁拦截"
            return True, f"{reason} (当前 {metric_key}={val})", rule

    return False, "", None
