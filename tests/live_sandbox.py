"""实况沙箱：在 5099 起一份**重构版**后端，连真实 MQTT / IVS，但不碰真实 data/ 与摄像头。

和 tests/sandbox.py 的区别：
    tests/sandbox.py  —— 完全离线（mqtt 指向不可达端口、LLM 关掉），用于 API 快照对账
    本文件            —— **接真实环境**（mqtt 127.0.0.1:1883 真实 broker），
                          用于「重构版 vs 旧版」并排实测，看功能有没有改坏

安全边界（逐条都写死）：
    1. 端口 5099：与真实 5001 隔离，绝不抢端口
    2. camera.auto_start=False / vision.enabled=False：不抢摄像头设备、不加载 110MB 权重
       （DSHOW 抢句柄会让进程直接死，交接说明 9.6-② 有实证）
    3. storage 指向自己的 data/hemou_live.db：真实 data/hemou.db 只读不写
    4. dataset.auto_save=False：不往 data\samples 写图
    5. mqtt 保持真实 —— 这是本沙箱存在的意义：新代码要能吃真实 IVS 数据

用法：python tests/live_sandbox.py
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

COPY_FILES = ['app.py']
COPY_DIRS = ['core', 'web', 'gateway']
IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '*.bak-*', '*.step1bak_*')

CONFIG_PATCH = {
    ('server', 'open_browser'): False,
    ('server', 'auth'): {'enabled': False, 'password_hash': '', 'session_hours': 12, 'secret': ''},
    ('camera', 'auto_start'): False,
    ('vision', 'enabled'): False,
    ('simulator', 'enabled'): False,
    ('simulator', 'auto_fallback'): False,
    ('dataset', 'auto_save'): False,
    ('dataset', 'auto_save_empty'): False,
    ('dataset', 'save_dir'): 'data/samples',
    # 真实 broker：新代码要验证「能不能收到网关推来的 IVS 遥测」
    ('mqtt', 'host'): '127.0.0.1',
    ('mqtt', 'port'): 1883,
    # 自己的库，真实 hemou.db 一个字都不写
    ('storage', 'sqlite_path'): 'data/hemou_live.db',
    ('storage', 'snapshot_dir'): 'data/shots',
}


def _force_rm(func, path, _exc):
    os.chmod(path, 0o700)
    func(path)


def build(verbose=True, src_root=None, dst=None, port=None):
    src_root = Path(src_root).resolve() if src_root else BASE_DIR
    dst = Path(dst).resolve() if dst else (BASE_DIR / '.testsandbox_live')
    port = int(port or 5099)
    if dst.exists():
        shutil.rmtree(dst, onerror=_force_rm)
    dst.mkdir(parents=True)

    for f in COPY_FILES:
        shutil.copy2(src_root / f, dst / f)
    for d in COPY_DIRS:
        src = src_root / d
        if src.is_dir():
            shutil.copytree(src, dst / d, ignore=IGNORE)

    (dst / 'data').mkdir()

    cfg = json.loads((BASE_DIR / 'config.json').read_text(encoding='utf-8'))
    patch = dict(CONFIG_PATCH)
    patch[('server', 'port')] = port
    for (sec, key), val in patch.items():
        cfg.setdefault(sec, {})[key] = val
    (dst / 'config.json').write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')

    if verbose:
        n = sum(1 for _ in dst.rglob('*') if _.is_file())
        print('[live-sandbox] %s（%d 文件，端口 %d，源=%s）' % (dst, n, port, src_root.name))
    return dst


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='', help='源码根（默认当前仓库；旧码传 .oldsrc）')
    ap.add_argument('--dst', default='', help='输出目录（默认 .testsandbox_live）')
    ap.add_argument('--port', type=int, default=5099)
    args = ap.parse_args()
    build(src_root=args.src or None, dst=args.dst or None, port=args.port)
    sys.exit(0)
