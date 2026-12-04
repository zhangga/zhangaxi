#!/usr/bin/env python3
"""
「一眼喵」IP generator: builds the master avatar SVG plus the 8-expression sticker set
from shared vector parts, so every expression stays pixel-consistent.

Outputs:
  assets/brand/icon-g-yiyan-cat.svg            master avatar (cream-yellow bg, wink)
  assets/brand/mascot/yiyan-cat-<key>.svg      transparent stickers (8 expressions)
  assets/brand/mascot/yiyan-cat-<key>.png      512x512 transparent PNG stickers
  assets/brand/mascot/yiyan-cat-sheet.png      expression sheet preview

Usage:
  python3 scripts/render_mascot.py
  python3 scripts/render_brand_assets.py --select g   # activate as icon.svg + avatar.png
"""

import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from render_brand_assets import find_chrome  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BRAND_DIR = ROOT / "assets" / "brand"
MASCOT_DIR = BRAND_DIR / "mascot"

# ---- 一眼喵 palette (keep in sync with config/brand.yaml) ----
COCOA = "#3B2F2A"
CREAM = "#FFFBF2"
SHADE = "#F6E7CB"
BLUSH = "#FFB3A7"
NOSE = "#FF9A9A"
INNER_EAR = "#FFC9BF"
GOLD = "#F5A524"
GOLD_HI = "#FFD25A"
BG_TOP = "#FFEBB0"
BG_BOTTOM = "#FFD873"
RED = "#F2594B"
SKY = "#8EC9FF"

OUTLINE_W = 7

HEAD = (
    "M50 152C48 124 56 104 68 92L66 62Q65 48 78 53L104 70"
    "C118 66 138 66 152 70L178 53Q191 48 190 62L188 92"
    "C200 104 208 124 206 152C204 196 172 216 128 216C84 216 52 196 50 152Z"
)


def sparkle(cx: float, cy: float, r: float, fill: str = GOLD) -> str:
    k = r * 0.22
    return (
        f'<path d="M{cx} {cy - r}C{cx + k} {cy - k} {cx + k} {cy - k} {cx + r} {cy}'
        f'C{cx + k} {cy + k} {cx + k} {cy + k} {cx} {cy + r}'
        f'C{cx - k} {cy + k} {cx - k} {cy + k} {cx - r} {cy}'
        f'C{cx - k} {cy - k} {cx - k} {cy - k} {cx} {cy - r}Z" fill="{fill}"/>'
    )


def heart(cx: float, cy: float, s: float, fill: str) -> str:
    # s = half-width
    return (
        f'<path d="M{cx} {cy + s * 0.95}'
        f'C{cx - s * 1.5} {cy - s * 0.05} {cx - s * 0.9} {cy - s * 1.25} {cx} {cy - s * 0.45}'
        f'C{cx + s * 0.9} {cy - s * 1.25} {cx + s * 1.5} {cy - s * 0.05} {cx} {cy + s * 0.95}Z" fill="{fill}"/>'
    )


# ---------- eye parts ----------
def eye_open(cx: float, cy: float, look=(0, 0)) -> str:
    dx, dy = look
    return (
        f'<ellipse cx="{cx}" cy="{cy}" rx="14" ry="16" fill="{COCOA}"/>'
        f'<ellipse cx="{cx}" cy="{cy + 7}" rx="8.5" ry="5.5" fill="#6B4A3A"/>'
        f'<circle cx="{cx + 5 + dx}" cy="{cy - 6 + dy}" r="5.6" fill="#FFFFFF"/>'
        f'<circle cx="{cx - 5 + dx}" cy="{cy + 7 + dy}" r="2.6" fill="#FFFFFF"/>'
    )


def eye_wink(cx: float, cy: float) -> str:
    return f'<path d="M{cx - 14} {cy + 2}Q{cx} {cy - 12} {cx + 14} {cy + 2}" stroke="{COCOA}" stroke-width="7" stroke-linecap="round"/>'


def eye_happy(cx: float, cy: float) -> str:
    return eye_wink(cx, cy)


def eye_flat(cx: float, cy: float) -> str:
    return f'<path d="M{cx - 13} {cy + 2}H{cx + 13}" stroke="{COCOA}" stroke-width="7" stroke-linecap="round"/>'


