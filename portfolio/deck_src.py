#!/usr/bin/env python3
"""Generate portfolio/deck.html: the 9-page portfolio deck ("star map" style).

Every page sits on a midnight-indigo starfield; text-heavy blocks and embedded
figures are ivory cards on top. The interface uses one indigo accent; the only
saturated colours are the agents' own (S P R C L T), so a colour always means
an agent. Upstream abstractions name no model vendor: the model service is a
replaceable layer. Starfields and timelines are generated here.

    python3 portfolio/deck_src.py   # writes deck.html; build.py then prints the PDF
"""

from __future__ import annotations

import math
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent

NIGHT, IVORY, CARD, LINE = "#0c1022", "#f6f3ec", "#fffdf8", "#e2dccf"
INK, MUTED, ACC, ACC_SOFT, ACC_DARK, STAR = "#1a2033", "#6b7187", "#4d56a6", "#e8e9f7", "#a9b0f0", "#f3ecd8"
AG = {"S": "#3f7d4e", "P": "#c8507f", "R": "#c7951c", "C": "#a8323e", "L": "#3a72b8", "T": "#5b5f66"}
URL = "github.com/Mark-Ke-MA/MyLagrangePoints"
TOTAL = 10

# ---------------------------------------------------------------- art

def starfield(seed: int, clusters: bool = True) -> str:
    rng = random.Random(seed)
    w, h = 1600, 900
    dots = []
    for _ in range(560):
        x, y, r = rng.uniform(0, w), rng.uniform(0, h), rng.choice([.6, .8, 1, 1.2, 1.7])
        dots.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r}" fill="{STAR}" fill-opacity="{rng.uniform(.12, .6):.2f}"/>')
    orbit = ""
    if clusters:
        cx, cy, rad = 1270, 470, 250
        orbit = (f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="none" stroke="{ACC_DARK}" stroke-opacity=".22" stroke-dasharray="2 7"/>'
                 f'<circle cx="{cx}" cy="{cy}" r="{rad * .55:.0f}" fill="none" stroke="{ACC_DARK}" stroke-opacity=".12"/>')
        for k, ang in [("S", 180), ("R", -70), ("C", -40), ("P", 20), ("L", 70)]:
            px, py = cx + rad * math.cos(math.radians(ang)), cy + rad * math.sin(math.radians(ang))
            for _ in range(72):
                dots.append(f'<circle cx="{rng.gauss(px, 22):.0f}" cy="{rng.gauss(py, 18):.0f}" r="1.7" fill="{AG[k]}" fill-opacity=".62"/>')
    return f'<svg class="bg" viewBox="0 0 {w} {h}" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">{orbit}{"".join(dots)}</svg>'


def corner(color: str, seed: int) -> str:
    rng = random.Random(seed)
    g = "".join(f'<circle cx="{rng.uniform(0, 180):.0f}" cy="{rng.uniform(0, 140):.0f}" r="1.4" fill="#a3a7b5" fill-opacity=".45"/>' for _ in range(28))
    d = "".join(f'<circle cx="{rng.gauss(95, 26):.0f}" cy="{rng.gauss(70, 20):.0f}" r="2.2" fill="{color}" fill-opacity=".6"/>' for _ in range(58))
    return f'<svg class="corner" viewBox="0 0 180 140" xmlns="http://www.w3.org/2000/svg">{g}{d}</svg>'


# ---------------------------------------------------------------- timeline & incident

D0, D1 = 76, 334
JOIN = [("S", 76, "System", "统筹团队，维护系统"), ("P", 76, "Pathway", "求职与职业规划"), ("C", 80, "Coding", "科研代码"),
        ("R", 119, "Research", "科研写作与讨论"), ("T", 213, "Test", "改动先在它身上试"), ("L", 251, "Life", "从 Pathway 拆出")]
LANE = {"S": 2, "P": 1, "C": 0, "R": 0, "T": 0, "L": 0}
GENS = [(76, 208, "第一代", "自建记忆，越做越重"), (208, 298, "第二代", "精简记忆，换到更稳的平台"), (298, 334, "第三代", "每位成员独立运行")]
INCIDENTS = [(215, "08-03", "end", 8), (226, "08-14", "start", -8), (296, "10-23", "middle", 0)]
MONTHS = [(91, "4 月"), (121, "5 月"), (152, "6 月"), (182, "7 月"), (213, "8 月"), (244, "9 月"), (274, "10 月"), (305, "11 月")]


