#!/usr/bin/env python3
"""
Local HTML-to-PNG Knowledge Card & Infographic Renderer (Zero External Dependencies)
Uses macOS Google Chrome headless (--headless=new --screenshot) at 2x Retina DPI.

Usage:
  # 1. Batch render a JSON card deck (e.g. XHS 3:4 cards or multi-card infographics):
  python3 scripts/render_cards.py deck.json --out-dir ./xhs-cards --save-html ./cards_html

  # 2. Render any standalone custom HTML/SVG infographic file:
  python3 scripts/render_cards.py --html diagram.html --out diagram.png --size infographic

Supported --size presets (rendered at 2x DPR for razor-sharp Retina output):
  xhs          -> 1080x1440 (3:4 Xiaohongshu / Douyin cards)
  wechat-cover -> 1410x600  (2.35:1 WeChat Official Account cover)
  infographic  -> 1600x900  (16:9 WeChat / Zhihu / Bilibili infographic)
  tall         -> 1080x1920 (9:16 Vertical / Douyin / Shipinhao frame)
"""

import argparse
import html
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

CHROME_CANDIDATES = [
    os.environ.get("CHROME_BIN", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]

# Logical viewport sizes (multiplied by DPR=2 for output PNG resolution)
SIZES = {
    "xhs": (540, 720),
    "wechat-cover": (705, 300),
    "infographic": (800, 450),
    "tall": (540, 960),
}

ROOT = pathlib.Path(__file__).resolve().parent.parent

THEMES = {
    "life_ai": {
        # 一眼喵 IP 色：奶油黄 + 奶白 + 可可棕 + 焦糖（与 config/brand.yaml 同步）
        "bg": "#FFFBF2",
        "frame": "#F0B030",
        "frame_ink": "#A85A0D",  # 品牌名/页码文字色（奶油黄框对比度不足，文字用焦糖）
        "ink": "#3B2F2A",
        "muted": "#7A6A5F",
        "accent": "#A85A0D",
        "accent_soft": "#FFF1C7",
        "accent_border": "#F5C860",
        "green": "#218358",
        "green_soft": "#E6F4EC",
        "red": "#C43C35",
        "red_soft": "#FBECEB",
        "amber": "#D97706",
        "amber_soft": "#FFF4DC",
        "amber_ink": "#9A4E04",
        "stat_bg": "#3B2F2A",
        "badge_default": "清醒解焦虑",
    },
    "aip": {
        "bg": "#F7F4EE",
        "frame": "#1F242B",
        "ink": "#1F242B",
        "muted": "#525B67",
        "accent": "#2F5BEA",
        "accent_soft": "#E8EEFF",
        "accent_border": "#6F8FF2",
        "green": "#2E9B78",
        "green_soft": "#E6F4EE",
        "red": "#D64545",
        "red_soft": "#FBECE9",
        "amber": "#D97706",
        "amber_soft": "#FEF3DC",
        "badge_default": "AI提效实战",
    },
    "sci_viz": {
        "bg": "#F4F6F9",
        "frame": "#162030",
        "ink": "#162030",
        "muted": "#4B596B",
        "accent": "#0F4C81",
        "accent_soft": "#E3EFFA",
        "accent_border": "#5A8BB8",
        "green": "#1E8765",
        "green_soft": "#E4F4EE",
        "red": "#C83E3E",
        "red_soft": "#FAE9E9",
        "amber": "#C87A19",
        "amber_soft": "#FDF2E2",
        "badge_default": "一图看懂",
    },
    "kids_sci": {
        "bg": "#FDF8F0",
        "frame": "#2B2520",
        "ink": "#2B2520",
        "muted": "#62584E",
        "accent": "#E86F51",
        "accent_soft": "#FCEEE8",
        "accent_border": "#EF9A83",
        "green": "#2E9B78",
        "green_soft": "#E6F4EE",
        "red": "#D64545",
        "red_soft": "#FBECE9",
        "amber": "#D98A1A",
        "amber_soft": "#FEF4DF",
        "badge_default": "睡前科学绘本",
    },
}

ICONS = {
    "mic": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="11" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><line x1="12" y1="17" x2="12" y2="22"/><line x1="8" y1="22" x2="16" y2="22"/></svg>',
    "doc": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>',
    "filter": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>',
    "shield": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>',
    "calendar": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/><path d="m9 16 2 2 4-4"/></svg>',
    "check": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><path d="m8.5 11 2 2 3.5-4"/></svg>',
    "bolt": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
    "chart": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>',
    "alert": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    "sparkle": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/></svg>',
}

ARROW_DOWN_SVG = """
<div class="flow-arrow">
  <svg width="28" height="26" viewBox="0 0 28 26" fill="none">
    <path d="M14 2V20M14 20L7 13.5M14 20L21 13.5" stroke="{color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>
</div>
"""


def load_brand_meta() -> dict:
    """Zero-dependency loader for config/brand.yaml + active icon SVG URI."""
    meta = {
        "name": "一眼AI生活",
        "card_signature": "一眼AI生活 · 实测不割韭菜",
        "icon_uri": "",
    }
    cfg = ROOT / "config" / "brand.yaml"
    icon_rel = "assets/brand/icon.svg"
    if cfg.exists():
        text = cfg.read_text(encoding="utf-8")
        for key, field in (("name", "name"), ("card_signature", "card_signature"), ("icon_svg", "icon_svg")):
            m = re.search(rf'^\s*{key}:\s*"([^"]+)"', text, re.M)
            if m:
                if field == "icon_svg":
                    icon_rel = m.group(1).strip()
                else:
                    meta[field] = m.group(1).strip()
    icon_path = (ROOT / icon_rel).resolve()
    if icon_path.exists():
        meta["icon_uri"] = icon_path.as_uri()
    return meta


def mascot_uri(key: str) -> str:
    """Return file URI of a 一眼喵 sticker (assets/brand/mascot/yiyan-cat-<key>.svg), or '' if unavailable."""
    if not key or key == "none":
        return ""
    p = (ROOT / "assets" / "brand" / "mascot" / f"yiyan-cat-{key}.svg").resolve()
    return p.as_uri() if p.exists() else ""


# Layouts that get a 一眼喵 sticker by default (override per card with "mascot": "<key>" or "none").
# Keys: wink / happy / shock / speechless / like / warning / thinking / love
MASCOT_DEFAULTS = {"cover_a": "wink", "ending": "like"}


def card_mascot_key(card: dict) -> str:
    return card.get("mascot", MASCOT_DEFAULTS.get(card.get("layout", ""), ""))


def find_chrome() -> str:
    for path in CHROME_CANDIDATES:
        if path and os.path.isfile(path):
            return path
    raise FileNotFoundError("Google Chrome / Chromium not found. Set CHROME_BIN env var.")


def esc(text: str) -> str:
    return html.escape(str(text or "")).replace("\n", "<br>")


def esc_rich(text: str, accent_soft: str = "#E8EEFF", accent: str = "#2F5BEA") -> str:
    s = esc(text)
    s = re.sub(
        r"==(.+?)==",
        lambda m: f'<span style="color:{accent};background:{accent_soft};padding:0 5px;border-radius:6px;">{m.group(1)}</span>',
        s,
    )
    return s


def render_body(card: dict, theme: dict) -> str:
    layout = card.get("layout", "list")

    if layout == "steps":
        blocks = []
        items = card.get("items", [])
        tone_map = {
            "accent": (theme["accent_soft"], theme["accent"], theme["accent"]),
            "neutral": ("#FFFFFF", "#94A3B8", theme["accent"]),
            "green": (theme["green_soft"], theme["green"], theme["green"]),
            "red": (theme["red_soft"], theme["red"], theme["red"]),
            "amber": (theme["amber_soft"], theme["amber"], theme["amber"]),
        }
        default_tones = ["accent", "neutral", "green", "amber"]
        for idx, item in enumerate(items):
            tone = item.get("tone", default_tones[idx % len(default_tones)])
            bg, border, icon_col = tone_map.get(tone, tone_map["accent"])
            icon_svg = ICONS.get(item.get("icon", "sparkle"), ICONS["sparkle"])
            tag_html = f'<span class="step-pill" style="background:{icon_col}">{esc(item["tag"])}</span>' if item.get("tag") else ""
            blocks.append(f"""
            <div class="step-card" style="background:{bg}; border-color:{border};">
              <div class="step-head">
                <div class="icon-box" style="color:{icon_col}; border-color:{border}; background:#fff;">{icon_svg}</div>
                <div class="step-title-wrap">
                  {tag_html}
                  <div class="step-title">{esc(item.get("title", ""))}</div>
                </div>
              </div>
              <div class="step-desc">{esc(item.get("desc", ""))}</div>
            </div>
            """)
            if idx < len(items) - 1:
                blocks.append(ARROW_DOWN_SVG.format(color=theme["accent"]))
        return f'<div class="flow-stack">{"".join(blocks)}</div>'

    if layout == "list":
        blocks = []
        items = card.get("items", [])
        tone_map = {
            "accent": (theme["accent_soft"], theme["accent"]),
            "green": (theme["green_soft"], theme["green"]),
            "red": (theme["red_soft"], theme["red"]),
            "amber": (theme["amber_soft"], theme["amber"]),
            "neutral": ("#FFFFFF", "#64748B"),
        }
        default_tones = ["red", "accent", "green", "amber"]
        for idx, item in enumerate(items):
            tone = item.get("tone", default_tones[idx % len(default_tones)])
            icon_bg, icon_col = tone_map.get(tone, tone_map["accent"])
            icon_svg = ICONS.get(item.get("icon", "check"), ICONS["check"])
            blocks.append(f"""
            <div class="list-card">
              <div class="list-icon" style="background:{icon_bg}; color:{icon_col}; border-color:{icon_col};">{icon_svg}</div>
              <div class="list-body">
                <div class="list-title">{esc(item.get("title", ""))}</div>
                <div class="list-desc">{esc(item.get("desc", ""))}</div>
              </div>
            </div>
            """)
        return f'<div class="list-stack">{"".join(blocks)}</div>'

    if layout == "comparison":
        bad = card.get("bad", {})
        good = card.get("good", {})
        bad_lis = "".join(f"<li>{esc(x)}</li>" for x in bad.get("points", []))
        good_lis = "".join(f"<li>{esc(x)}</li>" for x in good.get("points", []))
        return f"""
        <div class="cmp-stack">
          <div class="cmp-box cmp-bad" style="background:{theme['red_soft']}; border-color:{theme['red']};">
            <div class="cmp-pill" style="background:{theme['red']};">✕ {esc(bad.get('label', '踩坑做法'))}</div>
            <ul>{bad_lis}</ul>
          </div>
          {ARROW_DOWN_SVG.format(color=theme["accent"])}
          <div class="cmp-box cmp-good" style="background:{theme['green_soft']}; border-color:{theme['green']};">
            <div class="cmp-pill" style="background:{theme['green']};">✓ {esc(good.get('label', '正确做法'))}</div>
            <ul>{good_lis}</ul>
          </div>
        </div>
        """

    if layout == "code":
        lines = card.get("lines", [])
        code_html = "".join(f'<div class="code-line">{esc(l)}</div>' for l in lines)
        note = f'<div class="code-note">{esc(card["note"])}</div>' if card.get("note") else ""
        return f"""
        <div class="code-panel">
          <div class="code-bar">
            <span class="dot d1"></span><span class="dot d2"></span><span class="dot d3"></span>
            <span class="code-label">{esc(card.get("label", "可直接复制的模板"))}</span>
          </div>
          <div class="code-body">{code_html}</div>
        </div>
        {note}
        """

    if layout == "prompt_card":
        intro = f'<div class="prompt-intro">{esc(card["intro"])}</div>' if card.get("intro") else ""
        items = card.get("items", [])
        lines_html = "".join(
            f'<div class="prompt-item"><span class="prompt-num" style="background:{theme["accent"]};">{idx}</span>'
            f'<div class="prompt-text">{esc_rich(item, theme["accent_soft"], theme["accent"])}</div></div>'
            for idx, item in enumerate(items, 1)
        )
        tip = (
            f'<div class="prompt-tip" style="background:{theme["green_soft"]};border-color:{theme["green"]};">'
            f'<span class="prompt-tip-icon">💡</span><span>{esc(card["tip"])}</span></div>'
            if card.get("tip")
            else ""
        )
        return f"""
        <div class="prompt-wrap">
          <div class="prompt-box" style="background:{theme['accent_soft']};border-color:{theme['accent']};">
            <div class="prompt-head" style="color:{theme['accent']};">📋 {esc(card.get("label", "直接复制以下规则"))}</div>
            {intro}
            <div class="prompt-list">{lines_html}</div>
          </div>
          {tip}
        </div>
        """

    if layout == "cover_b":
        # Real screenshot + high-contrast verdict bar (Variant B!)
        img_path = card.get("screenshot", "")
        img_uri = pathlib.Path(img_path).resolve().as_uri() if img_path else ""
        stat = f'<div class="cover-stat" style="background:{theme.get("stat_bg", theme["accent"])};">{esc(card["stat"])}</div>' if card.get("stat") else ""
        img_tag = f'<img class="proof-img" src="{img_uri}" />' if img_uri else '<div class="proof-placeholder">真实运行截图占位</div>'
        return f"""
        <div class="cover-b-wrap">
          {stat}
          <div class="proof-frame">{img_tag}</div>
        </div>
        """

    if layout == "cover_a":
        sub = f'<div class="cover-sub">{esc(card["subtitle"])}</div>' if card.get("subtitle") else ""
        stat = f'<div class="cover-pill-big" style="background:{theme["amber_soft"]}; color:{theme.get("amber_ink", theme["amber"])}; border-color:{theme["amber"]};">{esc(card["stat"])}</div>' if card.get("stat") else ""
        illus = card.get("illustration", "")
        if illus and pathlib.Path(illus).exists():
            illus_uri = pathlib.Path(illus).resolve().as_uri()
            bottom_tag = f'<div class="cover-bottom-tag">{esc(card["bottom_tag"])}</div>' if card.get("bottom_tag") else ""
            return f"""
            <div class="cover-a-wrap">
              {stat}
              <div class="cover-illus-wrap"><img class="cover-illus" src="{illus_uri}" /></div>
              {bottom_tag}
            </div>
            """
        highlights = "".join(f'<div class="cover-bullet"><span class="bullet-dot" style="background:{theme["accent"]};"></span>{esc(h)}</div>' for h in card.get("highlights", []))
        m_uri = mascot_uri(card_mascot_key(card))
        hero = f'<img class="mascot-hero" src="{m_uri}" />' if m_uri else ""
        return f'<div class="cover-a-wrap">{hero}{sub}{stat}<div class="cover-bullets">{highlights}</div></div>'

    if layout == "wechat_cover":
        # Full-bleed editorial 2.35:1 WeChat cover (zero AI Chinese typos!)
        return ""

    if layout == "ending":
        teaser = f'<div class="ending-box" style="background:{theme["accent_soft"]}; border-color:{theme["accent"]};"><div class="ending-tag" style="color:{theme["accent"]};">下期预告</div><div class="ending-text">{esc(card.get("teaser", ""))}</div></div>' if card.get("teaser") else ""
        summary = f'<div class="ending-summary">{esc(card.get("summary", ""))}</div>' if card.get("summary") else ""
        m_uri = mascot_uri(card_mascot_key(card))
        hero = f'<img class="mascot-hero mascot-ending" src="{m_uri}" />' if m_uri else ""
        return f'<div class="ending-wrap">{hero}{summary}{teaser}</div>'

    raise ValueError(f"Unknown layout: {layout}")


def build_wechat_cover_html(card: dict, theme: dict, w: int, h: int) -> str:
    brand = load_brand_meta()
    badge = card.get("badge", theme["badge_default"])
    title = card.get("title", "")
    subtitle = card.get("subtitle", "")
    illus = card.get("illustration", "")
    screenshot = card.get("screenshot", "")
    bg_override = card.get("bg", theme["bg"])
    brand_icon_html = f'<img class="wc-brand-ico" src="{brand["icon_uri"]}" />' if brand["icon_uri"] else ""
    brand_name = card.get("brand_name", brand["name"])

    right_html = ""
    if illus and pathlib.Path(illus).exists():
        uri = pathlib.Path(illus).resolve().as_uri()
        right_html = f'<div class="wc-art-box"><img class="wc-art" src="{uri}" /></div>'
    elif screenshot and pathlib.Path(screenshot).exists():
        uri = pathlib.Path(screenshot).resolve().as_uri()
        right_html = f'<div class="wc-shot-box"><img class="wc-shot" src="{uri}" /></div>'
    else:
        # Clean typographic accent card on the right
        points = "".join(f'<div class="wc-pt">✓ {esc(p)}</div>' for p in card.get("points", []))
        right_html = f'<div class="wc-card-box">{points}</div>'

    sub_html = f'<div class="wc-sub">{esc_rich(subtitle, theme["accent_soft"], theme["accent"])}</div>' if subtitle else ""

    frame_cls = "frame is-cover" if card.get("layout") in ("cover_a", "cover_b") else "frame"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {w}px;
    height: {h}px;
    overflow: hidden;
    background: {bg_override};
    color: {theme["ink"]};
    font-family: "PingFang SC", "Hiragino Sans GB", "Noto Sans SC", -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .wc-wrap {{
    width: 100%;
    height: 100%;
    padding: 24px 32px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    position: relative;
  }}
  .wc-left {{
    flex: 1.32;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 13px;
    z-index: 2;
  }}
  .wc-top-row {{
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }}
  .wc-brand {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 13.5px;
    font-weight: 800;
    color: {theme.get("frame_ink", theme["frame"])};
  }}
  .wc-brand-ico {{
    width: 22px;
    height: 22px;
    border-radius: 6px;
    display: block;
  }}
  .wc-badge {{
    align-self: flex-start;
    background: {theme["accent"]};
    color: #FFFFFF;
    font-size: 13px;
    font-weight: 800;
    padding: 4px 13px;
    border-radius: 999px;
    letter-spacing: 0.5px;
  }}
  .wc-title {{
    font-size: 40px;
    line-height: 1.2;
    font-weight: 900;
    color: {theme["ink"]};
    letter-spacing: -0.6px;
  }}
  .wc-sub {{
    font-size: 16px;
    font-weight: 700;
    color: {theme["accent"]};
    line-height: 1.4;
  }}
  .wc-right {{
    flex: 0.92;
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .wc-art-box {{
    width: 100%;
    height: 248px;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .wc-art {{
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
    filter: brightness(1.05) contrast(1.06);
    mix-blend-mode: multiply;
  }}
  .wc-shot-box {{
    width: 100%;
    height: auto;
    max-height: 242px;
    border-radius: 12px;
    overflow: hidden;
    border: 2px solid {theme["frame"]};
    box-shadow: 0 8px 20px rgba(18, 22, 30, 0.12);
    background: #F6F8FC;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .wc-shot {{
    width: 100%;
    height: auto;
    max-height: 238px;
    display: block;
    object-fit: contain;
  }}
  .wc-card-box {{
    width: 100%;
    background: #FFFFFF;
    border: 2px solid {theme["accent"]};
    border-radius: 16px;
    padding: 18px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .wc-pt {{
    font-size: 15px;
    font-weight: 700;
    color: {theme["ink"]};
  }}
</style>
</head>
<body>
  <div class="wc-wrap">
    <div class="wc-left">
      <div class="wc-top-row">
        <div class="wc-brand">{brand_icon_html}<span>{esc(brand_name)}</span></div>
        <div class="wc-badge">{esc(badge)}</div>
      </div>
      <div class="wc-title">{esc(title)}</div>
      {sub_html}
    </div>
    <div class="wc-right">{right_html}</div>
  </div>
</body>
</html>"""


def build_html(card: dict, default_theme: str, size_key: str) -> str:
    brand = load_brand_meta()
    theme_key = card.get("theme", default_theme)
    theme = THEMES.get(theme_key, THEMES["life_ai"])
    w, h = SIZES[size_key]
    if card.get("layout") == "wechat_cover":
        return build_wechat_cover_html(card, theme, w, h)
    badge = card.get("badge", theme["badge_default"])
    page_num = card.get("page", "")
    title = card.get("title", "")
    subtitle = card.get("kicker", "")
    footer = card.get("footer", "")
    ai_note = card.get("ai_note", "")
    brand_name = card.get("brand_name", brand["name"])
    brand_sig = card.get("brand_signature", brand["card_signature"])
    brand_ico_top = f'<img class="brand-ico" src="{brand["icon_uri"]}" />' if brand["icon_uri"] else ""
    brand_ico_xs = f'<img class="brand-ico-xs" src="{brand["icon_uri"]}" />' if brand["icon_uri"] else ""

    body_html = render_body(card, theme)
    # Corner sticker for non-hero layouts when a card explicitly asks for one (e.g. "mascot": "warning")
    corner_html = ""
    if card.get("layout") not in MASCOT_DEFAULTS and card.get("mascot"):
        c_uri = mascot_uri(card["mascot"])
        corner_html = f'<img class="mascot-corner" src="{c_uri}" />' if c_uri else ""
    footer_html = f'<div class="footer-cta" style="background:{theme["accent"]};">{esc(footer)}</div>' if footer else ""
    ai_html = f'<div class="ai-note">{esc(ai_note)}</div>' if ai_note else ""
    kicker_html = f'<div class="kicker" style="color:{theme["amber"]};">{esc(subtitle)}</div>' if subtitle else ""
    brand_foot_html = f"""
      <div class="brand-foot">
        <div class="brand-foot-left">{brand_ico_xs}<span>{esc(brand_sig)}</span></div>
        <div class="brand-foot-page">{esc(page_num)}</div>
      </div>
    """

    frame_cls = "frame is-cover" if card.get("layout") in ("cover_a", "cover_b") else "frame"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {w}px;
    height: {h}px;
    overflow: hidden;
    background: {theme["bg"]};
    color: {theme["ink"]};
    font-family: "PingFang SC", "Hiragino Sans GB", "Noto Sans SC", -apple-system, BlinkMacSystemFont, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .outer {{
    width: 100%;
    height: 100%;
    padding: 18px;
    display: flex;
  }}
  .frame {{
    flex: 1;
    border: 2.2px solid {theme["frame"]};
    border-radius: 22px;
    background: {theme["bg"]};
    padding: 20px 22px 18px;
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
    position: relative;
  }}
  .content {{
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }}
  .topbar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 10px;
  }}
  .brand-lockup {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 16px;
    font-weight: 800;
    color: {theme.get("frame_ink", theme["frame"])};
    letter-spacing: 0.2px;
  }}
  .brand-ico {{
    width: 26px;
    height: 26px;
    border-radius: 7px;
    display: block;
    flex-shrink: 0;
  }}
  .brand-foot {{
    margin-top: 12px;
    padding-top: 10px;
    border-top: 1.2px dashed #D8D1C4;
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12.5px;
    font-weight: 700;
    color: {theme["muted"]};
  }}
  .brand-foot-left {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }}
  .brand-ico-xs {{
    width: 17px;
    height: 17px;
    border-radius: 4px;
    display: block;
  }}
  .brand-foot-page {{
    font-variant-numeric: tabular-nums;
    font-weight: 800;
    color: {theme.get("frame_ink", theme["frame"])};
  }}
  .badge {{
    background: {theme["accent"]};
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 700;
    padding: 5px 14px;
    border-radius: 999px;
    letter-spacing: 0.6px;
  }}
  .header {{
    text-align: center;
    margin-top: 4px;
    margin-bottom: 10px;
  }}
  .kicker {{
    font-size: 14px;
    font-weight: 700;
    margin-bottom: 4px;
    letter-spacing: 0.5px;
  }}
  h1 {{
    font-size: 29px;
    line-height: 1.26;
    font-weight: 900;
    color: {theme["ink"]};
    letter-spacing: -0.4px;
    text-wrap: balance;
  }}
  .content {{
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: space-evenly;
  }}
  /* Steps / Flow */
  .flow-stack {{
    display: flex;
    flex-direction: column;
    gap: 5px;
  }}
  .step-card {{
    border: 1.8px solid;
    border-radius: 16px;
    padding: 16px 18px;
  }}
  .step-head {{
    display: flex;
    align-items: center;
    gap: 11px;
    margin-bottom: 7px;
  }}
  .icon-box {{
    width: 34px;
    height: 34px;
    border-radius: 10px;
    border: 1.6px solid;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}
  .icon-box svg {{ width: 19px; height: 19px; }}
  .step-title-wrap {{
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .step-pill {{
    color: #fff;
    font-size: 12px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 6px;
  }}
  .step-title {{
    font-size: 19px;
    font-weight: 800;
    color: {theme["ink"]};
  }}
  .step-desc {{
    font-size: 15px;
    line-height: 1.52;
    color: {theme["muted"]};
    font-weight: 500;
    padding-left: 45px;
  }}
  .flow-arrow {{
    display: flex;
    justify-content: center;
    margin: 2px 0;
  }}
  /* List cards */
  .list-stack {{
    display: flex;
    flex-direction: column;
    gap: 16px;
  }}
  .list-card {{
    background: #FFFFFF;
    border: 1.6px solid #D8D3C8;
    border-radius: 16px;
    padding: 17px 18px;
    display: flex;
    align-items: flex-start;
    gap: 14px;
    box-shadow: 0 2px 6px rgba(31, 36, 43, 0.04);
  }}
  .list-icon {{
    width: 40px;
    height: 40px;
    border-radius: 12px;
    border: 1.6px solid;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    margin-top: 2px;
  }}
  .list-icon svg {{ width: 21px; height: 21px; }}
  .list-title {{
    font-size: 18px;
    font-weight: 800;
    color: {theme["ink"]};
    margin-bottom: 5px;
  }}
  .list-desc {{
    font-size: 14.5px;
    line-height: 1.52;
    color: {theme["muted"]};
    font-weight: 500;
  }}
  /* Comparison */
  .cmp-stack {{
    display: flex;
    flex-direction: column;
    gap: 6px;
  }}
  .cmp-box {{
    border: 1.8px solid;
    border-radius: 16px;
    padding: 18px 18px 16px;
    position: relative;
  }}
  .cmp-pill {{
    display: inline-block;
    color: #fff;
    font-size: 14px;
    font-weight: 800;
    padding: 4px 13px;
    border-radius: 999px;
    margin-bottom: 10px;
  }}
  .cmp-box ul {{
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .cmp-box li {{
    font-size: 15.5px;
    line-height: 1.48;
    font-weight: 600;
    color: {theme["ink"]};
    padding-left: 14px;
    position: relative;
  }}
  .cmp-box li::before {{
    content: "•";
    position: absolute;
    left: 0;
    font-weight: 900;
  }}
  /* Code / Prompt template */
  .code-panel {{
    background: #1B2028;
    border-radius: 16px;
    overflow: hidden;
    color: #F3F4F6;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.12);
  }}
  .code-bar {{
    background: #272E3A;
    padding: 10px 14px;
    display: flex;
    align-items: center;
    gap: 6px;
  }}
  .dot {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
  .d1 {{ background: #FF5F56; }} .d2 {{ background: #FFBD2E; }} .d3 {{ background: #27C93F; }}
  .code-label {{ margin-left: 8px; font-size: 12.5px; color: #CBD5E1; font-weight: 600; }}
  .code-body {{
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    font-size: 14.5px;
    line-height: 1.55;
    font-family: "PingFang SC", "SF Mono", Menlo, monospace;
  }}
  .code-line {{ border-left: 2.5px solid {theme["accent_border"]}; padding-left: 10px; }}
  .code-note {{
    margin-top: 12px;
    font-size: 14px;
    color: {theme["muted"]};
    text-align: center;
    font-weight: 600;
  }}
  /* Prompt card (crisp light-tinted copy card) */
  .prompt-wrap {{
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}
  .prompt-box {{
    border: 2px dashed;
    border-radius: 18px;
    padding: 18px 18px 16px;
  }}
  .prompt-head {{
    font-size: 14.5px;
    font-weight: 800;
    margin-bottom: 10px;
    letter-spacing: 0.4px;
  }}
  .prompt-intro {{
    font-size: 15.5px;
    font-weight: 800;
    color: {theme["ink"]};
    margin-bottom: 12px;
    line-height: 1.45;
  }}
  .prompt-list {{
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .prompt-item {{
    display: flex;
    align-items: flex-start;
    gap: 10px;
  }}
  .prompt-num {{
    width: 22px;
    height: 22px;
    border-radius: 7px;
    color: #FFFFFF;
    font-size: 13px;
    font-weight: 800;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    margin-top: 2px;
  }}
  .prompt-text {{
    font-size: 15.5px;
    line-height: 1.5;
    font-weight: 700;
    color: {theme["ink"]};
  }}
  .prompt-tip {{
    border: 1.8px solid;
    border-radius: 14px;
    padding: 12px 15px;
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 14.5px;
    font-weight: 700;
    line-height: 1.45;
    color: {theme["ink"]};
  }}
  .prompt-tip-icon {{ font-size: 18px; flex-shrink: 0; }}
  .cover-illus-wrap {{
    width: 100%;
    max-height: 295px;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .cover-illus {{
    max-width: 94%;
    max-height: 285px;
    object-fit: contain;
    filter: brightness(1.05) contrast(1.06);
    mix-blend-mode: multiply;
  }}
  .is-cover h1 {{
    font-size: 42px;
    line-height: 1.22;
    letter-spacing: -0.8px;
    margin-top: 6px;
  }}
  .is-cover .header {{
    margin-bottom: 4px;
  }}
  .is-cover .cover-pill-big {{
    font-size: 19px;
    padding: 9px 22px;
    border-radius: 999px;
  }}
  .cover-bottom-tag {{
    font-size: 16px;
    font-weight: 800;
    color: {theme["ink"]};
    letter-spacing: 0.3px;
  }}
  /* Cover A & B */
  .cover-a-wrap {{
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 18px;
    text-align: center;
  }}
  .cover-sub {{
    font-size: 18px;
    color: {theme["muted"]};
    font-weight: 600;
    line-height: 1.45;
  }}
  .cover-pill-big {{
    font-size: 20px;
    font-weight: 800;
    padding: 10px 22px;
    border-radius: 14px;
    border: 2px solid;
  }}
  .cover-bullets {{
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 10px;
    text-align: left;
    background: #FFFFFF;
    border: 1.6px solid #D8D3C8;
    border-radius: 16px;
    padding: 16px 18px;
  }}
  .cover-bullet {{
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 15.5px;
    font-weight: 700;
  }}
  .bullet-dot {{ width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }}
  .cover-b-wrap {{
    display: flex;
    flex-direction: column;
    gap: 12px;
    align-items: center;
  }}
  .cover-stat {{
    color: #fff;
    font-size: 17px;
    font-weight: 800;
    padding: 8px 18px;
    border-radius: 10px;
  }}
  .proof-frame {{
    width: 100%;
    border: 2px solid {theme["frame"]};
    border-radius: 14px;
    overflow: hidden;
    background: #fff;
    max-height: 410px;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .proof-img {{ width: 100%; height: auto; display: block; object-fit: cover; }}
  .proof-placeholder {{ padding: 80px 20px; color: {theme["muted"]}; font-weight: 700; }}
  /* Ending */
  .mascot-hero {{ width: 104px; height: 104px; display: block; margin: 0 auto -6px; filter: drop-shadow(0 6px 10px rgba(59, 47, 42, 0.12)); }}
  .mascot-ending {{ width: 112px; height: 112px; margin-bottom: -8px; }}
  .mascot-corner {{ position: absolute; right: 14px; bottom: 44px; width: 76px; height: 76px; z-index: 3; filter: drop-shadow(0 4px 8px rgba(59, 47, 42, 0.14)); }}
  .ending-wrap {{ display: flex; flex-direction: column; gap: 18px; }}
  .ending-summary {{ font-size: 18px; line-height: 1.6; font-weight: 700; text-align: center; }}
  .ending-box {{ border: 2px solid; border-radius: 16px; padding: 18px; }}
  .ending-tag {{ font-size: 13px; font-weight: 800; margin-bottom: 6px; letter-spacing: 0.8px; }}
  .ending-text {{ font-size: 17px; line-height: 1.5; font-weight: 700; }}
  /* Footer */
  .footer-cta {{
    margin-top: 14px;
    color: #FFFFFF;
    font-size: 15.5px;
    font-weight: 800;
    text-align: center;
    padding: 13px 16px;
    border-radius: 14px;
    line-height: 1.38;
  }}
  .ai-note {{
    margin-top: 8px;
    text-align: center;
    font-size: 11px;
    color: #8A93A0;
  }}
</style>
</head>
<body>
  <div class="outer">
    <div class="{frame_cls}">
      {corner_html}
      <div>
        <div class="topbar">
          <div class="brand-lockup">{brand_ico_top}<span>{esc(brand_name)}</span></div>
          <div class="badge">{esc(badge)}</div>
        </div>
        <div class="header">
          {kicker_html}
          <h1>{esc(title)}</h1>
        </div>
      </div>
      <div class="content">
        {body_html}
      </div>
      <div>
        {footer_html}
        {ai_html}
        {brand_foot_html}
      </div>
    </div>
  </div>
</body>
</html>
"""


def screenshot_html(chrome: str, html_path: pathlib.Path, out_png: pathlib.Path, size_key: str) -> None:
    w, h = SIZES[size_key]
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        f"--window-size={w},{h}",
        "--force-device-scale-factor=2",
        "--virtual-time-budget=2000",
        f"--screenshot={out_png.resolve()}",
        html_path.resolve().as_uri(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_png.exists():
        raise RuntimeError(f"Chrome screenshot failed ({res.returncode}): {res.stderr.strip()}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render HTML/JSON knowledge cards to crisp 2x PNG via Chrome headless.")
    parser.add_argument("deck", nargs="?", help="Path to JSON card deck")
    parser.add_argument("--out-dir", help="Output PNG directory for JSON deck mode")
    parser.add_argument("--save-html", help="Optional directory to persist generated HTML files")
    parser.add_argument("--html", help="Raw HTML file to render directly")
    parser.add_argument("--out", help="Output PNG path for --html mode")
    parser.add_argument("--size", choices=list(SIZES.keys()), default="xhs", help="Canvas preset (default: xhs)")
    args = parser.parse_args()

    chrome = find_chrome()

    if args.html:
        if not args.out:
            parser.error("--out is required with --html")
        screenshot_html(chrome, pathlib.Path(args.html), pathlib.Path(args.out), args.size)
        print(f"OK: {args.out}")
        return 0

    if not args.deck or not args.out_dir:
        parser.error("Provide <deck.json> --out-dir <dir> OR --html <file> --out <png>")

    deck_data = json.loads(pathlib.Path(args.deck).read_text(encoding="utf-8"))
    default_theme = deck_data.get("theme", "life_ai")
    default_size = deck_data.get("size", args.size)
    out_dir = pathlib.Path(args.out_dir)
    save_html_dir = pathlib.Path(args.save_html) if args.save_html else None
    if save_html_dir:
        save_html_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        for card in deck_data.get("cards", []):
            fname = card["filename"]
            size_key = card.get("size", default_size)
            html_str = build_html(card, default_theme, size_key)
            if save_html_dir:
                html_path = save_html_dir / (pathlib.Path(fname).stem + ".html")
            else:
                html_path = pathlib.Path(tmp) / (pathlib.Path(fname).stem + ".html")
            html_path.write_text(html_str, encoding="utf-8")
            out_png = out_dir / fname
            screenshot_html(chrome, html_path, out_png, size_key)
            print(f"OK: {out_png} ({size_key} @2x)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
