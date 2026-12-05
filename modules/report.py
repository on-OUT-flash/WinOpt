# -*- coding: utf-8 -*-
"""报告渲染：单文件离线 HTML（内联 CSS，无外链、无脚本、无遥测）。"""
from __future__ import annotations

import html
import os
import time
from typing import Any, Dict, List

from kernel import sysinfo

REPORT_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.abspath(".")),
                          "WinOpt", "reports")

CSS = """
:root{--bg:#f2f3f7;--card:rgba(255,255,255,.72);--fg:#11131a;--muted:#6a7080;
--line:rgba(0,0,0,.08);--blue:#0a84ff;--green:#30d158;--orange:#ff9f0a;--red:#ff3b30;--purple:#af52de}
@media (prefers-color-scheme:dark){:root{--bg:#0b0d11;--card:rgba(28,30,36,.76);--fg:#f2f4f8;
--muted:#9aa1ad;--line:rgba(255,255,255,.1)}}
*{box-sizing:border-box;margin:0;padding:0}
body{background:radial-gradient(1200px 600px at 20% -10%,rgba(10,132,255,.18),transparent 60%),
radial-gradient(900px 500px at 90% 0%,rgba(175,82,222,.16),transparent 55%),var(--bg);
color:var(--fg);font:14px/1.65 -apple-system,"SF Pro Text","Segoe UI Variable","Microsoft YaHei",sans-serif;
padding:40px 28px 80px;-webkit-font-smoothing:antialiased}
.wrap{max-width:960px;margin:0 auto}
.hero{display:flex;align-items:center;gap:18px;margin-bottom:26px}
.logo{width:52px;height:52px;border-radius:16px;background:linear-gradient(145deg,#0a84ff,#5e5ce6);
display:grid;place-items:center;color:#fff;font-weight:700;font-size:20px;
box-shadow:0 10px 26px rgba(10,132,255,.35)}
h1{font-size:26px;letter-spacing:-.4px;font-weight:700}
.sub{color:var(--muted);font-size:13px;margin-top:2px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:14px;margin-bottom:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:18px 20px;
backdrop-filter:blur(24px);-webkit-backdrop-filter:blur(24px);
box-shadow:0 8px 30px rgba(0,0,0,.05);margin-bottom:16px}
.kpi b{display:block;font-size:26px;font-weight:700;letter-spacing:-.5px}
.kpi span{color:var(--muted);font-size:12px}
h2{font-size:16px;font-weight:650;margin-bottom:12px;letter-spacing:-.2px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:9px 10px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
tr:last-child td{border-bottom:0}
code{background:rgba(127,127,127,.14);padding:1px 6px;border-radius:6px;font-size:12px;
font-family:ui-monospace,SFMono-Regular,Consolas,monospace;word-break:break-all}
.tag{display:inline-block;padding:1px 9px;border-radius:999px;font-size:11px;font-weight:600;color:#fff}
.low{background:var(--green)}.medium{background:var(--orange)}.high{background:var(--red)}
.applied{background:var(--green)}.failed{background:var(--red)}.skipped{background:#8e8e93}
.rolled_back{background:var(--blue)}
.bar{height:9px;border-radius:999px;background:rgba(127,127,127,.18);overflow:hidden;margin-top:8px}
.bar>i{display:block;height:100%;border-radius:999px;background:linear-gradient(90deg,#0a84ff,#5e5ce6)}
.muted{color:var(--muted);font-size:12px}
.empty{color:var(--muted);font-size:13px;padding:8px 0}
@media print{body{background:#fff;padding:0}.card{box-shadow:none;border:1px solid #ddd;
break-inside:avoid;background:#fff}}
"""


def _kpi(value: Any, label: str) -> str:
    return f"<div class='card kpi'><b>{html.escape(str(value))}</b><span>{html.escape(label)}</span></div>"


def _human(size: int) -> str:
    size = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} TB"


