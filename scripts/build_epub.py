"""NightSignal WeRead-compatible EPUB 3 + EPUB 2 dual-TOC generator.

Reads `docs/issues/<YYYY-MM-DD>.json` and builds a clean, standard EPUB at
`docs/epub/night-signal-<YYYY-MM-DD>.epub` with:
- Uncompressed first-entry `mimetype` (`application/epub+zip`)
- `META-INF/container.xml` -> `OEBPS/content.opf`
- Dual navigation: EPUB 3 `OEBPS/nav.xhtml` + EPUB 2 `OEBPS/toc.ncx`
- Strictly validated UTF-8 XHTML for every chapter & metadata XML
- Theme-agnostic CSS (no hardcoded page background or body text color)
- Crisp generated PNG cover (`OEBPS/cover.png`) + `OEBPS/cover.xhtml`
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent

CATEGORY_SHORT = {
    "playbooks": "玩法",
    "builders": "项目",
    "engineering": "工程",
    "cognition": "认知",
}

CATEGORY_LABELS = {
    "playbooks": "AI 应用与高阶玩法",
    "builders": "爆款项目与变现",
    "engineering": "技术深水区与实战",
    "cognition": "深度认知与思维模型",
}

GENRE_LABELS = {
    "essay": "深度长文",
    "playbook": "实战拆解",
    "digest": "精选摘要",
}

EPUB_CSS = """/* NightSignal WeRead-compatible theme-agnostic stylesheet
 * Strict rules:
 * - Zero hardcoded page background or text hex (inherits active WeRead theme)
 * - Zero translucent or colored background fills on quotes, thesis boxes, code, tables, or chambers
 * - Zero opacity under 1 and zero CJK italic blurring
 * - Solid mid-tone hex borders (#B88645 / #9A8A72) visible across day, parchment, green, and night themes
 */
@charset "UTF-8";

body {
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Serif SC", serif;
  line-height: 1.75;
  margin: 0;
  padding: 0 0.6em;
  word-wrap: break-word;
}

.cover-page {
  text-align: center;
  margin: 0;
  padding: 0;
}

.cover-page img {
  max-width: 100%;
  height: auto;
}

.chapter-kicker {
  font-size: 0.88em;
  color: inherit;
  opacity: 1;
  font-style: normal;
  margin: 0.4em 0 0.5em;
  letter-spacing: 0.03em;
}

h1.chapter-title {
  font-size: 1.55em;
  line-height: 1.38;
  font-weight: 700;
  color: inherit;
  opacity: 1;
  margin: 0.2em 0 0.6em;
}

.chapter-meta {
  font-size: 0.88em;
  color: inherit;
  opacity: 1;
  font-style: normal;
  margin: 0 0 1.2em;
  padding-bottom: 0.75em;
  border-bottom: 1px solid #9A8A72;
}

.thesis-box {
  border-left: 4px solid #B88645;
  border-top: 1px solid #9A8A72;
  border-bottom: 1px solid #9A8A72;
  margin: 1.1em 0 1.45em;
  padding: 0.55em 0 0.55em 0.95em;
  background: transparent;
  color: inherit;
  opacity: 1;
  font-style: normal;
  font-size: 1em;
  font-weight: 400;
  line-height: 1.74;
}

.thesis-box p,
.thesis-box li,
.thesis-box em,
.thesis-box i,
.thesis-box cite,
.thesis-box span,
.thesis-box a {
  color: inherit;
  opacity: 1;
  font-style: normal;
  font-size: 1em;
  font-weight: 400;
}

.thesis-box strong {
  color: inherit;
  opacity: 1;
  font-style: normal;
  font-weight: 700;
}

.thesis-box p:last-child {
  margin-bottom: 0;
}

h2 {
  font-size: 1.24em;
  line-height: 1.42;
  font-weight: 700;
  color: inherit;
  opacity: 1;
  margin: 1.8em 0 0.7em;
  padding-bottom: 0.25em;
  border-bottom: 1px solid #9A8A72;
}

h3 {
  font-size: 1.08em;
  line-height: 1.45;
  font-weight: 700;
  color: inherit;
  opacity: 1;
  margin: 1.4em 0 0.55em;
}

h4 {
  font-size: 1.0em;
  font-weight: 700;
  color: inherit;
  opacity: 1;
  margin: 1.2em 0 0.45em;
}

