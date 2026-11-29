# -*- coding: utf-8 -*-
"""告警聚合（2026-11-17）。

设计取舍：**不新增事件流水表**，而是把"当前系统里已经存在的异常"实时归纳成
告警条目。理由：

* 这套系统里真正的异常来源是有限的（环境越限、虫情分级、设备掉线、决策阻断、
  AI 待决、执行被联锁拦截），都已在各自模块里有权威判定；
* 再存一份流水会与源数据不一致（比如墒情回落了，告警还挂着）；
* 但"确认真实 / 标记误报 / 派单"这些处置动作需要落地，所以只持久化**处置结果**
  （alarm_ack 表），条目本身每次现算。

告警 id 由 (type + 业务键) 做稳定哈希 —— 同一条异常每次算出的 id 相同，
处置状态才能跨刷新、跨重启保持。
"""
import hashlib
import time

LEVEL_WEIGHT = {'critical': 3, 'warn': 2, 'info': 1}

TYPE_TEXT = {
    'env': '环境越限',
    'pest': '虫情分级',
    'camera': '视频设备',
    'mqtt': '通信链路',
    'relay': '执行设备',
    'decision': '决策阻断',
    'ai': 'AI 待决',
    'sense': '感知数据',
}


def _id(kind, key):
    raw = ('%s|%s' % (kind, key)).encode('utf-8')
    return hashlib.md5(raw).hexdigest()[:12]


def _item(kind, key, level, title, detail, source='', ts=None, extra=None):
    return {
        'id': _id(kind, key),
        'type': kind,
        'type_text': TYPE_TEXT.get(kind, kind),
        'level': level,
        'title': title,
        'detail': detail,
        'source': source,
        'ts': ts or time.strftime('%Y-%m-%d %H:%M:%S'),
        'extra': extra or {},
    }


