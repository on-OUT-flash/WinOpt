# -*- coding: utf-8 -*-
"""功能目录（纯数据）。

整个产品的"开关"都由这里定义 —— 前端只负责渲染，引擎只负责读写。
新增一个优化项 = 在 CATALOG 里加一条，无需改 UI，也无需改回滚逻辑。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

DEL = "__DEL__"   # 表示"删除该值"而不是写入某个值

SP = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
GAMES = SP + r"\Tasks\Games"
EXPLORER_ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
GAMECFG = r"System\GameConfigStore"
THEMES = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def e(hive: str, path: str, name: str, on: Any, off: Any, vtype: str = "dword") -> Dict[str, Any]:
    return {"hive": hive, "path": path, "name": name, "type": vtype, "on": on, "off": off}


@dataclass
class Toggle:
    id: str
    module: str          # performance / privacy / gaming / system
    group: str
    name: str
    desc: str
    risk: str            # low / medium / high
    entries: List[Dict[str, Any]] = field(default_factory=list)
    admin: bool = False
    reboot: bool = False
    note: str = ""
    default_on: bool = True     # 属于"推荐优化"默认勾选

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "module": self.module, "group": self.group,
            "name": self.name, "desc": self.desc, "risk": self.risk,
            "admin": self.admin, "reboot": self.reboot, "note": self.note,
            "default_on": self.default_on,
        }


CATALOG: List[Toggle] = [
    # ------------------------------------------------------------ 性能 · 响应
    Toggle("perf.visual_fx", "performance", "响应速度", "关闭视觉特效动画",
           "把窗口淡入淡出、控件动画统一切到「最佳性能」，老机器感知最明显。",
           "low", [e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects",
                     "VisualFXSetting", 2, 0)]),
    Toggle("perf.min_animate", "performance", "响应速度", "禁用窗口最小化动画",
           "最小化/还原不再播放缩放动画，切换窗口更干脆。",
           "low", [e("HKCU", r"Control Panel\Desktop\WindowMetrics", "MinAnimate", "0", "1", "sz")]),
    Toggle("perf.menu_delay", "performance", "响应速度", "菜单弹出零延迟",
           "右键菜单、开始菜单的 400ms 展开延迟改为 0。",
           "low", [e("HKCU", r"Control Panel\Desktop", "MenuShowDelay", "0", "400", "sz")]),
    Toggle("perf.hover_time", "performance", "响应速度", "悬停提示零延迟",
           "鼠标悬停提示不再等待 400ms，资源管理器操作更跟手。",
           "low", [e("HKCU", r"Control Panel\Mouse", "MouseHoverTime", "0", "400", "sz")]),
    Toggle("perf.startup_delay", "performance", "响应速度", "取消开机启动项延迟",
           "移除登录后启动项的 10 秒人为节流，开机可用更早。",
           "low", [e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Serialize",
                     "StartupDelayInMSec", 0, DEL)]),
    Toggle("perf.transparency", "performance", "响应速度", "关闭窗口透明模糊",
           "关闭亚克力/毛玻璃，DWM 合成压力下降，核显机器更流畅。",
           "low", [e("HKCU", THEMES, "EnableTransparency", 0, 1)]),
    Toggle("perf.foreground_boost", "performance", "响应速度", "前台程序优先调度",
           "Win32PrioritySeparation=26，前台窗口拿到更多 CPU 时间片。",
           "medium", [e("HKLM", r"SYSTEM\CurrentControlSet\Control\PriorityControl",
                        "Win32PrioritySeparation", 26, 2)], admin=True),

    # ------------------------------------------------------------ 性能 · 游戏
    Toggle("perf.games_profile", "gaming", "游戏调度", "游戏任务高优先级配置",
           "MMCSS 的 Games 任务组：GPU 优先级 8、CPU 优先级 6、调度类别 High。",
           "medium", [
               e("HKLM", GAMES, "GPU Priority", 8, 8),
               e("HKLM", GAMES, "Priority", 6, 2),
               e("HKLM", GAMES, "Scheduling Category", "High", "Medium", "sz"),
               e("HKLM", GAMES, "SFIO Priority", "High", "Normal", "sz"),
           ], admin=True),
    Toggle("perf.network_throttle", "gaming", "游戏调度", "解除多媒体网络限流",
           "关闭 NetworkThrottlingIndex（默认每毫秒限 10 包），联机游戏抖动下降。",
           "medium", [e("HKLM", SP, "NetworkThrottlingIndex", 0xFFFFFFFF, 10)], admin=True),
    Toggle("perf.system_responsiveness", "gaming", "游戏调度", "多媒体抢占让位游戏",
           "SystemResponsiveness 从 20 降到 10，后台多媒体给前台游戏让路。",
           "medium", [e("HKLM", SP, "SystemResponsiveness", 10, 20)], admin=True),
    Toggle("perf.hags", "gaming", "游戏调度", "硬件加速 GPU 计划（HAGS）",
           "让 GPU 自己管理显存提交，降低延迟；需重启，部分老驱动不支持。",
           "medium", [e("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers",
                        "HwSchMode", 2, 1)], admin=True, reboot=True),
    Toggle("perf.fse_off", "gaming", "游戏调度", "禁用全屏优化",
           "绕过 DWM 的伪独占全屏（FSE），独显机器输入延迟更低。",
           "low", [
               e("HKCU", GAMECFG, "GameDVR_FSEBehaviorMode", 2, 0),
               e("HKCU", GAMECFG, "GameDVR_HonorUserFSEBehaviorMode", 1, 0),
               e("HKCU", GAMECFG, "GameDVR_DXGIHonorFSEWindowsCompatible", 1, 0),
           ]),
    Toggle("perf.gamedvr", "gaming", "游戏调度", "关闭后台录制（GameDVR）",
           "关掉 Xbox 后台录制，普遍能拿回 3%~8% 帧数。",
           "low", [
               e("HKCU", GAMECFG, "GameDVR_Enabled", 0, 1),
               e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
                 "AppCaptureEnabled", 0, 1),
           ]),
    Toggle("perf.game_mode", "gaming", "游戏调度", "开启 Windows 游戏模式",
           "系统自动抑制后台更新与通知，把资源倾向当前游戏。",
           "low", [
               e("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled", 1, 0),
               e("HKCU", r"Software\Microsoft\GameBar", "AllowAutoGameMode", 1, 0),
           ]),
    Toggle("perf.mouse_accel", "gaming", "输入精度", "关闭鼠标指针加速",
           "去掉系统的指针加速度曲线，FPS 甩枪轨迹可预测。",
           "low", [
               e("HKCU", r"Control Panel\Mouse", "MouseSpeed", "0", "1", "sz"),
               e("HKCU", r"Control Panel\Mouse", "MouseThreshold1", "0", "6", "sz"),
               e("HKCU", r"Control Panel\Mouse", "MouseThreshold2", "0", "10", "sz"),
           ], default_on=False),

    # ------------------------------------------------------------ 隐私
    Toggle("privacy.telemetry", "privacy", "诊断与遥测", "关闭诊断数据上传",
           "AllowTelemetry=0，把「可选诊断数据」彻底关到最低档。",
           "medium", [e("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DataCollection",
                        "AllowTelemetry", 0, 1)], admin=True),
    Toggle("privacy.ad_id", "privacy", "诊断与遥测", "关闭广告 ID 追踪",
           "应用拿不到你的广告标识符，跨应用定向投放失效。",
           "low", [e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo",
                     "Enabled", 0, 1)]),
    Toggle("privacy.feedback", "privacy", "诊断与遥测", "关闭反馈请求",
           "不再周期性弹「你觉得 Windows 怎么样」。",
           "low", [
               e("HKCU", r"Software\Microsoft\Siuf\Rules", "NumberOfSIUFInPeriod", 0, DEL),
               e("HKCU", r"Software\Microsoft\Siuf\Rules", "PeriodInNanoSeconds", 0, DEL),
           ]),
    Toggle("privacy.activity", "privacy", "活动与搜索", "关闭活动历史记录",
           "停止收集与上传时间线活动，同时清掉云端活动流开关。",
           "medium", [
               e("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\System",
                 "EnableActivityFeed", 0, 1),
               e("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\System",
                 "PublishUserActivities", 0, 1),
               e("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\System",
                 "UploadUserActivities", 0, 1),
           ], admin=True),
    Toggle("privacy.bing_search", "privacy", "活动与搜索", "开始菜单不联网搜索",
           "本地搜索不再把关键词发到 Bing，输入体验也更干净。",
           "low", [
               e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Search",
                 "BingSearchEnabled", 0, 1),
               e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Search",
                 "CortanaConsent", 0, 1),
           ]),
    Toggle("privacy.cortana", "privacy", "活动与搜索", "禁用 Cortana",
           "通过策略关闭语音助手入口。",
           "medium", [e("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\Windows Search",
                        "AllowCortana", 0, DEL)], admin=True),
    Toggle("privacy.copilot", "privacy", "活动与搜索", "关闭 Copilot 侧边栏",
           "任务栏 Copilot 入口与快捷键关闭。",
           "low", [e("HKCU", r"Software\Policies\Microsoft\Windows\WindowsCopilot",
                     "TurnOffWindowsCopilot", 1, DEL)]),
    Toggle("privacy.widgets", "privacy", "活动与搜索", "关闭资讯与小组件",
           "任务栏小组件面板不再拉取新闻流，后台网络请求明显减少。",
           "medium", [e("HKLM", r"SOFTWARE\Policies\Microsoft\Dsh",
                        "AllowNewsAndInterests", 0, DEL)], admin=True),
    Toggle("privacy.suggestions", "privacy", "推荐与推送", "关闭应用推荐与提示",
           "开始菜单推荐、设置页推广、锁屏 Spotlight 广告一并关闭。",
           "low", [
               e("HKCU", CDM, "SubscribedContent-338389Enabled", 0, 1),
               e("HKCU", CDM, "SystemPaneSuggestionsEnabled", 0, 1),
               e("HKCU", CDM, "SilentInstalledAppsEnabled", 0, 1),
               e("HKCU", CDM, "SoftLandingEnabled", 0, 1),
           ]),
    Toggle("privacy.location", "privacy", "权限", "关闭系统定位",
           "禁用全局位置服务，地图/天气类应用将无法定位。",
           "medium", [e("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\LocationAndSensors",
                        "DisableLocation", 1, 0)], admin=True, default_on=False),
    Toggle("privacy.webcam", "privacy", "权限", "禁止应用访问摄像头",
           "ConsentStore 摄像头策略改为 Deny，需要视频会议时请手动放行。",
           "high", [e("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam",
                      "Value", "Deny", "Allow", "sz")], admin=True, default_on=False,
           note="视频会议前请先关闭此项"),
    Toggle("privacy.microphone", "privacy", "权限", "禁止应用访问麦克风",
           "ConsentStore 麦克风策略改为 Deny，语音输入/通话会失效。",
           "high", [e("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
                      "Value", "Deny", "Allow", "sz")], admin=True, default_on=False,
           note="语音输入前请先关闭此项"),

    # ------------------------------------------------------------ 系统
    Toggle("sys.long_paths", "system", "文件系统", "启用长路径支持",
           "解除 260 字符路径限制，深层 node_modules / 嵌套压缩包不再报错。",
           "low", [e("HKLM", r"SYSTEM\CurrentControlSet\Control\FileSystem",
                     "LongPathsEnabled", 1, 0)], admin=True),
    Toggle("sys.show_ext", "system", "资源管理器", "显示文件扩展名",
           "避免把 .exe 当成 .pdf 双击，日常安全性提升。",
           "low", [e("HKCU", EXPLORER_ADV, "HideFileExt", 0, 1)]),
    Toggle("sys.this_pc", "system", "资源管理器", "桌面显示「此电脑」",
           "把此电脑图标放回桌面，减少两层点击。",
           "low", [e("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\HideDesktopIcons\NewStartPanel",
                     "{20D04FE0-3AEA-1069-A2D8-08002B30309D}", 0, 1)]),
    Toggle("sys.taskbar_left", "system", "界面", "任务栏图标左对齐",
           "回到 Win10 式左对齐布局，宽屏下更省鼠标行程。",
           "low", [e("HKCU", EXPLORER_ADV, "TaskbarAl", 0, 1)], default_on=False),
]


def by_module(module: str) -> List[Toggle]:
    return [t for t in CATALOG if t.module == module]


def get(toggle_id: str) -> Optional[Toggle]:
    for t in CATALOG:
        if t.id == toggle_id:
            return t
    return None


# ---------------------------------------------------------------- 一键预设

PRESETS: List[Dict[str, Any]] = [
    {
        "id": "game", "name": "游戏模式", "icon": "gamepad",
        "desc": "关掉录制与全屏优化、拉起游戏调度、切高性能电源，并给前台游戏绑大核。",
        "toggles": ["perf.games_profile", "perf.network_throttle", "perf.system_responsiveness",
                    "perf.fse_off", "perf.gamedvr", "perf.game_mode", "perf.hags",
                    "perf.visual_fx", "perf.transparency"],
        "power": "high", "services": ["SysMain"], "boost_process": True,
    },
    {
        "id": "boost", "name": "性能优先", "icon": "bolt",
        "desc": "视觉特效、动画、菜单延迟全关，网络与多媒体让位前台程序。",
        "toggles": ["perf.visual_fx", "perf.min_animate", "perf.menu_delay",
                    "perf.hover_time", "perf.startup_delay", "perf.transparency",
                    "perf.network_throttle", "perf.system_responsiveness",
                    "perf.foreground_boost"],
        "power": "high", "services": [], "boost_process": False,
    },
    {
        "id": "privacy", "name": "隐私加固", "icon": "shield",
        "desc": "遥测、广告 ID、活动历史、搜索联想、推荐推送一次关干净。",
        "toggles": ["privacy.telemetry", "privacy.ad_id", "privacy.feedback",
                    "privacy.activity", "privacy.bing_search", "privacy.cortana",
                    "privacy.copilot", "privacy.widgets", "privacy.suggestions"],
        "power": None, "services": ["DiagTrack", "dmwappushservice"], "boost_process": False,
    },
    {
        "id": "clean", "name": "极简系统", "icon": "sparkles",
        "desc": "性能优先 + 隐私加固 + 文件系统与资源管理器顺手设置。",
        "toggles": ["perf.visual_fx", "perf.min_animate", "perf.menu_delay",
                    "perf.startup_delay", "perf.transparency", "perf.network_throttle",
                    "privacy.telemetry", "privacy.ad_id", "privacy.activity",
                    "privacy.feedback", "privacy.suggestions", "privacy.bing_search",
                    "sys.long_paths", "sys.show_ext", "sys.this_pc"],
        "power": "high", "services": ["DiagTrack"], "boost_process": False,
    },
]


def preset(preset_id: str) -> Optional[Dict[str, Any]]:
    for p in PRESETS:
        if p["id"] == preset_id:
            return p
    return None
