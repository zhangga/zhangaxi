#!/usr/bin/env python3
"""
WeChat Official Account Editorial HTML Formatter & Mobile Preview Renderer
Zero external dependencies — pure Python 3 + Chrome headless @2x mobile preview.

Features:
  1. Converts wechat.md (YAML frontmatter + Markdown) into 100% inline-CSS HTML
     safe to paste directly into mp.weixin.qq.com or push via WeChat Draft API.
  2. Automatically builds first-screen editorial hook:
       - Category pill + estimated reading time
       - Bold magazine title + divider
       - "30 秒核心速览" tinted summary card (from frontmatter description)
       - Numbered section badges (01 / 02 / 03...)
       - Mobile-safe comparison tables with subtle zebra striping
       - Copy-friendly Prompt / Quote cards with left accent bar
       - Rounded images with centered ▲ captions
       - Ending discussion card + uniform AI disclosure footer
  3. Renders exact 390px iPhone viewport screenshots (first-screen + full-page)
     for visual QA before publishing.

Usage:
  python3 scripts/render_wechat_html.py content/2026-12-02/<slug>/wechat.md
  python3 scripts/render_wechat_html.py wechat.md --theme aip --preview
"""

import argparse
import html
import math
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

ROOT = pathlib.Path(__file__).resolve().parent.parent

THEMES = {
    "life_ai": {
        "name": "一眼AI生活",
        # 一眼喵 IP 色：奶油黄 + 奶白 + 可可棕 + 焦糖（与 config/brand.yaml 同步）
        "accent": "#A85A0D",
        "accent_dark": "#85460A",
        "accent_soft": "#FFF1C7",
        "accent_border": "#F5C860",
        "warm_bg": "#FFFBF2",
        "amber": "#FFD95A",
        "amber_soft": "#FFF4DC",
        "ink": "#3B2F2A",
        "ink_strong": "#2A211D",
        "muted": "#7A6A5F",
        "border": "#EFE3CC",
        "table_head": "#FFF1C7",
        "table_stripe": "#FFFCF5",
        "quote_bg": "#FFF8E6",
        "green": "#218358",
        "green_soft": "#E6F4EC",
        "coral": "#C43C35",
    },
    "aip": {
        "name": "AI提效实战",
        "accent": "#2F5BEA",
        "accent_dark": "#1D42B8",
        "accent_soft": "#EEF3FF",
        "accent_border": "#C5D5FF",
        "warm_bg": "#FAF8F4",
        "ink": "#222730",
        "ink_strong": "#12161E",
        "muted": "#667080",
        "border": "#E5E7EB",
        "table_head": "#F1F5FF",
        "table_stripe": "#FAFBFD",
        "quote_bg": "#F6F8FC",
        "green": "#1F8A68",
        "green_soft": "#E9F7F1",
        "coral": "#E05A47",
    },
    "kids_sci": {
        "name": "效率家长笔记",
        "accent": "#E06546",
        "accent_dark": "#B8472B",
        "accent_soft": "#FFF2EE",
        "accent_border": "#F7C9BC",
        "warm_bg": "#FDF9F3",
        "ink": "#2A2522",
        "ink_strong": "#191512",
        "muted": "#72675E",
        "border": "#EAE2D9",
        "table_head": "#FFF3EE",
        "table_stripe": "#FDFBF8",
        "quote_bg": "#FCF6F2",
        "green": "#238A68",
        "green_soft": "#EAF6F1",
        "coral": "#E06546",
    },
    "sci_viz": {
        "name": "一图看懂",
        "accent": "#0F4C81",
        "accent_dark": "#0A365C",
        "accent_soft": "#EAF2FA",
        "accent_border": "#B7D0E8",
        "warm_bg": "#F7F9FC",
        "ink": "#1C2430",
        "ink_strong": "#0F1622",
        "muted": "#5C6B7D",
        "border": "#DCE3EC",
        "table_head": "#EBF2FA",
        "table_stripe": "#F8FAFD",
        "quote_bg": "#F3F7FB",
        "green": "#1C8261",
        "green_soft": "#E8F5F0",
        "coral": "#D14949",
    },
}

DEFAULT_AI_DISCLOSURE = "一眼AI生活｜本文由作者实测核对，AI 辅助整理成稿与排版。"

