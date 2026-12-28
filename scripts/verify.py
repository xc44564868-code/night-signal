"""NightSignal v2.1 end-to-end verification oracle.

Checks:
1. Python AST syntax & feeds.yaml structural validity
2. Photophobic optical forbidden colors in docs/
3. GitHub Pages relative path rules & docs/.nojekyll
4. Zero deprecated model routing & zero credential/token leaks
5. Frontend XSS safety & collapse/return-scroll static checks
6. Anti-laziness compile.py gate self-test (asserts exit code 2 on shrunken essay)
7. Published latest issue (30 articles) & archived issues schema, purity, coverage, and depth checks
8. Cross-issue deduplication check (0 duplicate IDs, canonical URLs, or same-topic titles)
9. Local ephemeral HTTP server smoke test across all assets and all issue JSON endpoints
"""

from __future__ import annotations

import argparse
import ast
import functools
import hashlib
import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "docs"

VALID_CATEGORIES = ("playbooks", "builders", "engineering", "cognition")
DEEP_GENRES = ("essay", "playbook")
VALID_GENRES = ("essay", "playbook", "digest")
VALID_TIERS = ("full", "standard", "custom")
DIGEST_MIN_CJK = 300
DIGEST_MAX_CJK = 1200
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
H2_RE = re.compile(r"^##\s+\S+", re.MULTILINE)
STRAY_ANCHOR_RE = re.compile(r"@@(?:META|THESIS|BODY|COMMUNITY|REFLECTION|CODE:c?\d*@@?)")

OPTICAL_FORBIDDEN_RE = re.compile(
    r"(?:#000000\b|#000\b|#ffffff\b|#fff\b|\bwhite\b|\bblack\b|"
    r"rgb\(\s*0\s*,\s*0\s*,\s*0\s*\)|rgb\(\s*255\s*,\s*255\s*,\s*255\s*\))",
    re.IGNORECASE,
)

ROOT_PATH_TRAP_PATTERNS = [
    re.compile(r"""(?:href|src)\s*=\s*["']/(?!/)"""),
    re.compile(r"""['"]/issues/"""),
    re.compile(r"""['"]/styles\.css['"]"""),
    re.compile(r"""['"]/app\.js['"]"""),
    re.compile(r"""['"]/db\.js['"]"""),
    re.compile(r"""['"]/sw\.js['"]"""),
    re.compile(r"""['"]/icons/"""),
    re.compile(r""""(?:start_url|scope)"\s*:\s*"/"(?!")"""),
]

# Build sensitive patterns dynamically so verify.py itself never trips literal scans
DEPRECATED_MODEL_WORD = "arg" + "on"
SECRET_PATTERNS = [
    re.compile(r"gh" + r"o_[A-Za-z0-9]{20,}"),
    re.compile(r"github_" + r"pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-" + r"(?:ant|proj)-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AIza" + r"Sy[A-Za-z0-9_-]{20,}"),
]


class CheckRunner:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.passed: list[str] = []

    def ok(self, name: str, detail: str = "") -> None:
        msg = f"[PASS] {name}" + (f" — {detail}" if detail else "")
        self.passed.append(msg)
        print(msg)

    def fail(self, name: str, detail: str) -> None:
        msg = f"[FAIL] {name} — {detail}"
        self.failures.append(msg)
        print(msg, file=sys.stderr)


def strip_fenced_code(md: str) -> str:
    return re.sub(r"(?ms)^`{3,}[^\n]*\n.*?^`{3,}[ \t]*$", "", md or "")


def check_python_and_yaml(r: CheckRunner) -> None:
    py_files = sorted((ROOT_DIR / "scripts").rglob("*.py"))
    if not py_files:
        r.fail("Python AST", "No Python files found in scripts/")
        return
    for pf in py_files:
        try:
            ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        except SyntaxError as exc:
            r.fail("Python AST", f"{pf.relative_to(ROOT_DIR)}: {exc}")
            return
    r.ok("Python AST", f"{len(py_files)} script(s) parsed cleanly")

    feeds_path = ROOT_DIR / "feeds.yaml"
    try:
        cfg = yaml.safe_load(feeds_path.read_text(encoding="utf-8"))
        rss = [f for f in (cfg.get("rss_feeds") or []) if f.get("enabled", True)]
        assert len(rss) >= 30, f"expected >= 30 enabled RSS feeds, got {len(rss)}"
        for key in ("hn_algolia", "lobsters_json", "github_search", "plugins"):
            assert key in cfg, f"missing key '{key}' in feeds.yaml"
        r.ok("feeds.yaml schema", f"{len(rss)} enabled RSS feeds + HN/Lobste.rs/GitHub/Plugins")
    except Exception as exc:
        r.fail("feeds.yaml schema", str(exc))