def build(state, limit=80):
    """把当前系统里的异常归纳成告警列表（已在库里的处置状态会被合并进来）。"""
    items = []
    now_ts = time.strftime('%Y-%m-%d %H:%M:%S')

    # ---- 1. 环境六维越限（用后端语义化状态，前端不再自己判阈值）----
    try:
        metrics = state.env_metrics() or {}
    except Exception:
        metrics = {}
    for key, m in metrics.items():
        st = m.get('status')
        if st not in ('warn', 'bad'):
            continue
        v = m.get('value')
        opt = m.get('opt') or [m.get('min'), m.get('max')]
        level = 'critical' if st == 'bad' else 'warn'
        direction = ''
        try:
            if v is not None and opt and opt[0] is not None and float(v) < float(opt[0]):
                direction = '低于适宜下限'
            elif v is not None and opt and opt[1] is not None and float(v) > float(opt[1]):
                direction = '高于适宜上限'
        except (TypeError, ValueError):
            pass
        items.append(_item(
            'env', key, level,
            '%s %s' % (m.get('label') or key, direction or '偏离适宜区间'),
            '当前 %s%s，适宜区间 %s~%s%s' % (
                v, m.get('unit') or '', (opt or ['--'])[0], (opt or ['--', '--'])[1],
                m.get('unit') or ''),
            source='多源传感器', ts=now_ts,
            extra={'metric': key, 'value': v, 'unit': m.get('unit')}))

    # ---- 2. 虫情分级（面积占比口径）----
    dec = getattr(state, 'decision', None) or {}
    sev = dec.get('severity') or {}
    grade = sev.get('grade')
    if grade is not None:
        try:
            g = int(grade)
        except (TypeError, ValueError):
            g = 0
        if g >= 2:
            pest = getattr(state, 'pest', None) or {}
            items.append(_item(
                'pest', 'grade%d' % g, 'critical' if g >= 3 else 'warn',
                '虫情分级 %d 级 · %s' % (g, sev.get('label') or ''),
                '虫量 %s 头/图，病斑面积占比 %s%%，达到化学防治门槛' % (
                    pest.get('count'), sev.get('area_pct')),
                source='视觉识别', extra={'grade': g, 'area_pct': sev.get('area_pct')}))

    # ---- 3. 视频设备 ----
    try:
        cam = state.vision.stats()
    except Exception:
        cam = {}
    if cam:
        if cam.get('paused'):
            items.append(_item('camera', 'paused', 'warn', '摄像头已关闭',
                               cam.get('paused_reason') or 'USB 设备已释放，画面与识别均停止',
                               source='USB 摄像头'))
        elif not cam.get('online'):
            items.append(_item('camera', 'offline', 'critical', '摄像头离线',
                               '取流中断，视觉识别不可用', source='USB 摄像头'))
        if cam.get('model_error'):
            items.append(_item('camera', 'model', 'critical', '识别模型异常',
                               str(cam.get('model_error'))[:160], source='YOLO'))
        elif cam.get('enabled') is False:
            items.append(_item('camera', 'detect_off', 'info', '害虫检测已暂停',
                               '画面继续，但不识虫、不出框、不统计虫量',
                               source='视觉识别'))

    # ---- 4. 通信链路 ----
    bridge = getattr(state, 'bridge', None)
    if bridge is not None and not getattr(bridge, 'connected', True):
        items.append(_item('mqtt', 'down', 'critical', 'MQTT 连接断开',
                           '指令与遥测均无法收发，设备控制不可用', source='Broker'))

    # ---- 5. 执行设备（长时间运行 / 无回执）----
    for r in (getattr(state, 'relays', None) or []):
        if not r.get('plan'):
            continue
        if r.get('on'):
            left = None
            if r.get('since') and r.get('duration_s'):
                left = int(max(0, r['since'] + r['duration_s'] - time.time()))
            if left is None or left > 3600:
                items.append(_item(
                    'relay', 'long:%s' % r['id'], 'warn',
                    '%s 长时间运行' % (r.get('name') or '执行器'),
                    '已开启且无自动关闭倒计时（或剩余超过 1 小时），请确认是否需要人工关闭',
                    source=r.get('name') or '', extra={'relay_id': r['id']}))
        elif r.get('wired') and r.get('ack_ok') is False:
            items.append(_item(
                'relay', 'noack:%s' % r['id'], 'warn',
                '%s 指令无回执' % (r.get('name') or '执行器'),
                str(r.get('ack_msg') or '平台未确认执行结果')[:160],
                source=r.get('name') or '', extra={'relay_id': r['id']}))

    # ---- 6. 决策阻断 ----
    if dec.get('blocked'):
        items.append(_item('decision', 'blocked', 'warn', '方案被红线拦截',
                           str(dec.get('blocked'))[:200], source='决策引擎'))

    # ---- 7. AI 建议待决定 ----
    try:
        pend = (getattr(state, 'ai_pending', None) or {}).get('rx')
    except Exception:
        pend = None
    if pend:
        items.append(_item('ai', 'pending', 'info', '有一条 AI 建议待你决定',
                           '采纳后会立即下发到仿真平台；不采纳则只留档',
                           source=pend.get('source') or 'AI', ts=pend.get('ts')))

    # ---- 8. 感知数据过期 ----
    age = getattr(state, 'env_age_s', None)
    if callable(age):
        try:
            age = age()
        except Exception:
            age = None
    if isinstance(age, (int, float)) and age > 60:
        items.append(_item('sense', 'stale', 'warn' if age < 300 else 'critical',
                           '感知数据已 %d 秒未更新' % int(age),
                           '环境读数可能不是当前值，据此决策有风险', source='多源传感器'))

    # ---- 合并处置状态 ----
    acks = {}
    try:
        acks = state.store.alarm_ack_map()
    except Exception:
        acks = {}
    for it in items:
        a = acks.get(it['id'])
        if a:
            it['handled'] = a.get('action')      # ack / false / order
            it['handled_ts'] = a.get('ts')
            it['handled_note'] = a.get('note') or ''
            it['operator'] = a.get('operator') or ''
        else:
            it['handled'] = ''

    items.sort(key=lambda x: (LEVEL_WEIGHT.get(x['level'], 0),
                              not bool(x.get('handled'))), reverse=True)
    items = items[:limit]

    # ---- 首次出现的告警抓一张现场帧（内存缓存，上限 24 张，旧的先淘汰）----
    snaps = getattr(state, '_alarm_snaps', None)
    if snaps is None:
        snaps = state._alarm_snaps = {}
    for it in items:
        try:
            if it['id'] not in snaps:
                if len(snaps) >= 24:
                    snaps.pop(next(iter(snaps)))
                jpg = state.vision.snapshot_jpeg()
                if jpg:
                    snaps[it['id']] = jpg
            it['has_snap'] = it['id'] in snaps
        except Exception:
            it['has_snap'] = False

    summary = {
        'critical': sum(1 for x in items if x['level'] == 'critical' and not x.get('handled')),
        'warn': sum(1 for x in items if x['level'] == 'warn' and not x.get('handled')),
        'info': sum(1 for x in items if x['level'] == 'info' and not x.get('handled')),
        'handled': sum(1 for x in items if x.get('handled')),
        'total': len(items),
    }
    return items, summary