COLUMN_LABELS = {
    "life_ai_truth": "清醒解焦虑",
    "life_ai_use": "1分钟生活实用",
    "life_ai_series": "一眼实测100问",
    "life_ai_hot": "热点人话翻译",
    "life_ai_roundup": "实测答疑合集",
}


def load_brand_meta() -> dict:
    meta = {
        "name": "一眼AI生活",
        "disclosure": DEFAULT_AI_DISCLOSURE,
        "avatar_uri": "",
    }
    cfg = ROOT / "config" / "brand.yaml"
    avatar_rel = "assets/brand/avatar.png"
    if cfg.exists():
        text = cfg.read_text(encoding="utf-8")
        for key, field in (("name", "name"), ("wechat_ai_disclosure", "disclosure"), ("avatar_png", "avatar_png")):
            m = re.search(rf'^\s*{key}:\s*"([^"]+)"', text, re.M)
            if m:
                if field == "avatar_png":
                    avatar_rel = m.group(1).strip()
                else:
                    meta[field] = m.group(1).strip()
    ap = (ROOT / avatar_rel).resolve()
    if ap.exists():
        meta["avatar_uri"] = ap.as_uri()
    return meta

FONT_STACK = (
    "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', "
    "'Microsoft YaHei', 'Noto Sans SC', sans-serif"
)


def find_chrome() -> str:
    for path in CHROME_CANDIDATES:
        if path and os.path.isfile(path):
            return path
    raise FileNotFoundError("Google Chrome / Chromium not found. Set CHROME_BIN env var.")


def parse_frontmatter(raw: str) -> tuple[dict, str]:
    meta: dict[str, str] = {}
    body = raw
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.S)
    if m:
        fm_block, body = m.group(1), m.group(2)
        for line in fm_block.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            k, v = line.split(":", 1)
            v = v.strip()
            if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
                v = v[1:-1]
            meta[k.strip()] = v
    return meta, body.strip()


def resolve_theme(meta: dict, override: str | None) -> tuple[str, dict]:
    if override and override in THEMES:
        return override, THEMES[override]
    col = meta.get("column_id", "")
    niche = meta.get("niche_id", "")
    if niche == "life_ai" or col.startswith("life_ai"):
        return "life_ai", THEMES["life_ai"]
    if col == "aip_family" or niche == "kids_sci":
        return "kids_sci", THEMES["kids_sci"]
    if col == "aip_viz" or niche == "sci_viz":
        return "sci_viz", THEMES["sci_viz"]
    if niche == "aip" or col.startswith("aip_"):
        return "aip", THEMES["aip"]
    return "life_ai", THEMES["life_ai"]


def format_inline(text: str, t: dict) -> str:
    s = html.escape(text)
    # Inline code `...`
    s = re.sub(
        r"`([^`]+)`",
        lambda m: (
            f'<code style="background:{t["accent_soft"]};color:{t["accent_dark"]};'
            f'padding:2px 6px;border-radius:5px;font-size:13.5px;'
            f'font-family:SFMono-Regular,Menlo,Consolas,monospace;">{m.group(1)}</code>'
        ),
        s,
    )
    # Highlight ==...==
    s = re.sub(
        r"==(.+?)==",
        lambda m: (
            f'<span style="background:linear-gradient(transparent 58%, {t["accent_border"]} 58%);'
            f'font-weight:700;color:{t["ink_strong"]};padding:0 2px;">{m.group(1)}</span>'
        ),
        s,
    )
    # Bold **...**
    s = re.sub(
        r"\*\*(.+?)\*\*",
        lambda m: f'<strong style="color:{t["ink_strong"]};font-weight:700;">{m.group(1)}</strong>',
        s,
    )
    # Italic *...*
    s = re.sub(
        r"(?<!\*)\*([^*]+)\*(?!\*)",
        lambda m: f'<em style="color:{t["muted"]};font-style:normal;">{m.group(1)}</em>',
        s,
    )
    # Links [text](url) -> clean underlined text (WeChat strips external links in articles)
    s = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        lambda m: f'<span style="color:{t["accent"]};border-bottom:1px solid {t["accent_border"]};">{m.group(1)}</span>',
        s,
    )
    return s