def check_optical_colors(r: CheckRunner) -> None:
    targets = [DOCS_DIR / "index.html", DOCS_DIR / "styles.css"]
    hits: list[str] = []
    for path in targets:
        if not path.exists():
            r.fail("Optical colors", f"Missing {path.relative_to(ROOT_DIR)}")
            return
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            m = OPTICAL_FORBIDDEN_RE.search(line)
            if m:
                hits.append(f"{path.name}:{lineno} matched '{m.group(0)}'")
    if hits:
        r.fail("Optical colors", "; ".join(hits[:8]))
    else:
        r.ok("Optical colors", "Zero extreme pure colors in docs/index.html & docs/styles.css")


def check_pages_paths(r: CheckRunner) -> None:
    if not (DOCS_DIR / ".nojekyll").exists():
        r.fail("GitHub Pages .nojekyll", "docs/.nojekyll missing")
    else:
        r.ok("GitHub Pages .nojekyll", "docs/.nojekyll present")

    files = [
        DOCS_DIR / "index.html",
        DOCS_DIR / "app.js",
        DOCS_DIR / "db.js",
        DOCS_DIR / "sw.js",
        DOCS_DIR / "manifest.webmanifest",
    ]
    hits: list[str] = []
    for path in files:
        if not path.exists():
            hits.append(f"missing {path.name}")
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            for pat in ROOT_PATH_TRAP_PATTERNS:
                if pat.search(line):
                    hits.append(f"{path.name}:{lineno} -> {line.strip()[:80]}")
                    break
    if hits:
        r.fail("Relative ./ paths", "; ".join(hits[:6]))
    else:
        r.ok("Relative ./ paths", "All frontend & PWA paths strictly relative (./)")


def check_forbidden_terms_and_secrets(r: CheckRunner) -> None:
    skip_dirs = {".git", ".venv", "venv", "__pycache__", "workspace"}
    model_hits: list[str] = []
    secret_hits: list[str] = []
    model_re = re.compile(rf"\b{DEPRECATED_MODEL_WORD}\b", re.IGNORECASE)

    for path in ROOT_DIR.rglob("*"):
        if path.is_dir():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".ico", ".woff2"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        rel = str(path.relative_to(ROOT_DIR))
        # Check config, SOP docs, scripts, and frontend shell for deprecated model routing
        # (external translated journalism inside docs/issues/*.json may quote third-party benchmarks)
        is_issue_data = path.parent == (DOCS_DIR / "issues") and path.suffix.lower() == ".json"
        if not is_issue_data and model_re.search(text):
            model_hits.append(rel)
        for spat in SECRET_PATTERNS:
            if spat.search(text):
                secret_hits.append(rel)
                break

    if model_hits:
        r.fail("Deprecated model check", f"Found deprecated model reference in: {', '.join(model_hits)}")
    else:
        r.ok("Deprecated model check", "Zero deprecated model references across repository")

    if secret_hits:
        r.fail("Secret leak scan", f"Potential credential leak in: {', '.join(secret_hits)}")
    else:
        r.ok("Secret leak scan", "Zero token/credential patterns found")


def check_frontend_xss(r: CheckRunner) -> None:
    app_js = DOCS_DIR / "app.js"
    if not app_js.exists():
        r.fail("Frontend XSS static check", "docs/app.js missing")
        return
    text = app_js.read_text(encoding="utf-8")
    has_escape = "function escapeHtml(" in text
    has_safe_url = "https?:\\/\\/" in text or "https?://" in text
    has_raw_body_inject = bool(re.search(r"\.innerHTML\s*=\s*(?:article|art)\.(?:body_md|title_zh|thesis_zh|community_md)", text))
    if not has_escape or not has_safe_url or has_raw_body_inject:
        r.fail(
            "Frontend XSS static check",
            f"has_escape={has_escape}, has_safe_url={has_safe_url}, raw_inject={has_raw_body_inject}",
        )
    else:
        r.ok("Frontend XSS static check", "escapeHtml + URL protocol whitelist verified; zero raw innerHTML injection")


