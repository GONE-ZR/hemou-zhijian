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
]

hiddenimports = []
for mod in ('pygrabber', 'paho', 'comtypes'):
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
