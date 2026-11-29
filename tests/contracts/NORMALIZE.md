# 快照归一化规则（NORMALIZE）

> 对应指令包 `4.2`。**录制与比对共用同一份规则**（实现见 `api_snapshot.py::normalize`）。
> 没有这份规则，快照必出大量"假红"，执行者就会靠放宽比对来消红 —— 那是作弊（禁令 8）。

## 一、覆盖档位（4.6）

本项目 92 条路由、含 SSE / MJPEG / 推理 / 训练 / 相机设备操作 → **分级档**：

| 档 | 端点 | 要求 |
| --- | --- | --- |
| 高风险（全录正常 + 错误分支） | 继电器 `/api/relay`、`/api/confirm`、`/api/interlock`、`/api/relay/reset`、`/api/custody`、`/api/autopilot`、`/api/prescription/adopt`、`/api/plot`、`/api/scenario`、`/api/env/override`、`/api/detection`、`/api/vision/*`、`/api/dataset`（写）、`/api/model/*`、鉴权 4 条 | 正常 + 坏 JSON + 缺参 |
| 一般（只录正常路径） | 其余 GET / POST | 正常路径 |
| 不可快照（标注 partial） | `/api/stream`（SSE）、`/video`（MJPEG） | 只录"能连上且首字节是预期类型" |
| **主动跳过**（硬件/外部进程/训练） | `/api/camera`、`/api/camera/scan`、`/api/camera/switch`、`/api/camera/quality`、`/api/train`、`/api/link/ensure`、`/api/sync/check`、`/api/sync/reconnect`、`/api/gateway/auto_match` | 记录为 `skipped` + 理由，报告必须列明 |

跳过理由（逐条）：
- `/api/camera*`：会 `cv2.VideoCapture.open()` 真实设备，DSHOW 抢句柄会让进程直接死（交接说明 9.6-② 有实证）。
- `/api/train`：会起后台训练线程加载 110 MB 权重。
- `/api/link/ensure`：会 `subprocess` 启动 `hemou_link.py` 真实进程。
- `/api/sync/*`、`/api/gateway/auto_match`：会 TCP 连真实 IVS `192.168.56.1:4000` / 写网关配置，耗时且不确定。
- `/api/stream`、`/video`：无限流，test_client 会挂住。

## 二、归一化规则（逐条，录制与比对都必须套用）

| # | 类别 | 规则 |
| --- | --- | --- |
| N1 | 时间字段 | 键名 ∈ `{ts,time,mtime,since,at,last_ts,fetched_at,updated_at,created_at,started_at,expire}` 或以 `_ts` / `_at` 结尾 → 值替换为 `"<TS>"` |
| N2 | 易失数值 | 键名 ∈ `{fps,infer_ms,ms,uptime_s,pid,size_mb,disk_free_gb,disk_total_gb,elapsed,rss_mb,cpu,load1,load5,pkts,msgs,audit_rows}` → 值替换为 `"<NUM>"` |
| N3 | 浮点 | 其余 float/int 按 `round(v, 3)`；`bool` 不参与 |
| N4 | 绝对路径 | 字符串里的 `X:\...` 段替换为 `"<PATH>"`（桌面端必须，安装目录/用户目录逐机不同） |
| N5 | 日期时间串 | `\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}` → `<TS>`；纯日期 `\d{4}-\d{2}-\d{2}` → `<DATE>` |
| N6 | 长哈希/ID | 连续 hex ≥ 32 位 → `<HEX>` |
| N7 | 消息号 | `-` 后接 ≥10 位数字（`state-1795538669825` / `relay-1-1795…`）→ `-<MS>` |
| N8 | 字典键序 | 输出前按 key 排序（JSON 键序无语义） |
| N9 | 列表顺序 | **不排序**（业务顺序有意义，如告警列表、时间线） |
| N10 | 二进制/大文本响应 | 正文 >64 KB 时只存 `len + sha256`，不存正文 |
| N11 | JSON 正文长度 | **不比对** `len`（字节长度随归一化前的数字位数变化，只看解析后结构） |
| N12 | 结构指纹端点 | `/api/weather*`、`/api/ai/market/live`（外网数据）只存 `json_shape`：保留键名与层级；列表统一为 `<LIST>`，布尔为 `<BOOL>`，叶子值为 `<STR>` / `<NUM>` / `<NULL>`（缓存、在线状态、布尔标记都会变） |
| N13 | 运行历史端点 | `/api/timeline`、`/api/history`、`/api/logs`、`/api/ai/logs`、`/api/audit` 只比对 `status` / `ctype`；行数与字段出现情况随本次运行变化，不作为契约（详情见 `api_snapshot.py::DIGEST_ONLY_PREFIXES`） |
| N14 | 文本响应换行 | `text/html`、`text/css`、`application/javascript`、`text/javascript` 的正文先 `CRLF → LF`，再算 `len` / `sha256` / `text`；换行风格由 `git autocrlf` 与平台决定，不能当接口契约 |

## 三、被显式排除、不参与比对的字段

| 端点 / 字段 | 原因 |
| --- | --- |
| `/api/state` → `env.valid / env.ts` | 依赖真实 MQTT 数据源，沙箱无 broker |
| `/api/state` → `camera.*` | 沙箱不打开摄像头（`auto_start=false`），真实环境有设备时不同 |
| `/api/state` → `weather.*` | 依赖外网天气接口，离线/限流时 `ok` 与 `msg` 会变 |
| `/api/state` → `uptime_s` | 进程运行时长（N2 已归一） |
| `/api/history`、`/api/timeline`、`/api/logs` | 沙箱 DB 为空，真实库有历史数据；只比对结构 |
| `/api/weather*` | 网络数据（录制时离线 → 缓存为空），只比对结构与 `ok` 字段 |
| `/api/ai/*` | 沙箱把 `llm.api_key` 置空 → 全部走「未配置」确定性分支，不走外网 |

## 四、变异自检（4.3）

录制完成后必须做一次：
1. `git status --porcelain` 必须为空；
2. 故意改快照里 3 处（一个字段值 / 一个状态码 / 删一个字段）；
3. 跑 `compare` → **必须三处全红且定位到具体字段路径**；
4. 还原，`git status --porcelain` 再次为空，再跑 `compare` → 全绿。

变异不报红的比对工具等于没有。此项结果写入 `docs/TEST_BASELINE.txt`。
