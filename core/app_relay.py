"""RelayMixin —— class App 的方法分片（整段搬移自 app.py，方法体逐字未改）。

搬移纪律（指令包 8.4）：
- 方法体 token 级未变，只有「所在类」从 App 变成 RelayMixin；
- 模块级 `from app import ...` 只取 app.py 中定义于 `class App:` 之前的名字，
  而 app.py 是在 `class App:` 之前才 import 本模块 —— 因此不会踩循环导入；
- 依赖的属性（self.store / self.cfg / self.lock ...）仍由 App.__init__ 建立，
  mixin 只负责方法，不负责初始化。
"""

import json
import threading
import time

from app import MU_TO_M2, _hm_short, clamp
from core import kpc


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


class RelayMixin:
    """RelayMixin 方法分片（对应 app.py::class App 的 11 个方法）。"""

    def on_device_ack(self, data, raw=''):
        """仿真平台 / 设备的执行回执。

        约定格式（平台或 MQTTX 发到 device/ack 即可）：
            {"relay": 1, "token": 1, "result": "ok", "msg": "土壤喷灌已开启"}
        """
        rid = data.get('relay', data.get('id'))
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            rid = None
        result = str(data.get('result') or data.get('status') or data.get('state') or '').lower()
        ok = result in ('ok', 'success', 'on', 'off', 'done', 'executed', '1', 'true')
        ts = time.strftime('%Y-%m-%d %H:%M:%S')
        msg = str(data.get('msg') or data.get('message') or raw[:120])
        with self.lock:
            for r in self.relays:
                if rid is None or r['id'] == rid:
                    r['ack_ok'] = ok
                    r['ack_ts'] = ts
                    r['ack_msg'] = msg[:140]
                    r['pending'] = False
                    # 失败回执必须回滚界面状态（之前只记 ack_ok，界面仍显示“运行中”）
                    if not ok and r['on']:
                        r['on'] = False
                        r['since'] = None
                        r['duration_s'] = None
                        _t = r.get('_timer')
                        if _t:
                            try:
                                _t.cancel()
                            except Exception as exc:
                                _log_swallowed(self, 'core/app_relay.py:81', exc)
                            r['_timer'] = None
        self.last_ack = {'relay': rid, 'ok': ok, 'msg': msg[:140], 'ts': ts}
        self.log('[平台回执] relay=%s ok=%s %s' % (rid, ok, msg[:120]))


    # ---------------- 执行层：继电器 ----------------
    def relay_of_plan(self, plan):
        for r in self.relays:
            if r.get('plan') == plan and r.get('wired'):
                return r
        return None


    def set_relay(self, relay_id, on, duration_s=None, reason='', source='manual'):
        relay = None
        for r in self.relays:
            if r.get('id') == relay_id:
                relay = r
                break
        if relay is None:
            return False, '未知继电器 %s' % relay_id, None
        wired = bool(relay.get('wired'))
        # 时长可能是从 JSON / 大模型里来的字符串（"900"/"15分钟"），先归一，避免 int() 抛 500
        if duration_s not in (None, ''):
            try:
                duration_s = float(duration_s)
            except (TypeError, ValueError):
                duration_s = None
        else:
            duration_s = None

        if on and wired:
            with self.lock:
                env = dict(self.env)
            block = kpc.interlock_block(relay.get('_cfg') or relay, env, self.platform_cfg)
            if block:
                self.log('[联锁] ' + block)
                self.bus.publish('interlock', {'msg': block, 'relay': relay.get('id')})
                return False, block, None
            if relay.get('on'):
                left = int(max(0, (relay.get('since') or 0) + (relay.get('duration_s') or 0)
                               - time.time())) if relay.get('duration_s') else None
                return False, ('%s 已在运行%s，请先关闭或等它自动关闭后再下发'
                               % (relay['name'],
                                  '（剩余 %d 秒）' % left if left else '')), None
            if not duration_s:
                duration_s = relay.get('auto_off_s') or None
            # 单次灌溉上限：处方按水量平衡算出 219 分钟，一次性开阀 3.6 小时没人盯着，
            # 必须拆批（配置 safety.irrigation_max_batch_s，默认 15 分钟一次）。
            max_batch = float(self.safety.get('irrigation_max_batch_s') or 900)
            if relay.get('plan') == 'water' and duration_s and duration_s > max_batch:
                want = duration_s
                duration_s = max_batch
                plan_note = ('；单次上限 %d 分钟，原定 %.0f 分钟需分 %d 次完成，'
                             '每次执行前请复查墒情'
                             % (int(max_batch // 60), want / 60.0,
                                int(-(-want // max_batch))))
            else:
                plan_note = ''
        elif not wired:
            # 2026-11-17：未接线通道没有"定时关闭"，但计划时长要留在指令里 ——
            # 界面与留痕要能看到"本来打算开多久"，接线后同一份时长可直接生效。
            plan_note = '；未接线：仅记录计划时长 %s' % (
                _hm_short(duration_s) if duration_s else '未填')

        payload = kpc.relay_payload(relay.get('_cfg') or relay, on, duration_s, reason,
                                    extra={'source': source, 'origin': 'hemou-backend',
                                           'wired': wired})
        ok, info = self.bridge.publish(self.cfg['mqtt']['topics']['cmd'], payload, qos=1)
        self.store.add_mqtt({'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                             'topic': self.cfg['mqtt']['topics']['cmd'], 'direction': 'out',
                             'qos': 1, 'retain': 0,
                             'payload': json.dumps(payload, ensure_ascii=False), 'parsed': True})

        if ok and wired:
            relay['pending'] = True
            relay['cmd_ts'] = time.time()
            self.relay_events += 1
            if on:
                relay['on'] = True
                relay['since'] = time.time()
                relay['duration_s'] = duration_s
                relay['_acc_ts'] = relay['since']      # 用水实时结算的起点
                relay['_session_mm'] = 0.0
                self._schedule_off(relay, duration_s)
                if plan_note:
                    info += plan_note
            else:
                self._on_relay_off(relay)
            relay['last_msg'] = info
        elif ok:
            # 未接线：指令确实发出去了（平台/MQTTX 能收到），但如实标成"仅记录"
            relay['last_msg'] = info
            relay['record_ts'] = time.strftime('%Y-%m-%d %H:%M:%S')
            relay['record_count'] = int(relay.get('record_count') or 0) + 1
            info = '%s（%s 在实验台未接线：本条为记录型指令，实际执行需人工）' % (info, relay['name'])
        self.publish_device_state(trigger='relay:%s:%s' % (relay_id, 'on' if on else 'off'))
        return ok, info, payload


    def device_state_payload(self, trigger=''):
        now = time.time()
        devices = []
        for r in self.relays:
            remaining = (max(0, int(r['duration_s'] - (now - r['since'])))
                         if r['on'] and r.get('since') and r.get('duration_s') else None)
            devices.append({
                'relay': r['id'], 'name': r['name'], 'device': r['device'],
                'wired': bool(r.get('wired')), 'on': bool(r.get('on')),
                'token': r.get('token') if r.get('on') else 0,
                'remaining_s': remaining,
                'ack': r.get('ack_ok'), 'ack_ts': r.get('ack_ts'),
            })
        return {
            'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
            'msg_id': 'state-%d' % int(now * 1000),
            'origin': 'hemou-backend',
            'trigger': trigger,
            'camera': {'online': self.vision.online, 'paused': self.vision.paused,
                       'detection': self.vision.detect_enabled},
            'devices': devices,
        }


    def publish_device_state(self, trigger=''):
        """把装置状态广播给仿真平台/MQTTX（订阅 device/state 即可看到后台在控什么）。"""
        topic = (self.cfg['mqtt'].get('topics') or {}).get('state')
        if not topic:
            return False, '未配置 device/state 主题'
        payload = self.device_state_payload(trigger)
        ok, info = self.bridge.publish(topic, payload, qos=0, retain=True)
        if ok:
            self.store.add_mqtt({'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'topic': topic,
                                 'direction': 'out', 'qos': 0, 'retain': 1,
                                 'payload': json.dumps(payload, ensure_ascii=False),
                                 'parsed': True})
        return ok, info


    def _ack_watch(self):
        """回执超时看门狗：5 秒没回执就回滚，避免界面“点了就算成功”。"""
        while True:
            time.sleep(1.0)
            try:
                changed = False
                now = time.time()
                with self.lock:
                    for r in self.relays:
                        if not r.get('pending'):
                            continue
                        if now - (r.get('cmd_ts') or 0) < 5.0:
                            continue
                        r['pending'] = False
                        r['ack_ok'] = False
                        r['ack_ts'] = time.strftime('%Y-%m-%d %H:%M:%S')
                        r['ack_msg'] = '未收到回执（超时 5 秒）'
                        r['last_msg'] = '未收到回执：网关/画布无响应'
                        if r['on']:
                            r['on'] = False
                            r['since'] = None
                            r['duration_s'] = None
                        _t = r.get('_timer')
                        if _t:
                            try:
                                _t.cancel()
                            except Exception as exc:
                                _log_swallowed(self, 'core/app_relay.py:248', exc)
                            r['_timer'] = None
                        changed = True
                if changed:
                    self.push_state()
            except Exception as exc:
                _log_swallowed(self, 'core/app_relay.py:254', exc)


    def _schedule_off(self, relay, duration_s):
        if not duration_s:
            return
        if relay.get('_timer'):
            try:
                relay['_timer'].cancel()
            except Exception as exc:
                _log_swallowed(self, 'core/app_relay.py:264', exc)
        t = threading.Timer(float(duration_s), lambda: self.set_relay(
            relay['id'], False, reason='定时关闭（%ss 到时）' % duration_s, source='timer'))
        t.daemon = True
        relay['_timer'] = t
        t.start()


    def _settle_relay_water(self, relay, now=None):
        """把上次结算到现在的用水记进累计水量与墒情（运行中可反复调用）。

        原实现只在关阀时用 since 一次性结算：阀开着两小时「累计用水」仍是 0，
        中途重复下发改写 since 还会把前一段用水漏掉。
        """
        if not (relay.get('on') and relay.get('wired')):
            return 0.0
        flow = float(relay.get('flow_mm_per_h') or 0)
        if flow <= 0:
            return 0.0
        now = now or time.time()
        last = relay.get('_acc_ts') or relay.get('since') or now
        dt = max(0.0, now - float(last))
        if dt <= 0:
            return 0.0
        mm = flow * dt / 3600.0
        area = float(self.plot.get('area_mu', 1.0)) or 1.0
        cap = max(1.0, float(self.agr_cfg.get('field_capacity_mm', 40)))
        self.water_m3 += mm / 1000.0 * MU_TO_M2 * area
        self.soil_est = clamp(self.soil_est + mm / cap * 100.0, 3.0, 100.0)
        relay['_acc_ts'] = now
        relay['_session_mm'] = float(relay.get('_session_mm') or 0.0) + mm
        return mm


    def _accrue_water(self):
        """tick 里每 2 秒结算一次：累计用水与墒情随阀门运行实时变化。"""
        with self.lock:
            for r in self.relays:
                self._settle_relay_water(r)


    def _on_relay_off(self, relay):
        """关阀时结算剩余部分，并把本轮总水量写进日志。"""
        with self.lock:
            mm = self._settle_relay_water(relay)
            session_mm = float(relay.get('_session_mm') or 0.0)
            if session_mm > 0:
                self.env['soil_moisture'] = round(self.soil_est, 1)
                self.env['soil_source'] = 'estimated'
            relay['_session_mm'] = 0.0
            relay['_acc_ts'] = None
        if session_mm > 0:
            self.log('喷灌关闭：本轮 %.1f mm（末段 %.1f mm），累计用水 %.2f m³，墒情估算 %.0f%%'
                     % (session_mm, mm, self.water_m3, self.soil_est))
        relay['on'] = False
        relay['since'] = None
        relay['duration_s'] = None
        if relay.get('_timer'):
            try:
                relay['_timer'].cancel()
            except Exception as exc:
                _log_swallowed(self, 'core/app_relay.py:325', exc)
            relay['_timer'] = None
        self.recompute()
        self.push_state()


    def execute_plan(self, plan, duration_s=None, source='manual'):
        """把方案落到真实接线：有继电器走继电器，没接线如实回报。

        红线在这里再兜一次（不管调用方是大模型处方、人工确认还是旧接口）：
        感知过期/异常、分级过低禁化学防治、雨窗禁喷药、用药次数与间隔。
        """
        if plan not in ('lamp', 'spray', 'water'):
            return False, '未知方案: %s' % plan, None
        ok_sense, sense_why = self.sense_ok()
        if not ok_sense:
            return False, sense_why, None
        dec = self.decision or {}
        if dec.get('blocked') and plan == dec.get('best'):
            return False, dec['blocked'], None
        if plan == 'spray':
            grade = (dec.get('severity') or {}).get('grade')
            spray_min = int((self.params.get('severity') or {}).get('spray_min_grade', 2))
            if grade is not None and int(grade) < spray_min:
                return False, ('当前 %s，低于化学防治门槛 %d 级，红线禁止喷药'
                               % ((dec.get('severity') or {}).get('label') or ('%s 级' % grade),
                                  spray_min)), None
            rain = float(dec.get('rain_next_h') or 0)
            rain_limit = float(self.safety.get('rain_block_spray_next_h', 6))
            if rain >= rain_limit:
                return False, ('预报未来降雨 %.1f mm（阈值 %g mm），药液会被冲刷，红线禁止喷药'
                               % (rain, rain_limit)), None
            cnt = self.spray_count_period()
            if cnt >= self.safety['spray_max_per_cycle']:
                return False, '本周期用药已达上限 %d 次，禁止继续喷药' % self.safety['spray_max_per_cycle'], None
            last = self.store.last_spray_ts()
            if last:
                import datetime
                try:
                    dt = (datetime.datetime.now() -
                          datetime.datetime.strptime(last, '%Y-%m-%d %H:%M:%S')).total_seconds() / 3600
                    if dt < self.safety['spray_min_interval_h']:
                        return False, ('距上次喷药仅 %.1f 小时，未满安全间隔 %d 小时'
                                       % (dt, self.safety['spray_min_interval_h'])), None
                except Exception as exc:
                    _log_swallowed(self, 'core/app_relay.py:370', exc)

        relay = self.relay_of_plan(plan)
        if relay is not None:
            ok, info, payload = self.set_relay(relay['id'], True, duration_s,
                                              reason=dec.get('reason', ''), source=source)
            if not ok:
                return False, info, payload
        else:
            # 平台没有对应执行器：仍然发一条"记录型"指令，便于留痕与后续扩展
            payload = {
                'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                'msg_id': 'cmd-%d' % int(time.time() * 1000),
                'cmd': self.params['plans'][plan]['action'],
                'plan': plan,
                'plan_name': self.params['plans'][plan]['name'],
                'wired': False,
                'origin': 'hemou-backend',
                'operator': 'hemou-backend',
                'confirmed_by': 'manual',
                'reason': dec.get('reason', ''),
            }
            ok, info = self.bridge.publish(self.cfg['mqtt']['topics']['cmd'], payload, qos=1)
            self.store.add_mqtt({'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                                 'topic': self.cfg['mqtt']['topics']['cmd'], 'direction': 'out',
                                 'qos': 1, 'retain': 0,
                                 'payload': json.dumps(payload, ensure_ascii=False), 'parsed': True})
            if ok:
                info = info + '（该方案在实验台无对应执行器，已记录为人工执行）'
            self.publish_device_state(trigger='plan:%s' % plan)

        if self.last_decision_id is None and dec and ok:
            self.last_decision_id = self.store.add_decision({
                'ts': dec.get('ts'), 'best': dec.get('best'), 'confidence': dec.get('confidence'),
                'net': dec.get('best_net'), 'reason': dec.get('reason'),
                'plans': dec.get('plans', []), 'inputs': {},
            })
        # 只有指令真的发出去（ok=True）才算"已确认"：
        # 否则 MQTT 断线时会出现幽灵记录，白白吃掉用药次数上限与 48h 安全间隔额度
        if ok and self.last_decision_id:
            self.store.mark_decision(self.last_decision_id,
                                     self.params['plans'][plan]['action'], info)
        if plan == 'spray' and ok:
            self.refresh_baseline(self.decision)
        self.push_state()
        return ok, info, payload