p {
  margin: 0 0 1.05em;
  text-indent: 0;
  color: inherit;
  opacity: 1;
}

ul, ol {
  margin: 0 0 1.15em;
  padding-left: 1.55em;
}

li {
  margin-bottom: 0.45em;
  color: inherit;
  opacity: 1;
}

em, i, cite, figcaption {
  color: inherit;
  opacity: 1;
  font-style: normal;
}

strong {
  color: inherit;
  opacity: 1;
  font-weight: 700;
}

a {
  color: inherit;
  opacity: 1;
  text-decoration: underline;
}

.ns-quote,
blockquote {
  border-left: 3.5px solid #B88645;
  margin: 1.1em 0;
  padding: 0.25em 0 0.25em 0.95em;
  background: transparent;
  color: inherit;
  opacity: 1;
  font-style: normal;
  font-size: 1em;
  font-weight: 400;
}

.ns-quote p,
.ns-quote li,
.ns-quote em,
.ns-quote i,
.ns-quote cite,
.ns-quote span,
.ns-quote a,
blockquote p,
blockquote li,
blockquote em,
blockquote i,
blockquote cite,
blockquote span,
blockquote a {
  color: inherit;
  opacity: 1;
  font-style: normal;
  font-size: 1em;
  font-weight: 400;
}

.ns-quote strong,
blockquote strong {
  color: inherit;
  opacity: 1;
  font-style: normal;
  font-weight: 700;
}

.ns-quote p:last-child,
blockquote p:last-child {
  margin-bottom: 0;
}

code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.88em;
  padding: 0.04em 0.26em;
  background: transparent;
  color: inherit;
  opacity: 1;
  border: 1px solid #9A8A72;
  border-radius: 3px;
}

pre {
  margin: 1.15em 0;
  padding: 0.72em 0.9em;
  background: transparent;
  color: inherit;
  opacity: 1;
  border: 1px solid #9A8A72;
  border-left: 3.5px solid #B88645;
  border-radius: 3px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.84em;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}

pre code {
  background: transparent;
  color: inherit;
  opacity: 1;
  border: 0;
  padding: 0;
  font-size: inherit;
}

table {
  width: 100%;
  border-collapse: collapse;
  margin: 1.15em 0;
  font-size: 0.9em;
  background: transparent;
  color: inherit;
  opacity: 1;
}

th, td {
  border: 1px solid #9A8A72;
  padding: 0.45em 0.6em;
  text-align: left;
  vertical-align: top;
  background: transparent;
  color: inherit;
  opacity: 1;
}

th {
  font-weight: 700;
}

hr {
  border: 0;
  border-top: 1px solid #9A8A72;
  margin: 1.6em 0;
}

.chamber {
  margin-top: 1.8em;
  padding: 0.75em 0 0.75em 0.95em;
  border-left: 3.5px solid #B88645;
  border-top: 1px solid #9A8A72;
  background: transparent;
  color: inherit;
  opacity: 1;
}

.chamber-label {
  font-size: 0.92em;
  font-weight: 700;
  letter-spacing: 0.05em;
  margin: 0 0 0.6em;
  color: inherit;
  opacity: 1;
}

.origin-footer {
  margin-top: 2em;
  padding-top: 0.85em;
  border-top: 1px solid #9A8A72;
  font-size: 0.88em;
  color: inherit;
  opacity: 1;
  word-break: break-all;
}

.nav-list {
  list-style: none;
  padding-left: 0;
}

