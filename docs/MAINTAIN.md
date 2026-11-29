# 半年后自己看的操作手册（MAINTAIN）

> 对应指令包 `6.9` 九项。目标：**不看全部代码，也能改界面 / 加接口 / 改逻辑 / 换模型 / 重新发版**。

## 一、这套系统的结构（30 秒版）

```text
仿真平台(IVS) ──► gateway/edge_gateway.py ──MQTT──► app.py
                                                     │
摄像头 ──► core/vision.py (YOLOv8) ──────────────────┤
                                                     ▼
                                            core/store.py (SQLite)
                                                     │
浏览器 ◄── SSE/HTTP ◄── app.py (Flask 5001) ◄── core/decision.py 等业务模块
```

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 入口 | `app.py`（756 行） | `BASE_DIR` / 常量 / `class App` 装配 / `create_app` / `main` |
| 路由 | `core/routes_*.py`（7 个） | 只解析参数 + 调 `app_state` 方法；**不写业务** |
| 业务分片 | `core/app_*.py`（7 个 mixin） | `App` 的方法按主题拆开，`__init__` 仍在 `app.py` |
| 业务模块 | `core/*.py`（vision / decision / store / weather / custody …） | 纯业务，可单独 import 测试 |
| 工具 | `core/util_fs.py` | 文件/图像小工具（哈希、清晰度、磁盘信息） |
| 前端 | `web/总览-单页版.html` | 手写单文件，无构建链 |

**依赖方向**：`routes_* → app_state 方法 → core 模块`。反向（core 模块 import app）只允许在
`core/app_*.py`、`core/routes_*.py`、`core/util_fs.py` 三处，且都是 `from app import 常量`。

## 二、加一个新接口（三步，照做就行）

1. 选一个已存在的 `core/routes_*.py`（按主题），在 `register()` 里加函数：

```python
@flask_app.route('/api/your/thing')
def your_thing():
    """一句话说明这个接口干嘛。"""
    return jsonify({'ok': True, 'data': app_state.build_state()})
```

2. 如果逻辑超过 15 行，别写在路由里 —— 在对应的 `core/app_*.py` mixin 里加方法，
   路由只写 `return jsonify(app_state.your_method(request.get_json(silent=True) or {}))`。
3. 跑验收：

```powershell
$py="python"
& $py scripts\verify_all.py          # 必须 7/7
```
新增的接口记得在 `tests/contracts/api_snapshot.py` 的 `POST_BODIES` 里补一条，然后重新录制快照
（`cd .testsandbox; & $py ..\tests\contracts\api_snapshot.py record`）并更新 `docs/GUARD_HASHES.txt`。

## 三、改界面

- 只改 `web/总览-单页版.html`（**单文件**，6315 行；CSS 在 `<style>`、JS 在尾部 `<script>`）
- 改完：用户 **Ctrl+F5**；不需要重启后端
- 页面用的接口地址是相对路径，`file://` 直开时靠后端 CORS 头放行（只放行本机来源）
- 不要动 `web/console/`（那是另一套控制台，路由 `/console`）

## 四、改决策逻辑（PDI / 四方案净收益）

- 入口：`core/decision.py::evaluate(env, pest, params, safety, area_mu, threshold)`
- 参数来自 `config.json` 的 `params` / `safety` 段，代码里**不要硬编码**阈值
- 改完先跑单测式验证：`python -c "from core import decision; print(decision.evaluate(...))"`
- 想看落盘效果：`data/hemou.db` 的 `decision_log` 表（`sqlite3` 或 DB Browser）

## 五、换模型（YOLO 权重）

| 步骤 | 做法 |
| --- | --- |
| 1 | 把 `.pt` 放进 `models/`（或任意路径，界面里选） |
| 2 | 网页「模型」区热切换 → 成功后写 `data/model.json`，重启自动恢复 |
| 3 | 换完看 `data/backend.log` 的 `[视觉]` 行，确认加载的确实是新权重 |
| 注意 | 类别名要与 `config.json → vision.categories` 的关键词对得上，否则分流定级会报"其他" |

## 六、摄像头打不开时的排查顺序（照抄，别猜）

1. `Get-CimInstance Win32_PnPEntity | ? PNPDeviceID -match 'VID_3277'` 看错误码：
   - **22** = 设备被禁用 → 管理员 PowerShell 跑
     `Enable-PnpDevice -InstanceId 'USB\VID_3277&PID_0096&MI_00\7&EAD33BB&0&0000' -Confirm:$false`
     （启用后**不用重启后端**，采集线程 1.5 秒重试会自动接回）
   - **43** = 设备报故障 → 设备管理器禁用再启用
   - **45** = 幽灵设备 → 物理上没连，换线换口
2. 看 `data/backend.log` 的 `[摄像头诊断]` 行：`请求MJPG=True 实际FOURCC=YUY2` 属正常（驱动只给 YUY2）
3. 网页顶部「⇄ 换镜头」可切内置 / USB；**不要靠 index 猜类型**（DirectShow 枚举顺序会变）

## 七、配置在哪、怎么改

| 配置 | 位置 | 谁写 |
| --- | --- | --- |
| 主配置 | `config.json`（29 KB，1275 行） | 人工编辑，或界面操作 → `App.save_cfg()` |
| 网关连接 | `gateway/runtime_config.json` | 网关自己 + `/api/gateway/auto_match` 自愈 |
| 网关设备表 | `gateway/devices_config.json` | 人工 / 网关 |
| 密钥 | `config.json` 里的 `mqtt.password` / `llm.api_key` | 界面「系统安全」一键 DPAPI 加密（存 `dpapi:v1:...`） |

⚠️ `save_cfg()` 会**丢掉 `canvas` 段**（历史妥协），所以 `core/ivs_sync.py` 有兜底读取。
改配置前先备份 `config.json`。

## 八、日志与诊断

| 日志 | 位置 | 轮转 |
| --- | --- | --- |
| 后台 | `data/backend.log` | 5 MB → `.1` `.2` |
| 网关 | `data/gateway.log` / `gateway.out.log` | 无 |
| 链路桥 | `data/link.log` | `RotatingFileHandler` |

**没有界面的情况下**：`type data\backend.log | Select-String '摄像头|视觉|自动执行|安全'`
`data/backend_console.err.log` 里有启动期 traceback。

## 九、回滚（三种，按粒度选）

| 场景 | 命令 |
| --- | --- |
| 回到整理前 | `git reset --hard pre-cleanup` + `git clean -fd`（先 `git clean -n` 看清单） |
| 回到某一刀 | `git reset --hard step-routes-ok`（或 `step-app-mixin-ok` / `step-utilfs-ok` / `step-pages-ok`） |
| 只回退某个文件 | `git checkout <tag> -- core/app_relay.py` |

也可以不依赖 git：`_优化前备份-20261124-2255/`、`*.step1bak_*`、`*.bak-routes` / `*.bak-mixin` / `*.bak-utilfs` / `*.bak-pages` 都在磁盘上。

## 十、验收三件套（每次改完都跑）

```powershell
$py="python"
& $py scripts\verify_all.py          # 总闸：尺子自检 + 沙箱 + 导入 + ruff + 快照 + 冒烟 + 桌面
& $py scripts\data_guard.py -o docs\DATA_GUARD_AFTER.txt   # 数据区对账
git status --porcelain               # 必须干净
```

`verify_all` 第 3 步若报"ruff 规则增量超限"，看 `docs/RUFF_BASELINE.txt` 的 `ALLOW` 行：
每条允许项都必须有理由，新增告警要先想清楚是"搬移的机械产物"还是"真的变差了"。
