# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 轻量打包（无 torch / ultralytics）。

用途：给“只想跑仿真 + 看板 + MQTT + 执行链路”的用户一个体积可控的安装包。
视觉推理（YOLOv8）请用 build.spec 或源码 + requirements-vision.txt。
"""
import os

ROOT = os.path.abspath(os.getcwd())

datas = [
    (os.path.join(ROOT, 'web'), 'web'),
    (os.path.join(ROOT, 'config.example.json'), '.'),
    (os.path.join(ROOT, '禾眸智鉴.ico'), '.'),
    (os.path.join(ROOT, 'hemou_link.py'), '.'),
]

# 数据网关源码随包带（打包态用同一个 exe 以 --run-bundled 运行），
# 跳过 __pycache__ / .pyc，避免把编译缓存塞进安装包。
for _dir, _dirs, _files in os.walk(os.path.join(ROOT, 'gateway')):
    _dirs[:] = [d for d in _dirs if d != '__pycache__']
    for _f in _files:
        if _f.endswith('.pyc'):
            continue
        _full = os.path.join(_dir, _f)
        _dest = os.path.relpath(_dir, ROOT).replace(os.sep, '/')
        datas.append((_full, _dest))

hiddenimports = []
for mod in ('pygrabber', 'paho', 'comtypes', 'dotenv'):
    try:
        __import__(mod)
        hiddenimports.append(mod)
    except ImportError:
        pass

excludes = [
    'matplotlib', 'pandas', 'scipy', 'IPython', 'notebook', 'tkinter',
    'PyQt5', 'PySide2', 'pytest', 'setuptools', 'pip',
    'ultralytics', 'torch', 'torchvision', 'torchaudio',
    'onnxruntime', 'tensorboard', 'sympy', 'numba',
]

a = Analysis(
    ['app.py'],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='禾眸智鉴后台',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=os.path.join(ROOT, '禾眸智鉴.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='禾眸智鉴',
)