.nav-list li {
  margin-bottom: 0.6em;
  line-height: 1.5;
}
"""


def xml_escape(text: str) -> str:
    """Escape XML special characters and strip illegal XML 1.0 control chars."""
    s = str(text or "")
    # Remove XML 1.0 disallowed control chars
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def safe_url(raw: str) -> str:
    s = str(raw or "").strip()
    if re.match(r"^https?://[^\s\"'<>]+$", s, flags=re.IGNORECASE):
        return xml_escape(s)
    return ""


def render_inline_xhtml(raw_text: str) -> str:
    code_tokens: list[str] = []
    text = xml_escape(raw_text)

    def _stash_code(m: re.Match[str]) -> str:
        idx = len(code_tokens)
        code_tokens.append(f"<code>{m.group(1)}</code>")
        return f"\u0000CODE{idx}\u0000"

    text = re.sub(r"`([^`\n]+)`", _stash_code, text)

    def _link(m: re.Match[str]) -> str:
        label = m.group(1)
        url_raw = m.group(2).replace("&amp;", "&")
        clean = safe_url(url_raw)
        if not clean:
            return label
        return f'<a href="{clean}">{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", _link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)

    for idx, tok in enumerate(code_tokens):
        text = text.replace(f"\u0000CODE{idx}\u0000", tok)
    return text


def markdown_to_xhtml(markdown_text: str) -> str:
    src = str(markdown_text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = src.split("\n")
    parts: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        trimmed = line.strip()
        if not trimmed:
            i += 1
            continue

        # Fenced code block
        fm = re.match(r"^\s*(`{3,})([a-zA-Z0-9_+#.-]*)\s*$", line)
        if fm:
            fence = fm.group(1)
            code_lines: list[str] = []
            i += 1
            end_re = re.compile(rf"^\s*{re.escape(fence)}\s*$")
            while i < n and not end_re.match(lines[i]):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            parts.append(f"<pre><code>{xml_escape('\n'.join(code_lines))}</code></pre>")
            continue

        # Horizontal rule
        if re.match(r"^(?:---+|\*\*\*+|___+)$", trimmed):
            parts.append("<hr/>")
            i += 1
            continue

        # Heading
        hm = re.match(r"^(#{1,4})\s+(.+)$", line)
        if hm:
            lvl = min(4, max(2, len(hm.group(1))))
            parts.append(f"<h{lvl}>{render_inline_xhtml(hm.group(2).strip())}</h{lvl}>")
            i += 1
            continue

        # Markdown table
        if (
            "|" in line
            and i + 1 < n
            and re.match(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$", lines[i + 1])
        ):
            def _parse_row(r: str) -> list[str]:
                s = r.strip()
                if s.startswith("|"):
                    s = s[1:]
                if s.endswith("|"):
                    s = s[:-1]
                return [c.strip() for c in s.split("|")]

            headers = _parse_row(line)
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_parse_row(lines[i]))
                i += 1
            thead = "<thead><tr>" + "".join(f"<th>{render_inline_xhtml(h)}</th>" for h in headers) + "</tr></thead>"
            tbody_rows: list[str] = []
            for r in rows:
                cells = r[: len(headers)] + [""] * max(0, len(headers) - len(r))
                tbody_rows.append("<tr>" + "".join(f"<td>{render_inline_xhtml(c)}</td>" for c in cells) + "</tr>")
            tbody = "<tbody>" + "".join(tbody_rows) + "</tbody>"
            parts.append(f"<table>{thead}{tbody}</table>")
            continue

        # Blockquote -> render as semantic <div class="ns-quote"> to bypass WeRead native blockquote dimming
        if re.match(r"^\s*>\s?", line):
            qlines: list[str] = []
            while i < n and re.match(r"^\s*>\s?", lines[i]):
                qlines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            paras = re.split(r"\n{2,}", "\n".join(qlines))
            inner = "".join(
                f"<p>{render_inline_xhtml(' '.join(p.splitlines()).strip())}</p>"
                for p in paras
                if p.strip()
            )
            parts.append(f'<div class="ns-quote">{inner}</div>')
            continue

        # Unordered list
        if re.match(r"^\s*[-*+]\s+", line):
            items: list[str] = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip())
                i += 1
            parts.append("<ul>" + "".join(f"<li>{render_inline_xhtml(it)}</li>" for it in items) + "</ul>")
            continue

        # Ordered list
        if re.match(r"^\s*\d+\.\s+", line):
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]).strip())
                i += 1
            parts.append("<ol>" + "".join(f"<li>{render_inline_xhtml(it)}</li>" for it in items) + "</ol>")
            continue

        # Paragraph
        plines: list[str] = []
        while (
            i < n
            and lines[i].strip()
            and not re.match(r"^\s*(?:`{3,}|#{1,4}\s+|>\s?|[-*+]\s+|\d+\.\s+|---+|\*\*\*+|___+)", lines[i])
        ):
            plines.append(lines[i].strip())
            i += 1
        parts.append(f"<p>{render_inline_xhtml(' '.join(plines))}</p>")

    return "\n".join(parts)


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path_str in candidates:
        p = Path(path_str)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def generate_cover_png(
    date_str: str,
    article_count: int,
    total_read_min: int,
    deep_count: int | None = None,
    digest_count: int = 0,
) -> bytes:
    """Render a crisp 1000x1400 warm-ink editorial cover PNG."""
    w, h = 1000, 1400
    bg = (20, 19, 18)          # #141312 warm ink
    card = (29, 28, 26)        # #1D1C1A
    border = (78, 69, 56)      # subtle warm bronze line
    gold = (196, 149, 90)      # #C4955A
    sage = (126, 156, 130)     # #7E9C82
    cream = (227, 220, 203)    # #E3DCCB
    muted = (155, 147, 134)    # soft muted warm gray

    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)

    # Subtle outer frame & inner bookplate
    draw.rectangle([52, 52, w - 52, h - 52], outline=border, width=2)
    draw.rectangle([72, 72, w - 72, h - 72], fill=card, outline=(52, 47, 41), width=1)

    # Top accent rule
    draw.rectangle([120, 150, 260, 156], fill=gold)

    sans_bold_paths = [
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    ]
    sans_reg_paths = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    ]
    serif_paths = [
        r"C:\Windows\Fonts\georgiab.ttf",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simsun.ttc",
    ]

    f_kicker = _load_font(sans_reg_paths, 30)
    f_brand = _load_font(serif_paths, 96)
    f_sub = _load_font(sans_bold_paths, 44)
    f_date = _load_font(serif_paths, 74)
    f_count = _load_font(sans_bold_paths, 40)
    f_meta = _load_font(sans_reg_paths, 30)
    f_foot = _load_font(sans_reg_paths, 26)

    draw.text((120, 190), "DEEP CHINESE READING EDITION", font=f_kicker, fill=gold)
    draw.text((120, 265), "NightSignal", font=f_brand, fill=cream)
    draw.text((120, 400), "纯中文深度 AI 与认知特刊", font=f_sub, fill=cream)

    # Mid divider
    draw.line([(120, 520), (w - 120, 520)], fill=border, width=2)

    # Date & count centerpiece
    draw.text((120, 585), date_str, font=f_date, fill=gold)
    if digest_count > 0:
        dc = deep_count if deep_count is not None else max(0, article_count - digest_count)
        count_line = f"{dc} 篇深度 + {digest_count} 篇精选摘要 · 约 {total_read_min} 分钟"
    else:
        count_line = f"精选 {article_count} 篇深度长文 · 约 {total_read_min} 分钟慢读"
    draw.text((120, 695), count_line, font=f_count, fill=cream)

    # Four pillars list
    pillars = [
        ("玩法", "AI 应用与高阶工作流实战"),
        ("项目", "爆款开源项目与独立创造复盘"),
        ("工程", "技术深水区与一线系统实践"),
        ("认知", "思维模型、判断力与长期复利"),
    ]
    y = 830
    for tag, desc in pillars:
        draw.rounded_rectangle([120, y, 224, y + 48], radius=8, outline=sage, width=2)
        draw.text((142, y + 6), tag, font=f_meta, fill=sage)
        draw.text((252, y + 6), desc, font=f_meta, fill=muted)
        y += 76

    # Bottom footer
    draw.line([(120, 1190), (w - 120, 1190)], fill=border, width=1)
    draw.text((120, 1225), "安静慢读 · 拒绝噪音 · 适配微信读书", font=f_foot, fill=muted)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def build_cover_xhtml(
    issue_title: str,
    date_str: str,
    editor_note: str,
    article_count: int,
    deep_count: int | None = None,
    digest_count: int = 0,
) -> str:
    if digest_count > 0:
        dc = deep_count if deep_count is not None else max(0, article_count - digest_count)
        meta_desc = f"期次日期：{xml_escape(date_str)} · 共 {article_count} 篇（{dc} 篇深度长文 + {digest_count} 篇精选摘要）"
    else:
        meta_desc = f"期次日期：{xml_escape(date_str)} · 共 {article_count} 篇纯中文深度长文"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN" lang="zh-CN">
<head>
  <meta charset="UTF-8"/>
  <title>{xml_escape(issue_title)}</title>
  <link rel="stylesheet" type="text/css" href="style.css"/>
</head>
<body>
  <div class="cover-page">
    <p><img src="cover.png" alt="{xml_escape(issue_title)}"/></p>
  </div>
  <h1>{xml_escape(issue_title)}</h1>
  <p class="chapter-meta">{meta_desc}</p>
  <div class="thesis-box"><p>{xml_escape(editor_note)}</p></div>
</body>
</html>
"""