def build(data: Dict[str, Any]) -> Dict[str, Any]:
    info = sysinfo.os_info()
    cpu = sysinfo.cpu_info()
    mem = sysinfo.memory()
    disks = sysinfo.disks()
    snap = data.get("snapshot") or {}
    actions: List[Dict[str, Any]] = data.get("actions") or []
    freed = int(data.get("freed", 0))

    parts: List[str] = []
    parts.append("<div class='wrap'>")
    parts.append("<div class='hero'><div class='logo'>W</div><div>"
                 "<h1>WinOpt 优化报告</h1>"
                 f"<div class='sub'>{html.escape(info['name'])} {html.escape(info['version'])} "
                 f"· Build {html.escape(info['build'])} · {html.escape(cpu['name'])}</div>"
                 "</div></div>")

    parts.append("<div class='grid'>")
    parts.append(_kpi(len(actions), "本次变更项"))
    parts.append(_kpi(sum(1 for a in actions if a.get("status") == "applied"), "成功生效"))
    parts.append(_kpi(sum(1 for a in actions if a.get("status") == "failed"), "失败"))
    parts.append(_kpi(_human(freed) if freed else "—", "释放空间"))
    parts.append("</div>")

    # 系统概况
    parts.append("<div class='card'><h2>系统概况</h2><table><tbody>")
    rows = [
        ("操作系统", f"{info['name']} {info['version']} ({info['build']})"),
        ("处理器", f"{cpu['name']} · {cpu['logical']} 线程"
                   + (f"（{cpu['p_cores']}P + {cpu['e_cores']}E）" if cpu['hybrid'] else "")),
        ("内存", f"{_human(mem['used'])} / {_human(mem['total'])}（{mem['percent']}%）"),
        ("显卡", "、".join(sysinfo.gpu_names())),
        ("主机名", str(info["host"])),
        ("生成时间", time.strftime("%Y-%m-%d %H:%M:%S")),
    ]
    for label, value in rows:
        parts.append(f"<tr><th style='width:120px'>{label}</th><td>{html.escape(str(value))}</td></tr>")
    parts.append("</tbody></table></div>")

    # 磁盘
    if disks:
        parts.append("<div class='card'><h2>磁盘占用</h2><table><thead><tr>"
                     "<th>盘符</th><th>类型</th><th>已用</th><th>可用</th><th>占比</th>"
                     "</tr></thead><tbody>")
        for d in disks:
            parts.append(
                f"<tr><td><b>{d['drive']}:</b></td><td>{d['type']}</td>"
                f"<td>{_human(d['used'])}</td><td>{_human(d['free'])}</td>"
                f"<td style='width:180px'><div class='bar'><i style='width:{d['percent']}%'></i></div>"
                f"<div class='muted'>{d['percent']}%</div></td></tr>")
        parts.append("</tbody></table></div>")

    # 变更明细
    parts.append("<div class='card'><h2>变更明细</h2>")
    if snap:
        parts.append(f"<div class='muted' style='margin-bottom:10px'>快照 "
                     f"<code>{html.escape(str(snap.get('snapshot_id','')))}</code> · "
                     f"{html.escape(str(snap.get('created_at','')))} · "
                     f"{html.escape(str(snap.get('label') or snap.get('module','')))}</div>")
    if not actions:
        parts.append("<div class='empty'>本次没有产生系统变更。</div>")
    else:
        parts.append("<table><thead><tr><th>项目</th><th>类型</th><th>风险</th>"
                     "<th>状态</th><th>变更前 → 后</th></tr></thead><tbody>")
        for a in actions:
            status = str(a.get("status", ""))
            risk = str(a.get("risk", "low"))
            before = a.get("before")
            after = a.get("after")
            if isinstance(before, dict) and "value" in before:
                before = before["value"]
            parts.append(
                f"<tr><td>{html.escape(str(a.get('description') or a.get('target')))}"
                f"<div class='muted'><code>{html.escape(str(a.get('target')))}</code></div></td>"
                f"<td>{html.escape(str(a.get('kind','')))}</td>"
                f"<td><span class='tag {risk}'>{risk}</span></td>"
                f"<td><span class='tag {status}'>{status}</span></td>"
                f"<td class='muted'>{html.escape(str(before))} → {html.escape(str(after))}</td></tr>")
        parts.append("</tbody></table>")
    parts.append("</div>")

    # 回滚入口
    parts.append("<div class='card'><h2>回滚</h2>"
                 "<p class='muted'>本报告对应的全部变更均已登记快照，可在 WinOpt「回滚中心」"
                 "按批次一键还原；不可回滚项（缓存清理、进程优先级）已在明细中标注。</p></div>")

    parts.append("<div class='muted' style='text-align:center;margin-top:26px'>"
                 "WinOpt · 本地生成 · 未上传任何数据</div>")
    parts.append("</div>")

    title = "WinOpt 优化报告 " + time.strftime("%Y-%m-%d %H:%M")
    doc = ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
           "<meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>"
           + "".join(parts) + "</body></html>")
    return {"title": title, "html": doc}


def write(html_text: str, name: str = "") -> str:
    os.makedirs(REPORT_DIR, exist_ok=True)
    filename = name or ("WinOpt-" + time.strftime("%Y%m%d-%H%M%S") + ".html")
    path = os.path.join(REPORT_DIR, filename)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html_text)
    return path
