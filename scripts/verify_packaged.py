"""打包态验收尺子（指令包 5.7 七项断言）。

为什么要单独一把：源码态全绿 ≠ 交付合格。打包后最容易坏的四件事是
路径推导（BASE_DIR）、静态资源没进包、无控制台下 print、退出残留进程。

用法：
    python scripts/verify_packaged.py            # 跑全部断言
    python scripts/verify_packaged.py --keep     # 失败时保留进程，便于排障

断言：
    1) 产物存在（dist/禾眸智鉴/禾眸智鉴后台.exe）
    2) 静态资源进包（dist/…/_internal/web/总览-单页版.html 或 web/）
    3) 启动后端口能响应，GET /api/health 返回 200 且 JSON ok
    4) 首页返回 200 且正文含预期标记（白屏即 FAIL）
    5) 数据目录落在 exe 同级（不是临时解包目录）
    6) 进程能干净退出（terminate 后消失）
    7) 退出后 data/ 里留下了日志（说明日志真的写到了可写目录）

注意：用**独立端口**（5098）启动，避免与日常 5001 的真实后端抢端口。
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(BASE_DIR, 'dist', '禾眸智鉴')
EXE = os.path.join(DIST, '禾眸智鉴后台.exe')
PORT = 5098
RESULTS = []


def ck(name, cond, detail=''):
    RESULTS.append((name, bool(cond)))
    print(('%s  %s  %s' % ('[PASS]' if cond else '[FAIL]', name, detail)).rstrip())


def http(path, timeout=5):
    url = 'http://127.0.0.1:%d%s' % (PORT, path)
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.getcode(), r.read()


def main(argv):
    keep = '--keep' in argv
    ck('1 产物存在', os.path.isfile(EXE), EXE.replace(BASE_DIR, '.'))

    # 0) 安装步骤（PyInstaller 把所有 datas 放进 _internal/，而冻结态 BASE_DIR = exe 同级）
    #    config.json 与 web/ 必须在 exe 同级，否则：① 读不到配置 ② 静态页 404。
    #    这也正好满足 6.3「前端资源可外置，改界面不用重打包」。
    internal = os.path.join(DIST, '_internal')
    moved = []
    for name in ('config.json', 'web', '禾眸智鉴.ico', 'gateway', 'hemou_link.py'):
        src = os.path.join(internal, name)
        dst = os.path.join(DIST, name)
        if os.path.exists(src) and not os.path.exists(dst):
            if os.path.isdir(src):
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            moved.append(name)
    ck('0 安装步骤：config/web 放到 exe 同级', os.path.isfile(os.path.join(DIST, 'config.json'))
       and os.path.isdir(os.path.join(DIST, 'web')),
       ('已复制 %s' % ', '.join(moved)) if moved else '已就位')

    # 静态资源可能在 dist/禾眸智鉴/web 或 dist/禾眸智鉴/_internal/web
    cands = [os.path.join(DIST, 'web', '总览-单页版.html'),
             os.path.join(DIST, '_internal', 'web', '总览-单页版.html')]
    hit = [c for c in cands if os.path.isfile(c)]
    ck('2 静态资源进包', bool(hit), (hit[0].replace(BASE_DIR, '.') if hit else '未找到 web/总览-单页版.html'))
    if not os.path.isfile(EXE):
        print('== 结论：FAIL（没有产物，后面 5 项无法验证）==')
        return 1

    # 用独立端口配置启动（改的是 dist 里的副本，不动仓库 config.json）
    dist_cfg = os.path.join(DIST, 'config.json')
    if os.path.isfile(dist_cfg):
        cfg = json.load(open(dist_cfg, encoding='utf-8'))
        cfg.setdefault('server', {})['port'] = PORT
        cfg['server']['open_browser'] = False
        cfg.setdefault('camera', {})['auto_start'] = False
        cfg.setdefault('vision', {})['enabled'] = False
        cfg.setdefault('simulator', {})['auto_fallback'] = False
        json.dump(cfg, open(dist_cfg, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

    env = dict(os.environ, HEMOU_NO_BROWSER='1')
    # 输出写文件而不是 DEVNULL：exe 起不来时唯一能看的就是 traceback
    out_log = os.path.join(DIST, 'pack_out.log')
    err_log = os.path.join(DIST, 'pack_err.log')
    with open(out_log, 'wb') as fo, open(err_log, 'wb') as fe:
        proc = subprocess.Popen([EXE], cwd=DIST, env=env, stdout=fo, stderr=fe)
    ok_health, body, detail = False, b'', ''
    for _ in range(60):                      # 最多等 60 秒（torch/ultralytics 冷启动慢）
        time.sleep(1)
        try:
            code, body = http('/api/health')
            ok_health = (code == 200 and json.loads(body.decode('utf-8')).get('ok') is True)
            if ok_health:
                break
        except Exception as exc:
            detail = '%s: %s' % (type(exc).__name__, str(exc)[:80])
    ck('3 /api/health 200 且 ok', ok_health, detail if not ok_health else body[:60].decode('utf-8', 'replace'))
    if not ok_health and os.path.isfile(err_log):
        tail = open(err_log, 'rb').read().decode('utf-8', 'replace').strip().splitlines()[-6:]
        print('       exe stderr 尾部：')
        for ln in tail:
            print('         ' + ln)

    try:
        code, home = http('/')
        ck('4 首页 200 且非白屏', code == 200 and b'<html' in home.lower() and len(home) > 1000,
           'len=%d' % len(home))
    except Exception as exc:
        ck('4 首页 200 且非白屏', False, str(exc)[:80])

    data_dir = os.path.join(DIST, 'data')
    ck('5 数据目录在 exe 同级', os.path.isdir(data_dir), data_dir.replace(BASE_DIR, '.'))

    proc.terminate()
    try:
        proc.wait(timeout=20)
        gone = proc.poll() is not None
    except subprocess.TimeoutExpired:
        if not keep:
            proc.kill()
        gone = False
    ck('6 进程干净退出', gone, 'returncode=%s' % proc.returncode)

    logs = []
    if os.path.isdir(data_dir):
        logs = [f for f in os.listdir(data_dir) if f.endswith('.log')]
    ck('7 日志落在可写数据区', bool(logs), ', '.join(logs[:3]) or 'data/ 里没有 .log')

    bad = [n for n, o in RESULTS if not o]
    print('== 结论：%s（%d/%d 通过）==' % ('PASS' if not bad else 'FAIL ' + ', '.join(bad),
                                          len(RESULTS) - len(bad), len(RESULTS)))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
