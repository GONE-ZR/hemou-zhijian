"""PrescribeMixin —— class App 的方法分片（整段搬移自 app.py，方法体逐字未改）。

搬移纪律（指令包 8.4）：
- 方法体 token 级未变，只有「所在类」从 App 变成 PrescribeMixin；
- 模块级 `from app import ...` 只取 app.py 中定义于 `class App:` 之前的名字，
  而 app.py 是在 `class App:` 之前才 import 本模块 —— 因此不会踩循环导入；
- 依赖的属性（self.store / self.cfg / self.lock ...）仍由 App.__init__ 建立，
  mixin 只负责方法，不负责初始化。
"""

import json
import os
import time

from app import BASE_DIR
from core import agronomy
from core import decision as decision_mod


class PrescribeMixin:
    """PrescribeMixin 方法分片（对应 app.py::class App 的 11 个方法）。"""

    def spray_count_period(self):
        """本周期（默认 30 天）已确认的用药次数，用于安全约束与对比基线。"""
        hours = int(self.params['baseline']['period_days'] * 24)
        return self.store.count_sprays(hours=hours)


    def refresh_baseline(self, dec):
        period = self.params['baseline']['period_days']
        counters = {
            'period_days': period,
            'trad_sprays': max(1, int(round(period / self.params['baseline']['traditional_spray_interval_days']))),
            'sys_sprays': self.spray_count_period(),
        }
        base = decision_mod.baseline(dec, counters, self.params)
        self.bus.update({'baseline': base})
        return base


    def refresh_advice(self, env, ctx=None):
        ctx = ctx or self.stage_ctx()
        advice = agronomy.build_advice(env, ctx, self.agr_cfg, self.platform_cfg)
        self.advice = advice
        self.bus.update({'agronomy': advice})
        key = '|'.join(a['text'] for a in advice)
        if key != self._last_advice_key:
            self._last_advice_key = key
            for a in advice:
                self.store.add_advice({'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                                       'kind': a['kind'], 'level': a['level'],
                                       'text': a['text'], 'payload': a.get('payload', {})})


    # ---------------- 处方（规则引擎，可接大模型） ----------------
    def build_prescription(self):
        dec = self.decision or {}
        with self.lock:
            env = dict(self.env)
            pest = dict(self.pest)
        ctx = self.stage_ctx()
        sev = dec.get('severity') or {}
        pdi = dec.get('pdi') or {}
        best = dec.get('best', 'none')
        relay = self.relay_of_plan(best)

        actions = []
        if best != 'none':
            actions.append({
                'seq': 1,
                'plan': best,
                'target': self.params['plans'][best]['name'],
                'relay': relay.get('id') if relay else None,
                'executable': bool(relay),
                'duration_s': (relay.get('auto_off_s') if relay else 180),
                'note': ('经 LoRa 继电器驱动%s' % (self.params['plans'][best]['name']) if relay else
                         '实验台未接该执行器，按 IPM 原则由人工执行并留痕'),
            })
        for a in self.advice:
            if a.get('kind') == 'irrigation' and a.get('level') == 'warn':
                actions.append({
                    'seq': len(actions) + 1,
                    'plan': 'water',
                    'target': '灌溉',
                    'relay': (self.relay_of_plan('water') or {}).get('id'),
                    'executable': bool(self.relay_of_plan('water')),
                    'duration_s': (a.get('payload') or {}).get('minutes', 0) * 60 or None,
                    'note': '按水量平衡建议灌溉 %.1f mm' % ((a.get('payload') or {}).get('mm') or 0),
                })

        soil_src_word = {'measured': '实测', 'estimated': '估算'}.get(env.get('soil_source'), '缺测')
        prompt = (
            '你是玉米/小麦植保与农艺决策助手。请基于以下多源感知数据，输出 JSON 处方，'
            '字段：diagnosis{grade,principle}, risk{pdi,level}, actions[{seq,target,duration_s,reason}], '
            'notes[]。要求：① 分级 ≤1 优先物理诱杀，不推荐化学农药；② 土壤湿度 >75% 禁止灌溉；'
            '③ 未来 6 小时有雨不喷药；④ 每条指令必须可由人工确认。\n'
            '数据：作物=' + str(ctx['crop']) + '，生育期=' + str(ctx['stage'])
            + '，空气温度=' + str(env.get('temp')) + '℃，空气湿度=' + str(env.get('humidity')) + '%，土壤温度='
            + str(env.get('soil_temp')) + '℃，土壤湿度=' + str(env.get('soil_moisture')) + '%（'
            + soil_src_word + '），光照=' + str(env.get('light')) + '，CO2=' + str(env.get('co2'))
            + ' ppm，虫量=' + str(pest.get('count')) + ' 头/图，面积占比=' + str(sev.get('area_pct'))
            + '%，PDI=' + str(pdi.get('score')) + '（' + str(pdi.get('level')) + '），预测 2 天后虫量='
            + str(dec.get('predicted_count')) + '，最优方案=' + str(dec.get('best_name')) + '。'
        )

        return {
            'prompt': prompt,
            'prescription': {
                'crop': ctx['crop'],
                'stage': ctx['stage'],
                'diagnosis': {
                    'count': pest.get('count'),
                    'area_pct': sev.get('area_pct'),
                    'grade': sev.get('grade'),
                    'label': sev.get('label'),
                    'principle': sev.get('principle'),
                    'reason': dec.get('reason'),
                },
                'risk': {
                    'pdi': pdi.get('score'),
                    'level': pdi.get('level'),
                    'humidity_factor': dec.get('humidity_factor'),
                    'rain_next_h': dec.get('rain_next_h'),
                },
                'actions': actions,
                'notes': [a['text'] for a in self.advice],
                'generated_by': 'rule-engine（可替换为大模型接口）',
                'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
            },
        }


    # ---------------- 大模型：农情快照 ----------------
    @staticmethod
    def _f(v, suf=''):
        return '--' if v is None or v == '' else ('%s%s' % (v, suf))


    def farm_snapshot(self):
        """把当前农场状态压成一段文本，喂给大模型当上下文（行情/处方/审批共用）。"""
        with self.lock:
            env = dict(self.env)
            pest = dict(self.pest)
        dec = self.decision or {}
        ctx = self.stage_ctx()
        sev = dec.get('severity') or {}
        pdi = dec.get('pdi') or {}
        tri = self.triage or {}
        soil_src_word = {'measured': '实测', 'estimated': '估算'}.get(env.get('soil_source'), '缺测')
        safety_state = {
            'used': self.spray_count_period(),
            'max': self.safety['spray_max_per_cycle'],
            'last': self.store.last_spray_ts(),
            'min_h': self.safety['spray_min_interval_h'],
        }
        lines = [
            '【农场快照】%s · %s · %s · 面积 %g 亩' % (
                self.plot.get('name'), ctx['crop'], ctx['stage'],
                float(self.plot.get('area_mu', 1.0) or 1.0)),
            '环境：气温 %s℃，空气湿度 %s%%，土温 %s℃，墒情 %s%%（%s），光照 %s lux，'
            'CO₂ %s ppm，降雨 近期 %s mm / 未来预报 %s mm' % (
                self._f(env.get('temp')), self._f(env.get('humidity')),
                self._f(env.get('soil_temp')), self._f(env.get('soil_moisture')),
                soil_src_word, self._f(env.get('light')), self._f(env.get('co2')),
                self._f(env.get('rain')), self._f(env.get('rain_forecast'))),
            # 2026-11-24：原来这里只拼了 9 个环境字段，env 里另外 12 个传感器
            # （pH/氨氮/PM2.5/气压/液位/火焰/烟雾/震动/声音/倾角/红外/光栅）
            # 根本没喂给大模型，导致「问一问」被问到 pH、氨氮时直接回答“看不到”。
            # 实测证实：模型没错，是快照漏了数据。
            '多源传感：pH %s，氨氮 %s mg/kg，PM2.5 %s μg/m³，大气压 %s kPa，'
            '沟渠液位 %s mm，火焰 %s，烟雾 %s，震动 %s，声音 %s，'
            '倒伏角 %s°，红外热感 %s，周界光栅 %s' % (
                self._f(env.get('ph')), self._f(env.get('nh3')), self._f(env.get('pm25')),
                self._f(env.get('pressure')), self._f(env.get('level')),
                self._f(env.get('flame')), self._f(env.get('smoke')),
                self._f(env.get('vibration')), self._f(env.get('sound')),
                self._f(env.get('angle')), self._f(env.get('infrared')),
                self._f(env.get('beam'))),
            '数据新鲜度：环境帧 %s，数据龄约 %ss；本帧缺测字段：%s' % (
                self._f(env.get('ts')), self._f(self.env_age_s()),
                ','.join(env.get('missing') or []) or '无'),
            '虫情：总量 %s 头/图（经济阈值 %g），病虫面积占比 %s%%，检出类别 %s' % (
                self._f(pest.get('count')), ctx['pest_threshold'],
                self._f(pest.get('area_pct')),
                json.dumps(pest.get('classes') or {}, ensure_ascii=False)),
            '分流定级：虫害通道 %s（%s 头），病害通道 %s（面积 %s%%），综合 %s' % (
                self._f((tri.get('pest') or {}).get('label')),
                self._f((tri.get('pest') or {}).get('count')),
                self._f((tri.get('disease') or {}).get('label')),
                self._f((tri.get('disease') or {}).get('area_pct')),
                self._f((tri.get('overall') or {}).get('label'))),
            # 2026-11-24：sev 原本取了却从没用过（ruff F841），导致分级依据/面积占比没进上下文
            '综合严重度：%s（判据 %s，面积占比 %s%%）' % (
                self._f(sev.get('label')), self._f(sev.get('basis')),
                self._f(sev.get('area_pct'))),
            'PDI 温湿耦合诱发指数：%s 分（%s）' % (
                self._f(pdi.get('score')), self._f(pdi.get('level'))),
            '规则引擎决策：最优=%s（净收益 %s 元/亩，可信度 %s），预测 2 天后虫量 %s 头/图' % (
                self._f(dec.get('best_name')), self._f(dec.get('best_net')),
                self._f(dec.get('confidence')), self._f(dec.get('predicted_count'))),
            '经营参数：粮价 %g 元/kg，预期亩产 %g kg' % (
                float(self.params['price_yuan_per_kg']),
                float(self.params.get('yield_kg_per_mu', 600) or 600)),
            '安全约束：本周期已用药 %d/%d 次，上次喷药 %s，最小间隔 %d 小时' % (
                safety_state['used'], safety_state['max'],
                safety_state['last'] or '无记录', safety_state['min_h']),
        ]
        if env.get('valid') is False:
            lines.append('⚠ 感知数据异常：%s（已禁止自动下发）' % env.get('reason'))
        return '\n'.join(lines)


    # ---------------- 状态快照 ----------------
    def effects(self):
        dec = self.decision or {}
        base = self.bus.get().get('baseline', {}) or {}
        # 最优方案是"不防治"时，谈不上"挽回损失"，给 None 让界面显示 —— 
        loss_pct = (None if dec.get('best') in (None, 'none')
                    else round(base.get('loss_reduce_rate', 0.0) * 100.0, 1))
        return {
            'water_m3': round(self.water_m3, 2),
            'fewer_sprays': max(0, int(base.get('trad_sprays', 0)) - int(base.get('sys_sprays', 0))),
            'loss_saved_pct': loss_pct,
            'relay_events': self.relay_events,
            'best': dec.get('best'),
        }


    @staticmethod
    def _metric_status(value, lo, hi, opt):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return 'mute'
        if opt:
            olo, ohi = opt
            if v < olo or v > ohi:
                span = max(1.0, float(hi - lo))
                if v < lo or v > hi or min(abs(v - olo), abs(v - ohi)) > span * 0.3:
                    return 'bad'
                return 'warn'
        if v < lo or v > hi:
            return 'bad'
        return 'ok'


    def env_metrics(self):
        with self.lock:
            env = dict(self.env)
        ctx = self.stage_ctx()
        soil_opt = tuple(ctx['ranges']) if ctx.get('ranges') else (65, 85)
        out = {}
        for key, label, unit, lo, hi, opt in self.ENV_META:
            v = env.get(key)
            use_opt = soil_opt if key == 'soil_moisture' else opt
            out[key] = {
                'label': label, 'value': v, 'unit': unit,
                'min': lo, 'max': hi,
                'opt': list(use_opt) if use_opt else None,
                'status': self._metric_status(v, lo, hi, use_opt),
            }
        return out


    def edge_summary(self):
        """仿真平台连接状态摘要（给前端"设备同步"用）。

        只抽关键字段并剥掉 last_seen/ts 这类每秒跳动的时间戳，
        否则 SSE patch 会每秒推一大包。"""
        e = dict(self.edge or {})
        devices = []
        for d in (e.get('discovered_devices') or []):
            devices.append({
                'kind': d.get('kind'), 'type_int': d.get('type_int'),
                'addr_int': d.get('addr_int'), 'addr_hex': d.get('addr_hex'),
                'registered': bool(d.get('already_registered')),
            })
        relays = []
        for r in (e.get('discovered_relays') or []):
            relays.append({'addr_hex': r.get('addr_hex'), 'ivs_addr': r.get('ivs_addr'),
                           'channels': r.get('channels')})
        return {
            'ivs_connected': bool(e.get('ivs_connected')),
            'collector_online': bool(e.get('collector_online')),
            'diagnostic': str(e.get('diagnostic') or ''),
            'mqtt_connected': bool(e.get('mqtt_connected')),
            'discovered_devices': devices,
            'discovered_relays': relays,
            'channels': {k: v.get('channels') for k, v in self.channel_states.items()},
        }


    def linkage_fired(self):
        """求值传感器→摄像头联动策略：命中的规则随 state 下发，大屏据此自动切镜。"""
        try:
            rules = json.load(open(os.path.join(BASE_DIR, 'data', 'linkage.json'),
                                   encoding='utf-8'))
        except Exception:
            return []
        if not isinstance(rules, list):
            return []
        with self.lock:
            env = dict(self.env)
        fired = []
        for r in rules:
            if not r.get('enabled'):
                continue
            v = env.get(r.get('metric'))
            if v is None:
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            op, th = r.get('op'), float(r.get('value'))
            hit = {'>': v > th, '<': v < th, '>=': v >= th, '<=': v <= th}.get(op)
            if hit:
                fired.append(dict(r, current=v,
                                  ts=time.strftime('%Y-%m-%d %H:%M:%S')))
        return fired
