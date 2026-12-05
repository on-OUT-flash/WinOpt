# WinOpt · Windows 优化与游戏加速

<p align="center">
  <img src="assets/icon-256.png" width="112" alt="WinOpt">
</p>

<p align="center">
  <b>iOS 27 / Liquid Glass 风格的一体化 Windows 优化工具</b><br>
  垃圾清理 · 性能加速 · 启动管理 · 隐私加固 · 游戏模式 · 内核调优 · 桌面坞 · 系统工具 · 全量回滚
</p>

<p align="center">
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0A84FF">
  <img alt="python" src="https://img.shields.io/badge/python-3.9%2B-3776AB">
  <img alt="deps" src="https://img.shields.io/badge/dependencies-0-34C759">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-5E5CE6">
  <img alt="offline" src="https://img.shields.io/badge/network-127.0.0.1%20only-8E8E93">
</p>

<p align="center">
  <img src="docs/screenshots/overview.png" width="880" alt="概览">
</p>

---

## 为什么是 WinOpt

市面上大多数"优化大师"做的是**不可逆的破坏**：改完不知道改了什么，出了事只能重装系统。

WinOpt 反过来：**每一个写操作都先落盘快照，任何一项都能单独撤回**。删除进隔离区、
注册表记 `before/after`、服务记原启动类型、电源记原方案——回滚时逐项比对当前值，
被外部改过就跳过并如实报告，绝不强行覆盖。

技术上它同样不妥协：