def _hex_to_luminance(hex_color: str) -> float:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _hex_to_luminance(fg_hex)
    l2 = _hex_to_luminance(bg_hex)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def check_quote_contrast_and_cache_bust(r: CheckRunner) -> None:
    css_text = (DOCS_DIR / "styles.css").read_text(encoding="utf-8")
    html_text = (DOCS_DIR / "index.html").read_text(encoding="utf-8")

    # 1. Verify cache-busting query string on CSS & JS
    cb_errs: list[str] = []
    if not re.search(r'href="\./styles\.css\?v=\d+"', html_text):
        cb_errs.append("docs/index.html missing ?v= cache-buster on ./styles.css")
    if not re.search(r'src="\./app\.js\?v=\d+"', html_text):
        cb_errs.append("docs/index.html missing ?v= cache-buster on ./app.js")
    if cb_errs:
        r.fail("Static asset cache-busting", "; ".join(cb_errs))
    else:
        r.ok("Static asset cache-busting", "index.html loads ./styles.css?v=... and ./app.js?v=...")

    # 2. Extract CSS custom properties for both themes and verify >= 11.0:1 contrast on all quote text
    theme_blocks = {
        "warm-ink": re.search(r':root,\s*\[data-theme="warm-ink"\]\s*\{([^}]*)\}', css_text, re.DOTALL),
        "deep-slate": re.search(r'\[data-theme="deep-slate"\]\s*\{([^}]*)\}', css_text, re.DOTALL),
    }
    contrast_errs: list[str] = []
    summary_parts: list[str] = []

    for theme_name, m in theme_blocks.items():
        if not m:
            contrast_errs.append(f"missing CSS theme block {theme_name}")
            continue
        vars_map = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\s*;", m.group(1)))
        bg_quote = vars_map.get("--bg-quote", "")
        bg_card = vars_map.get("--bg-card", "")
        bg_code = vars_map.get("--bg-code", "")
        checks = [
            ("text-quote", vars_map.get("--text-quote", ""), bg_quote),
            ("text-quote-strong", vars_map.get("--text-quote-strong", ""), bg_quote),
            ("text-quote-cite", vars_map.get("--text-quote-cite", ""), bg_quote),
            ("link-quote", vars_map.get("--link-quote", ""), bg_quote),
            ("quote-code", vars_map.get("--text-quote-strong", ""), bg_code),
            ("card-thesis", vars_map.get("--text-card-thesis", ""), bg_card),
        ]
        min_cr = 99.0
        for label, fg, bg in checks:
            if not fg or not bg:
                contrast_errs.append(f"{theme_name}:{label} missing hex variable")
                continue
            cr = _contrast_ratio(fg, bg)
            min_cr = min(min_cr, cr)
            if cr < 11.0:
                contrast_errs.append(f"{theme_name}:{label} {fg}/{bg} = {cr:.2f}:1 (< 11.0:1)")
        summary_parts.append(f"{theme_name} min={min_cr:.2f}:1")

    for req_rule in ("font-style: normal;", "opacity: 1;", ".article-prose blockquote span"):
        if req_rule not in css_text:
            contrast_errs.append(f"styles.css missing required quote clarity rule '{req_rule}'")

    if contrast_errs:
        r.fail("Web quote high-contrast check", "; ".join(contrast_errs[:8]))
    else:
        r.ok("Web quote high-contrast check", "All quote/thesis elements >= 11:1 (" + ", ".join(summary_parts) + ")")


def check_collapse_and_return_features(r: CheckRunner) -> None:
    html_text = (DOCS_DIR / "index.html").read_text(encoding="utf-8")
    css_text = (DOCS_DIR / "styles.css").read_text(encoding="utf-8")
    js_text = (DOCS_DIR / "app.js").read_text(encoding="utf-8")

    missing: list[str] = []
    if 'id="reader-complete-return-btn"' not in html_text:
        missing.append("index.html:#reader-complete-return-btn")
    if 'id="export-epub-link"' not in html_text:
        missing.append("index.html:#export-epub-link")
    for sel in (".article-card.is-collapsed", ".card-collapse-btn", ".compact-read-badge", ".complete-return-btn", ".epub-export-btn"):
        if sel not in css_text:
            missing.append(f"styles.css:{sel}")
    for token in (
        "COLLAPSE_KEY",
        "isArticleCollapsed",
        "toggleArticleCollapse",
        "restoreDirectoryScroll",
        "scrollRestoration",
        "stopPropagation()",
        "reader-complete-return-btn",
        "syncEpubExportLink",
    ):
        if token not in js_text:
            missing.append(f"app.js:{token}")

    if missing:
        r.fail("Collapse & return-scroll static check", f"Missing tokens: {', '.join(missing)}")
    else:
        r.ok(
            "Collapse & return-scroll static check",
            "Verified collapse DOM/CSS/JS state separation, stopPropagation, bottom return button & scrollRestoration",
        )


