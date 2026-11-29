"""冒烟：数据备份（SQLite 在线备份 + JSON + 保留策略）。"""
import json
import os
import sqlite3
import sys
import tempfile
import zipfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE_DIR)

from core import backup

FAILS = []


def ck(name, cond, detail=''):
    print(f"{'[PASS]' if cond else '[FAIL]'}  {name}  {detail}")
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix='hemou_backup_')
    data = os.path.join(tmp, 'data')
    os.makedirs(data)

    db = os.path.join(data, 'hemou.db')
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)')
    conn.execute('INSERT INTO t(v) VALUES (?)', ('hello',))
    conn.commit()
    conn.close()

    with open(os.path.join(data, 'custody.json'), 'w', encoding='utf-8') as f:
        json.dump({'on': True}, f)

    res = backup.create_backup(data, keep=2)
    ck('备份文件存在', os.path.isfile(res['path']), res['path'])
    with zipfile.ZipFile(res['path']) as z:
        names = set(z.namelist())
    ck('包含数据库', 'hemou.db' in names)
    ck('包含 JSON 状态', 'custody.json' in names)

    # 连续创建多份，验证只保留 keep 份（时间戳含毫秒，不会互相覆盖）
    for _ in range(3):
        backup.create_backup(data, keep=2)
    rows = backup.list_backups(os.path.join(data, 'backups'))
    ck('保留策略生效', len(rows) == 2, f'count={len(rows)}')

    print(f"== 结论：{'PASS' if not FAILS else 'FAIL ' + ', '.join(FAILS)} ==")
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(main())