def timeline() -> str:
    L, W, Y = 70, 1300, 250
    xo = lambda d: L + (d - D0) / (D1 - D0) * W
    o = ['<svg viewBox="0 10 1440 430" xmlns="http://www.w3.org/2000/svg" class="tl">']
    for a, b, name, note in GENS:
        x1, x2 = xo(a), xo(b)
        o.append(f'<rect x="{x1 + 2:.0f}" y="{Y + 70}" width="{x2 - x1 - 4:.0f}" height="78" rx="8" fill="{CARD}" stroke="{LINE}"/>'
                 f'<text x="{x1 + 16:.0f}" y="{Y + 102}" class="gn">{name}</text><text x="{x1 + 16:.0f}" y="{Y + 128}" class="gd">{note}</text>')
    o.append(f'<line x1="{L}" y1="{Y}" x2="{L + W}" y2="{Y}" stroke="#cfc8b8" stroke-width="2"/>')
    for d, m in MONTHS:
        x = xo(d)
        o.append(f'<line x1="{x:.0f}" y1="{Y - 6}" x2="{x:.0f}" y2="{Y + 6}" stroke="#cfc8b8"/><text x="{x:.0f}" y="{Y + 30}" text-anchor="middle" class="mo">{m}</text>')
    for d, lab, anchor, dx in INCIDENTS:
        x = xo(d)
        o.append(f'<path d="M{x:.0f} {Y + 2}l7 12h-14z" fill="#c0392b"/><text x="{x + dx:.0f}" y="{Y + 52}" text-anchor="{anchor}" class="inc">事故 {lab}</text>')
    for k, d, name, note in JOIN:
        x = xo(d) + (14 if k == "P" else 0) + (28 if k == "C" else 0)
        top = Y - 70 - LANE[k] * 62
        o.append(f'<line x1="{x:.0f}" y1="{top + 24}" x2="{x:.0f}" y2="{Y}" stroke="{AG[k]}" stroke-width="1.5" stroke-dasharray="3 3"/>'
                 f'<rect x="{x - 14:.0f}" y="{top - 4}" width="28" height="28" rx="7" fill="{AG[k]}"/><text x="{x:.0f}" y="{top + 16}" text-anchor="middle" class="lt">{k}</text>'
                 f'<text x="{x + 22:.0f}" y="{top + 9}" class="an">{name}</text><text x="{x + 22:.0f}" y="{top + 26}" class="ad">{note}</text>')
    o.append(f'<text x="{xo(86) + 120:.0f}" y="{Y - 150}" class="ad">× 设计、娱乐：试用后撤掉</text></svg>')
    return "".join(o)


STEPS = [("18:52", "系统成员开始例行升级", "ok"), ("18:58", "升级卡住，服务没恢复 → 失联", "bad"),
         ("20:14", "我和外部顾问 一起排查，手动恢复", "fix"), ("当晚", "修好两个原因；再遇失败已能自动恢复", "done")]


def incident() -> str:
    col = {"ok": ACC, "bad": "#c0392b", "fix": "#c7951c", "done": AG["S"]}
    o = ['<svg viewBox="0 0 760 520" xmlns="http://www.w3.org/2000/svg" class="inc-svg">',
         f'<line x1="70" y1="40" x2="70" y2="470" stroke="#cfc8b8" stroke-width="2"/>']
    for i, (t, txt, st) in enumerate(STEPS):
        y = 60 + i * 130
        o.append(f'<circle cx="70" cy="{y}" r="15" fill="{col[st]}"/>')
        if st == "bad":
            o.append(f'<path d="M63 {y - 7}l14 14m0 -14l-14 14" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>')
        if st == "done":
            o.append(f'<path d="M62 {y}l6 6l10 -12" stroke="#fff" stroke-width="2.6" fill="none" stroke-linecap="round"/>')
        o.append(f'<text x="108" y="{y - 6}" class="it">{t}</text><text x="108" y="{y + 24}" class="ix">{txt}</text>')
    return "".join(o) + "</svg>"


