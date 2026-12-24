"""生成依赖图静态矢量 SVG（全局图 / 局部图），用于 README 重点展示。

用法::

    .\\.venv\\Scripts\\python.exe scripts\\make_graph_svg.py

读取 ``data/seed/knowledge_points.json`` 与 ``data/seed/dependencies.json``，
输出：

* ``docs/dependency-graph-global.svg`` —— 全局依赖图（全部知识点铺开的依赖网）
* ``docs/dependency-graph-local.svg``  —— 局部依赖图（单个知识点的前置 / 后续）

渲染规则与应用内 ``web/graph3d.js`` 保持一致（同一套三维投影与配色），
并且只依赖 Python 标准库，不引入任何第三方绘图库。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed"
OUT = ROOT / "docs"

FONT = "system-ui,-apple-system,'Segoe UI','Microsoft YaHei',sans-serif"

INK = "#193635"
LIT_FILL = "#0d806d"      # 已点亮：无前置要求，可直接学习
UNLIT_FILL = "#d5e0e3"    # 未点亮
LIT_STROKE = "#086555"
UNLIT_STROKE = "#617980"
EDGE = "#779894"          # 普通依赖
EDGE_UP = "#246ace"       # 前置（指向焦点）
EDGE_DOWN = "#c76516"     # 后续（自焦点发出）
RING = "#104c48"          # 选中节点外环
MUTED = "#5b706e"

GLOBAL_FOCUS = "KP-B1-012"   # 速度：2 个前置 / 5 个后续，结构典型
LOCAL_FOCUS = "KP-B1-012"


def load() -> tuple[list[dict], list[dict]]:
    points = json.loads((SEED / "knowledge_points.json").read_text(encoding="utf-8"))
    deps = json.loads((SEED / "dependencies.json").read_text(encoding="utf-8"))
    return points, deps


def text_width(text: str, size: float = 13.0) -> float:
    """粗略估算文本宽度：中日韩字符按字号计，其余按 0.55 字号计。"""
    return sum(size if ord(ch) > 0x2E80 else size * 0.55 for ch in text)


def esc(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def clip_line(ax, ay, ar, bx, by, br):
    """把两点连线裁剪到两个圆之外，返回可见线段端点。"""
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length <= ar + br + 1:
        return None
    ux, uy = dx / length, dy / length
    return (ax + ux * ar, ay + uy * ar, bx - ux * (br + 1), by - uy * (br + 1))


def edges_svg(segments: list[dict]) -> str:
    """把边渲染成带箭头的线段。"""
    parts = []
    for seg in segments:
        line = clip_line(*seg["a"], seg["ra"], *seg["b"], seg["rb"])
        if not line:
            continue
        x1, y1, x2, y2 = line
        color = seg["color"]
        width = seg.get("width", 1)
        opacity = seg.get("opacity", 0.4)
        arrow = seg.get("arrow", False)
        parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{color}" stroke-width="{width}" stroke-opacity="{opacity}" '
            f'stroke-linecap="round"/>'
        )
        if arrow:
            ux, uy = (x2 - x1), (y2 - y1)
            length = math.hypot(ux, uy) or 1
            ux, uy = ux / length, uy / length
            size = 5 + width
            tip = (x2, y2)
            left = (x2 - ux * size + uy * size * 0.55, y2 - uy * size - ux * size * 0.55)
            right = (x2 - ux * size - uy * size * 0.55, y2 - uy * size + ux * size * 0.55)
            parts.append(
                f'<polygon points="{tip[0]:.1f},{tip[1]:.1f} {left[0]:.1f},{left[1]:.1f} '
                f'{right[0]:.1f},{right[1]:.1f}" fill="{color}" fill-opacity="{min(1, opacity + 0.35)}"/>'
            )
    return "".join(parts)


def place_labels(candidates: list[dict], nodes: list[dict], W: int, H: int) -> str:
    """贪心放置标签：优先高优先级的节点，避免互相遮挡。"""
    placed: list[tuple[float, float, float, float]] = []
    out = []
    for c in candidates:
        width = min(W - 16, text_width(c["name"]) + 18)
        height = 25.0
        x = min(max(c["u"] - width / 2, 8), W - width - 8)
        for y in (c["v"] + c["r"] + 8, c["v"] - c["r"] - height - 8):
            if y < 8 or y + height > H - 8:
                continue
            box = (x, y, width, height)
            if any(
                x < bx + bw and x + width > bx and y < by + bh and y + height > by
                for bx, by, bw, bh in placed
            ):
                continue
            if any(
                n["u"] > x - n["r"] and n["u"] < x + width + n["r"]
                and n["v"] > y - n["r"] and n["v"] < y + height + n["r"] and n is not c
                for n in nodes
            ):
                continue
            placed.append(box)
            fill = c.get("label_bg", "#ffffff")
            text_fill = c.get("label_fg", INK)
            out.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" '
                f'rx="7" fill="{fill}" fill-opacity="0.94"/>'
                f'<text x="{x + width / 2:.1f}" y="{y + height / 2:.1f}" text-anchor="middle" '
                f'dominant-baseline="central" font-family="{FONT}" font-size="13" '
                f'font-weight="600" fill="{text_fill}">{esc(c["name"])}</text>'
            )
            break
    return "".join(out)


def node_svg(node: dict) -> str:
    r = node["r"]
    if node["lit"]:
        stroke, fill, dash = LIT_STROKE, LIT_FILL, ""
    else:
        stroke, fill, dash = UNLIT_STROKE, UNLIT_FILL, ' stroke-dasharray="3 2"'
    parts = []
    if node.get("ring"):
        parts.append(
            f'<circle cx="{node["u"]:.1f}" cy="{node["v"]:.1f}" r="{r + 5:.1f}" '
            f'fill="none" stroke="{RING}" stroke-width="2"/>'
        )
    parts.append(
        f'<circle cx="{node["u"]:.1f}" cy="{node["v"]:.1f}" r="{r:.1f}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"{dash}/>'
    )
    if r >= 5:
        parts.append(
            f'<circle cx="{node["u"] - r * 0.28:.1f}" cy="{node["v"] - r * 0.32:.1f}" '
            f'r="{r * 0.29:.1f}" fill="#ffffff" fill-opacity="0.47"/>'
        )
    return "".join(parts)


def frame(W: int, H: int, title: str, subtitle: str, legend: list[tuple[str, str]],
          note: str) -> tuple[str, str]:
    """返回 (头部, 尾部)，头部含背景与标题，尾部含图例与说明。"""
    head = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">
<defs>
<radialGradient id="bg" cx="50%" cy="45%" r="72%">
<stop offset="0%" stop-color="#ffffff"/><stop offset="100%" stop-color="#eef7f5"/>
</radialGradient>
<pattern id="dots" width="20" height="20" patternUnits="userSpaceOnUse">
<circle cx="1" cy="1" r="1" fill="#bedad5" fill-opacity="0.44"/>
</pattern>
</defs>
<rect width="{W}" height="{H}" fill="url(#bg)"/>
<rect width="{W}" height="{H}" fill="url(#dots)"/>
<text x="40" y="58" font-size="30" font-weight="700" fill="{INK}">{esc(title)}</text>
<text x="40" y="90" font-size="15" fill="{MUTED}">{esc(subtitle)}</text>
'''
    chips = []
    x = 40
    y = H - 44
    for kind, label in legend:
        if kind == "lit":
            chip = (f'<circle cx="{x + 6}" cy="{y}" r="6" fill="{LIT_FILL}"/>', 20)
        elif kind == "unlit":
            chip = (f'<circle cx="{x + 6}" cy="{y}" r="6" fill="{UNLIT_FILL}" stroke="{UNLIT_STROKE}" stroke-dasharray="3 2"/>', 20)
        elif kind == "up":
            chip = (f'<line x1="{x}" y1="{y}" x2="{x + 18}" y2="{y}" stroke="{EDGE_UP}" stroke-width="2.5"/>', 26)
        else:
            chip = (f'<line x1="{x}" y1="{y}" x2="{x + 18}" y2="{y}" stroke="{EDGE_DOWN}" stroke-width="2.5"/>', 26)
        chips.append(chip[0])
        chips.append(
            f'<text x="{x + chip[1] + 2}" y="{y}" dominant-baseline="central" '
            f'font-size="13" fill="{MUTED}">{esc(label)}</text>'
        )
        x += chip[1] + 2 + text_width(label, 13) + 26
    chips.append(
        f'<text x="{W - 40}" y="{y}" text-anchor="end" dominant-baseline="central" '
        f'font-size="13" fill="{MUTED}">{esc(note)}</text>'
    )
    tail = "".join(chips) + "</svg>"
    return head, tail


def render_global(points: list[dict], deps: list[dict]) -> str:
    W, H = 1600, 1040
    n = len(points)
    side = min(W, H)
    scale = (side - 36) * 0.35
    index = {p["id"]: p for p in points}

    incoming = {p["id"]: [] for p in points}
    outgoing = {p["id"]: [] for p in points}
    for d in deps:
        incoming[d["to"]].append(d["from"])
        outgoing[d["from"]].append(d["to"])

    nodes = []
    for i, p in enumerate(points):
        radius = math.sqrt(i / n)
        angle = i * 2.399963
        z = 0.62 - 1.24 * radius * radius
        x = radius * math.cos(angle) * (1 - z / 4)
        y = radius * math.sin(angle) * (1 - z / 4)
        persp = 4 / (4 - z)
        nodes.append({
            "id": p["id"],
            "name": p["name"],
            "u": W / 2 + scale * x * persp,
            "v": H / 2 + scale * y * persp,
            "r": 7 * persp,
            "z": z,
            "lit": not incoming[p["id"]],
            "ring": p["id"] == GLOBAL_FOCUS,
        })
    nodes.sort(key=lambda item: item["z"])
    pos = {item["id"]: item for item in nodes}

    segments = []
    for d in deps:
        a, b = pos[d["from"]], pos[d["to"]]
        color, opacity, width = EDGE, 0.28, 1
        if d["from"] == GLOBAL_FOCUS or d["to"] == GLOBAL_FOCUS:
            color = EDGE_DOWN if d["from"] == GLOBAL_FOCUS else EDGE_UP
            opacity, width = 0.95, 2
        segments.append({"a": (a["u"], a["v"]), "b": (b["u"], b["v"]),
                         "ra": a["r"], "rb": b["r"], "color": color,
                         "opacity": opacity, "width": width, "arrow": color != EDGE})

    labels = []
    for p in points:
        node = pos[p["id"]]
        hub = len(incoming[p["id"]]) + len(outgoing[p["id"]])
        if p["id"] == GLOBAL_FOCUS:
            labels.append({"u": node["u"], "v": node["v"], "r": node["r"],
                           "name": p["name"], "priority": 3,
                           "label_bg": RING, "label_fg": "#ffffff"})
        elif hub >= 5:
            labels.append({"u": node["u"], "v": node["v"], "r": node["r"],
                           "name": p["name"], "priority": 2})
    labels.sort(key=lambda c: -c["priority"])

    focus = index[GLOBAL_FOCUS]
    head, tail = frame(
        W, H,
        "全局依赖图 · 全部知识点铺开的依赖网络",
        f"黄金角螺旋铺开 {n} 个知识点、{len(deps)} 条前置依赖，"
        f"圆点越大表示越靠近视野中心；可在应用内拖动旋转、滚轮缩放。",
        [("lit", "已点亮"), ("unlit", "未点亮"), ("up", "前置"), ("down", "后续")],
        f"聚焦：{focus['name']}",
    )
    body = (
        edges_svg(segments)
        + "".join(node_svg(item) for item in nodes)
        + place_labels(labels, nodes, W, H)
    )
    return head + body + tail


def render_local(points: list[dict], deps: list[dict]) -> str:
    W, H = 1400, 900
    side = min(W, H)
    scale = (side - 36) * 0.405
    index = {p["id"]: p for p in points}
    focus_id = LOCAL_FOCUS

    upstream = [d["from"] for d in deps if d["to"] == focus_id]
    downstream = [d["to"] for d in deps if d["from"] == focus_id]

    incoming = {p["id"]: [] for p in points}
    for d in deps:
        incoming[d["to"]].append(d["from"])

    def build(ids: list[str], sign: float):
        n = len(ids)
        nodes = []
        for k, pid in enumerate(ids):
            t = (k + 0.5) / n - 0.5
            x = sign * 0.68
            y = t * 1.62
            z = 0.34 * math.sin(t * 5 + (sign * 0.6))
            persp = 4 / (4 - z)
            nodes.append({
                "id": pid,
                "name": index[pid]["name"],
                "u": W / 2 + scale * x * persp,
                "v": H / 2 + scale * y * persp,
                "r": 14 * persp,
                "z": z,
                "lit": not incoming[pid],
            })
        return nodes

    left = build(upstream, -1)
    right = build(downstream, 1)
    fnode = {
        "id": focus_id, "name": index[focus_id]["name"],
        "u": W / 2, "v": H / 2, "r": 14, "z": 0.0,
        "lit": not incoming[focus_id], "ring": True,
    }
    nodes = left + [fnode] + right
    pos = {item["id"]: item for item in nodes}

    segments = []
    for pid in upstream:
        a, b = pos[pid], pos[focus_id]
        segments.append({"a": (a["u"], a["v"]), "b": (b["u"], b["v"]),
                         "ra": a["r"], "rb": b["r"], "color": EDGE_UP,
                         "opacity": 0.9, "width": 2, "arrow": True})
    for pid in downstream:
        a, b = pos[focus_id], pos[pid]
        segments.append({"a": (a["u"], a["v"]), "b": (b["u"], b["v"]),
                         "ra": a["r"], "rb": b["r"], "color": EDGE_DOWN,
                         "opacity": 0.9, "width": 2, "arrow": True})

    labels = [
        {"u": node["u"], "v": node["v"], "r": node["r"], "name": node["name"],
         "priority": 2}
        for node in nodes if node["id"] != focus_id
    ]
    labels.append({
        "u": fnode["u"], "v": fnode["v"], "r": fnode["r"], "name": fnode["name"],
        "priority": 3, "label_bg": RING, "label_fg": "#ffffff",
    })
    labels.sort(key=lambda c: -c["priority"])

    head, tail = frame(
        W, H,
        "局部依赖图 · 单个知识点的前置与后续",
        f"以「{index[focus_id]['name']}」为中心：左侧 {len(upstream)} 个直接前置，"
        f"右侧 {len(downstream)} 个直接后续；前置全部掌握后该点即点亮。",
        [("lit", "已点亮"), ("unlit", "未点亮"), ("up", "前置"), ("down", "后续")],
        f"中心：{index[focus_id]['name']}",
    )
    guide = ""
    body = guide + edges_svg(segments) + "".join(node_svg(item) for item in nodes) \
        + place_labels(labels, nodes, W, H)
    return head + body + tail


PAGE_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>知轨 · 知识依赖图（交互式）</title>
<style>
:root{--ink:#193635;--muted:#5b706e}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;display:flex;flex-direction:column;background:#f5f8f7;color:var(--ink);font:15px/1.7 system-ui,-apple-system,'Segoe UI','Microsoft YaHei',sans-serif;overflow:hidden}
header{display:flex;flex-wrap:wrap;gap:14px;align-items:center;padding:13px 20px;background:linear-gradient(125deg,#103e40,#146657);color:#fff}
header h1{margin:0;font-size:18px}
header .sub{font-size:13px;color:#c3e7dc}
.tools{display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin-left:auto}
.tools label{display:flex;gap:6px;align-items:center;font-size:13px;color:#c3e7dc}
select,button{font:inherit;color:#fff;background:#ffffff1f;border:1px solid #ffffff3a;border-radius:10px;padding:6px 10px;cursor:pointer}
button:hover,select:hover{background:#ffffff30}
option{color:#193635}
.modes{display:flex;background:#ffffff1f;padding:4px;border-radius:12px}
.modes button{border:0;background:none;padding:7px 14px}
.modes button[aria-pressed="true"]{background:#fff;color:#12685e;font-weight:650}
main{position:relative;flex:1;min-height:0}
canvas{width:100%;height:100%;display:block;touch-action:none;background:radial-gradient(#bedad570 1px,transparent 1px) 0 0/20px 20px,radial-gradient(ellipse,#fff,#eef7f5)}
.legend,.count,.hint{position:absolute;bottom:16px;display:flex;gap:16px;align-items:center;font-size:13px;color:#425f5c;background:#ffffffd9;padding:8px 14px;border-radius:12px;box-shadow:0 2px 10px #18353010;backdrop-filter:blur(3px)}
.legend{left:20px}
.count{right:20px}
.hint{left:50%;transform:translateX(-50%);color:#5b706e}
.legend span:before{content:'';display:inline-block;vertical-align:middle;margin-right:5px;width:10px;height:10px;border-radius:50%;background:#0d806d}
.legend span:nth-child(2):before{background:#d5e0e3;border:1px dashed #617980}
.legend span:nth-child(n+3):before{width:16px;height:3px;border-radius:2px;background:#246ace}
.legend span:nth-child(4):before{background:#c76516}
@media(max-width:820px){.hint{display:none}header .sub{display:none}}
</style>
</head>
<body>
<header>
  <div><h1>知轨 · 知识依赖图</h1><div class="sub">拖动旋转 · 滚轮缩放 · 右键或 Shift 拖动平移 · 点击节点查看其前置与后续</div></div>
  <div class="tools">
    <div class="modes"><button id="mLocal">当前视图</button><button id="mGlobal">全局视图</button></div>
    <label>中心知识点<select id="focus"></select></label>
    <label id="scopeWrap">书籍范围<select id="book"></select></label>
    <button id="reset">重置视角</button>
  </div>
</header>
<main>
  <canvas id="cv" tabindex="0" aria-label="三维依赖图，拖动旋转，滚轮缩放，方向键旋转，Shift 加方向键平移，加减键缩放，Home 重置"></canvas>
  <div class="legend"><span>已点亮</span><span>未点亮</span><span>前置</span><span>后续</span></div>
  <div class="count" id="count"></div>
  <div class="hint">拖动旋转 · 滚轮缩放 · 右键或 Shift 拖动平移</div>
</main>
<script>
const DATA = __DATA__;
const P = DATA.points, E = DATA.deps;
const byId = new Map(P.map(p => [p.id, p]));
const incoming = new Map(P.map(p => [p.id, []]));
const outgoing = new Map(P.map(p => [p.id, []]));
for (const [f, t] of E) { incoming.get(t)?.push(f); outgoing.get(f)?.push(t); }
const degree = id => (incoming.get(id)?.length || 0) + (outgoing.get(id)?.length || 0);
const ready = id => !(incoming.get(id)?.length);
const clamp = (n, a, b) => Math.min(b, Math.max(a, n));
const cv = document.getElementById('cv'), ctx = cv.getContext('2d');
const cam = () => ({yaw: 0, pitch: 0, zoom: 1, x: 0, y: 0});
const state = {global: false, book: '', focus: DATA.focus, cam: [cam(), cam()]};
let nodes = [], links = [], frame = 0, hovered = null;

const focusSel = document.getElementById('focus');
for (const p of P) focusSel.add(new Option(p.name, p.id));
focusSel.value = state.focus;
const bookSel = document.getElementById('book');
bookSel.add(new Option('全部书籍', ''));
for (const b of new Set(P.map(p => p.book).filter(Boolean))) bookSel.add(new Option(b, b));

function layout() {
  if (state.global) {
    const group = P.filter(p => !state.book || p.book === state.book);
    nodes = group.map((p, i) => {
      const r = Math.sqrt((i + 0.5) / group.length), a = i * 2.399963;
      const z = 0.62 - 1.24 * r * r;
      return {p, x: r * Math.cos(a) * (1 - z / 4), y: r * Math.sin(a) * (1 - z / 4), z,
        sel: p.id === state.focus, near: false, hub: degree(p.id) >= 6};
    });
    const allow = new Set(group.map(p => p.id));
    links = E.filter(([f, t]) => allow.has(f) && allow.has(t));
  } else {
    const up = incoming.get(state.focus) || [], dn = outgoing.get(state.focus) || [];
    nodes = [];
    up.forEach((id, k) => {
      const t = (k + 0.5) / up.length - 0.5;
      nodes.push({p: byId.get(id), x: -0.68, y: t * 1.62, z: 0.34 * Math.sin(t * 5 - 0.6), near: true});
    });
    dn.forEach((id, k) => {
      const t = (k + 0.5) / dn.length - 0.5;
      nodes.push({p: byId.get(id), x: 0.68, y: t * 1.62, z: 0.34 * Math.sin(t * 5 + 0.6), near: true});
    });
    nodes.push({p: byId.get(state.focus), x: 0, y: 0, z: 0, sel: true, near: true});
    links = E.filter(([f, t]) => f === state.focus || t === state.focus);
  }
  const ids = new Set(nodes.map(n => n.p.id));
  links = links.filter(([f, t]) => ids.has(f) && ids.has(t));
  request();
}

function request() { if (!frame) frame = requestAnimationFrame(paint); }

function paint() {
  frame = 0;
  const w = cv.clientWidth, h = cv.clientHeight;
  if (!w || !h || !nodes.length) return;
  const dpr = Math.min(devicePixelRatio, 2);
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const c = state.cam[state.global ? 1 : 0];
  const cy = Math.cos(c.yaw), sy = Math.sin(c.yaw), cp = Math.cos(c.pitch), sp = Math.sin(c.pitch);
  const side = Math.min(w, h);
  const scale = (side - 36) * (state.global ? 0.35 : 0.405) * c.zoom;
  const size = clamp(side * 0.18 / Math.sqrt(nodes.length), 3, state.global ? 7 : 14) * clamp(Math.sqrt(c.zoom), 0.75, 1.7);
  ctx.clearRect(0, 0, w, h);
  for (const n of nodes) {
    const x = n.x * cy + n.z * sy, z = n.z * cy - n.x * sy;
    n.depth = n.y * sp + z * cp;
    const persp = 4 / (4 - n.depth);
    n.u = w * (0.5 + c.x) + scale * x * persp;
    n.v = h * (0.5 + c.y) + scale * (n.y * cp - z * sp) * persp;
    n.r = size * persp + (n.sel ? 3 : 0);
  }
  nodes.sort((a, b) => a.depth - b.depth);
  const map = new Map(nodes.map(n => [n.p.id, n]));
  for (const [f, t] of links) {
    const a = map.get(f), b = map.get(t);
    if (!a || !b) continue;
    const active = a.sel || b.sel;
    const dx = b.u - a.u, dy = b.v - a.v, len = Math.hypot(dx, dy);
    if (len <= a.r + b.r) continue;
    const ux = dx / len, uy = dy / len, ex = b.u - ux * (b.r + 1), ey = b.v - uy * (b.r + 1);
    ctx.strokeStyle = ctx.fillStyle = active ? (a.sel ? '#c76516' : '#246ace') : '#77989462';
    ctx.lineWidth = active ? 2 : 1;
    ctx.beginPath(); ctx.moveTo(a.u + ux * a.r, a.v + uy * a.r); ctx.lineTo(ex, ey); ctx.stroke();
    if (active || c.zoom > 2) {
      ctx.beginPath(); ctx.moveTo(ex, ey);
      ctx.lineTo(ex - 8 * ux + 4 * uy, ey - 8 * uy - 4 * ux);
      ctx.lineTo(ex - 8 * ux - 4 * uy, ey - 8 * uy + 4 * ux); ctx.fill();
    }
  }
  const labels = [];
  for (const n of nodes) {
    if (n.u < -n.r || n.u > w + n.r || n.v < -n.r || n.v > h + n.r) continue;
    const lit = ready(n.p.id);
    if (n.sel || n === hovered) {
      ctx.beginPath(); ctx.arc(n.u, n.v, n.r + 5, 0, Math.PI * 2);
      ctx.strokeStyle = '#104c48'; ctx.lineWidth = 2; ctx.stroke();
    }
    ctx.beginPath(); ctx.arc(n.u, n.v, n.r, 0, Math.PI * 2);
    ctx.fillStyle = lit ? '#0d806d' : '#d5e0e3'; ctx.fill();
    ctx.lineWidth = 1.4; ctx.strokeStyle = lit ? '#086555' : '#617980';
    if (!lit) ctx.setLineDash([3, 2]);
    ctx.stroke(); ctx.setLineDash([]);
    if (n.r >= 5) {
      ctx.beginPath(); ctx.arc(n.u - n.r * 0.28, n.v - n.r * 0.32, n.r * 0.29, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff78'; ctx.fill();
    }
    if (n.sel || n === hovered || n.near || n.hub || nodes.length < 25 || c.zoom > 2) labels.push(n);
  }
  const prio = n => n === hovered ? 3 : n.sel ? 2 : (n.near || n.hub) ? 1 : 0;
  labels.sort((a, b) => prio(b) - prio(a));
  const used = [];
  ctx.textBaseline = 'middle'; ctx.textAlign = 'center'; ctx.font = '600 13px system-ui';
  for (const n of labels) {
    const width = Math.min(w - 8, ctx.measureText(n.p.name).width + 16, 190);
    const x = clamp(n.u - width / 2, 4, w - width - 4);
    const y = [n.v + n.r + 8, n.v - n.r - 33].find(v => v >= 1 && v + 25 < h
      && !used.some(b => x < b.x + b.width && x + width > b.x && Math.abs(v - b.y) < 26));
    if (y === undefined && prio(n) < 2) continue;
    const top = y ?? clamp(n.v + n.r + 8, 2, h - 27);
    used.push({x, y: top, width});
    ctx.fillStyle = n.sel ? '#104c48' : '#ffffffed';
    ctx.beginPath(); ctx.roundRect(x, top, width, 25, 7); ctx.fill();
    ctx.fillStyle = n.sel ? '#fff' : '#193635';
    ctx.fillText(n.p.name, x + width / 2, top + 12.5, width - 10);
  }
  document.getElementById('count').textContent =
    nodes.length + ' 个节点 · ' + links.length + ' 条依赖 · ' + nodes.filter(n => ready(n.p.id)).length + ' 已点亮';
}

function camera() { return state.cam[state.global ? 1 : 0]; }
function zoom(f) { const c = camera(); c.zoom = clamp(c.zoom * f, 0.25, 10); request(); }
function move(dx, dy, pan) {
  const c = camera();
  if (pan) { c.x += dx / cv.clientWidth; c.y += dy / cv.clientHeight; }
  else { c.yaw += dx * 0.009; c.pitch -= dy * 0.009; }
  request();
}
function hit(e) {
  const rect = cv.getBoundingClientRect();
  let pick, distance = Infinity;
  for (const n of nodes) {
    const d = Math.hypot(n.u - e.clientX + rect.left, n.v - e.clientY + rect.top);
    if (d <= Math.max(n.r + 4, 12) && d <= distance) { pick = n; distance = d; }
  }
  return pick;
}

const pointers = new Map();
let moved = false, origin;
cv.oncontextmenu = e => e.preventDefault();
cv.onwheel = e => { e.preventDefault(); zoom(Math.exp(-e.deltaY * (e.deltaMode ? 0.04 : 0.0015))); };
cv.onpointerdown = e => {
  cv.focus(); cv.setPointerCapture(e.pointerId); pointers.set(e.pointerId, e);
  origin = e; moved = pointers.size > 1 || e.button !== 0;
};
cv.onpointermove = e => {
  const old = pointers.get(e.pointerId);
  if (!old) {
    const n = hit(e);
    if (hovered !== n) { hovered = n; cv.style.cursor = n ? 'pointer' : 'grab'; request(); }
    return;
  }
  if (!moved && Math.hypot(e.clientX - origin.clientX, e.clientY - origin.clientY) < 4) return;
  moved = true; pointers.set(e.pointerId, e);
  const other = [...pointers.values()].find(p => p.pointerId !== e.pointerId);
  const dx = e.clientX - old.clientX, dy = e.clientY - old.clientY;
  if (other) {
    const dist = p => Math.max(1, Math.hypot(p.clientX - other.clientX, p.clientY - other.clientY));
    zoom(dist(e) / dist(old)); move(dx / 2, dy / 2, true);
  } else move(dx, dy, e.shiftKey || (e.buttons & 6));
};
cv.onpointerup = e => {
  if (pointers.delete(e.pointerId) && !moved) {
    const n = hit(e);
    if (n) { state.focus = n.p.id; focusSel.value = n.p.id; layout(); }
  }
};
cv.onlostpointercapture = cv.onpointercancel = e => pointers.delete(e.pointerId);
cv.onpointerleave = () => { hovered = null; request(); };
cv.onkeydown = e => {
  const delta = {ArrowLeft: [-15, 0], ArrowRight: [15, 0], ArrowUp: [0, -15], ArrowDown: [0, 15]}[e.key];
  if (delta) move(...delta, e.shiftKey);
  else if (e.key === 'Home') { state.cam[state.global ? 1 : 0] = cam(); request(); }
  else if (['+', '=', '-'].includes(e.key)) zoom(e.key === '-' ? 0.8 : 1.25);
  else return;
  e.preventDefault();
};

function setGlobal(v) {
  state.global = v;
  document.getElementById('mLocal').setAttribute('aria-pressed', String(!v));
  document.getElementById('mGlobal').setAttribute('aria-pressed', String(v));
  document.getElementById('scopeWrap').style.display = v ? 'flex' : 'none';
  layout();
}
document.getElementById('mLocal').onclick = () => setGlobal(false);
document.getElementById('mGlobal').onclick = () => setGlobal(true);
focusSel.onchange = () => { state.focus = focusSel.value; layout(); };
bookSel.onchange = () => { state.book = bookSel.value; layout(); };
document.getElementById('reset').onclick = () => { state.cam[state.global ? 1 : 0] = cam(); request(); };
addEventListener('resize', request);
new ResizeObserver(request).observe(cv);

setGlobal(false);
</script>
</body>
</html>
"""


def render_page(points: list[dict], deps: list[dict]) -> str:
    payload = {
        "focus": LOCAL_FOCUS,
        "points": [
            {"id": p["id"], "name": p["name"], "book": p.get("book", "")}
            for p in points
        ],
        "deps": [[d["from"], d["to"]] for d in deps],
    }
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return PAGE_TEMPLATE.replace("__DATA__", data)


def main() -> int:
    points, deps = load()
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        OUT / "dependency-graph-global.svg": render_global(points, deps),
        OUT / "dependency-graph-local.svg": render_local(points, deps),
        OUT / "index.html": render_page(points, deps),
    }
    for path, content in files.items():
        path.write_text(content, encoding="utf-8")
        print(f"written {path} ({len(content)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
