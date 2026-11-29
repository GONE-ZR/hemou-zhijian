# -*- coding: utf-8 -*-
"""数据区只读守卫：生成 data/ 的清单哈希与抽样内容哈希（只读，不写数据区）。

用途（对应指令包 三.8 / 十五.第三组）：
    整理前跑一次落盘到 docs/DATA_GUARD.txt，整理收尾再跑一次对账。
    清单哈希不一致 → 先看差异是否只有 mtime/权限位；内容哈希不一致 → 停工。

用法：
    python scripts/data_guard.py                       # 打印报告到 stdout
    python scripts/data_guard.py --note "整理前"        # 同上，带阶段说明
    python scripts/data_guard.py --note "整理前" -o docs/DATA_GUARD.txt
        # 直接由 Python 以 UTF-8 写文件（Windows 控制台默认 GBK，走管道会乱码）

判据说明（重要）：
    data/ 里 backend.log / gateway.log / link.log / *.db-wal / *.db-shm / server.pid
    由**正在运行的后台进程**持续写入，属于「动态文件」。
    它们不参与静态清单哈希，单独列出来只做存在性记录，
    否则每次对账都会因为应用正常写日志而假红。
"""
import argparse
import hashlib
import io
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'

# 运行中的应用会持续改写的文件（不参与静态哈希）
DYNAMIC_SUFFIXES = ('.log', '.db-wal', '.db-shm', '.pid')
DYNAMIC_NAMES = {'server.pid'}


def is_dynamic(rel_path):
    """判断是否为运行期动态写入文件。"""
    name = rel_path.rsplit('/', 1)[-1]
    if name in DYNAMIC_NAMES:
        return True
    return rel_path.endswith(DYNAMIC_SUFFIXES)


def sha256_file(path, chunk=1 << 20):
    """分块算文件内容 SHA-256（大文件也不吃内存）。"""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def collect():
    """遍历数据区，返回 [(相对路径, 字节数)]，按路径排序。"""
    items = []
    if not DATA_DIR.is_dir():
        return items
    for dirpath, _dirnames, filenames in os.walk(DATA_DIR):
        for fn in filenames:
            full = Path(dirpath) / fn
            rel = full.relative_to(BASE_DIR).as_posix()
            try:
                items.append((rel, full.stat().st_size))
            except OSError:
                items.append((rel, -1))
    items.sort()
    return items


def manifest_hash(items):
    """把「相对路径|大小」排序后取 SHA-256 —— 清单级哈希。"""
    h = hashlib.sha256()
    for rel, size in items:
        h.update(('%s|%d\n' % (rel, size)).encode('utf-8'))
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--note', default='', help='本次记录的阶段说明，例如「整理前」')
    ap.add_argument('-o', '--out', default='', help='输出文件路径（UTF-8 直写，避免控制台编码问题）')
    args = ap.parse_args()
    if args.out:
        # 由 Python 自己写文件：Windows 控制台默认 GBK，管道回流会乱码
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            code = _report(args.note)
        finally:
            sys.stdout = old
        with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(buf.getvalue())
        print('[OK] 已写入 %s（%d 行）' % (args.out, buf.getvalue().count('\n')))
        return code
    return _report(args.note)


def _report(note):

    if not DATA_DIR.is_dir():
        print('[FAIL] 数据区不存在: %s' % DATA_DIR)
        return 2

    items = collect()
    dynamic = [it for it in items if is_dynamic(it[0])]
    static = [it for it in items if not is_dynamic(it[0])]

    print('# 数据区只读守卫基线')
    print()
    if note:
        print('阶段: %s' % note)
    print('数据目录: %s' % DATA_DIR)
    print()
    print('## 一、总量')
    print()
    print('文件总数: %d（静态 %d / 动态 %d）' % (len(items), len(static), len(dynamic)))
    print('总字节: %d（%.2f MB）' % (sum(s for _r, s in items),
                                    sum(s for _r, s in items) / 1048576.0))
    print()
    print('## 二、哈希')
    print()
    print('全量清单哈希: %s' % manifest_hash(items))
    print('静态清单哈希: %s（对账判据）' % manifest_hash(static))
    print()
    print('## 三、抽样内容哈希（每个目录按路径取 3 个静态文件）')
    print()
    by_dir = {}
    for rel, _size in static:
        by_dir.setdefault(rel.rsplit('/', 1)[0] if '/' in rel else '.', []).append(rel)
    for d in sorted(by_dir):
        for rel in by_dir[d][:3]:
            print('%s  %s' % (sha256_file(BASE_DIR / rel), rel))
    print()
    print('## 四、动态文件（应用运行期会改写，不参与对账）')
    print()
    for rel, size in dynamic:
        print('%s  %d' % (rel, size))
    if not dynamic:
        print('(无)')
    print()
    print('## 五、静态文件清单')
    print()
    for rel, size in static:
        print('%d\t%s' % (size, rel))
    return 0


if __name__ == '__main__':
    sys.exit(main())
