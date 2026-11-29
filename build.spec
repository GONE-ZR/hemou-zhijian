# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（onedir）。

为什么 onedir 而不是 onefile：
    torch + ultralytics + opencv 解包后约 2~3 GB，onefile 每次启动都要往临时目录解包，
    冷启动会从几秒变成几十秒；onedir 直接跑目录里的文件，启动快且好排查。

数据区策略（对应指令包 5.2）：
    安装目录（dist/禾眸智鉴/）**只读**：exe、DLL、web/ 静态资源、config.json 模板。
    可写数据全部落在 **exe 同级的 data/** —— app.py 里的 `sys.frozen` 分支已把 BASE_DIR
    改为 `dirname(sys.executable)`，所以源码态与打包态用的是同一套相对路径约定。

用法：
    & "C:\\...\\Python311\\python.exe" -m PyInstaller build.spec --noconfirm
    # 产物：dist/禾眸智鉴/禾眸智鉴后台.exe
"""
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.getcwd())

# 静态资源必须随包带（5.4 打包可发现性）：web/ 是手写前端，不走 import
datas = [
    (os.path.join(ROOT, 'web'), 'web'),
    (os.path.join(ROOT, 'config.example.json'), '.'),
    (os.path.join(ROOT, '禾眸智鉴.ico'), '.'),
    (os.path.join(ROOT, 'hemou_link.py'), '.'),
]

# 数据网关源码随包带（打包态用同一个 exe 以 --run-bundled 运行）
for _dir, _dirs, _files in os.walk(os.path.join(ROOT, 'gateway')):
    _dirs[:] = [d for d in _dirs if d != '__pycache__']
    for _f in _files:
        if _f.endswith('.pyc'):
            continue
        _full = os.path.join(_dir, _f)
        _dest = os.path.relpath(_dir, ROOT).replace(os.sep, '/')
        datas.append((_full, _dest))

hiddenimports = []
# 可选依赖：没装就跳过，不因为打包而新增依赖
for mod in ('pygrabber', 'paho', 'ultralytics', 'comtypes', 'dotenv'):
    try:
        __import__(mod)
        hiddenimports.append(mod)
    except ImportError:
        pass
# ultralytics 有大量动态导入的子模块，需要显式收集
try:
    import ultralytics  # noqa: F401
    hiddenimports += collect_submodules('ultralytics')
except ImportError:
    pass

# 明确排除：训练/测试期才用的重家伙，能省 1 GB+
excludes = ['matplotlib', 'pandas', 'scipy', 'IPython', 'notebook', 'tkinter',
            'PyQt5', 'PySide2', 'pytest', 'setuptools', 'pip']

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
    console=True,          # 首版保留控制台：出问题时能看见 traceback（见 BUILD_LOG）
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
