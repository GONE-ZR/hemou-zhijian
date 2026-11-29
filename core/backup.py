"""数据备份：SQLite 在线备份 + JSON 状态，可选带上抓拍与留样。

设计原则：
- 用 sqlite3 的 backup API，不直接复制 .db 文件，避免 WAL 里未落盘的数据丢失；
- 备份产物是单个 zip，默认放在 data/backups/，按时间戳命名；
- 默认只备份数据库和 JSON 状态（体积小、每次启动可自动做）；
  抓拍图和训练留样用 `--assets` 显式开启；
- 保留最近 N 份，自动清理更早的备份。
"""
import os
import shutil
import sqlite3
import time

BACKUP_PREFIX = 'hemou-backup-'
DEFAULT_KEEP = 7
DEFAULT_INTERVAL_H = 24


def _stamp():
    """秒级时间戳 + 毫秒，避免同一秒内连续备份互相覆盖。"""
    return time.strftime('%Y%m%d-%H%M%S') + f'-{int(time.time() * 1000) % 1000:03d}'


def _sqlite_backup(src_path, dst_path):
    """在线备份 SQLite（包含 WAL 中已提交但未 checkpoint 的数据）。"""
    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(dst_path)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()


def prune(out_dir, keep=DEFAULT_KEEP):
    """只保留最近 keep 份备份（按文件名时间戳排序）。"""
    if keep <= 0:
        return []
    names = sorted(
        n for n in os.listdir(out_dir)
        if n.startswith(BACKUP_PREFIX) and n.endswith('.zip')
    )
    removed = []
    for name in names[:-keep]:
        try:
            os.remove(os.path.join(out_dir, name))
            removed.append(name)
        except OSError:
            pass
    return removed


def list_backups(out_dir):
    """返回备份列表（新的在前），供 CLI / 运维查看。"""
    if not os.path.isdir(out_dir):
        return []
    rows = []
    for name in os.listdir(out_dir):
        if not (name.startswith(BACKUP_PREFIX) and name.endswith('.zip')):
            continue
        p = os.path.join(out_dir, name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        rows.append({'name': name, 'path': p, 'bytes': st.st_size,
                     'ts': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime))})
    rows.sort(key=lambda r: r['name'], reverse=True)
    return rows


def create_backup(data_dir, out_dir=None, keep=DEFAULT_KEEP, with_assets=False):
    """创建一份备份并返回 {path, files, ts}。"""
    data_dir = os.path.abspath(data_dir)
    if not os.path.isdir(data_dir):
        raise FileNotFoundError(f'数据目录不存在：{data_dir}')

    out_dir = os.path.abspath(out_dir or os.path.join(data_dir, 'backups'))
    os.makedirs(out_dir, exist_ok=True)

    stamp = _stamp()
    tmp_dir = os.path.join(out_dir, f'.tmp-{stamp}')
    os.makedirs(tmp_dir)

    copied = []
    try:
        db = os.path.join(data_dir, 'hemou.db')
        if os.path.isfile(db):
            _sqlite_backup(db, os.path.join(tmp_dir, 'hemou.db'))
            copied.append('hemou.db')

        # JSON 状态：custody / model / autopilot / canvas 等
        for name in sorted(os.listdir(data_dir)):
            p = os.path.join(data_dir, name)
            if os.path.isfile(p) and name.endswith('.json'):
                shutil.copy2(p, os.path.join(tmp_dir, name))
                copied.append(name)

        if with_assets:
            for sub in ('shots', 'samples'):
                src = os.path.join(data_dir, sub)
                if os.path.isdir(src):
                    shutil.copytree(src, os.path.join(tmp_dir, sub))
                    copied.append(sub + '/')

        base = os.path.join(out_dir, f'{BACKUP_PREFIX}{stamp}')
        zip_path = shutil.make_archive(base, 'zip', tmp_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    prune(out_dir, keep=keep)
    return {'path': zip_path, 'files': copied, 'ts': stamp}


def last_backup(out_dir):
    rows = list_backups(out_dir)
    return rows[0] if rows else None


def auto_backup_if_due(data_dir, interval_h=DEFAULT_INTERVAL_H, keep=DEFAULT_KEEP, logger=None):
    """距离上次备份超过 interval_h 小时就备份一次；否则返回 None。

    启动时调用即可，不额外起线程，也不阻塞太久（默认不含图片资产）。
    """
    data_dir = os.path.abspath(data_dir)
    out_dir = os.path.join(data_dir, 'backups')
    last = last_backup(out_dir)
    if last:
        age_h = (time.time() - os.stat(last['path']).st_mtime) / 3600.0
        if age_h < float(interval_h):
            return None
    if not os.path.isfile(os.path.join(data_dir, 'hemou.db')):
        return None
    try:
        res = create_backup(data_dir, out_dir=out_dir, keep=keep, with_assets=False)
        if logger:
            logger(f"[备份] 已自动备份：{res['path']}（{len(res['files'])} 个文件）")
        return res
    except Exception as exc:                                   # noqa: BLE001
        if logger:
            logger(f'[备份] 自动备份失败：{exc}')
        return None
