# -*- coding: utf-8 -*-
"""禾眸智鉴 · 多源感知智能决策后台

- 订阅 MQTT（KPC 仿真平台 / MQTTX）的环境与虫害数据，兼容采集器原始帧
- 采集笔记本外接 USB 摄像头画面，YOLOv8 分割模型 → 虫口数 + 病斑面积占比 + 分级
- 模块一：虫害防控决策（PDI 前哨 + 净收益四方案 + 预测 + 区间 + 人工确认下发）
- 模块二：水肥农事提醒（估算墒情 + 灌溉分钟数，只推送，不控制设备）
- 执行层：按 KPC 实验台画布接线映射继电器（2003 节点四通道：土壤喷灌/农药喷灌/杀虫灯/照明灯），带 L1 联锁
- 看板：http://127.0.0.1:5001
"""
import collections
import json
import os
import socket
import sys
import threading
import time
import webbrowser

from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, 'frozen', False):
    # 打包态（PyInstaller）：__file__ 指向临时解包目录（_MEIPASS），
    # 不能拿它推导数据区，否则 data/ 会写进临时目录，关掉就丢。
    # 冻结态一律以 exe 所在目录为根 —— 源码态走不到这个分支，行为零变化。
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))

# 本地 .env 只补默认值：已存在的系统环境变量优先（HEMOU_* / LLM_* / MQTT_* 见 .env.example）
load_dotenv(os.path.join(BASE_DIR, '.env'), override=False)
sys.path.insert(0, BASE_DIR)

# 随包资源（网关/翻译桥脚本）在 _internal（源码态就是仓库根），
# 与可写数据区 BASE_DIR 分开，避免把脚本写进安装目录。
BUNDLE_DIR = getattr(sys, '_MEIPASS', BASE_DIR)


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


def _script_cmd(rel_path):
    """随包 Python 脚本的启动参数：打包态用同一个 exe 重入，源码态用解释器。"""
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--run-bundled', rel_path]
    return [sys.executable, '-X', 'utf8', rel_path]


def _run_bundled(argv):
    """打包态子进程入口：用当前 exe 跑随包脚本（数据网关 / 翻译桥）。

    不额外要求用户装 Python；脚本目录插入 sys.path 后按 __main__ 执行。
    """
    if not argv:
        return 2
    script = argv[0]
    if not os.path.isabs(script):
        script = os.path.join(BUNDLE_DIR, script)
    if not os.path.isfile(script):
        print('bundled script not found: %s' % script)
        return 2
    script_dir = os.path.dirname(script)
    sys.path.insert(0, script_dir)
    sys.argv = [script] + argv[1:]
    os.chdir(script_dir)
    import runpy
    runpy.run_path(script, run_name='__main__')
    return 0

# ---- 工具函数再导出（定义体在 core/util_fs.py）----
# core/app_*.py（mixin）与 core/routes_*.py 用 `from app import _file_meta` 之类的写法引用，
# 所以这里必须保留同名绑定。用 noqa 标记后 ruff 的 F401 自动修复不会再把它删掉。
from core import audit as audit_mod
from core import auth as auth_mod  # noqa: E402
from core import autopilot as autopilot_mod  # noqa: E402
from core import custody as custody_mod  # noqa: E402
from core import (  # noqa: E402
    ivs_sync,  # noqa: E402
    permissions,
    quality,
    routes_auth,  # noqa: E402
    routes_camera,  # noqa: E402
    routes_data,  # noqa: E402
    routes_exec,  # noqa: E402
    routes_model,  # noqa: E402
    routes_ops,  # noqa: E402
)
from core import secrets as secrets_mod  # noqa: E402
from core import weather as weather_mod  # noqa: E402
from core.ai_routes import ai_bp  # noqa: E402
from core.ai_routes import init as ai_init
from core.alerts import AlertNotifier
from core.bus import Bus  # noqa: E402
from core.llm import LLMClient  # noqa: E402
from core.mqtt_bridge import MqttBridge  # noqa: E402
from core.sim import Simulator  # noqa: E402
from core.store import Store  # noqa: E402
from core.util_fs import (  # noqa: E402,F401
    _dhash_bytes,
    _dhash_file,
    _disk_meta,
    _file_meta,
    _hamming,
    _img_quality,
)
from core.vision import Vision  # noqa: E402
from core.weather_routes import init as weather_init  # noqa: E402
from core.weather_routes import weather_bp

WEB_DIR = os.path.join(BASE_DIR, 'web')
LOG_PATH = os.path.join(BASE_DIR, 'data', 'backend.log')
# 前端生产构建目录（Vue dist）。为空表示回落到内置旧看板 web/。
# 2026-11-17：以前 dist 没有任何服务方，前端只能靠 dev server（5173）跑；
# 现在由后端同源托管，单端口即可交付（生产形态）。
DIST_DIR = ''
# 当前实例的 PID，供「重启后台.bat」精确结束旧进程（避免凭名字误杀别的 python）
PID_PATH = os.path.join(BASE_DIR, 'data', 'server.pid')

MU_TO_M2 = 666.7          # 1 亩 ≈ 666.7 m²

from core.routes_pages import register as register_pages  # noqa: E402


