"""冒烟：SQLite schema 版本与老库迁移。

验证三件事：
1. 新库启动后 user_version == SCHEMA_VERSION；
2. 老库（无版本、缺列）启动时先备份、再补列、最后写版本；
3. 迁移不丢历史数据。
"""
import os
import sqlite3
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE_DIR)

from core.store import Store
from core.version import SCHEMA_VERSION

FAILS = []


def ck(name, cond, detail=''):
    print(f"{'[PASS]' if cond else '[FAIL]'}  {name}  {detail}")
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix='hemou_schema_')

    # --- 新库 ---
    fresh = os.path.join(tmp, 'fresh.db')
    st = Store(fresh)
    ck('新库版本正确', st.schema_version() == SCHEMA_VERSION, str(st.schema_version()))
    st.close()

    # --- 老库：user_version=0，sensor 只有三列 ---
    old = os.path.join(tmp, 'old.db')
    conn = sqlite3.connect(old)
    conn.execute('CREATE TABLE sensor (id INTEGER PRIMARY KEY AUTOINCREMENT, '
                 'ts TEXT NOT NULL, temp REAL)')
    conn.execute('INSERT INTO sensor(ts, temp) VALUES(?, ?)', ('2026-01-01 00:00:00', 25.5))
    conn.commit()
    conn.close()

    st_old = Store(old)
    ck('老库升级后版本正确', st_old.schema_version() == SCHEMA_VERSION)
    ck('升级前已备份', bool(st_old.migration_backup) and os.path.isfile(st_old.migration_backup),
       st_old.migration_backup or '')
    cols = {r[1] for r in st_old._conn.execute('PRAGMA table_info(sensor)')}
    ck('缺失列已补', {'soil_temp', 'co2', 'soil_source'} <= cols)
    tables = {r[0] for r in st_old._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    ck('审计表已建', 'audit_log' in tables)
    n = st_old._conn.execute('SELECT COUNT(*) FROM sensor').fetchone()[0]
    ck('历史数据未丢', n == 1, f'rows={n}')
    st_old.close()

    # --- v1 -> v2：有版本号但还没有 audit_log ---
    v1 = os.path.join(tmp, 'v1.db')
    conn = sqlite3.connect(v1)
    conn.execute('PRAGMA user_version=1')
    conn.execute('CREATE TABLE sensor (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL)')
    conn.commit()
    conn.close()

    st_v1 = Store(v1)
    ck('v1 升级后版本正确', st_v1.schema_version() == SCHEMA_VERSION)
    tables_v1 = {r[0] for r in st_v1._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    ck('v1 升级建审计表', 'audit_log' in tables_v1)
    ck('v1 升级前已备份', bool(st_v1.migration_backup))
    st_v1.close()

    print(f"== 结论：{'PASS' if not FAILS else 'FAIL ' + ', '.join(FAILS)} ==")
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(main())
