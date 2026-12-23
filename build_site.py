#!/usr/bin/env python3
"""
Static Online Book Site Generator for GitHub Pages (docs/)
Generates a fast, responsive, zero-dependency online reader for:
'SDD ve DDD ile Talep-Teklif Platformu (TeklifAkışı)' — 14 Chapters, 70 Lessons.
"""

from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

from build_book import CHAPTERS

ROOT = Path(__file__).resolve().parent
DOCS_DIR = ROOT / "docs"
REPO_URL = "https://github.com/aliturgutbozkurt/sdd-ddd-talep-teklif-platformu-kitap"
PDF_URL = f"{REPO_URL}/raw/main/SDD-ve-DDD-ile-Talep-Teklif-Platformu.pdf"


def slugify(text: str) -> str:
    tr_map = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    s = text.translate(tr_map).lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "section"


INLINE_RE = re.compile(
    r"(`[^`\n]+`)"
    r"|(\*\*[^*\n]+?\*\*)"
    r"|(\*[^*\n]+?\*)"
    r"|(\[[^\]]+\]\([^)]+\))"
)


def md_inline_to_html(text: str) -> str:
    parts: list[str] = []
    pos = 0
    for m in INLINE_RE.finditer(text):
        if m.start() > pos:
            parts.append(html.escape(text[pos : m.start()]))
        tok = m.group(0)
        if tok.startswith("`"):
            parts.append(f"<code>{html.escape(tok[1:-1])}</code>")
        elif tok.startswith("**"):
            parts.append(f"<strong>{md_inline_to_html(tok[2:-2])}</strong>")
        elif tok.startswith("*"):
            parts.append(f"<em>{md_inline_to_html(tok[1:-1])}</em>")
        elif tok.startswith("["):
            lm = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", tok)
            if lm:
                label, url = lm.group(1), lm.group(2)
                if url.startswith(("http://", "https://")):
                    parts.append(
                        f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">{md_inline_to_html(label)}</a>'
                    )
                else:
                    parts.append(md_inline_to_html(label))
            else:
                parts.append(html.escape(tok))
        pos = m.end()
    if pos < len(text):
        parts.append(html.escape(text[pos:]))
    return "".join(parts)


def split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells = re.split(r"(?<!\\)\|", stripped)
    return [c.replace("\\|", "|").strip() for c in cells]


