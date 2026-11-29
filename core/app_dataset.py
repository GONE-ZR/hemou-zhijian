"""DatasetMixin —— class App 的方法分片（整段搬移自 app.py，方法体逐字未改）。

搬移纪律（指令包 8.4）：
- 方法体 token 级未变，只有「所在类」从 App 变成 DatasetMixin；
- 模块级 `from app import ...` 只取 app.py 中定义于 `class App:` 之前的名字，
  而 app.py 是在 `class App:` 之前才 import 本模块 —— 因此不会踩循环导入；
- 依赖的属性（self.store / self.cfg / self.lock ...）仍由 App.__init__ 建立，
  mixin 只负责方法，不负责初始化。
"""

import json
import os
import time
from pathlib import Path

from app import (
    BASE_DIR,
    _dhash_bytes,
    _dhash_file,
    _hamming,
    _img_quality,
    clamp,
    norm_user_path,
)


class DatasetMixin:
    """DatasetMixin 方法分片（对应 app.py::class App 的 5 个方法）。"""

    def dataset_set(self, save_dir=None, auto_save=None, save_interval_s=None, min_conf=None,
                    all_boxes=None, min_sharp=None, min_bright=None,
                    dedup_hamming=None, class_conf=None, auto_save_empty=None, bg_ratio=None):
        """用户选择留样位置（C 盘 / D 盘任意绝对路径）与开关、间隔，并持久化。"""
        ds = self.dataset_cfg
        if save_dir is not None and str(save_dir).strip():
            d = norm_user_path(save_dir)
            if not d:
                return False, '路径不合法：不能包含 .. 或为空'
            drive = os.path.splitdrive(d)[0]
            if not drive or not os.path.exists(drive + os.sep):
                return False, '盘符不存在或不可用：%s' % (drive or d)
            root = Path(d)
            try:
                (root / 'images').mkdir(parents=True, exist_ok=True)
                (root / 'labels').mkdir(parents=True, exist_ok=True)
            except OSError as e:
                return False, '目录无法创建/不可写：%s' % e
            ds['save_dir'] = d
            self._last_ds_save = 0.0
        if auto_save is not None:
            ds['auto_save'] = bool(auto_save)
            self.vision.capture_enabled = bool(auto_save)
        if auto_save_empty is not None:
            ds['auto_save_empty'] = bool(auto_save_empty)
        if bg_ratio is not None:
            try:
                ds['auto_save_bg_ratio'] = round(clamp(float(bg_ratio), 0.0, 0.5), 3)
            except (TypeError, ValueError):
                pass
        if min_conf is not None:
            try:
                ds['auto_save_min_conf'] = round(clamp(float(min_conf), 0.1, 0.95), 2)
            except (TypeError, ValueError):
                pass
        if all_boxes is not None:
            ds['auto_save_all_boxes'] = bool(all_boxes)
        if min_sharp is not None:
            try:
                ds['auto_save_min_sharp'] = round(clamp(float(min_sharp), 0.0, 500.0), 1)
            except (TypeError, ValueError):
                pass
        if min_bright is not None:
            try:
                ds['auto_save_min_bright'] = round(clamp(float(min_bright), 0.0, 255.0), 1)
            except (TypeError, ValueError):
                pass
        if dedup_hamming is not None:
            try:
                ds['auto_save_dedup_hamming'] = int(clamp(int(dedup_hamming), 0, 20))
            except (TypeError, ValueError):
                pass
        if class_conf is not None:
            try:
                if isinstance(class_conf, str):
                    class_conf = json.loads(class_conf or '{}')
                if isinstance(class_conf, dict):
                    clean = {}
                    for k, v in class_conf.items():
                        clean[str(k)] = round(clamp(float(v), 0.1, 0.99), 2)
                    ds['auto_save_class_conf'] = clean
            except (TypeError, ValueError, json.JSONDecodeError):
                pass
        if save_interval_s is not None:
            try:
                ds['save_interval_s'] = int(clamp(int(save_interval_s), 2, 3600))
            except (TypeError, ValueError):
                pass
        self.save_cfg()
        # 目录变更后重数样本
        try:
            img_dir = Path(ds['save_dir'], 'images')
            self.ds_count = len([f for f in img_dir.iterdir()
                                 if f.suffix.lower() in ('.jpg', '.jpeg', '.png')])
        except OSError:
            self.ds_count = 0
        return True, '已保存：留样到 %s（%s，间隔 %d 秒）' % (
            ds['save_dir'], '自动留样开' if ds['auto_save'] else '自动留样关', ds['save_interval_s'])


    def _dataset_ratio_counts(self):
        """返回 (病虫图数, 背景图数)；5 秒缓存，避免每帧扫目录。"""
        now = time.time()
        cache = getattr(self, '_ds_ratio_cache', None)
        if cache and now - cache[0] < 5.0:
            return cache[1], cache[2]
        pos = bg = 0
        try:
            root = Path(self.dataset_cfg.get('save_dir') or BASE_DIR)
            img_dir, lab_dir = root / 'images', root / 'labels'
            for p in img_dir.iterdir():
                if p.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.bmp'):
                    continue
                lab = lab_dir / (p.stem + '.txt')
                try:
                    body = lab.read_text(encoding='utf-8').strip() if lab.exists() else ''
                except OSError:
                    body = ''
                if body:
                    pos += 1
                else:
                    bg += 1
        except OSError:
            pass
        self._ds_ratio_cache = (now, pos, bg)
        return pos, bg


    def invalidate_ds_counts(self):
        self._ds_ratio_cache = None


    def autosave_sample(self, det):
        """识别到病虫（检出框非空）→ 按间隔把同帧原图 + YOLO 标注落盘。"""
        ds = self.dataset_cfg
        if not ds.get('auto_save'):
            return
        has_boxes = float(det.get('total') or 0) > 0 and bool(det.get('boxes'))
        # 2026-11-24：没检出时，只有开关打开才存空背景
        if not has_boxes and not ds.get('auto_save_empty'):
            return
        # 2026-11-24：按 8:2 比例限背景（默认 20%）；病虫图 8 张 → 最多 2 张背景
        if not has_boxes:
            ratio = float(ds.get('auto_save_bg_ratio', 0.2) or 0)
            pos_n, bg_n = self._dataset_ratio_counts()
            if bg_n >= int(round(pos_n * ratio)):
                return
        # 2026-11-17：置信度门槛 —— 低于阈值的检出多半是误报，存进去就是污染训练集
        min_conf = float(ds.get('auto_save_min_conf', 0.55) or 0)
        if has_boxes and float(det.get('max_conf') or 0) < min_conf:
            return
        # 2026-11-22：严格模式 —— 所有框都要达到各自门槛（可按类别覆盖）
        class_conf = ds.get('auto_save_class_conf') or {}
        confs = det.get('confs') or []
        classes = det.get('box_classes') or []
        if ds.get('auto_save_all_boxes') and confs:
            names = self.vision.class_names or []
            for cid, cf in zip(classes, confs):
                cname = names[cid] if isinstance(cid, int) and 0 <= cid < len(names) else str(cid)
                thr = float(class_conf.get(cname, class_conf.get(str(cid), min_conf)))
                if float(cf) < thr:
                    return
        now = time.time()
        if now - self._last_ds_save < float(ds.get('save_interval_s', 10) or 10):
            return
        jpg = self.vision.get_det_jpeg()
        if not jpg and not has_boxes:
            # 空背景没有“检出帧”，直接取当前原始帧
            jpg = self.vision.snapshot_jpeg(annotated=False)
        if not jpg:
            return
        # 画质过滤：过糊/过暗的帧对训练没价值
        q = _img_quality(jpg)
        if q:
            sharp, bright = q
            if sharp < float(ds.get('auto_save_min_sharp', 40.0) or 0):
                return
            if bright < float(ds.get('auto_save_min_bright', 35.0) or 0):
                return
        # 感知哈希去重：与最近 300 张太像就不存
        ihash = _dhash_bytes(jpg)
        dedup = int(ds.get('auto_save_dedup_hamming', 0) or 0)
        if ihash is not None and dedup > 0:
            if any(_hamming(ihash, h) <= dedup for h in self._ds_recent_hashes):
                return
        self._last_ds_save = now      # 无论成败都顺延，避免每帧刷错误日志
        try:
            root = Path(ds['save_dir'])
            stem = time.strftime('auto_%Y%m%d_%H%M%S')
            (root / 'images').mkdir(parents=True, exist_ok=True)
            (root / 'labels').mkdir(parents=True, exist_ok=True)
            (root / 'images' / (stem + '.jpg')).write_bytes(jpg)
            # 分割模型 → 存掩码多边形（分割训练要 9+ 坐标的 polygon 标注，矩形框会解析失败）；
            # 检测模型（无掩码）→ 退回矩形框
            segs = det.get('segments') or []
            if not has_boxes:
                label = ''                      # 空标注 = YOLO 背景图
            elif segs:
                label = '\n'.join(segs) + '\n'
            else:
                label = '\n'.join('%d %s %s %s %s' % tuple(b) for b in det['boxes']) + '\n'
            (root / 'labels' / (stem + '.txt')).write_text(label, encoding='utf-8')
            # 留样元数据：后续可按置信度/类别/画质筛选，不用重新推理
            # 2026-11-24：补逐框元数据（类别/置信度/归一化框），供网页“查看标注”直接画框
            _names = self.vision.class_names or []
            _confs = det.get('confs') or []
            box_meta = []
            for _i, _b in enumerate(det.get('boxes') or []):
                try:
                    _cid = int(_b[0])
                    box_meta.append({
                        'cls': _cid,
                        'name': _names[_cid] if 0 <= _cid < len(_names) else str(_cid),
                        'conf': float(_confs[_i]) if _i < len(_confs) else None,
                        'cx': float(_b[1]), 'cy': float(_b[2]),
                        'w': float(_b[3]), 'h': float(_b[4]),
                    })
                except (TypeError, ValueError, IndexError):
                    continue
            meta = {
                'file': stem + '.jpg',
                'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                'max_conf': det.get('max_conf'),
                'boxes': box_meta,
                'classes': det.get('per_class') or {},
                'sharp': round(q[0], 1) if q else None,
                'bright': round(q[1], 1) if q else None,
                'hash': ('%016x' % ihash) if ihash is not None else None,
            }
            with open(root / 'metadata.jsonl', 'a', encoding='utf-8') as f:
                f.write(json.dumps(meta, ensure_ascii=False) + '\n')
            if ihash is not None:
                self._ds_recent_hashes.append(ihash)
            self.ds_count += 1
            self.invalidate_ds_counts()
            self.log('自动留样: %s.jpg（%s → %s）'
                     % (stem, '空背景' if not has_boxes else ('%d 个%s' % (
                         len(segs) or len(det['boxes']), '多边形' if segs else '框')),
                        ds['save_dir']))
        except Exception as e:
            self.log('自动留样失败（请检查保存路径）: %s' % e)


    def _make_dataset_yaml(self, ds_dir, base_model, split_mode='date'):
        """生成 dataset.yaml：8:2 划分 train/val（用清单文件，不复制图片）。

        2026-11-17 修三个实质问题：
        ① 以前 train 和 val 指向同一目录 —— 验证集=训练集，mAP 虚高，指标完全不可信；
        ② 自动留样每 10 秒一帧，近重复样本极多，训练容易过拟合到同一画面；
        ③ 没有任何类别/样本量校验，样本太少时训练出来必然废掉。
        """
        try:
            import random

            from ultralytics import YOLO
            names = YOLO(base_model).names
            if isinstance(names, dict):
                names = {int(k): v for k, v in names.items()}

            root = Path(ds_dir)
            img_dir, lbl_dir = root / 'images', root / 'labels'
            exts = ('.jpg', '.jpeg', '.png', '.bmp')
            imgs = sorted(p for p in img_dir.glob('*') if p.suffix.lower() in exts) if img_dir.exists() else []
            if not imgs:
                self.log('留样目录没有图片：%s' % img_dir)
                return None

            # ① 感知哈希去重：与已保留图片太像就跳过（比文件大小稳）
            dedup_thr = int(self.dataset_cfg.get('auto_save_dedup_hamming', 5) or 0)
            picked, seen_hashes, skipped = [], [], 0
            for p in imgs:
                h = _dhash_file(p)
                if dedup_thr > 0 and h is not None:
                    if any(_hamming(h, prev) <= dedup_thr for prev in seen_hashes):
                        skipped += 1
                        continue
                picked.append(p)
                if h is not None:
                    seen_hashes.append(h)

            # ② 类别统计（只统计有标签的图），样本过少的类别会在日志里告警
            per_class = {}
            with_label = []
            for p in picked:
                lab = lbl_dir / (p.stem + '.txt')
                if not lab.exists():
                    continue
                try:
                    ids = {int(ln.split()[0]) for ln in lab.read_text(encoding='utf-8').splitlines()
                           if ln.strip()}
                except (ValueError, IndexError, OSError):
                    continue
                # 2026-11-24：空标注 = 背景图，也算有效样本（治误报）
                with_label.append(p)
                for cid in ids:
                    per_class[cid] = per_class.get(cid, 0) + 1
            if len(with_label) < 20:
                self.log('有效标注样本仅 %d 张（<20），本次仍尝试训练但效果无法保证' % len(with_label))
            thin = [c for c, n in per_class.items() if n < 5]
            if thin:
                self.log('类别样本偏少（<5 张）：%s' % ', '.join(
                    '%s(%d)' % (names.get(c, c), per_class[c]) for c in thin))

            # ③ 8:2 划分：默认按时间（新样本→验证集），避免连续帧泄漏
            if str(split_mode).lower() == 'date':
                try:
                    ordered = sorted(with_label, key=lambda p: p.stat().st_mtime)
                except OSError:
                    ordered = list(with_label)
            else:
                ordered = list(with_label)
                random.Random(42).shuffle(ordered)
            n_val = max(1, int(len(ordered) * 0.2)) if len(ordered) > 1 else 0
            val, train = (ordered[-n_val:], ordered[:-n_val]) if n_val else ([], ordered)
            if not train:
                train = val or ordered
            (root / 'train.txt').write_text('\n'.join(str(p) for p in train), encoding='utf-8')
            (root / 'val.txt').write_text('\n'.join(str(p) for p in (val or train)), encoding='utf-8')

            lines = ['path: %s' % ds_dir, 'train: train.txt', 'val: val.txt', 'names:']
            for k in sorted(names):
                lines.append('  %d: %s' % (k, names[k]))
            yml = root / 'dataset.yaml'
            yml.write_text('\n'.join(lines) + '\n', encoding='utf-8')

            self._dataset_summary = {
                'total': len(imgs), 'used': len(with_label), 'dedup_skipped': skipped,
                'train': len(train), 'val': len(val or train), 'per_class': per_class,
            }
            self.log('已生成 %s：可用 %d 张（去重跳过 %d）→ train %d / val %d，%d 类（%s 划分）'
                     % (yml, len(with_label), skipped, len(train), len(val or train), len(names),
                        '按时间' if str(split_mode).lower() == 'date' else '随机'))
            return str(yml)
        except Exception as e:
            self.log('生成 dataset.yaml 失败: %s' % e)
            return None