def render_table(lines: list[str], t: dict) -> str:
    rows = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)
    if len(rows) < 2:
        return ""
    header = rows[0]
    body_rows = rows[2:] if re.match(r"^[\s:\-|]+$", "".join(rows[1])) else rows[1:]

    th_cells = "".join(
        f'<th style="background:{t["table_head"]};color:{t["ink_strong"]};'
        f'font-weight:700;font-size:13px;padding:10px 9px;text-align:left;'
        f'border-bottom:1.5px solid {t["accent_border"]};line-height:1.45;">'
        f'{format_inline(c, t)}</th>'
        for c in header
    )

    tr_html = []
    for idx, r in enumerate(body_rows):
        bg = t["table_stripe"] if idx % 2 == 1 else "#FFFFFF"
        tds = []
        for c_idx, c in enumerate(r):
            weight = "600" if c_idx == 0 else "400"
            col_color = t["ink_strong"] if c_idx == 0 else t["ink"]
            if c_idx == len(r) - 1 and len(r) >= 3:
                col_color = t["accent_dark"]
                weight = "500"
            tds.append(
                f'<td style="padding:10px 9px;font-size:13px;line-height:1.55;'
                f'color:{col_color};font-weight:{weight};'
                f'border-bottom:1px solid {t["border"]};vertical-align:top;">'
                f'{format_inline(c, t)}</td>'
            )
        tr_html.append(f'<tr style="background:{bg};">{"".join(tds)}</tr>')

    return (
        f'<section style="margin:22px 0;border:1px solid {t["border"]};'
        f'border-radius:10px;overflow:hidden;box-shadow:0 2px 10px rgba(18,22,30,0.03);">'
        f'<table style="width:100%;border-collapse:collapse;table-layout:auto;">'
        f'<thead><tr>{th_cells}</tr></thead>'
        f'<tbody>{"".join(tr_html)}</tbody>'
        f'</table></section>'
    )


def render_blockquote(lines: list[str], t: dict) -> str:
    cleaned = [re.sub(r"^>\s?", "", l) for l in lines]
    full_text = "\n".join(cleaned).strip()
    is_prompt = any(
        kw in full_text
        for kw in ("请根据", "提示词", "规则", "读者：", "主角：", "主题：", "风格：", "严格遵守")
    )

    inner_parts = []
    for line in cleaned:
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^(\d+\.|[-*•])\s+", stripped):
            inner_parts.append(
                f'<p style="margin:6px 0;font-size:14px;line-height:1.72;color:{t["ink"]};">'
                f'{format_inline(stripped, t)}</p>'
            )
        else:
            inner_parts.append(
                f'<p style="margin:6px 0;font-size:14px;line-height:1.72;color:{t["ink_strong"]};'
                f'font-weight:500;">{format_inline(stripped, t)}</p>'
            )

    if is_prompt:
        return (
            f'<section style="margin:22px 0;border:1px solid {t["accent_border"]};'
            f'border-radius:12px;overflow:hidden;background:{t["quote_bg"]};'
            f'box-shadow:0 3px 12px rgba(18,22,30,0.04);">'
            f'<section style="background:{t["accent_soft"]};padding:8px 14px;'
            f'border-bottom:1px solid {t["accent_border"]};display:flex;'
            f'align-items:center;justify-content:space-between;">'
            f'<span style="font-size:12.5px;font-weight:700;color:{t["accent_dark"]};'
            f'letter-spacing:0.5px;">📋 可直接复制使用的指令模板</span>'
            f'<span style="font-size:11.5px;color:{t["muted"]};">长按选中复制</span>'
            f'</section>'
            f'<section style="padding:14px 16px;border-left:3.5px solid {t["accent"]};">'
            f'{"".join(inner_parts)}'
            f'</section></section>'
        )

    return (
        f'<section style="margin:20px 0;padding:14px 16px;background:{t["quote_bg"]};'
        f'border-left:3.5px solid {t["accent"]};border-radius:0 10px 10px 0;">'
        f'{"".join(inner_parts)}</section>'
    )