# ---------------------------------------------------------------- page chrome

LIGHT, SOFT, FAINT = "#e7e8f5", "#a6abcb", "#5d6386"

CSS = f"""
@page{{size:1600px 900px;margin:0}}*{{box-sizing:border-box}}html,body{{margin:0;padding:0;background:{NIGHT}}}
body{{-webkit-print-color-adjust:exact;print-color-adjust:exact;font-family:-apple-system,"PingFang SC","Helvetica Neue",Arial,sans-serif;color:{LIGHT}}}
.slide{{width:1600px;height:900px;position:relative;overflow:hidden;break-after:page;background:{NIGHT}}}.slide:last-child{{break-after:auto}}
.bg{{position:absolute;inset:0;width:100%;height:100%}}.layer{{position:absolute;inset:0;padding:72px 88px 64px}}
.corner{{position:absolute;right:40px;top:22px;width:150px;height:116px}}
.kick{{font:600 15px/1 "SF Mono",Menlo,monospace;letter-spacing:.16em;color:{ACC_DARK};text-transform:uppercase}}
h1{{font-size:46px;line-height:1.2;margin:14px 0 0;font-weight:700;letter-spacing:-.5px;color:#fff}}
h2{{font-size:24px;margin:0 0 12px;font-weight:650}}
p,li,td{{font-size:19px;line-height:1.6}}
.lead{{font-size:20px;color:{SOFT};margin:12px 0 0}}
.on-dark li,.on-dark p{{color:{LIGHT}}}.on-dark b{{color:#fff}}
.on-dark .card p,.on-dark .card li,.on-dark .card td{{color:{INK}}}.on-dark .card b{{color:{INK}}}.on-dark .card .muted{{color:{MUTED}}}.on-dark .card .no{{color:#9a6b3c !important}}
.card{{background:{IVORY};color:{INK};border-radius:18px;padding:30px 32px;box-shadow:0 10px 30px rgba(0,0,0,.25)}}
.card .muted{{color:{MUTED}}}
.ghost{{background:rgba(169,176,240,.07);border:1px solid #2a3152;border-radius:18px;padding:26px 30px;color:{LIGHT}}}
.tag{{display:inline-block;font:600 13px/1 "SF Mono",Menlo,monospace;padding:6px 10px;border-radius:8px;background:{ACC_SOFT};color:{ACC};letter-spacing:.06em}}
.grid{{display:grid;gap:22px}}
.figure{{border-radius:16px;overflow:hidden;background:#fff;box-shadow:0 14px 40px rgba(0,0,0,.35)}}.figure img{{display:block;width:100%}}
.panel{{background:{IVORY};border-radius:18px;padding:14px 10px;box-shadow:0 10px 30px rgba(0,0,0,.25)}}
ul.tight{{margin:0;padding-left:22px}}ul.tight li{{margin:8px 0;font-size:19px}}
table{{border-collapse:collapse;width:100%}}td{{padding:13px 14px;border-bottom:1px solid {LINE};vertical-align:top;font-size:19px}}
.no{{font-size:16px !important;color:#9a6b3c !important;margin-top:12px !important}}
.foot{{position:absolute;left:88px;right:88px;bottom:26px;display:flex;justify-content:space-between;font:13px/1 "SF Mono",Menlo,monospace;color:{FAINT}}}
.num{{font:700 46px/1 "SF Mono",Menlo,monospace;color:#fff}}.num small{{font:500 17px/1 -apple-system,"PingFang SC",sans-serif;color:{ACC_DARK};margin-left:6px}}
.label{{font-size:15px;color:{ACC_DARK};margin-top:10px}}
.tl text,.inc-svg text{{font-family:-apple-system,"PingFang SC",sans-serif}}
.tl .gn{{font-size:18px;font-weight:650;fill:{INK}}}.tl .gd{{font-size:15px;fill:{MUTED}}}.tl .mo{{font-size:14px;fill:{MUTED}}}
.tl .inc{{font-size:13px;font-weight:600;fill:#c0392b}}.tl .lt{{font-size:15px;font-weight:700;fill:#fff}}
.tl .an{{font-size:16px;font-weight:600;fill:{INK}}}.tl .ad{{font-size:13px;fill:{MUTED}}}
.inc-svg .it{{font-size:16px;font-family:"SF Mono",Menlo,monospace;fill:{MUTED}}}.inc-svg .ix{{font-size:22px;font-weight:600;fill:{INK}}}
.chip{{display:inline-block;padding:7px 12px;border-radius:9px;font-size:16px;margin:0 8px 10px 0;background:{ACC_SOFT};color:{ACC}}}
"""


