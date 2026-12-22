"""Generate docs/architecture.svg (the README diagram).

    uv run python docs/make_architecture_svg.py

Three rows read left to right; the arrows that carry the flow from one row to the next wrap around
like a line break. Edit the node and edge lists below, then re-run.
"""

from __future__ import annotations

from pathlib import Path

W, H = 1040, 690
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

# kind: box | diamond | db | end (box with emphasis) | stop (refusal / abstain)
# (id, kind, cx, cy, w, h, lines)
NODES = [
    # Row 1: index time
    ("docs", "box", 85, 100, 130, 44, ["data/docs/*.md"]),
    ("chunk", "box", 270, 100, 170, 64, ["chunk by heading", "tables to rows", "strip hidden HTML"]),
    ("scan", "diamond", 470, 100, 150, 84, ["instruction", "scanner"]),
    ("quar", "db", 675, 58, 170, 50, ["quarantined: whole", "document never retrieved"]),
    ("embed", "box", 675, 142, 170, 48, ["embed chunks", "bge-small, ONNX"]),
    ("db", "db", 905, 142, 170, 50, ["SQLite index", "chunks, vectors, hashes"]),
    # Row 2: query time, screen and retrieve
    ("chat", "box", 85, 318, 130, 48, ["widget", "POST /chat"]),
    ("input", "diamond", 255, 318, 130, 76, ["input check"]),
    ("refuse", "stop", 255, 425, 130, 40, ["fixed refusal"]),
    ("hybrid", "box", 445, 318, 170, 48, ["hybrid retrieval", "BM25 + dense, RRF"]),
    ("rescan", "box", 640, 318, 170, 48, ["re-scan chunks", "drop community pages"]),
    ("gate", "diamond", 845, 318, 210, 104, ["retrieval gate", "similarity, coverage,", "focus words (offline)"]),
    ("abst1", "stop", 965, 425, 130, 44, ["abstain +", "email handoff"]),
    # Row 3: query time, answer and check
    ("answer", "box", 105, 572, 170, 64, ["answer: extractive", "or Claude with", "chunk-id citations"]),
    ("ground", "diamond", 335, 572, 160, 84, ["grounding check", "citations, numbers"]),
    ("filter", "diamond", 565, 572, 160, 84, ["output filter", "canary, URLs, codes"]),
    ("out", "end", 800, 572, 170, 48, ["answer + citations", "+ confidence"]),
    ("abst2", "stop", 800, 655, 170, 40, ["abstain + email handoff"]),
]

ROWS = [(28, "Index time"), (238, "Query time: screen and retrieve"), (494, "Query time: answer and check")]

# (path, label, label_x, label_y, style) where style is main | branch | stop | wrap
EDGES = [
    ("M150 100 H185", None, 0, 0, "main"),
    ("M355 100 H395", None, 0, 0, "main"),
    ("M520 79 Q545 58 570 58 H590", "flagged", 548, 50, "stop"),
    ("M520 121 Q545 142 570 142 H590", "clean", 548, 158, "main"),
    ("M760 142 H820", None, 0, 0, "main"),
    # wrap: the index feeds retrieval in the next row
    ("M905 167 V188 Q905 200 893 200 H457 Q445 200 445 212 V294", "the index feeds retrieval", 675, 192, "wrap"),
    ("M150 318 H190", None, 0, 0, "main"),
    ("M255 356 V405", "injection", 296, 384, "stop"),
    ("M320 318 H360", "ok", 340, 310, "main"),
    ("M530 318 H555", None, 0, 0, "main"),
    ("M725 318 H738", None, 0, 0, "main"),
    ("M950 318 Q965 318 965 333 V403", "weak", 975, 340, "stop"),
    # wrap: a passing gate continues to answering in the next row
    ("M845 370 V454 Q845 466 833 466 H117 Q105 466 105 478 V540", "gate passed", 470, 458, "wrap"),
    ("M190 572 H255", None, 0, 0, "main"),
    ("M415 572 H485", "ok", 450, 564, "main"),
    ("M645 572 H715", "ok", 680, 564, "main"),
    ("M335 614 V653 Q335 665 347 665 H715", "fails", 375, 657, "stop"),
    ("M565 614 V633 Q565 645 577 645 H715", "blocked", 615, 637, "stop"),
]


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text_block(cx: float, cy: float, lines: list[str], cls: str = "t") -> str:
    lh = 15
    y0 = cy - (len(lines) - 1) * lh / 2
    spans = "".join(
        f'<tspan x="{cx}" y="{y0 + i * lh:.1f}">{esc(line)}</tspan>' for i, line in enumerate(lines)
    )
    return f'<text class="{cls}" text-anchor="middle" dominant-baseline="middle">{spans}</text>'


