"""routes_model.py 路由（整段搬移自 app.py::create_app 行 3209-3451）。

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

from flask import jsonify, request, send_from_directory

import app as _app


def register(flask_app, app_state):
    """把下列路由注册到 flask_app（搬移自 app.py::create_app）。"""
    BASE_DIR = _app.BASE_DIR
    _disk_meta = _app._disk_meta

    @flask_app.route('/api/dataset', methods=['GET', 'POST'])
    def dataset_ctl():
        if request.method == 'POST':
            body = request.get_json(silent=True) or {}
            keys = ('save_dir', 'auto_save', 'save_interval_s', 'min_conf', 'all_boxes',
                    'min_sharp', 'min_bright', 'dedup_hamming', 'class_conf', 'auto_save_empty',
                    'auto_save_bg_ratio')
            if not any(k in body for k in keys):
                # 2026-11-17：以前空 body 也会走一遍保存并回"已保存"，属误报（还白写一次配置）
                return jsonify({'ok': False,
                                'msg': '缺少参数：留样设置至少给一项'}), 400
            ok, msg = app_state.dataset_set(
                body.get('save_dir'), body.get('auto_save'), body.get('save_interval_s'),
                body.get('min_conf'), body.get('all_boxes'), body.get('min_sharp'),
                body.get('min_bright'), body.get('dedup_hamming'), body.get('class_conf'),
                body.get('auto_save_empty'), body.get('auto_save_bg_ratio'))
            return jsonify({'ok': ok, 'msg': msg}), (200 if ok else 400)
        ds = dict(app_state.dataset_cfg, count=app_state.ds_count,
                  **_disk_meta(app_state.dataset_cfg.get('save_dir')))
        return jsonify({'ok': True, 'dataset': ds})


    @flask_app.route('/api/dataset/samples')
    def dataset_samples():
        """列出留样图片（按时间倒序），带 metadata.jsonl 里的置信度/画质。"""
        try:
            limit = max(1, min(500, int(request.args.get('limit', 200))))
            offset = max(0, int(request.args.get('offset', 0)))
        except (TypeError, ValueError):
            limit, offset = 200, 0
        root = Path(app_state.dataset_cfg.get('save_dir') or BASE_DIR)
        img_dir, label_dir = root / 'images', root / 'labels'
        exts = ('.jpg', '.jpeg', '.png', '.bmp')
        meta = {}
        try:
            with open(root / 'metadata.jsonl', encoding='utf-8') as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                        if rec.get('file'):
                            meta[rec['file']] = rec
                    except ValueError:
                        continue
        except OSError:
            pass
        files = []
        try:
            files = sorted((p for p in img_dir.iterdir() if p.suffix.lower() in exts),
                           key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            files = []
        items = []
        for p in files:
            try:
                st = p.stat()
            except OSError:
                continue
            items.append({
                'name': p.name,
                'size_kb': round(st.st_size / 1024, 1),
                'mtime': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime)),
                'has_label': (label_dir / (p.stem + '.txt')).exists(),
                'meta': meta.get(p.name),
            })
        return jsonify({'ok': True, 'dir': str(root), 'total': len(items),
                        'items': items[offset:offset + limit]})


    @flask_app.route('/api/dataset/sample/<path:name>')
    def dataset_sample(name):
        root = Path(app_state.dataset_cfg.get('save_dir') or BASE_DIR)
        img_dir = root / 'images'
        safe = os.path.basename(name)
        if safe != name or Path(safe).suffix.lower() not in ('.jpg', '.jpeg', '.png', '.bmp'):
            return jsonify({'ok': False, 'msg': '文件名非法'}), 400
        return send_from_directory(str(img_dir), safe)


    @flask_app.route('/api/dataset/label/<path:name>')
    def dataset_label(name):
        """返回单张留样的标注框 + 类别名 + 置信度（供网页查看器画框）。"""
        root = Path(app_state.dataset_cfg.get('save_dir') or BASE_DIR)
        safe = os.path.basename(name)
        if safe != name or Path(safe).suffix.lower() not in ('.jpg', '.jpeg', '.png', '.bmp'):
            return jsonify({'ok': False, 'msg': '文件名非法'}), 400
        stem = Path(safe).stem
        names = app_state.vision.class_names or []
        meta = {}
        try:
            with open(root / 'metadata.jsonl', encoding='utf-8') as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if rec.get('file') == safe:
                        meta = rec
        except OSError:
            pass
        boxes = []
        # 优先用 metadata 里的逐框格式（新留样）
        for b in (meta.get('boxes') or []):
            try:
                cid = int(b.get('cls', 0))
                boxes.append({
                    'cls': cid,
                    'name': b.get('name') or (names[cid] if 0 <= cid < len(names) else str(cid)),
                    'conf': b.get('conf'),
                    'cx': float(b.get('cx', 0.5)), 'cy': float(b.get('cy', 0.5)),
                    'w': float(b.get('w', 0)), 'h': float(b.get('h', 0)),
                })
            except (TypeError, ValueError):
                continue
        if not boxes:
            # 兼容旧留样：直接读 YOLO txt（矩形或多边形）
            try:
                txt = (root / 'labels' / (stem + '.txt')).read_text(encoding='utf-8')
            except OSError:
                txt = ''
            max_conf = meta.get('max_conf')
            for line in txt.splitlines():
                p = line.split()
                if len(p) < 5:
                    continue
                try:
                    cid = int(float(p[0]))
                except ValueError:
                    continue
                cname = names[cid] if 0 <= cid < len(names) else str(cid)
                try:
                    if len(p) == 5:
                        cx, cy, bw, bh = [float(v) for v in p[1:5]]
                    else:
                        vals = [float(v) for v in p[1:]]
                        xs, ys = vals[0::2], vals[1::2]
                        x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
                        cx, cy, bw, bh = (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1
                except ValueError:
                    continue
                boxes.append({'cls': cid, 'name': cname, 'conf': max_conf,
                              'cx': cx, 'cy': cy, 'w': bw, 'h': bh})
        return jsonify({'ok': True, 'name': safe, 'meta': meta, 'boxes': boxes,
                        'max_conf': meta.get('max_conf')})


    @flask_app.route('/api/dataset/delete', methods=['POST'])
    def dataset_delete():
        """删除单张或多张留样：图片 + 同名标注 + metadata 行，全部限制在留样目录内。"""
        body = request.get_json(silent=True) or {}
        files = body.get('files')
        if not isinstance(files, list) or not files:
            return jsonify({'ok': False, 'msg': '缺少要删除的文件列表'}), 400
        root = Path(app_state.dataset_cfg.get('save_dir') or BASE_DIR)
        img_dir, label_dir = root / 'images', root / 'labels'
        deleted, failed = [], []
        for raw in files[:500]:
            name = os.path.basename(str(raw))
            if name != str(raw) or not name:
                failed.append(str(raw))
                continue
            img = img_dir / name
            if not img.exists():
                failed.append(name)
                continue
            try:
                img.unlink()
                lab = label_dir / (Path(name).stem + '.txt')
                if lab.exists():
                    lab.unlink()
                deleted.append(name)
            except OSError:
                failed.append(name)
        if deleted:
            # 同步清理 metadata.jsonl，避免删除后还显示旧记录
            mp = root / 'metadata.jsonl'
            if mp.exists():
                drop = set(deleted)
                kept = []
                try:
                    with open(mp, encoding='utf-8') as f:
                        for line in f:
                            try:
                                rec = json.loads(line)
                                if rec.get('file') not in drop:
                                    kept.append(line.rstrip('\n'))
                            except ValueError:
                                continue
                    tmp = mp.with_suffix('.tmp')
                    with open(tmp, 'w', encoding='utf-8') as f:
                        f.write('\n'.join(kept) + ('\n' if kept else ''))
                    tmp.replace(mp)
                except OSError:
                    pass
        try:
            app_state.ds_count = len([p for p in img_dir.iterdir()
                                      if p.suffix.lower() in ('.jpg', '.jpeg', '.png', '.bmp')])
        except OSError:
            app_state.ds_count = 0
        app_state.invalidate_ds_counts()
        app_state.push_state()
        msg = '已删除 %d 张' % len(deleted)
        if failed:
            msg += '，%d 张未找到或删除失败' % len(failed)
        return jsonify({'ok': True, 'deleted': deleted, 'failed': failed, 'msg': msg})


    @flask_app.route('/api/train', methods=['GET', 'POST'])
    def train_ctl():
        if request.method == 'POST':
            body = request.get_json(silent=True) or {}
            ok, msg, st = app_state.start_training(body.get('data_yaml'), body.get('epochs'),
                                                   body.get('imgsz'), body.get('base_model'),
                                                   body.get('split_mode'))
            return jsonify({'ok': ok, 'msg': msg, 'train': st}), (200 if ok else 400)
        return jsonify({'ok': True, 'train': app_state.train_state})


    @flask_app.route('/api/train/cancel', methods=['POST'])
    def train_cancel():
        """2026-11-17：训练可取消 —— 以前只能等 40~300 轮跑完，误点一次要卡几小时。"""
        if app_state.train_state.get('status') != 'training':
            return jsonify({'ok': False, 'code': 'NOT_TRAINING', 'msg': '当前没有在训练'}), 400
        app_state._train_cancel.set()
        return jsonify({'ok': True, 'msg': '已请求取消，本轮结束后停止'})


    @flask_app.route('/api/model/apply', methods=['POST'])
    def model_apply():
        body = request.get_json(silent=True) or {}
        ok, msg = app_state.apply_model(body.get('path'), bool(body.get('overwrite_best')))
        return jsonify({'ok': ok, 'msg': msg}), (200 if ok else 400)


    @flask_app.route('/api/model/versions')
    def model_versions_api():
        return jsonify({'ok': True, **app_state.model_versions()})


    @flask_app.route('/api/model/rollback', methods=['POST'])
    def model_rollback():
        """回滚到最近一次 apply_model 生成的 .bak_* 备份。"""
        mp = str((app_state.cfg.get('vision') or {}).get('model_path') or 'models/best.pt')
        best = Path(mp) if os.path.isabs(mp) else Path(BASE_DIR, mp)
        try:
            baks = sorted(best.parent.glob(best.name + '.bak_*'),
                          key=lambda p: p.stat().st_mtime, reverse=True)
        except Exception:
            baks = []
        if not baks:
            return jsonify({'ok': False, 'msg': '没有可回滚的模型备份（%s.bak_*）' % best.name}), 400
        ok, msg = app_state.apply_model(str(baks[0]), True)
        return jsonify({'ok': ok, 'msg': ('已回滚：' + msg) if ok else msg,
                        'backup': str(baks[0])}), (200 if ok else 400)