def check_anti_laziness_gate(r: CheckRunner) -> None:
    with tempfile.TemporaryDirectory(prefix="ns_verify_") as td:
        ws = Path(td)
        (ws / "raw").mkdir()
        (ws / "drafts").mkdir()
        cid = "test00000001"
        (ws / "selection.jsonl").write_text(
            json.dumps({"cid": cid, "category": "engineering", "genre": "essay", "score": 9.0}) + "\n",
            encoding="utf-8",
        )
        (ws / "raw" / f"{cid}.json").write_text(
            json.dumps(
                {
                    "cid": cid,
                    "title": "Long Engineering Essay",
                    "url": "https://example.com/essay",
                    "en_word_count": 1600,
                    "code_blocks": [],
                    "discussion_urls": [],
                }
            ),
            encoding="utf-8",
        )
        shrunken_draft = (
            "@@META\n"
            "TITLE_ZH: 测试缩水草稿拦截\n"
            "CATEGORY: engineering\n"
            "GENRE: essay\n"
            "SOURCE_LABEL: Test Source\n"
            "AUTHOR: Tester\n"
            "READ_MIN: 5\n"
            "TAGS: 测试 | 门禁\n\n"
            "@@THESIS\n这是一段用于测试防偷懒门禁是否能够精确拦截缩水译文的导语文本，字数超过三十五个汉字。\n\n"
            "@@BODY\n这里故意只写不到一百字的敷衍摘要，看看编译器是否会立刻拦截并返回退出码二。\n\n"
            "@@COMMUNITY\nNONE\n\n"
            "@@REFLECTION\n如果拦截失败就说明防偷懒门禁存在漏洞，必须立刻修复以确保每篇深度文章达标。\n"
        )
        (ws / "drafts" / f"{cid}.draft").write_text(shrunken_draft, encoding="utf-8")

        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "scripts" / "compile.py"), "--check-only", "--workspace", str(ws)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if res.returncode == 2 and "[INCOMPLETE_DRAFT]" in (res.stderr or ""):
            r.ok("Anti-laziness self-test", "Shrunken essay blocked with exit code 2 & [INCOMPLETE_DRAFT]")
        else:
            r.fail(
                "Anti-laziness self-test",
                f"Expected exit code 2 with [INCOMPLETE_DRAFT], got rc={res.returncode}, stderr={res.stderr[:200]}",
            )


def _canonical_url(raw_url: str) -> str:
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    url = (raw_url or "").strip()
    if not url:
        return ""
    parts = urlsplit(url)
    netloc = parts.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    if netloc == "github.com":
        segs = [s for s in path.split("/") if s]
        if len(segs) >= 2:
            return urlunsplit(("https", netloc, f"/{segs[0]}/{segs[1]}", "", ""))
    kept_q = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    return urlunsplit(("https", netloc, path, urlencode(kept_q, doseq=True), ""))


