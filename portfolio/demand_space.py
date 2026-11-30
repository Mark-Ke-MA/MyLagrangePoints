#!/usr/bin/env python3
"""Draw the schematic "space of needs" figure used in D1 and the portfolio deck.

All points are synthetic: the figure illustrates the splitting rule, it does
not plot measured data. Output: assets/diagrams/demand-space.svg

    python3 portfolio/demand_space.py
"""

from __future__ import annotations

import math
import random
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "assets/diagrams/demand-space.svg"
INK, MUTED, PAPER = "#1a2033", "#6b7187", "#f6f3ec"
COLORS = {"S": "#3f7d4e", "P": "#c8507f", "R": "#c7951c", "C": "#a8323e", "L": "#3a72b8"}

rng = random.Random(20261130)


def cloud(cx: float, cy: float, sx: float, sy: float, n: int, color: str, r: float = 4.2, alpha: float = 0.78) -> str:
    dots = []
    for _ in range(n):
        x, y = rng.gauss(cx, sx), rng.gauss(cy, sy)
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{color}" fill-opacity="{alpha}"/>')
    return "\n".join(dots)


def scatter(points: list[tuple[float, float]], color: str, r: float = 4.2) -> str:
    return "\n".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{color}" fill-opacity=".7"/>' for x, y in points)


def ring(cx: float, cy: float, rx: float, ry: float, color: str, dash: str = "", width: float = 2.2) -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="none" stroke="{color}" stroke-width="{width}"{d}/>'


def badge(x: float, y: float, letter: str, name: str, note: str) -> str:
    c = COLORS[letter]
    return (
        f'<g><rect x="{x}" y="{y}" width="34" height="34" rx="8" fill="{c}"/>'
        f'<text x="{x + 17}" y="{y + 24}" text-anchor="middle" class="badge">{letter}</text>'
        f'<text x="{x + 44}" y="{y + 15}" class="name">{name}</text>'
        f'<text x="{x + 44}" y="{y + 33}" class="note">{note}</text></g>'
    )


def cross(x: float, y: float) -> str:
    s = 9
    return (f'<path d="M{x - s} {y - s}L{x + s} {y + s}M{x - s} {y + s}L{x + s} {y - s}" '
            f'stroke="{MUTED}" stroke-width="2.6" stroke-linecap="round"/>')


# ------------------------------------------------------------------ geometry
# Base frame: (centre x, centre y, sigma x, sigma y, n points, ring rx, ring ry)
CLUSTERS = {
    "S": (512, 486, 44, 38, 170, 128, 108),
    "C": (700, 312, 36, 32, 145, 100, 82),
    "R": (822, 312, 36, 32, 150, 100, 82),
    "P": (761, 502, 62, 48, 175, 158, 116),
    "L": (808, 672, 62, 34, 55, 138, 78),
}
FORMER_P = (783, 585, 212, 208)   # dashed: Pathway's coverage before Life split off
DOT_R, PAD, PLOT_H, GAS_DENSITY = 4.2, 0.05, 690, 0.00032


def best_angle(aspect: float = 1.58) -> float:
    """Rotation (deg) that lets the group fill a box of the given aspect best; C stays left of R."""
    items = [(c[0], c[1], max(c[5], c[6])) for c in CLUSTERS.values()] + [(FORMER_P[0], FORMER_P[1], max(FORMER_P[2:]))]
    cx = sum(i[0] for i in items) / len(items); cy = sum(i[1] for i in items) / len(items)
    best = None
    for deg in range(0, 360, 2):
        t = math.radians(deg)
        rot = lambda x, y: ((x - cx) * math.cos(t) - (y - cy) * math.sin(t), (x - cx) * math.sin(t) + (y - cy) * math.cos(t))
        if rot(*CLUSTERS["C"][:2])[0] >= rot(*CLUSTERS["R"][:2])[0]:
            continue
        xs = [rot(x, y)[0] + d * r for x, y, r in items for d in (-1, 1)]
        ys = [rot(x, y)[1] + d * r for x, y, r in items for d in (-1, 1)]
        k = min(aspect / (max(xs) - min(xs)), 1 / (max(ys) - min(ys)))
        if best is None or k > best[0]:
            best = (k, deg)
    return best[1]