def eye_shock(cx: float, cy: float) -> str:
    return (
        f'<circle cx="{cx}" cy="{cy}" r="15" fill="#FFFFFF" stroke="{COCOA}" stroke-width="5"/>'
        f'<circle cx="{cx}" cy="{cy + 1}" r="6" fill="{COCOA}"/>'
    )


def eye_heart(cx: float, cy: float) -> str:
    return heart(cx, cy + 1, 13, "#FF6F7D")


def brows_serious() -> str:
    return (
        f'<path d="M84 124L110 130" stroke="{COCOA}" stroke-width="6" stroke-linecap="round"/>'
        f'<path d="M172 124L146 130" stroke="{COCOA}" stroke-width="6" stroke-linecap="round"/>'
    )


# ---------- mouth parts ----------
NOSE_SVG = f'<path d="M122.5 160H133.5L128 166Z" fill="{NOSE}" stroke="{NOSE}" stroke-width="4" stroke-linejoin="round"/>'
MOUTH_W = f'<path d="M114 170Q121 179 128 170Q135 179 142 170" stroke="{COCOA}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>'
MOUTH_OPEN = (
    '<clipPath id="m-open"><path d="M113 170H143C143 186 136 194 128 194C120 194 113 186 113 170Z"/></clipPath>'
    f'<path d="M113 170H143C143 186 136 194 128 194C120 194 113 186 113 170Z" fill="{COCOA}" stroke="{COCOA}" stroke-width="3" stroke-linejoin="round"/>'
    '<circle cx="128" cy="197" r="11" fill="#FF8A8A" clip-path="url(#m-open)"/>'
)
MOUTH_O = f'<ellipse cx="128" cy="181" rx="7" ry="9" fill="{COCOA}"/>'
MOUTH_FLAT = f'<path d="M119 177H137" stroke="{COCOA}" stroke-width="4.5" stroke-linecap="round"/>'
MOUTH_FROWN = f'<path d="M117 181Q128 171 139 181" stroke="{COCOA}" stroke-width="4.5" stroke-linecap="round"/>'
MOUTH_HMM = f'<path d="M118 177Q123 172 128 177Q133 182 138 177" stroke="{COCOA}" stroke-width="4.5" stroke-linecap="round"/>'

BLUSH_SVG = (
    f'<ellipse cx="76" cy="171" rx="13" ry="8" fill="{BLUSH}" fill-opacity="0.9"/>'
    f'<ellipse cx="180" cy="171" rx="13" ry="8" fill="{BLUSH}" fill-opacity="0.9"/>'
)


def head_base() -> str:
    return (
        f'<clipPath id="head-clip"><path d="{HEAD}"/></clipPath>'
        f'<path d="{HEAD}" fill="{CREAM}"/>'
        f'<ellipse cx="128" cy="236" rx="96" ry="46" fill="{SHADE}" clip-path="url(#head-clip)"/>'
        f'<path d="M75 84L74 67Q74 61 79 64L95 75Z" fill="{INNER_EAR}" stroke="{INNER_EAR}" stroke-width="6" stroke-linejoin="round"/>'
        f'<path d="M181 84L182 67Q182 61 177 64L161 75Z" fill="{INNER_EAR}" stroke="{INNER_EAR}" stroke-width="6" stroke-linejoin="round"/>'
        f'<path d="{HEAD}" stroke="{COCOA}" stroke-width="{OUTLINE_W}" stroke-linejoin="round"/>'
    )


def paw(cx: float, cy: float) -> str:
    return (
        f'<ellipse cx="{cx}" cy="{cy}" rx="24" ry="22" fill="{CREAM}" stroke="{COCOA}" stroke-width="6"/>'
        f'<ellipse cx="{cx}" cy="{cy + 5}" rx="9" ry="7.5" fill="{INNER_EAR}"/>'
        f'<circle cx="{cx - 11}" cy="{cy - 7}" r="4.2" fill="{INNER_EAR}"/>'
        f'<circle cx="{cx}" cy="{cy - 11}" r="4.2" fill="{INNER_EAR}"/>'
        f'<circle cx="{cx + 11}" cy="{cy - 7}" r="4.2" fill="{INNER_EAR}"/>'
    )


def warning_sign(cx: float, cy: float) -> str:
    return (
        f'<path d="M{cx} {cy - 22}L{cx + 24} {cy + 18}H{cx - 24}Z" fill="{RED}" stroke="{RED}" stroke-width="8" stroke-linejoin="round"/>'
        f'<path d="M{cx} {cy - 8}V{cy + 5}" stroke="#FFFFFF" stroke-width="6" stroke-linecap="round"/>'
        f'<circle cx="{cx}" cy="{cy + 14}" r="3.6" fill="#FFFFFF"/>'
    )