def _validate_issue_payload(
    r: CheckRunner,
    label: str,
    issue: dict[str, Any],
    min_articles: int | None = None,
    max_articles: int | None = None,
    min_per_cat: int | None = None,
    version_hash_label: str = "",
) -> list[dict[str, Any]]:
    tier = (issue.get("tier") or "full").strip().lower()
    if tier not in VALID_TIERS:
        r.fail(f"{label} tier", f"Invalid tier '{tier}' (expected one of {VALID_TIERS})")
        return []

    articles = issue.get("articles") or []
    total = len(articles)
    deep_count = sum(1 for a in articles if a.get("genre") in DEEP_GENRES)
    digest_count = sum(1 for a in articles if a.get("genre") == "digest")

    if "article_count" in issue and int(issue["article_count"]) != total:
        r.fail(f"{label} article_count", f"Declared article_count={issue['article_count']} != actual {total}")
        return []
    if "deep_count" in issue and int(issue["deep_count"]) != deep_count:
        r.fail(f"{label} deep_count", f"Declared deep_count={issue['deep_count']} != actual {deep_count}")
        return []
    if "digest_count" in issue and int(issue["digest_count"]) != digest_count:
        r.fail(f"{label} digest_count", f"Declared digest_count={issue['digest_count']} != actual {digest_count}")
        return []

    if tier == "full":
        if digest_count > 0:
            r.fail(f"{label} tier gate", f"Tier 'full' forbids digest articles (found {digest_count})")
            return []
        if min_articles is not None and max_articles is not None and not (min_articles <= total <= max_articles):
            r.fail(f"{label} article count", f"Expected {min_articles}..{max_articles} articles, found {total}")
            return []
    elif tier == "standard":
        if total != 40:
            r.fail(f"{label} tier gate", f"Tier 'standard' requires 40 articles, found {total}")
            return []
        if deep_count < 10:
            r.fail(f"{label} tier gate", f"Tier 'standard' requires >= 10 deep articles, found {deep_count}")
            return []
        if digest_count > 30:
            r.fail(f"{label} tier gate", f"Tier 'standard' allows <= 30 digest articles, found {digest_count}")
            return []
    elif tier == "custom":
        if total < 1:
            r.fail(f"{label} article count", "Tier 'custom' requires >= 1 article")
            return []

    cats = Counter(a.get("category") for a in articles)
    if min_per_cat is not None:
        missing_cats = [c for c in VALID_CATEGORIES if cats.get(c, 0) < min_per_cat]
        if missing_cats:
            r.fail(f"{label} category balance", f"Categories < {min_per_cat}: {missing_cats} | counts={dict(cats)}")
            return []

    errors: list[str] = []
    forbidden_keys = {"en", "english", "en_body", "en_paragraphs", "original_en"}
    placeholder_re = re.compile(
        r"lorem ipsum|(?<!`)\bTODO:\s*(?:待|写|补|fill|insert)|待补充|测试占位|\[placeholder\]",
        re.IGNORECASE,
    )

    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    for a in articles:
        aid = a.get("id", "?")
        if aid in seen_ids:
            errors.append(f"{aid}: duplicate id within issue")
        seen_ids.add(aid)
        cu = _canonical_url(a.get("url") or "")
        if cu and cu in seen_urls:
            errors.append(f"{aid}: duplicate url within issue ({cu})")
        if cu:
            seen_urls.add(cu)
        if forbidden_keys & set(a.keys()):
            errors.append(f"{aid}: forbidden English field present")
        genre = a.get("genre")
        if a.get("category") not in VALID_CATEGORIES or genre not in VALID_GENRES:
            errors.append(f"{aid}: invalid category/genre")
            continue
        if tier == "full" and genre == "digest":
            errors.append(f"{aid}: digest forbidden in tier 'full'")
            continue
        prose = strip_fenced_code(a.get("body_md") or "")
        cjk = len(CJK_RE.findall(prose))
        h2s = len(H2_RE.findall(prose))
        if genre == "essay" and cjk < 850:
            errors.append(f"{aid}: essay CJK {cjk} < 850")
        elif genre == "playbook" and (cjk < 1100 or h2s < 3):
            errors.append(f"{aid}: playbook CJK {cjk} (<1100) or H2 {h2s} (<3)")
        elif genre == "digest":
            if not (a.get("title_zh") or "").strip():
                errors.append(f"{aid}: digest missing title_zh")
            if not (a.get("thesis_zh") or "").strip():
                errors.append(f"{aid}: digest missing thesis_zh")
            if not (a.get("body_md") or "").strip():
                errors.append(f"{aid}: digest missing body_md")
            if not (a.get("reflection_md") or "").strip():
                errors.append(f"{aid}: digest missing reflection_md")
            if cjk < DIGEST_MIN_CJK or cjk > DIGEST_MAX_CJK:
                errors.append(f"{aid}: digest CJK {cjk} out of range [{DIGEST_MIN_CJK}, {DIGEST_MAX_CJK}]")
        for field in ("thesis_zh", "community_md", "reflection_md"):
            if STRAY_ANCHOR_RE.search(a.get(field) or ""):
                errors.append(f"{aid}: stray @@ marker in {field}")
        if STRAY_ANCHOR_RE.search(prose):
            errors.append(f"{aid}: stray @@ marker in body_md")
        if placeholder_re.search((a.get("title_zh") or "") + " " + prose[:500]):
            errors.append(f"{aid}: placeholder text detected")

    if errors:
        r.fail(f"{label} quality & purity", "; ".join(errors[:8]))
        return []

    total_cjk = sum(a.get("word_count_zh", 0) for a in articles)
    avg_cjk = round(total_cjk / len(articles)) if articles else 0
    tier_info = f"tier={tier} (deep={deep_count}, digest={digest_count})" if digest_count > 0 or tier != "full" else ""
    parts = [f"{len(articles)} articles"]
    if tier_info:
        parts.append(tier_info)
    parts.append(f"cats={dict(cats)}")
    parts.append(f"total_cjk={total_cjk}")
    parts.append(f"avg_cjk={avg_cjk}")
    if version_hash_label:
        parts.append(f"hash={version_hash_label}")
    r.ok(f"{label} quality & purity", " | ".join(parts))
    return articles


def _validate_single_issue(
    r: CheckRunner,
    date_str: str,
    idx_entries: list[dict[str, Any]],
    min_articles: int | None,
    max_articles: int | None,
    min_per_cat: int | None,
) -> list[dict[str, Any]]:
    issue_path = DOCS_DIR / "issues" / f"{date_str}.json"
    if not issue_path.exists():
        r.fail(f"Issue {date_str} presence", f"Missing {issue_path.name}")
        return []

    try:
        issue_bytes = issue_path.read_bytes()
        issue = json.loads(issue_bytes.decode("utf-8"))
    except Exception as exc:
        r.fail(f"Issue {date_str} JSON", str(exc))
        return []

    matched = [e for e in idx_entries if e.get("date") == date_str]
    expected_hash = hashlib.sha256(issue_bytes.replace(b"\r\n", b"\n")).hexdigest()[:8]
    if not matched:
        r.fail(f"Issue {date_str} index registration", f"{date_str} not listed in docs/issues/index.json")
        return []
    if matched[0].get("version_hash") != expected_hash:
        r.fail(f"Issue {date_str} version_hash", f"index has {matched[0].get('version_hash')} != actual {expected_hash}")
        return []

    return _validate_issue_payload(
        r,
        f"Issue {date_str}",
        issue,
        min_articles=min_articles,
        max_articles=max_articles,
        min_per_cat=min_per_cat,
        version_hash_label=expected_hash,
    )


