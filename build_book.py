#!/usr/bin/env python3
"""
Markdown -> Typst -> PDF Kitap Derleyici
'SDD ve DDD ile Talep-Teklif Platformu (TeklifAkışı)'
14 Bölüm, 70 Ders
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT_TYP = ROOT / "book.typ"
OUTPUT_PDF = ROOT / "SDD-ve-DDD-ile-Talep-Teklif-Platformu.pdf"

CHAPTERS = [
    (
        1,
        "bolum-01-sdd-ve-aiup-temelleri",
        "Simon Martinelli'nin SDD Yaklaşımı, AIUP ve Claude Code Harness Mühendisliği",
        "Vibe coding'den spesifikasyon odaklı geliştirme disiplinine, CLAUDE.md anayasasına ve deterministik doğrulama döngüsüne geçiş.",
    ),
    (
        2,
        "bolum-02-stratejik-ddd-ve-domain-kesfi",
        "Stratejik DDD ile Talep-Teklif Alanının Keşfi ve Modellemesi",
        "Event Storming, Ortak Dil (Ubiquitous Language), Sınırlı Bağlamlar ve Context Mapping ile TeklifAkışı'nın stratejik haritası.",
    ),
    (
        3,
        "bolum-03-java25-ve-spring-modulith-temeli",
        "Java 25, Spring Boot ve Spring Modulith ile Modüler Monolit Temeli",
        "Modern Java 25 özellikleri, @ApplicationModule sınırları, Event Publication Registry ve ilk mimari doğrulama kapısı.",
    ),
    (
        4,
        "bolum-04-taktiksel-ddd-ve-aggregate-tasarimi",
        "Taktiksel DDD — Değer Nesneleri, Varlıklar ve Aggregate Tasarımı",
        "Değişmez Value Object'ler, ServiceRequest ve Proposal Aggregate kökleri, durum makineleri ve SDD ile kod üretimi.",
    ),
    (
        5,
        "bolum-05-veri-kaliciligi-jooq-ve-cqrs",
        "Veri Kalıcılığı — jOOQ, Flyway, PostgreSQL ve CQRS Ayrımı",
        "Tip güvenli SQL, modül bazlı şema izolasyonu, MULTISET CQRS projeksiyonları, Keyset pagination ve Testcontainers.",
    ),
    (
        6,
        "bolum-06-olay-gudumlu-modul-iletisimi",
        "Uygulama Servisleri, Olay Güdümlü Modül İletişimi ve Eşleştirme Motoru",
        "Talep-teklif kullanım senaryoları, akıllı uzman eşleştirme, idempotent Saga ile sözleşme oluşturma ve itibar/itiraz akışları.",
    ),
    (
        7,
        "bolum-07-archunit-ve-mimari-yonetisim",
        "ArchUnit ve Spring Modulith ile Mimari Yönetişim ve AI Korkulukları",
        "LLM kod üretiminde mimari sürüklenmeyi önleyen ArchUnit testleri, C4 dokümantasyonu ve Claude Code geri bildirim kancaları.",
    ),
    (
        8,
        "bolum-08-bicimsel-yontemler-ve-tla-plus",
        "Biçimsel Yöntemlere Giriş ve TLA+ ile Dağıtık Durum Model Denetimi",
        "Safety ve Liveness özellikleri, çifte kazanan yarış durumunun TLC ile analizi ve Outbox teslimat garantileri.",
    ),
    (
        9,
        "bolum-09-z3-smt-cozucu-ve-kisit-dogrulama",
        "Z3 SMT Çözücü ile İş Kuralları, Fiyatlandırma ve Kısıt Doğrulaması",
        "SLA, bütçe ve kota tutarlılığı, Z3 Optimize ile çok kriterli eşleştirme, jqwik + Z3 ve spesifikasyon çelişkilerini erken yakalama.",
    ),
    (
        10,
        "bolum-10-lean4-ispat-yardimcisi",
        "Lean 4 İspat Yardımcısı ile Çekirdek Domain Değişmezlerinin Matematiksel İspatı",
        "Bağımlı tipler, durum makinesi güvenlik teoremleri, komisyonsuz emanet korunumu ve Java 25 tip güvenli tasarıma köprü.",
    ),
    (
        11,
        "bolum-11-modern-donanim-ve-java25-performans",
        "Modern Donanımdan En İyi Şekilde Yararlanma — Java 25 ve Mekanik Sempati",
        "CPU önbellekleri, Virtual Threads, Structured Concurrency, Generational ZGC, Compact Object Headers, Vector API (SIMD) ve AOT.",
    ),
    (
        12,
        "bolum-12-gozlemlenebilirlik-opentelemetry",
        "Gözlemlenebilirlik (Observability) — OpenTelemetry, Micrometer ve İş Metrikleri",
        "Loglar, metrikler, dağıtık izler, Java 25 JFR sürekli profilleme, KVKK maskeleme ve Grafana/Tempo/Prometheus SLO panoları.",
    ),
    (
        13,
        "bolum-13-api-arayuz-ve-sozlesme-testleri",
        "API, Arayüz ve Sözleşme Odaklı Entegrasyonlar",
        "Vaadin vs. REST/OpenAPI, RFC 9457 Problem Details, Virtual Threads ile SSE akışları ve Claude Code ile Vertical Slice geliştirme.",
    ),
    (
        14,
        "bolum-14-uretim-hazirligi-ve-evrimsel-mimari",
        "Üretim Hazırlığı, Güvenlik, Evrimsel Mimari ve Uçtan Uca Teslim",
        "Birleşik CI/CD kalite kapısı, PITest/kaos testleri, KVKK/şifreleme, Expand-Contract sıfır kesintili yayın ve mimari evrim.",
    ),
]


def typst_str(s: str) -> str:
    """Return a Typst double-quoted string literal safely escaped."""
    return json.dumps(s, ensure_ascii=False)


def escape_typst_text(text: str) -> str:
    """Escape plain prose text for Typst markup mode."""
    # Escape backslash first, then Typst markup specials
    out = []
    for ch in text:
        if ch in "\\#$@*_<>[]~`":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


INLINE_TOKEN_RE = re.compile(
    r"(`[^`\n]+`)"  # inline code
    r"|(\*\*[^*\n]+?\*\*)"  # bold
    r"|(\*[^*\n]+?\*)"  # italic
    r"|(\[[^\]]+\]\([^)]+\))"  # markdown link
)


def convert_inline(text: str) -> str:
    """Convert inline Markdown (code, bold, italic, links) to Typst markup."""
    parts: list[str] = []
    pos = 0
    for m in INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            parts.append(escape_typst_text(text[pos : m.start()]))
        tok = m.group(0)
        if tok.startswith("`"):
            inner = tok[1:-1]
            parts.append(f"#raw({typst_str(inner)})")
        elif tok.startswith("**"):
            inner = tok[2:-2]
            parts.append(f"#strong[{convert_inline(inner)}]")
        elif tok.startswith("*"):
            inner = tok[1:-1]
            parts.append(f"#emph[{convert_inline(inner)}]")
        elif tok.startswith("["):
            lm = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", tok)
            if lm:
                label, url = lm.group(1), lm.group(2)
                if url.startswith(("http://", "https://")):
                    parts.append(f"#link({typst_str(url)})[{convert_inline(label)}]")
                else:
                    parts.append(convert_inline(label))
            else:
                parts.append(escape_typst_text(tok))
        pos = m.end()
    if pos < len(text):
        parts.append(escape_typst_text(text[pos:]))
    return "".join(parts)


def split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    # Split on unescaped pipes
    cells = re.split(r"(?<!\\)\|", stripped)
    return [c.replace("\\|", "|").strip() for c in cells]


def is_table_separator(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = split_table_row(stripped)
    if not cells:
        return False
    return all(re.match(r"^:?-{2,}:?$", c) for c in cells if c != "")


def markdown_to_typst(md_text: str) -> str:
    """Convert a lesson Markdown document to Typst markup."""
    lines = md_text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Blank line
        if not stripped:
            i += 1
            continue

        # Fenced code block (``` or ````)
        fence_match = re.match(r"^(`{3,}|~{3,})\s*([a-zA-Z0-9_+-]*)\s*$", stripped)
        if fence_match:
            fence = fence_match.group(1)
            fence_char = fence[0]
            fence_len = len(fence)
            lang = fence_match.group(2).strip().lower()
            i += 1
            code_lines: list[str] = []
            close_re = re.compile(rf"^{re.escape(fence_char)}{{{fence_len},}}\s*$")
            while i < n and not close_re.match(lines[i].strip()):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # consume closing fence
            code_body = "\n".join(code_lines)
            lang_arg = f", lang: {typst_str(lang)}" if lang else ""
            out.append(
                f"#codeblock({typst_str(lang or 'text')})[#raw(block: true{lang_arg}, {typst_str(code_body)})]"
            )
            continue

        # Horizontal rule
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            out.append("#v(4pt)\n#line(length: 100%, stroke: 0.5pt + luma(210))\n#v(4pt)")
            i += 1
            continue

        # Headings:
        # Lesson H1 (`# Ders X.Y: ...`) -> Typst level 2 (Chapter is level 1)
        # `## ` -> level 3, `### ` -> level 4, `#### ` -> level 5
        h_match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if h_match:
            hashes = len(h_match.group(1))
            title = h_match.group(2).strip()
            typst_level = min(hashes + 1, 5)
            if hashes == 1:
                out.append("#pagebreak(weak: true)")
            out.append(f"#heading(level: {typst_level})[{convert_inline(title)}]")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                content = re.sub(r"^>\s?", "", lines[i].strip())
                bq_lines.append(content)
                i += 1
            bq_text = " ".join(x for x in bq_lines if x)
            out.append(f"#callout[{convert_inline(bq_text)}]")
            continue

        # Markdown Table
        if "|" in stripped and i + 1 < n and is_table_separator(lines[i + 1]):
            headers = split_table_row(lines[i])
            i += 2  # skip header + separator
            rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                row_cells = split_table_row(lines[i])
                # normalize row length
                if len(row_cells) < len(headers):
                    row_cells += [""] * (len(headers) - len(row_cells))
                elif len(row_cells) > len(headers):
                    row_cells = row_cells[: len(headers)]
                rows.append(row_cells)
                i += 1

            ncols = max(1, len(headers))
            col_spec = ", ".join(["1fr"] * ncols)
            table_items = [
                f"table.header({', '.join(f'[*' + escape_typst_text(h) + '*]' if False else '[' + convert_inline('**' + h + '**') + ']' for h in headers)})"
            ]
            for r in rows:
                for cell in r:
                    table_items.append(f"[{convert_inline(cell)}]")
            out.append(
                "#block(breakable: true, width: 100%, above: 8pt, below: 10pt)[\n"
                "  #set text(size: 8.5pt)\n"
                f"  #table(\n    columns: ({col_spec}),\n"
                "    inset: (x: 6pt, y: 5pt),\n"
                "    align: left + horizon,\n"
                "    stroke: (x: none, y: 0.4pt + luma(215)),\n"
                "    fill: (_, y) => if y == 0 { rgb(\"#eef2f7\") } else if calc.odd(y) { rgb(\"#fafbfd\") } else { white },\n"
                "    " + ",\n    ".join(table_items) + "\n"
                "  )\n"
                "]"
            )
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            list_lines: list[str] = []
            while i < n:
                cur = lines[i]
                cur_s = cur.strip()
                m_ul = re.match(r"^(\s*)[-*+]\s+(.*)$", cur)
                if m_ul:
                    indent_spaces = len(m_ul.group(1))
                    depth = indent_spaces // 2
                    item_text = m_ul.group(2).strip()
                    # Check checkbox
                    item_text = re.sub(r"^\[ \]\s*", "☐ ", item_text)
                    item_text = re.sub(r"^\[[xX]\]\s*", "☑ ", item_text)
                    list_lines.append(("  " * depth) + f"- {convert_inline(item_text)}")
                    i += 1
                elif cur_s and not cur_s.startswith(("#", ">", "```", "|")) and re.match(r"^\s{2,}", cur):
                    # continuation line
                    if list_lines:
                        list_lines[-1] += " " + convert_inline(cur_s)
                    i += 1
                else:
                    break
            out.append("\n".join(list_lines))
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            olist_lines: list[str] = []
            while i < n:
                cur = lines[i]
                cur_s = cur.strip()
                m_ol = re.match(r"^(\s*)\d+\.\s+(.*)$", cur)
                if m_ol:
                    indent_spaces = len(m_ol.group(1))
                    depth = indent_spaces // 2
                    item_text = m_ol.group(2).strip()
                    olist_lines.append(("  " * depth) + f"+ {convert_inline(item_text)}")
                    i += 1
                elif cur_s and not cur_s.startswith(("#", ">", "```", "|")) and re.match(r"^\s{2,}", cur):
                    if olist_lines:
                        olist_lines[-1] += " " + convert_inline(cur_s)
                    i += 1
                else:
                    break
            out.append("\n".join(olist_lines))
            continue

        # Normal paragraph
        para_lines: list[str] = [stripped]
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
            para_lines.append(nxt)
            i += 1
        out.append(convert_inline(" ".join(para_lines)) + "\n")

    return "\n\n".join(out)


TYPST_PREAMBLE = r'''
#set document(
  title: "SDD ve DDD ile Talep-Teklif Platformu",
  author: "TeklifAkışı Mühendislik Rehberi",
)

#set page(
  paper: "a4",
  margin: (top: 2.2cm, bottom: 2.2cm, left: 2.0cm, right: 2.0cm),
  header: context {
    if counter(page).get().first() > 2 [
      #set text(font: "PT Sans", size: 8pt, fill: luma(110))
      #grid(
        columns: (1fr, auto),
        [SDD ve DDD ile Talep-Teklif Platformu (TeklifAkışı)],
        [Java 25 · Spring Modulith · Biçimsel Yöntemler],
      )
      #v(-4pt)
      #line(length: 100%, stroke: 0.4pt + luma(215))
    ]
  },
  footer: context {
    if counter(page).get().first() > 1 [
      #set text(font: "PT Sans", size: 8.5pt, fill: luma(110))
      #align(center)[— #counter(page).display() —]
    ]
  },
)

#set text(
  font: ("PT Serif", "Georgia", "PT Sans"),
  size: 10pt,
  lang: "tr",
  fill: rgb("#1e293b"),
)

#set par(
  justify: true,
  leading: 0.65em,
  spacing: 0.9em,
)

#show raw.where(block: false): it => box(
  fill: rgb("#f1f5f9"),
  inset: (x: 3pt, y: 1pt),
  outset: (y: 1pt),
  radius: 2.5pt,
  text(font: "DejaVu Sans Mono", size: 8.3pt, fill: rgb("#0f172a"), it),
)

#show heading.where(level: 1): it => {
  set text(font: "PT Sans", size: 20pt, weight: "bold", fill: rgb("#0f172a"))
  block(above: 0pt, below: 10pt, it)
}

#show heading.where(level: 2): it => {
  set text(font: "PT Sans", size: 15pt, weight: "bold", fill: rgb("#0f4c81"))
  block(
    above: 6pt,
    below: 10pt,
    width: 100%,
    inset: (bottom: 5pt),
    stroke: (bottom: 1.2pt + rgb("#0f4c81")),
    it,
  )
}

#show heading.where(level: 3): it => {
  set text(font: "PT Sans", size: 11.8pt, weight: "bold", fill: rgb("#1e3a5f"))
  block(above: 14pt, below: 6pt, sticky: true, it)
}

#show heading.where(level: 4): it => {
  set text(font: "PT Sans", size: 10.5pt, weight: "bold", fill: rgb("#334155"))
  block(above: 10pt, below: 4pt, sticky: true, it)
}

#let callout(body) = block(
  width: 100%,
  fill: rgb("#f0f7ff"),
  stroke: (left: 3pt + rgb("#0f4c81")),
  inset: (x: 11pt, y: 8pt),
  radius: (right: 4pt),
  above: 8pt,
  below: 10pt,
  text(size: 9.5pt, fill: rgb("#1e293b"), body),
)

#let codeblock(lang, body) = block(
  width: 100%,
  breakable: true,
  fill: rgb("#f8fafc"),
  stroke: 0.6pt + rgb("#cbd5e1"),
  radius: 4pt,
  inset: (x: 9pt, y: 7pt),
  above: 7pt,
  below: 9pt,
  [
    #if lang != "text" [
      #align(right)[#text(font: "PT Sans", size: 7pt, weight: "bold", fill: rgb("#64748b"), upper(lang))]
      #v(-6pt)
    ]
    #set text(font: "DejaVu Sans Mono", size: 7.7pt, fill: rgb("#0f172a"))
    #set par(leading: 0.52em, justify: false)
    #body
  ],
)

#show outline.entry.where(level: 1): it => {
  v(7pt, weak: true)
  strong(text(font: "PT Sans", size: 10pt, fill: rgb("#0f172a"), it))
}

#let chapter_page(num, title, subtitle) = {
  pagebreak(weak: true)
  v(2.8cm)
  block(
    width: 100%,
    fill: rgb("#0f172a"),
    inset: (x: 20pt, y: 22pt),
    radius: 6pt,
    [
      #text(font: "PT Sans", size: 11pt, weight: "bold", tracking: 2pt, fill: rgb("#38bdf8"))[BÖLÜM #num]
      #v(6pt)
      #show heading.where(level: 1): set text(fill: white)
      #heading(level: 1, outlined: true)[Bölüm #num: #title]
      #v(4pt)
      #text(font: "PT Serif", size: 10.5pt, style: "italic", fill: rgb("#cbd5e1"))[#subtitle]
    ],
  )
  v(14pt)
}

// ==================== KAPAK SAYFASI ====================
#page(margin: 0cm, header: none, footer: none)[
  #block(width: 100%, height: 100%, fill: rgb("#0b132b"), inset: 2.2cm)[
    #v(1.2cm)
    #box(
      fill: rgb("#1d4ed8"),
      inset: (x: 10pt, y: 5pt),
      radius: 3pt,
      text(font: "PT Sans", size: 9pt, weight: "bold", tracking: 1.5pt, fill: white)[14 BÖLÜM · 70 DERS · UÇTAN UCA UYGULAMALI REHBER],
    )
    #v(1.0cm)
    #text(font: "PT Sans", size: 30pt, weight: "bold", fill: white)[
      SDD ve DDD ile \
      Talep-Teklif Platformu
    ]
    #v(0.5cm)
    #text(font: "PT Serif", size: 14pt, fill: rgb("#93c5fd"))[
      Simon Martinelli'nin Spec-Driven Development Yaklaşımı, Claude Code Ajanı, Java 25, Spring Modulith, ArchUnit, Gözlemlenebilirlik, Biçimsel Yöntemler (TLA+, Z3, Lean 4) ve Modern Donanım Mühendisliği ile Adım Adım Gerçek Dünya Mimarisi
    ]
    #v(1.4cm)
    #line(length: 100%, stroke: 1pt + rgb("#334155"))
    #v(0.8cm)
    #grid(
      columns: (1fr, 1fr),
      gutter: 14pt,
      [
        #text(font: "PT Sans", size: 9pt, weight: "bold", fill: rgb("#38bdf8"))[MİMARİ & YAPAY ZEKA] \
        #text(font: "PT Sans", size: 9.5pt, fill: rgb("#e2e8f0"))[
          • Simon Martinelli SDD & AIUP \
          • Claude Code Harness (CLAUDE.md, Skills, Hooks, MCP) \
          • Stratejik ve Taktiksel DDD \
          • Spring Modulith & ArchUnit
        ]
      ],
      [
        #text(font: "PT Sans", size: 9pt, weight: "bold", fill: rgb("#38bdf8"))[BİÇİMSEL DOĞRULAMA & DONANIM] \
        #text(font: "PT Sans", size: 9.5pt, fill: rgb("#e2e8f0"))[
          • TLA+ Model Denetimi (TLC) \
          • Z3 SMT Çözücü & Optimizasyon \
          • Lean 4 Matematiksel İspatlar \
          • Java 25, Virtual Threads, ZGC, SIMD & OpenTelemetry
        ]
      ],
    )
    #v(1fr)
    #line(length: 100%, stroke: 0.6pt + rgb("#334155"))
    #v(0.4cm)
    #grid(
      columns: (1fr, auto),
      text(font: "PT Sans", size: 10pt, fill: rgb("#cbd5e1"))[Örnek Proje: *TeklifAkışı* — Komisyonsuz Talep-Teklif Platformu],
      text(font: "PT Sans", size: 10pt, fill: rgb("#94a3b8"))[2026 Baskısı],
    )
  ]
]

// ==================== İÇİNDEKİLER ====================
#pagebreak()
#outline(
  title: [İçindekiler],
  depth: 2,
  indent: 14pt,
)
'''


def build() -> None:
    typ_chunks = [TYPST_PREAMBLE]
    total_lessons = 0
    missing = []

    for chap_num, chap_dir, chap_title, chap_sub in CHAPTERS:
        cdir = ROOT / chap_dir
        if not cdir.is_dir():
            missing.append(str(cdir))
            continue

        lessons = sorted(cdir.glob("ders-*.md"))
        if len(lessons) != 5:
            print(f"UYARI: {chap_dir} içinde {len(lessons)} ders bulundu (beklenen: 5).", file=sys.stderr)

        typ_chunks.append(
            f"\n#chapter_page({typst_str(f'{chap_num:02d}')}, {typst_str(chap_title)}, {typst_str(chap_sub)})\n"
        )

        for idx, lesson_path in enumerate(lessons):
            md_content = lesson_path.read_text(encoding="utf-8")
            typ_content = markdown_to_typst(md_content)
            # First lesson of a chapter already follows chapter_page; don't force extra blank page
            if idx == 0 and typ_content.startswith("#pagebreak(weak: true)"):
                typ_content = typ_content[len("#pagebreak(weak: true)") :].lstrip()
            typ_chunks.append(typ_content)
            total_lessons += 1

    if missing:
        print("EKSİK BÖLÜMLER:", missing, file=sys.stderr)
        sys.exit(1)

    OUTPUT_TYP.write_text("\n\n".join(typ_chunks), encoding="utf-8")
    print(f"Typst kaynağı oluşturuldu: {OUTPUT_TYP} ({total_lessons} ders)")

    cmd = ["typst", "compile", str(OUTPUT_TYP), str(OUTPUT_PDF)]
    print("Derleniyor:", " ".join(cmd))
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("TYPST DERLEME HATASI:\n", res.stderr, file=sys.stderr)
        sys.exit(res.returncode)

    size_mb = OUTPUT_PDF.stat().st_size / (1024 * 1024)
    print(f"BAŞARILI: {OUTPUT_PDF} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    build()
