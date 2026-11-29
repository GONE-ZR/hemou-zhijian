"""routes_camera.py 路由（整段搬移自 app.py::create_app 行 2669-3168）。

搬移纪律（对应指令包 8.4）：
- 装饰器仍是 `@flask_app.route(...)`，register() 收到的就是同一个 Flask 实例，
  所以 url_map 的 rule / methods 与搬家前逐条一致（verify_all 第 4 步断）。
- 函数体逐字未改；`cfg` 与 app.py 的模块级名字在 register() 里绑定，
  函数体看到的仍是同名闭包变量。
- 模块级只 `import app as _app`，**不读它的属性**（避免 app.py 初始化期循环导入炸掉）。
"""

import os
import time

from flask import Response, jsonify, request

import app as _app
from core import camdev


def register(flask_app, app_state):
    """把下列路由注册到 flask_app（搬移自 app.py::create_app）。"""
    cfg = app_state.cfg
    clamp = _app.clamp

    @flask_app.route('/video')
    def video():
        def gen():
            last = None
            while True:
                jpg = app_state.vision.snapshot_jpeg()
                if jpg and jpg != last:
                    last = jpg
                    yield (b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n' % len(jpg)) + jpg + b'\r\n'
                time.sleep(1.0 / max(5.0, float(cfg['camera'].get('fps', 15))))

        return Response(gen(), mimetype='multipart/x-mixed-replace; boundary=frame')


    @flask_app.route('/api/frame.jpg')
    def frame_jpg():
        jpg = app_state.vision.snapshot_jpeg()
        if not jpg:
            # 摄像头拔出/未出帧：明确报错让前端 img onerror 感知离线并重挂，
            # 避免页面把旧帧或空响应当成正常图片而定格。
            return 'no frame', 503
        return Response(jpg, mimetype='image/jpeg',
                        headers={'Cache-Control': 'no-store, no-cache, must-revalidate'})


    @flask_app.route('/api/snapshot', methods=['POST'])
    def snapshot():
        # 2026-11-26：截帧留档必须带识别框（force_annotate）。原来直接调
        # snapshot_jpeg() 靠 3 秒标注缓存，缓存过期时存下来的是无框图。
        jpg = app_state.vision.snapshot_jpeg(force_annotate=True)
        if not jpg:
            return jsonify({'ok': False, 'msg': '摄像头无画面'}), 400
        det = dict((app_state.vision.stats() or {}).get('detection') or {})
        boxes = det.get('boxes') or []
        tag = 'annot' if boxes else 'raw'
        name = 'shot_%s_%s.jpg' % (time.strftime('%Y%m%d_%H%M%S'), tag)
        with open(os.path.join(app_state.snap_dir, name), 'wb') as f:
            f.write(jpg)
        return jsonify({
            'ok': True, 'path': 'data/shots/' + name, 'boxes': len(boxes),
            'msg': ('已保存带框图 ' + name + '（' + str(len(boxes)) + ' 处目标）') if boxes
                   else ('已保存原图 ' + name + '（本帧未检出目标）'),
        })


    @flask_app.route('/api/capture', methods=['POST'])
    def capture_detect():
        jpg = app_state.vision.snapshot_jpeg(annotated=True)
        if not jpg:
            return jsonify({'ok': False, 'msg': '摄像头无画面（先点「开启摄像头」）'}), 400
        name = 'cap_%s.jpg' % time.strftime('%Y%m%d_%H%M%S')
        try:
            with open(os.path.join(app_state.snap_dir, name), 'wb') as f:
                f.write(jpg)
        except OSError as exc:
            return jsonify({'ok': False, 'msg': '照片保存失败：%s' % exc}), 500
        det = dict((app_state.vision.stats() or {}).get('detection') or {})
        per_class = det.get('per_class') or {}
        best = None
        if per_class:
            k = max(per_class, key=lambda x: per_class[x])
            best = {'key': k, 'count': per_class[k]}
            cn_map = det.get('class_names_cn')
            if isinstance(cn_map, dict) and cn_map.get(k):
                best['cn'] = cn_map[k]
        return jsonify({
            'ok': True, 'name': name, 'url': '/api/shots/' + name, 'bytes': len(jpg),
            'shot_ts': time.strftime('%H:%M:%S'), 'det': det, 'best': best,
            'msg': ('已拍照 · 检出 %d 类虫害' % len(per_class)) if per_class else '已拍照 · 本帧未检出虫害',
        })


    @flask_app.route('/api/vision/upload', methods=['POST'])
    def vision_upload():
        """上传本地图片做一次识别（网页【上传识别】按钮）。

        移植自 v4.0：入参 multipart 字段 `file`；返回结构与 /api/capture 同口径
        （name / url / shot_ts / det / best），前端拿到后可进定格大屏直接框选。
        原图落盘到 data/shots/，通过 /api/shots/<name> 回读，不动摄像头状态。
        """
        f = request.files.get('file')
        if f is None:
            return jsonify({'ok': False, 'msg': '请先选择要识别的图片文件'}), 400
        try:
            data = f.read()
        except Exception as exc:                      # noqa: BLE001
            return jsonify({'ok': False, 'msg': '读取上传文件失败：%s' % exc}), 400
        if not data:
            return jsonify({'ok': False, 'msg': '上传文件为空'}), 400
        det, err = app_state.vision.detect_jpeg(data)
        if err:
            return jsonify({'ok': False, 'msg': err}), 400
        name = 'up_%s.jpg' % time.strftime('%Y%m%d_%H%M%S')
        try:
            with open(os.path.join(app_state.snap_dir, name), 'wb') as fh:
                fh.write(data)
        except OSError as exc:
            return jsonify({'ok': False, 'msg': '原图保存失败：%s' % exc}), 500
        per_class = det.get('per_class') or {}
        best = None
        if per_class:
            k = max(per_class, key=lambda x: per_class[x])
            best = {'key': k, 'count': per_class[k]}
            cn_map = det.get('class_names_cn')
            if isinstance(cn_map, dict) and cn_map.get(k):
                best['cn'] = cn_map[k]
        return jsonify({
            'ok': True, 'name': name, 'url': '/api/shots/' + name, 'bytes': len(data),
            'shot_ts': time.strftime('%H:%M:%S'), 'det': det, 'best': best,
            'msg': ('已识别 · 检出 %d 类虫害' % len(per_class)) if per_class else '已识别 · 本图未检出虫害',
        })


    @flask_app.route('/api/vision/resume', methods=['POST'])
    def vision_resume():
        app_state.vision_hold_until = 0.0
        app_state.recompute()
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '已恢复：摄像头识别结果重新接管虫量与面积占比'})


    @flask_app.route('/api/camera/scan')
    def camera_scan():
        """枚举本机摄像头（含热插拔的 USB 外接），网页【切换镜头】按钮调用。

        2026-11-24：返回项多了 name / kind / kind_cn（内置 / USB 外接 / 红外），
        因为 cv2 index 本身不带设备名，网页没法自己分辨哪个是内置。
        """
        camdev.invalidate()          # 用户点「↻ 重扫」时要真的重新枚举，不吃 5 秒缓存
        found = app_state.vision.scan_indexes(4)
        return jsonify({'ok': True, 'cameras': found,
                        'current': app_state.vision.index,
                        'current_name': camdev.name_for(app_state.vision.index),
                        'current_kind': camdev.kind_for(app_state.vision.index)})


    @flask_app.route('/api/camera/switch', methods=['POST'])
    def camera_switch():
        """在内置摄像头 ↔ USB 外接摄像头之间切换（网页顶部「⇄ 换镜头」按钮）。

        与 /api/camera 的区别：那个按 index 切，调用方得自己知道 index 是几；
        这个按「类型」切，index 由后端扫描决定，切完写回 config.json。
        """
        body = request.get_json(silent=True) or {}
        target = str(body.get('target') or '').strip().lower()
        if target in ('builtin', 'internal', '内置', '自带'):
            target = 'builtin'
        elif target in ('usb', '外接', 'external'):
            target = 'usb'
        else:
            return jsonify({'ok': False,
                            'msg': 'target 只能是 builtin（电脑自带）或 usb（USB 外接）'}), 400

        # 2026-11-24：必须先停采集线程、等它释放 DSHOW 句柄，再扫描。
        # 原来顺序是「先 scan 再 stop/start」——两个线程同时开同一台设备，
        # OpenCV 抛原生 C++ 异常（cap.cpp:459 raised unknown C++ exception），
        # 整个后端进程直接死（实测 exit code 127，页面画面 503）。
        was_running = app_state.vision.running and not app_state.vision.paused
        cur_index, cur_online = app_state.vision.index, app_state.vision.online
        app_state.vision.stop(reason='切换摄像头（先释放设备）')
        time.sleep(0.5)              # 给驱动一点时间真正释放句柄
        camdev.invalidate()
        cams = app_state.vision.scan_indexes(4)
        label = camdev.kind_cn(target)
        want = [c for c in cams if c.get('kind') == target]
        if not want:
            hint = ('检查 USB 线是否插好、换个 USB 口再点一次 ↻ 重扫' if target == 'usb'
                    else '内置摄像头可能被系统禁用（设备故障码 22），需在设备管理器启用')
            if was_running:          # 没找到目标也得把原来的镜头恢复回来
                app_state.vision.start()
                app_state.push_state()
            return jsonify({'ok': False, 'msg': '没找到%s摄像头：%s' % (label, hint),
                            'cameras': cams}), 404

        # 同类可能不止一个（插了两个 USB 摄像头）→ 挑分辨率最高的
        want.sort(key=lambda c: (c.get('width') or 0) * (c.get('height') or 0), reverse=True)
        pick = want[0]
        pick_name = pick.get('name') or ('镜头 %d' % pick['index'])
        if pick['index'] == cur_index and cur_online:
            if was_running:
                app_state.vision.start()
                app_state.push_state()
            return jsonify({'ok': True, 'msg': '当前已经是%s：%s' % (label, pick_name),
                            'index': pick['index'], 'kind': target, 'changed': False})

        app_state.vision.index = pick['index']
        app_state.vision.start()
        cam = app_state.cfg.setdefault('camera', {})
        cam['index'] = pick['index']
        app_state.save_cfg()
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '已切到%s：%s' % (label, pick_name),
                        'index': pick['index'], 'kind': target, 'changed': True,
                        'online': app_state.vision.online})


    @flask_app.route('/api/camera', methods=['POST'])
    def camera_ctl():
        body = request.get_json(silent=True) or {}
        action = str(body.get('action') or '').lower()
        if action == 'stop':
            app_state.vision.stop(reason=body.get('reason') or '用户关闭')
            app_state.push_state()
            return jsonify({'ok': True, 'msg': '摄像头已关闭（USB 设备已释放）',
                            'paused': True, 'online': False})
        if body.get('index') is not None:
            try:
                new_index = int(body['index'])
            except (TypeError, ValueError):
                return jsonify({'ok': False, 'msg': '摄像头编号非法'}), 400
            app_state.vision.stop(reason='切换摄像头')
            app_state.vision.index = new_index
            app_state.vision.start()
            # 2026-11-24：切镜头必须持久化。Vision.index 原本只在内存里，重启后回落到
            # config.json 里的旧 index（演示时手切到 USB 外接，一重启就变回坏掉的内置 0）。
            # 注意：core/vision.py 的「热插拔自愈」故意不写这里——那是临时补位，
            # 不该把某个临时设备固化成默认镜头。
            cam = app_state.cfg.setdefault('camera', {})
            cam['index'] = new_index
            app_state.save_cfg()
            app_state.push_state()
            return jsonify({'ok': True, 'msg': '已切换摄像头 %d' % app_state.vision.index,
                            'paused': False})
        app_state.vision.start()
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '摄像头已启动（若被其它程序占用会显示离线）',
                        'paused': False, 'online': app_state.vision.online})


    @flask_app.route('/api/camera/quality', methods=['POST'])
    def camera_quality():
        """切换采集分辨率：高清(1280x720,慢) / 流畅(640x480,~16fps) / 自定义 width,height。
        会停→改分辨率→重开摄像头，并持久化到 config.json。"""
        body = request.get_json(silent=True) or {}
        mode = str(body.get('mode') or '').lower()
        presets = {
            'smooth': (640, 480, 82),
            'hd': (1280, 720, 78),
            'high': (1920, 1080, 75),
        }
        if mode in presets:
            w, h, q = presets[mode]
        else:
            try:
                w = int(body.get('width')); h = int(body.get('height'))
                q = int(body.get('quality', 82))
            except (TypeError, ValueError):
                return jsonify({'ok': False, 'msg': '需要 mode(smooth/hd/high) 或 width,height'}), 400
        was_running = app_state.vision.running and not app_state.vision.paused
        app_state.vision.stop(reason='切换分辨率')
        ok, msg = app_state.vision.set_resolution(w, h, q)
        if not ok:
            if was_running:
                app_state.vision.start()
            return jsonify({'ok': False, 'msg': msg}), 400
        # 持久化到 config.json（Vision 持有同一个 cfg 引用，改完直接 save）
        cam = app_state.cfg.setdefault('camera', {})
        cam['width'], cam['height'], cam['jpeg_quality'] = w, h, q
        app_state.save_cfg()
        if was_running:
            app_state.vision.start()
        app_state.push_state()
        # 2026-11-24：有些驱动（本机 ASUS FHD / usbvideo 就是）会直接忽略
        # CAP_PROP_FRAME_WIDTH/HEIGHT 的请求，永远吐原生 1920×1080。
        # 这里不能对用户谎报「已切换」——真实协商结果看 data/backend.log 的
        # [摄像头诊断] 行（会打印请求值与实际值）。
        return jsonify({'ok': True,
                        'msg': '已请求 %dx%d（若驱动锁定原生分辨率会自动回落，'
                               '实际值看后台日志的 [摄像头诊断]）' % (w, h),
                        'width': w, 'height': h, 'quality': q, 'online': app_state.vision.online})


    @flask_app.route('/api/vision/config', methods=['POST'])
    def vision_config():
        """运行时调整 YOLO 检测置信度 / IoU / 推理尺寸，并持久化。"""
        body = request.get_json(silent=True) or {}
        v = app_state.cfg.setdefault('vision', {})
        changed = {}
        if body.get('conf') is not None:
            try:
                v['conf'] = round(clamp(float(body['conf']), 0.05, 0.95), 2)
                changed['conf'] = v['conf']
            except (TypeError, ValueError):
                pass
        if body.get('iou') is not None:
            try:
                v['iou'] = round(clamp(float(body['iou']), 0.05, 0.95), 2)
                changed['iou'] = v['iou']
            except (TypeError, ValueError):
                pass
        if body.get('imgsz') is not None:
            try:
                v['imgsz'] = int(clamp(int(body['imgsz']), 320, 1536))
                changed['imgsz'] = v['imgsz']
            except (TypeError, ValueError):
                pass
        if not changed:
            return jsonify({'ok': False, 'msg': '没有可保存的检测参数'}), 400
        # Vision 持有的是同一个 cfg['vision'] 引用；显式 update 兼容未来替换
        app_state.vision.vis.update(changed)
        app_state.save_cfg()
        app_state.push_state()
        return jsonify({'ok': True, 'msg': '检测参数已保存', 'vision': changed})