- **零第三方依赖** —— 纯 Python 标准库 + `ctypes` / `winreg`，不需要 pip install 任何东西；
- **零安装** —— 单个 `WinOpt.exe` 双击即用，或用 `run.bat` 直接跑源码；
- **零联网** —— 本地服务只绑 `127.0.0.1`，无 CDN、无字体外链、无统计上报；
- **零污染** —— 运行期数据全部落在 `%LOCALAPPDATA%\WinOpt\`，不写系统盘其他位置。

---

## 快速开始

### 方式一：单文件 exe（推荐，不需要 Python）

下载 `WinOpt.exe` 双击即可。首次启动约 2 秒（解包到临时目录），之后走同一份解包缓存。

### 方式二：源码运行（需要 Python 3.9+，无需任何 pip 包）

```bat
git clone https://github.com/<your-name>/winopt.git
cd winopt
run.bat
```

或直接：

```bash
python app.py           # 普通权限
python app.py --admin   # 请求 UAC 提权
```

双击 `run.bat` 会用 `pythonw` 无控制台启动，并自动用 Edge / Chrome 的**应用模式**
（`--app=`，无地址栏无标签页）开一个独立窗口，观感接近原生桌面应用。

### 方式三：自己打包 exe

```bash
pip install pyinstaller
python tools/build.py              # 产物 dist/WinOpt.exe，并自动部署到桌面 + 开始菜单快捷方式
python tools/build.py --no-deploy  # 只打包，不动桌面
```

图标由 `python tools/make_icon.py` 生成——纯标准库手写光栅化 + 超采样抗锯齿，
输出 16/24/32/48/64/128/256 七种尺寸的 ICO，不需要 Pillow。

---

## 功能

| 模块 | 能力 | 风险 | 可回滚 |
|---|---|---|---|
| **概览** | 健康评分环、CPU/内存/磁盘实时采样、设备信息、一键方案入口 | — | — |
| **垃圾清理** | 12 类可再生数据扫描（临时/浏览器/着色器/缩略图/崩溃转储/更新缓存/传递优化/日志/回收站/Windows.old…），一律先入隔离区 | 低 | 是（隔离区恢复） |
| **性能加速** | 视觉特效、窗口动画、菜单延迟、悬停延迟、前台调度、网络限流、多媒体响应、电源方案三档、19 个白名单服务启停 | 低~中 | 是 |
| **启动管理** | 注册表三处（含 WOW6432Node）+ 两个启动文件夹 + 计划任务 + 自启服务，全量枚举与启停；禁用不删文件 | 中 | 是 |
| **隐私保护** | 遥测、广告 ID、活动历史、搜索联想、Cortana、Copilot、资讯小组件、推荐推送、位置/摄像头/麦克风 | 中~高 | 是 |
| **游戏模式** | 自动识别 Steam / Epic 库与 40+ 常见游戏 → 关录制、关全屏优化、提进程优先级、绑 P 核、回收后台内存 → **退出自动反向还原** | 中 | 是 |
| **内核调优** | FlexCore 式进程级控制：优先级、CPU 亲和性（P/E 核分离）、工作集修剪、挂起恢复，带 CPU 拓扑可视化 | 低 | 部分 |
| **桌面坞** | BitDock 风格悬浮坞：分层窗口逐像素透明、真图标提取、磁贴放大、右键增删、配置热重载 | — | — |
| **系统工具** | SFC、DISM、SSD ReTrim、磁盘优化/检查、DNS 四家切换、hosts 编辑（自动备份）、还原点、电池/能耗报告、网络重置、目录搬家（junction） | 中 | 视动作 |
| **回滚中心** | 快照时间线、按批/按项反向回放、冲突跳过、审计日志、单文件 HTML 报告 | — | — |

**一键方案**：性能优先 / 游戏模式 / 隐私加固 / 极简系统 —— 每套都走同一套快照与回滚链路。

<table>
<tr>
<td><img src="docs/screenshots/clean.png" alt="垃圾清理"></td>
<td><img src="docs/screenshots/game.png" alt="游戏模式"></td>
</tr>
<tr>
<td><img src="docs/screenshots/core.png" alt="内核调优"></td>
<td><img src="docs/screenshots/startup.png" alt="启动管理"></td>
</tr>
<tr>
<td><img src="docs/screenshots/privacy.png" alt="隐私保护"></td>
<td><img src="docs/screenshots/tools.png" alt="系统工具"></td>
</tr>
</table>

---

## 架构（严格四层单向依赖）

```
L4 编排层  orchestrator.py     事务边界、快照登记、计划(fail-closed)执行
L3 模块层  modules/*.py        清理 / 性能 / 启动 / 隐私 / 游戏 / 内核 / 工具 / 报告
L2 内核层  kernel/*.py         registry / filesystem / service / process / sysinfo / shell / privilege
L1 契约层  contracts.py        Action / ActionRecord / Snapshot / RiskLevel / PrivilegeRequired
```

模块之间只通过 `Action` 通信，禁止跨层直调。前端不写死任何开关——它渲染的是
`modules/catalog.py` 里的 `CATALOG` 数据；执行引擎消费的也是同一份数据。

### 三条不可协商的工程红线

1. **默认只读**：所有写函数签名带 `dry_run: bool = True`，预演不产生任何写操作。
2. **写前必快照**：写操作先落盘 `ActionRecord` 再改系统，登记失败即中止（fail-closed）。
3. **无提权不静默降级**：权限不足抛 `PrivilegeRequired`，界面弹「以管理员重启」。

### 回滚语义

- 注册表 → 恢复 `before` 值 / 删除新建值；
- 服务 → 恢复原 `Start` 类型；
- 电源 → `powercfg /setactive` 回原方案；
- 文件 → 从隔离区移回原位；
- **冲突检测**：回放前核对「当前值是否还等于 after」，被外部改过就跳过并如实报告，绝不强行覆盖。

### 系统关键项保护

安全 / 更新 / 加密 / 凭据 / 证书相关注册表路径（WinDefend、Crypt、LSA、DeviceGuard、
SystemCertificates、BFE、MpSvc…）命中即拒绝生成动作；服务只能在白名单内调整，
页面里其余自启服务显示为「只读」。

---

## 目录

```
.
├─ app.py                启动器（起本地服务 + 应用模式开窗）
├─ server.py             本地 HTTP + JSON API（仅 127.0.0.1）
├─ orchestrator.py       L4 编排 + 规划器
├─ contracts.py          L1 契约
├─ dock.py               桌面坞（纯 Win32 + GDI，无 tkinter / PIL）
├─ kernel/               L2 内核（registry / filesystem / service / process / sysinfo / shell / privilege）
├─ modules/              L3 模块（catalog.py 即功能目录）
├─ rollback/store.py     快照存储 + 反向回放
├─ web/                  index.html / app.css / app.js（无框架、无构建）
├─ tools/
│  ├─ make_icon.py       纯标准库生成多尺寸 ICO
│  └─ build.py           PyInstaller 打包 + 桌面部署 + 快捷方式
├─ assets/               图标
├─ docs/screenshots/     界面截图
├─ run.bat               源码一键启动（无控制台）
└─ run-admin.bat         管理员模式启动
```

运行期数据（除注册表外不写任何系统位置）：

```
%LOCALAPPDATA%\WinOpt\
├─ snapshots\   快照 JSON（原子写入 .tmp → os.replace）
├─ quarantine\  清理隔离区
├─ logs\        audit.jsonl 审计日志 / app.log 启动日志
├─ reports\     HTML 报告
└─ dock.json    桌面坞配置
```

---

## 桌面坞

- 不依赖 tkinter / PIL：`WS_EX_LAYERED` + `UpdateLayeredWindow` 做逐像素透明与圆角；
- 图标来自 `PrivateExtractIconsW` + `DrawIconEx`（预乘 ARGB，直接喂 `AlphaBlend`）；
- 背景层预渲染缓存，动画每帧只做一次 `memcpy` + N 次 `AlphaBlend`，60fps 不卡；
- 鼠标距离加权的磁贴放大（1.0 → 1.38），邻位联动；
- 右键：添加应用 / 移除此图标 / 切换主题 / 放大动效 / 自动隐藏 / 打开配置目录 / 退出；
- 主界面改 `dock.json` 后坞会自动热重载（监听文件 mtime）。

<p align="center"><img src="docs/screenshots/dock.png" width="760" alt="桌面坞"></p>

---

## 验收清单

| # | 检查点 | 验证方式 |
|---|---|---|
| 1 | `dry_run=True` 零写操作 | 预演后比对注册表值 / 文件时间戳不变 |
| 2 | 每个写操作都有 `ActionRecord` | `logs\audit.jsonl` 与快照逐条对应 |
| 3 | 快照原子落盘 | 中途 kill 进程不留半截 JSON |
| 4 | 回滚后状态一致 | 抽样注册表值 / 服务启动类型 / 目录存在性 |
| 5 | 冲突不覆盖 | 手动改值后回滚，该项标记 skipped 并给出原因 |
| 6 | 报告可离线打开 | `reports\WinOpt-*.html` 单文件、内联 CSS |
| 7 | 报告不含敏感串 | 只写主机名与硬件型号，不写用户名路径 |
| 8 | 无权限显式报错 | 普通权限点「关遥测」→ 弹提权引导，不静默失败 |

实测记录：`VisualFXSetting 3 → 2` 应用成功，回滚 `2 → 3` 精确还原；启动项禁用后值移入
`WinOpt.Disabled` 备份键，恢复后原值归位；冲突项跳过不覆盖。

---

## 常见问题

**Q：为什么点某些开关会提示需要管理员？**
写 `HKLM`、改服务启动类型、切电源方案、SFC/DISM 都需要提权。点提示里的「以管理员重启」，
或用 `run-admin.bat`。

**Q：清理会不会删我的文件？**
只清 12 类可再生目录（临时文件、浏览器缓存、着色器缓存、缩略图、崩溃转储、更新缓存、回收站…），
且先移入隔离区。个人文档、桌面、下载目录不在清单内；`Windows.old` 单独标高风险、默认不勾。

**Q：改了不满意怎么办？**
回滚中心 → 找到对应批次 → 回滚。逐项反向回放，冲突项跳过并写明原因。

**Q：会联网吗？**
不会。服务只绑 `127.0.0.1`，无外链、无字体 CDN、无统计上报。

**Q：exe 启动慢？**
单文件模式每次要把内置资源解包到 `%TEMP%\_MEIxxxx`，约 1–2 秒。想要秒开就用
`python tools/build.py` 后改成 `--onedir`，或直接用源码运行。

**Q：杀软报毒？**
PyInstaller 自解压行为容易被启发式引擎误判。源码运行不会被拦；发行 exe 建议自行
用 `python tools/build.py` 本地构建，不信任第三方二进制。

---

## 二次开发

新增一个开关（例如关闭「任务栏资讯」）：

```python
# modules/catalog.py
Toggle("sys.no_feeds", "system", "任务栏", "关闭资讯与兴趣",
       "减少任务栏网络请求。", "low",
       [e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Feeds",
          "ShellFeedsTaskbarViewMode", 2, 0)])
```

前端自动渲染开关、快照与回滚自动生效，无需改 UI 和回滚代码。

新增一个长任务工具：

```python
# modules/tools.py
def run_xxx() -> Dict[str, Any]:
    return start_job("我的长任务", ["cmd", "/c", "..."], timeout=1800)

# server.py → api_tool 里加一个分支
```

---

## 发布到 GitHub

仓库已初始化（`main` 分支、首提交就绪），发布只需要一次授权：

```bat
publish.bat
```

它会：自动准备 GitHub CLI（没装就装，不需要管理员）→ 打开浏览器做一次授权 →
在当前账号下创建公开仓库并首推；仓库已存在则直接 push。
想顺手发一版带 exe 的 Release：`publish.bat --with-exe`（先 `python tools/build.py`）。

已有 Personal Access Token（`repo` 权限）时可以不装 gh，直接走 API：

```bat
python tools\publish.py --token ghp_xxxxxxxx
```

推送完成后令牌会从 `.git/config` 里抹掉，只保留干净地址。
自定义仓库名 / 私有库：`python tools\publish.py --repo my-name --private`。

---

## 免责声明

本项目面向**自己的机器**做系统调优与教学研究。所有写操作均有快照与回滚，
但仍建议先创建系统还原点；因误用造成的任何后果由使用者自行承担。

## 致谢

功能设计参考了 [Winhance](https://github.com/memstechtips/Winhance)（Windows 精简与调优）、
[GameOptimizer](https://github.com/vdavidyang/GameOptimizer)（游戏模式策略）、
[FlexCore](https://github.com/Lypc233/FlexCore)（进程级内核调度）、
[BitDock](https://www.bitdock.cn/)（桌面坞交互）。
界面视觉参考 Apple HIG / iOS 27 Liquid Glass 设计语言，不含任何 Apple 素材。

## License

[MIT](LICENSE)