def build_chapter_xhtml(art: dict[str, Any], idx: int) -> str:
    cat = art.get("category") or "engineering"
    cat_label = CATEGORY_LABELS.get(cat, cat)
    genre = art.get("genre") or "essay"
    genre_label = GENRE_LABELS.get(genre, genre)
    title_zh = art.get("title_zh") or f"第 {idx:02d} 篇"
    source_label = art.get("source_label") or ""
    author = art.get("author") or ""
    pub = art.get("published_at") or ""
    read_min = art.get("read_min") or 8
    word_count = art.get("word_count_zh") or 0
    thesis_zh = art.get("thesis_zh") or ""

    read_mode = "速读" if genre == "digest" else "慢读"
    meta_parts = [
        f"作者：{author}" if author else "",
        f"发布：{pub}" if pub else "",
        f"约 {word_count} 字 · {read_min} 分钟{read_mode}",
    ]
    meta_line = " · ".join(p for p in meta_parts if p)

    body_xhtml = markdown_to_xhtml(art.get("body_md") or "")

    comm_html = ""
    comm_md = (art.get("community_md") or "").strip()
    if comm_md:
        comm_body = markdown_to_xhtml(comm_md)
        disc_links = [u for u in (art.get("discussion_urls") or []) if safe_url(u)]
        links_xhtml = ""
        if disc_links:
            items = " ".join(
                f'<a href="{safe_url(u)}">原社区讨论 #{i}</a>' for i, u in enumerate(disc_links, 1)
            )
            links_xhtml = f"<p>延伸讨论：{items}</p>"
        comm_html = (
            '<section class="chamber">'
            '<p class="chamber-label">海外老手实测交锋</p>'
            f"{comm_body}{links_xhtml}"
            "</section>"
        )

    refl_html = ""
    refl_md = (art.get("reflection_md") or "").strip()
    if refl_md:
        refl_html = (
            '<section class="chamber">'
            '<p class="chamber-label">读后沉淀与行动启发</p>'
            f"{markdown_to_xhtml(refl_md)}"
            "</section>"
        )

    origin_url = safe_url(art.get("url") or "")
    origin_html = ""
    if origin_url:
        origin_html = (
            '<div class="origin-footer">'
            f'<p>英文原文出处：<a href="{origin_url}">{origin_url}</a></p>'
            "</div>"
        )

    kicker = f"{idx:02d} · {cat_label} · {genre_label}" + (f" · {source_label}" if source_label else "")

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN" lang="zh-CN">
<head>
  <meta charset="UTF-8"/>
  <title>{xml_escape(title_zh)}</title>
  <link rel="stylesheet" type="text/css" href="style.css"/>
