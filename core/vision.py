# -*- coding: utf-8 -*-
"""USB 摄像头采集 + 可选 YOLOv8 害虫检测。

- 采集线程：持续读帧、编码 JPEG（给 MJPEG 流）
- 推理线程：对最新帧做 YOLOv8 推理，把带框的结果画回画面（中文字体用 PIL）
- 计数口径：连续 N 帧检出的中位数（降低单帧抖动）
"""
import os
import threading
import time
from collections import deque

import cv2
import numpy as np

try:                                  # 允许以 core.vision 或顶层 vision 两种方式导入
    from . import camdev
except ImportError:                   # pragma: no cover
    import camdev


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


FONT_CANDIDATES = [
    r'C:\Windows\Fonts\msyh.ttc',
    r'C:\Windows\Fonts\simhei.ttf',
    r'C:\Windows\Fonts\simsun.ttc',
]

BOX_COLORS = [(238, 211, 34), (246, 92, 139), (86, 227, 159), (255, 179, 71)]


class Vision:
    def __init__(self, cam_cfg, vis_cfg, root, on_pest, log):
        self.cam = cam_cfg
        self.vis = vis_cfg
        self.root = root
        self.on_pest = on_pest
        self.log = log

        self.index = int(cam_cfg.get('index', 0))
        self._open_fails = 0      # 2026-11-23：热插拔自愈——连续打不开当前 index 时自动扫描切换
        self.width = int(cam_cfg.get('width', 1280))
        self.height = int(cam_cfg.get('height', 720))
        # 2026-11-24：实际出图尺寸单独存。self.width/height 始终是「用户目标值」，
        # 不再被硬件返回值覆盖（见 _cam_loop 里的棘轮修修）。
        self._actual_w = self.width
        self._actual_h = self.height
        self.fps_target = float(cam_cfg.get('fps', 15))
        self.quality = int(cam_cfg.get('jpeg_quality', 78))

        self.running = False
        self.online = False
        self.paused = False          # 用户主动关闭摄像头（区别于"打开失败"）
        self.paused_reason = ''
        self.detect_enabled = bool(vis_cfg.get('enabled', True))
        self.model = None
        self.model_error = ''
        self._model_loading = False
        self.class_names = []
        self.infer_ms = 0.0
        self.fps = 0.0

        self._cap = None
        self._lock = threading.Lock()
        # 2026-11-24：设备操作锁（不再用于保护帧缓存，只用于串行化摄像头硬件操作）。
        # 原因：OpenCV 的 DSHOW 后端在「扫描探测」与「采集线程重开」同时发生时，
        # 会抛原生 C++ 异常（cap.cpp:459 raised unknown C++ exception），
        # 直接带走整个 Python 进程（实测 exit code 127）。这种 C 层崩溃 try/except 无效，
        # 只能靠锁保证同一时刻只有一个线程碰设备。
        self._dev_lock = threading.Lock()
        self._raw_jpeg = None
        self._ann_jpeg = None
        self._ann_ts = 0.0
        self._frame = None
        self._frame_seq = 0
        self._infer_seq = -1
        self._stop = threading.Event()
        self._counts = deque(maxlen=int(vis_cfg.get('frames_for_count', 5)))
        self._class_counts = {}
        self._last_det = {}
        self._infer_started = False
        self._last_emit = 0.0
        self._placeholder = self._make_placeholder()
        # 数据集留样：开启后把"检出框那一帧"的原始 JPEG 缓存出来供后台存图
        self.capture_enabled = False
        self._det_jpeg = None
        # 2026-11-26：最近一次的像素框（供 /api/snapshot 截帧时现场标注）
        self._last_boxes_px = []

        # ── 人员/动物识别旁路（2026-11-21）：COCO 预训练模型独立低频推理，
        #    人→网页弹窗告警，动物→仅记录不告警。不进留样/决策链。──
        self.person_enabled = bool(vis_cfg.get('person_detect', True))
        self.coco_model = None
        self.coco_error = ''
        self._coco_loading = False
        self._person = {'ready': False, 'person_count': 0, 'person_conf': 0.0,
                        'animal_count': 0, 'animal_labels': {}, 'ts': None}
        self._person_seq = -1

    # ---------- 对外 ----------
    def start(self):
        if self.running:
            self.paused = False
            return
        self.paused = False
        self.paused_reason = ''
        self._stop.clear()
        self.running = True
        threading.Thread(target=self._cam_loop, name='cam', daemon=True).start()
        if self.detect_enabled:
            self._start_infer()

    def _start_infer(self):
        if self._infer_started:
            return
        self._infer_started = True
        threading.Thread(target=self._infer_loop, name='infer', daemon=True).start()
        if self.person_enabled:
            threading.Thread(target=self._person_loop, name='person', daemon=True).start()

    def stop(self, reason='用户关闭'):
        """停采集并释放 USB 设备；同时清掉缓存帧，避免界面继续显示"假实时"。"""
        self._stop.set()
        self.running = False
        self.paused = True
        self.paused_reason = reason
        time.sleep(0.2)
        self._infer_started = False
        with self._dev_lock:
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception as exc:
                    _log_swallowed(self, 'core/vision.py:160', exc)
                self._cap = None
        self.online = False
        self.fps = 0.0
        with self._lock:
            self._raw_jpeg = None
            self._ann_jpeg = None
            self._ann_ts = 0.0
            self._frame = None

    def set_detection(self, enabled):
        enabled = bool(enabled)
        was = self.detect_enabled
        self.detect_enabled = enabled
        if not enabled:
            # 2026-11-17：关检测必须"看得见" —— 原来只停推理，上一次的检出结果和
            # 标注帧还留着，画面继续挂旧框、虫量/面积/分级仍是旧值，看起来像没生效。
            with self._lock:
                self._last_det = {}
                self._ann_jpeg = None
                self._ann_ts = 0.0
                self._infer_seq = -1      # 重新开启时立刻对当前帧推理，不用等下一帧
            if was:
                self.log('害虫检测已关闭（画面保留，不再识别）')
        else:
            if was is False:
                self.log('害虫检测已恢复')
            if self.model is None and not self.model_error:
                threading.Thread(target=self._load_model, daemon=True).start()
            if self.running:
                self._start_infer()

    def set_resolution(self, width, height, quality=None):
        """运行时切换采集分辨率（高清 / 流畅）。会重启采集线程使新分辨率生效。

        返回 (ok, msg)。非阻塞：stop 后由调用方 start()；这里不自动 start，
        让调用方能在改完 index/resolution 后一次性 start，避免反复开关设备。
        """
        try:
            w, h = int(width), int(height)
        except (TypeError, ValueError):
            return False, '分辨率参数非法'
        if w < 160 or h < 120 or w > 3840 or h > 2160:
            return False, '分辨率超出范围（160x120 ~ 3840x2160）'
        self.width, self.height = w, h
        self.cam['width'], self.cam['height'] = w, h
        self._actual_w, self._actual_h = w, h
        if quality is not None:
            try:
                q = int(quality)
                if 30 <= q <= 100:
                    self.quality = q
                    self.cam['jpeg_quality'] = q
            except (TypeError, ValueError):
                pass
        # 更新占位图尺寸标注不强制（占位图是静态的），但必须清缓存避免显示旧分辨率帧
        with self._lock:
            self._raw_jpeg = None
            self._ann_jpeg = None
            self._ann_ts = 0.0
            self._frame = None
        return True, '采集分辨率已设为 %dx%d' % (w, h)

    def snapshot_jpeg(self, annotated=True, force_annotate=False):
        if self.paused:
            return self._placeholder
        with self._lock:
            if annotated and self._ann_jpeg and time.time() - self._ann_ts < 3.0:
                return self._ann_jpeg
            # 2026-11-23：采集已启动但暂无帧（热插拔拔出/刚接入未出帧）→ 返回 None，
            # 让 /api/frame.jpg 给前端 onerror，从而感知离线并自动重挂；
            # 只有用户主动关闭(paused)才回占位图。避免页面定格在旧帧/占位图。
            raw = self._raw_jpeg
        # 2026-11-26：/api/snapshot「截帧留档」必须带框。原来只靠上面那个 3 秒标注
        # 缓存，缓存过期时存下来的是无框图，报告/答辩里看不出识别结果。这里按需
        # 现场标一张，且**不写缓存**（避免和推流线程抢 _lock、把 /video 的帧顶掉）。
        if force_annotate and raw:
            return self._annotate_from_last(raw)
        return raw

    # ---------- 人员/动物识别旁路（2026-11-21） ----------
    _PERSON_CLASSES = {'person'}
    _ANIMAL_CLASSES = {'bird', 'cat', 'dog', 'horse', 'sheep', 'cow',
                       'elephant', 'bear', 'zebra', 'giraffe'}

    def _load_coco_model(self):
        if self.coco_model is not None or self._coco_loading:
            return
        self._coco_loading = True
        try:
            from ultralytics import YOLO
            path = self.vis.get('person_model', 'models/coco-seg.pt')
            if not os.path.isabs(path):
                path = os.path.join(self.root, path)
            if not os.path.exists(path):
                self.coco_error = '人员识别模型不存在: %s' % path
                self.log(self.coco_error)
                return
            t0 = time.time()
            self.coco_model = YOLO(path)
            self.log('人员识别模型已加载 %s（%.1fs）' % (os.path.basename(path), time.time() - t0))
            self.coco_error = ''
        except Exception as e:
            self.coco_error = '人员识别模型加载失败: %s' % e
            self.log(self.coco_error)
        finally:
            self._coco_loading = False

    def _person_loop(self):
        """独立低频旁路：人→弹窗告警，动物→仅记录。只做在场判断，不进留样/决策链。"""
        interval = float(self.vis.get('person_interval_s', 2.0))
        while not self._stop.is_set():
            if not (self.person_enabled and self.online):
                self._stop.wait(0.5)
                continue
            if self.coco_model is None and not self.coco_error:
                self._load_coco_model()
            if self.coco_model is None:
                self._stop.wait(1.0)
                continue
            with self._lock:
                frame = None if self._frame is None else self._frame.copy()
                seq = self._frame_seq
            if frame is None or seq == self._person_seq:
                self._stop.wait(0.2)
                continue
            self._person_seq = seq
            try:
                res = self.coco_model.predict(frame,
                                              conf=float(self.vis.get('person_conf', 0.45)),
                                              iou=0.5,
                                              imgsz=int(self.vis.get('person_imgsz', 640)),
                                              verbose=False)
            except Exception as e:
                self.coco_error = '人员识别推理失败: %s' % e
                self.log(self.coco_error)
                self._stop.wait(2.0)
                continue
            persons, animals, pconf = 0, {}, 0.0
            pboxes = []
            if res:
                names = res[0].names or {}
                for b in res[0].boxes:
                    cid = int(b.cls.item())
                    label = names.get(cid, str(cid)) if isinstance(names, dict) else str(cid)
                    if label in self._PERSON_CLASSES:
                        persons += 1
                        pconf = max(pconf, float(b.conf.item()))
                        try:
                            # 2026-11-24：存下人员框（不只是计数），给 _infer_loop 做重叠抑制
                            pboxes.append(tuple(float(v) for v in b.xyxy[0].tolist()))
                        except Exception as exc:
                            _log_swallowed(self, 'core/vision.py:312', exc)
                    elif label in self._ANIMAL_CLASSES:
                        animals[label] = animals.get(label, 0) + 1
            with self._lock:
                self._person_boxes = pboxes
                self._person = {
                    'ready': True,
                    'person_count': persons,
                    'person_conf': round(pconf, 3),
                    'animal_count': sum(animals.values()),
                    'animal_labels': animals,
                    'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                }
            self._stop.wait(interval)

    def person_stats(self):
        with self._lock:
            return dict(self._person)

    def stats(self):
        det = dict(self._last_det)
        det.update({
            'enabled': self.detect_enabled,
            'model_ready': self.model is not None,
            'model_error': self.model_error,
            'infer_ms': round(self.infer_ms, 1),
            'class_names': self.class_names,
        })
        return {
            'online': self.online,
            'running': self.running,
            'paused': self.paused,
            'paused_reason': self.paused_reason,
            'index': self.index,
            # 2026-11-24：设备名与类型，供网页顶部镜头控件显示 / 切换
            'name': camdev.name_for(self.index),
            'kind': camdev.kind_for(self.index),
            'fps': round(self.fps, 1),
            'width': self._actual_w, 'height': self._actual_h,
            # 2026-11-24：width/height 是「这一刻实际出图尺寸」，会被驱动强制改写
            # （内置 ASUS FHD 在 CAP_PROP_FRAME_WIDTH 设 640 时仍可能吐 1920）。
            # target_* 才是用户在 config.json 里选的目标分辨率，前端画质按钮
            # 必须按 target 判断模式，否则会显示「超清」却从「流畅」开始循环。
            'target_width': int(self.cam.get('width') or self.width),
            'target_height': int(self.cam.get('height') or self.height),
            'detection': det,
            # 人员/动物识别（2026-11-21）：人→网页弹窗，动物→仅记录
            'person': self.person_stats(),
            'person_enabled': self.person_enabled,
            'person_error': self.coco_error,
        }

    def latest_counts(self):
        return dict(self._last_det)

    def get_det_jpeg(self):
        """检出框那一帧的原始 JPEG（供数据集留样；与标注框严格同帧）。"""
        return self._det_jpeg

    def set_model(self, path):
        """迭代训练后热切换推理权重，不用重启后台。"""
        from ultralytics import YOLO
        m = YOLO(path)
        names = m.names
        cls = [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)
        with self._lock:
            self.model = m
            self.model_path = path
            self.class_names = cls
            self.model_error = ''
            self._infer_seq = -1      # 强制下一帧重新推理
            self._counts.clear()
        self.log('推理权重已热切换: %s（%d 类）' % (os.path.basename(path), len(cls)))

    # ---------- 摄像头 ----------
    def scan_indexes(self, max_index=4):
        """枚举本机可用的摄像头（含热插拔的 USB 外接）：逐个短暂打开读一帧。

        当前正在用的 index 不重新探测（DSHOW 同设备重复打开会失败），直接按在线状态返回。
        """
        # 2026-11-24：串行化设备操作，避免与采集线程 _open() 撞车导致原生崩溃
        if not self._dev_lock.acquire(timeout=15):
            self.log('[摄像头] 扫描超时（设备正被占用），本次跳过')
            return []
        try:
            return self._scan_locked(max_index)
        finally:
            self._dev_lock.release()

    def _scan_locked(self, max_index=4):
        found = []
        for i in range(0, max_index + 1):
            try:
                # 2026-11-24：只要采集线程还握着这个 index 的设备句柄，就不要再去探测。
                # 原来条件是 `i == self.index and self.online`，但刚重启／刚切镜头时
                # online 还是 False（还没出首帧），这时去重开同一台设备会 DSHOW 冲突，
                # 结果整个扫描返回空数组 —— 用户看到「没找到任何摄像头」但实际上好好的。
                held = (i == self.index) and (self.online or self._cap is not None)
                if held:
                    # 报实际出图尺寸而不是目标值：内置 ASUS FHD 驱动锁死 1920×1080，
                    # 若这里报 target(640×480)，下拉框就会把内置摄像头标成「640×480」与实际不符。
                    found.append({'index': i, 'width': int(self._actual_w),
                                  'height': int(self._actual_h)})
                    continue
                cap = cv2.VideoCapture(i, cv2.CAP_DSHOW)
                if not cap.isOpened():
                    cap.release()
                    cap = cv2.VideoCapture(i)
                ok, w, h = False, 0, 0
                if cap.isOpened():
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                    ok, _f = cap.read()
                    if ok and _f is not None:
                        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or self.width
                        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or self.height
                cap.release()
                if ok:
                    found.append({'index': i, 'width': w, 'height': h})
            except Exception:
                continue
        # 2026-11-24：给每个 index 配上真实设备名和类型（内置 / USB 外接 / 红外）。
        # 网页顶部「内置 ↔ USB」切换靠这个字段，不再用 index===0 硬猜。
        try:
            pinfo = {d['index']: d for d in camdev.list_devices()}
        except Exception:
            pinfo = {}
        for c in found:
            d = pinfo.get(c['index']) or {}
            c['name'] = d.get('name') or ''
            c['kind'] = d.get('kind') or 'unknown'
            c['kind_cn'] = camdev.kind_cn(c['kind'])
        return found

    def _open_with_order(self, mjpg_first=True):
        """按指定顺序设置 FOURCC / 分辨率。返回 (cap, backend, fourcc_set_ok) 或 None。

        顺序很重要：部分 DSHOW 驱动只认「先分辨率后 FOURCC」，
        另一些只认「先 FOURCC 后分辨率」，所以两种都要能试。
        """
        cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        backend = 'DSHOW'
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(self.index)
            backend = 'CAP_ANY'
        if not cap.isOpened():
            return None
        code = cv2.VideoWriter_fourcc(*'MJPG')
        if mjpg_first:
            ok = cap.set(cv2.CAP_PROP_FOURCC, code)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        else:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            ok = cap.set(cv2.CAP_PROP_FOURCC, code)
        cap.set(cv2.CAP_PROP_FPS, self.fps_target)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap, backend, ok

    @staticmethod
    def _fourcc_of(cap):
        """回读实际 FOURCC。读不到/垃圾值返回 ''，不可打印的返回 hex。"""
        try:
            f_int = int(cap.get(cv2.CAP_PROP_FOURCC))
        except Exception:
            return ''
        if not f_int:
            return ''
        printable = all(32 <= ((f_int >> (8 * k)) & 0xFF) < 127 for k in range(4))
        if not printable:
            return '0x%08X' % (f_int & 0xFFFFFFFF)
        return ''.join(chr((f_int >> (8 * k)) & 0xFF) for k in range(4))

    def _open(self):
        # 2026-11-24：MJPG 协商重试。很多 USB 摄像头的 DSHOW 驱动会「假装」接受
        # CAP_PROP_FOURCC(MJPG) —— set() 返回 True，实际仍走未压缩 YUY2。
        # 1080p30 的 YUY2 约 1000Mbps，USB2 口撑不住 → 帧率暴跌 + 驱动自动降分辨率。
        # 本机实测就是：请求MJPG=True 实际FOURCC=YUY2。
        # 对策：设完回读校验，不是 MJPG 就释放设备、换「先分辨率后 FOURCC」的顺序
        # 重开一次（部分驱动只认这个顺序）。两次都不行就照原样用，能用比「格式正确」重要。
        fp = self._open_with_order(True)
        if fp is None:
            return None
        cap, backend, ok_fourcc = fp
        if self._fourcc_of(cap).upper() != 'MJPG':
            try:
                cap.release()
            except Exception as exc:
                _log_swallowed(self, 'core/vision.py:502', exc)
            fp2 = self._open_with_order(False)
            if fp2 is not None:
                cap, backend, ok_fourcc = fp2
                self.log('[摄像头] MJPG 未协商成功，已换「先分辨率后 FOURCC」顺序重开设备'
                         '（实际 FOURCC=%s）' % (self._fourcc_of(cap) or '未知'))
        # 2026-11-24 诊断日志：以前 FOURCC 协商结果没人看，拔插后 MJPG 静默失败
        # （回退到未压缩 YUY2）并导致驱动降分辨率/降帧率，日志里完全看不出来。
        # 现在把「请求什么 / 实际给什么」一次打印清楚，下次拔插直接看这行就能定性。
        try:
            f_int = int(cap.get(cv2.CAP_PROP_FOURCC))
            # 2026-11-24：FOURCC 读不到时可能是 0 或垃圾值（实测遇到过 `}ë6ä`），
            # 直接转字符会输出乱码当结论。只有 4 个字节全可打印才当字符串用，
            # 否则一律显示 hex。
            printable = bool(f_int) and all(32 <= ((f_int >> (8 * k)) & 0xFF) < 127 for k in range(4))
            f_str = ''.join(chr((f_int >> (8 * k)) & 0xFF) for k in range(4)) if printable else ''
            f_disp = f_str or ('0x%08X' % (f_int & 0xFFFFFFFF))
            aw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            ah = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            af = float(cap.get(cv2.CAP_PROP_FPS))
            self.log('[摄像头诊断] index=%d 后端=%s 请求MJPG=%s 实际FOURCC=%s 协商=%dx%d@%.1ffps 目标=%dx%d@%.0ffps'
                     % (self.index, backend, ok_fourcc, f_disp,
                        aw, ah, af, self.width, self.height, self.fps_target))
            if f_str and f_str.upper() != 'MJPG':
                self.log('[摄像头] 警告：MJPG 未生效（实际 %s）。未压缩 YUY2 在 USB2 上带宽不够，'
                         '会出现帧率暴跌+驱动自动降分辨率' % f_str)
        except Exception as e:
            self.log('[摄像头诊断] 读取协商结果失败：%s' % e)
        return cap

    def _cam_loop(self):
        fail = 0
        t_last = time.time()
        frames = 0
        while not self._stop.is_set():
            if self._cap is None:
                # 2026-11-23 热插拔自愈：当前 index 连续 4 次（约 6 秒）打不开，
                # 说明设备被拔出或换口 → 自动扫描其它 index（USB 外接优先补位）
                self._open_fails += 1
                if self._open_fails >= 4:
                    others = [c for c in self.scan_indexes() if c['index'] != self.index]
                    if others:
                        self.log('摄像头 index=%d 连续打不开，自动切换到 index=%d（%dx%d）'
                                 % (self.index, others[0]['index'],
                                    others[0]['width'], others[0]['height']))
                        self.index = others[0]['index']
                    self._open_fails = 0
                with self._dev_lock:
                    self._cap = self._open()
                if self._cap is None:
                    self.online = False
                    self._stop.wait(1.5)
                    continue
                self._open_fails = 0
                w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or self.width
                h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or self.height
                # 2026-11-24 修棘轮：这里本来是 self.width, self.height = w, h，
                # 拿硬件实际值覆盖用户目标值。一旦驱动给过 1920×1080，下次 _open() 就
                # 永远拿 1080p 去协商，config.json 里写的 640×480 再也回不来（1080p 仅 2fps）。
                # 现在实际值只存 _actual_*，_open() 始终按 config 的目标值请求。
                self._actual_w, self._actual_h = w, h
                self.log('摄像头已打开 index=%d %dx%d（目标 %dx%d）'
                         % (self.index, w, h, self.width, self.height))
                if (w, h) != (self.width, self.height):
                    self.log('[摄像头] 驱动实际给 %dx%d，与目标 %dx%d 不一致；'
                             '目标值保持不变，下次协商仍按目标请求'
                             % (w, h, self.width, self.height))
            ok, frame = self._cap.read()
            if not ok or frame is None:
                fail += 1
                if fail >= 15:
                    self.online = False
                    try:
                        self._cap.release()
                    except Exception as exc:
                        _log_swallowed(self, 'core/vision.py:577', exc)
                    self._cap = None
                    fail = 0
                    # 2026-11-23：热插拔拔出后必须清缓存帧，否则 /api/frame.jpg 永远返回
                    # 最后一帧 → 页面定格不动。清空后前端 onerror/空帧能感知离线并重挂。
                    with self._lock:
                        self._raw_jpeg = None
                        self._ann_jpeg = None
                        self._ann_ts = 0.0
                        self._frame = None
                self._stop.wait(0.05)
                continue
            fail = 0
            self.online = True
            with self._lock:
                self._frame = frame
                self._frame_seq += 1
                ok2, buf = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.quality])
                if ok2:
                    self._raw_jpeg = buf.tobytes()
            frames += 1
            if time.time() - t_last >= 1.0:
                self.fps = frames / (time.time() - t_last)
                frames = 0
                t_last = time.time()

    # ---------- 推理 ----------
    def _load_model(self):
        if self.model is not None or self._model_loading:
            return
        self._model_loading = True
        path = self.vis.get('model_path', 'models/best.pt')
        if not os.path.isabs(path):
            path = os.path.join(self.root, path)
        if not os.path.exists(path):
            self.model_error = '模型文件不存在: %s' % path
            self.log(self.model_error)
            self._model_loading = False
            return
        try:
            from ultralytics import YOLO
            t0 = time.time()
            self.model = YOLO(path)
            self.model_path = path
            names = self.model.names
            self.class_names = [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)
            self.log('YOLO 模型已加载 %s（%d 类，%.1fs）' % (os.path.basename(path), len(self.class_names), time.time() - t0))
            self.model_error = ''
        except Exception as e:
            self.model_error = '模型加载失败: %s' % e
            self.log(self.model_error)
        finally:
            self._model_loading = False

    def detect_jpeg(self, data, conf=None, iou=None, imgsz=None):
        """对任意图片字节跑一次推理（网页【上传识别】用），返回 (det, err)。

        与摄像头环流完全解耦：不动 _frame / _last_det / 自留样状态，
        det 口径与 _infer_loop 一致（boxes 为 [cid, cx, cy, w, h] 归一化）。
        """
        import numpy as np
        if self.model is None and not self.model_error:
            self._load_model()
        if self.model is None:
            return None, (self.model_error or '模型未加载')
        frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            return None, '图片解码失败（不是有效图片文件）'
        t0 = time.time()
        try:
            res = self.model.predict(
                frame,
                conf=float(conf if conf is not None else self.vis.get('conf', 0.7)),
                iou=float(iou if iou is not None else self.vis.get('iou', 0.45)),
                imgsz=int(imgsz if imgsz is not None else self.vis.get('imgsz', 960)),
                verbose=False)
        except Exception as e:                       # noqa: BLE001
            return None, '推理失败: %s' % e
        infer_ms = round((time.time() - t0) * 1000.0, 1)
        H, W = frame.shape[:2]
        raw, per_class = [], {}
        segments, class_area = [], {}
        area_pct = None
        if res:
            r = res[0]
            names = r.names or {}
            for b in r.boxes:
                x1, y1, x2, y2 = [float(v) for v in b.xyxy[0].tolist()]
                cid = int(b.cls.item())
                label = names.get(cid, str(cid)) if isinstance(names, dict) else str(cid)
                raw.append((x1, y1, x2, y2, label, float(b.conf.item()), cid))
                per_class[label] = per_class.get(label, 0) + 1
            masks = getattr(r, 'masks', None)
            xyn = getattr(masks, 'xyn', None) if masks is not None else None
            if xyn:
                for i, poly in enumerate(xyn):
                    if poly is None or len(poly) < 3 or i >= len(raw):
                        continue
                    cid, label = raw[i][6], raw[i][4]
                    coords = ' '.join('%.5f %.5f' % (float(px), float(py)) for px, py in poly)
                    segments.append('%d %s' % (cid, coords))
                    a = 0.0
                    for j in range(len(poly)):
                        px1, py1 = poly[j]
                        px2, py2 = poly[(j + 1) % len(poly)]
                        a += float(px1) * float(py2) - float(px2) * float(py1)
                    class_area[label] = class_area.get(label, 0.0) + abs(a) / 2.0
            data_masks = getattr(masks, 'data', None) if masks is not None else None
            if data_masks is not None and data_masks.numel():
                denom = float(data_masks.shape[1] * data_masks.shape[2])
                if denom > 0:
                    area_pct = float(data_masks.sum().item()) / denom * 100.0
        area_source = 'mask'
        if not class_area and raw:
            area_source = 'box'
            denom = float(W * H) or 1.0
            for (x1, y1, x2, y2, label, _c, _cid) in raw:
                class_area[label] = class_area.get(label, 0.0) + \
                    max(0.0, x2 - x1) * max(0.0, y2 - y1) / denom
            if area_pct is None:
                area_pct = sum(class_area.values()) * 100.0
        elif not raw:
            area_source = 'mask' if area_pct is not None else 'none'
        det = {
            'max_conf': round(max([c for *_r, c, _i in raw]), 3) if raw else 0.0,
            'total': float(len(raw)),
            'per_class': per_class,
            'count_low': float(len(raw)),
            'count_high': float(len(raw)),
            'area_pct': None if area_pct is None else round(area_pct, 2),
            'per_class_area': {k: round(v * 100.0, 2) for k, v in class_area.items()},
            'area_source': area_source,
            'conf': float(self.vis.get('conf', 0.7)),
            'infer_ms': infer_ms,
            'enabled': True,
            'source': 'upload',
            'boxes': [[cid,
                       round((x1 + x2) / 2 / W, 5), round((y1 + y2) / 2 / H, 5),
                       round((x2 - x1) / W, 5), round((y2 - y1) / H, 5)]
                      for (x1, y1, x2, y2, _lb, _cf, cid) in raw],
            'confs': [round(float(cf), 3) for (_x1, _y1, _x2, _y2, _lb, cf, _cid) in raw],
            'box_classes': [int(cid) for (_x1, _y1, _x2, _y2, _lb, _cf, cid) in raw],
            'class_names': list(self.class_names or []),
            'segments': segments,
        }
        return det, None

    def _infer_loop(self):
        if self.model is None and not self.model_error:
            self._load_model()
        while not self.running and not self._stop.is_set():
            time.sleep(0.3)
        while not self._stop.is_set():
            if not self.detect_enabled or self.model is None:
                time.sleep(0.3)
                continue
            with self._lock:
                frame = None if self._frame is None else self._frame.copy()
                seq = self._frame_seq
            if frame is None or seq == self._infer_seq:
                time.sleep(0.02)
                continue
            self._infer_seq = seq
            t0 = time.time()
            try:
                res = self.model.predict(frame, conf=float(self.vis.get('conf', 0.7)),
                                         iou=float(self.vis.get('iou', 0.45)),
                                         imgsz=int(self.vis.get('imgsz', 960)), verbose=False)
            except Exception as e:
                self.model_error = '推理失败: %s' % e
                self.log(self.model_error)
                time.sleep(1.0)
                continue
            self.infer_ms = (time.time() - t0) * 1000.0

            boxes = []
            per_class = {}
            area_pct = None
            if res:
                r = res[0]
                names = r.names or {}
                for b in r.boxes:
                    x1, y1, x2, y2 = [float(v) for v in b.xyxy[0].tolist()]
                    cid = int(b.cls.item())
                    conf = float(b.conf.item())
                    label = names.get(cid, str(cid)) if isinstance(names, dict) else str(cid)
                    boxes.append((x1, y1, x2, y2, label, conf, cid))
                    per_class[label] = per_class.get(label, 0) + 1

                # 2026-11-24 人员重叠抑制（治「人脸被认成虫子」）
                # 这个 15 类检测器是封闭集合，没有「人/背景」这个类别，人脸进画面时
                # 只能硬凑一个最像的虫（实测 wireworm 65%、aphids 33%）。
                # 策略：只丢弃「框内 ≥60% 面积落在人身上」的检出；
                #       虫在叶上、人在画面边缘时重叠很小，不受影响。
                # 注意：本机 best.pt 是 detect 模型（masks 为 None），不影响下方分割多边形映射。
                try:
                    pboxes = list(self._person_boxes or [])
                except Exception:
                    pboxes = []
                # 2026-11-24：抑制开关与参数可从 config.json 的 vision 段调
                #   vision.person_suppress       默认 true
                #   vision.person_suppress_ratio 默认 0.85（重叠≥此值才丢）
                #   vision.person_suppress_max   默认 0.75（person 框占画面超过这个比例就不参与抑制）
                # 最后一条是实测血泪：用户手举手机展示虫照时，身体占满画面，
                # person 框几乎盖住整帧，导致真虫子也被丢。
                sup_on = bool(self.vis.get('person_suppress', True))
                sup_ratio = float(self.vis.get('person_suppress_ratio', 0.85))
                sup_max = float(self.vis.get('person_suppress_max', 0.75))
                if sup_on and pboxes and boxes:
                    try:
                        fh, fw = frame.shape[:2]
                        farea = max(1.0, float(fw) * float(fh))
                    except Exception:
                        farea = 0.0
                    # 丢掉「人占满画面」的那几个框，它们没资格做抑制
                    if farea:
                        pboxes = [pb for pb in pboxes
                                  if ((pb[2] - pb[0]) * (pb[3] - pb[1]) / farea) <= sup_max]
                if pboxes and boxes:
                    kept, dropped = [], 0
                    for bx in boxes:
                        bx1, by1, bx2, by2 = bx[0], bx[1], bx[2], bx[3]
                        barea = max(1.0, (bx2 - bx1) * (by2 - by1))
                        hit = False
                        for pb in pboxes:
                            px1, py1, px2, py2 = pb[0], pb[1], pb[2], pb[3]
                            ix1, iy1 = max(bx1, px1), max(by1, py1)
                            ix2, iy2 = min(bx2, px2), min(by2, py2)
                            if ix2 > ix1 and iy2 > iy1:
                                if (ix2 - ix1) * (iy2 - iy1) / barea >= sup_ratio:
                                    hit = True
                                    break
                        if hit:
                            dropped += 1
                        else:
                            kept.append(bx)
                    if dropped:
                        boxes = kept
                        per_class = {}
                        for bx in boxes:
                            per_class[bx[4]] = per_class.get(bx[4], 0) + 1
                        # 2026-11-24：原来每帧一条，10 分钟刷 2 万行；改成 10 秒汇总一次
                        _now = time.time()
                        self._sup_log_n = getattr(self, '_sup_log_n', 0) + dropped
                        if _now - getattr(self, '_sup_log_ts', 0.0) >= 10.0:
                            self.log('[视觉] 人员重叠抑制：近 10 秒丢弃 %d 个落在人体上的误检框'
                                     % self._sup_log_n)
                            self._sup_log_n = 0
                            self._sup_log_ts = _now
                # 分割模型：掩码像素占画面的比例 → 定量分级（方案书"面积占比"口径）
                try:
                    masks = getattr(r, 'masks', None)
                    data = getattr(masks, 'data', None) if masks is not None else None
                    if data is not None and data.numel():
                        covered = float(data.sum().item())
                        denom = float(data.shape[1] * data.shape[2])
                        if denom > 0:
                            area_pct = covered / denom * 100.0
                except Exception:
                    area_pct = None

                # 分割多边形（归一化）：与 boxes 同序，留样时直接写进 labels/*.txt；
                # 同时按类别累加多边形面积（鞋带公式）→ 分流定级的"病害面积占比"数据源
                det_segments = []
                det_class_area = {}
                try:
                    xyn = getattr(masks, 'xyn', None) if masks is not None else None
                    if xyn:
                        for i, poly in enumerate(xyn):
                            if poly is None or len(poly) < 3 or i >= len(boxes):
                                continue
                            cid = boxes[i][6]
                            label = boxes[i][4]
                            coords = ' '.join('%.5f %.5f' % (float(px), float(py)) for px, py in poly)
                            det_segments.append('%d %s' % (cid, coords))
                            a = 0.0
                            for j in range(len(poly)):
                                px1, py1 = poly[j]
                                px2, py2 = poly[(j + 1) % len(poly)]
                                a += float(px1) * float(py2) - float(px2) * float(py1)
                            det_class_area[label] = det_class_area.get(label, 0.0) + abs(a) / 2.0
                except Exception:
                    det_segments = []
                    det_class_area = {}

                # 降级：换成纯检测模型（无 masks）时，per_class_area 会全为空，
                # 病害面积 / 分流定级就断了。这里按检测框面积估算，并在 det 里标明口径。
                area_source = 'mask'
                if not det_class_area and boxes:
                    area_source = 'box'
                    fh, fw = frame.shape[:2]
                    denom = float(fw * fh) or 1.0
                    for (x1, y1, x2, y2, label, _conf, _cid) in boxes:
                        det_class_area[label] = det_class_area.get(label, 0.0) \
                            + max(0.0, (x2 - x1)) * max(0.0, (y2 - y1)) / denom
                    if area_pct is None:
                        area_pct = sum(det_class_area.values()) * 100.0
                elif not boxes:
                    area_source = 'mask' if area_pct is not None else 'none'

            self._counts.append(len(boxes))
            total = float(np.median(list(self._counts))) if self._counts else 0.0
            spread = float(self.vis.get('interval_spread', 0.25)) or 0.25
            # YOLO 归一化框（cx cy w h + 类别号）：自动留样时直接当标注写 labels/*.txt
            H, W = frame.shape[:2]
            det_boxes = [[cid,
                          round((x1 + x2) / 2 / W, 5), round((y1 + y2) / 2 / H, 5),
                          round((x2 - x1) / W, 5), round((y2 - y1) / H, 5)]
                         for (x1, y1, x2, y2, _label, _conf, cid) in boxes]
            det_confs = [round(float(cf), 3) for (_x1, _y1, _x2, _y2, _lb, cf, _cid) in boxes]
            det_box_classes = [int(cid) for (_x1, _y1, _x2, _y2, _lb, _cf, cid) in boxes]
            # 2026-11-17：记录本帧最高置信度 —— 自动留样据此设置门槛，
            # 避免把低置信误报（例如镜头对着室内也报"玉米螟 0.5"）写成训练正样本
            try:
                max_conf = round(max(float(c) for *_r, c, _cid in
                                     ((x1, y1, x2, y2, lb, cf, cid) for (x1, y1, x2, y2, lb, cf, cid) in boxes)), 3) if boxes else 0.0
            except (TypeError, ValueError):
                max_conf = 0.0
            det = {
                'max_conf': max_conf,
                'total': round(total, 1),
                'per_class': per_class,
                'count_low': round(max(0.0, total * (1 - spread)), 1),
                'count_high': round(total * (1 + spread), 1),
                'area_pct': None if area_pct is None else round(area_pct, 2),
                'per_class_area': {k: round(v * 100.0, 2) for k, v in det_class_area.items()},
                'area_source': area_source,
                'conf': float(self.vis.get('conf', 0.7)),
                'boxes': det_boxes,
                'confs': det_confs,
                'box_classes': det_box_classes,
                'class_names': list(self.class_names or []),
                'segments': det_segments,
            }
            self._last_det = det
            self._last_boxes_px = boxes          # 2026-11-26：像素框，供截帧现场标注
            self._class_counts = per_class
            # 自动留样开启且有检出时，缓存与标注同帧的原始 JPEG
            if self.capture_enabled and boxes:
                okj, bufj = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.quality])
                if okj:
                    self._det_jpeg = bufj.tobytes()

            now = time.time()
            if now - self._last_emit >= 1.5:
                self._last_emit = now
                try:
                    self.on_pest(det)
                except Exception as e:
                    self.log('虫量回调失败: %s' % e)

            ann = self._annotate(frame, boxes)
            with self._lock:
                self._ann_jpeg = ann
                self._ann_ts = time.time()

    # ---------- 画框 ----------
    def _annotate_from_last(self, raw_jpeg):
        """用当前帧 + 最近一次的像素框现场标一张（只给 /api/snapshot 截帧留档用）。

        缓存过期（>3s）时 _ann_jpeg 不可用，但截帧是人为点击，等一次标注完全可接受
        （decode + draw 实测几毫秒）。没有框就原样返回，存下来文件名标 _raw。
        """
        boxes = getattr(self, '_last_boxes_px', None) or []
        if not boxes:
            return raw_jpeg
        try:
            arr = np.frombuffer(raw_jpeg, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if frame is None:
                return raw_jpeg
            return self._annotate(frame, boxes)
        except Exception as exc:                      # noqa: BLE001
            self.log('截帧现场标注失败: %s' % exc)
            return raw_jpeg

    def _annotate(self, frame, boxes):
        try:
            from PIL import Image, ImageDraw, ImageFont
            img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            draw = ImageDraw.Draw(img)
            font = None
            for p in FONT_CANDIDATES:
                if os.path.exists(p):
                    try:
                        font = ImageFont.truetype(p, max(16, int(frame.shape[1] / 56)))
                        break
                    except Exception:
                        continue
            if font is None:
                font = ImageFont.load_default()
            for i, (x1, y1, x2, y2, label, conf, _cid) in enumerate(boxes):
                color = tuple(BOX_COLORS[i % len(BOX_COLORS)][::-1])
                draw.rectangle([x1, y1, x2, y2], outline=color, width=3)
                txt = '%s %.2f' % (label, conf)
                try:
                    tb = draw.textbbox((0, 0), txt, font=font)
                    tw, th = tb[2] - tb[0], tb[3] - tb[1]
                except Exception:
                    tw, th = 12 * len(txt), 16
                ty = max(0, y1 - th - 8)
                draw.rectangle([x1, ty, x1 + tw + 12, ty + th + 8], fill=color)
                draw.text((x1 + 6, ty + 3), txt, fill=(8, 10, 14), font=font)
            out = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        except Exception:
            out = frame
            for (x1, y1, x2, y2, _label, _conf, _cid) in boxes:
                cv2.rectangle(out, (int(x1), int(y1)), (int(x2), int(y2)), (238, 211, 34), 2)
        ok, buf = cv2.imencode('.jpg', out, [int(cv2.IMWRITE_JPEG_QUALITY), self.quality])
        return buf.tobytes() if ok else self._raw_jpeg

    # ---------- 占位画面 ----------
    def _make_placeholder(self):
        img = np.zeros((720, 1280, 3), dtype=np.uint8)
        img[:] = (12, 10, 8)
        cv2.putText(img, 'CAMERA OFFLINE', (420, 360), cv2.FONT_HERSHEY_SIMPLEX, 1.6,
                    (120, 120, 120), 3, cv2.LINE_AA)
        cv2.putText(img, 'check USB camera / index in config.json', (400, 410),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (90, 90, 90), 2, cv2.LINE_AA)
        ok, buf = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
        return buf.tobytes() if ok else b''
