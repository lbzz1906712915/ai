#!/usr/bin/env python3
"""Render the ABR algorithm report (Markdown subset) to PDF with reportlab."""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, PageBreak,
                                PageTemplate, Paragraph, Preformatted, Spacer, Table,
                                TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "docs" / "report"
OUT = ROOT / "docs" / "Eclipse-EP-ABR-算法说明.pdf"

FONT_CN = "ArialUni"
pdfmetrics.registerFont(TTFont(FONT_CN, "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"))
pdfmetrics.registerFont(TTFont(FONT_CN + "-Bold", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"))
from reportlab.pdfbase.pdfmetrics import registerFontFamily

registerFontFamily(FONT_CN, normal=FONT_CN, bold=FONT_CN + "-Bold",
                   italic=FONT_CN, boldItalic=FONT_CN + "-Bold")

INK = colors.HexColor("#1a1a1a")
ACCENT = colors.HexColor("#123c66")
MUTED = colors.HexColor("#555555")
CODE_BG = colors.HexColor("#f4f5f7")
RULE = colors.HexColor("#c9d2dc")

BODY = ParagraphStyle("Body", fontName=FONT_CN, fontSize=9.6, leading=15.2,
                      alignment=TA_LEFT, wordWrap="CJK", textColor=INK,
                      spaceBefore=2, spaceAfter=5)
H1 = ParagraphStyle("H1", fontName=FONT_CN, fontSize=19, leading=26, textColor=ACCENT,
                    spaceBefore=0, spaceAfter=12, wordWrap="CJK")
H2 = ParagraphStyle("H2", fontName=FONT_CN, fontSize=13.5, leading=20, textColor=ACCENT,
                    spaceBefore=14, spaceAfter=6, wordWrap="CJK")
H3 = ParagraphStyle("H3", fontName=FONT_CN, fontSize=11, leading=17, textColor=INK,
                    spaceBefore=10, spaceAfter=4, wordWrap="CJK")
H4 = ParagraphStyle("H4", fontName=FONT_CN, fontSize=9.8, leading=15, textColor=MUTED,
                    spaceBefore=8, spaceAfter=3, wordWrap="CJK")
BULLET = ParagraphStyle("Bullet", parent=BODY, leftIndent=13, bulletIndent=3,
                        spaceBefore=1, spaceAfter=2)
CODE = ParagraphStyle("Code", fontName="Courier", fontSize=7.1, leading=9.6,
                      textColor=colors.HexColor("#12232e"), backColor=CODE_BG,
                      borderPadding=(5, 6, 5, 6), leftIndent=2, spaceBefore=4,
                      spaceAfter=7)
CODE_P = ParagraphStyle("CodeP", parent=CODE, alignment=TA_LEFT)
CAP = ParagraphStyle("Cap", fontName=FONT_CN, fontSize=8.2, leading=12, textColor=MUTED,
                     alignment=TA_LEFT, spaceBefore=2, spaceAfter=8, wordWrap="CJK")
NOTE = ParagraphStyle("Note", parent=BODY, fontSize=9.2, leading=14.5,
                      leftIndent=8, textColor=colors.HexColor("#20303c"),
                      backColor=colors.HexColor("#eef3f8"), borderPadding=(6, 8, 6, 8),
                      spaceBefore=6, spaceAfter=8)
CELL = ParagraphStyle("Cell", fontName=FONT_CN, fontSize=7.9, leading=11.4,
                      wordWrap="CJK", textColor=INK)
CELLH = ParagraphStyle("CellH", parent=CELL, textColor=colors.white)
COVER_T = ParagraphStyle("CoverT", fontName=FONT_CN, fontSize=30, leading=42,
                         alignment=TA_CENTER, textColor=ACCENT, wordWrap="CJK")
COVER_S = ParagraphStyle("CoverS", fontName=FONT_CN, fontSize=13, leading=22,
                         alignment=TA_CENTER, textColor=MUTED, wordWrap="CJK")
COVER_M = ParagraphStyle("CoverM", fontName=FONT_CN, fontSize=10, leading=18,
                         alignment=TA_CENTER, textColor=INK, wordWrap="CJK")


CJK_RANGE = re.compile(r"[^\x00-\x7f]+")


def _esc(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"&lt;(/?sup)&gt;", r"<\1>", text)


def mono(text: str, size: float | None = None) -> str:
    """Render text with Courier for ASCII and the CJK font for everything else."""
    out = []
    pos = 0
    for m in CJK_RANGE.finditer(text):
        if m.start() > pos:
            out.append(_ascii_run(text[pos:m.start()], size))
        out.append(_cjk_run(m.group(), size))
        pos = m.end()
    if pos < len(text):
        out.append(_ascii_run(text[pos:], size))
    return "".join(out)


def _ascii_run(text: str, size: float | None) -> str:
    body = _esc(text).replace(" ", "&nbsp;")
    attr = f' face="Courier" size="{size}"' if size else ' face="Courier"'
    return f"<font{attr}>{body}</font>"


def _cjk_run(text: str, size: float | None) -> str:
    body = _esc(text).replace(" ", "&nbsp;")
    attr = f' face="{FONT_CN}" size="{size}"' if size else f' face="{FONT_CN}"'
    return f"<font{attr}>{body}</font>"


def inline(text: str) -> str:
    text = _esc(text)
    text = re.sub(r"&lt;(/?sup)&gt;", r"<\1>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", lambda m: mono(m.group(1), 8.2), text)
    return text


def inline_plain(text: str) -> str:
    """Table-cell markup: keep emphasis, drop the code font so long paths can wrap."""
    text = _esc(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"`([^`]+)`", r"\1", text)


def disp_len(text: str) -> int:
    """Approximate rendered width: CJK glyphs occupy roughly two Latin columns."""
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def split_row(line: str) -> list[str]:
    line = line.strip().strip("|")
    return [c.strip() for c in line.split("|")]


def make_table(rows: list[list[str]], total_width: float) -> Table:
    header, body = rows[0], rows[1:]
    ncol = max(len(r) for r in rows)
    header += [""] * (ncol - len(header))
    body = [r + [""] * (ncol - len(r)) for r in body]
    weights = []
    for i in range(ncol):
        w = max(disp_len(re.sub(r"[`*]", "", r[i])) for r in [header] + body)
        weights.append(min(max(w, 6), 44))
    s = sum(weights)
    widths = [total_width * w / s for w in weights]
    data = [[Paragraph(inline_plain(c), CELLH) for c in header]]
    data += [[Paragraph(inline_plain(c), CELL) for c in r] for r in body]
    t = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fb")]),
        ("GRID", (0, 0), (-1, -1), 0.4, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def parse(path: Path, width: float) -> list:
    lines = path.read_text(encoding="utf-8").splitlines()
    flow = []
    i = 0
    buf: list[str] = []
    para: list[str] = []

    def flush_para():
        if para:
            flow.append(Paragraph(inline(" ".join(para)), BODY))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()

        if s.startswith("```"):
            flush_para()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i].rstrip())
                i += 1
            widest = max((disp_len(line) for line in code), default=0)
            avail = width - 16
            size = 7.1
            if widest and widest * 0.6 * size > avail:
                size = max(6.0, avail / (widest * 0.6))
            style = CODE_P if size >= 7.09 else ParagraphStyle(
                "CodeS", parent=CODE_P, fontSize=size, leading=size * 1.36)
            markup = "<br/>".join(mono(line, size) if line else "&#160;"
                                  for line in code)
            block = Paragraph(markup, style)
            flow.append(KeepTogether(block) if len(code) <= 22 else block)
            i += 1
            continue

        if s == "{{PAGEBREAK}}":
            flush_para()
            flow.append(PageBreak())
            i += 1
            continue

        if s == "{{TOC}}":
            flush_para()
            toc = TableOfContents()
            toc.levelStyles = [
                ParagraphStyle("TOC1", fontName=FONT_CN, fontSize=10, leading=16,
                               leftIndent=0, spaceBefore=3, textColor=INK),
                ParagraphStyle("TOC2", fontName=FONT_CN, fontSize=8.8, leading=14,
                               leftIndent=14, textColor=MUTED),
            ]
            toc.dotsMinLevel = 0
            flow.append(toc)
            i += 1
            continue

        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s\-:|]+\|$", lines[i + 1].strip()):
            flush_para()
            rows = [split_row(s)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            flow.append(make_table(rows, width))
            flow.append(Spacer(1, 7))
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush_para()
            level = len(m.group(1))
            text = inline(m.group(2))
            style = {1: H1, 2: H2, 3: H3, 4: H4}[level]
            p = Paragraph(text, style)
            p._toc_level = level
            p._toc_text = m.group(2)
            flow.append(p)
            if level == 1:
                flow.append(Spacer(1, 2))
            i += 1
            continue

        if s.startswith("> "):
            flush_para()
            note = [s[2:]]
            i += 1
            while i < len(lines) and lines[i].strip().startswith("> "):
                note.append(lines[i].strip()[2:])
                i += 1
            flow.append(Paragraph(inline(" ".join(note)), NOTE))
            continue

        if s in ("---", "***"):
            flush_para()
            flow.append(Spacer(1, 2))
            flow.append(Table([[""]], colWidths=[width], rowHeights=[0.6],
                              style=TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.6, RULE)])))
            flow.append(Spacer(1, 6))
            i += 1
            continue

        mb = re.match(r"^[-*]\s+(.*)$", s)
        mn = re.match(r"^(\d+)[.)]\s+(.*)$", s)
        if mb or mn:
            flush_para()
            while i < len(lines):
                cur = lines[i].strip()
                mb2 = re.match(r"^[-*]\s+(.*)$", cur)
                mn2 = re.match(r"^(\d+)[.)]\s+(.*)$", cur)
                if mb2:
                    flow.append(Paragraph(inline(mb2.group(1)), BULLET, bulletText="•"))
                elif mn2:
                    flow.append(Paragraph(inline(mn2.group(2)), BULLET, bulletText=mn2.group(1) + "."))
                else:
                    break
                i += 1
            continue

        if s == "":
            flush_para()
            i += 1
            continue

        if s.startswith(":::"):
            flush_para()
            kind = s[3:].strip()
            i += 1
            chunk = []
            while i < len(lines) and not lines[i].strip().startswith(":::"):
                chunk.append(lines[i])
                i += 1
            i += 1
            if kind == "cover":
                flow.append(Spacer(1, 150))
                for raw in chunk:
                    line = raw.strip()
                    if not line:
                        flow.append(Spacer(1, 8))
                    elif line.startswith("## "):
                        flow.append(Paragraph(line[3:], COVER_S))
                        flow.append(Spacer(1, 26))
                    elif line.startswith("# "):
                        flow.append(Paragraph(line[2:], COVER_T))
                        flow.append(Spacer(1, 18))
                    else:
                        flow.append(Paragraph(inline(line), COVER_M))
                        flow.append(Spacer(1, 4))
            else:
                flow.extend(parse_text("\n".join(chunk), width))
            continue

        para.append(s)
        i += 1

    flush_para()
    return flow