def page(n: int, kicker: str, title: str, body: str, color: str, ref: str, lead: str = "", pad: str = "") -> str:
    lead_html = f'<p class="lead">{lead}</p>' if lead else ""
    return (f'<section class="slide">{starfield(300 + n, clusters=False)}{corner(color, 100 + n)}'
            f'<div class="layer on-dark" style="{pad}"><div class="kick">{kicker}</div>'
            f'<h1>{title}</h1>{lead_html}{body}</div><div class="foot"><span>{ref}</span><span>{n:02d} / {TOTAL:02d}</span></div></section>')


# ---------------------------------------------------------------- slides

def cover() -> str:
    metrics = [("259", "天", "连续运行"), ("6", "位", "AI 成员，各有分工"), ("40", "次/天", "日常交流"),
               ("3", "万行", "代码 · 近 900 测试"), ("3", "家", "模型换过，团队完整随迁")]
    ms = "".join(f'<div><div class="num">{v}<small>{u}</small></div><div class="label">{l}</div></div>' for v, u, l in metrics)
    return (f'<section class="slide">{starfield(20261130)}<div class="layer"><div class="kick">Portfolio · 2026</div>'
            f'<h1 style="font-size:92px;margin-top:40px;letter-spacing:-1px">MyLagrangePoints</h1>'
            f'<p style="font-size:30px;margin:16px 0 0;color:#d6d8f2">一个人，带一支 AI 团队，长期稳定地工作</p>'
            f'<p style="font-size:22px;margin:34px 0 0;color:#fff"><b>Ke (Mark) Ma</b><span style="color:{ACC_DARK}">　·　在读天体物理博士</span></p>'
            f'<p style="font-size:20px;line-height:1.75;color:#c9cbe2;max-width:830px;margin-top:24px;padding-left:18px;border-left:2px solid {ACC_DARK}">'
            f'2026 年 3 月起，我把科研、编程、求职和生活事务交给一支自己搭建的 AI 团队，至今连续运行 259 天。'
            f'难的不是让 AI 回答问题，而是让它几个月如一日地可靠工作，并且不被任何一家模型绑定。</p>'
            f'<div style="display:flex;gap:46px;position:absolute;left:88px;bottom:118px">{ms}</div>'
            f'<div style="position:absolute;left:88px;right:88px;bottom:58px;display:flex;justify-content:space-between;font-size:17px;color:{ACC_DARK}">'
            f'<span>我负责设计与验收，代码主要由 AI 编写</span><span style="font:15px \'SF Mono\',Menlo,monospace">{URL}</span></div></div></section>')


def problem() -> str:
    cards = [("记得住", "对话越长，AI 越慢、越健忘", "定期换新对话，靠交接和记忆接上"),
             ("查得到", "AI 写的摘要会丢细节", "保存原话，随时可以逐字核对"),
             ("不出错", "消息会重发，程序会崩溃", "拿不准就停下来问，绝不重复执行"),
             ("管得动", "六位成员，只有我一个人维护", "统一升级，一个页面看全局"),
             ("带得走", "模型和平台会变", "换掉底座，团队和记忆都还在")]
    c = "".join(f'<div class="card" style="padding:26px 24px"><span class="tag">{t}</span><h2 style="margin-top:16px;font-size:23px">{h}</h2>'
                f'<p style="margin:0;font-size:18px">→ {a}</p></div>' for t, h, a in cards)
    body = (f'<div class="grid" style="grid-template-columns:repeat(5,1fr);gap:18px;margin-top:56px">{c}</div>'
            f'<div class="ghost" style="margin-top:46px;display:flex;gap:40px;align-items:center">'
            f'<div style="font-size:22px;font-weight:650;white-space:nowrap;color:#fff">我的角色</div><div style="font-size:20px">发现需求、定规则、做取舍、验收结果。代码主要由 AI 编写。</div></div>')
    return page(2, "01 · 问题", "长期使用 AI 的五个难题", body, AG["T"], "MyLagrangePoints")