</head>
<body>
  <p class="chapter-kicker">{xml_escape(kicker)}</p>
  <h1 class="chapter-title">{xml_escape(title_zh)}</h1>
  <p class="chapter-meta">{xml_escape(meta_line)}</p>
  <div class="thesis-box"><p>{xml_escape(thesis_zh)}</p></div>
  <div class="chapter-body">
{body_xhtml}
  </div>
  {comm_html}
  {refl_html}
  {origin_html}
</body>
</html>
"""


def build_nav_xhtml(book_title: str, chapters: list[tuple[str, str]]) -> str:
    items = "\n".join(
        f'      <li><a href="{xml_escape(href)}">{xml_escape(label)}</a></li>'
        for href, label in chapters
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN" lang="zh-CN">
<head>
  <meta charset="UTF-8"/>
  <title>目录 · {xml_escape(book_title)}</title>
  <link rel="stylesheet" type="text/css" href="style.css"/>
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>本期目录</h1>
    <ol class="nav-list">
      <li><a href="cover.xhtml">封面与卷首语</a></li>
{items}
    </ol>
  </nav>
</body>
</html>
"""


def build_toc_ncx(book_id: str, book_title: str, chapters: list[tuple[str, str]]) -> str:
    nav_points = [
        '    <navPoint id="navpoint-cover" playOrder="1">\n'
        '      <navLabel><text>封面与卷首语</text></navLabel>\n'
        '      <content src="cover.xhtml"/>\n'
        '    </navPoint>'
    ]
    for order, (href, label) in enumerate(chapters, start=2):
        nav_points.append(
            f'    <navPoint id="navpoint-{order}" playOrder="{order}">\n'
            f'      <navLabel><text>{xml_escape(label)}</text></navLabel>\n'
            f'      <content src="{xml_escape(href)}"/>\n'
            '    </navPoint>'
        )
    points_xml = "\n".join(nav_points)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="{xml_escape(book_id)}"/>
    <meta name="dtb:depth" content="1"/>
    <meta name="dtb:totalPageCount" content="0"/>
    <meta name="dtb:maxPageNumber" content="0"/>
  </head>
  <docTitle><text>{xml_escape(book_title)}</text></docTitle>
  <docAuthor><text>NightSignal</text></docAuthor>
  <navMap>
{points_xml}
  </navMap>
