# -*- coding: utf-8 -*-
"""测试沙箱：把源码复制到 `.testsandbox/`，用隔离的 data/ 跑测试。

为什么必须这样（数据安全红线，指令包 二.禁令 9）：
    `App.__init__` 会 `Store(...)` 打开 `data/hemou.db`、创建 `data/shots/`，
    直接对真实数据目录跑测试 = 污染真实业务数据，且不可逆。

做法：
    BASE_DIR 在 app.py 里是 `dirname(app.py)`，所以把源码**复制**到沙箱目录后，
    所有路径自动落在 `.testsandbox/` 内，真实 `data/` 一个字节都不碰。

用法（一般由 scripts/verify_all.py 调用，不手跑）：
    python tests/sandbox.py            # 重建沙箱
"""
import json
import os
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SANDBOX = BASE_DIR / '.testsandbox'

# 沙箱需要的最小源码集合（不含 data/ models/ 备份/ 文档）
COPY_FILES = ['app.py']
COPY_DIRS = ['core', 'web', 'gateway']
IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '*.bak-*', '*.step1bak_*')

# 沙箱里 config.json 的改动（只动副本，真实 config.json 零改动）
CONFIG_PATCH = {
    ('server', 'port'): 5099,          # 与日常 5001 区分，避免抢真实实例
    ('server', 'open_browser'): False,
    ('server', 'auth'): {'enabled': False, 'password_hash': '', 'session_hours': 12, 'secret': ''},
    ('camera', 'auto_start'): False,   # 绝不碰真摄像头（DSHOW 抢句柄会杀进程）
    ('vision', 'enabled'): False,      # 不加载 110MB 权重
    ('simulator', 'enabled'): False,
    ('simulator', 'auto_fallback'): False,
    ('dataset', 'auto_save'): False,
    ('dataset', 'auto_save_empty'): False,
    ('dataset', 'save_dir'): 'data/samples',   # 别往 data\samples 写
    ('mqtt', 'host'): '127.0.0.1',
    ('mqtt', 'port'): 1,               # 不可达端口：确保不连真实 broker
    ('llm', 'api_key'): '',            # 关掉大模型：AI 接口走「未配置」确定性分支，不调外网
}


def build(verbose=True):
    """重建沙箱目录，返回沙箱路径。"""
    if SANDBOX.exists():
        shutil.rmtree(SANDBOX, onerror=_force_rm)
    SANDBOX.mkdir(parents=True)

    for f in COPY_FILES:
        shutil.copy2(BASE_DIR / f, SANDBOX / f)
    for d in COPY_DIRS:
        src = BASE_DIR / d
        if src.is_dir():
            shutil.copytree(src, SANDBOX / d, ignore=IGNORE)

    # 数据区留空：让 App 自己建表，跑出干净的基线
    (SANDBOX / 'data').mkdir()

    # 开源仓库不再提交 config.json；没有本地配置时用模板生成沙箱配置
    src_cfg = BASE_DIR / 'config.json'
    if not src_cfg.is_file():
        src_cfg = BASE_DIR / 'config.example.json'
    cfg = json.loads(src_cfg.read_text(encoding='utf-8'))
    for (sec, key), val in CONFIG_PATCH.items():
        cfg.setdefault(sec, {})[key] = val
    (SANDBOX / 'config.json').write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')

    if verbose:
        n = sum(1 for _ in SANDBOX.rglob('*') if _.is_file())
        print('[sandbox] 已重建 %s（%d 文件）' % (SANDBOX, n))
    return SANDBOX


def _force_rm(func, path, _exc):
    """Windows 下只读文件删不掉时先改权限。"""
    os.chmod(path, 0o700)
    func(path)


def ensure():
    """沙箱不存在就建一个。"""
    if not (SANDBOX / 'app.py').is_file():
        build()


if __name__ == '__main__':
    build()
    sys.exit(0)
