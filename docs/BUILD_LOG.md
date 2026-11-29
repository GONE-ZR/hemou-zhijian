# 发版记录（BUILD_LOG）

> 对应指令包 `六.6` / `十二 第 5 步`。**本项目当前没有打包产物**，所以这份记录记的是"源码态发版"。

## 〇、先看这条

| 项 | 现状 |
| --- | --- |
| 交付形态 | **源码态**：双击 `打开后台.bat` → `python app.py` → 浏览器 |
| 解释器 | `python`（3.11.7） |
| 打包脚本 / spec | **不存在**（详见 `PACKAGING_ASSETS.md`） |
| 产物大小 / 冷启动（打包态） | 无 |
| 版本号 | **无**（exe 内也未内嵌版本资源，见 P1）（`EVOLUTION_AUDIT.md` 一节登记为 P1） |

因此下表"版本号"列填的是 **git tag**，这是当前唯一可靠的版本标识。

## 一、记录

| 版本（tag） | 日期 | 改动 | 源码规模 | 验收 | 备注 |
| --- | --- | --- | --- | --- | --- |
| `pre-cleanup` | 2026-11-25 | 整理前基线快照（未改任何代码） | `app.py` 3864 行 / 业务 58 文件 | `git tag` 可回退 | 全量首提交 `2be84cf` |
| `step-routes-ok` | 2026-11-25 | 61 条路由 → `core/routes_*.py` | `app.py` 2740 行 | `verify_all` 7/7；路由表 92 条含顺序一致 | commit `96c0787` |
| `step-app-mixin-ok` | 2026-11-25 | 54 个方法 → 7 个 `core/app_*.py` mixin | `app.py` 882 行 | `verify_all` 7/7；`check_verbatim` 636/1249/691 token | commit `0bdb283` |
| `step-utilfs-ok` | 2026-11-25 | 6 个工具函数 → `core/util_fs.py` | `app.py` 823 行 | `verify_all` 7/7；6/6 token 全等 | commit `9464679` |
| `step-pages-ok` | 2026-11-25 | 6 个页面路由 → `core/routes_pages.py` | `app.py` 756 行 | `verify_all` 7/7；快照 134 用例零差异 | commit `f78d095` |

## 二、怎么发一次"版"（当前唯一可行流程）

```powershell
cd "path\to\hemou-zhijian"
# 1) 先确认是绿的
& "python" scripts\verify_all.py
# 2) 打标签（版本标识）
git tag release-2026xxxx
# 3) 交付：整个项目目录 + docs\ENV_BASELINE.txt（别人装环境要用它，不是 requirements.txt）
```

不需要编译、不需要构建前端（`web/总览-单页版.html` 是手写单文件，改完 Ctrl+F5 即生效）。

## 三、将来打通打包后要补的内容

| 项 | 要求 |
| --- | --- |
| 产物大小 | onedir / onefile 各多少 MB |
| 冷启动 | 双击到窗口可操作（3 次中位数） |
| 打包冒烟 | `verify_packaged.py` 七项断言（见 `PACKAGING_ASSETS.md` 三节） |
| 缺陷登记 | 既有缺陷逐条列出，收尾只要求"不新增" |

## 四、已知交付限制（每次发版都要一起说）

1. **换机器必须按 `docs/ENV_BASELINE.txt` 装 283 个包**（`requirements.txt` 只有 6 行，装不全）。
2. **摄像头依赖 Windows 设备状态**：`ASUS FHD webcam` 若被系统禁用（错误码 22），所有 index 都打不开，见 `MAINTAIN.md` 六节。
3. **后端只能由用户双击启动**：AI 沙箱里 `Start-Process` 起的实例会被回收，代码改了不生效。
4. **改前端必须 Ctrl+F5**：磁盘更新不会自动刷掉旧标签页。


---

## 一·补：onedir 首次真实构建（2026-11-25 01:28 / 01:39）

| 项 | 实测值 |
| --- | --- |
| 命令 | `python -m PyInstaller build.spec --noconfirm` |
| 产物 | `dist/禾眸智鉴/禾眸智鉴后台.exe`（**79.3 MB**）+ `_internal/` |
| dist 总大小 | **3.39 GB / 6845 文件** |
| 首次构建耗时 | 约 **9 分钟**（含 torch / ultralytics / sklearn 钩子分析） |
| 二次构建耗时 | 约 **7 分钟**（缓存复用，仍要重拷 3.4 GB） |
| 关键依赖进包 | `_internal/torch`、`_internal/cv2`、`_internal/ultralytics`、`_internal/web` 全在 ✓ |
| 验收 | `scripts/verify_packaged.py` → **8/8 PASS** |

### 打包首次运行暴的一个真 bug（已修）

```
File "app.py", line 726, in main
FileNotFoundError: 'dist\禾眸智鉴\data\server.pid'
```

`main()` 在 `App(cfg)` **之前**就写 `data/server.pid`。源码态 `data/` 早存在所以从没暴露；
打包态目录是空的 → exe 起来就崩。修法：写 PID 前 `os.makedirs(os.path.dirname(PID_PATH), exist_ok=True)`。

### 安装步骤（PyInstaller 把 datas 放 `_internal/`，而冻结态 BASE_DIR = exe 同级）

发版时必须把这三样从 `_internal/` 拷到 exe 同级，否则 ① 读不到配置 ② 静态页 404：

```powershell
Copy-Item dist\禾眸智鉴\_internal\config.json dist\禾眸智鉴\ -Force
Copy-Item dist\禾眸智鉴\_internal\web dist\禾眸智鉴\ -Recurse -Force
Copy-Item dist\禾眸智鉴\_internal\禾眸智鉴.ico dist\禾眸智鉴\ -Force
```

`scripts/verify_packaged.py` 的第 0 项断言会自动完成这一步（幂等）。
