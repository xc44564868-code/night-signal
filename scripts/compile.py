"""NightSignal v2.0 draft compiler with strict anti-laziness & integrity gates.

Parses line-anchored plain-text `.draft` files, validates CJK depth & section rules,
injects exact raw code blocks for `@@CODE:cXX@@`, guarantees zero English-paragraph leakage
and zero stray protocol anchors, and atomically publishes `docs/issues/YYYY-MM-DD.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent

VALID_CATEGORIES = ("playbooks", "builders", "engineering", "cognition")
DEEP_GENRES = ("essay", "playbook")
VALID_GENRES = ("essay", "playbook", "digest")
VALID_TIERS = ("full", "standard", "custom")
DIGEST_MIN_CJK = 300
DIGEST_MAX_CJK = 1200
SECTION_RE = re.compile(r"^@@(META|THESIS|BODY|COMMUNITY|REFLECTION)\s*$")
CODE_LINE_RE = re.compile(r"^@@CODE:(c\d+)@@\s*$")
STRAY_ANCHOR_RE = re.compile(r"@@(?:META|THESIS|BODY|COMMUNITY|REFLECTION|CODE:c?\d*@@?)")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
H2_RE = re.compile(r"^##\s+\S+", re.MULTILINE)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def count_cjk(text: str) -> int:
    return len(CJK_RE.findall(text or ""))


def parse_draft_text(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Parse @@META / @@THESIS / @@BODY / @@COMMUNITY / @@REFLECTION sections strictly by full-line anchors."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        m = SECTION_RE.match(line)
        if m:
            current = m.group(1)
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)

    meta: dict[str, str] = {}
    for line in sections.get("META", []):
        stripped = line.strip()
        if not stripped or ":" not in stripped:
            continue
        key, _, val = stripped.partition(":")
        meta[key.strip().upper()] = val.strip()

    body_sections = {k: "\n".join(v).strip() for k, v in sections.items() if k != "META"}
    return meta, body_sections


def render_fenced_code(code: str, lang: str) -> str:
    """Wrap raw code in a Markdown fence long enough not to collide with inner backticks."""
    longest = 0
    for m in re.finditer(r"`{3,}", code):
        longest = max(longest, len(m.group(0)))
    fence = "`" * max(3, longest + 1)
    safe_lang = re.sub(r"[^a-zA-Z0-9_+#.-]", "", lang or "")
    return f"{fence}{safe_lang}\n{code.rstrip()}\n{fence}"


def inject_code_blocks(
    body_md: str, code_blocks: list[dict[str, Any]]
) -> tuple[str, list[str], str]:
    """Replace standalone @@CODE:cXX@@ lines with raw code blocks.

    Returns (final_markdown, errors, text_without_code_for_cjk_check).
    """
    by_bid = {cb["bid"]: cb for cb in code_blocks if isinstance(cb, dict) and cb.get("bid")}
    out_lines: list[str] = []
    prose_lines: list[str] = []
    errors: list[str] = []
    in_fence = False

    for line in body_md.splitlines():
        if re.match(r"^\s*`{3,}", line):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        if in_fence:
            out_lines.append(line)
            continue

        m = CODE_LINE_RE.match(line.strip())
        if m:
            bid = m.group(1)
            cb = by_bid.get(bid)
            if cb is None:
                errors.append(f"unknown code block placeholder @@CODE:{bid}@@")
            else:
                out_lines.append("")
                out_lines.append(render_fenced_code(cb.get("code", ""), cb.get("lang", "")))
                out_lines.append("")
            continue

        out_lines.append(line)
        prose_lines.append(line)

    final_md = re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip()
    prose_only = "\n".join(prose_lines)
    return final_md, errors, prose_only


def validate_and_compile_article(
    sel: dict[str, Any],
    raw: dict[str, Any],
    draft_path: Path,
    tier: str = "full",
) -> tuple[dict[str, Any] | None, list[str]]:
    cid = sel["cid"]
    errors: list[str] = []
    if not draft_path.exists():
        return None, [f"missing draft file: {draft_path}"]

    draft_text = draft_path.read_text(encoding="utf-8")
    meta, sections = parse_draft_text(draft_text)

    for req in ("TITLE_ZH", "CATEGORY", "GENRE", "SOURCE_LABEL", "AUTHOR", "READ_MIN", "TAGS"):
        if not meta.get(req):
            errors.append(f"missing @@META field {req}")

    category = (meta.get("CATEGORY") or "").strip().lower()
    if category and category not in VALID_CATEGORIES:
        errors.append(f"invalid CATEGORY '{category}' (expected one of {VALID_CATEGORIES})")

    genre = (meta.get("GENRE") or "").strip().lower()
    if genre and genre not in VALID_GENRES:
        errors.append(f"invalid GENRE '{genre}' (expected one of {VALID_GENRES})")
    elif tier == "full" and genre == "digest":
        errors.append("[TIER_VIOLATION] tier 'full' forbids GENRE 'digest'")

    try:
        read_min = int(re.findall(r"\d+", meta.get("READ_MIN", "8"))[0])
    except Exception:
        read_min = 8
        errors.append(f"invalid READ_MIN '{meta.get('READ_MIN')}'")

    thesis = sections.get("THESIS", "").strip()
    body_raw = sections.get("BODY", "").strip()
    community_raw = sections.get("COMMUNITY", "").strip()
    reflection = sections.get("REFLECTION", "").strip()

    if genre == "digest":
        if not thesis:
            errors.append("missing @@THESIS content")
        if not reflection:
            errors.append("missing @@REFLECTION content")
    else:
        if count_cjk(thesis) < 35:
            errors.append(f"@@THESIS too short ({count_cjk(thesis)} CJK chars < 35)")
        if count_cjk(reflection) < 28:
            errors.append(f"@@REFLECTION too short ({count_cjk(reflection)} CJK chars < 28)")
    if not body_raw:
        errors.append("missing @@BODY content")

    final_body, code_errs, prose_only = inject_code_blocks(body_raw, raw.get("code_blocks") or [])
    errors.extend(code_errs)

    # Check for stray @@ protocol anchors outside code blocks
    for sec_name, sec_txt in (
        ("THESIS", thesis),
        ("BODY", prose_only),
        ("COMMUNITY", community_raw),
        ("REFLECTION", reflection),
    ):
        if STRAY_ANCHOR_RE.search(sec_txt):
            errors.append(f"stray @@ protocol marker found in {sec_name}")

    # Strict anti-laziness word count & section checks
    body_cjk = count_cjk(prose_only)
    h2_count = len(H2_RE.findall(prose_only))
    en_words = int(raw.get("en_word_count") or 0)

    if genre == "essay":
        if en_words > 5000:
            min_cjk = 3400
            if body_cjk < min_cjk:
                errors.append(f"essay body too short: {body_cjk} CJK < {min_cjk} (en_words={en_words})")
            if h2_count < 3:
                errors.append(f"long essay needs >= 3 '##' headings (found {h2_count})")
        elif en_words > 2500:
            min_cjk = 2300
            if body_cjk < min_cjk:
                errors.append(f"essay body too short: {body_cjk} CJK < {min_cjk} (en_words={en_words})")
        else:
            min_cjk = max(850, int(en_words * 0.9))
            if body_cjk < min_cjk:
                errors.append(f"essay body too short: {body_cjk} CJK < {min_cjk} (en_words={en_words})")
    elif genre == "playbook":
        if body_cjk < 1100:
            errors.append(f"playbook body too short: {body_cjk} CJK < 1100")
        if h2_count < 3:
            errors.append(f"playbook needs >= 3 '##' headings (found {h2_count})")
    elif genre == "digest":
        if body_cjk < DIGEST_MIN_CJK:
            errors.append(f"digest body too short: {body_cjk} CJK < {DIGEST_MIN_CJK}")
        elif body_cjk > DIGEST_MAX_CJK:
            errors.append(f"digest body too long: {body_cjk} CJK > {DIGEST_MAX_CJK}")

    if errors:
        return None, errors

    community = "" if community_raw.upper() == "NONE" else community_raw
    tags = [t.strip() for t in re.split(r"[|｜,，]", meta.get("TAGS", "")) if t.strip()][:5]

    # Auto-calibrate read_min sensibly (~400 CJK chars/min for slow deep reading)
    if genre == "digest":
        est_read_min = max(1, round((body_cjk + count_cjk(community) + count_cjk(thesis)) / 400))
        if read_min < 1 or read_min > 45:
            read_min = est_read_min
    else:
        est_read_min = max(4, round((body_cjk + count_cjk(community) + count_cjk(thesis)) / 400))
        if read_min < 3 or read_min > 45:
            read_min = est_read_min

    article = {
        "id": cid,
        "title_zh": meta["TITLE_ZH"],
        "category": category,
        "genre": genre,
        "source_label": meta["SOURCE_LABEL"],
        "author": meta["AUTHOR"],
        "url": raw.get("url") or raw.get("canonical_url") or "",
        "discussion_urls": raw.get("discussion_urls") or [],
        "published_at": (raw.get("published_at") or "")[:10],
        "read_min": read_min,
        "word_count_zh": body_cjk,
        "tags": tags,
        "score": float(sel.get("score") or 9.0),
        "thesis_zh": thesis,
        "body_md": final_body,
        "community_md": community,
        "reflection_md": reflection,
    }

    # Belt-and-suspenders check: zero English-paragraph keys
    forbidden_keys = {"en", "english", "en_body", "en_paragraphs", "original_en"}
    if forbidden_keys & set(article.keys()):
        return None, ["forbidden English paragraph field detected"]

    return article, []


def bump_sw_version(docs_dir: Path, date_str: str, version_hash: str) -> None:
    sw_path = docs_dir / "sw.js"
    if not sw_path.exists():
        return
    sw_text = sw_path.read_text(encoding="utf-8")
    new_ver = f"ns-shell-{date_str}-{version_hash}"
    updated, count = re.subn(
        r"(const\s+SHELL_VERSION\s*=\s*['\"])[^'\"]+(['\"];)",
        rf"\g<1>{new_ver}\g<2>",
        sw_text,
        count=1,
    )
    if count > 0 and updated != sw_text:
        atomic_write_text(sw_path, updated)


def main() -> int:
    p = argparse.ArgumentParser(description="NightSignal draft compiler & anti-laziness gate")
    p.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"), help="Issue date YYYY-MM-DD")
    p.add_argument("--tier", choices=VALID_TIERS, default="full", help="Issue tier: full | standard | custom")
    p.add_argument("--expected-count", type=int, default=0, help="Optional expected total article count")
    p.add_argument("--workspace", default="data/workspace", help="Workspace directory")
    p.add_argument("--docs", default="docs", help="Docs output directory")
    p.add_argument("--state", default="data/state/seen_index.json", help="Persistent seen_index.json")
    p.add_argument("--output-issues-dir", default="", help="Optional isolated output dir for issue JSON (offline mode)")
    p.add_argument("--output-index", default="", help="Optional override path for index.json")
    p.add_argument("--output-epub", default="", help="Optional override path for EPUB output")
    p.add_argument("--skip-state", action="store_true", help="Do not update seen_index.json")
    p.add_argument("--skip-sw", action="store_true", help="Do not bump docs/sw.js")
    p.add_argument("--skip-epub", action="store_true", help="Do not build EPUB")
    p.add_argument("--issue-title", default="", help="Optional issue title override")
    p.add_argument("--editor-note", default="", help="Optional editor note override")
    p.add_argument("--check-only", action="store_true", help="Validate drafts only; do not write output")
    args = p.parse_args()

    workspace = Path(args.workspace)
    if not workspace.is_absolute():
        workspace = ROOT_DIR / workspace
    docs_dir = Path(args.docs)
    if not docs_dir.is_absolute():
        docs_dir = ROOT_DIR / docs_dir
    state_path = Path(args.state)
    if not state_path.is_absolute():
        state_path = ROOT_DIR / state_path

    sel_path = workspace / "selection.jsonl"
    if not sel_path.exists():
        print(f"[INCOMPLETE_DRAFT] selection.jsonl not found at {sel_path}", file=sys.stderr)
        return 2

    selections: list[dict[str, Any]] = []
    for ln in sel_path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln:
            selections.append(json.loads(ln))

    if not selections:
        print("[INCOMPLETE_DRAFT] selection.jsonl is empty", file=sys.stderr)
        return 2

    compiled: list[dict[str, Any]] = []
    failures: list[tuple[str, list[str]]] = []

    for sel in selections:
        cid = sel["cid"]
        raw_path = workspace / "raw" / f"{cid}.json"
        if not raw_path.exists():
            failures.append((cid, [f"missing raw source file: {raw_path}"]))
            continue
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        draft_path = workspace / "drafts" / f"{cid}.draft"
        article, errs = validate_and_compile_article(sel, raw, draft_path, tier=args.tier)
        if errs:
            failures.append((cid, errs))
        elif article is not None:
            compiled.append(article)

    if failures:
        for cid, errs in failures:
            for e in errs:
                if e.startswith("[TIER_VIOLATION]"):
                    print(f"[TIER_VIOLATION] cid={cid} | {e.replace('[TIER_VIOLATION]', '', 1).strip()}", file=sys.stderr)
                else:
                    print(f"[INCOMPLETE_DRAFT] cid={cid} | {e}", file=sys.stderr)
        print(f"\nCompilation blocked: {len(failures)}/{len(selections)} draft(s) failed quality gate.", file=sys.stderr)
        return 2

    deep_count = sum(1 for a in compiled if a["genre"] in DEEP_GENRES)
    digest_count = sum(1 for a in compiled if a["genre"] == "digest")

    tier_errors: list[str] = []
    if args.tier == "full":
        if digest_count > 0:
            tier_errors.append(f"tier 'full' forbids digest articles (found {digest_count})")
        if args.expected_count > 0 and len(compiled) != args.expected_count:
            tier_errors.append(f"tier 'full' expected {args.expected_count} articles, got {len(compiled)}")
    elif args.tier == "standard":
        expected = args.expected_count if args.expected_count > 0 else 40
        if len(compiled) != expected:
            tier_errors.append(f"tier 'standard' requires {expected} total articles, got {len(compiled)}")
        if deep_count < 10:
            tier_errors.append(f"tier 'standard' requires >= 10 deep (essay/playbook) articles, got {deep_count}")
        if digest_count > 30:
            tier_errors.append(f"tier 'standard' allows <= 30 digest articles, got {digest_count}")
    elif args.tier == "custom":
        if args.expected_count > 0 and len(compiled) != args.expected_count:
            tier_errors.append(f"tier 'custom' expected {args.expected_count} articles, got {len(compiled)}")

    if tier_errors:
        for te in tier_errors:
            print(f"[TIER_VIOLATION] {te}", file=sys.stderr)
        print(
            f"\nCompilation blocked by tier gate (tier={args.tier}, total={len(compiled)}, "
            f"deep={deep_count}, digest={digest_count}).",
            file=sys.stderr,
        )
        return 2

    if args.check_only:
        print(
            f"[OK] All {len(compiled)} draft(s) passed anti-laziness & tier gates "
            f"(tier={args.tier}, deep={deep_count}, digest={digest_count}, check-only)."
        )
        return 0

    # Load optional issue_meta.json if present
    issue_title = args.issue_title.strip()
    editor_note = args.editor_note.strip()
    meta_file = workspace / "issue_meta.json"
    if meta_file.exists():
        try:
            mdata = json.loads(meta_file.read_text(encoding="utf-8"))
            if not issue_title:
                issue_title = (mdata.get("issue_title") or "").strip()
            if not editor_note:
                editor_note = (mdata.get("editor_note") or "").strip()
        except Exception:
            pass

    if not issue_title:
        issue_title = f"NightSignal 深度特刊 · {args.date}"
    if not editor_note:
        if digest_count > 0:
            editor_note = (
                f"本期采用常规精选档（{deep_count} 篇深度全文 + {digest_count} 篇高信噪比精选摘要），"
                "涵盖海外一线实战玩法、爆款项目变现、轻量实用工程与深度认知思考。请调暗灯光，安心阅读。"
            )
        else:
            editor_note = (
                "本期精选海外一线技术长文、常规大模型高阶玩法、爆款开源项目实战与深度认知思考，"
                "全部编译为母语级纯中文全文。请调暗灯光，择一两篇静心慢读。"
            )

    cat_counts = Counter(a["category"] for a in compiled)
    genre_counts = Counter(a["genre"] for a in compiled)
    total_read_min = sum(a["read_min"] for a in compiled)
    avg_cjk = round(sum(a["word_count_zh"] for a in compiled) / max(1, len(compiled)))
    genre_keys = DEEP_GENRES if (args.tier == "full" and digest_count == 0) else VALID_GENRES

    issue_payload = {
        "date": args.date,
        "tier": args.tier,
        "issue_title": issue_title,
        "editor_note": editor_note,
        "article_count": len(compiled),
        "deep_count": deep_count,
        "digest_count": digest_count,
        "total_read_min": total_read_min,
        "avg_word_count_zh": avg_cjk,
        "category_counts": {k: int(cat_counts.get(k, 0)) for k in VALID_CATEGORIES},
        "genre_counts": {k: int(genre_counts.get(k, 0)) for k in genre_keys},
        "articles": compiled,
    }

    offline_mode = bool(args.output_issues_dir)
    if args.output_issues_dir:
        issues_dir = Path(args.output_issues_dir)
        if not issues_dir.is_absolute():
            issues_dir = ROOT_DIR / issues_dir
    else:
        issues_dir = docs_dir / "issues"

    issue_path = issues_dir / f"{args.date}.json"
    issue_bytes = (json.dumps(issue_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    version_hash = hashlib.sha256(issue_bytes).hexdigest()[:8]
    atomic_write_text(issue_path, issue_bytes.decode("utf-8"))

    # Update index.json (isolated in offline mode)
    if args.output_index:
        index_path = Path(args.output_index)
        if not index_path.is_absolute():
            index_path = ROOT_DIR / index_path
    else:
        index_path = issues_dir / "index.json"

    existing_issues: list[dict[str, Any]] = []
    if index_path.exists():
        try:
            idx_data = json.loads(index_path.read_text(encoding="utf-8"))
            existing_issues = idx_data.get("issues") or []
        except Exception:
            existing_issues = []

    entry = {
        "date": args.date,
        "file": f"{args.date}.json",
        "tier": args.tier,
        "issue_title": issue_title,
        "editor_note": editor_note,
        "article_count": len(compiled),
        "deep_count": deep_count,
        "digest_count": digest_count,
        "total_read_min": total_read_min,
        "category_counts": issue_payload["category_counts"],
        "genre_counts": issue_payload["genre_counts"],
        "version_hash": version_hash,
    }
    existing_issues = [it for it in existing_issues if it.get("date") != args.date]
    existing_issues.append(entry)
    existing_issues.sort(key=lambda it: it.get("date", ""), reverse=True)

    atomic_write_json(
        index_path,
        {
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "latest": existing_issues[0]["date"],
            "issues": existing_issues,
        },
    )

    do_state = not (args.skip_state or offline_mode)
    seen_index: dict[str, Any] = {}
    if do_state:
        if state_path.exists():
            try:
                seen_index = json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                seen_index = {}

        published_cids = {a["id"] for a in compiled}
        manifest_path = workspace / "manifest.jsonl"
        manifest_by_cid: dict[str, dict[str, Any]] = {}
        if manifest_path.exists():
            for ln in manifest_path.read_text(encoding="utf-8").splitlines():
                ln = ln.strip()
                if ln:
                    m = json.loads(ln)
                    manifest_by_cid[m["cid"]] = m

        for a in compiled:
            m = manifest_by_cid.get(a["id"], {})
            max_pts = max(
                int(m.get("hn_points") or 0),
                int(m.get("lobsters_score") or 0),
                int(m.get("github_stars") or 0),
            )
            seen_index[a["id"]] = {
                "url": a["url"],
                "status": "published",
                "date": args.date,
                "max_points": max_pts,
            }

        for cid, m in manifest_by_cid.items():
            if cid in published_cids:
                continue
            if seen_index.get(cid, {}).get("status") == "published":
                continue
            max_pts = max(
                int(m.get("hn_points") or 0),
                int(m.get("lobsters_score") or 0),
                int(m.get("github_stars") or 0),
            )
            seen_index[cid] = {
                "url": m.get("url", ""),
                "status": "rejected",
                "date": args.date,
                "max_points": max_pts,
            }

        atomic_write_json(state_path, seen_index)

    do_sw = not (args.skip_sw or offline_mode)
    if do_sw:
        bump_sw_version(docs_dir, args.date, version_hash)

    do_epub = (not args.skip_epub) and (not offline_mode or bool(args.output_epub))
    epub_summary = "skipped (offline mode)"
    if do_epub:
        try:
            from build_epub import build_epub_for_issue
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from build_epub import build_epub_for_issue

        if args.output_epub:
            epub_path = Path(args.output_epub)
            if not epub_path.is_absolute():
                epub_path = ROOT_DIR / epub_path
        else:
            epub_path = docs_dir / "epub" / f"night-signal-{args.date}.epub"
        epub_info = build_epub_for_issue(issue_path, epub_path)
        epub_summary = f"{epub_path} ({epub_info['chapters']} chapters, {epub_info['size_kb']} KB)"

    print(f"\n=== NightSignal Issue Compiled Successfully ===")
    print(f"Issue file     : {issue_path} (tier={args.tier}, hash={version_hash})")
    print(f"EPUB file      : {epub_summary}")
    print(
        f"Article count  : {len(compiled)} (deep={deep_count}, digest={digest_count}) | "
        f"Total read: {total_read_min} min | Avg CJK: {avg_cjk}"
    )
    print(f"Categories     : {issue_payload['category_counts']}")
    print(f"Genres         : {issue_payload['genre_counts']}")
    if do_state:
        print(f"Seen index     : {len(seen_index)} entries updated -> {state_path}")
    else:
        print("Seen index     : skipped (offline/skip-state)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
