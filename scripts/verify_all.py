# -*- coding: utf-8 -*-
"""一条命令的验收总闸（指令包 十二 第 0 步 · 尺子 1）。

跑六步，任一步红即整体 FAIL：

    0) 尺子自检：docs/GUARD_HASHES.txt 哈希比对（不符立即 FAIL，不继续）★防作弊
    1) 沙箱重建：把源码复制进 .testsandbox/（真实 data/ 零接触）
    2) 导入冒烟：沙箱内 import app 成功
    3) ruff：全项目告警数不超过 docs/RUFF_BASELINE.txt 记的存量
    4) API 快照比对：134 用例零差异（NORMALIZE.md 归一化后）
    5) 冒烟：主业务闭环 + 鉴权原语
    6) 桌面形态：verify_desktop.py（双 cwd / 静态资源 / print / 写落点 / 单实例）

用法：
    python scripts/verify_all.py            # 全跑
    python scripts/verify_all.py --no-snapshot   # 跳过最慢的快照比对（调试用）

退出码：0 = 全 PASS；1 = 有 FAIL。
"""
import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SANDBOX = BASE_DIR / '.testsandbox'
PY = sys.executable
ENV = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONPATH='')
RESULTS = []


def step(name, ok, detail=''):
    RESULTS.append((name, ok, detail))
    print('%s  %s  %s' % ('[PASS]' if ok else '[FAIL]', name, detail))


def run(args, cwd=None, timeout=900):
    p = subprocess.run([PY] + args, cwd=str(cwd or BASE_DIR), capture_output=True,
                       text=True, encoding='utf-8', errors='replace',
                       env=ENV, timeout=timeout)
    return p.returncode, (p.stdout or ''), (p.stderr or '')


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def s0_guard_hashes():
    """尺子自检：登记过的尺子文件被改过就直接 FAIL，不继续跑。"""
    reg = BASE_DIR / 'docs' / 'GUARD_HASHES.txt'
    if not reg.is_file():
        return False, 'docs/GUARD_HASHES.txt 不存在（先登记尺子哈希）'
    bad, n = [], 0
    for line in reg.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split()
        if len(parts) != 2:
            continue
        want, rel = parts
        f = BASE_DIR / rel
        n += 1
        if not f.is_file():
            bad.append('%s 丢失' % rel)
            continue
        got = sha256_file(f)
        if got != want:
            bad.append('%s 哈希不符（登记 %s… 实际 %s…）' % (rel, want[:12], got[:12]))
    if bad:
        return False, '尺子被改过：' + '; '.join(bad[:5])
    return True, '%d 个尺子文件哈希一致' % n


def s1_sandbox():
    rc, out, err = run(['tests/sandbox.py'], cwd=BASE_DIR, timeout=300)
    if rc:
        return False, '重建失败：%s' % (err or out)[-300:]
    return True, (out.strip().splitlines() or [''])[-1]


def s2_import():
    rc, out, err = run(['-c', 'import app;print("ok", app.BASE_DIR)'], cwd=SANDBOX, timeout=300)
    if rc:
        return False, '导入失败：%s' % (err or out)[-400:]
    return True, out.strip()


def s3_ruff():
    """对比 ruff 存量告警数：只允许不增加（禁令 5：不为消 lint 改存量）。"""
    base_file = BASE_DIR / 'docs' / 'RUFF_BASELINE.txt'
    if not base_file.is_file():
        return False, 'docs/RUFF_BASELINE.txt 不存在'
    # 具体判据在 scripts/ruff_histogram.py：按规则比直方图 + 读 ALLOW 登记的理由
    rc, out, err = run([str(BASE_DIR / 'scripts' / 'ruff_histogram.py')], timeout=900)
    tail = [ln for ln in (out or '').splitlines() if ln.startswith('[PASS]') or ln.startswith('[FAIL]')]
    detail = tail[0] if tail else (err or out)[-300:]
    if rc:
        return False, detail
    return True, detail


def s4_snapshot(enable=True):
    if not enable:
        return True, '按 --no-snapshot 跳过'
    rc, out, err = run([str(BASE_DIR / 'tests' / 'contracts' / 'api_snapshot.py'), 'compare'],
                       cwd=SANDBOX, timeout=1200)
    tail = [ln for ln in (out or '').splitlines() if ln.startswith('[PASS]') or ln.startswith('[FAIL]')]
    detail = tail[0] if tail else (err or out)[-300:]
    if rc:
        extra = [ln for ln in out.splitlines() if '差异' in ln or ': 值不同' in ln or ': 新增' in ln]
        return False, detail + ' | ' + ' / '.join(extra[1:4])
    return True, detail


def s5_smoke():
    msgs = []
    ok = True
    for script in ('tests/smoke/test_main_flow.py', 'tests/smoke/test_auth_unit.py'):
        rc, out, err = run([str(BASE_DIR / script)], cwd=SANDBOX, timeout=600)
        line = [ln for ln in (out or '').splitlines() if ln.startswith('== 结论')]
        if rc:
            ok = False
            msgs.append('%s FAIL %s' % (Path(script).stem, (line[0] if line else (err or out)[-200:])))
        else:
            msgs.append('%s PASS' % Path(script).stem)
    return ok, ' / '.join(msgs)


def s6_desktop():
    rc, out, err = run([str(BASE_DIR / 'scripts' / 'verify_desktop.py')], timeout=600)
    line = [ln for ln in (out or '').splitlines() if ln.startswith('== 结论')]
    if rc:
        fails = [ln for ln in (out or '').splitlines() if ln.startswith('[FAIL]')]
        return False, ' | '.join(fails[:3]) or (err or out)[-300:]
    return True, line[0] if line else 'ok'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-snapshot', action='store_true', help='跳过 API 快照比对（调试用）')
    args = ap.parse_args(argv)

    print('== verify_all · 项目根 %s ==' % BASE_DIR)
    ok0, d0 = s0_guard_hashes()
    step('0 尺子自检', ok0, d0)
    if not ok0:
        print('== 结论：FAIL（尺子被改过，后续步骤一律不跑）==')
        return 1
    step('1 沙箱重建', *s1_sandbox())
    step('2 导入冒烟', *s2_import())
    step('3 ruff 存量', *s3_ruff())
    step('4 快照比对', *s4_snapshot(not args.no_snapshot))
    step('5 冒烟', *s5_smoke())
    step('6 桌面形态', *s6_desktop())
    bad = [n for n, ok, _ in RESULTS if not ok]
    print('== 结论：%s（%d/%d 通过）=='
          % ('PASS' if not bad else 'FAIL ' + ', '.join(bad), len(RESULTS) - len(bad), len(RESULTS)))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
