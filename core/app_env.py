"""EnvMixin —— class App 的方法分片（整段搬移自 app.py，方法体逐字未改）。

搬移纪律（指令包 8.4）：
- 方法体 token 级未变，只有「所在类」从 App 变成 EnvMixin；
- 模块级 `from app import ...` 只取 app.py 中定义于 `class App:` 之前的名字，
  而 app.py 是在 `class App:` 之前才 import 本模块 —— 因此不会踩循环导入；
- 依赖的属性（self.store / self.cfg / self.lock ...）仍由 App.__init__ 建立，
  mixin 只负责方法，不负责初始化。
"""

import datetime
import json
import statistics
import time

from app import clamp
from core import agronomy, kpc, quality
from core import decision as decision_mod
from core import triage as triage_mod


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


class EnvMixin:
    """EnvMixin 方法分片（对应 app.py::class App 的 11 个方法）。"""

    # ---------------- 感知新鲜度 ----------------
    def env_age_s(self):
        """最近一帧环境数据的年龄（秒）；解析不出来返回 None（按未知处理）。"""
        ts = (self.env or {}).get('ts')
        if not ts:
            return None
        try:
            return max(0, int((datetime.datetime.now()
                               - datetime.datetime.strptime(str(ts), '%Y-%m-%d %H:%M:%S')
                               ).total_seconds()))
        except (TypeError, ValueError):
            return None


    def sense_ok(self):
        """感知是否可用于下发：数据有效 + 未过期。返回 (ok, 原因)。

        没有这道门时，网关断线后 merge_prev 会一直沿用旧值、valid 仍是 True，
        界面显示“数据 10 分钟前”却照样能下发 —— 这是最危险的一种“看起来正常”。
        """
        env = self.env or {}
        if self.safety.get('block_on_invalid_data') and not env.get('valid', True):
            return False, '感知数据异常：%s' % (env.get('reason') or '未知原因')
        limit = float(self.safety.get('data_stale_block_s') or 120)
        age = self.env_age_s()
        if age is not None and age > limit:
            return False, ('感知数据已过期 %d 秒（阈值 %.0f 秒），禁止下发，'
                           '请检查网关 / 串口 / 翻译桥链路' % (age, limit))
        return True, ''


    # ---------------- 作物 / 生育期 ----------------
    def stage_ctx(self):
        crops = self.plot.get('crops') or {}
        crop = self.plot.get('crop', '玉米')
        ccfg = crops.get(crop) or {}
        stage = self.plot.get('growth_stage')
        table = ccfg.get('soil_moisture') or {}
        return {
            'crop': crop,
            'stage': stage,
            'ranges': table.get(stage) or [60, 80],
            'fert_stages': ccfg.get('fertilizer_stages') or [],
            'pest_threshold': float(ccfg.get('pest_threshold', self.params['pest_threshold'])),
        }


    # ---------------- MQTT ----------------
    def on_mqtt_status(self, ok, text):
        self.mqtt_status.update({'connected': ok, 'text': text})
        self.log('[MQTT] ' + text)
        self.push_state()


    def on_mqtt(self, topic, payload, qos, retain, parsed):
        topics = self.cfg['mqtt']['topics']
        # ---- 边缘网关报文（2026-11-17）：只更新内存状态，不入库不计数 ----
        if topic.startswith('hemou/field01/gateway/status'):
            if isinstance(parsed, dict):
                self.edge = parsed
                self.push_state()
            return
        if topic.startswith('hemou/field01/relay/status'):
            if isinstance(parsed, dict):
                alias = str(parsed.get('relay') or '')
                self.channel_states[alias] = {
                    'channels': parsed.get('channels'),
                    'result': parsed.get('result') or '',
                    'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                }
                self.push_state()
            return
        # 自己发出去的报文会被自己的订阅收回来（回环）。带 origin 标记的直接丢弃，
        # 否则视觉虫量会被当成"平台上报"再吃一遍，报文列表也会一半都是自己发的。
        if isinstance(parsed, dict) and parsed.get('origin') == 'hemou-backend':
            self.mqtt_status.update({'msgs': self.bridge.msg_count,
                                     'last_ts': time.strftime('%H:%M:%S')})
            return
        self.store.add_mqtt({'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'topic': topic,
                             'direction': 'in', 'qos': qos, 'retain': retain,
                             'payload': payload[:4000], 'parsed': bool(parsed)})
        self.mqtt_status.update({'msgs': self.bridge.msg_count, 'last_ts': time.strftime('%H:%M:%S')})

        if topic.startswith(topics['env']):
            data = parsed if isinstance(parsed, dict) else {}
            flat = self.decode_env(data)
            flat.setdefault('ts', time.strftime('%Y-%m-%d %H:%M:%S'))
            self.ingest_env(flat)
        elif topic.startswith(topics['pest']):
            data = parsed if isinstance(parsed, dict) else {}
            flat = quality.normalize(data)
            self.ingest_pest({
                'ts': flat.get('ts') or time.strftime('%Y-%m-%d %H:%M:%S'),
                'count': flat.get('count') if flat.get('count') is not None else 0,
                'count_low': flat.get('count_low'),
                'count_high': flat.get('count_high'),
                'area_pct': flat.get('area_pct'),
                'classes': (data.get('classes') if isinstance(data.get('classes'), dict) else {}),
                'source': 'mqtt',
            })
        elif topics.get('ack') and topic.startswith(topics['ack']):
            self.on_device_ack(parsed if isinstance(parsed, dict) else {}, payload)
        elif topic.startswith(topics['notify']):
            data = parsed if isinstance(parsed, dict) else {}
            self.last_notify = {
                'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                'topic': topic,
                'kind': str(data.get('kind') or data.get('type') or 'notify'),
                'msg': str(data.get('msg') or data.get('suggest') or payload[:200])[:200],
            }
            self.bus.publish('notify', {'topic': topic, 'payload': payload[:200]})
        elif topic.startswith(topics['cmd']):
            self.log('[回执] %s %s' % (topic, payload[:160]))

        self.push_state()


    def decode_env(self, payload):
        """把网关报文转成标准字段：优先认 KPC 采集器原始帧，其次按别名归一化。"""
        flat = quality.normalize(payload)
        if kpc.looks_like_collector(payload):
            decoded = kpc.decode_collector(payload)
            for k, v in decoded.items():
                flat.setdefault(k, v)
            if decoded:
                flat['protocol'] = 'kpc'
        return flat


    # ---------------- 数据入库 ----------------
    def ingest_env(self, rec, reuse_prev=True):
        prev = self.env if reuse_prev else None
        cleaned, valid, reason = quality.validate(rec, prev if prev and prev.get('ts') else None,
                                                  prev.get('ts') if prev else None)
        # 连续两帧报同一个值 → 认定是手动改值，绕过一次跳变闸门（量程外的仍拦）
        settled = self.jump_gate.apply(cleaned, rec, prev)
        # 单字段越界/跳变只丢它自己（沿用上次值），不牵连整条记录的"可下发"资格。
        # 只有关键字段（温度/湿度）拿不到值时才判数据异常。
        merged, carried, missing = quality.merge_prev(cleaned, prev)
        key_ok = all(merged.get(k) is not None for k in quality.KEY_FIELDS)
        reasons = [r for r in (reason,) if r]
        if settled:
            reasons.append('连续同值，按真实改值放行: ' + ','.join(settled))
        if carried:
            reasons.append('沿用上次值: ' + ','.join(carried))
        if missing:
            reasons.append('本帧缺测: ' + ','.join(missing))
        record = dict(merged)
        record.update({
            'ts': rec.get('ts') or time.strftime('%Y-%m-%d %H:%M:%S'),
            'valid': bool(key_ok), 'reason': '；'.join(reasons),
            'source': rec.get('source', 'mqtt'),
            'protocol': rec.get('protocol'),
            'carried': carried, 'missing': missing,
        })

        # 墒情：这一帧带了实测就用实测；只是"沿用上帧实测"时保持实测口径；
        # 两边都没有才退回水量平衡软测量。
        measured = cleaned.get('soil_moisture')
        carried_soil = measured is None and merged.get('soil_moisture') is not None
        now = time.time()
        with self.lock:
            if measured is not None:
                self.soil_est = float(measured)
            elif not carried_soil:
                self._soil_tick(now - self._soil_ts, record)
            self._soil_ts = now
            record['soil_moisture'] = round(self.soil_est, 1)
            record['soil_source'] = ('measured' if (measured is not None or carried_soil)
                                     else 'estimated')
            record['soil_measured'] = measured if measured is not None else (
                merged.get('soil_moisture') if carried_soil else None)
            # 天气模块有新鲜数据时，用「未来 24h 预计雨量」覆盖决策用的 rain_forecast。
            # 演示器每 2 秒会塞一个随机雨量，不能让假预报影响雨前禁喷判断。
            weather_rain = self.weather.rain_for_env()
            if weather_rain is not None:
                record['rain_forecast'] = weather_rain
                record['rain_forecast_source'] = 'weather'
            # 2026-11-23：手动覆盖最后落地（在画布值之后应用，保证网页/决策都用覆盖值）
            if self.env_override:
                record.update(self.env_override)
                record['env_override'] = dict(self.env_override)
            self.env = record

        self.store.add_sensor(record)
        # 2026-11-17：真实链路（IVS/网关）一旦来数据，演示数据自动退场，
        # 避免两路数据互相覆盖（以前会一直并存，看起来像"数据在跳"）
        try:
            src = str(record.get('source') or '')
            if self.sim.running and src and 'sim' not in src:
                self.sim.stop()
                self.log('[感知] 收到真实链路数据（%s），演示数据已自动停止' % src)
        except Exception as exc:
            _log_swallowed(self, 'core/app_env.py:245', exc)
        self.recompute()
        self.push_state()


    def _soil_tick(self, dt_s, env=None):
        """水量平衡推墒情：墒情 += (降雨 − 蒸散 − 渗漏)，单位换算成 %。"""
        cfg = self.agr_cfg
        if dt_s <= 0 or dt_s > 3600:
            return
        env = env or self.env
        et = agronomy.et_mm_per_day(env, cfg)
        leak = float(cfg.get('leakage_mm_per_day', 1.0))
        cap = max(1.0, float(cfg.get('field_capacity_mm', 40)))
        rain = float(env.get('rain') or 0.0)
        d_mm = rain * dt_s / 3600.0 - (et + leak) * dt_s / 86400.0
        self.soil_est = clamp(self.soil_est + d_mm / cap * 100.0, 3.0, 100.0)


    def ingest_pest(self, rec):
        count = float(rec.get('count') or 0.0)
        spread = float(self.params.get('interval_spread', 0.25))
        low = rec.get('count_low')
        high = rec.get('count_high')
        area = rec.get('area_pct')

        # 2026-11-19 虫口去抖：视觉每帧检出数会差 1~2 头，单帧值直接进决策时
        # 各方案净收益在 0 元/亩附近反复翻号，推荐方案每 2 秒变一次
        # （实测 8 帧翻了 4 次）。用最近 5 帧中位数做决策与展示，原始值留在 count_raw。
        raw_count = round(count, 2)
        with self.lock:
            self._count_hist.append(raw_count)
            hist = list(self._count_hist)
        smoothed = round(float(statistics.median(hist)), 2) if hist else raw_count
        ratio = (smoothed / raw_count) if raw_count > 0 else 1.0
        low_v = float(low) if low is not None else count * (1 - spread)
        high_v = float(high) if high is not None else count * (1 + spread)

        record = {
            'ts': rec.get('ts') or time.strftime('%Y-%m-%d %H:%M:%S'),
            'count': smoothed,
            'count_raw': raw_count,
            'count_low': round(low_v * ratio, 2),
            'count_high': round(high_v * ratio, 2),
            'area_pct': None if area is None else round(float(area), 2),
            'classes': rec.get('classes') or {},
            'classes_area': rec.get('classes_area') or {},
            'source': rec.get('source', 'mqtt'),
        }
        with self.lock:
            self.pest = record
        self.store.add_pest(record)
        self.recompute()
        self.push_state()


    def on_vision_count(self, det):
        """YOLO 推理回调：更新虫量/面积占比（本地视觉优先），并按间隔上报到 MQTT。"""
        total = float(det.get('total') or 0)
        # 演示剧本生效期间，视觉结果只进摄像头卡片，不覆盖剧本设定（否则讲解时数字会乱跳）
        if time.time() < self.vision_hold_until:
            total = float(det.get('total') or 0)
            if not self._vision_hold_logged:
                self._vision_hold_logged = True
                self.log('演示剧本生效中：视觉结果暂不覆盖剧本数据（%d 秒）'
                         % int(self.vision_hold_until - time.time()))
            return
        self.autosave_sample(det)
        area = det.get('area_pct')
        self.ingest_pest({
            'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
            'count': total,
            'count_low': det.get('count_low'),
            'count_high': det.get('count_high'),
            'area_pct': area,
            'classes': det.get('per_class') or {},
            'classes_area': det.get('per_class_area') or {},
            'source': 'vision',
        })
        now = time.time()
        interval = float(self.cfg['vision'].get('publish_interval_s', 5))
        if now - self._last_pest_publish >= interval:
            self._last_pest_publish = now
            payload = {
                'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                'dev_id': 'cam-pc-01',
                'count': round(total, 2),
                'count_low': det.get('count_low'),
                'count_high': det.get('count_high'),
                'area_pct': area,
                'classes': det.get('per_class') or {},
                'conf': det.get('conf'),
                'source': 'yolov8',
                'origin': 'hemou-backend',   # 自己发的报文会被自己的订阅收回，靠它去重
            }
            ok, info = self.bridge.publish(self.cfg['mqtt']['topics']['pest'], payload, qos=0, retain=True)
            if ok:
                self.store.add_mqtt({'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                                     'topic': self.cfg['mqtt']['topics']['pest'], 'direction': 'out',
                                     'qos': 0, 'retain': 1,
                                     'payload': json.dumps(payload, ensure_ascii=False),
                                     'parsed': True})


    # ---------------- 决策 ----------------
    def recompute(self):
        with self.lock:
            env = dict(self.env)
            pest = dict(self.pest)
        env.setdefault('rain_forecast', 0.0)
        # 数据过期 / 异常时按“不可下发”送进决策，让 blocked 与界面提示如实反映
        ok_sense, sense_why = self.sense_ok()
        if not ok_sense:
            env['valid'] = False
            env['reason'] = ('%s；%s' % (env.get('reason'), sense_why)
                             if env.get('reason') else sense_why)
        ctx = self.stage_ctx()
        dec = decision_mod.evaluate(env, pest, self.params, self.safety,
                                    self.plot.get('area_mu', 1.0),
                                    threshold=ctx['pest_threshold'],
                                    prev_best=self.last_best_key,
                                    switch_margin=2.0)
        self.last_best_key = dec.get('best')
        dec['ts'] = time.strftime('%Y-%m-%d %H:%M:%S')
        dec['crop'] = ctx['crop']
        dec['stage'] = ctx['stage']
        with self.lock:
            self.decision = dec
            # 视觉分流定级：病害/虫害两通道各自分级 + 综合分级（决策本身的 severity 不变）
            self.triage = triage_mod.triage(
                pest.get('classes') or {}, pest.get('classes_area') or {},
                pest.get('count') or 0.0, ctx['pest_threshold'],
                self.params, self.triage_cfg)
        self.refresh_baseline(dec)

        # 决策留痕：最优方案变化 或 距上次记录超过 3 分钟（变化加 90 秒冷却，避免视觉抖动刷屏）
        last = self.last_logged.get('ts', 0)
        changed = self.last_logged.get('best') != dec['best'] and time.time() - last > 90
        if changed or time.time() - last > 180:
            self.last_logged = {'best': dec['best'], 'ts': time.time()}
            self.last_decision_id = self.store.add_decision({
                'ts': dec['ts'], 'best': dec['best'], 'confidence': dec['confidence'],
                'net': dec['best_net'], 'reason': dec['reason'], 'plans': dec['plans'],
                'inputs': {'env': env, 'pest': pest,
                           'severity': dec.get('severity'), 'pdi': dec.get('pdi')},
            })

        self.refresh_advice(env, ctx)