def is_table_separator(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = split_table_row(stripped)
    return bool(cells) and all(re.match(r"^:?-{2,}:?$", c) for c in cells if c != "")


LANG_MAP = {
    "java": "java",
    "sql": "sql",
    "python": "python",
    "py": "python",
    "yaml": "yaml",
    "yml": "yaml",
    "bash": "bash",
    "sh": "bash",
    "shell": "bash",
    "json": "json",
    "xml": "xml",
    "markdown": "markdown",
    "md": "markdown",
    "toml": "toml",
    "dockerfile": "dockerfile",
    "groovy": "groovy",
    "kotlin": "kotlin",
    "ts": "typescript",
    "js": "javascript",
    "html": "xml",
    "css": "css",
    "tla": "plaintext",
    "lean": "plaintext",
    "lean4": "plaintext",
    "smt2": "lisp",
    "smt": "lisp",
    "promql": "plaintext",
    "plantuml": "plaintext",
    "text": "plaintext",
    "txt": "plaintext",
}


def md_to_html(md_text: str) -> tuple[str, str, list[tuple[int, str, str]], str]:
    """
    Convert Markdown to HTML.
    Returns (title, html_body, headings_toc, plain_text_excerpt).
    """
    lines = md_text.splitlines()
    out: list[str] = []
    toc: list[tuple[int, str, str]] = []
    used_ids: dict[str, int] = {}
    lesson_title = ""
    plain_chunks: list[str] = []

    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        fm = re.match(r"^(`{3,}|~{3,})\s*([a-zA-Z0-9_+-]*)\s*$", stripped)
        if fm:
            fence = fm.group(1)
            fence_char = fence[0]
            fence_len = len(fence)
            raw_lang = fm.group(2).strip().lower()
            hl_lang = LANG_MAP.get(raw_lang, "plaintext")
            display_lang = raw_lang.upper() if raw_lang else "CODE"
            i += 1
            code_lines: list[str] = []
            close_re = re.compile(rf"^{re.escape(fence_char)}{{{fence_len},}}\s*$")
            while i < n and not close_re.match(lines[i].strip()):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            code_escaped = html.escape("\n".join(code_lines))
            out.append(
                f'<div class="code-wrap">'
                f'<div class="code-header"><span class="code-lang">{html.escape(display_lang)}</span>'
                f'<button class="copy-btn" type="button" onclick="copyCode(this)">Kopyala</button></div>'
                f'<pre><code class="language-{hl_lang}">{code_escaped}</code></pre>'
                f"</div>"
            )
            continue

        # Horizontal rule
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            out.append("<hr />")
            i += 1
            continue

        # Heading
        hm = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            raw_title = hm.group(2).strip()
            clean_title = re.sub(r"[`*]", "", raw_title)
            if lvl == 1 and not lesson_title:
                lesson_title = clean_title
                out.append(f'<h1 class="lesson-title">{md_inline_to_html(raw_title)}</h1>')
            else:
                base_id = slugify(clean_title)
                cnt = used_ids.get(base_id, 0)
                used_ids[base_id] = cnt + 1
                hid = f"{base_id}-{cnt}" if cnt else base_id
                if lvl in (2, 3):
                    toc.append((lvl, hid, clean_title))
                out.append(f'<h{lvl} id="{hid}">{md_inline_to_html(raw_title)}</h{lvl}>')
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            bq_text = " ".join(x for x in bq_lines if x)
            plain_chunks.append(bq_text)
            out.append(f"<blockquote><p>{md_inline_to_html(bq_text)}</p></blockquote>")
            continue

        # Table
        if "|" in stripped and i + 1 < n and is_table_separator(lines[i + 1]):
            headers = split_table_row(lines[i])
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                rc = split_table_row(lines[i])
                if len(rc) < len(headers):
                    rc += [""] * (len(headers) - len(rc))
                elif len(rc) > len(headers):
                    rc = rc[: len(headers)]
                rows.append(rc)
                i += 1
            th_html = "".join(f"<th>{md_inline_to_html(h)}</th>" for h in headers)
            tr_html = "".join(
                "<tr>" + "".join(f"<td>{md_inline_to_html(c)}</td>" for c in r) + "</tr>"
                for r in rows
            )
            out.append(
                f'<div class="table-wrap"><table><thead><tr>{th_html}</tr></thead><tbody>{tr_html}</tbody></table></div>'
            )
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            items: list[str] = []
            while i < n:
                cur = lines[i]
                cur_s = cur.strip()
                m_ul = re.match(r"^(\s*)[-*+]\s+(.*)$", cur)
                if m_ul:
                    itxt = m_ul.group(2).strip()
                    itxt = re.sub(r"^\[ \]\s*", "☐ ", itxt)
                    itxt = re.sub(r"^\[[xX]\]\s*", "☑ ", itxt)
                    items.append(md_inline_to_html(itxt))
                    plain_chunks.append(itxt)
                    i += 1
                elif cur_s and not cur_s.startswith(("#", ">", "```", "|")) and re.match(r"^\s{2,}", cur):
                    if items:
                        items[-1] += " " + md_inline_to_html(cur_s)
                    i += 1
                else:
                    break
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            oitems: list[str] = []
            while i < n:
                cur = lines[i]
                cur_s = cur.strip()
                m_ol = re.match(r"^(\s*)\d+\.\s+(.*)$", cur)
                if m_ol:
                    itxt = m_ol.group(2).strip()
                    oitems.append(md_inline_to_html(itxt))
                    plain_chunks.append(itxt)
                    i += 1
                elif cur_s and not cur_s.startswith(("#", ">", "```", "|")) and re.match(r"^\s{2,}", cur):
                    if oitems:
                        oitems[-1] += " " + md_inline_to_html(cur_s)
                    i += 1
                else:
                    break
            out.append("<ol>" + "".join(f"<li>{x}</li>" for x in oitems) + "</ol>")
            continue

        # Paragraph
        para: list[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", ">", "```", "~~~"))
                or re.match(r"^[-*+]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
                or re.match(r"^(-{3,}|\*{3,}|_{3,})$", nxt)
                or ("|" in nxt and i + 1 < n and is_table_separator(lines[i + 1]))
            ):
                break
            para.append(nxt)
            i += 1
        ptxt = " ".join(para)
        plain_chunks.append(ptxt)
        out.append(f"<p>{md_inline_to_html(ptxt)}</p>")

    plain_excerpt = re.sub(r"[`*_#]", "", " ".join(plain_chunks))[:350]
    return lesson_title, "\n".join(out), toc, plain_excerpt


STYLE_CSS = r"""
:root {
  --bg: #ffffff;
  --bg-soft: #f8fafc;
  --bg-elev: #f1f5f9;
  --text: #1e293b;
  --text-muted: #64748b;
  --border: #e2e8f0;
  --accent: #0f4c81;
  --accent-soft: #e0f2fe;
  --accent-text: #0369a1;
  --code-bg: #0f172a;
  --code-text: #e2e8f0;
  --inline-code-bg: #f1f5f9;
  --inline-code-text: #0f172a;
  --quote-bg: #f0f7ff;
  --sidebar-w: 300px;
  --toc-w: 230px;
  --header-h: 58px;
  --font-size: 16.5px;
}

[data-theme="dark"] {
  --bg: #0b1120;
  --bg-soft: #111827;
  --bg-elev: #1e293b;
  --text: #e2e8f0;
  --text-muted: #94a3b8;
  --border: #1f2937;
  --accent: #38bdf8;
  --accent-soft: #0c4a6e;
  --accent-text: #7dd3fc;
  --code-bg: #020617;
  --code-text: #e2e8f0;
  --inline-code-bg: #1e293b;
  --inline-code-text: #7dd3fc;
  --quote-bg: #0f1d33;
}

[data-theme="sepia"] {
  --bg: #fbf6ec;
  --bg-soft: #f4ecdc;
  --bg-elev: #eadfc9;
  --text: #3b2f24;
  --text-muted: #786655;
  --border: #e0d3bc;
  --accent: #8b4513;
  --accent-soft: #f0dfc8;
  --accent-text: #7c3a0f;
  --code-bg: #231f1b;
  --code-text: #f3ead8;
  --inline-code-bg: #efe5d3;
  --inline-code-text: #5a2d0c;
  --quote-bg: #f5ebd7;
}

* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  line-height: 1.7;
  transition: background .18s ease, color .18s ease;
}

/* Top bar */
.topbar {
  position: fixed;
  top: 0; left: 0; right: 0;
  height: var(--header-h);
  background: var(--bg);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 18px;
  z-index: 100;
  gap: 12px;
}
.topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
.brand {
  font-weight: 700;
  font-size: 0.98rem;
  color: var(--text);
  text-decoration: none;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.brand span { color: var(--accent); }
.topbar-actions { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }

.icon-btn {
  background: var(--bg-soft);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 6px 10px;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  text-decoration: none;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  transition: border-color .15s, background .15s;
}
.icon-btn:hover { border-color: var(--accent); background: var(--bg-elev); }
.menu-btn { display: none; }

.progress-track {
  position: fixed;
  top: var(--header-h);
  left: 0; right: 0;
  height: 3px;
  background: transparent;
  z-index: 101;
}
.progress-bar {
  height: 100%;
  width: 0%;
  background: var(--accent);
  transition: width .1s linear;
}

/* Layout */
.layout {
  display: flex;
  padding-top: var(--header-h);
  min-height: 100vh;
}

/* Sidebar */
.sidebar {
  position: fixed;
  top: var(--header-h);
  bottom: 0;
  left: 0;
  width: var(--sidebar-w);
  background: var(--bg-soft);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  z-index: 90;
  transition: transform .22s ease;
}
.sidebar-top {
  padding: 12px 14px 10px;
  border-bottom: 1px solid var(--border);
}
.search-input {
  width: 100%;
  padding: 8px 11px;
  border-radius: 7px;
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--text);
  font-size: 0.86rem;
  outline: none;
}
.search-input:focus { border-color: var(--accent); }
.read-stats {
  margin-top: 8px;
  font-size: 0.76rem;
  color: var(--text-muted);
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.read-mini-bar {
  height: 4px;
  background: var(--border);
  border-radius: 99px;
  margin-top: 4px;
  overflow: hidden;
}
.read-mini-fill {
  height: 100%;
  background: #10b981;
  width: 0%;
  transition: width .25s ease;
}

.sidebar-nav {
  flex: 1;
  overflow-y: auto;
  padding: 8px 10px 28px;
}
.chap-group { margin-bottom: 6px; }
.chap-toggle {
  width: 100%;
  text-align: left;
  background: transparent;
  border: none;
  color: var(--text);
  font-weight: 700;
  font-size: 0.82rem;
  padding: 7px 8px;
  border-radius: 6px;
  cursor: pointer;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  line-height: 1.35;
}
.chap-toggle:hover { background: var(--bg-elev); }
.chap-num {
  color: var(--accent);
  font-family: 'JetBrains Mono', monospace;
  font-size: 0.75rem;
  flex-shrink: 0;
  margin-top: 1px;
}
.chap-lessons { display: none; padding-left: 10px; margin-top: 2px; }
.chap-group.open .chap-lessons { display: block; }
.lesson-link {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 5px 8px;
  border-radius: 6px;
  text-decoration: none;
  color: var(--text-muted);
  font-size: 0.81rem;
  line-height: 1.38;
  margin-bottom: 1px;
}
.lesson-link:hover { background: var(--bg-elev); color: var(--text); }
.lesson-link.active {
  background: var(--accent-soft);
  color: var(--accent-text);
  font-weight: 600;
}
.lesson-link .done-dot {
  color: #10b981;
  font-size: 0.75rem;
  flex-shrink: 0;
  display: none;
}
.lesson-link.read .done-dot { display: inline; }

.search-results { display: none; padding: 8px 10px; overflow-y: auto; flex: 1; }
.search-results.visible { display: block; }
.search-item {
  display: block;
  padding: 8px 10px;
  border-radius: 6px;
  text-decoration: none;
  border: 1px solid var(--border);
  background: var(--bg);
  margin-bottom: 6px;
}
.search-item:hover { border-color: var(--accent); }
.search-item-title { font-size: 0.84rem; font-weight: 600; color: var(--text); }
.search-item-chap { font-size: 0.73rem; color: var(--accent); margin-bottom: 2px; }
.search-item-snip { font-size: 0.76rem; color: var(--text-muted); margin-top: 3px; line-height: 1.35; }

/* Main content */
.main {
  margin-left: var(--sidebar-w);
  margin-right: var(--toc-w);
  flex: 1;
  min-width: 0;
  padding: 34px 44px 80px;
}
.main.no-toc { margin-right: 0; }
.article {
  max-width: 780px;
  margin: 0 auto;
  font-size: var(--font-size);
}
.breadcrumb {
  font-size: 0.82rem;
  color: var(--text-muted);
  margin-bottom: 10px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.breadcrumb a { color: var(--accent); text-decoration: none; }
.lesson-meta-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 18px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border);
  font-size: 0.82rem;
  color: var(--text-muted);
}

.article h1.lesson-title {
  font-size: 1.95rem;
  line-height: 1.25;
  margin: 0 0 12px;
  color: var(--text);
  letter-spacing: -0.02em;
}
.article h2 {
  font-size: 1.38rem;
  margin: 2.1rem 0 0.8rem;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--border);
  color: var(--text);
  scroll-margin-top: 78px;
}
.article h3 {
  font-size: 1.12rem;
  margin: 1.5rem 0 0.55rem;
  color: var(--text);
  scroll-margin-top: 78px;
}
.article p { margin: 0 0 1.05rem; }
.article ul, .article ol { margin: 0 0 1.1rem; padding-left: 1.45rem; }
.article li { margin-bottom: 0.4rem; }
.article blockquote {
  margin: 1.2rem 0;
  padding: 13px 16px;
  background: var(--quote-bg);
  border-left: 4px solid var(--accent);
  border-radius: 0 8px 8px 0;
  font-size: 0.96rem;
}
.article blockquote p:last-child { margin-bottom: 0; }
.article code {
  font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.85em;
  background: var(--inline-code-bg);
  color: var(--inline-code-text);
  padding: 2px 5px;
  border-radius: 4px;
}

/* Code blocks */
.code-wrap {
  margin: 1.25rem 0;
  border-radius: 9px;
  overflow: hidden;
  border: 1px solid var(--border);
  background: var(--code-bg);
}
.code-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  background: rgba(255,255,255,0.05);
  border-bottom: 1px solid rgba(255,255,255,0.08);
}
.code-lang {
  font-family: 'JetBrains Mono', monospace;
  font-size: 0.72rem;
  font-weight: 700;
  color: #94a3b8;
  letter-spacing: 0.06em;
}
.copy-btn {
  background: rgba(255,255,255,0.08);
  color: #cbd5e1;
  border: none;
  border-radius: 5px;
  padding: 3px 9px;
  font-size: 0.74rem;
  cursor: pointer;
}
.copy-btn:hover { background: rgba(255,255,255,0.18); color: #fff; }
.code-wrap pre {
  margin: 0;
  padding: 14px 16px;
  overflow-x: auto;
  line-height: 1.52;
  background: transparent !important;
}
.code-wrap pre code {
  background: transparent;
  color: var(--code-text);
  padding: 0;
  font-size: 0.84rem;
}

/* Tables */
.table-wrap { overflow-x: auto; margin: 1.25rem 0; }
.article table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}
.article th, .article td {
  text-align: left;
  padding: 9px 12px;
  border-bottom: 1px solid var(--border);
}
.article th {
  background: var(--bg-soft);
  font-weight: 700;
}

/* Prev / Next */
.pager {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  margin-top: 46px;
  padding-top: 22px;
  border-top: 1px solid var(--border);
}
.pager-card {
  display: block;
  padding: 14px 16px;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--bg-soft);
  text-decoration: none;
  color: var(--text);
  transition: border-color .15s, transform .15s;
}
.pager-card:hover { border-color: var(--accent); transform: translateY(-1px); }
.pager-card.next { text-align: right; }
.pager-dir { font-size: 0.75rem; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.05em; }
.pager-title { font-size: 0.92rem; font-weight: 600; color: var(--accent); margin-top: 3px; }

/* Right TOC */
.toc {
  position: fixed;
  top: var(--header-h);
  right: 0;
  bottom: 0;
  width: var(--toc-w);
  padding: 26px 16px;
  overflow-y: auto;
  border-left: 1px solid var(--border);
}
.toc-title {
  font-size: 0.74rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  margin-bottom: 10px;
}
.toc a {
  display: block;
  font-size: 0.8rem;
  color: var(--text-muted);
  text-decoration: none;
  padding: 4px 0 4px 8px;
  border-left: 2px solid transparent;
  line-height: 1.35;
}
.toc a.lvl-3 { padding-left: 18px; font-size: 0.77rem; }
.toc a:hover, .toc a.active { color: var(--accent); border-left-color: var(--accent); }

/* Mark done button */
.mark-done-btn {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 7px;
  padding: 6px 12px;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
}
.mark-done-btn.done {
  background: #059669;
  border-color: #059669;
  color: #fff;
}

/* Home Hero */
.hero {
  background: linear-gradient(135deg, #0b132b 0%, #152a52 60%, #0f4c81 100%);
  color: #fff;
  padding: 44px 36px;
  border-radius: 14px;
  margin-bottom: 32px;
}
.hero-badge {
  display: inline-block;
  background: rgba(56, 189, 248, 0.2);
  color: #7dd3fc;
  font-size: 0.76rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  padding: 5px 11px;
  border-radius: 99px;
  margin-bottom: 14px;
}
.hero h1 { font-size: 2.2rem; line-height: 1.2; margin: 0 0 12px; color: #fff; }
.hero p { font-size: 1.02rem; color: #cbd5e1; max-width: 680px; margin: 0 0 22px; }
.hero-actions { display: flex; flex-wrap: wrap; gap: 10px; }
.btn-primary {
  background: #38bdf8;
  color: #0b132b;
  font-weight: 700;
  padding: 11px 20px;
  border-radius: 8px;
  text-decoration: none;
  font-size: 0.92rem;
}
.btn-primary:hover { background: #7dd3fc; }
.btn-secondary {
  background: rgba(255,255,255,0.12);
  color: #fff;
  border: 1px solid rgba(255,255,255,0.25);
  font-weight: 600;
  padding: 11px 18px;
  border-radius: 8px;
  text-decoration: none;
  font-size: 0.92rem;
}
.btn-secondary:hover { background: rgba(255,255,255,0.2); }

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  margin-bottom: 34px;
}
.stat-card {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  text-align: center;
}
.stat-val { font-size: 1.45rem; font-weight: 800; color: var(--accent); }
.stat-lbl { font-size: 0.8rem; color: var(--text-muted); margin-top: 2px; }

.chapters-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 16px;
}
.chapter-card {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 11px;
  padding: 18px 20px;
}
.chapter-card-num {
  font-family: 'JetBrains Mono', monospace;
  font-size: 0.75rem;
  font-weight: 700;
  color: var(--accent);
}
.chapter-card h3 {
  margin: 4px 0 6px;
  font-size: 1.02rem;
  line-height: 1.35;
}
.chapter-card p {
  font-size: 0.84rem;
  color: var(--text-muted);
  margin: 0 0 12px;
  line-height: 1.45;
}
.chapter-card ul {
  list-style: none;
  padding: 0;
  margin: 0;
}
.chapter-card li { margin-bottom: 5px; }
.chapter-card li a {
  font-size: 0.83rem;
  color: var(--text);
  text-decoration: none;
}
.chapter-card li a:hover { color: var(--accent); text-decoration: underline; }

.overlay {
  display: none;
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.45);
  z-index: 85;
}
.overlay.show { display: block; }

@media (max-width: 1220px) {
  .toc { display: none; }
  .main { margin-right: 0; }
}
@media (max-width: 900px) {
  .menu-btn { display: inline-flex; }
  .sidebar { transform: translateX(-100%); }
  .sidebar.open { transform: translateX(0); }
  .main { margin-left: 0; padding: 24px 18px 64px; }
  .stats-grid { grid-template-columns: repeat(2, 1fr); }
  .pager { grid-template-columns: 1fr; }
  .hero { padding: 28px 20px; }
  .hero h1 { font-size: 1.65rem; }
}
"""

APP_JS = r"""
(function() {
  // Theme init
  const themes = ['light', 'dark', 'sepia'];
  const savedTheme = localStorage.getItem('book-theme') || 'light';
  document.documentElement.setAttribute('data-theme', savedTheme);
  updateThemeLabel(savedTheme);

  window.cycleTheme = function() {
    const cur = document.documentElement.getAttribute('data-theme') || 'light';
    const next = themes[(themes.indexOf(cur) + 1) % themes.length];
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('book-theme', next);
    updateThemeLabel(next);
  };

  function updateThemeLabel(t) {
    const el = document.getElementById('theme-btn');
    if (!el) return;
    el.textContent = t === 'dark' ? '🌙 Koyu' : (t === 'sepia' ? '📜 Sepya' : '☀️ Açık');
  }

  // Font size
  let fsize = parseFloat(localStorage.getItem('book-fsize') || '16.5');
  document.documentElement.style.setProperty('--font-size', fsize + 'px');
  window.adjustFont = function(delta) {
    fsize = Math.min(22, Math.max(13.5, fsize + delta));
    document.documentElement.style.setProperty('--font-size', fsize + 'px');
    localStorage.setItem('book-fsize', String(fsize));
  };

  // Sidebar mobile drawer
  window.toggleSidebar = function() {
    document.getElementById('sidebar').classList.toggle('open');
    document.getElementById('overlay').classList.toggle('show');
  };

  // Chapter accordion
  document.querySelectorAll('.chap-toggle').forEach(btn => {
    btn.addEventListener('click', () => {
      btn.parentElement.classList.toggle('open');
    });
  });

  // Reading progress & read lessons tracker
  const readSet = new Set(JSON.parse(localStorage.getItem('book-read-lessons') || '[]'));
  const currentLessonId = document.body.dataset.lessonId || '';

  if (currentLessonId) {
    localStorage.setItem('book-last-lesson', JSON.stringify({
      id: currentLessonId,
      href: window.location.pathname,
      title: document.body.dataset.lessonTitle || ''
    }));
  }

  function refreshReadUI() {
    document.querySelectorAll('.lesson-link[data-id]').forEach(a => {
      if (readSet.has(a.dataset.id)) a.classList.add('read');
      else a.classList.remove('read');
    });
    const stat = document.getElementById('read-count');
    const fill = document.getElementById('read-fill');
    if (stat) stat.textContent = readSet.size + ' / 70 Ders Okundu';
    if (fill) fill.style.width = Math.round((readSet.size / 70) * 100) + '%';
    const doneBtn = document.getElementById('mark-done-btn');
    if (doneBtn && currentLessonId) {
      const isDone = readSet.has(currentLessonId);
      doneBtn.classList.toggle('done', isDone);
      doneBtn.textContent = isDone ? '✓ Okundu' : 'Okundu Olarak İşaretle';
    }
  }
  refreshReadUI();

  window.toggleReadCurrent = function() {
    if (!currentLessonId) return;
    if (readSet.has(currentLessonId)) readSet.delete(currentLessonId);
    else readSet.add(currentLessonId);
    localStorage.setItem('book-read-lessons', JSON.stringify([...readSet]));
    refreshReadUI();
  };

  // Resume button on home page
  const resumeBtn = document.getElementById('resume-btn');
  if (resumeBtn) {
    try {
      const last = JSON.parse(localStorage.getItem('book-last-lesson') || 'null');
      if (last && last.id) {
        resumeBtn.href = last.id + '.html';
        resumeBtn.textContent = 'Kaldığın Yerden Devam Et →';
        resumeBtn.style.display = 'inline-block';
      }
    } catch (_) {}
  }

  // Copy code button
  window.copyCode = function(btn) {
    const code = btn.closest('.code-wrap').querySelector('pre code').innerText;
    navigator.clipboard.writeText(code).then(() => {
      const orig = btn.textContent;
      btn.textContent = 'Kopyalandı ✓';
      setTimeout(() => btn.textContent = orig, 1400);
    });
  };

  // Scroll progress bar & TOC highlight
  const pbar = document.getElementById('progress-bar');
  const tocLinks = [...document.querySelectorAll('.toc a')];
  const headings = tocLinks.map(a => document.getElementById(a.getAttribute('href').slice(1))).filter(Boolean);

  window.addEventListener('scroll', () => {
    const docH = document.documentElement.scrollHeight - window.innerHeight;
    if (pbar && docH > 0) {
      pbar.style.width = Math.min(100, (window.scrollY / docH) * 100) + '%';
    }
    if (headings.length) {
      let activeId = headings[0].id;
      for (const h of headings) {
        if (h.getBoundingClientRect().top <= 110) activeId = h.id;
      }
      tocLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + activeId));
    }
  }, { passive: true });

  // Keyboard navigation (Left / Right arrows when not typing)
  document.addEventListener('keydown', (e) => {
    if (document.activeElement && ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
    if (e.key === 'ArrowLeft') {
      const prev = document.getElementById('prev-lesson');
      if (prev) window.location.href = prev.href;
    } else if (e.key === 'ArrowRight') {
      const next = document.getElementById('next-lesson');
      if (next) window.location.href = next.href;
    }
  });

  // Instant search
  const searchInput = document.getElementById('search-input');
  const navEl = document.getElementById('sidebar-nav');
  const resEl = document.getElementById('search-results');
  let searchData = null;

  if (searchInput) {
    searchInput.addEventListener('input', async () => {
      const q = searchInput.value.trim().toLowerCase();
      if (!q) {
        resEl.classList.remove('visible');
        navEl.style.display = 'block';
        return;
      }
      if (!searchData) {
        const prefix = document.body.dataset.rootPrefix || '';
        const resp = await fetch(prefix + 'search-index.json');
        searchData = await resp.json();
      }
      const prefix = document.body.dataset.rootPrefix || '';
      const hits = searchData.filter(item =>
        item.title.toLowerCase().includes(q) ||
        item.chapter.toLowerCase().includes(q) ||
        item.excerpt.toLowerCase().includes(q)
      ).slice(0, 20);

      navEl.style.display = 'none';
      resEl.classList.add('visible');
      if (!hits.length) {
        resEl.innerHTML = '<div style="padding:12px;font-size:0.84rem;color:var(--text-muted)">Sonuç bulunamadı.</div>';
        return;
      }
      resEl.innerHTML = hits.map(h =>
        `<a class="search-item" href="${prefix}${h.url}">
          <div class="search-item-chap">${h.chapter}</div>
          <div class="search-item-title">${h.title}</div>
          <div class="search-item-snip">${h.excerpt.slice(0, 120)}...</div>
        </a>`
      ).join('');
    });
  }
})();
"""


def build_sidebar_html(chapters_data: list[dict], active_id: str, root_prefix: str) -> str:
    blocks = []
    for ch in chapters_data:
        is_open = any(l["id"] == active_id for l in ch["lessons"])
        open_cls = " open" if is_open else ""
        links = []
        for l in ch["lessons"]:
            act_cls = " active" if l["id"] == active_id else ""
            links.append(
                f'<a class="lesson-link{act_cls}" data-id="{l["id"]}" href="{root_prefix}{l["url"]}">'
                f'<span class="done-dot">✓</span><span>{html.escape(l["short_title"])}</span></a>'
            )
        blocks.append(
            f'<div class="chap-group{open_cls}">'
            f'<button class="chap-toggle" type="button">'
            f'<span class="chap-num">{ch["num"]:02d}</span>'
            f'<span>{html.escape(ch["title"])}</span>'
            f"</button>"
            f'<div class="chap-lessons">{"".join(links)}</div>'
            f"</div>"
        )
    return "".join(blocks)


def render_page(
    *,
    page_title: str,
    body_html: str,
    sidebar_html: str,
    toc_html: str,
    root_prefix: str,
    lesson_id: str = "",
    lesson_title: str = "",
) -> str:
    main_cls = "main" if toc_html else "main no-toc"
    toc_section = f'<aside class="toc"><div class="toc-title">Bu Derste</div>{toc_html}</aside>' if toc_html else ""
    return f"""<!DOCTYPE html>
<html lang="tr" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(page_title)} — SDD &amp; DDD ile Talep-Teklif Platformu</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.11.1/styles/github-dark.min.css" />
  <link rel="stylesheet" href="{root_prefix}assets/style.css" />
</head>
<body data-root-prefix="{root_prefix}" data-lesson-id="{html.escape(lesson_id)}" data-lesson-title="{html.escape(lesson_title)}">
  <header class="topbar">
    <div class="topbar-left">
      <button class="icon-btn menu-btn" type="button" onclick="toggleSidebar()">☰ Menü</button>
      <a class="brand" href="{root_prefix}index.html"><span>TeklifAkışı</span> · SDD &amp; DDD Kitabı</a>
    </div>
    <div class="topbar-actions">
      <button class="icon-btn" type="button" onclick="adjustFont(-1)" title="Yazıyı küçült">A-</button>
      <button class="icon-btn" type="button" onclick="adjustFont(1)" title="Yazıyı büyüt">A+</button>
      <button class="icon-btn" id="theme-btn" type="button" onclick="cycleTheme()">☀️ Açık</button>
      <a class="icon-btn" href="{PDF_URL}" target="_blank" rel="noopener">📄 PDF</a>
      <a class="icon-btn" href="{REPO_URL}" target="_blank" rel="noopener">GitHub</a>
    </div>
  </header>
  <div class="progress-track"><div class="progress-bar" id="progress-bar"></div></div>
  <div class="overlay" id="overlay" onclick="toggleSidebar()"></div>

  <div class="layout">
    <aside class="sidebar" id="sidebar">
      <div class="sidebar-top">
        <input class="search-input" id="search-input" type="search" placeholder="70 ders içinde ara..." aria-label="Ders ara" />
        <div class="read-stats">
          <span id="read-count">0 / 70 Ders Okundu</span>
        </div>
        <div class="read-mini-bar"><div class="read-mini-fill" id="read-fill"></div></div>
      </div>
      <div class="search-results" id="search-results"></div>
      <nav class="sidebar-nav" id="sidebar-nav">
        {sidebar_html}
      </nav>
    </aside>

    <main class="{main_cls}">
      <div class="article">
        {body_html}
      </div>
    </main>

    {toc_section}
  </div>

  <script src="https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.11.1/highlight.min.js"></script>
  <script>if (window.hljs) hljs.highlightAll();</script>
  <script src="{root_prefix}assets/app.js"></script>
</body>
</html>
"""


def build_site() -> None:
    if DOCS_DIR.exists():
        shutil.rmtree(DOCS_DIR)
    (DOCS_DIR / "assets").mkdir(parents=True)
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")
    (DOCS_DIR / "assets" / "style.css").write_text(STYLE_CSS, encoding="utf-8")
    (DOCS_DIR / "assets" / "app.js").write_text(APP_JS, encoding="utf-8")

    chapters_data: list[dict] = []
    flat_lessons: list[dict] = []
    search_index: list[dict] = []

    for chap_num, chap_dir, chap_title, chap_sub in CHAPTERS:
        cdir = ROOT / chap_dir
        lesson_files = sorted(cdir.glob("ders-*.md"))
        chap_lessons = []

        for lpath in lesson_files:
            md_text = lpath.read_text(encoding="utf-8")
            title, body_html, toc, excerpt = md_to_html(md_text)
            if not title:
                title = lpath.stem
            short_title = title
            rel_id = f"{chap_dir}/{lpath.stem}"
            rel_url = f"{rel_id}.html"
            words = len(md_text.split())
            read_min = max(3, round(words / 180))

            entry = {
                "id": rel_id,
                "url": rel_url,
                "chap_num": chap_num,
                "chap_dir": chap_dir,
                "chap_title": chap_title,
                "title": title,
                "short_title": short_title,
                "body_html": body_html,
                "toc": toc,
                "read_min": read_min,
                "words": words,
            }
            chap_lessons.append(entry)
            flat_lessons.append(entry)
            search_index.append(
                {
                    "title": title,
                    "chapter": f"Bölüm {chap_num:02d}: {chap_title}",
                    "url": rel_url,
                    "excerpt": excerpt,
                }
            )

        chapters_data.append(
            {
                "num": chap_num,
                "dir": chap_dir,
                "title": chap_title,
                "subtitle": chap_sub,
                "lessons": chap_lessons,
            }
        )

    # Write search index
    (DOCS_DIR / "search-index.json").write_text(
        json.dumps(search_index, ensure_ascii=False), encoding="utf-8"
    )

    # Write 70 lesson pages
    for idx, lesson in enumerate(flat_lessons):
        out_path = DOCS_DIR / lesson["url"]
        out_path.parent.mkdir(parents=True, exist_ok=True)
        sidebar_html = build_sidebar_html(chapters_data, lesson["id"], "../")
        toc_html = "".join(
            f'<a class="lvl-{lvl}" href="#{hid}">{html.escape(t)}</a>'
            for lvl, hid, t in lesson["toc"]
        )

        prev_html = "<div></div>"
        if idx > 0:
            p = flat_lessons[idx - 1]
            prev_html = (
                f'<a class="pager-card prev" id="prev-lesson" href="../{p["url"]}">'
                f'<div class="pager-dir">← Önceki Ders</div>'
                f'<div class="pager-title">{html.escape(p["title"])}</div></a>'
            )

        next_html = "<div></div>"
        if idx + 1 < len(flat_lessons):
            nx = flat_lessons[idx + 1]
            next_html = (
                f'<a class="pager-card next" id="next-lesson" href="../{nx["url"]}">'
                f'<div class="pager-dir">Sonraki Ders →</div>'
                f'<div class="pager-title">{html.escape(nx["title"])}</div></a>'
            )

        content = (
            f'<div class="breadcrumb">'
            f'<a href="../index.html">Ana Sayfa</a> › '
            f'<span>Bölüm {lesson["chap_num"]:02d}: {html.escape(lesson["chap_title"])}</span>'
            f"</div>"
            f'<div class="lesson-meta-bar">'
            f'<span>⏱ Tahmini okuma: {lesson["read_min"]} dk · {lesson["words"]:,} kelime</span>'
            f'<button class="mark-done-btn" id="mark-done-btn" type="button" onclick="toggleReadCurrent()">Okundu Olarak İşaretle</button>'
            f"</div>"
            f'{lesson["body_html"]}'
            f'<nav class="pager">{prev_html}{next_html}</nav>'
        )

        page_html = render_page(
            page_title=lesson["title"],
            body_html=content,
            sidebar_html=sidebar_html,
            toc_html=toc_html,
            root_prefix="../",
            lesson_id=lesson["id"],
            lesson_title=lesson["title"],
        )
        out_path.write_text(page_html, encoding="utf-8")

    # Write Home page (docs/index.html)
    first_url = flat_lessons[0]["url"]
    total_words = sum(l["words"] for l in flat_lessons)
    chapter_cards = []
    for ch in chapters_data:
        li_html = "".join(
            f'<li><a href="{l["url"]}">{html.escape(l["title"])}</a></li>'
            for l in ch["lessons"]
        )
        chapter_cards.append(
            f'<div class="chapter-card">'
            f'<div class="chapter-card-num">BÖLÜM {ch["num"]:02d}</div>'
            f'<h3>{html.escape(ch["title"])}</h3>'
            f'<p>{html.escape(ch["subtitle"])}</p>'
            f"<ul>{li_html}</ul>"
            f"</div>"
        )

    home_body = f"""
    <section class="hero">
      <div class="hero-badge">14 BÖLÜM · 70 DERS · ONLİNE OKUMA SÜRÜMÜ</div>
      <h1>SDD ve DDD ile Talep-Teklif Platformu</h1>
      <p>
        Simon Martinelli'nin Spec-Driven Development (SDD) ve AI Unified Process (AIUP) yaklaşımı,
        Claude Code Harness Mühendisliği, Java 25, Spring Modulith, jOOQ, ArchUnit, Gözlemlenebilirlik,
        Biçimsel Yöntemler (TLA+, Z3, Lean 4) ve Modern Donanım Mühendisliği ile sıfırdan üretime <strong>TeklifAkışı</strong>.
      </p>
      <div class="hero-actions">
        <a class="btn-primary" href="{first_url}">Okumaya Başla (Ders 1.1) →</a>
        <a class="btn-secondary" id="resume-btn" href="{first_url}" style="display:none">Kaldığın Yerden Devam Et →</a>
        <a class="btn-secondary" href="{PDF_URL}" target="_blank" rel="noopener">📄 PDF Kitabı İndir (292 Sayfa)</a>
      </div>
    </section>

    <section class="stats-grid">
      <div class="stat-card"><div class="stat-val">14</div><div class="stat-lbl">Kapsamlı Bölüm</div></div>
      <div class="stat-card"><div class="stat-val">70</div><div class="stat-lbl">Uygulamalı Ders</div></div>
      <div class="stat-card"><div class="stat-val">{total_words:,}</div><div class="stat-lbl">Toplam Kelime</div></div>
      <div class="stat-card"><div class="stat-val">292</div><div class="stat-lbl">Sayfa PDF Baskı</div></div>
    </section>

    <h2 style="border:none;margin-top:0">Kitap Müfredatı</h2>
    <section class="chapters-grid">
      {"".join(chapter_cards)}
    </section>
    """

    home_sidebar = build_sidebar_html(chapters_data, "", "")
    home_html = render_page(
        page_title="Ana Sayfa",
        body_html=home_body,
        sidebar_html=home_sidebar,
        toc_html="",
        root_prefix="",
    )
    (DOCS_DIR / "index.html").write_text(home_html, encoding="utf-8")
    print(f"BAŞARILI: {len(flat_lessons)} ders + ana sayfa -> {DOCS_DIR}")


if __name__ == "__main__":
    build_site()