# ---------------- 基础设施 ----------------
def load_config():
    """读配置并把 DPAPI 加密的密钥就地解密。

    首次运行（config.json 不存在）时自动从 config.example.json 复制一份，
    让 clone 下来的人不用手工建配置；安装目录只读时直接用示例配置运行。

    返回 (cfg, errors)：errors 里是解不开的字段（换机器/换用户时会出现），
    此时按原值继续跑并在界面告警，绝不因为解不开就起不来。
    """
    cfg_path = os.path.join(BASE_DIR, 'config.json')
    if os.path.isfile(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
    else:
        example = os.path.join(BASE_DIR, 'config.example.json')
        if not os.path.isfile(example):
            raise FileNotFoundError('缺少 config.json，且没有 config.example.json 可供初始化')
        with open(example, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        try:
            with open(cfg_path, 'w', encoding='utf-8') as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    _validate_config(cfg)
    return secrets_mod.unprotect_tree(cfg)

REQUIRED_SECTIONS = ('server', 'mqtt', 'camera', 'vision', 'params', 'safety',
                     'storage', 'simulator', 'platform', 'plot', 'agronomy')

def _validate_config(cfg):
    """启动前做最小校验：缺段/端口非法时给出可读错误，而不是 KeyError 栈。"""
    if not isinstance(cfg, dict):
        raise TypeError('config.json 顶层必须是 JSON 对象')
    missing = [k for k in REQUIRED_SECTIONS if not isinstance(cfg.get(k), dict)]
    if missing:
        raise ValueError(f"config.json 缺少必需配置段：{', '.join(missing)}")
    try:
        port = int(cfg['server'].get('port', 5001))
    except (TypeError, ValueError) as exc:
        raise TypeError('config.json → server.port 必须是整数') from exc
    if not (1 <= port <= 65535):
        raise ValueError(f'config.json → server.port 超出范围：{port}')
    tls = cfg['server'].get('tls') or {}
    if tls.get('enabled'):
        for name in ('cert', 'key'):
            path = str(tls.get(name) or '')
            path = path if os.path.isabs(path) else os.path.join(BASE_DIR, path)
            if not path or not os.path.isfile(path):
                raise ValueError(f'config.json → server.tls.{name} 文件不存在：{path}')

def _hm_short(sec):
    """秒 → 简短可读（900 → 15 分钟）。仅用于日志/提示文案。"""
    try:
        sec = int(float(sec))
    except (TypeError, ValueError):
        return '--'
    if sec < 60:
        return '%d 秒' % sec
    m, s2 = divmod(sec, 60)
    if m < 60:
        return '%d 分钟' % m if s2 == 0 else '%d 分 %d 秒' % (m, s2)
    h, m = divmod(m, 60)
    return '%d 小时 %d 分' % (h, m) if m else '%d 小时' % h

def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def resolve_dist_dir(server_cfg=None):
    """定位前端生产构建目录。

    优先级：config.json 的 server.web_dist（绝对或相对 BASE_DIR）
            > 项目内 frontend/dist（2026-11-18 前端已并入本仓库）
            > 空（回落到内置 web/ 旧看板）。
    只认真正有 index.html 的目录，避免指错路径时页面 404。
    server.ui = "legacy" 时强制使用旧看板（/legacy 在任何情况下都可访问）。
    """
    server_cfg = server_cfg or {}
    cand = str(server_cfg.get('web_dist') or '').strip()
    cands = []
    if cand:
        cands.append(cand if os.path.isabs(cand) else os.path.join(BASE_DIR, cand))
    cands.append(os.path.join(BASE_DIR, 'frontend', 'dist'))
    for c in cands:
        p = os.path.abspath(c)
        if os.path.isfile(os.path.join(p, 'index.html')):
            return p
    return ''

def norm_user_path(p):
    """规范化用户输入的路径：拒绝 .. 成分，返回绝对路径或 None。

    留样目录 / data.yaml / 新权重都来自界面输入，先过这道门再碰文件系统。
    """
    p = str(p or '').strip().strip('"')
    if not p:
        return None
    if any(seg == '..' for seg in p.replace('/', '\\').split('\\')):
        return None
    return os.path.normpath(os.path.abspath(p))

from core.app_cfg import CfgMixin  # noqa: E402
from core.app_dataset import DatasetMixin  # noqa: E402
from core.app_env import EnvMixin  # noqa: E402
from core.app_prescribe import PrescribeMixin  # noqa: E402
from core.app_relay import RelayMixin  # noqa: E402
from core.app_state import StateMixin  # noqa: E402
from core.app_train import TrainMixin  # noqa: E402


class App(CfgMixin, EnvMixin, RelayMixin, DatasetMixin, TrainMixin, PrescribeMixin, StateMixin):
    def __init__(self, cfg):
        self.cfg = cfg
        self.params = cfg['params']
        self.safety = cfg['safety']
        self.agr_cfg = cfg['agronomy']
        self.plot = cfg['plot']
        self.platform_cfg = cfg['platform']

        os.makedirs(os.path.join(BASE_DIR, 'data'), exist_ok=True)
        st = cfg['storage']
        self.store = Store(os.path.join(BASE_DIR, st['sqlite_path']),
                           keep_mqtt=st.get('keep_mqtt_rows', 5000),
                           keep_sensor=st.get('keep_sensor_rows', 20000))
        self.snap_dir = os.path.join(BASE_DIR, st.get('snapshot_dir', 'data/shots'))
        os.makedirs(self.snap_dir, exist_ok=True)
        self.alerts = AlertNotifier(cfg.get('alerts') or {},
                                    os.path.join(BASE_DIR, 'data'), self.log)

        self.bus = Bus()
        self.lock = threading.RLock()
        self.env = {'valid': False, 'source': '-', 'ts': None}
        # 跳变闸门的重复确认：手改模拟器是大跨度，连续两帧同值就放行，别让旧值卡死页面
        self.jump_gate = quality.SettleGate(need=2)
        self.pest = {'count': 0.0, 'count_low': 0.0, 'count_high': 0.0,
                     'area_pct': None, 'classes': {}, 'source': '-', 'ts': None}
        # 2026-11-19 虫口去抖：最近 5 帧（约 10 秒）的中位数送给决策，压制视觉单帧抖动
        self._count_hist = collections.deque(maxlen=5)
        # 2026-11-23：手动环境值覆盖（IVS 画布图块值与服务端推送不一致时的兜底演示手段）
        self.env_override = {}
        self.last_best_key = None      # 上一帧推荐方案，供决策滞回比较
        self.decision = None
        self.advice = []
        self.price_forecast = None     # 最近一次玉米价格预测（ai_routes.market_forecast 写入）
        self.harvest_estimate = None   # 最近一次收成预估（ai_routes.harvest_estimate 写入）
        self.last_decision_id = None
        self.last_logged = {}          # (best) -> ts，避免每 2 秒刷日志
        self.mqtt_status = {'connected': False, 'text': '未连接', 'msgs': 0, 'last_ts': None,
                            'host': cfg['mqtt']['host'], 'port': cfg['mqtt']['port']}

        self.bridge = MqttBridge(cfg['mqtt'], self.on_mqtt, self.on_mqtt_status, self.log)
        self.vision = Vision(cfg['camera'], cfg['vision'], BASE_DIR, self.on_vision_count, self.log)
        # 2026-11-23：恢复上次热切换的自训权重（否则重启后静默回退到默认 models/best.pt）
        self._restore_model_override()
        self.sim = Simulator(cfg['simulator'], self.ingest_env, self.ingest_pest, self.log)
        self.edge = {}                # 边缘网关心跳：IVS 连接/发现的设备/诊断
        self.channel_states = {}      # 继电器组通道实时状态 {'01': [t,f,f,f]}
        self._last_pest_publish = 0.0
        self._last_advice_key = None
        self._stop = threading.Event()
        self._tick_thread = None
        self.started_at = time.time()

        # ---- 墒情软测量（实验台没有土壤湿度传感器）----
        self.soil_est = float(self.agr_cfg.get('initial_soil_estimate', 62))
        self._soil_ts = time.time()

        # ---- 演示剧本锁定：载入剧本后一段时间内，摄像头结果不覆盖剧本数据 ----
        self.vision_hold_until = 0.0
        self._vision_hold_logged = False

        # ---- 继电器状态（按 config.platform.relays 初始化）----
        self.relays = []
        for r in self.platform_cfg.get('relays', []):
            self.relays.append({
                'id': r.get('id'),
                'name': r.get('name'),
                'device': r.get('device'),
                'plan': r.get('plan'),
                'wired': r.get('wired', True) and bool(r.get('device')),
                'token': r.get('token'),
                'auto_off_s': int(r.get('auto_off_s', 0) or 0),
                'flow_mm_per_h': r.get('flow_mm_per_h'),
                'on': False,
                'since': None,
                'duration_s': None,
                'last_msg': None,
                'ack_ok': None, 'ack_ts': None, 'ack_msg': None,
                'pending': False, 'cmd_ts': None,
                'record_ts': None, 'record_count': 0,
                '_cfg': r,
                '_timer': None,
            })
        self.water_m3 = 0.0
        self.relay_events = 0
        self.last_ack = None          # 最近一条平台/设备回执
        # 2026-11-24：回执超时看门狗 —— 5 秒没回执就回滚，避免“假成功”
        threading.Thread(target=self._ack_watch, daemon=True,
                         name='relay-ack-watch').start()

        # ---- 传感器阈值自动托管（2026-11-23）：越限即动作，不再逐条询问 ----
        # 开关持久化 data/custody.json；阈值可在 config.json 的 custody 段覆盖。
        self.custody = custody_mod.CustodyEngine(self, os.path.join(BASE_DIR, 'data'))
        # ---- 自动执行引擎（2026-11-24）：规则表 + 仲裁器 ----
        # 把 custody 的 5 个阈值并进规则表，页面只保留一个开关（off / hint / auto）。
        # custody 实例保留但强制关闭，避免两套自动系统同时下发命令互相打架。
        self.autopilot = autopilot_mod.Autopilot(self, os.path.join(BASE_DIR, 'data'))
        try:
            if self.custody.enabled:
                self.custody.set_enabled(False)
                self.log('[自动执行] 旧托管已合并进规则引擎并关闭')
        except Exception as ce:
            self.log('[自动执行] 关闭旧托管失败：%s' % ce)

        # ---- 数据集自动留样（识别到病虫存图 + YOLO 标注，供迭代训练）----
        ds = cfg.get('dataset') or {}
        self.dataset_cfg = {
            'auto_save': bool(ds.get('auto_save', False)),
            # 2026-11-24：空背景也留样（治“没人/没虫也报虫”的误报）
            'auto_save_empty': bool(ds.get('auto_save_empty', False)),
            # 2026-11-24：病虫:背景 = 8:2 → 背景上限 = 病虫图数 × 0.2
            'auto_save_bg_ratio': float(ds.get('auto_save_bg_ratio', 0.2) or 0.2),
            'save_dir': ds.get('save_dir') or os.path.join(BASE_DIR, 'data', 'samples'),
            'save_interval_s': int(ds.get('save_interval_s', 10) or 10),
            # 2026-11-17：留样置信度门槛。实测镜头对着室内也会报「玉米螟 0.55」这类误报，
            # 无门槛就会把误报写成训练正样本，越训越差。
            'auto_save_min_conf': float(ds.get('auto_save_min_conf', 0.6) or 0.6),
            # 2026-11-22：严格留样 → 所有框都达标才存、清晰度/亮度过滤、感知哈希去重
            'auto_save_all_boxes': bool(ds.get('auto_save_all_boxes', True)),
            'auto_save_min_sharp': float(ds.get('auto_save_min_sharp', 40.0) or 40.0),
            'auto_save_min_bright': float(ds.get('auto_save_min_bright', 35.0) or 35.0),
            'auto_save_dedup_hamming': int(ds.get('auto_save_dedup_hamming', 5) or 0),
            'auto_save_class_conf': dict(ds.get('auto_save_class_conf') or {}),
        }
        self._ds_recent_hashes = collections.deque(maxlen=300)
        self._last_ds_save = 0.0
        try:
            img_dir = os.path.join(self.dataset_cfg['save_dir'], 'images')
            self.ds_count = len([f for f in os.listdir(img_dir)
                                 if f.lower().endswith(('.jpg', '.jpeg', '.png'))]) \
                if os.path.isdir(img_dir) else 0
        except OSError:
            self.ds_count = 0

        # ---- 迭代训练状态（后台线程跑 ultralytics，看板实时显示进度）----
        self.train_state = {'status': 'idle', 'msg': '尚未开始训练', 'epoch': 0, 'epochs': 0,
                            'best_pt': None, 'data_yaml': None, 'imgsz': None}
        self._train_cancel = threading.Event()   # 2026-11-17：训练可取消

        # ---- 大模型接入（市场行情 / 农情处方审批 / 自定义提示词分析）----
        self.llm = LLMClient(cfg.get('llm') or {})
        self.ai_pending = {}          # ai 处方会话的临时状态（LLM 处方 + 审批意见）

        # ---- 天气接入（免费源：中国天气网 + wttr.in；城市由用户在界面选）----
        self.weather = weather_mod.WeatherService(cfg.get('weather') or {}, self.log)

        # ---- 视觉分流定级：YOLO 类别 → 病害/虫害/其他 关键词表 ----
        self.triage = {}
        self.triage_cfg = (cfg.get('vision') or {}).get('categories') or {}

        # ---- P1 安全：操作员口令 + 配置密钥状态（明文告警 / DPAPI）----
        self.auth = auth_mod.Auth(cfg, BASE_DIR,
                                  cfg['server'].get('host', '127.0.0.1'), self.log)
        self._secret_errors = []       # 由 main() 注入：DPAPI 解不开的字段
        self._sec_cache = None
        self.last_notify = None        # 最近一条 notify 主题消息（链路失联告警等）

        # ---- P3 SSE：状态差分 + 节流（不再每 2 秒推全量 JSON）----
        self._last_pub_state = {}
        self._pending_patch = {}
        self._push_lock = threading.Lock()
        self._push_timer = None
        self._last_push_at = 0.0

    MODEL_JSON_PATH = os.path.join(BASE_DIR, 'data', 'model.json')

    # 指标语义化：单位 / 量程 / 适宜区间 / 状态由后端判定，前端只负责上色
    ENV_META = (
        ('temp', '空气温度', '℃', 0, 45, (18, 32)),
        ('humidity', '空气湿度', '%', 0, 100, (50, 80)),
        ('soil_temp', '土壤温度', '℃', 0, 45, (15, 30)),
        ('soil_moisture', '土壤含水', '%', 0, 100, (65, 85)),
        ('light', '光照强度', 'lx', 0, 12000, (800, 10000)),
        ('co2', 'CO₂', 'ppm', 300, 900, (380, 700)),
    )

# ---------------- Flask ----------------
def create_app(app_state: App):
    flask_app = Flask(__name__, static_folder=None)
    # 反向代理场景：让 request.is_secure / remote_addr 反映代理后的真实值
    if (app_state.cfg.get('server') or {}).get('behind_proxy'):
        from werkzeug.middleware.proxy_fix import ProxyFix
        flask_app.wsgi_app = ProxyFix(flask_app.wsgi_app, x_for=1, x_proto=1,
                                      x_host=1, x_port=1)

    max_mb = int((app_state.cfg.get('server') or {}).get('max_upload_mb', 32) or 32)
    flask_app.config['MAX_CONTENT_LENGTH'] = max_mb * 1024 * 1024

    @flask_app.errorhandler(413)
    def _payload_too_large(_err):
        return jsonify({'ok': False, 'msg': f'上传内容超过 {max_mb} MB 限制'}), 413
    # 2026-11-17：中文不转义 —— 每个汉字从 6 字节降回 3 字节，接口体积普遍小 30~40%
    try:
        flask_app.json.ensure_ascii = False
    except Exception as exc:
        _log_swallowed(None, 'app.py:450', exc)
    cfg = app_state.cfg

    ai_init(app_state)
    flask_app.register_blueprint(ai_bp)
    weather_init(app_state)
    flask_app.register_blueprint(weather_bp)

    # ---------------- P1 鉴权：操作员口令 ----------------
    PUBLIC_PATHS = {'/login', '/api/auth/login', '/api/auth/status', '/api/auth/logout',
                    '/api/health', '/favicon.ico'}

    @flask_app.before_request
    def _auth_guard():
        """绑 127.0.0.1 时默认放行；绑 0.0.0.0 / 局域网时强制登录并按角色授权。"""
        if not app_state.auth.required:
            return None
        path = request.path
        if path in PUBLIC_PATHS:
            return None
        role = app_state.auth.role(request)
        if not role:
            if path.startswith('/api/'):
                return jsonify({'ok': False, 'need_login': True,
                                'msg': '需要登录：请打开 /login'}), 401
            return redirect('/login')
        need = permissions.required_role(request.method, path)
        if permissions.ROLE_ORDER[role] < permissions.ROLE_ORDER[need]:
            return jsonify({'ok': False, 'role': role, 'need_role': need,
                            'msg': f'权限不足：需要 {need} 角色'}), 403
        return None

    @flask_app.after_request
    def _harden(resp):
        # 2026-11-17：dist 的 assets 带内容 hash，可长缓存；index.html 必须每次校验
        path = request.path or ''
        if path.startswith('/assets/'):
            resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        elif path in ('/', '/index.html') or path.startswith('/decision') or path.startswith('/settings'):
            resp.headers['Cache-Control'] = 'no-cache'
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        resp.headers.setdefault('Referrer-Policy', 'same-origin')

        # 2026-11-19：放行本机单页版。桌面那个 .html 用 file:// 双击打开时，浏览器发来的
        # Origin 是字符串 "null"，没有 CORS 头的话 fetch('/api/state') 会被拦在响应到达之前
        # （页面只能退到内置快照）。这里只对 /api/ 路径回显本机来源，且不回传 credentials，
        # 避免把接口开给任意网站；跨域来源一律不加头，等于维持原来的同源策略。
        origin = request.headers.get('Origin') or ''
        if origin and path.startswith('/api/'):
            is_local = (origin == 'null'
                        or origin.startswith('http://127.0.0.1:')
                        or origin.startswith('http://localhost:'))
            if is_local:
                resp.headers['Access-Control-Allow-Origin'] = origin
                resp.headers.setdefault('Vary', 'Origin')
                resp.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
                resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
                resp.headers['Access-Control-Max-Age'] = '600'
        return resp

    register_pages(flask_app, app_state)

    routes_auth.register(flask_app, app_state)

    # ---------------- P1 密钥安全 ----------------

    # ---------------- P2 行情数据源 ----------------

    # ---------------- P2 统一留痕时间线 ----------------
    routes_data.register(flask_app, app_state)

    # ---------------- 2026-11-17：监控大屏 /console ----------------

    routes_exec.register(flask_app, app_state)

    routes_camera.register(flask_app, app_state)

    # 2026-11-24：拍照识别 —— 存一张带框的照片，并回传当前这一帧的检测明细，
    # 给右侧「虫害识别详情」显示「拍了什么 / 认出了什么虫 / 照片」。

    # 2026-11-17：日志从 /api/state 拆出，支持按自增 id 增量拉取

    # 最新一帧检测明细（只给实时画面页，避免总览背 8KB 的 boxes）

    routes_model.register(flask_app, app_state)

    # ---------------- 大模型 AI 接口 ----------------
    routes_ops.register(flask_app, app_state)

    # ---------------- 打开网页自动拉起 MQTT 数据链路（2026-11-21） ----------------
    @flask_app.route('/api/link/ensure')
    def link_ensure():
        """一屏总览打开时调用：mosquitto / 翻译桥 / 数据网关 缺谁补谁，幂等。

        - 翻译桥不在 → 立即拉起（不依赖 IVS）。
        - 网关不在 → 只在 IVS 画布端口可达时拉起（画布没通电拉了也白拉）。
        - mosquitto 服务停了 → 尝试 net start（无管理员权限会失败，返回提示）。
        进程检测用 psutil 按 cmdline 匹配，与 启动数据网关.bat 同口径。
        """
        import subprocess

        import psutil

        out = {'ok': True, 'ts': time.strftime('%Y-%m-%d %H:%M:%S')}
        data_dir = os.path.join(BASE_DIR, 'data')
        os.makedirs(data_dir, exist_ok=True)

        procs = []
        for p in psutil.process_iter(['pid', 'cmdline']):
            try:
                procs.append(' '.join(p.info['cmdline'] or []))
            except Exception:
                continue

        # [0] mosquitto 服务
        mq_ok = False
        mq_started = False
        mq_note = ''
        try:
            r = subprocess.run(['sc', 'query', 'mosquitto'], capture_output=True,
                               timeout=4, creationflags=0x08000000)
            mq_ok = b'RUNNING' in r.stdout
            if not mq_ok:
                r2 = subprocess.run(['net', 'start', 'mosquitto'], capture_output=True,
                                    timeout=15, creationflags=0x08000000)
                txt = (r2.stdout or b'').decode('gbk', 'replace') + (r2.stderr or b'').decode('gbk', 'replace')
                mq_started = ('RUNNING' in txt) or ('已经启动' in txt) or ('服务已经启动' in txt)
                if not mq_started:
                    mq_note = '服务没在跑且无权限自动启动（可在服务里手动启动 mosquitto）'
        except Exception as exc:
            mq_note = '检查失败：%s' % str(exc)[:80]
        out['mosquitto'] = {'running': mq_ok, 'started': mq_started, 'note': mq_note}

        # [1] IVS 画布端口（网关的拉起前提）
        ivs_port = 4000
        try:
            with open(os.path.join(data_dir, 'ivs_port.json'), encoding='utf-8') as f:
                ivs_port = int(json.load(f).get('ivs_port') or 4000)
        except Exception as exc:
            _log_swallowed(None, 'app.py:590', exc)
        ivs_up = False
        try:
            s = socket.socket()
            s.settimeout(1.2)
            ivs_up = (s.connect_ex(('192.168.56.1', ivs_port)) == 0)
            s.close()
        except Exception as exc:
            _log_swallowed(None, 'app.py:598', exc)
        out['ivs'] = {'ip': '192.168.56.1', 'port': ivs_port, 'up': ivs_up}

        # [2] 翻译桥 hemou_link.py
        link_ok = any('hemou_link.py' in cl for cl in procs)
        link_started = False
        link_err = ''
        if not link_ok:
            try:
                subprocess.Popen(_script_cmd('hemou_link.py'),
                                 cwd=BASE_DIR, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=0x08000000)
                link_started = True
                link_ok = True
            except Exception as exc:
                link_err = str(exc)[:120]
        out['link'] = {'running': link_ok, 'started': link_started, 'error': link_err}

        # [3] 数据网关 edge_gateway.py（只吃 --ivs-ip/--ivs-port/--mqtt-* 参数，与 bat 同口径）
        gw_ok = any('edge_gateway.py' in cl for cl in procs)
        gw_started = False
        gw_err = ''
        gw_note = ''
        if not gw_ok and ivs_up:
            m = app_state.cfg.get('mqtt') or {}
            try:
                outf = open(os.path.join(data_dir, 'gateway.out.log'), 'ab')
                errf = open(os.path.join(data_dir, 'gateway.log'), 'ab')
                subprocess.Popen(_script_cmd('gateway/edge_gateway.py') +
                                 ['--ivs-ip', '192.168.56.1', '--ivs-port', str(ivs_port),
                                  '--mqtt-host', str(m.get('host') or '127.0.0.1'),
                                  '--mqtt-port', str(m.get('port') or 1883)],
                                 cwd=ivs_sync.GATEWAY_DIR,
                                 stdout=outf, stderr=errf, creationflags=0x08000000)
                gw_started = True
                gw_ok = True
            except Exception as exc:
                gw_err = str(exc)[:120]
        elif not gw_ok:
            gw_note = 'IVS 画布未运行（先打开 IVS 并点「开始运行」），网关等画布起来后刷新页面自动拉起'
        out['gateway'] = {'running': gw_ok, 'started': gw_started,
                          'error': gw_err, 'note': gw_note}
        return jsonify(out)

    # ---------------- 演示保障：画布 ↔ 网页 同步自检 ----------------

    # ---------------- 手动环境值覆盖（2026-11-23） ----------------

    # ---------------- 一键自动匹配：网关端口自愈（2026-11-23） ----------------
    @flask_app.route('/api/gateway/auto_match')
    def gateway_auto_match():
        """自动匹配虚拟仿真平台（IVS 画布）网关并恢复同步，网页顶端【⚡ 自动匹配】调用。

        自愈流水线：
          1. 扫描 192.168.56.1 的 4000~4010 端口，找到画布实际监听口（端口漂移自愈）；
          2. 与 data/ivs_port.json、gateway/runtime_config.json 的配置比对，漂移则回写两处配置；
          3. 检查网关进程（edge_gateway.py）：不在则拉起；在但 --ivs-port 与实际端口不符则
             终止后按正确端口重启（老进程连死端口就是"感知层数据不同步"的典型根因）；
          4. 补拉 mosquitto / 翻译桥（缺谁补谁）；
          5. 最后新开 IVS 会话跑一次 ivs_sync.check 逐项核对，返回完整报告。
        """
        import subprocess

        import psutil

        out = {'ok': False, 'ts': time.strftime('%Y-%m-%d %H:%M:%S')}
        data_dir = os.path.join(BASE_DIR, 'data')
        gw_dir = ivs_sync.GATEWAY_DIR
        os.makedirs(data_dir, exist_ok=True)
        changed = []

        # [1] 扫描画布端口（两个候选网卡：VirtualBox host-only 与本机回环，画布启动时绑哪个不定）
        # 注意：TCP connect 成功 ≠ 画布（QQ 等程序会恰好占用同号端口）→ 必须用 IVS 协议 PING 验证应答
        candidates = []
        # 2026-11-24：IVS 可能绑到 Wi-Fi/其它网卡，先把实际在应答的地址放进来
        try:
            for _ip, _port in ivs_sync.discover_endpoints():
                candidates.append({'ip': _ip, 'port': _port})
        except Exception as exc:
            _log_swallowed(None, 'app.py:677', exc)
        for ip in ('192.168.56.1', '127.0.0.1'):
            for port in range(4000, 4011):
                if any(c['ip'] == ip and c['port'] == port for c in candidates):
                    continue
                s = socket.socket()
                s.settimeout(0.35)
                try:
                    if s.connect_ex((ip, port)) != 0:
                        continue
                except OSError:
                    continue
                finally:
                    s.close()
                # 协议握手：发 9 字节 PING 帧，1.2 秒内收到 0xB5..0x5B 帧才算真画布
                try:
                    s = socket.socket()
                    s.settimeout(1.2)
                    s.connect((ip, port))
                    s.sendall(b'\xA5\x00\x00\xFF\xFF\xFF\xFF\xFF\x5A')
                    buf = s.recv(512)
                    s.close()
                    if buf and b'\xB5' in buf and b'\x5B' in buf:
                        candidates.append({'ip': ip, 'port': port})
                except OSError:
                    try:
                        s.close()
                    except OSError:
                        pass
        out['ports_found'] = candidates
        if not candidates:
            out['msg'] = ('192.168.56.1 / 127.0.0.1 的 4000~4010 端口都没有 IVS 协议应答：'
                          '画布没在运行（IVS 打开并点「开始运行」后再试）。'
                          '若端口被 QQ 等程序冒占，本检测也能正确排除。')
            return jsonify(out)

        # [2] 目标端口：优先沿用 ivs_port.json 里且仍在线的；否则取扫到的第一个
        cfg_path = os.path.join(gw_dir, 'runtime_config.json')
        ivs_port_path = os.path.join(data_dir, 'ivs_port.json')
        try:
            rcfg = json.load(open(cfg_path, encoding='utf-8')) or {}
        except Exception:
            rcfg = {}
        try:
            jport = int(json.load(open(ivs_port_path, encoding='utf-8')).get('ivs_port') or 0)
        except Exception:
            jport = 0
        old_cfg_port = int(rcfg.get('ivs_port') or 4000)
        old_cfg_ip = str(rcfg.get('ivs_ip') or '192.168.56.1')
        # 目标：优先沿用 ivs_port.json 记录且通过协议验证的；否则取第一个验证通过的画布
        cand_match = [c for c in candidates if c['port'] == jport] or candidates
        target = cand_match[0]
        out['target_ip'] = target['ip']
        out['target_port'] = target['port']
        out['port_drift'] = (old_cfg_port != target['port']) or (old_cfg_ip != target['ip']) or (jport != target['port'])

        # [3] 回写两处配置（只有变化才写；ip 也要写，画布可能绑 127.0.0.1 或 host-only）
        if old_cfg_port != target['port'] or old_cfg_ip != target['ip']:
            rcfg['ivs_port'] = target['port']
            rcfg['ivs_ip'] = target['ip']
            try:
                json.dump(rcfg, open(cfg_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
                changed.append('runtime_config.json %s:%s→%s:%s'
                               % (old_cfg_ip, old_cfg_port, target['ip'], target['port']))
            except Exception as exc:
                out['cfg_error'] = str(exc)[:120]
        if jport != target['port']:
            try:
                json.dump({'ivs_port': target['port'], 'ivs_ip': target['ip'], 'ts': out['ts']},
                          open(ivs_port_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
                changed.append('ivs_port.json %s→%s' % (jport or '无', target['port']))
            except Exception as exc:
                _log_swallowed(None, 'app.py:749', exc)
        out['changed'] = changed

        # [4] 网关进程：全部清掉再拉起唯一一个（2026-11-23 实测：双网关互抢 IVS 会话 → 页面冻结在旧值）
        killed = []
        for p in psutil.process_iter(['pid', 'cmdline']):
            try:
                cl = ' '.join(p.info['cmdline'] or [])
                # 只认真网关：脚本名 + 启动参数形态齐全，避免误杀 cmdline 里恰好含关键字的诊断脚本
                if 'edge_gateway.py' in cl and '--ivs-port' in cl:
                    psutil.Process(p.info['pid']).terminate()
                    killed.append(p.info['pid'])
            except Exception:
                continue
        for pid in killed:
            try:
                psutil.Process(pid).wait(timeout=5)
            except Exception as exc:
                _log_swallowed(None, 'app.py:767', exc)
        gw_action = ('restarted(cleared %d)' % len(killed)) if killed else 'started'
        m = (app_state.cfg.get('mqtt') or {})
        try:
            outf = open(os.path.join(data_dir, 'gateway.out.log'), 'ab')
            errf = open(os.path.join(data_dir, 'gateway.log'), 'ab')
            subprocess.Popen(_script_cmd('gateway/edge_gateway.py') +
                             ['--ivs-ip', target['ip'], '--ivs-port', str(target['port']),
                              '--mqtt-host', str(m.get('host') or '127.0.0.1'),
                              '--mqtt-port', str(m.get('port') or 1883)],
                             cwd=gw_dir, stdout=outf, stderr=errf,
                             creationflags=0x08000000)
            time.sleep(3.0)
        except Exception as exc:
            out['gw_error'] = str(exc)[:120]
        out['gateway'] = {'action': gw_action}

        # [5] 补拉翻译桥 / mosquitto（复用 link_ensure 的幂等逻辑），再复检同步
        try:
            ensure = link_ensure()
            # link_ensure 是路由函数，直接调用返回 jsonify Response，取回内层 dict
            ensure = ensure.get_json(silent=True) if hasattr(ensure, 'get_json') else {}
        except Exception as exc:
            ensure = {'error': str(exc)[:120]}
        out['ensure'] = {'mosquitto': (ensure.get('mosquitto') or {}).get('running'),
                         'link': (ensure.get('link') or {}).get('running'),
                         'ivs': ensure.get('ivs')}
        time.sleep(1.5)
        try:
            ivs_sync.request_reconnect()
        except Exception as exc:
            _log_swallowed(None, 'app.py:798', exc)
        time.sleep(1.5)
        with app_state.lock:
            env = dict(app_state.env or {})
        sync = ivs_sync.check(env)
        out['sync'] = sync
        out['ok'] = bool(sync.get('ok'))
        out['msg'] = sync.get('msg') or ('已匹配网关端口 %s' % target)
        return jsonify(out)

    audit_mod.register(flask_app, app_state)
    return flask_app

def _console(msg):
    """无控制台打包（console=False）时 sys.stdout 为 None，安全降级。"""
    stream = sys.stdout
    if stream is not None:
        stream.write(msg + '\n')
        stream.flush()

def _port_busy(host, port):
    """端口上是否已经有服务在监听。

    Windows 的 SO_REUSEADDR 允许多个进程绑同一个端口（不报「端口被占用」），
    多开就会抢 USB 摄像头、抢 SQLite 写锁，表现是页面转圈 / 打不开。
    所以启动前必须先主动探测，抢不到就直接退出去，只留一个实例。
    """
    probe_host = '127.0.0.1' if host in ('', '0.0.0.0', '::') else host
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.8)
    try:
        return s.connect_ex((probe_host, port)) == 0
    finally:
        s.close()

def main():
    cfg, secret_errors = load_config()
    host = cfg['server'].get('host', '127.0.0.1')
    port = int(cfg['server'].get('port', 5001))
    # 生产形态：同源托管 Vue 构建产物（找不到则回落内置旧看板）
    global DIST_DIR
    DIST_DIR = resolve_dist_dir(cfg.get('server'))
    tls = cfg['server'].get('tls') or {}
    ssl_context = None
    if tls.get('enabled'):
        cert = str(tls.get('cert') or '')
        key = str(tls.get('key') or '')
        cert = cert if os.path.isabs(cert) else os.path.join(BASE_DIR, cert)
        key = key if os.path.isabs(key) else os.path.join(BASE_DIR, key)
        ssl_context = (cert, key)
    shown_host = '127.0.0.1' if host in ('', '0.0.0.0', '::') else host
    url = '%s://%s:%d/' % ('https' if ssl_context else 'http', shown_host, port)
    want_browser = (cfg['server'].get('open_browser', True)
                    and os.environ.get('HEMOU_NO_BROWSER') != '1')

    if _port_busy(host, port):
        _console('[!] 端口 %d 上已经有后台在运行了 -> %s' % (port, url))
        _console('    直接打开上面的地址即可；页面异常时先关掉旧的控制台窗口，再运行 重启后台.bat')
        if want_browser:
            webbrowser.open(url)
        return

    # 打包态：data/ 还不存在（源码态早就有了，所以这个坑一直没暴露）。
    # PID_PATH 在 App(cfg) 之前就要写，必须先建目录，否则 FileNotFoundError。
    os.makedirs(os.path.dirname(PID_PATH), exist_ok=True)
    with open(PID_PATH, 'w', encoding='utf-8') as f:
        f.write(str(os.getpid()))
    try:
        state = App(cfg)
        state._secret_errors = secret_errors
        for err in secret_errors:
            state.log('[安全] 密钥解密失败（换机器/换 Windows 用户会导致此问题）：%s' % err)
        if getattr(state.store, 'migration_backup', None):
            state.log(f'[数据] 已从旧版数据库升级，升级前备份：{state.store.migration_backup}')
        # 每次启动检查一次自动备份（24 小时内只做一次，默认不含图片资产）
        try:
            from core import backup as backup_mod
            backup_mod.auto_backup_if_due(
                os.path.join(BASE_DIR, 'data'), interval_h=24, keep=7, logger=state.log)
        except Exception as exc:                              # noqa: BLE001
            state.log(f'[备份] 自动备份初始化失败：{exc}')
        # 开启鉴权但没有口令时，生成一个并落盘；同时持久化 secret / 哈希
        state.auth.bootstrap()
        if state.auth.required or state.auth.has_password() or state.auth.cfg.get('secret'):
            state.save_cfg()
        state.start()
        flask_app = create_app(state)
        if want_browser:
            threading.Timer(1.2, lambda: webbrowser.open(url)).start()
        state.log('看板地址 %s  （Ctrl+C 退出）' % url)
        if DIST_DIR:
            state.log('[前端] 生产形态：托管已构建的前端 %s' % DIST_DIR)
        else:
            state.log('[前端] 未找到前端构建产物，回落到内置旧看板 web/（需自行运行前端 dev server）')
        if state.auth.required:
            state.log('[安全] 已开启口令登录：首次访问会跳转 /login')
        try:
            flask_app.run(host=host, port=port, threaded=True, use_reloader=False,
                          ssl_context=ssl_context)
        finally:
            state.shutdown()
    finally:
        try:
            with open(PID_PATH, 'r', encoding='utf-8') as f:
                if f.read().strip() == str(os.getpid()):
                    os.remove(PID_PATH)
        except OSError:
            pass

if __name__ == '__main__':
    if '--run-bundled' in sys.argv:
        sys.exit(_run_bundled(sys.argv[sys.argv.index('--run-bundled') + 1:]))
    main()