def sweat(cx: float, cy: float) -> str:
    return f'<path d="M{cx} {cy - 14}C{cx + 9} {cy - 2} {cx + 10} {cy + 4} {cx + 10} {cy + 7}C{cx + 10} {cy + 13} {cx + 5} {cy + 17} {cx} {cy + 17}C{cx - 5} {cy + 17} {cx - 10} {cy + 13} {cx - 10} {cy + 7}C{cx - 10} {cy + 4} {cx - 9} {cy - 2} {cx} {cy - 14}Z" fill="{SKY}" stroke="{COCOA}" stroke-width="3.5" stroke-linejoin="round"/>'


def thought_bubbles() -> str:
    return (
        f'<circle cx="198" cy="106" r="5" fill="#FFFFFF" stroke="{COCOA}" stroke-width="3.5"/>'
        f'<circle cx="212" cy="86" r="8" fill="#FFFFFF" stroke="{COCOA}" stroke-width="3.5"/>'
        f'<circle cx="226" cy="52" r="20" fill="#FFFFFF" stroke="{COCOA}" stroke-width="4"/>'
        f'<path d="M219 46C219 39 233 38 233 46C233 51 226 51 226 57" stroke="{COCOA}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        f'<circle cx="226" cy="65" r="3" fill="{COCOA}"/>'
    )


def shock_marks() -> str:
    return (
        f'<path d="M206 46L196 72" stroke="{COCOA}" stroke-width="6" stroke-linecap="round"/>'
        f'<path d="M226 62L208 82" stroke="{COCOA}" stroke-width="6" stroke-linecap="round"/>'
        f'<path d="M36 68L48 90" stroke="{COCOA}" stroke-width="6" stroke-linecap="round"/>'
    )


LX, RX, EY = 98, 158, 146

EXPRESSIONS = [
    {"key": "wink", "label": "眨眼（标准）", "eyes": eye_open(LX, EY) + eye_wink(RX, EY), "mouth": MOUTH_W,
     "extra": sparkle(214, 96, 14) + sparkle(234, 124, 7, GOLD_HI)},
    {"key": "happy", "label": "开心", "eyes": eye_happy(LX, EY) + eye_happy(RX, EY), "mouth": MOUTH_OPEN,
     "extra": sparkle(40, 60, 11, GOLD_HI) + sparkle(220, 64, 13)},
    {"key": "shock", "label": "震惊", "eyes": eye_shock(LX, EY) + eye_shock(RX, EY), "mouth": MOUTH_O,
     "extra": shock_marks(), "no_blush": True},
    {"key": "speechless", "label": "无语", "eyes": eye_flat(LX, EY + 2) + eye_flat(RX, EY + 2), "mouth": MOUTH_FLAT,
     "extra": sweat(184, 112), "no_blush": True},
    {"key": "like", "label": "点赞 · 拍拍", "eyes": eye_open(LX, EY) + eye_wink(RX, EY), "mouth": MOUTH_OPEN,
     "extra": paw(200, 196) + sparkle(226, 150, 9)},
    {"key": "warning", "label": "避坑警告", "eyes": brows_serious() + eye_open(LX, EY + 2) + eye_open(RX, EY + 2), "mouth": MOUTH_FROWN,
     "extra": warning_sign(214, 58), "no_blush": True},
    {"key": "thinking", "label": "思考", "eyes": eye_open(LX, EY, look=(-3, -3)) + eye_open(RX, EY, look=(-3, -3)), "mouth": MOUTH_HMM,
     "extra": thought_bubbles()},
    {"key": "love", "label": "比心", "eyes": eye_heart(LX, EY) + eye_heart(RX, EY), "mouth": MOUTH_OPEN,
     "extra": heart(40, 70, 10, "#FF8A96") + heart(220, 60, 13, "#FF6F7D") + heart(232, 104, 7, "#FFA3AD")},
]


def face_svg(expr: dict, with_bg: bool) -> str:
    bg = ""
    if with_bg:
        bg = (
            '<defs><linearGradient id="yy-bg" x1="20" y1="16" x2="236" y2="240" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0%" stop-color="{BG_TOP}"/><stop offset="100%" stop-color="{BG_BOTTOM}"/></linearGradient></defs>'
            '<rect width="256" height="256" rx="56" fill="url(#yy-bg)"/>'
        )
    blush = "" if expr.get("no_blush") else BLUSH_SVG
    body = head_base() + blush + expr["eyes"] + NOSE_SVG + expr["mouth"] + expr.get("extra", "")
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" fill="none">{bg}{body}</svg>\n'