def render_section_heading(text: str, sec_idx: int, t: dict) -> str:
    num_str = f"{sec_idx:02d}"
    # If heading starts with "第 1 步：" or "第1步：", show clean step tag
    step_m = re.match(r"^(第\s*\d+\s*步)[：:\s]+(.*)$", text)
    if step_m:
        badge_text = step_m.group(1).replace(" ", "")
        clean_title = step_m.group(2).strip()
    else:
        badge_text = num_str
        clean_title = text.strip()

    return (
        f'<section style="margin:32px 0 16px 0;">'
        f'<section style="display:flex;align-items:center;gap:10px;">'
        f'<span style="display:inline-block;background:{t["accent"]};color:#FFFFFF;'
        f'font-size:12px;font-weight:800;padding:3px 9px;border-radius:6px;'
        f'letter-spacing:0.6px;line-height:1.4;flex-shrink:0;">{html.escape(badge_text)}</span>'
        f'<h2 style="margin:0;font-size:18px;font-weight:800;color:{t["ink_strong"]};'
        f'line-height:1.4;letter-spacing:0.2px;">{format_inline(clean_title, t)}</h2>'
        f'</section>'
        f'<section style="height:2px;margin-top:9px;'
        f'background:linear-gradient(90deg, {t["accent"]} 0%, {t["accent_border"]} 35%, transparent 100%);">'
        f'</section></section>'
    )


def render_image(alt: str, src: str, base_dir: pathlib.Path, t: dict, use_file_uri: bool) -> str:
    img_src = src
    if use_file_uri and not src.startswith(("http://", "https://", "data:")):
        resolved = (base_dir / src).resolve()
        if resolved.exists():
            img_src = resolved.as_uri()
    caption_html = (
        f'<p style="margin:8px 0 0 0;text-align:center;font-size:12.5px;'
        f'color:{t["muted"]};line-height:1.5;">▲ {html.escape(alt)}</p>'
        if alt
        else ""
    )
    return (
        f'<section style="margin:22px 0;text-align:center;">'
        f'<img src="{html.escape(img_src)}" alt="{html.escape(alt)}" '
        f'style="width:100%;max-width:100%;height:auto;display:block;'
        f'border-radius:10px;border:1px solid {t["border"]};'
        f'box-shadow:0 4px 14px rgba(18,22,30,0.06);" />'
        f'{caption_html}</section>'
    )


def render_list(items: list[tuple[str, str]], ordered: bool, t: dict) -> str:
    blocks = []
    for idx, (marker, text) in enumerate(items, 1):
        badge = f"{idx}" if ordered else "•"
        if ordered:
            marker_html = (
                f'<span style="display:inline-flex;align-items:center;justify-content:center;'
                f'width:20px;height:20px;border-radius:6px;background:{t["accent_soft"]};'
                f'color:{t["accent_dark"]};font-size:12px;font-weight:800;'
                f'flex-shrink:0;margin-top:3px;">{badge}</span>'
            )
        else:
            marker_html = (
                f'<span style="display:inline-block;width:7px;height:7px;border-radius:50%;'
                f'background:{t["accent"]};flex-shrink:0;margin-top:10px;"></span>'
            )
        blocks.append(
            f'<section style="display:flex;align-items:flex-start;gap:10px;margin:11px 0;">'
            f'{marker_html}'
            f'<p style="margin:0;flex:1;font-size:15px;line-height:1.78;color:{t["ink"]};">'
            f'{format_inline(text, t)}</p></section>'
        )
    return f'<section style="margin:14px 0 18px 0;">{"".join(blocks)}</section>'


