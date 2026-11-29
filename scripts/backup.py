"""数据备份 / 查看备份。

用法：
    python scripts/backup.py                 # 备份到 data/backups/，保留最近 7 份
    python scripts/backup.py --assets        # 连抓拍图和训练留样一起备份
    python scripts/backup.py --list          # 只列出现有备份
    python scripts/backup.py --out D:\\bak   # 备份到指定目录

恢复：停止后台 -> 解压备份 zip -> 用其中的 data 内容覆盖项目的 data/ -> 启动。
"""
import argparse
import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from core import backup


def main():
    ap = argparse.ArgumentParser(description='禾眸智鉴数据备份')
    ap.add_argument('--data', default=str(BASE_DIR / 'data'), help='数据目录')
    ap.add_argument('--out', default=None, help='备份输出目录（默认 data/backups）')
    ap.add_argument('--keep', type=int, default=7, help='保留最近 N 份')
    ap.add_argument('--assets', action='store_true', help='同时备份 shots/ 和 samples/')
    ap.add_argument('--list', action='store_true', help='只列出备份，不创建')
    args = ap.parse_args()

    out_dir = os.path.abspath(args.out or os.path.join(args.data, 'backups'))

    if args.list:
        rows = backup.list_backups(out_dir)
        if not rows:
            print(f'暂无备份：{out_dir}')
            return 0
        for r in rows:
            print(f"{r['ts']}  {r['bytes'] / 1024.0:8.1f} KB  {r['path']}")
        return 0

    res = backup.create_backup(args.data, out_dir=out_dir,
                               keep=args.keep, with_assets=args.assets)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    print(f"备份完成：{res['path']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