def shot(chrome: str, html_doc: str, out_png: pathlib.Path, w: int, h: int, dpr: int, transparent: bool) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        hp = pathlib.Path(tmp) / "view.html"
        hp.write_text(html_doc, encoding="utf-8")
        cmd = [chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
               f"--window-size={w},{h}", f"--force-device-scale-factor={dpr}", "--virtual-time-budget=1500",
               f"--screenshot={out_png.resolve()}"]
        if transparent:
            cmd.append("--default-background-color=00000000")
        cmd.append(hp.resolve().as_uri())
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not out_png.exists():
            raise RuntimeError(f"Chrome screenshot failed: {res.stderr.strip()}")


def main() -> int:
    MASCOT_DIR.mkdir(parents=True, exist_ok=True)
    chrome = find_chrome()

    master = face_svg(EXPRESSIONS[0], with_bg=True)
    (BRAND_DIR / "icon-g-yiyan-cat.svg").write_text(master, encoding="utf-8")
    print("OK master:", BRAND_DIR / "icon-g-yiyan-cat.svg")

    tiles = []
    for expr in EXPRESSIONS:
        svg = face_svg(expr, with_bg=False)
        sp = MASCOT_DIR / f"yiyan-cat-{expr['key']}.svg"
        sp.write_text(svg, encoding="utf-8")
        page = ('<!DOCTYPE html><html><head><style>*{margin:0;padding:0}html,body{width:256px;height:256px;'
                'background:transparent;overflow:hidden}svg{width:256px;height:256px;display:block}</style></head>'
                f'<body>{svg}</body></html>')
        shot(chrome, page, MASCOT_DIR / f"yiyan-cat-{expr['key']}.png", 256, 256, 2, transparent=True)
        tiles.append(f'<div class="tile"><div class="pic">{svg}</div><div class="lb">{expr["label"]}</div></div>')
        print("OK sticker:", sp.name)

    sheet = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><style>
    *{{margin:0;padding:0;box-sizing:border-box}}
    html,body{{width:1200px;height:760px;background:#FFFBF2;font-family:"PingFang SC",-apple-system,sans-serif;color:{COCOA};-webkit-font-smoothing:antialiased}}
    .wrap{{padding:28px 34px;display:flex;flex-direction:column;gap:18px;height:100%}}
    .hd{{display:flex;align-items:center;gap:18px;border-bottom:2px dashed #EFDDB8;padding-bottom:16px}}
    .av{{width:96px;height:96px;border-radius:50%;overflow:hidden;box-shadow:0 6px 18px rgba(59,47,42,.15)}}
    .av svg{{width:100%;height:100%;display:block}}
    h1{{font-size:30px;font-weight:900}} .sub{{font-size:14px;color:#7A6A5F;margin-top:6px;font-weight:600}}
    .sw{{margin-left:auto;display:flex;gap:8px}} .sw span{{width:34px;height:34px;border-radius:10px;border:1px solid rgba(0,0,0,.06)}}
    .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;flex:1}}
    .tile{{background:#FFF1C7;border-radius:22px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px}}
    .pic{{width:200px;height:200px}} .pic svg{{width:100%;height:100%;display:block}}
    .lb{{font-size:17px;font-weight:800}}
    </style></head><body><div class="wrap">
    <div class="hd"><div class="av">{master.replace('rx="56"', 'rx="0"', 1)}</div>
      <div><h1>一眼喵 · 表情包 v1</h1><div class="sub">清醒、情绪稳定、替普通人「看一眼」｜奶油黄 · 奶白 · 可可棕 · 焦糖</div></div>
      <div class="sw"><span style="background:#FFE29A"></span><span style="background:#FFFBF2"></span><span style="background:#3B2F2A"></span><span style="background:#A85A0D"></span><span style="background:#FFB3A7"></span></div>
    </div>
    <div class="grid">{''.join(tiles)}</div></div></body></html>"""
    shot(chrome, sheet, MASCOT_DIR / "yiyan-cat-sheet.png", 1200, 760, 2, transparent=False)
    print("OK sheet:", MASCOT_DIR / "yiyan-cat-sheet.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