def space() -> str:
    body = ('<div style="display:grid;grid-template-columns:900px 1fr;gap:40px;margin-top:22px;align-items:start">'
            '<div class="figure"><img src="../assets/diagrams/demand-space.svg" alt="需求空间示意"></div><div style="padding-top:20px">'
            '<p style="margin:0 0 14px">把生活里的事画成点，相近的事会聚成一团。</p>'
            '<ul class="tight"><li>一团很密 → 交给一位专门的 AI</li><li>零散的事 → 就近合并给一位</li><li>一位负担过重 → 拆成两位</li></ul>'
            '<div class="card" style="margin-top:22px;padding:18px 20px"><p style="font-size:17px;margin:0">拆太细：沟通和维护成本高<br>拆太粗：AI 负担重，成本也高</p></div>'
            '<p style="font-size:17px;margin-top:22px">这张图事先看不见，所以团队是<b>边用边试</b>出来的：猜错就撤，太挤就拆。</p></div></div>')
    return page(3, "02 · 分工", '按需求的"密度"分工', body, AG["R"], "docs/decisions/D01", pad="padding-top:56px")


def evolution() -> str:
    body = (f'<div class="panel" style="margin-top:22px">{timeline()}</div>'
            '<p style="margin-top:22px"><b>每次升级都一样：</b>先测试 → 分批迁移 → 逐个验收 → 留好备份再退役</p>')
    return page(4, "03 · 演化", "团队是边用边长出来的", body, AG["P"], "docs/story.md", lead="猜错就撤，太挤就拆；系统也跟着换了三代。")


def architecture() -> str:
    body = ('<div style="display:grid;grid-template-columns:1080px 1fr;gap:30px;margin-top:22px;align-items:start">'
            '<div class="figure"><img src="../assets/diagrams/system-map.svg" alt="架构总览"></div><div>'
            '<ul class="tight"><li>手机、电脑、Telegram、飞书都能找到同一位成员，对话不断档</li><li>每位成员有自己的记忆、权限和工作区，互不干扰</li>'
            '<li>每天自动整理记忆、备份、清理</li><li>不对外开放任何入口，外人连不进来</li></ul>'
            '<div class="ghost" style="margin-top:22px;padding:18px 20px"><p style="font-size:16px;margin:0">模型服务是可替换的一层；让团队长期工作的设施，是我搭的。</p></div></div></div>')
    return page(5, "04 · 架构", "六位成员，一台家用主机", body, AG["S"], "docs/architecture.md", pad="padding-top:52px")


def portability() -> str:
    keep = ["每位成员的身份与规则（纯文本源头，统一组装）", "全部记忆：原话存成普通文件", "工作区与交接协议（Markdown）", "维护、备份、救援的流程与手册"]
    adapt = ["连接模型与客户端的运行时", "消息平台的接入"]
    body = ('<div style="display:grid;grid-template-columns:1.25fr 1fr;gap:24px;margin-top:40px">'
            f'<div class="card"><span class="tag">带得走 · 属于我</span><h2 style="margin-top:16px">团队真正的"本体"</h2><ul class="tight">{"".join(f"<li>{x}</li>" for x in keep)}</ul></div>'
            f'<div class="card"><span class="tag">可替换 · 适配层</span><h2 style="margin-top:16px">换模型时要改的部分</h2><ul class="tight">{"".join(f"<li>{x}</li>" for x in adapt)}</ul>'
            '<p class="muted" style="font-size:16px;margin-top:16px">目前使用 OpenAI 的模型与客户端。</p></div></div>'
            '<div class="ghost" style="margin-top:26px"><p style="margin:0"><b>模型换过三家，底座换过两次：</b>模型先后用过 GLM、MiniMax、OpenAI；底座 7 月从 OpenClaw 迁到 Codex，10 月改为每位成员独立运行。'
            '每一次，成员、记忆和工作区都完整随迁。灾后手册里也写好了"换一家模型时怎样迁出"。</p></div>')
    return page(6, "05 · 可迁移", "换得掉模型，带得走团队", body, AG["L"], "docs/decisions/D09",
                lead="不被任何一家模型或平台绑定，正是我自己搭这套系统的初衷。")