def node_svg(kind, cx, cy, w, h, lines) -> str:
    x, y = cx - w / 2, cy - h / 2
    if kind == "diamond":
        pts = f"{cx},{y} {cx + w / 2},{cy} {cx},{y + h} {x},{cy}"
        shape = f'<polygon class="n dia" points="{pts}"/>'
    elif kind == "db":
        ry = 7
        shape = (
            f'<path class="n" d="M{x} {y + ry} A{w / 2} {ry} 0 0 1 {x + w} {y + ry} V{y + h - ry} '
            f'A{w / 2} {ry} 0 0 1 {x} {y + h - ry} Z"/>'
            f'<path class="n-line" d="M{x} {y + ry} A{w / 2} {ry} 0 0 0 {x + w} {y + ry}"/>'
        )
        cy += ry / 2
    else:
        cls = {"box": "n", "end": "n end", "stop": "n stop"}[kind]
        shape = f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="3"/>'
    tcls = {"end": "t strong", "stop": "t stop-t"}.get(kind, "t")
    return shape + text_block(cx, cy, lines, tcls)


def build() -> str:
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-label="Architecture: index time, then query time (screen and retrieve, '
        f'answer and check)">',
        "<style>",
        f"text{{font-family:{FONT};font-size:12.5px;fill:var(--ink)}}",
        ":root{--bg:#ffffff;--ink:#1f2328;--muted:#59636e;--line:#8c959f;--node:#ffffff;"
        "--dia:#f6f8fa;--stop:#b42318;--stopbg:#fff5f4;--wrap:#0b57d0;--endbg:#eef4ff}",
        "@media (prefers-color-scheme: dark){:root{--bg:#0d1117;--ink:#e6edf3;--muted:#9198a1;"
        "--line:#6e7681;--node:#161b22;--dia:#1c2128;--stop:#ff7b72;--stopbg:#2a1614;"
        "--wrap:#79b8ff;--endbg:#12233f}}",
        ".bg{fill:var(--bg)}",
        ".n{fill:var(--node);stroke:var(--line);stroke-width:1.2}",
        ".n-line{fill:none;stroke:var(--line);stroke-width:1.2}",
        ".dia{fill:var(--dia)}",
        ".stop{fill:var(--stopbg);stroke:var(--stop)}",
        ".end{fill:var(--endbg);stroke:var(--ink);stroke-width:1.6}",
        ".strong{font-weight:600}",
        ".stop-t{fill:var(--stop)}",
        ".row{font-size:13px;font-weight:600;fill:var(--muted)}",
        ".rule{stroke:var(--line);stroke-width:1;stroke-dasharray:2 4;opacity:.6}",
        ".e{fill:none;stroke-width:1.4}",
        ".e-main{stroke:var(--ink)}",
        ".e-stop{stroke:var(--stop);stroke-dasharray:5 4}",
        ".e-wrap{stroke:var(--wrap);stroke-width:2.2}",
        ".lab{font-size:11.5px;fill:var(--muted)}",
        ".lab-wrap{font-size:12px;font-weight:600;fill:var(--wrap)}",
        ".lab-stop{font-size:11.5px;fill:var(--stop)}",
        ".lab-bg{fill:var(--bg)}",
        "</style>",
        "<defs>",
    ]
    for name, color in (("main", "var(--ink)"), ("stop", "var(--stop)"), ("wrap", "var(--wrap)")):
        out.append(
            f'<marker id="a-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" '
            f'style="fill:{color}"/></marker>'
        )
    out += ["</defs>", f'<rect class="bg" width="{W}" height="{H}"/>']

    for i, (y, title) in enumerate(ROWS):
        if i:
            out.append(f'<line class="rule" x1="20" x2="{W - 20}" y1="{y - 14}" y2="{y - 14}"/>')
        out.append(f'<text class="row" x="{W - 20}" y="{y}" text-anchor="end">{esc(title)}</text>')

    for d, label, lx, ly, style in EDGES:
        marker = "stop" if style == "stop" else style if style == "wrap" else "main"
        out.append(f'<path class="e e-{style}" d="{d}" marker-end="url(#a-{marker})"/>')
    for _, kind, cx, cy, w, h, lines in NODES:
        out.append(node_svg(kind, cx, cy, w, h, lines))
    for d, label, lx, ly, style in EDGES:
        if not label:
            continue
        cls = {"wrap": "lab-wrap", "stop": "lab-stop"}.get(style, "lab")
        tw = len(label) * (7 if style == "wrap" else 6.2) + 8
        out.append(f'<rect class="lab-bg" x="{lx - tw / 2}" y="{ly - 9}" width="{tw}" height="16"/>')
        out.append(f'<text class="{cls}" x="{lx}" y="{ly}" text-anchor="middle" dominant-baseline="middle">{esc(label)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    path = Path(__file__).with_name("architecture.svg")
    path.write_text(build())
    print(f"wrote {path}")