def check_published_issues_and_dedup(r: CheckRunner, expected_date: str) -> list[str]:
    index_path = DOCS_DIR / "issues" / "index.json"
    if not index_path.exists():
        r.fail("Published index presence", "Missing docs/issues/index.json")
        return []

    try:
        idx = json.loads(index_path.read_text(encoding="utf-8"))
    except Exception as exc:
        r.fail("Published index JSON", str(exc))
        return []

    entries = idx.get("issues") or []
    if idx.get("latest") != expected_date:
        r.fail("Latest issue pointer", f"index.json latest={idx.get('latest')} != expected {expected_date}")
    else:
        r.ok("Latest issue pointer", f"index.json latest={expected_date} ({len(entries)} total issues archived)")

    all_dates = [e.get("date") for e in entries if e.get("date")]
    articles_by_date: dict[str, list[dict[str, Any]]] = {}

    for d in all_dates:
        if d == "2026-12-23":
            articles_by_date[d] = _validate_single_issue(r, d, entries, 18, 22, 2)
        elif d >= "2026-12-26":
            idx_tier = next((e.get("tier") for e in entries if e.get("date") == d), None) or "full"
            if idx_tier == "custom":
                articles_by_date[d] = _validate_single_issue(r, d, entries, None, None, None)
            else:
                arts = _validate_single_issue(r, d, entries, 38, 42, 4)
                articles_by_date[d] = arts
                if arts:
                    cats = Counter(a.get("category") for a in arts)
                    eng_n = cats.get("engineering", 0)
                    if not (4 <= eng_n <= 5):
                        r.fail(f"Issue {d} quota balance", f"engineering={eng_n} (expected 4..5) | counts={dict(cats)}")
                    elif cats.get("builders", 0) < 12 or cats.get("playbooks", 0) < 12 or cats.get("cognition", 0) < 8:
                        r.fail(f"Issue {d} quota balance", f"builders/playbooks/cognition below target | counts={dict(cats)}")
                    else:
                        r.ok(f"Issue {d} quota balance", f"counts={dict(cats)} (engineering tightly capped at {eng_n})")
        else:
            articles_by_date[d] = _validate_single_issue(r, d, entries, 28, 32, 4)

    # Cross-issue deduplication check (IDs, canonical URLs, and titles)
    if len(all_dates) >= 2:
        seen_id_map: dict[str, str] = {}
        seen_url_map: dict[str, str] = {}
        seen_title_map: dict[str, str] = {}
        dup_hits: list[str] = []

        for d in sorted(all_dates):
            for a in articles_by_date.get(d, []):
                aid = a.get("id", "")
                cu = _canonical_url(a.get("url") or "")
                t_norm = re.sub(r"\s+", "", (a.get("title_zh") or "").lower())
                if aid and aid in seen_id_map:
                    dup_hits.append(f"dup_id:{aid} ({seen_id_map[aid]} & {d})")
                elif aid:
                    seen_id_map[aid] = d
                if cu and cu in seen_url_map:
                    dup_hits.append(f"dup_url:{cu} ({seen_url_map[cu]} & {d})")
                elif cu:
                    seen_url_map[cu] = d
                if t_norm and t_norm in seen_title_map:
                    dup_hits.append(f"dup_title:{a.get('title_zh')} ({seen_title_map[t_norm]} & {d})")
                elif t_norm:
                    seen_title_map[t_norm] = d

        if dup_hits:
            r.fail("Cross-issue deduplication", "; ".join(dup_hits[:8]))
        else:
            total_unique = sum(len(v) for v in articles_by_date.values())
            r.ok("Cross-issue deduplication", f"0 duplicates across {len(all_dates)} issues ({total_unique} unique articles)")

    return all_dates