def convert_markdown_to_wechat(
    md_text: str, base_dir: pathlib.Path, theme_override: str | None = None, use_file_uri: bool = False
) -> tuple[str, dict]:
    meta, body = parse_frontmatter(md_text)
    theme_key, t = resolve_theme(meta, theme_override)

    lines = body.splitlines()
    # Extract H1 title if present
    title = meta.get("title", "").strip()
    cleaned_lines = []
    skipped_h1 = False
    for line in lines:
        if not skipped_h1 and line.startswith("# "):
            if not title:
                title = line[2:].strip()
            skipped_h1 = True
            continue
        cleaned_lines.append(line)

    # Strip existing trailing AI disclosure & hr so we always render a uniform footer
    ai_disclosure = DEFAULT_AI_DISCLOSURE
    while cleaned_lines and not cleaned_lines[-1].strip():
        cleaned_lines.pop()
    if cleaned_lines and ("AI 辅助" in cleaned_lines[-1] or "AI辅助" in cleaned_lines[-1]):
        ai_disclosure = cleaned_lines.pop().strip().strip("*_ ")
        while cleaned_lines and (not cleaned_lines[-1].strip() or cleaned_lines[-1].strip() == "---"):
            cleaned_lines.pop()

    # Estimate reading time (Chinese chars ~ 400 chars/min)
    char_count = len(re.sub(r"\s+|!\[.*?\]\(.*?\)|[#>*`|_-]", "", "\n".join(cleaned_lines)))
    read_mins = max(2, math.ceil(char_count / 380))

    # Detect if last paragraph is an interactive closing question
    cta_para = ""
    if cleaned_lines and cleaned_lines[-1].strip() and not cleaned_lines[-1].startswith(("#", ">", "|", "-", "!", "1.")):
        last_line = cleaned_lines[-1].strip()
        if any(k in last_line for k in ("？", "留言", "评论区", "下期", "聊聊")):
            cta_para = cleaned_lines.pop().strip()
            while cleaned_lines and not cleaned_lines[-1].strip():
                cleaned_lines.pop()

    # Parse body blocks
    html_blocks: list[str] = []
    i = 0
    n = len(cleaned_lines)
    sec_idx = 0

    while i < n:
        line = cleaned_lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped == "---":
            html_blocks.append(
                f'<section style="margin:26px 0;height:1px;background:{t["border"]};"></section>'
            )
            i += 1
            continue

        # Image block ![alt](src)
        img_m = re.match(r"^!\[(.*?)\]\((.*?)\)$", stripped)
        if img_m:
            html_blocks.append(render_image(img_m.group(1), img_m.group(2), base_dir, t, use_file_uri))
            i += 1
            continue

        # H2 section heading
        if stripped.startswith("## "):
            sec_idx += 1
            html_blocks.append(render_section_heading(stripped[3:].strip(), sec_idx, t))
            i += 1
            continue

        # H3 subheading
        if stripped.startswith("### "):
            html_blocks.append(
                f'<h3 style="margin:22px 0 10px 0;font-size:16px;font-weight:700;'
                f'color:{t["accent_dark"]};padding-left:10px;border-left:3px solid {t["accent"]};'
                f'line-height:1.45;">{format_inline(stripped[4:].strip(), t)}</h3>'
            )
            i += 1
            continue

        # Table block
        if stripped.startswith("|") and i + 1 < n and "|" in cleaned_lines[i + 1]:
            tbl_lines = []
            while i < n and cleaned_lines[i].strip().startswith("|"):
                tbl_lines.append(cleaned_lines[i])
                i += 1
            html_blocks.append(render_table(tbl_lines, t))
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_lines = []
            while i < n and cleaned_lines[i].strip().startswith(">"):
                q_lines.append(cleaned_lines[i])
                i += 1
            html_blocks.append(render_blockquote(q_lines, t))
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+\.\s+", cleaned_lines[i].strip()):
                m = re.match(r"^(\d+\.)\s+(.*)$", cleaned_lines[i].strip())
                if m:
                    items.append((m.group(1), m.group(2)))
                i += 1
            html_blocks.append(render_list(items, True, t))
            continue

        # Unordered list
        if re.match(r"^[-*]\s+", stripped):
            items = []
            while i < n and re.match(r"^[-*]\s+", cleaned_lines[i].strip()):
                m = re.match(r"^([-*])\s+(.*)$", cleaned_lines[i].strip())
                if m:
                    items.append((m.group(1), m.group(2)))
                i += 1
            html_blocks.append(render_list(items, False, t))
            continue

        # Normal paragraph
        para_lines = [stripped]
        i += 1
        while (
            i < n
            and cleaned_lines[i].strip()
            and not cleaned_lines[i].strip().startswith(("#", ">", "|", "-", "*", "!", "---"))
            and not re.match(r"^\d+\.\s+", cleaned_lines[i].strip())
        ):
            para_lines.append(cleaned_lines[i].strip())
            i += 1
        para_text = "".join(para_lines)
        html_blocks.append(
            f'<p style="margin:0 0 16px 0;font-size:15.5px;line-height:1.84;'
            f'color:{t["ink"]};letter-spacing:0.03em;text-align:justify;">'
            f'{format_inline(para_text, t)}</p>'
        )

    # First-screen TL;DR / Summary hook card
    desc = meta.get("description", "").strip()
    summary_card = ""
    if desc:
        summary_card = (
            f'<section style="margin:0 0 24px 0;padding:15px 16px;'
            f'background:{t["warm_bg"]};border:1px solid {t["accent_border"]};'
            f'border-left:4px solid {t["accent"]};border-radius:10px;">'
            f'<section style="font-size:12px;font-weight:800;color:{t["accent"]};'
            f'letter-spacing:0.8px;margin-bottom:6px;">⚡ 30 秒核心速览</section>'
            f'<p style="margin:0;font-size:14px;line-height:1.72;color:{t["ink"]};">'
            f'{format_inline(desc, t)}</p></section>'
        )

    # Closing interactive & follow card
    cta_card = ""
    if cta_para:
        cta_card = (
            f'<section style="margin:28px 0 22px 0;padding:16px 18px;'
            f'background:{t["accent_soft"]};border:1px solid {t["accent_border"]};'
            f'border-radius:12px;">'
            f'<section style="font-size:12.5px;font-weight:800;color:{t["accent_dark"]};'
            f'margin-bottom:7px;letter-spacing:0.5px;">💬 互动与下期预告</section>'
            f'<p style="margin:0;font-size:14.5px;line-height:1.74;color:{t["ink_strong"]};'
            f'font-weight:500;">{format_inline(cta_para, t)}</p></section>'
        )

    # Uniform AI Disclosure footer
    footer_html = (
        f'<section style="margin:24px 0 8px 0;padding-top:14px;'
        f'border-top:1px dashed {t["border"]};text-align:center;">'
        f'<p style="margin:0;font-size:12px;color:{t["muted"]};line-height:1.6;">'
        f'{html.escape(ai_disclosure)}</p></section>'
    )

    # Top editorial masthead bar inside body (100% inline CSS, WeChat MP paste-safe)
    brand = load_brand_meta()
    col_label = COLUMN_LABELS.get(meta.get("column_id", ""), t["name"])
    amber_dot = t.get("amber", "#D97706")
    masthead = (
        f'<section style="margin:0 0 18px 0;display:flex;align-items:center;'
        f'justify-content:space-between;padding-bottom:11px;'
        f'border-bottom:1px solid {t["border"]};">'
        f'<span style="display:inline-flex;align-items:center;gap:7px;">'
        f'<span style="display:inline-block;width:18px;height:18px;border-radius:5px;'
        f'background:{t["accent"]};text-align:center;line-height:18px;color:{amber_dot};'
        f'font-size:11px;font-weight:900;">✦</span>'
        f'<strong style="font-size:13.5px;color:{t["accent_dark"]};letter-spacing:0.3px;">'
        f'{html.escape(brand["name"])}</strong>'
        f'<span style="background:{t["accent"]};color:#FFFFFF;font-size:11px;'
        f'font-weight:700;padding:2px 9px;border-radius:999px;letter-spacing:0.4px;">'
        f'{html.escape(col_label)}</span>'
        f'</span>'
        f'<span style="font-size:12px;color:{t["muted"]};">约 {char_count} 字 · {read_mins} 分钟</span>'
        f'</section>'
    )

    article_inner = (
        f'<section style="max-width:677px;margin:0 auto;padding:18px 18px 24px;'
        f'font-family:{FONT_STACK};color:{t["ink"]};background:#FFFFFF;'
        f'box-sizing:border-box;">'
        f'{masthead}'
        f'{summary_card}'
        f'{"".join(html_blocks)}'
        f'{cta_card}'
        f'{footer_html}'
        f'</section>'
    )

    info = {
        "title": title,
        "theme": theme_key,
        "theme_name": t["name"],
        "cover": meta.get("cover", ""),
        "char_count": char_count,
        "read_mins": read_mins,
    }
    return article_inner, info