def decisions() -> str:
    ds = [("D2", "长对话定期换代", "每位成员只有一条主对话；太长就换新的，靠交接和记忆接上。", "每次重开（会忘）· 一直不换（越来越慢）"),
          ("D4", "消息绝不重复执行", "先记下\"要做什么\"再执行；结果拿不准时，停下来等人确认。", "失败就重试（可能重复发邮件、重复改文件）"),
          ("D5", "记忆存原话，不存摘要", "原话可以逐字核对，换模型也带得走；代价是检索要靠关键词。", "AI 摘要（会丢细节，无法核对）"),
          ("D7", "救援工具独立存放", "出事时它不会跟着一起坏；高风险操作前先存档。", "只靠日常备份（没有干净的恢复点）")]
    c = "".join(f'<div class="card" style="padding:26px 32px"><span class="tag">{t}</span><h2 style="margin-top:14px">{h}</h2>'
                f'<p style="font-size:18px;margin:0">{d}</p><p class="no">没选：{n}</p></div>' for t, h, d, n in ds)
    body = (f'<div class="grid" style="grid-template-columns:1fr 1fr;margin-top:30px;gap:20px">{c}</div>'
            f'<p style="font-size:17px;margin-top:26px;color:{SOFT}">仓库里共有 9 个决策，每个都写明背景、可选方案和代价。</p>')
    return page(7, "06 · 设计决策", "四个关键取舍", body, AG["C"], "docs/decisions/")


def incident_page() -> str:
    gains = ["失败后自动回到最后一个可用状态", "动手前先检查配置", "故意制造故障来演练：3 秒内恢复", "救援工具独立存放"]
    body = (f'<div style="display:grid;grid-template-columns:780px 1fr;gap:34px;margin-top:28px;align-items:start"><div class="panel">{incident()}</div>'
            f'<div class="card"><h2>留下的改进</h2><ul class="tight">{"".join(f"<li>{g}</li>" for g in gains)}</ul>'
            '<h2 style="margin-top:24px">分工</h2><p style="font-size:18px;line-height:1.7;margin:0">我：判断现场、执行每一步、决定何时重试<br>'
            '外部顾问：根据日志分析，3 条建议全部采用<br>系统成员：找原因、写修复和测试</p></div></div>')
    return page(8, "07 · 事故复盘", "一次事故：升级失败，当晚修好", body, "#c0392b", "docs/incidents/2026-10-23-rotation-failure.md", lead="10 月 23 日")


def observatory() -> str:
    body = ('<div style="display:grid;grid-template-columns:1000px 1fr;gap:30px;margin-top:22px;align-items:start">'
            '<div class="figure" style="height:640px"><img src="img/observatory-activity.png" alt="观测台演示模式"></div><div>'
            f'<p style="font-size:18px;margin:0">我定需求和版式，AI 实现，我验收。<span style="color:{SOFT}">截图为演示数据。</span></p>'
            '<ul class="tight" style="margin-top:14px"><li>只统计数量，不读聊天内容</li><li>没有数据就显示"缺失"，不画成 0</li><li>上线第一天就发现了 4 个备份问题</li></ul>'
            '<div class="ghost" style="margin-top:22px;padding:18px 20px"><p style="font-size:16px;margin:0">公开前也做过检查：脱敏后的代码通过了原有测试，并经过隐私扫描。</p></div></div></div>')
    return page(9, "08 · 观测", "一个页面，看清全局", body, AG["L"], "components/observatory", pad="padding-top:52px")


