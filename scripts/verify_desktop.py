# -*- coding: utf-8 -*-
"""桌面形态冒烟尺子（源码态）：对应指令包 4 节 / 5.1 / D1。

五项断言：
    1. 双 cwd 启动测试：项目根 与 C:\\Windows\\System32 两个 cwd 下 import app，
       BASE_DIR 必须指向同一个绝对路径（防 cwd 漂移，D4）
    2. 静态资源可达性：web/ 下几个关键文件存在且非空
    3. print 冒烟：sys.stdout=None 下 import app 不能抛异常（D1，无控制台形态）
    4. 写文件落点：AST 扫描 open(..., 'w'/'a') / Path.write_*，断言都在数据区或白名单
    5. 单实例：AST 断言 main() 调用了端口探测（_port_busy）

用法：python scripts/verify_desktop.py
退出码：0 = 全 PASS；1 = 有 FAIL。
"""
import ast
import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PY = sys.executable
RESULTS = []


def check(name, fn):
    try:
        ok, detail = fn()
    except Exception as exc:                      # 尺子自己炸了也算 FAIL
        ok, detail = False, '检查抛异常：%s: %s' % (type(exc).__name__, exc)
    RESULTS.append((name, ok, detail))
    print('%s  %s  %s' % ('[PASS]' if ok else '[FAIL]', name, detail))


def _run_py(code, cwd):
    """在指定 cwd 下跑一段 python，返回 (returncode, stdout)。"""
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONPATH=str(BASE_DIR))
    p = subprocess.run([PY, '-c', code], cwd=str(cwd), capture_output=True,
                       text=True, encoding='utf-8', errors='replace', env=env, timeout=180)
    return p.returncode, (p.stdout or '').strip(), (p.stderr or '').strip()


def c1_dual_cwd():
    code = 'import app,sys;sys.stdout.write(app.BASE_DIR)'
    rc1, out1, err1 = _run_py(code, BASE_DIR)
    rc2, out2, err2 = _run_py(code, Path('C:/Windows/System32'))
    if rc1 or rc2:
        return False, 'import 失败 rc=%s/%s err=%s' % (rc1, rc2, (err1 or err2)[-300:])
    if out1 != out2:
        return False, 'BASE_DIR 不一致：项目根=%s / System32=%s' % (out1, out2)
    if os.path.normcase(os.path.abspath(out1)) != os.path.normcase(str(BASE_DIR)):
        return False, 'BASE_DIR 没指向项目根：%s' % out1
    return True, '双 cwd 均得到 %s' % out1


def c2_static():
    need = ['web/总览-单页版.html', 'web/login.html', 'web/console/index.html',
            'web/console/app.js', 'web/console/console.css']
    missing = [f for f in need if not (BASE_DIR / f).is_file() or (BASE_DIR / f).stat().st_size == 0]
    if missing:
        return False, '缺失或空文件：%s' % ', '.join(missing)
    return True, '%d 个静态资源齐备' % len(need)


def c3_stdout_none():
    code = 'import sys;sys.stdout=None;sys.stderr=None;import app;raise SystemExit(0)'
    rc, out, err = _run_py(code, BASE_DIR)
    if rc:
        return False, 'sys.stdout=None 下 import app 失败 rc=%d %s' % (rc, err[-300:])
    return True, 'sys.stdout=None 下 import app 正常'


ALLOW_PREFIXES = ('data/', 'data\\', 'gateway/', 'gateway\\', 'config.json')


def c4_write_paths():
    """扫写文件调用点，确认都落在数据区 / 白名单里。"""
    tree = ast.parse((BASE_DIR / 'app.py').read_text(encoding='utf-8'))
    bad, seen = [], 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = getattr(fn, 'id', None) or getattr(fn, 'attr', None)
            mode = ''
            if name == 'open' and len(node.args) >= 2:
                mode = _const_str(node.args[1])
            elif name in ('write_text', 'write_bytes'):
                mode = 'w'
            if not mode or not any(c in mode for c in 'wa'):
                continue
            seen += 1
            target = _const_str(node.args[0]) if node.args else ''
            if not target:
                continue          # 变量路径：运行期拼的，另由日志落点实证
            norm = target.replace(os.sep, '/')
            if not any(norm.startswith(p) or norm == p.rstrip('/') for p in ALLOW_PREFIXES):
                bad.append('%s:%d %s' % ('app.py', node.lineno, target))
    if bad:
        return False, '写入点越界：%s' % '; '.join(bad[:5])
    return True, '扫描 %d 个写文件调用点，常量路径均在允许前缀内' % seen


def c5_single_instance():
    src = (BASE_DIR / 'app.py').read_text(encoding='utf-8')
    tree = ast.parse(src)
    main_fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == 'main':
            main_fn = node
            break
    if main_fn is None:
        return False, '找不到 main()'
    calls = {getattr(n.func, 'id', None) or getattr(n.func, 'attr', None)
             for n in ast.walk(main_fn) if isinstance(n, ast.Call)}
    if '_port_busy' not in calls:
        return False, 'main() 里没有调用 _port_busy（单实例守卫被拿掉了？）'
    return True, 'main() 保留端口探测单实例守卫'


def _const_str(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ''


def main():
    print('== 桌面形态冒烟（源码态）==')
    check('1 双 cwd 启动', c1_dual_cwd)
    check('2 静态资源可达', c2_static)
    check('3 print 冒烟（stdout=None）', c3_stdout_none)
    check('4 写文件落点', c4_write_paths)
    check('5 单实例守卫', c5_single_instance)
    bad = [n for n, ok, _ in RESULTS if not ok]
    print('== 结论：%s（%d/%d 通过）=='
          % ('PASS' if not bad else 'FAIL ' + ', '.join(bad), len(RESULTS) - len(bad), len(RESULTS)))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