def _validate_single_epub(
    r: CheckRunner,
    label: str,
    epub_path: Path,
    expected_articles: int | None = None,
    digest_indices: list[int] | None = None,
) -> None:
    if not epub_path.exists():
        r.fail(label, f"Missing {epub_path}")
        return

    size_bytes = epub_path.stat().st_size
    min_size = 15_000 if (expected_articles is None or expected_articles >= 10) else 4_000
    if size_bytes < min_size:
        r.fail(label, f"File suspiciously small ({size_bytes} bytes)")
        return

    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                r.fail(label, f"Corrupt ZIP member: {bad_member}")
                return
            infos = zf.infolist()
            if not infos or infos[0].filename != "mimetype":
                r.fail(label, f"First ZIP entry must be 'mimetype', got {infos[0].filename if infos else 'empty'}")
                return
            if infos[0].compress_type != zipfile.ZIP_STORED:
                r.fail(label, f"mimetype must be ZIP_STORED, got compress_type={infos[0].compress_type}")
                return
            mime_bytes = zf.read("mimetype")
            if mime_bytes != b"application/epub+zip":
                r.fail(label, f"mimetype exact content mismatch: {mime_bytes!r}")
                return

            names = set(zf.namelist())
            required = {
                "META-INF/container.xml",
                "OEBPS/content.opf",
                "OEBPS/nav.xhtml",
                "OEBPS/toc.ncx",
                "OEBPS/cover.png",
                "OEBPS/cover.xhtml",
                "OEBPS/style.css",
            }
            missing = sorted(required - names)
            if missing:
                r.fail(label, f"Missing required entries: {', '.join(missing)}")
                return

            cover_bytes = zf.read("OEBPS/cover.png")
            if not cover_bytes.startswith(b"\x89PNG\r\n\x1a\n") or len(cover_bytes) < 2000:
                r.fail(label, f"Invalid PNG cover ({len(cover_bytes)} bytes)")
                return

            css_text = zf.read("OEBPS/style.css").decode("utf-8")
            body_block = re.search(r"body\s*\{([^}]*)\}", css_text, flags=re.IGNORECASE | re.DOTALL)
            if body_block and re.search(r"\b(?:background(?:-color)?|color)\s*:", body_block.group(1), flags=re.IGNORECASE):
                r.fail(label, "style.css hardcodes background/color on body (conflicts with WeRead themes)")
                return
            if re.search(r"rgba\s*\(", css_text, flags=re.IGNORECASE):
                r.fail(label, "style.css contains forbidden rgba(...) (breaks WeRead themes)")
                return
            if re.search(r"opacity\s*:\s*0?\.\d+", css_text, flags=re.IGNORECASE):
                r.fail(label, "style.css contains forbidden opacity < 1 (dims text in WeRead)")
                return
            non_trans_bg = [
                val.strip()
                for val in re.findall(r"background(?:-color)?\s*:\s*([^;}\n]+)", css_text, flags=re.IGNORECASE)
                if val.strip().lower() != "transparent"
            ]
            if non_trans_bg:
                r.fail(label, f"style.css contains non-transparent background: {non_trans_bg[:3]}")
                return
            if ".ns-quote" not in css_text or ".thesis-box" not in css_text:
                r.fail(label, "style.css missing .ns-quote or .thesis-box rules")
                return

            chap_files = sorted(n for n in names if re.match(r"^OEBPS/chap_\d+\.xhtml$", n))
            if expected_articles is not None and len(chap_files) != expected_articles:
                r.fail(label, f"Chapter count {len(chap_files)} != article count {expected_articles}")
                return
            if not chap_files:
                r.fail(label, "No chapter XHTML files found in EPUB")
                return

            # Strict XML parse check + ban native <blockquote> in chapters/cover
            xml_errors: list[str] = []
            raw_bq_files: list[str] = []
            for nm in sorted(names):
                if nm.endswith((".xml", ".opf", ".ncx", ".xhtml")):
                    raw_bytes = zf.read(nm)
                    try:
                        ET.fromstring(raw_bytes)
                    except ET.ParseError as exc:
                        xml_errors.append(f"{nm}: {exc}")
                    if nm.endswith(".xhtml") and b"<blockquote" in raw_bytes.lower():
                        raw_bq_files.append(nm)
            if xml_errors:
                r.fail(f"{label} XML", "; ".join(xml_errors[:5]))
                return
            if raw_bq_files:
                r.fail(f"{label} WeRead quotes", f"Native <blockquote> found in: {', '.join(raw_bq_files[:5])}")
                return

            if digest_indices:
                nav_text = zf.read("OEBPS/nav.xhtml").decode("utf-8")
                ncx_text = zf.read("OEBPS/toc.ncx").decode("utf-8")
                if "摘要" not in nav_text or "摘要" not in ncx_text:
                    r.fail(f"{label} digest TOC", "Digest markers missing from nav.xhtml or toc.ncx")
                    return
                missing_digest_kicker: list[str] = []
                for idx in digest_indices:
                    ch_name = f"OEBPS/chap_{idx:02d}.xhtml"
                    ch_text = zf.read(ch_name).decode("utf-8")
                    if "精选摘要" not in ch_text:
                        missing_digest_kicker.append(ch_name)
                if missing_digest_kicker:
                    r.fail(f"{label} digest kicker", f"Missing '精选摘要' metadata in: {', '.join(missing_digest_kicker[:5])}")
                    return

            r.ok(
                label,
                f"Valid WeRead EPUB | {len(chap_files)} chapters | {round(size_bytes / 1024, 1)} KB | mimetype STORED | zero rgba/opaque-bg/blockquote | all XML valid",
            )
    except Exception as exc:
        r.fail(label, str(exc))


