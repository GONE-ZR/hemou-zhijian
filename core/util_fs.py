"""文件与图像相关的纯工具函数（整段搬移自 app.py 行 30-103）。

搬移纪律（指令包 8.4）：函数体**逐字未改**，只换了所在文件。
为什么搬：这些函数被 `core/app_dataset.py`、`core/app_state.py`（mixin）和
`core/routes_model.py`（路由）共用，留在 app.py 会让「业务模块 import 入口文件」
的依赖越来越绕；app.py 只做再导出，保证 `app._file_meta` 之类的老引用继续可用。

注意：`BASE_DIR` 的定义体仍在 app.py（铁律：BASE_DIR 永不动），这里只读它。
"""
import os
import shutil
import time
from pathlib import Path

from app import BASE_DIR


def _file_meta(path):
    """权重文件的大小/修改时间，失败返回 None，不影响状态推送。"""
    try:
        full = path if os.path.isabs(str(path)) else os.path.join(BASE_DIR, str(path))
        st = os.stat(full)
        return {'size_mb': round(st.st_size / 1048576, 2),
                'mtime': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime))}
    except Exception:
        return {'size_mb': None, 'mtime': None}


def _disk_meta(path):
    """留样目录所在磁盘剩余/总量（GB）；目录不存在时向上找已有父目录。"""
    try:
        p = Path(str(path or BASE_DIR))
        while not p.exists() and p.parent != p:
            p = p.parent
        u = shutil.disk_usage(str(p))
        return {'disk_free_gb': round(u.free / 1073741824, 1),
                'disk_total_gb': round(u.total / 1073741824, 1),
                'dir_exists': os.path.isdir(str(path))}
    except Exception:
        return {'disk_free_gb': None, 'disk_total_gb': None, 'dir_exists': False}


def _img_quality(jpg_bytes):
    """返回 (清晰度 Laplacian 方差, 平均亮度 0~255)；失败返回 None。"""
    try:
        import cv2
        import numpy as np
        arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
        gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return None
        return float(cv2.Laplacian(gray, cv2.CV_64F).var()), float(gray.mean())
    except Exception:
        return None


def _dhash_bytes(jpg_bytes, size=8):
    """64 位差值哈希；用于留样去重。失败返回 None。"""
    try:
        import cv2
        import numpy as np
        arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
        gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return None
        small = cv2.resize(gray, (size + 1, size), interpolation=cv2.INTER_AREA)
        bits = (small[:, 1:] > small[:, :-1]).flatten()
        v = 0
        for b in bits:
            v = (v << 1) | int(bool(b))
        return v
    except Exception:
        return None


def _dhash_file(path, size=8):
    """读文件算差值哈希（留样去重时对已存图片用）。"""
    try:
        with open(path, 'rb') as f:
            return _dhash_bytes(f.read(), size)
    except Exception:
        return None


def _hamming(a, b):
    """两个哈希的汉明距离（位数不同的个数）。"""
    return bin(int(a) ^ int(b)).count('1')
