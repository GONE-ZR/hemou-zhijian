"""CfgMixin —— class App 的方法分片（整段搬移自 app.py，方法体逐字未改）。

搬移纪律（指令包 8.4）：
- 方法体 token 级未变，只有「所在类」从 App 变成 CfgMixin；
- 模块级 `from app import ...` 只取 app.py 中定义于 `class App:` 之前的名字，
  而 app.py 是在 `class App:` 之前才 import 本模块 —— 因此不会踩循环导入；
- 依赖的属性（self.store / self.cfg / self.lock ...）仍由 App.__init__ 建立，
  mixin 只负责方法，不负责初始化。
"""

import json
import os
import time
from pathlib import Path

from app import BASE_DIR, LOG_PATH
from core import secrets as secrets_mod


def _log_swallowed(owner, where, exc):
    """记录被忽略的异常：同一位置/同类型 60 秒内只记一次，避免刷屏。"""
    import logging
    import time

    key = (where, type(exc).__name__)
    now = time.time()
    if now - _SWALLOW_LOG.get(key, 0) < 60:
        return
    _SWALLOW_LOG[key] = now
    msg = f'[忽略异常] {where}: {type(exc).__name__}: {str(exc)[:200]}'
    log = getattr(owner, 'log', None)
    if callable(log):
        try:
            log(msg)
        except Exception:  # noqa: BLE001 —— 日志再失败也只能放弃，不能影响主流程
            return
        return
    try:
        logging.getLogger(__name__).debug(msg)
    except Exception:  # noqa: BLE001 —— 兜底日志失败同样只能放弃
        return


_SWALLOW_LOG = {}


class CfgMixin:
    """CfgMixin 方法分片（对应 app.py::class App 的 3 个方法）。"""

    # ---------------- 日志 ----------------
    def log(self, msg):
        line = '[%s] %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg)
        try:
            print(line, flush=True)
        except Exception as exc:
            _log_swallowed(self, 'core/app_cfg.py:56', exc)
        try:
            os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
            # 5 MB 滚动，保留 .1~.3 三代（2026-11-17：以前只留一代且直接覆盖，长跑日志会一直涨）
            try:
                if os.path.getsize(LOG_PATH) > 5 * 1024 * 1024:
                    for i in (3, 2, 1):
                        src = LOG_PATH + ('.%d' % (i - 1) if i > 1 else '')
                        if os.path.exists(src):
                            os.replace(src, LOG_PATH + '.%d' % i)
            except OSError:
                pass
            with open(LOG_PATH, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
        except Exception as exc:
            _log_swallowed(self, 'core/app_cfg.py:71', exc)


    # ---------------- 数据集自动留样 + 迭代训练 ----------------
    def save_cfg(self):
        """把运行期改动的配置写回 config.json（重启后仍生效）。

        security.encrypt_secrets = true 时，密钥字段先经 Windows DPAPI 加密再落盘；
        DPAPI 不可用（非 Windows / 调用失败）则保持明文并在界面告警，不假装加密。
        """
        try:
            # 2026-11-24：dataset_cfg 是运行期副本，写盘前同步回 cfg，
            # 否则留样参数（间隔/门槛/背景比例）重启后会丢。
            if getattr(self, 'dataset_cfg', None) is not None:
                self.cfg['dataset'] = dict(self.dataset_cfg)
            data = self.cfg
            sec = self.cfg.get('security') or {}
            if sec.get('encrypt_secrets'):
                ok, why = secrets_mod.available()
                if ok:
                    data = secrets_mod.protect_tree(self.cfg)
                else:
                    self.log('[安全] 加密写盘失败（%s），本次仍写明文' % why)
            # 先写临时文件再原子替换：写盘中途断电/崩溃也不会留下半个 JSON
            target = Path(BASE_DIR, 'config.json')
            tmp = target.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(str(tmp), str(target))
            self._sec_cache = None
        except Exception as e:
            self.log('配置写回失败: %s' % e)


    def security_status(self):
        """密钥/鉴权状态的界面口径（5 秒缓存，避免每 2 秒扫一遍配置）。"""
        now = time.time()
        if self._sec_cache and now - self._sec_cache[0] < 5:
            return self._sec_cache[1]
        avail, why = secrets_mod.available()
        sec = self.cfg.get('security') or {}
        # 判断"落盘是否明文"必须扫磁盘上的 config.json：
        # 内存里的 self.cfg 是解密后的，用它扫会永远报明文（加密完横幅也消不掉）。
        paths = secrets_mod.scan_file(str(Path(BASE_DIR, 'config.json')))
        if paths is None:
            paths = secrets_mod.scan(self.cfg)
        st = {
            'plaintext_paths': paths,
            'encrypt_secrets': bool(sec.get('encrypt_secrets')),
            'dpapi': avail,
            'dpapi_msg': why,
            'warn_plaintext': bool(sec.get('warn_plaintext', True)) and bool(paths),
            'unreadable': list(self._secret_errors),
        }
        self._sec_cache = (now, st)
        return st