</ncx>
"""


def build_content_opf(
    book_id: str,
    book_title: str,
    date_str: str,
    chapter_files: list[str],
) -> str:
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_items = [
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '    <item id="style" href="style.css" media-type="text/css"/>',
        '    <item id="cover-image" href="cover.png" media-type="image/png" properties="cover-image"/>',
        '    <item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine_items = [
        '    <itemref idref="cover"/>',
        '    <itemref idref="nav"/>',
    ]
    for idx, fname in enumerate(chapter_files, start=1):
        cid = f"chap-{idx:02d}"
        manifest_items.append(
            f'    <item id="{cid}" href="{xml_escape(fname)}" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'    <itemref idref="{cid}"/>')

    manifest_xml = "\n".join(manifest_items)
    spine_xml = "\n".join(spine_items)

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="zh-CN">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">{xml_escape(book_id)}</dc:identifier>
    <dc:title>{xml_escape(book_title)}</dc:title>
    <dc:creator>NightSignal</dc:creator>
    <dc:language>zh-CN</dc:language>
    <dc:date>{xml_escape(date_str)}</dc:date>
    <dc:publisher>NightSignal Editorial</dc:publisher>
    <meta property="dcterms:modified">{modified}</meta>
    <meta name="cover" content="cover-image"/>
  </metadata>
  <manifest>
{manifest_xml}
  </manifest>
  <spine toc="ncx">
{spine_xml}
  </spine>
</package>
"""


CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def validate_xml_strict(name: str, xml_str: str) -> None:
    try:
        ET.fromstring(xml_str.encode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError(f"Invalid XML in {name}: {exc}") from exc


def build_epub_for_issue(issue_json_path: Path, output_epub_path: Path) -> dict[str, Any]:
    issue = json.loads(issue_json_path.read_text(encoding="utf-8"))
    date_str = str(issue.get("date") or issue_json_path.stem)
    articles = issue.get("articles") or []
    article_count = len(articles)
    digest_count = sum(1 for a in articles if a.get("genre") == "digest")
    deep_count = article_count - digest_count
    total_read_min = int(issue.get("total_read_min") or sum(int(a.get("read_min") or 8) for a in articles))
    editor_note = str(issue.get("editor_note") or "")

    book_title = f"NightSignal 深度特刊 · {date_str}（{article_count}篇）"
    book_id = f"urn:nightsignal:issue:{date_str}"

    cover_png = generate_cover_png(date_str, article_count, total_read_min, deep_count=deep_count, digest_count=digest_count)
    cover_xhtml = build_cover_xhtml(
        book_title,
        date_str,
        editor_note,
        article_count,
        deep_count=deep_count,
        digest_count=digest_count,
    )
    validate_xml_strict("OEBPS/cover.xhtml", cover_xhtml)
    validate_xml_strict("META-INF/container.xml", CONTAINER_XML)

    chapter_files: list[str] = []
    toc_entries: list[tuple[str, str]] = []
    chapter_xmls: list[tuple[str, str]] = []

    for idx, art in enumerate(articles, start=1):
        fname = f"chap_{idx:02d}.xhtml"
        cat_short = CATEGORY_SHORT.get(art.get("category") or "", "精选")
        title_zh = art.get("title_zh") or f"第 {idx:02d} 篇"
        if art.get("genre") == "digest":
            toc_label = f"[{cat_short}·摘要] {idx:02d}. {title_zh}"
        else:
            toc_label = f"[{cat_short}] {idx:02d}. {title_zh}"
        xhtml = build_chapter_xhtml(art, idx)
        validate_xml_strict(f"OEBPS/{fname}", xhtml)
        chapter_files.append(fname)
        toc_entries.append((fname, toc_label))
        chapter_xmls.append((fname, xhtml))

    nav_xhtml = build_nav_xhtml(book_title, toc_entries)
    toc_ncx = build_toc_ncx(book_id, book_title, toc_entries)
    content_opf = build_content_opf(book_id, book_title, date_str, chapter_files)

    validate_xml_strict("OEBPS/nav.xhtml", nav_xhtml)
    validate_xml_strict("OEBPS/toc.ncx", toc_ncx)
    validate_xml_strict("OEBPS/content.opf", content_opf)

    output_epub_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_epub_path.with_name(f"{output_epub_path.name}.{os.getpid()}.tmp")

    with zipfile.ZipFile(tmp_path, "w") as zf:
        # 1. mimetype MUST be the first entry and MUST be stored uncompressed (no newline)
        mime_info = zipfile.ZipInfo("mimetype")
        mime_info.compress_type = zipfile.ZIP_STORED
        zf.writestr(mime_info, b"application/epub+zip")

        # 2. Container & package files
        zf.writestr("META-INF/container.xml", CONTAINER_XML.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", toc_ncx.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/style.css", EPUB_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/cover.png", cover_png, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/cover.xhtml", cover_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

        # 3. Article chapters
        for fname, xhtml in chapter_xmls:
            zf.writestr(f"OEBPS/{fname}", xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

    os.replace(tmp_path, output_epub_path)
    size_bytes = output_epub_path.stat().st_size
    return {
        "date": date_str,
        "epub_path": str(output_epub_path),
        "chapters": article_count,
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024, 1),
    }


def main() -> int:
    p = argparse.ArgumentParser(description="Build WeRead-compatible EPUB(s) for NightSignal issues")
    p.add_argument("--docs", default="docs", help="Docs directory")
    p.add_argument("--date", default="", help="Specific YYYY-MM-DD issue to build (default: all issues)")
    p.add_argument("--issue-json", default="", help="Standalone offline issue JSON input path")
    p.add_argument("--output", default="", help="Standalone offline EPUB output path (used with --issue-json)")
    args = p.parse_args()

    if args.issue_json:
        issue_path = Path(args.issue_json)
        if not issue_path.is_absolute():
            issue_path = ROOT_DIR / issue_path
        if not issue_path.exists():
            print(f"Missing issue file: {issue_path}", file=sys.stderr)
            return 1
        if args.output:
            out_path = Path(args.output)
            if not out_path.is_absolute():
                out_path = ROOT_DIR / out_path
        else:
            out_path = issue_path.with_name(f"night-signal-{issue_path.stem}.epub")
        info = build_epub_for_issue(issue_path, out_path)
        print(
            f"[EPUB OK] {info['date']} -> {out_path} "
            f"({info['chapters']} chapters, {info['size_kb']} KB)"
        )
        return 0

    docs_dir = Path(args.docs)
    if not docs_dir.is_absolute():
        docs_dir = ROOT_DIR / docs_dir

    issues_dir = docs_dir / "issues"
    epub_dir = docs_dir / "epub"

    if args.date:
        targets = [issues_dir / f"{args.date}.json"]
    else:
        targets = sorted(
            p for p in issues_dir.glob("*.json") if re.match(r"^\d{4}-\d{2}-\d{2}\.json$", p.name)
        )

    if not targets:
        print("No issue JSON files found.", file=sys.stderr)
        return 1

    for issue_path in targets:
        if not issue_path.exists():
            print(f"Missing issue file: {issue_path}", file=sys.stderr)
            return 1
        out_path = epub_dir / f"night-signal-{issue_path.stem}.epub"
        info = build_epub_for_issue(issue_path, out_path)
        print(
            f"[EPUB OK] {info['date']} -> {out_path.relative_to(ROOT_DIR)} "
            f"({info['chapters']} chapters, {info['size_kb']} KB)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