def build_mobile_preview_doc(article_html: str, info: dict, base_dir: pathlib.Path, t: dict) -> str:
    cover_html = ""
    if info.get("cover"):
        cover_path = (base_dir / info["cover"]).resolve()
        if cover_path.exists():
            cover_html = (
                f'<div style="margin:0 0 14px 0;">'
                f'<img src="{cover_path.as_uri()}" style="width:100%;height:auto;display:block;'
                f'border-radius:8px;border:1px solid #EAECEF;" /></div>'
            )

    brand = load_brand_meta()
    avatar_mini = (
        f'<img src="{brand["avatar_uri"]}" style="width:18px;height:18px;border-radius:50%;'
        f'vertical-align:middle;margin-right:4px;" />'
        if brand["avatar_uri"]
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{html.escape(info["title"])}</title>
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 390px;
    background: #FFFFFF;
    font-family: {FONT_STACK};
    -webkit-font-smoothing: antialiased;
  }}
  .wx-header {{
    padding: 16px 18px 4px;
    background: #FFFFFF;
  }}
  .wx-title {{
    margin: 0 0 10px 0;
    font-size: 22px;
    line-height: 1.38;
    font-weight: 800;
    color: #12161E;
    letter-spacing: 0.2px;
  }}
  .wx-meta {{
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 13px;
    color: #8C95A3;
    margin-bottom: 12px;
  }}
  .wx-author {{
    color: {t["accent"]};
    font-weight: 600;
  }}