def closing() -> str:
    rows = [("我", "发现需求、定规则、做取舍、验收"), ("系统成员", "维护系统、修代码、写文档"), ("各分工成员", "负责各自领域，用\"交接文件\"协作"),
            ("测试成员", "系统改动先在它身上试"), ("外部顾问", "出事时帮忙诊断，只读不写")]
    decided = ["每位成员的设立、命名与撤销", "精简记忆、迁移平台", "设立专门的测试成员", "改系统先测试、分批上线", "旧系统退役前保留两份备份", "观测页面的需求与设计"]
    t = "".join(f'<tr><td style="width:190px"><b>{a}</b></td><td>{b}</td></tr>' for a, b in rows)
    d = "".join(f"<li>{x}</li>" for x in decided)
    return (f'<section class="slide">{starfield(7, clusters=False)}<div class="layer"><div class="kick">09 · 协作</div>'
            f'<h1>一个人，加一支 AI 团队</h1>'
            f'<div style="display:grid;grid-template-columns:1.1fr 1fr;gap:28px;margin-top:30px">'
            f'<div class="card"><h2>谁做什么</h2><table>{t}</table></div>'
            f'<div class="card"><h2>我拍板的关键决定</h2><ul class="tight">{d}</ul><p class="muted" style="font-size:15px;margin-top:10px">每一项都有当时的记录可查。</p></div></div>'
            f'<div style="position:absolute;left:88px;right:88px;bottom:58px;display:flex;justify-content:space-between;align-items:flex-end">'
            f'<div><div style="font-size:26px;font-weight:700;color:#fff">Ke (Mark) Ma</div><div style="font-size:16px;margin-top:6px;color:{ACC_DARK}">在读天体物理博士 · 数值建模、统计推断、科学计算</div></div>'
            f'<div style="text-align:right;font:16px/1.7 \'SF Mono\',Menlo,monospace;color:{ACC_DARK}">{URL}<br>mark-ke-ma.github.io</div></div></div>'
            f'<div class="foot"><span>© 2026 Ke (Mark) Ma</span><span>{TOTAL:02d} / {TOTAL:02d}</span></div></section>')


APPENDIX = [("system", "S", "System 的工作区", "维护整套系统：手册、工具台账、设施源码，以及任务结束即清空的临时区。"),
            ("pathway", "P", "Pathway 的工作区", "求职：搜索 → 申请 → 记录；经历卡片是唯一的事实来源，措辞和简历都从它派生。"),
            ("coding", "C", "Coding 的工作区", "科研代码：按研究阶段组织项目和长期代码知识，验证状态分层记录。"),
            ("research", "R", "Research 的工作区", "科研写作：文献卡片、稿件、报告各有归属；通用文献库与稿件书目分开维护。")]


def appendix_page(i: int) -> str:
    key, k, title, note = APPENDIX[i]
    return (f'<section class="slide">{starfield(500 + i, clusters=False)}{corner(AG[k], 600 + i)}'
            f'<div class="layer on-dark" style="padding-top:40px"><div class="kick">附录 A{i + 1} · 工作区</div>'
            f'<h1 style="font-size:36px;margin-top:10px">{title}</h1><p class="lead" style="margin-top:6px;font-size:18px">{note}</p>'
            f'<div class="figure" style="width:1230px;margin:18px auto 0"><img src="../assets/diagrams/workspace-{key}.svg" alt="{title}"></div></div>'
            f'<div class="foot"><span>specimen/{key}/ · 协议原文见仓库</span><span>A{i + 1} / A{len(APPENDIX)}</span></div></section>')


def main() -> None:
    slides = [cover(), problem(), space(), evolution(), architecture(), portability(), decisions(), incident_page(), observatory(), closing()]
    assert len(slides) == TOTAL
    slides += [appendix_page(i) for i in range(len(APPENDIX))]
    html = (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>MyLagrangePoints · 作品集</title>'
            f'<style>{CSS}</style></head><body>{"".join(slides)}</body></html>')
    (HERE / "deck.html").write_text(html, encoding="utf-8")
    print(f"deck.html: {len(slides)} slides ({TOTAL} + appendix {len(APPENDIX)})")


if __name__ == "__main__":
    main()
