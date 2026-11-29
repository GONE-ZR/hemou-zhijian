# 数据区结构快照（DATA_SHAPE）

> 对应指令包 `六.2`：数据格式版本号是"升级不炸"的前提。本文件记录**现状**，不含改动。

## 一、数据区总览

根目录：`path\to\hemou-zhijian\data\`（跟随 `BASE_DIR`，不是 `%APPDATA%`）

| 类型 | 文件 | 说明 |
| --- | --- | --- |
| SQLite 主库 | `hemou.db` | 时序数据 + 日志 + AI 留痕 + 操作审计，单文件免安装；带 `PRAGMA user_version` |
| 备份 | `backups/hemou-backup-*.zip` | 启动时按需自动备份，保留最近 7 份 |
| SQLite WAL | `hemou.db-wal`（≈4.1 MB）、`hemou.db-shm` | 运行期产生，正常退出会 checkpoint |
| 抓帧 | `shots/shot_*.jpg`、`shots/cap_*.jpg` | 手动抓帧 / 诊断留图 |
| 状态持久化 | `model.json` | 上次热切换的权重路径（重启自动恢复） |
| 状态持久化 | `custody.json` | 旧阈值托管的开关（已并入 autopilot 并强制关闭） |
| 状态持久化 | `autopilot.json` | 自动执行引擎的规则开关 |
| 状态持久化 | `canvas.json` | IVS 画布后端缓存（`save_cfg()` 会丢掉 config 里的 canvas 段） |
| 状态持久化 | `alerts_state.json` | 告警 webhook 去重时间戳 |
| 状态持久化 | `ivs_port.json` | IVS 实际监听端口（网关自愈用） |
| 缓存 | `weather_cache.json` | 天气接口缓存（过期后台刷新） |
| 日志 | `backend.log`（当前 3.2 MB，5 MB 轮转 → `.1` `.2`） | 后台业务日志 |
| 日志 | `gateway.log` / `gateway.out.log` | 网关子进程 stdout/stderr |
| 日志 | `link.log`（`RotatingFileHandler`） | 链路桥 |
| 进程 | `server.pid` | 单实例与「重启后台.bat」用 |

## 二、SQLite 现状

| 项 | 现状 |
| --- | --- |
| 存储库 | `sqlite3` 标准库，无 ORM |
| 建表 | `core/store.py` 启动时 `CREATE TABLE IF NOT EXISTS` |
| 老库兼容 | 缺列时 `ALTER TABLE ... ADD COLUMN` 自动补（`soil_temp` / `co2` / `soil_source` 就是这样加的） |
| `schema_version` | `PRAGMA user_version`，当前值见 `core/version.py::SCHEMA_VERSION`（=2） |
| 审计表 | `audit_log`：时间、IP、方法、路径、状态码、操作者、耗时；只记写操作，不记请求体 |
| 升级保护 | 检测到旧库时先用 sqlite backup API 生成 `hemou.db.bak-v0-时间戳`，再补列、写版本 |
| 版本过高 | 数据库版本高于程序支持版本时拒绝启动，并给出明确提示 |
| 保留策略 | `keep_mqtt_rows: 5000` / `keep_sensor_rows: 20000`（config.json → storage） |

## 三、结论与现状

1. **已有版本标识**：启动时读取 `PRAGMA user_version`；旧库先备份再迁移，版本过高直接拒绝启动。
2. **WAL 已收敛**：正常退出走 `App.shutdown()` → `Store.close()` → `PRAGMA wal_checkpoint(TRUNCATE)`。
3. **数据区可整体搬迁**：所有路径都由 `BASE_DIR` 派生，把整个项目目录拷走即可（`data/` 跟着走）。
4. **备份**：推荐 `python scripts/backup.py`（SQLite 在线备份，运行中也安全）；
   后台每次启动还会按需自动备份到 `data/backups/`，保留最近 7 份。

## 四、本轮对数据区的操作记录

| 时间（2026-11-25） | 操作 | 结果 |
| --- | --- | --- |
| 00:39 | 生成基线 `docs/DATA_GUARD.txt`（17 文件 / 静态 10 + 动态 7） | 静态清单哈希 `27be6fb8…` |
| 整理全程 | 所有测试、快照、冒烟 | **只在 `.testsandbox/` 的独立 data/ 里跑**，真实 `data/` 零写入 |
| 01:0x | 收尾复核 `docs/DATA_GUARD_AFTER.txt` | 文件清单一致（10/10）；**只有 `hemou.db` 5292032 → 5382144（+90112）**，mtime 01:00:23 |

对账结论：`hemou.db` 的增长来自**运行中的真实后端**（PID 35384，23:48 启动）在 WAL checkpoint 时把日志页写回主库，
不是整理动作造成的。其余 9 个静态文件字节未变，`shots/` 无新增。