def main() -> None:
    deg = best_angle()
    t = math.radians(deg)
    pivot = (sum(c[0] for c in CLUSTERS.values()) / 5, sum(c[1] for c in CLUSTERS.values()) / 5)
    rot = lambda x, y: (pivot[0] + (x - pivot[0]) * math.cos(t) - (y - pivot[1]) * math.sin(t),
                        pivot[1] + (x - pivot[0]) * math.sin(t) + (y - pivot[1]) * math.cos(t))

    # Sample every coloured point in the base frame, then rotate.
    dots, ellipses = [], []
    for k, (x, y, sx, sy, n, rx, ry) in CLUSTERS.items():
        alpha = .7 if k in "PL" else .78
        dots += [(*rot(rng.gauss(x, sx), rng.gauss(y, sy)), COLORS[k], alpha) for _ in range(n)]
        ellipses.append((*rot(x, y), rx, ry, COLORS[k], ""))
    ellipses.insert(0, (*rot(*FORMER_P[:2]), FORMER_P[2], FORMER_P[3], COLORS["P"], "9 8"))

    # Minimal bounding box of all coloured elements, padded.
    def ext(rx, ry):
        return math.hypot(rx * math.cos(t), ry * math.sin(t)), math.hypot(rx * math.sin(t), ry * math.cos(t))
    xs = [d[0] for d in dots]; ys = [d[1] for d in dots]
    for ex, ey, rx, ry, *_ in ellipses:
        hx, hy = ext(rx, ry); xs += [ex - hx, ex + hx]; ys += [ey - hy, ey + hy]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    px, py = (x1 - x0) * PAD, (y1 - y0) * PAD
    x0, x1, y0, y1 = x0 - px, x1 + px, y0 - py, y1 + py

    def inside_solid(x, y):
        for ex, ey, rx, ry, _, dash in ellipses:
            if dash:
                continue
            dx, dy = x - ex, y - ey
            u = dx * math.cos(t) + dy * math.sin(t); v = -dx * math.sin(t) + dy * math.cos(t)
            if (u / rx) ** 2 + (v / ry) ** 2 <= 1:
                return True
        return False

    # Unclaimed needs: uniform, low density, outside every solid ring.
    n_gas = int((x1 - x0) * (y1 - y0) * GAS_DENSITY)
    gas = []
    while len(gas) < n_gas:
        x, y = rng.uniform(x0, x1), rng.uniform(y0, y1)
        if not inside_solid(x, y):
            gas.append((x, y))

    # Retired samples: the two open spots farthest from every coloured ring.
    def clearance(x, y):
        return min(math.hypot(x - ex, y - ey) - max(rx, ry) for ex, ey, rx, ry, *_ in ellipses)
    cands = [(x0 + (x1 - x0) * i / 40, y0 + (y1 - y0) * j / 30) for i in range(2, 39) for j in range(2, 29)]
    cands.sort(key=lambda c: -clearance(*c))
    crosses = [cands[0]]
    for c in cands[1:]:
        if math.hypot(c[0] - crosses[0][0], c[1] - crosses[0][1]) > 0.4 * (x1 - x0):
            crosses.append(c); break

    # Map the box to the plot; the figure's proportions follow the box.
    scale = PLOT_H / (y1 - y0)
    plot_w = (x1 - x0) * scale
    left, top = 90, 140
    legend_x = left + plot_w + 70
    W, H = int(legend_x + 300), top + PLOT_H + 70
    r = DOT_R
    body = [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#a3a7b5" fill-opacity=".55"/>' for x, y in gas]
    for ex, ey, rx, ry, col, dash in ellipses:
        extra = f' stroke-dasharray="{dash}" stroke-opacity=".75"' if dash else ""
        body.append(f'<ellipse cx="{ex:.1f}" cy="{ey:.1f}" rx="{rx}" ry="{ry}" transform="rotate({deg} {ex:.1f} {ey:.1f})" '
                    f'fill="none" stroke="{col}" stroke-width="2.2" vector-effect="non-scaling-stroke"{extra}/>')
    body += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{c}" fill-opacity="{a}"/>' for x, y, c, a in dots]
    q = 9 / scale
    for x, y in crosses:
        body.append(f'<path d="M{x - q:.1f} {y - q:.1f}L{x + q:.1f} {y + q:.1f}M{x - q:.1f} {y + q:.1f}L{x + q:.1f} {y - q:.1f}" '
                    f'stroke="{MUTED}" stroke-width="2.6" stroke-linecap="round" vector-effect="non-scaling-stroke"/>')
    plot = f'<g transform="translate({left} {top}) scale({scale:.4f}) translate({-x0:.1f} {-y0:.1f})">' + "\n".join(body) + "</g>"

    lx = legend_x
    ann = [badge(lx, 150, "S", "System", "系统维护"), badge(lx, 215, "C", "Coding", "科研代码"),
           badge(lx, 280, "R", "Research", "科研写作"), badge(lx, 345, "P", "Pathway", "求职与职业规划"),
           badge(lx, 410, "L", "Life", "生活事务")]
    gr = r * scale
    legend = (f'<circle cx="{lx + 10}" cy="520" r="{gr:.1f}" fill="#a3a7b5" fill-opacity=".7"/>'
              f'<text x="{lx + 24}" y="525" class="note">无人认领的需求</text>'
              f'<path d="M{lx + 3} 553l14 14m0-14l-14 14" stroke="{MUTED}" stroke-width="2.4" stroke-linecap="round"/>'
              f'<text x="{lx + 24}" y="565" class="note">撤掉的采样点</text>'
              f'<path d="M{lx - 2} 601h24" stroke="{COLORS["P"]}" stroke-opacity=".75" stroke-width="2" stroke-dasharray="6 5"/>'
              f'<text x="{lx + 32}" y="606" class="note">分裂前 Pathway 的覆盖范围</text>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t d">
<title id="t">需求空间中的星团（示意）</title>
<desc id="d">合成示意图：把生活中的需求画成空间里的点，从中可以看出若干星团；每个星团配一位 agent。灰点是无人认领的需求。</desc>
<defs><style>text{{font-family:-apple-system,"PingFang SC","Helvetica Neue",Arial,sans-serif;fill:{INK}}}
.badge{{fill:#fff;font-weight:700;font-size:19px}}.name{{font-size:17px;font-weight:600}}.note{{font-size:14px;fill:{MUTED}}}
.title{{font-size:28px;font-weight:600}}</style></defs>
<rect width="{W}" height="{H}" fill="{PAPER}"/>
<text x="70" y="78" class="title">需求空间（示意）</text>
<text x="70" y="106" class="note">每个点代表一类需求。合成数据，仅作示意。</text>
<path d="M{left} {top + PLOT_H}H{left + plot_w:.0f}M{left} {top + PLOT_H}V{top}" stroke="#cfc8b8" stroke-width="1.5"/>
{plot}
{chr(10).join(ann)}
{legend}
<text x="{W - 40}" y="{H - 12}" text-anchor="end" style="font-size:12px;fill:#6b7187;opacity:.58">© 2026 Ke (Mark) Ma · MyLagrangePoints</text>
</svg>
'''
    OUT.write_text(svg, encoding="utf-8")
    print(OUT, f"{W}x{H}", f"rotate {deg}°", f"{len(gas)} gas points")


if __name__ == "__main__":
    main()
