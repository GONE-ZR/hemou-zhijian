"""routes_exec.py 路由（整段搬移自 app.py::create_app 行 2595-3625）。

搬移纪律（对应指令包 8.4）：
- 装饰器仍是 `@flask_app.route(...)`，register() 收到的就是同一个 Flask 实例，
  所以 url_map 的 rule / methods 与搬家前逐条一致（verify_all 第 4 步断）。
- 函数体逐字未改；`cfg` 与 app.py 的模块级名字在 register() 里绑定，
  函数体看到的仍是同名闭包变量。
- 模块级只 `import app as _app`，**不读它的属性**（避免 app.py 初始化期循环导入炸掉）。
"""

import json
import time

from flask import jsonify, request

from core import decision as decision_mod


def register(flask_app, app_state):
    """把下列路由注册到 flask_app（搬移自 app.py::create_app）。"""
    cfg = app_state.cfg

    @flask_app.route('/api/custody', methods=['POST'])
    def api_custody():
        """兼容旧接口：true/false 映射到 autopilot 的 auto/off。"""
        body = request.get_json(silent=True) or {}
        msg = app_state.autopilot.set_enabled(bool(body.get('enabled')))
        return jsonify({'ok': True, 'enabled': app_state.autopilot.enabled,
                        'mode': app_state.autopilot.mode, 'msg': msg})


    @flask_app.route('/api/autopilot', methods=['GET', 'POST'])
    def api_autopilot():
        """自动执行总开关 + 规则表快照。

        POST {mode: 'off'|'hint'|'auto'} 或 {enabled: bool}；
        POST {rule_id, enabled: bool} 单独启停某条规则。
        """
        body = request.get_json(silent=True) or {}
        if request.method == 'GET' or not body:
            return jsonify({'ok': True, 'autopilot': app_state.autopilot.snapshot()})
        if body.get('rule_id'):
            rid = str(body['rule_id'])
            on = bool(body.get('enabled'))
            for r in app_state.autopilot.rules:
                if r['id'] == rid:
                    r['enabled'] = on
                    app_state.autopilot._save()
                    return jsonify({'ok': True, 'msg': '规则「%s」已%s'
                                    % (r['name'], '启用' if on else '禁用')})
            return jsonify({'ok': False, 'msg': '没有这条规则：%s' % rid}), 404
        if body.get('mode') is not None:
            msg = app_state.autopilot.set_mode(str(body['mode']).lower())
        else:
            msg = app_state.autopilot.set_enabled(bool(body.get('enabled')))
        app_state.push_state()
        return jsonify({'ok': True, 'msg': msg,
                        'autopilot': app_state.autopilot.snapshot()})


    @flask_app.route('/api/simulate', methods=['POST'])
    def simulate():
        body = request.get_json(silent=True) or {}
        params = json.loads(json.dumps(app_state.params))
        for k in ('price_yuan_per_kg', 'pest_loss_kg_per_unit', 'pest_threshold'):
            if body.get(k) is not None:
                try:
                    params[k] = float(body[k])
                except (TypeError, ValueError):
                    pass
        for plan_key in ('lamp', 'spray', 'water'):
            adj = (body.get('plans') or {}).get(plan_key) or {}
            for f in ('material', 'labor', 'energy', 'efficacy'):
                if adj.get(f) is not None:
                    try:
                        params['plans'][plan_key][f] = float(adj[f])
                    except (TypeError, ValueError):
                        pass
        with app_state.lock:
            env = dict(app_state.env)
            pest = dict(app_state.pest)
        if body.get('rain_forecast') is not None:
            env['rain_forecast'] = float(body['rain_forecast'])
        if body.get('soil_moisture') is not None:
            env['soil_moisture'] = float(body['soil_moisture'])
        ctx = app_state.stage_ctx()
        dec = decision_mod.evaluate(env, pest, params, app_state.safety,
                                    app_state.plot.get('area_mu', 1.0),
                                    threshold=ctx['pest_threshold'])
        dec['crop'] = ctx['crop']
        dec['stage'] = ctx['stage']
        return jsonify({'ok': True, 'decision': dec})


    @flask_app.route('/api/confirm', methods=['POST'])
    def confirm():
        body = request.get_json(silent=True) or {}
        plan = body.get('plan')
        ok, info, payload = app_state.execute_plan(plan, body.get('duration_s'), source='manual')
        code = 200 if ok else (400 if str(info).startswith('未知方案') else 409)
        return jsonify({'ok': bool(ok), 'msg': info, 'payload': payload}), code


    @flask_app.route('/api/relay', methods=['POST'])
    def relay_ctl():
        body = request.get_json(silent=True) or {}
        rid = body.get('id', 1)
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'msg': '继电器编号非法'}), 400
        on = bool(body.get('on'))
        ok, info, payload = app_state.set_relay(
            rid, on, body.get('duration_s'),
            reason=body.get('reason') or '人工手动操作', source='manual')
        return jsonify({'ok': bool(ok), 'msg': info, 'payload': payload}), (200 if ok else 409)


    @flask_app.route('/api/relay/reset', methods=['POST'])
    def relay_reset():
        msgs = []
        for r in app_state.relays:
            if r.get('wired') and r.get('on'):
                ok, info, _ = app_state.set_relay(r['id'], False, reason='全部复位', source='manual')
                msgs.append(info)
            r['record_count'] = 0
            r['record_ts'] = None
        app_state.publish_device_state(trigger='reset')
        return jsonify({'ok': True, 'msg': '；'.join(msgs) or '当前没有处于运行状态的继电器，已清空记录计数'})


    @flask_app.route('/api/interlock', methods=['POST'])
    def interlock_set():
        """网页直接改联锁阈值（墒情上限 / 夜间光照阈值），落盘到 config.json。"""
        body = request.get_json(silent=True) or {}
        il = app_state.platform_cfg.setdefault('interlock', {})
        try:
            if body.get('soil_moisture_max') is not None:
                il['soil_moisture_max'] = max(0, min(100, float(body['soil_moisture_max'])))
            if body.get('night_light_max') is not None:
                il['night_light_max'] = max(0, float(body['night_light_max']))
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'msg': '阈值必须是数字'}), 400
        app_state.save_cfg()
        app_state.publish_device_state(trigger='interlock:update')
        return jsonify({'ok': True, 'msg': '联锁阈值已更新',
                        'interlock': il})


    @flask_app.route('/api/prescription', methods=['POST'])
    def prescription():
        return jsonify({'ok': True, **app_state.build_prescription()})


    @flask_app.route('/api/prescription/adopt', methods=['POST'])
    def prescription_adopt():
        rx = app_state.build_prescription()['prescription']
        results = []
        for act in rx.get('actions', []):
            # 有继电器就走真实继电器；没有接线的方案由 execute_plan 发"记录型"指令并留痕，
            # 绝不假装已经驱动物理设备。
            ok, info, _ = app_state.execute_plan(act.get('plan'), act.get('duration_s'),
                                                 source='prescription')
            results.append({'seq': act.get('seq'), 'ok': bool(ok), 'msg': info})
        return jsonify({'ok': all(r['ok'] for r in results) if results else False,
                        'results': results})


    @flask_app.route('/api/plot', methods=['POST'])
    def plot_ctl():
        body = request.get_json(silent=True) or {}
        crops = app_state.plot.get('crops') or {}
        crop = body.get('crop')
        stage = body.get('growth_stage')
        # 2026-11-17：显式传了 crop 但为空/非法时不再静默回落玉米，避免"以为切了其实没切"
        if 'crop' in body and not str(crop or '').strip():
            return jsonify({'ok': False, 'msg': '请选择作物（crop 不能为空）'}), 400
        if crop and crop not in crops:
            return jsonify({'ok': False, 'msg': '未知作物: %s' % crop}), 400
        if crop:
            app_state.plot['crop'] = crop
            stages = crops[crop].get('stages') or []
            if not stage or stage not in stages:
                stage = stages[0] if stages else app_state.plot.get('growth_stage')
        if stage:
            app_state.plot['growth_stage'] = stage
        app_state.save_cfg()
        app_state.recompute()
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '已切换为 %s %s'
                        % (app_state.plot.get('crop'), app_state.plot.get('growth_stage')),
                        'plot': {'crop': app_state.plot.get('crop'),
                                 'growth_stage': app_state.plot.get('growth_stage')}})


    @flask_app.route('/api/scenario', methods=['POST'])
    def scenario():
        body = request.get_json(silent=True) or {}
        name = str(body.get('name') or 'A').upper()
        presets = {
            'A': {
                'env': {'temp': 25.5, 'humidity': 86, 'soil_temp': 21.0, 'light': 650,
                        'soil_moisture': 38, 'co2': 510, 'rain': 0, 'rain_forecast': 0},
                'pest': {'count': 3, 'area_pct': 2.8,
                         'classes': {'Corn Earworms': 3}},
                'plot': {'crop': '玉米', 'growth_stage': '抽雄期'},
                'desc': '剧本A：抽雄期高湿 + 轻度虫害',
            },
            'B': {
                'env': {'temp': 31.0, 'humidity': 38, 'soil_temp': 26.0, 'light': 9800,
                        'soil_moisture': 24, 'co2': 430, 'rain': 0, 'rain_forecast': 0},
                'pest': {'count': 0, 'area_pct': 0.0, 'classes': {}},
                'plot': {'crop': '玉米', 'growth_stage': '拔节期'},
                'desc': '剧本B：拔节期春旱缺水',
            },
            'C': {
                'env': {'temp': 28.0, 'humidity': 78, 'soil_temp': 24.0, 'light': 3000,
                        'soil_moisture': 62, 'co2': 620, 'rain': 0, 'rain_forecast': 14},
                'pest': {'count': 14, 'area_pct': 18.5,
                         'classes': {'Corn Borers': 9, 'Corn Earworms': 5}},
                'plot': {'crop': '玉米', 'growth_stage': '灌浆期'},
                'desc': '剧本C：灌浆期重度爆发 + 未来有雨',
            },
        }
        p = presets.get(name)
        if not p:
            return jsonify({'ok': False, 'msg': '未知剧本: %s' % name}), 400
        ts = time.strftime('%Y-%m-%d %H:%M:%S')
        env = dict(p['env'])
        env.update({'ts': ts, 'source': 'scenario'})
        with app_state.lock:
            app_state.soil_est = float(env.get('soil_moisture') or app_state.soil_est)
            app_state._soil_ts = time.time()
        app_state.plot.update(p['plot'])
        # 剧本锁定：默认 180 秒内视觉结果不覆盖剧本（可在界面点"恢复视觉接管"提前解除）
        hold_s = int(body.get('hold_s') or 180)
        app_state.vision_hold_until = time.time() + hold_s
        app_state._vision_hold_logged = False
        app_state.ingest_env(env, reuse_prev=False)
        pest = dict(p['pest'])
        pest.update({'ts': ts, 'source': 'scenario'})
        app_state.ingest_pest(pest)
        app_state.recompute()
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '已载入 %s（视觉暂停覆盖 %d 秒）' % (p['desc'], hold_s),
                        'scenario': {'name': name, 'desc': p['desc'], 'hold_s': hold_s}})


    @flask_app.route('/api/advice/push', methods=['POST'])
    def push_advice():
        if not app_state.advice:
            return jsonify({'ok': False, 'msg': '暂无建议'}), 400
        item = app_state.advice[0]
        payload = {
            'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
            'suggest': item['text'],
            'type': item['kind'],
            'stage': app_state.plot.get('growth_stage'),
            'soil_moisture': app_state.env.get('soil_moisture'),
            'rain_forecast': app_state.env.get('rain_forecast'),
        }
        ok, info = app_state.bridge.publish(cfg['mqtt']['topics']['notify'], payload, qos=0, retain=True)
        app_state.store.add_mqtt({'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                                  'topic': cfg['mqtt']['topics']['notify'], 'direction': 'out',
                                  'qos': 0, 'retain': 1,
                                  'payload': json.dumps(payload, ensure_ascii=False), 'parsed': True})
        app_state.push_state()
        return jsonify({'ok': bool(ok), 'msg': info})


    @flask_app.route('/api/device/state', methods=['POST'])
    def device_state():
        ok, info = app_state.publish_device_state(trigger='manual')
        return jsonify({'ok': bool(ok), 'msg': info,
                        'payload': app_state.device_state_payload('manual')}), (200 if ok else 409)


    @flask_app.route('/api/detection', methods=['POST'])
    def detection_ctl():
        body = request.get_json(silent=True) or {}
        # 2026-11-17：必须显式给 enabled，避免空请求把检测当"打开"
        if 'enabled' not in body:
            return jsonify({'ok': False, 'code': 'BAD_PARAM',
                            'msg': '缺少参数：enabled（true 开启 / false 关闭）'}), 400
        enabled = bool(body.get('enabled'))
        app_state.vision.set_detection(enabled)
        # 立刻推一次状态：界面不用等下一次 tick 才刷新虫量/分级
        app_state.push_state()
        return jsonify({'ok': True, 'enabled': enabled,
                        'msg': '害虫检测已开启' if enabled else '害虫检测已关闭（画面保留，不再识别）'})


    @flask_app.route('/api/simulator', methods=['POST'])
    def simulator_ctl():
        body = request.get_json(silent=True) or {}
        # 2026-11-17：以前空 body 会被当成"停止"（一个误发的空请求就把演示数据停了，
        # 感知层随即变空）。现在必须显式给 enabled 布尔值。
        if 'enabled' not in body:
            return jsonify({'ok': False, 'msg': '缺少参数：enabled（true 启动 / false 停止）'}), 400
        if body.get('enabled'):
            app_state.sim.start()
        else:
            app_state.sim.stop()
        return jsonify({'ok': True, 'msg': '演示数据已%s' % ('启动' if body.get('enabled') else '停止')})


    @flask_app.route('/api/demo/reset', methods=['POST'])
    def demo_reset():
        app_state.store.reset_decisions()
        app_state.last_decision_id = None
        app_state.last_logged = {}
        app_state.water_m3 = 0.0
        app_state.relay_events = 0
        app_state.refresh_baseline(app_state.decision)
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '决策/用药计数/累计用水已清零'})


    @flask_app.route('/api/env/override', methods=['POST'])
    def env_override():
        """手动覆盖环境字段（IVS 画布图块值与服务端推送不一致时的兜底演示手段）。

        POST {values: {temp: 14.3, ...}} 覆盖指定字段；
        POST {reset: true} 清除全部覆盖，恢复画布数据。
        覆盖在每帧入库最后一步落地，画布新值不会冲掉它；量程外的值拒收。
        """
        body = request.get_json(silent=True) or {}
        from core import quality as _q
        msg_parts = []
        if body.get('reset'):
            n = len(app_state.env_override)
            app_state.env_override.clear()
            msg_parts.append('已清除 %d 项覆盖，恢复画布数据' % n)
        else:
            vals = body.get('values') or {}
            for k, v in vals.items():
                if k not in _q.RANGES or k in ('rain', 'rain_forecast'):
                    continue
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                lo, hi = _q.RANGES[k]
                if not (lo <= fv <= hi):
                    msg_parts.append('%s=%s 超出量程 [%g,%g]，拒收' % (k, v, lo, hi))
                    continue
                app_state.env_override[k] = round(fv, 2)
            if app_state.env_override:
                msg_parts.append('覆盖生效：' + ','.join(
                    '%s=%g' % (k, v) for k, v in sorted(app_state.env_override.items())))
            else:
                msg_parts.append('没有可用的覆盖值')
        # 立刻应用到当前 env（不等下一帧）
        with app_state.lock:
            if app_state.env is not None:
                app_state.env.update(app_state.env_override)
                app_state.env['env_override'] = dict(app_state.env_override)
        app_state.push_state()
        return jsonify({'ok': True, 'overrides': dict(app_state.env_override),
                        'msg': '；'.join(msg_parts) or '已更新'})
