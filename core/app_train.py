"""TrainMixin —— class App 的方法分片（整段搬移自 app.py，方法体逐字未改）。

搬移纪律（指令包 8.4）：
- 方法体 token 级未变，只有「所在类」从 App 变成 TrainMixin；
- 模块级 `from app import ...` 只取 app.py 中定义于 `class App:` 之前的名字，
  而 app.py 是在 `class App:` 之前才 import 本模块 —— 因此不会踩循环导入；
- 依赖的属性（self.store / self.cfg / self.lock ...）仍由 App.__init__ 建立，
  mixin 只负责方法，不负责初始化。
"""

import json
import os
import shutil
import threading
import time
from pathlib import Path

from app import BASE_DIR, clamp, norm_user_path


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


class TrainMixin:
    """TrainMixin 方法分片（对应 app.py::class App 的 6 个方法）。"""

    def start_training(self, data_yaml, epochs, imgsz, base_model=None, split_mode=None):
        """用留样库（或用户指定数据集）迭代训练 YOLOv8。"""
        if self.train_state.get('status') == 'training':
            return False, '已有训练在进行中，请等它结束', None
        try:
            epochs = int(clamp(int(epochs or 40), 1, 300))
        except (TypeError, ValueError):
            epochs = 40
        try:
            imgsz = int(clamp(int(imgsz or 960), 320, 1536))
        except (TypeError, ValueError):
            imgsz = 960
        base = (base_model or getattr(self.vision, 'model_path', None)
                or os.path.join(BASE_DIR, self.cfg['vision'].get('model_path', 'models/best.pt')))
        _ultra = {'yolov8n.pt', 'yolov8s.pt', 'yolov8m.pt', 'yolov8l.pt', 'yolov8x.pt',
                  'yolo11n.pt', 'yolo11s.pt', 'yolo11m.pt', 'yolo11l.pt', 'yolo11x.pt'}
        if not os.path.exists(base) and os.path.basename(str(base)).lower() not in _ultra:
            return False, ('基础权重不存在：%s（先放好 models/best.pt，或选 yolov8n/s/m）'
                           % base), None

        data_yaml = norm_user_path(data_yaml) or ''
        if not data_yaml or os.path.basename(data_yaml).lower() == 'auto':
            n = self.ds_count
            if n < 20:
                return False, ('自动留样库只有 %d 张（至少 20 张）。请先打开自动留样积累样本，'
                               '或在上方填写已有数据集的 data.yaml 路径' % n), None
            data_yaml = self._make_dataset_yaml(self.dataset_cfg['save_dir'], base,
                                                split_mode or 'date')
            if not data_yaml:
                return False, '生成 dataset.yaml 失败，详见后台日志', None
        if not os.path.exists(data_yaml):
            return False, 'data.yaml 不存在：%s' % data_yaml, None

        self._train_cancel.clear()
        self.train_state.update({
            'status': 'training', 'msg': '启动中…', 'epoch': 0, 'epochs': epochs,
            'map50': None, 'loss': None,
            'imgsz': imgsz, 'data_yaml': data_yaml, 'base_model': base, 'best_pt': None,
            'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'finished': None,
        })
        threading.Thread(target=self._train_loop, args=(data_yaml, epochs, imgsz, base),
                         name='train', daemon=True).start()
        self.log('迭代训练启动: data=%s epochs=%d imgsz=%d base=%s' % (data_yaml, epochs, imgsz, base))
        return True, '训练已启动（%d 轮 · imgsz %d）' % (epochs, imgsz), dict(self.train_state)


    def _archive_trained_weight(self, best_path):
        """训练完成后把 best.pt 复制到 models/trained/，形成可复用版本库。"""
        try:
            src = Path(best_path)
            dst_dir = Path(BASE_DIR, 'models', 'trained')
            dst_dir.mkdir(parents=True, exist_ok=True)
            ts = time.strftime('%Y%m%d_%H%M%S')
            map50 = self.train_state.get('map50')
            suffix = ('_map%.3f' % float(map50)).replace('.', '') if map50 is not None else ''
            dst = dst_dir / ('corn_%s%s.pt' % (ts, suffix))
            shutil.copy2(src, dst)
            meta = {
                'name': dst.name,
                'created': time.strftime('%Y-%m-%d %H:%M:%S'),
                'source': str(src),
                'map50': map50,
                'map5095': self.train_state.get('map5095'),
                'epochs': self.train_state.get('epochs'),
                'imgsz': self.train_state.get('imgsz'),
                'base_model': self.train_state.get('base_model'),
                'data_yaml': self.train_state.get('data_yaml'),
                'classes': self.vision.class_names,
            }
            dst.with_suffix('.json').write_text(
                json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
            return str(dst)
        except Exception as e:
            self.log('训练权重归档失败（仍保留 runs 路径）：%s' % e)
            return None


    def model_versions(self):
        """列出 models/trained/ 下已归档的训练权重（新→旧）。"""
        root = Path(BASE_DIR, 'models', 'trained')
        items = []
        try:
            files = list(root.glob('*.pt'))
        except OSError:
            files = []
        for p in files:
            try:
                st = p.stat()
            except OSError:
                continue
            meta = {}
            j = p.with_suffix('.json')
            if j.exists():
                try:
                    meta = json.loads(j.read_text(encoding='utf-8'))
                except (ValueError, OSError):
                    meta = {}
            items.append({
                'name': p.name,
                'path': str(p),
                'size_mb': round(st.st_size / 1048576, 2),
                'mtime': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime)),
                'meta': meta,
            })
        items.sort(key=lambda x: x['mtime'], reverse=True)
        return {'dir': str(root), 'items': items}


    def _train_loop(self, data_yaml, epochs, imgsz, base_model):
        try:
            from ultralytics import YOLO

            def _on_epoch(trainer):
                if self._train_cancel.is_set():
                    # ultralytics 没有公开的停止接口，回调抛异常是最直接的终止方式
                    raise RuntimeError('__TRAIN_CANCELLED__')
                try:
                    self.train_state['epoch'] = int(trainer.epoch) + 1
                    metrics = getattr(trainer, 'metrics', None) or {}
                    try:
                        self.train_state['map50'] = round(float(metrics.get('metrics/mAP50(B)')), 4)
                        self.train_state['map5095'] = round(float(metrics.get('metrics/mAP50-95(B)')), 4)
                    except (TypeError, ValueError, AttributeError):
                        pass
                    try:
                        li = getattr(trainer, 'loss_items', None)
                        if li is not None and len(li):
                            self.train_state['loss'] = round(float(sum(float(x) for x in li)), 4)
                    except (TypeError, ValueError):
                        pass
                    self.train_state['msg'] = '第 %d/%d 轮 · mAP50 %s' % (
                        trainer.epoch + 1, trainer.epochs,
                        ('%.3f' % self.train_state['map50']) if self.train_state.get('map50') is not None else '--')
                except RuntimeError:
                    raise
                except Exception as exc:
                    _log_swallowed(None, 'core/app_train.py:187', exc)

            def _on_end(trainer):
                try:
                    best = Path(str(trainer.save_dir), 'weights', 'best.pt')
                    if best.exists():
                        self.train_state['best_pt'] = str(best)
                except Exception as exc:
                    _log_swallowed(None, 'core/app_train.py:195', exc)

            model = YOLO(base_model)
            model.add_callback('on_train_epoch_end', _on_epoch)
            model.add_callback('on_train_end', _on_end)
            train_kwargs = dict(
                data=data_yaml, epochs=epochs, imgsz=imgsz, exist_ok=True,
                project=str(Path(self.dataset_cfg.get('save_dir') or BASE_DIR, 'runs')),
                workers=0,          # Windows 数据加载子进程常炸，固定 0
            )
            try:
                results = model.train(**train_kwargs)
            except Exception as e:
                # 16G 内存笔记本常见：页面文件太小(1455) / CUDA OOM → 自动降级 CPU 重训
                msg_s = str(e)
                if 'CUDA' in msg_s or 'out of memory' in msg_s.lower() or '1455' in msg_s:
                    self.log('GPU/内存不足（%s），改用 CPU 重试训练（慢很多）' % msg_s[:80])
                    self.train_state['msg'] = 'GPU/内存不足，已改用 CPU 训练（慢很多）…'
                    model = YOLO(base_model)
                    model.add_callback('on_train_epoch_end', _on_epoch)
                    model.add_callback('on_train_end', _on_end)
                    results = model.train(device='cpu', **train_kwargs)
                else:
                    raise
            best = None
            save_dir = getattr(results, 'save_dir', None)
            if save_dir and Path(str(save_dir), 'weights', 'best.pt').exists():
                best = str(Path(str(save_dir), 'weights', 'best.pt'))
            runs_best = best or self.train_state.get('best_pt')
            archived = self._archive_trained_weight(runs_best) \
                if (runs_best and os.path.exists(runs_best)) else None
            stable = archived or runs_best
            self.train_state.update({
                'status': 'done',
                'msg': ('训练完成，权重已归档：%s' % stable) if archived
                       else ('训练完成，新权重：%s' % (runs_best or '见 runs 目录')),
                'best_pt': stable,
                'runs_best_pt': runs_best,
                'finished': time.strftime('%Y-%m-%d %H:%M:%S'),
            })
            self.log('迭代训练完成: %s' % self.train_state['best_pt'])
            self.push_state()
        except Exception as e:
            if '__TRAIN_CANCELLED__' in str(e) or self._train_cancel.is_set():
                self.train_state.update({
                    'status': 'cancelled', 'msg': '训练已取消（可用当前 best.pt 或重新训练）',
                    'finished': time.strftime('%Y-%m-%d %H:%M:%S'),
                })
                self.log('迭代训练已取消（第 %s 轮）' % self.train_state.get('epoch'))
            else:
                self.train_state.update({
                    'status': 'error', 'msg': '训练失败：%s' % e,
                    'finished': time.strftime('%Y-%m-%d %H:%M:%S'),
                })
                self.log('迭代训练失败: %s' % e)
            self.push_state()


    def _restore_model_override(self):
        """2026-11-23：启动时恢复上次热切换的推理权重（data/model.json）。"""
        try:
            with open(self.MODEL_JSON_PATH, encoding='utf-8') as f:
                p = (json.load(f) or {}).get('path')
        except Exception:
            return
        if not p or not os.path.exists(p):
            return
        try:
            self.vision.set_model(p)
            self.log('已恢复上次使用的推理权重：%s' % p)
        except Exception as e:
            self.log('恢复上次权重失败（沿用默认 best.pt）：%s' % e)


    def apply_model(self, path, overwrite_best=False):
        """把训练产出的新权重热切换为推理模型（可选覆盖 models/best.pt，自动备份）。"""
        p = norm_user_path(path)
        if not p or not os.path.exists(p):
            # 2026-11-23：只填文件名（如 best.pt）时自动到 models/ 目录下找，不再误报不存在
            cand = os.path.join(BASE_DIR, 'models', os.path.basename(p)) if p else None
            if cand and os.path.exists(cand):
                p = cand
            else:
                return False, ('权重文件不存在：%s（提示：权重默认在 models/ 目录下，'
                               '可直接填文件名如 best.pt，或填 models/best.pt）' % (p or '--'))
        try:
            self.vision.set_model(p)
        except Exception as e:
            return False, '权重加载失败：%s' % e
        # 2026-11-23：记录当前权重路径，重启后自动恢复（否则退回默认 models/best.pt）
        try:
            os.makedirs(os.path.dirname(self.MODEL_JSON_PATH), exist_ok=True)
            with open(self.MODEL_JSON_PATH, 'w', encoding='utf-8') as f:
                json.dump({'path': p, 'ts': time.strftime('%Y-%m-%d %H:%M:%S')},
                          f, ensure_ascii=False)
        except Exception as exc:
            _log_swallowed(self, 'core/app_train.py:291', exc)
        msg = '已热切换推理权重：%s' % p
        if overwrite_best:
            best = Path(BASE_DIR, self.cfg['vision'].get('model_path', 'models/best.pt'))
            try:
                best.parent.mkdir(parents=True, exist_ok=True)
                if best.exists():
                    shutil.copy(best, str(best) + '.bak_%s' % time.strftime('%Y%m%d_%H%M%S'))
                shutil.copy(p, best)
                msg += '；旧 best.pt 已备份并覆盖'
            except Exception as e:
                msg += '；覆盖 best.pt 失败：%s' % e
        self.log(msg)
        self.push_state()
        return True, msg
