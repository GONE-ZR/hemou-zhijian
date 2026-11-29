# 打包资产冻结登记

> 对应指令包 `三.10`。整理期间这些文件**零改动**；如需改动只能「另起新文件」。

## 一、结论：本仓库当前没有打包资产

| 项 | 期望文件 | 实际 |
| --- | --- | --- |
| PyInstaller spec | `*.spec` | `build.spec`（本轮新增，onedir） |
| 打包脚本 | `build.bat` / `build.py` | **不存在** |
| Inno Setup 脚本 | `*.iss` | **不存在** |
| 版本信息文件 | `version_info.txt` | **不存在** |
| 启动器 | `*.pyw` | **不存在**（`app.py` 是 `if __name__ == '__main__': main()` 普通脚本） |
| 图标 | `*.ico` | 存在：`禾眸智鉴.ico`（11608 字节，仅被启动脚本/窗口使用，未进打包链路） |
| 产物目录 | `dist/` `build/` | **不存在** |

## 二、当前真实交付形态（与指令包「桌面 EXE 版」的差异）

| 项 | 实际值 |
| --- | --- |
| 启动方式 | 双击 `打开后台.bat` / `启动一屏总览.bat`（GBK 编码） |
| 解释器 | `python`（3.11.7） |
| 运行形态 | **源码态**：`python app.py`，带控制台窗口 |
| 前端 | `web/总览-单页版.html`（`file://` 直开）+ Flask 同源托管 |
| 数据目录 | 项目内 `data/`（跟随 `BASE_DIR`，不是 `%APPDATA%`） |
| 回退手段 | `_优化前备份-20261124-2255/`、`*.step1bak_*`、`*.bak-*`、以及本轮新增的 git `pre-cleanup` tag |

## 三、由此产生的流程裁剪（已获用户同意）

按 `00-核心.md` 〇节第 8 条，本项目「从未打包成功」属于**不适用情形**。
用户已确认本轮按**源码态口径**执行，具体差异：

| 指令包要求 | 本轮处理 |
| --- | --- |
| 尺子 3 `verify_packaged.py`（打包态七项断言） | **不建**，登记为 P0 |
| `docs/PACKAGING_BASELINE.md`（打包冒烟基线） | **不产**，登记为 P0 |
| 每批收尾打一次包并与基线对比 | **改为**：每批收尾跑 `verify_all.py` + `verify_desktop.py` |
| 冷启动双口径（源码态 + 打包态） | 只测**源码态**（`python app.py` → 首个 HTTP 200） |

## 四、P0 遗留（不掩盖）

**打包链路缺失**：本项目目前只能以源码态交付，无法生成单文件/单目录 EXE。
后果：换机器部署需要手工装 Python 3.11 + 依赖（`docs/ENV_BASELINE.txt` 283 个包）。

打通打包属于**新增功能**，不在「只搬位置不改逻辑」的整理范围内，需另开任务。
届时需重新登记本文件并补建 `verify_packaged.py`。


---

## 五、2026-11-25 更新：打包链路已打通

| 项 | 状态 |
| --- | --- |
| `build.spec` | 已建（onedir，datas: web / config.json / ico，排除 matplotlib/pandas/scipy/PyQt 等） |
| 冻结态路径 | `app.py` 增 `sys.frozen` 分支：`BASE_DIR = dirname(sys.executable)` |
| 产物 | `dist/禾眸智鉴/禾眸智鉴后台.exe`（79.3 MB）+ `_internal/`，合计 3.39 GB |
| 验收 | `scripts/verify_packaged.py` **8/8 PASS**（产物/安装/静态资源/health/首页/数据目录/干净退出/日志落点） |
| 已知限制 | 构建约 7~9 分钟、占 3.4 GB；`console=True`（首版保留控制台便于排障） |

四节里写的「P0 打包链路缺失」至此**已解决**；`verify_packaged.py` 已补建并跑通。
