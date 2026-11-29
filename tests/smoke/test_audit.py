"""冒烟：操作审计写入、查询与计数。"""
import os
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE_DIR)

from core.store import Store

FAILS = []


def ck(name, cond, detail=''):
    print(f"{'[PASS]' if cond else '[FAIL]'}  {name}  {detail}")
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix='hemou_audit_')
    st = Store(os.path.join(tmp, 'hemou.db'))

    for i in range(3):
        st.add_audit({
            'ts': f'2026-11-29 18:30:0{i}',
            'ip': '127.0.0.1',
            'method': 'POST',
            'path': f'/api/test/{i}',
            'status': 200,
            'operator': 'local',
            'role': 'admin',
            'duration_ms': 1.5,
            'note': '',
        })

    ck('审计计数', st.audit_count() == 3, str(st.audit_count()))
    rows = st.audit(2)
    ck('按时间倒序取最近 2 条', len(rows) == 2 and rows[0]['path'] == '/api/test/2',
       rows[0]['path'] if rows else 'empty')
    st.close()

    print(f"== 结论：{'PASS' if not FAILS else 'FAIL ' + ', '.join(FAILS)} ==")
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(main())
