"""routes_data.py 路由（整段搬移自 app.py::create_app 行 2434-2776）。

搬移纪律（对应指令包 8.4）：
- 装饰器仍是 `@flask_app.route(...)`，register() 收到的就是同一个 Flask 实例，
  所以 url_map 的 rule / methods 与搬家前逐条一致（verify_all 第 4 步断）。
- 函数体逐字未改；`cfg` 与 app.py 的模块级名字在 register() 里绑定，
  函数体看到的仍是同名闭包变量。
- 模块级只 `import app as _app`，**不读它的属性**（避免 app.py 初始化期循环导入炸掉）。
"""

import json
import os
import time
from pathlib import Path

from flask import Response, jsonify, request, send_from_directory

import app as _app
from core import alarms as alarms_mod
from core import ivms as ivms_mod


def register(flask_app, app_state):
    """把下列路由注册到 flask_app（搬移自 app.py::create_app）。"""
    BASE_DIR = _app.BASE_DIR
    load_config = _app.load_config

    @flask_app.route('/api/timeline')
    def timeline():
        try:
            limit = int(request.args.get('limit', 80))
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'msg': 'limit 非法'}), 400
        limit = max(10, min(300, limit))
        return jsonify({'ok': True, 'items': app_state.store.recent_timeline(limit)})


    @flask_app.route('/api/alarms')
    def api_alarms():
        """聚合告警流：环境越限 / 虫情分级 / 设备掉线 / 决策阻断 / AI 待决。"""
        try:
            limit = int(request.args.get('limit', 80))
        except (TypeError, ValueError):
            limit = 80
        items, summary = alarms_mod.build(app_state, limit=max(1, min(200, limit)))
        return jsonify({'ok': True, 'items': items, 'summary': summary,
                        'ts': time.strftime('%Y-%m-%d %H:%M:%S')})


    @flask_app.route('/api/alarms/snap/<aid>')
    def api_alarm_snap(aid):
        """告警首见时的现场抓拍（标注帧）。"""
        from flask import Response
        data = (getattr(app_state, '_alarm_snaps', None) or {}).get(aid)
        if not data:
            return jsonify({'ok': False, 'code': 'NOT_FOUND', 'msg': '无抓拍'}), 404
        return Response(data, mimetype='image/jpeg')


    @flask_app.route('/api/alarms/ack', methods=['POST'])
    def api_alarm_ack():
        """告警处置：ack（确认真实）/ false（误报）/ order（派单）/ reopen（撤销）。"""
        body = request.get_json(silent=True) or {}
        aid = str(body.get('id') or '').strip()
        action = str(body.get('action') or '').strip().lower()
        if not aid or action not in ('ack', 'false', 'order', 'reopen'):
            return jsonify({'ok': False, 'code': 'BAD_PARAM',
                            'msg': '需要 id 与 action（ack/false/order/reopen）'}), 400
        app_state.store.alarm_ack_set(aid, action, body.get('note') or '',
                                      body.get('operator') or '现场操作员')
        app_state.push_state()
        text = {'ack': '已确认真实', 'false': '已标记误报', 'order': '已派单',
                'reopen': '已撤销处置'}[action]
        return jsonify({'ok': True, 'msg': text})


    @flask_app.route('/api/linkage', methods=['GET', 'POST'])
    def api_linkage():
        """传感器 → 摄像头联动策略（存 data/linkage.json）。

        规则形如：{metric: co2, op: '>', value: 700, action: 'focus', target: 0}
        命中时后端在 state.linkage_fired 里记录，大屏据此自动把对应画面放大。
        """
        path = os.path.join(BASE_DIR, 'data', 'linkage.json')
        if request.method == 'GET':
            try:
                rules = json.load(open(path, encoding='utf-8'))
            except Exception:
                rules = []
            return jsonify({'ok': True, 'rules': rules})
        body = request.get_json(silent=True) or {}
        rules = body.get('rules')
        if not isinstance(rules, list):
            return jsonify({'ok': False, 'code': 'BAD_PARAM', 'msg': 'rules 必须是数组'}), 400
        clean = []
        for r in rules[:32]:
            if not isinstance(r, dict):
                continue
            metric = str(r.get('metric') or '').strip()
            op = str(r.get('op') or '>').strip()
            if metric not in ('temp', 'humidity', 'soil_temp', 'soil_moisture',
                              'light', 'co2') or op not in ('>', '<', '>=', '<='):
                continue
            try:
                value = float(r.get('value'))
            except (TypeError, ValueError):
                continue
            clean.append({'metric': metric, 'op': op, 'value': value,
                          'target': int(r.get('target', 0) or 0),
                          'enabled': bool(r.get('enabled', True))})
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return jsonify({'ok': True, 'msg': '已保存 %d 条联动策略' % len(clean), 'rules': clean})


    @flask_app.route('/api/state')
    def api_state():
        scope = (request.args.get('scope') or 'summary').lower()
        return jsonify(app_state.build_state('full' if scope == 'full' else 'summary'))


    @flask_app.route('/api/platform/devices')
    def api_platform_devices():
        """按当前 config.json 实时解析 .ivms，避免必须重启才能看到画布设备。"""
        try:
            c, _errs = load_config()
            r = ivms_mod.devices_for(c.get('platform') or {})
            return jsonify({'ok': bool(r.get('ok')), 'devices': r.get('devices') or [],
                            'source': (c.get('platform') or {}).get('source_file'),
                            'error': r.get('error')})
        except Exception as e:
            return jsonify({'ok': False, 'devices': [], 'error': str(e)}), 500


    @flask_app.route('/api/stream')
    def api_stream():
        q = app_state.bus.subscribe()

        def gen():
            try:
                yield 'retry: 3000\n\n'
                initial = app_state.build_state()
                yield 'event: state\ndata: %s\n\n' % json.dumps(initial, ensure_ascii=False)
                while True:
                    try:
                        item = q.get(timeout=15)
                    except Exception:
                        yield ': ping\n\n'
                        continue
                    if item['event'] == 'state':
                        yield 'event: state\ndata: %s\n\n' % json.dumps(item['data'], ensure_ascii=False)
                    else:
                        yield 'event: %s\ndata: %s\n\n' % (item['event'], json.dumps(item['data'], ensure_ascii=False))
            finally:
                app_state.bus.unsubscribe(q)

        return Response(gen(), mimetype='text/event-stream',
                        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no',
                                 'Connection': 'keep-alive'})


    @flask_app.route('/api/shots/<path:name>')
    def shots_file(name):
        """拍照识别产生的图片预览（只允许 shots 目录下的图片，防目录穿越）。"""
        safe = os.path.basename(name)
        if safe != name or Path(safe).suffix.lower() not in ('.jpg', '.jpeg', '.png', '.bmp'):
            return jsonify({'ok': False, 'msg': '文件名非法'}), 400
        return send_from_directory(app_state.snap_dir, safe)


    @flask_app.route('/api/logs')
    def api_logs():
        try:
            after = int(request.args.get('after', 0) or 0)
            limit = int(request.args.get('limit', 30) or 30)
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'code': 'BAD_PARAM', 'msg': 'after/limit 非法'}), 400
        return jsonify(dict(ok=True, **app_state.store.logs_page(after, max(1, min(200, limit)))))


    @flask_app.route('/api/detection/latest')
    def api_detection_latest():
        cam = app_state.vision.stats()
        det = dict(cam.get('detection') or {})
        # 2026-11-17：simple=1 只回框坐标，丢掉分割轮廓（单帧 31KB → 约 1/8）。
        # 前端在关闭「显示框/掩码」或带宽紧张时用它轮询。
        if str(request.args.get('simple', '')).lower() in ('1', 'true', 'yes'):
            for k in ('segments', 'masks', 'class_names'):
                det.pop(k, None)
        return jsonify({'ok': True, 'detection': det, 'online': bool(cam.get('online')),
                        'simple': str(request.args.get('simple', '')) in ('1', 'true', 'yes')})


    @flask_app.route('/api/history')
    def history():
        # 2026-11-17：支持 window/bucket —— 长周期由服务端聚合，前端不再拉原始帧
        if request.args.get('window') or request.args.get('bucket'):
            try:
                minutes = int(request.args.get('window', 120))
                bucket_s = int(request.args.get('bucket', 60))
            except (TypeError, ValueError):
                return jsonify({'ok': False, 'code': 'BAD_PARAM', 'msg': 'window/bucket 非法'}), 400
            pts = app_state.store.sensor_buckets(minutes=minutes, bucket_s=bucket_s)
            return jsonify({'ok': True, 'sensor': pts, 'bucket_s': bucket_s, 'window_min': minutes})
        try:
            limit = int(request.args.get('limit', 90))
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'code': 'BAD_PARAM', 'msg': 'limit 非法'}), 400
        return jsonify({'sensor': app_state.store.recent_sensor(limit),
                        'pest': app_state.store.recent_pest(limit)})