def parse_text(text: str, width: float) -> list:
    tmp = SRC_DIR / "_chunk.md"
    tmp.write_text(text, encoding="utf-8")
    try:
        return parse(tmp, width)
    finally:
        tmp.unlink(missing_ok=True)


class Report(BaseDocTemplate):
    def __init__(self, filename, **kw):
        BaseDocTemplate.__init__(self, filename, pagesize=A4,
                                 leftMargin=22 * mm, rightMargin=20 * mm,
                                 topMargin=20 * mm, bottomMargin=18 * mm,
                                 title="Eclipse EP 4.7.1 ABR 算法说明", **kw)
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="n")
        self.addPageTemplates([PageTemplate(id="main", frames=[frame], onPage=decorate)])
        self._toc_entries = 0

    def afterFlowable(self, flowable):
        level = getattr(flowable, "_toc_level", None)
        if level and level in (1, 2):
            text = flowable._toc_text
            key = "bm" + hashlib.md5(text.encode("utf-8")).hexdigest()[:12]
            self.canv.bookmarkPage(key)
            self.notify("TOCEntry", (level - 1, text, self.page, key))


def decorate(canvas, doc):
    canvas.saveState()
    canvas.setFont(FONT_CN, 7.6)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, A4[1] - 12 * mm, "Interacoustics Eclipse EP 4.7.1 · ABR 算法说明")
    canvas.drawRightString(A4[0] - doc.rightMargin, A4[1] - 12 * mm, "内部技术文档")
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.5)
    canvas.line(doc.leftMargin, A4[1] - 14.5 * mm, A4[0] - doc.rightMargin, A4[1] - 14.5 * mm)
    canvas.line(doc.leftMargin, doc.bottomMargin - 6 * mm, A4[0] - doc.rightMargin, doc.bottomMargin - 6 * mm)
    canvas.drawCentredString(A4[0] / 2, doc.bottomMargin - 11 * mm, f"— {doc.page} —")
    canvas.restoreState()


def main() -> int:
    width = A4[0] - 42 * mm
    files = sorted(SRC_DIR.glob("*.md"))
    if not files:
        print("no sources")
        return 1
    story: list = []
    for idx, f in enumerate(files):
        story.extend(parse(f, width))
        if idx == 0:
            story.append(PageBreak())
    doc = Report(str(OUT))
    doc.multiBuild(story)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
