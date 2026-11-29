"""StateMixin —— class App 的方法分片（整段搬移自 app.py，方法体逐字未改）。

搬移纪律（指令包 8.4）：
- 方法体 token 级未变，只有「所在类」从 App 变成 StateMixin；
- 模块级 `from app import ...` 只取 app.py 中定义于 `class App:` 之前的名字，
  而 app.py 是在 `class App:` 之前才 import 本模块 —— 因此不会踩循环导入；
- 依赖的属性（self.store / self.cfg / self.lock ...）仍由 App.__init__ 建立，
  mixin 只负责方法，不负责初始化。
"""

import threading
import time

from app import _disk_meta, _file_meta
from core import ivms as ivms_mod
from core import ivs_sync
from core import market as market_mod


class StateMixin:
    """StateMixin 方法分片（对应 app.py::class App 的 7 个方法）。"""

    def build_state(self, scope='summary'):
        with self.lock:
            env, pest, dec, advice = dict(self.env), dict(self.pest), self.decision, list(self.advice)
        base = self.bus.get().get('baseline', {})
        cam = self.vision.stats()
        # 2026-11-17：summary 只留检测结论（计数/面积/耗时）；boxes/segments 走
        # /api/detection/latest —— 单个 detection 就有 8KB 且每帧在变
        if scope != 'full':
            det = dict(cam.get('detection') or {})
            for k in ('boxes', 'segments', 'class_names', 'per_class_area', 'masks'):
                det.pop(k, None)
            cam = dict(cam, detection=det)
        spray_count = self.spray_count_period()
        last_spray = self.store.last_spray_ts()
        safety_state = {
            'spray_count': spray_count,
            'spray_max': self.safety['spray_max_per_cycle'],
            'last_spray': last_spray,
            'min_interval_h': self.safety['spray_min_interval_h'],
        }
        ctx = self.stage_ctx()
        relays = []
        for r in self.relays:
            relays.append({
                'id': r['id'], 'name': r['name'], 'device': r['device'], 'plan': r['plan'],
                'wired': r['wired'], 'token': r['token'],
                'on': r['on'], 'since': r['since'], 'duration_s': r['duration_s'],
                'flow_mm_per_h': r['flow_mm_per_h'],
                'remaining_s': (max(0, int(r['duration_s'] - (time.time() - r['since'])))
                                if r['on'] and r['since'] and r['duration_s'] else None),
                'last_msg': r['last_msg'],
                'ack_ok': r.get('ack_ok'), 'ack_ts': r.get('ack_ts'), 'ack_msg': r.get('ack_msg'),
                'pending': bool(r.get('pending')),
                'record_ts': r.get('record_ts'), 'record_count': r.get('record_count', 0),
            })
        env_age = self.env_age_s()
        ok_sense, sense_why = self.sense_ok()
        # 平台设备清单：直接从 KPC 当前实验台的 .ivms 解析
        # （画布改了器件 → 清单自动跟着变，不再抄 config.json 里那份死数据）
        plat_ivms = ivms_mod.devices_for(self.platform_cfg)
        state = {
            'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
            'plot': {
                'name': self.plot.get('name'), 'crop': ctx['crop'],
                'growth_stage': ctx['stage'], 'area_mu': self.plot.get('area_mu'),
                'crops': {k: v.get('stages', []) for k, v in (self.plot.get('crops') or {}).items()},
                'soil_range': ctx['ranges'],
            },
            'env': env,
            'pest': pest,
            'decision': dec,
            'triage': self.triage or {},
            'agronomy': advice,
            'ai': {'llm': self.llm.describe()},
            # 天气：精简版（3 天 + 24/48h 雨量），完整 7/15 天走 /api/weather
            'weather': self.weather.compact(),
            'baseline': base,
            'effects': self.effects(),
            'camera': cam,
            'mqtt': dict(self.mqtt_status, msgs=self.bridge.msg_count,
                         pkts=self.store.mqtt_count()),
            'safety': safety_state,
            'custody': {'enabled': bool(self.custody.enabled),
                        'events': self.custody.recent(8)},
            'autopilot': self.autopilot.snapshot(),
            'platform': {
                'name': self.platform_cfg.get('name'),
                'devices': plat_ivms['devices'] or self.platform_cfg.get('devices', []),
                'devices_source': {k: plat_ivms.get(k) for k in
                                   ('ok', 'source_file', 'mtime', 'count', 'raw_count', 'error')},
                'interlock': self.platform_cfg.get('interlock', {}),
                'relays': relays,
                'online': sum(1 for r in relays if r['on']),
            },
            'canvas': {
                'random_mode': bool(ivs_sync.canvas_cfg().get('random_mode')),
                'note': ivs_sync.canvas_cfg().get('note', ''),
            },
            'params': {
                'price_yuan_per_kg': self.params['price_yuan_per_kg'],
                'pest_threshold': ctx['pest_threshold'],
                'plans': {k: {'name': v['name'], 'efficacy': v['efficacy']}
                          for k, v in self.params['plans'].items()},
                'baseline': self.params['baseline'],
                'rain_window_h': self.params['rain_window_h'],
                'severity': self.params['severity'],
            },
            'logs': {
                'mqtt': self.store.recent_mqtt(30),
                'decisions': self.store.recent_decisions(12),
            },
            'simulator': {'running': self.sim.running},
            'dataset': dict(self.dataset_cfg, count=self.ds_count,
                            **_disk_meta(self.dataset_cfg.get('save_dir'))),
            'train': dict(self.train_state),
            'model': {
                'path': (getattr(self.vision, 'model_path', None)
                         or self.cfg['vision'].get('model_path')),
                'ready': self.vision.model is not None,
                'classes': self.vision.class_names,
                'error': self.vision.model_error,
                **_file_meta(getattr(self.vision, 'model_path', None)
                             or self.cfg['vision'].get('model_path')),
            },
            'vision': {
                'conf': float(self.vision.vis.get('conf', 0.7)),
                'iou': float(self.vision.vis.get('iou', 0.45)),
                'imgsz': int(self.vision.vis.get('imgsz', 960)),
            },
            'vision_hold_s': max(0, int(self.vision_hold_until - time.time())),
            'env_age_s': env_age,
            'sense_ok': bool(ok_sense),
            'sense_why': sense_why,
            'stale_limit_s': float(self.safety.get('data_stale_block_s') or 120),
            'last_ack': self.last_ack,
            'protocol': self.env.get('protocol'),
            'security': self.security_status(),
            'market': market_mod.describe(self.cfg.get('market')),
            'notify': self.last_notify,
            'auth': {'required': self.auth.required,
                     'lan_bind': self.auth.lan_bind,
                     'bound_host': self.auth.bound_host,
                     'session_hours': self.auth.session_hours,
                     'has_password': self.auth.has_password()},
            'env_metrics': self.env_metrics(),
            'linkage_fired': self.linkage_fired(),
            'edge': self.edge_summary(),
        }
        if scope != 'full':
            state.pop('logs', None)          # 约 25KB，改走 /api/logs 增量
        return state


    def push_state(self):
        """把状态推给 SSE 客户端：只发变化过的顶层字段（差分），并做最小间隔节流。

        以前每 2 秒推一次全量 JSON（含 30 条 MQTT 报文 + 12 条决策），
        多开几个标签页就是成倍的冗余流量。现在：
        - 与上一帧逐字段比对，没变化就不发；
        - 变化合并成 patch，最多每 stream.min_interval_s 秒发一次（默认 1 秒）。
        """
        try:
            full = self.build_state()
            patch = {}
            old = self._last_pub_state
            for k, v in full.items():
                if k == 'ts':
                    continue
                if old.get(k) != v:
                    patch[k] = v
            self._last_pub_state = full
            self.bus.update({k: full[k] for k in
                             ('camera', 'mqtt', 'env', 'pest', 'decision', 'agronomy')})
            if not patch:
                return
            patch['ts'] = full['ts']
            interval = float((self.cfg.get('stream') or {}).get('min_interval_s') or 0)
            with self._push_lock:
                self._pending_patch.update(patch)
                wait = interval - (time.time() - self._last_push_at)
                if wait > 0:
                    if self._push_timer is None:
                        self._push_timer = threading.Timer(wait, self._flush_push)
                        self._push_timer.daemon = True
                        self._push_timer.start()
                    return
                out, self._pending_patch = self._pending_patch, {}
                self._last_push_at = time.time()
                self._push_timer = None
            self.bus.publish('state', {'patch': out, 'ts': out.get('ts')})
        except Exception as e:
            self.log('push_state 失败: %s' % e)


    def _flush_push(self):
        """节流窗口到点后，把攒下的 patch 一次发出去。"""
        with self._push_lock:
            out, self._pending_patch = self._pending_patch, {}
            self._last_push_at = time.time()
            self._push_timer = None
        if out:
            try:
                self.bus.publish('state', {'patch': out, 'ts': out.get('ts')})
            except Exception as e:
                self.log('_flush_push 失败: %s' % e)


    # ---------------- 定时任务 ----------------
    def start(self):
        self.log('后端启动，配置端口 %s' % self.cfg['server']['port'])
        self.bridge.start()
        self.vision.capture_enabled = bool(self.dataset_cfg.get('auto_save'))
        if self.cfg['camera'].get('auto_start', True):
            self.vision.start()
        if self.cfg['simulator'].get('enabled'):
            self.sim.start()
        # 2026-11-17：感知层兜底 —— 启动后 20 秒内没有任何环境数据（IVS/网关没开），
        # 自动启用演示数据，避免前端"数据感知层全是 --"。config.simulator.auto_fallback=false 可关闭。
        if self.cfg['simulator'].get('auto_fallback', True) and not self.sim.running:
            threading.Thread(target=self._auto_fallback_sim, name='sim-fallback',
                             daemon=True).start()
        self._tick_thread = threading.Thread(target=self._tick, name='tick', daemon=True)
        self._tick_thread.start()
        # 天气在后台先取一遍：不阻塞启动，也不让第一屏「天气」空白太久
        if (self.cfg.get('weather') or {}).get('enabled', True):
            self.weather._spawn_refresh()


    def _auto_fallback_sim(self):
        time.sleep(20)
        try:
            if self.sim.running or self._stop.is_set():
                return
            if (self.env or {}).get('ts'):
                return                      # 已经有真实环境数据，不插演示数据
            self.sim.start()
            self.log('[感知] 20 秒内未收到环境数据，已自动启用演示数据'
                     '（config.json → simulator.auto_fallback=false 可关闭）')
            self.push_state()
        except Exception as e:
            self.log('[感知] 演示数据兜底失败: %s' % e)


    def _tick(self):
        n = 0
        while not self._stop.is_set():
            self._stop.wait(2.0)
            try:
                with self.lock:
                    if self.env.get('soil_measured') is None and self.env.get('ts'):
                        self._soil_tick(time.time() - self._soil_ts)
                        self._soil_ts = time.time()
                        self.env['soil_moisture'] = round(self.soil_est, 1)
                        self.env['soil_source'] = 'estimated'
                self.recompute()
                try:
                    self.custody.evaluate()
                except Exception as ce:
                    self.log('托管引擎异常: %s' % ce)
                try:
                    self.autopilot.evaluate()
                except Exception as ae:
                    self.log('自动执行引擎异常: %s' % ae)
                self.push_state()
            except Exception as e:
                self.log('tick 失败: %s' % e)
            n += 1
            if n % 30 == 0:
                try:
                    self.alerts.check(self)
                except Exception as ae:                        # noqa: BLE001
                    self.log(f'[告警] 检查失败：{ae}')
            if n % 60 == 0:
                self.store.trim()


    def shutdown(self):
        self._stop.set()
        self.sim.stop()
        self.vision.stop()
        self.bridge.stop()
        # 先等 tick 线程退出，再关数据库，避免在查询中途 close 触发 ProgrammingError
        if self._tick_thread is not None:
            self._tick_thread.join(timeout=2.0)
        # 正常退出时收敛 WAL 并关闭数据库；重复调用不会抛异常
        self.store.close()