def check_epub_packages(r: CheckRunner, issue_dates: list[str]) -> None:
    epub_dir = DOCS_DIR / "epub"
    for d in issue_dates:
        issue_path = DOCS_DIR / "issues" / f"{d}.json"
        epub_path = epub_dir / f"night-signal-{d}.epub"
        if not issue_path.exists():
            r.fail(f"EPUB {d}", f"Missing source issue JSON {issue_path.name}")
            continue
        issue = json.loads(issue_path.read_text(encoding="utf-8"))
        articles = issue.get("articles") or []
        digest_indices = [i for i, a in enumerate(articles, start=1) if a.get("genre") == "digest"]
        _validate_single_epub(r, f"EPUB {d}", epub_path, expected_articles=len(articles), digest_indices=digest_indices)


def check_http_smoke(r: CheckRunner, issue_dates: list[str]) -> None:
    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

    handler = functools.partial(QuietHandler, directory=str(DOCS_DIR))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    paths = (
        [
            "/",
            "/styles.css",
            "/app.js",
            "/db.js",
            "/sw.js",
            "/manifest.webmanifest",
            "/icons/icon.svg",
            "/icons/icon-192.png",
            "/icons/icon-512.png",
            "/issues/index.json",
        ]
        + [f"/issues/{d}.json" for d in issue_dates]
        + [f"/epub/night-signal-{d}.epub" for d in issue_dates]
    )
    bad: list[str] = []
    try:
        for p in paths:
            url = f"http://127.0.0.1:{port}{p}"
            try:
                with urllib.request.urlopen(url, timeout=5) as resp:
                    body = resp.read()
                    if resp.status != 200 or len(body) == 0:
                        bad.append(f"{p}: status={resp.status} len={len(body)}")
                    elif p.endswith(".epub") and not body.startswith(b"PK\x03\x04"):
                        bad.append(f"{p}: invalid ZIP magic header {body[:4]!r}")
            except Exception as exc:
                bad.append(f"{p}: {exc}")
    finally:
        httpd.shutdown()
        httpd.server_close()

    if bad:
        r.fail("Local HTTP smoke test", "; ".join(bad))
    else:
        r.ok("Local HTTP smoke test", f"All {len(paths)} endpoints returned HTTP 200 with valid payloads")


def run_offline_verification(r: CheckRunner, issue_json_str: str, epub_path_str: str) -> None:
    expected_articles: int | None = None
    digest_indices: list[int] | None = None

    if issue_json_str:
        issue_path = Path(issue_json_str)
        if not issue_path.exists():
            r.fail("Offline issue presence", f"Missing {issue_path}")
        else:
            try:
                issue = json.loads(issue_path.read_text(encoding="utf-8"))
            except Exception as exc:
                r.fail("Offline issue JSON", str(exc))
            else:
                arts = _validate_issue_payload(r, f"Offline issue {issue_path.name}", issue)
                if arts:
                    expected_articles = len(arts)
                    digest_indices = [i for i, a in enumerate(arts, start=1) if a.get("genre") == "digest"]

    if epub_path_str:
        epub_path = Path(epub_path_str)
        _validate_single_epub(
            r,
            f"Offline EPUB {epub_path.name}",
            epub_path,
            expected_articles=expected_articles,
            digest_indices=digest_indices,
        )


def main() -> int:
    p = argparse.ArgumentParser(description="NightSignal v2.3 Verification Oracle")
    p.add_argument("--offline-issue", default="", help="Validate a standalone offline issue JSON file")
    p.add_argument("--offline-epub", default="", help="Validate a standalone offline WeRead EPUB file")
    args = p.parse_args()

    r = CheckRunner()
    if args.offline_issue or args.offline_epub:
        print("=== NightSignal v2.3 Offline Verification Oracle ===")
        run_offline_verification(r, args.offline_issue, args.offline_epub)
        print(f"\nSummary: {len(r.passed)} passed, {len(r.failures)} failed")
        return 0 if not r.failures else 1

    expected_date = os.environ.get("NS_VERIFY_DATE", "2026-12-27")
    print("=== NightSignal v2.3 Verification Oracle ===")
    check_python_and_yaml(r)
    check_optical_colors(r)
    check_quote_contrast_and_cache_bust(r)
    check_pages_paths(r)
    check_forbidden_terms_and_secrets(r)
    check_frontend_xss(r)
    check_collapse_and_return_features(r)
    check_anti_laziness_gate(r)
    issue_dates = check_published_issues_and_dedup(r, expected_date)
    check_epub_packages(r, issue_dates or [expected_date])
    check_http_smoke(r, issue_dates or [expected_date])

    print(f"\nSummary: {len(r.passed)} passed, {len(r.failures)} failed")
    return 0 if not r.failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