</style>
</head>
<body>
  <div class="wx-header">
    <h1 class="wx-title">{html.escape(info["title"])}</h1>
    <div class="wx-meta">
      <span class="wx-author">{avatar_mini}{html.escape(brand["name"])}</span>
      <span>原创实测</span>
      <span>手机端预览 390px</span>
    </div>
    {cover_html}
  </div>
  {article_html}
</body>
</html>"""


def measure_doc_height(chrome: str, html_path: pathlib.Path, width: int = 390) -> int:
    # Render a quick DOM height probe via --dump-dom? Better: use Chrome headless screenshot at tall height or estimate.
    # Actually Chrome headless supports --window-size=390,844 for first-screen and a clean calculated height!
    return 844


def screenshot_mobile(chrome: str, html_path: pathlib.Path, out_png: pathlib.Path, width: int, height: int) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        f"--window-size={width},{height}",
        "--force-device-scale-factor=2",
        "--virtual-time-budget=2500",
        f"--screenshot={out_png.resolve()}",
        html_path.resolve().as_uri(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_png.exists():
        raise RuntimeError(f"Chrome screenshot failed ({res.returncode}): {res.stderr.strip()}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Format wechat.md into inline-CSS WeChat HTML + mobile preview PNG.")
    parser.add_argument("markdown", help="Path to wechat.md")
    parser.add_argument("--out-html", help="Output WeChat-ready HTML path (default: <dir>/wechat.html)")
    parser.add_argument("--theme", choices=list(THEMES.keys()), help="Override visual theme")
    parser.add_argument("--preview", action="store_true", help="Also render 390px mobile first-screen & full previews")
    parser.add_argument("--full-height", type=int, default=2600, help="Height for full-page mobile preview (default: 2600)")
    args = parser.parse_args()

    md_path = pathlib.Path(args.markdown).resolve()
    base_dir = md_path.parent
    raw_md = md_path.read_text(encoding="utf-8")

    # 1. Production WeChat HTML (relative image paths preserved for baoyu-post-to-wechat / API upload)
    article_html, info = convert_markdown_to_wechat(raw_md, base_dir, args.theme, use_file_uri=False)
    out_html = pathlib.Path(args.out_html) if args.out_html else (base_dir / "wechat.html")
    out_html.write_text(article_html, encoding="utf-8")
    print(f"OK HTML: {out_html} (theme={info['theme']}, ~{info['char_count']} chars)")

    # 2. Optional Mobile Preview PNGs (exact 390px iPhone screen @2x)
    if args.preview:
        chrome = find_chrome()
        preview_article_html, info_prev = convert_markdown_to_wechat(raw_md, base_dir, args.theme, use_file_uri=True)
        t = THEMES[info_prev["theme"]]
        doc_html = build_mobile_preview_doc(preview_article_html, info_prev, base_dir, t)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_html = pathlib.Path(tmp) / "preview.html"
            tmp_html.write_text(doc_html, encoding="utf-8")

            first_screen_png = base_dir / "wechat-first-screen.png"
            full_png = base_dir / "wechat-mobile-preview.png"
            screenshot_mobile(chrome, tmp_html, first_screen_png, 390, 844)
            screenshot_mobile(chrome, tmp_html, full_png, 390, args.full_height)
            print(f"OK Preview (First Screen): {first_screen_png}")
            print(f"OK Preview (Full Mobile):  {full_png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
