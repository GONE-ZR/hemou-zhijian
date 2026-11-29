# 禾眸智鉴 · Hemou Zhijian

简体中文 | [English](README.en.md) | [中文使用说明](docs/使用说明.md)

[![CI](https://github.com/GONE-ZR/hemou-zhijian/actions/workflows/ci.yml/badge.svg)](https://github.com/GONE-ZR/hemou-zhijian/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org/)
[![Release](https://img.shields.io/github/v/release/GONE-ZR/hemou-zhijian)](https://github.com/GONE-ZR/hemou-zhijian/releases)
[![Demo](https://img.shields.io/badge/Demo-Online-2ea44f)](https://gone-zr.github.io/hemou-zhijian/)

> 仿真优先的智慧农业病虫害 AI 预警与决策后端。
> 没有仿真平台、没有摄像头、没有真实传感器，也能完整跑通「感知 → 决策 → 执行」闭环。

<p align="center">
  <img src="docs/screenshots/detection.png" alt="禾眸智鉴看板：识别到玉米穗虫并给出发生等级" width="100%">
</p>

<p align="center"><sub>截图中的叶片样本由 AI 生成，仅用于演示识别效果。</sub></p>

## 目录

- [在线演示](#在线演示)
- [这是什么](#这是什么)
- [架构](#架构)
- [快速开始](#快速开始)
- [安装包与便携包](#安装包与便携包)
- [三种运行模式](#三种运行模式)
- [模型](#模型)
- [接入真实传感器](#接入真实传感器)
- [安全与运维](#安全与运维)
- [配置](#配置)
- [目录结构](#目录结构)
- [测试](#测试)
- [界面预览](#界面预览)
- [许可证](#许可证)
- [免责声明](#免责声明)
- [参与贡献](#参与贡献)

## 在线演示

**https://gone-zr.github.io/hemou-zhijian/** — 打开即看，无需安装。
在线版是纯前端演示数据；MQTT、摄像头、SQLite、执行链路请本地运行。

<p align="center">
  <img src="docs/screenshots/demo.gif" alt="操作演示：上传识别、收益评估、天气窗口" width="88%">
</p>

---

## 这是什么

一套面向设施农业 / 大田场景的单机后台：

- **感知**：MQTT 接收环境与虫情数据；USB 摄像头 + YOLOv8 分割模型识别虫口数与病斑面积
- **决策**：PDI 前哨指数、四方案净收益比较、未来趋势预测、置信区间、人工确认后下发
- **执行**：按继电器映射下发喷灌 / 喷药 / 杀虫灯 / 照明指令，带联锁与安全阈值
- **看板**：单端口 Web 看板（SSE 实时推送），支持历史曲线、告警、处方、模型热切换
- **留样**：自动保存识别图与标注，形成可持续迭代的数据集

设计上刻意把**仿真**作为参考实现：仓库自带数据发生器，开箱即可演示；
真实硬件通过 **MQTT 话题契约**接入，不需要改后端代码。

## 架构

```text
真实传感器 / 仿真平台(IVS) / 脚本
              │  MQTT（环境、虫量）
              ▼
       ┌──────────────┐      USB 摄像头
       │  MQTT Bridge │◄──────────┐
       └──────┬───────┘           │
              │                   ▼
              │            ┌─────────────┐
              │            │ YOLOv8 推理 │
              │            └──────┬──────┘
              ▼                   ▼
       ┌────────────────────────────────┐
       │ 决策引擎（PDI / 净收益 / 预测） │
       └──────────────┬─────────────────┘
                      │
          ┌───────────┼────────────┐
          ▼           ▼            ▼
      SQLite 存储   SSE/HTTP     MQTT 指令
                   看板(5001)   继电器/执行器
```

## 快速开始

环境：Windows 10/11 + Python 3.11（其他系统可跑，DPAPI 密钥加密会自动降级）。

```powershell
git clone https://github.com/GONE-ZR/hemou-zhijian.git
cd hemou-zhijian
python -m pip install -r requirements.txt          # 核心依赖，纯仿真够用

# 需要摄像头 + YOLOv8 检测时再装（会带 torch，体积较大）
python -m pip install -r requirements-vision.txt

copy config.example.json config.json
python app.py
```

打开 <http://127.0.0.1:5001/>。

更完整的图文步骤、配置说明、MQTT 报文和排障见 **[中文使用说明](docs/使用说明.md)**。

首次启动若没有 `config.json`，程序会自动从 `config.example.json` 生成一份。
默认 `simulator.enabled = true`：即使没有 MQTT、没有摄像头、没有模型，也会产生演示数据并跑通决策链路。

> 摄像头和模型都是可选的。没有摄像头时视觉通道会提示离线，环境与虫情仍由模拟器驱动。
> Linux 无桌面环境时，可把 `opencv-python` 换成 `opencv-python-headless`。

## 安装包与便携包

Releases 提供三种文件：

| 文件 | 说明 |
| --- | --- |
| `hemou-zhijian-setup-<version>.exe` | Windows 安装包（轻量版，不含 YOLO） |
| `hemou-zhijian-v<version>-win64-lite.zip` | 免安装便携包（解压即用） |
| `best.pt` | YOLOv8 分割演示权重 |

轻量包包含仿真、看板、MQTT、决策、执行链路，**不含 torch/ultralytics**。
需要视觉检测时，用源码安装 `requirements-vision.txt`，或用 `build.spec` 自行打全量包。

安装包/便携包已内置数据网关与翻译桥源码（`gateway/`、`hemou_link.py`），
页面上的「一键恢复链路」「自动匹配」会用同一个 exe 直接拉起它们，**不需要另装 Python**。

自行构建：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1
```

安装包会装到 `%LOCALAPPDATA%\Programs\HemouZhijian`，不需要管理员权限；
运行数据留在安装目录的 `data/`，卸载时不会自动删除。

## 三种运行模式

| 模式 | 需要什么 | 适用场景 |
| --- | --- | --- |
| 纯仿真（默认） | 只要 Python | 体验、开发、比赛演示 |
| 仿真 + 摄像头 | USB 摄像头 + `models/best.pt` | 演示识别与留样 |
| 接真实硬件 | MQTT Broker + 你自己的传感器适配器 | 真实农田 / 实验台 |

## 模型

模型权重不随仓库分发。请二选一：

1. 从本项目的 **Releases** 下载演示权重，放到 `models/best.pt`
2. 使用你自己训练的 YOLOv8 分割权重，在「模型管理」页面上传并热切换

没有 `models/best.pt` 时，视觉检测不可用，但仿真链路仍然完整。

## 接入真实传感器

后端只认 MQTT 话题，不关心数据来自仿真平台、PLC 还是树莓派。话题可在 `config.json → mqtt.topics`
里改，默认值如下：

| 方向 | 话题 | 用途 |
| --- | --- | --- |
| 上行 | `testtopic/farm/sensor/env` | 环境数据（温度、湿度、土壤、光照、CO₂ 等） |
| 上行 | `testtopic/farm/vision/pest` | 虫口数 / 病斑面积 |
| 下行 | `testtopic/farm/cmd/device` | 控制指令（喷灌、喷药、杀虫灯、照明） |
| 上行 | `testtopic/farm/device/state` | 设备状态 |
| 上行 | `testtopic/farm/device/ack` | 执行回执 |
| 上行 | `testtopic/farm/notify/water_fertilizer` | 水肥农事提醒 |

接入步骤：

1. 起一个 MQTT Broker（本机可用 Mosquitto，默认 `127.0.0.1:1883`）
2. 让你的传感器/网关按上表发布 JSON 数据
3. 在 `config.json` 里填 Broker 地址、账号、话题前缀
4. 重启后台，在「平台设备」页确认数据已入库

`gateway/` 目录是 **IVS 虚拟仿真平台适配器示例**，不是必需组件。
真实硬件不需要它，直接对接 MQTT 即可。

真实硬件的完整字段与报文示例见 [docs/PROTOCOL.md](docs/PROTOCOL.md)；
可运行的发布模板见 [examples/sensor_bridge](examples/sensor_bridge)，包含
通用 MQTT 发布模板和 **Modbus TCP / RTU(RS485)** 桥。

> 执行类指令会驱动真实继电器。请先在无负载条件下验证，再接入喷药/灌溉设备；
> 默认只监听 `127.0.0.1`，对外提供服务前务必开启口令鉴权并配置 HTTPS 反向代理。

## 安全与运维

- **角色权限**：`viewer` 只读、`operator` 可执行、`admin` 可改密钥/模型/审计；
  用 `python scripts/set_password.py --add --name admin --role admin` 管理
- **操作审计**：所有写操作（POST/PUT/DELETE/PATCH）写入 SQLite `audit_log`，
  `GET /api/audit?limit=100` 可查；请求体不落库，避免口令/Key 泄露
- **告警通道**：`server.alerts.webhook_url` 支持飞书 / 企微 / 钉钉 / 通用 webhook；
  `POST /api/alerts/test` 可发测试消息，同一告警 30 分钟内不重复
- **运行指标**：`GET /api/metrics` 返回版本、schema、MQTT、摄像头、模型、继电器、
  环境数据年龄和审计行数，便于接 Prometheus / Uptime Kuma
- **HTTPS**：`server.tls.enabled=true` + `cert`/`key`；反向代理场景设 `server.behind_proxy=true`，
  会自动强制登录，Cookie 自动加 `Secure`
- **上传上限**：`server.max_upload_mb`（默认 32MB），超限返回 413
- **密钥保护**：MQTT 口令、LLM Key、行情 Key、告警 webhook 地址都会用 DPAPI 加密
- **证书**：`python scripts/make_self_signed_cert.py --host 192.168.1.10`；
  反向代理样例见 `packaging/Caddyfile.example` / `packaging/nginx.conf.example`
- **安装包签名**：`scripts/sign_release.ps1 -Pfx cert.pfx`（需要代码签名证书，可选）
- **安全响应头**：`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Permissions-Policy`
- **开机自启 / 失败重启**：
  `powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Action install`
- **漏洞上报**：请勿开公开 Issue，走 [SECURITY.md](SECURITY.md) 里的私密通道

## 配置

- `config.example.json`：完整配置模板（不含密钥）
- `config.json`：本地配置，首次运行自动生成，已加入 `.gitignore`
- 密钥（MQTT 密码、LLM API Key）在 Windows 上用 DPAPI 加密后落盘，换机器后需要重新填写
- 模型、数据集、日志、SQLite 都在 `data/`，不会进版本库
- 数据库带 `schema_version`，升级前会自动备份；启动时按需自动备份到 `data/backups/`（保留 7 份）
- 手动备份：`python scripts/backup.py`；连图片一起备份加 `--assets`
- `GET /api/health` 返回 `version` 与 `schema_version`，便于确认现场跑的是哪一版

## 目录结构

```text
app.py                 入口：配置装配、应用创建、启动
core/                  业务模块（决策、视觉、存储、MQTT、鉴权、路由）
gateway/               IVS 仿真平台适配器示例（可选）
web/                   看板前端（HTML + CSS + JS）
models/                模型权重目录（不入库）
scripts/               验收、诊断、备份与 Windows 计划任务脚本
tests/                 冒烟测试与接口快照
docs/                  维护手册、数据形态、MQTT 协议、打包说明
examples/              传感器桥模板（硬件接入起点）
```

## 测试

```powershell
python scripts/verify_all.py
```

包含沙箱重建、导入冒烟、接口快照比对、主链路冒烟与桌面形态检查。
需要额外安装 `ruff`；没有 ruff 时可以直接跑轻量冒烟：

```powershell
python tests/smoke/test_auth_unit.py
python tests/smoke/test_store_schema.py   # 数据库版本与老库迁移
python tests/smoke/test_backup.py         # 备份与保留策略
python tests/smoke/test_audit.py          # 操作审计写入与查询
```

## 界面预览

| 收益评估与净收益决策 | 天气与作业窗口 |
| --- | --- |
| <img src="docs/screenshots/decision.png" alt="收益评估"> | <img src="docs/screenshots/weather.png" alt="天气与作业窗口"> |

## 许可证

本项目使用 **GNU AGPL v3.0**，见 [LICENSE](LICENSE)。
选择 AGPL 是因为视觉部分依赖 [Ultralytics](https://github.com/ultralytics/ultralytics)（AGPL-3.0）。
如果你在网络上提供本项目的服务，需要按 AGPL 第 13 条向使用者提供对应源码。

第三方组件与许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 免责声明

本项目用于科研、教学与技术验证，**不构成农药施用建议**。
任何涉及实际施药、灌溉和设备控制的决策，应由具备资质的农技人员复核，
并遵守当地农药登记、安全间隔期与环保法规。

---

## 参与贡献

- 发现问题或有新想法：欢迎开 Issue
- 想接自己的传感器：按上面的话题表实现一个发布者即可，欢迎把适配器提 PR
- 如果这个项目对你有帮助，点一个 Star 是最直接的鼓励
