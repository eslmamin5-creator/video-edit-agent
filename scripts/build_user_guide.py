"""Build the user-facing PDF guides from docs/USER_GUIDE*.md.

Reproducible, documentation-only tooling: this script and its dependencies
(reportlab, arabic-reshaper, python-bidi) are never imported by the runtime
pipeline -- install them with ``pip install -e ".[docs]"``.

Usage:
    python scripts/build_user_guide.py              # builds English PDF only (Arabic PDF is locked)
    python scripts/build_user_guide.py --en-only    # builds English PDF only
    python scripts/build_user_guide.py --force-ar   # builds English PDF + regenerates Arabic PDF
    python scripts/build_user_guide.py --ar-only --force-ar

Protection rule (V1.0):
    `docs/video-edit-agent-user-guide-ar.pdf` is locked by default and is
    NEVER overwritten or regenerated unless `--force-ar` is passed explicitly.
"""
from __future__ import annotations

import argparse
import re
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"
FONT_CACHE_DIR = REPO_ROOT / ".fonts_cache"
ARABIC_FONT_NAME = "NotoNaskhArabic-Regular.ttf"
ARABIC_FONT_URL = (
    "https://raw.githubusercontent.com/google/fonts/main/ofl/"
    "notonaskharabic/NotoNaskhArabic%5Bwght%5D.ttf"
)

# Approved V1.0 Dark Visual Identity Palette
HEX_BG_NAVY = "#0B0F19"
HEX_CARD_BG = "#131A29"
HEX_CARD_ALT = "#0E1422"
HEX_CARD_BORDER = "#1E293B"
HEX_TEAL = "#14B8A6"
HEX_AMBER = "#F59E0B"
HEX_TEXT_PRIMARY = "#F8FAFC"
HEX_TEXT_MUTED = "#94A3B8"


def _fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def _require(module_name: str, extra_hint: str = "docs") -> None:
    try:
        __import__(module_name)
    except ImportError:
        _fail(
            f"missing dependency '{module_name}'. Install PDF-build tooling "
            f'with:  pip install -e ".[{extra_hint}]"'
        )


def _system_arabic_font_candidates() -> list[Path]:
    return [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("C:/Windows/Fonts/tahoma.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        Path("/System/Library/Fonts/GeezaPro.ttc"),
    ]


def _ensure_arabic_font() -> Path:
    """Return a usable Arabic TTF path (cached OFL font, system font fallback, or one-time download)."""
    FONT_CACHE_DIR.mkdir(exist_ok=True)
    cached = FONT_CACHE_DIR / ARABIC_FONT_NAME
    if cached.exists() and cached.stat().st_size > 0:
        return cached
    for candidate in _system_arabic_font_candidates():
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    try:
        print(f"Downloading Arabic font (one-time, OFL-licensed) to {cached} ...")
        urllib.request.urlretrieve(ARABIC_FONT_URL, cached)
        if cached.stat().st_size == 0:
            raise OSError("downloaded file is empty")
        return cached
    except Exception as exc:  # noqa: BLE001 - report clearly, don't crash cryptically
        if cached.exists():
            cached.unlink()
        _fail(
            "could not obtain an Arabic-capable font and none is cached or installed locally. "
            f"Network download failed ({exc}). Fix by either: (1) running "
            "this script again with network access, or (2) manually placing "
            f"any Arabic-capable TTF file at {cached}."
        )
    raise AssertionError("unreachable")


def _register_unicode_fonts(pdfmetrics, ttfont_cls) -> tuple[str, str, str]:
    """Register Unicode-capable sans, bold, and monospace TTF fonts when available on the host,
    falling back cleanly to ReportLab's built-in Helvetica / Courier families."""
    sans_pairs = [
        (Path("C:/Windows/Fonts/segoeui.ttf"), Path("C:/Windows/Fonts/segoeuib.ttf")),
        (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
        (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ),
    ]
    mono_candidates = [
        Path("C:/Windows/Fonts/consola.ttf"),
        Path("C:/Windows/Fonts/cour.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
    ]

    base_font = "Helvetica"
    bold_font = "Helvetica-Bold"
    mono_font = "Courier"

    for reg_path, bold_path in sans_pairs:
        if reg_path.is_file() and bold_path.is_file():
            pdfmetrics.registerFont(ttfont_cls("GuideSans", str(reg_path)))
            pdfmetrics.registerFont(ttfont_cls("GuideSansBold", str(bold_path)))
            pdfmetrics.registerFontFamily(
                "GuideSans",
                normal="GuideSans",
                bold="GuideSansBold",
                italic="GuideSans",
                boldItalic="GuideSansBold",
            )
            base_font = "GuideSans"
            bold_font = "GuideSansBold"
            break

    for mono_path in mono_candidates:
        if mono_path.is_file():
            pdfmetrics.registerFont(ttfont_cls("GuideMono", str(mono_path)))
            mono_font = "GuideMono"
            break

    return base_font, bold_font, mono_font


# --- Minimal Markdown model -------------------------------------------------


class Block:
    pass


class Heading(Block):
    def __init__(self, level: int, text: str):
        self.level = level
        self.text = text


class Paragraph(Block):
    def __init__(self, text: str):
        self.text = text


class BulletList(Block):
    def __init__(self, items: list[str], *, ordered: bool = False, numbers: list[str] | None = None):
        self.items = items
        self.ordered = ordered
        self.numbers = numbers or [str(k) for k in range(1, len(items) + 1)]


class Table(Block):
    def __init__(self, header: list[str], rows: list[list[str]]):
        self.header = header
        self.rows = rows


class CodeBlock(Block):
    def __init__(self, lines: list[str], lang: str = ""):
        self.lines = lines
        self.lang = lang


class Quote(Block):
    def __init__(self, text: str):
        self.text = text


_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
_INLINE_SPAN_RE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\*([^*]+?)\*")
_ORDERED_ITEM_RE = re.compile(r"^(\d+)\.\s+(.+)$")


def _escape_xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _render_inline(
    text: str,
    *,
    rtl: bool,
    arabic_font: str = "Helvetica",
    code_font: str = "Courier",
    code_color: str | None = None,
    bold_color: str | None = None,
) -> str:
    """Turn Markdown inline syntax into reportlab markup without corrupting XML tags during bidi shaping."""

    def shape(segment: str) -> str:
        escaped = _escape_xml(segment)
        if not _has_arabic(escaped):
            return escaped
        shaped = _shape_arabic(escaped)
        if rtl:
            return shaped
        return f"<font face='{arabic_font}'>{shaped}</font>"

    text = _LINK_RE.sub(r"\1", text)

    def render_runs(segment: str, *, in_bold: bool = False, in_italic: bool = False) -> str:
        out: list[str] = []
        idx = 0
        for match in _INLINE_SPAN_RE.finditer(segment):
            if match.start() > idx:
                out.append(shape(segment[idx : match.start()]))
            if match.group(1) is not None and not in_bold:
                inner = render_runs(match.group(1), in_bold=True, in_italic=in_italic)
                if bold_color:
                    out.append(f"<font color='{bold_color}'><b>{inner}</b></font>")
                else:
                    out.append(f"<b>{inner}</b>")
            elif match.group(2) is not None:
                code_text = match.group(2)
                code_face = arabic_font if _has_arabic(code_text) else code_font
                if code_color:
                    out.append(f"<font face='{code_face}' color='{code_color}'>{shape(code_text)}</font>")
                else:
                    out.append(f"<font face='{code_face}'>{shape(code_text)}</font>")
            elif match.group(3) is not None and not in_italic:
                inner = render_runs(match.group(3), in_bold=in_bold, in_italic=True)
                out.append(f"<i>{inner}</i>")
            else:
                out.append(shape(match.group(0)))
            idx = match.end()
        if idx < len(segment):
            out.append(shape(segment[idx:]))
        return "".join(out)

    return render_runs(text)


def _is_block_starter(stripped: str) -> bool:
    return (
        stripped.startswith(("#", ">", "|", "```", "- ", "* "))
        or _ORDERED_ITEM_RE.match(stripped) is not None
    )


def parse_markdown(md_text: str) -> list[Block]:
    lines = md_text.splitlines()
    blocks: list[Block] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # skip closing fence
            blocks.append(CodeBlock(code_lines, lang=lang))
            continue

        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            text = stripped.lstrip("#").strip()
            blocks.append(Heading(level, text))
            i += 1
            continue

        if stripped.startswith(">"):
            quote_lines = [stripped.lstrip(">").strip()]
            i += 1
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append(Quote(" ".join(q for q in quote_lines if q)))
            continue

        if stripped.startswith("|"):
            table_lines = []
            while i < n and lines[i].strip().startswith("|"):
                table_lines.append(lines[i].strip())
                i += 1
            rows = [
                [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", tl.strip("|"))]
                for tl in table_lines
            ]
            header = rows[0]
            body = [r for r in rows[2:]] if len(rows) > 2 else []
            blocks.append(Table(header, body))
            continue

        if stripped.startswith(("- ", "* ")):
            items: list[str] = []
            while i < n and lines[i].strip():
                line_stripped = lines[i].strip()
                if line_stripped.startswith(("- ", "* ")):
                    items.append(line_stripped[2:].strip())
                    i += 1
                elif not _is_block_starter(line_stripped):
                    items[-1] = f"{items[-1]} {line_stripped}"
                    i += 1
                else:
                    break
            blocks.append(BulletList(items, ordered=False))
            continue

        ord_match = _ORDERED_ITEM_RE.match(stripped)
        if ord_match is not None:
            ord_items: list[str] = []
            ord_nums: list[str] = []
            while i < n and lines[i].strip():
                line_stripped = lines[i].strip()
                m = _ORDERED_ITEM_RE.match(line_stripped)
                if m is not None:
                    ord_nums.append(m.group(1))
                    ord_items.append(m.group(2).strip())
                    i += 1
                elif not _is_block_starter(line_stripped):
                    ord_items[-1] = f"{ord_items[-1]} {line_stripped}"
                    i += 1
                else:
                    break
            blocks.append(BulletList(ord_items, ordered=True, numbers=ord_nums))
            continue

        para_lines = [stripped]
        i += 1
        while i < n and lines[i].strip() and not _is_block_starter(lines[i].strip()):
            para_lines.append(lines[i].strip())
            i += 1
        blocks.append(Paragraph(" ".join(para_lines)))

    return blocks


# --- PDF rendering (V1.0 Dark Visual Identity) ------------------------------


def _shape_arabic(text: str) -> str:
    import arabic_reshaper
    from bidi.algorithm import get_display

    return get_display(arabic_reshaper.reshape(text))


def _has_arabic(text: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in text)


def render_pdf(blocks: list[Block], output_path: Path, *, rtl: bool, title: str) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        BaseDocTemplate,
        Frame,
        HRFlowable,
        KeepTogether,
        PageTemplate,
        Spacer,
        TableStyle,
    )
    from reportlab.platypus import (
        Paragraph as RLParagraph,
    )
    from reportlab.platypus import (
        Table as RLTable,
    )

    bg_navy = colors.HexColor(HEX_BG_NAVY)
    card_bg = colors.HexColor(HEX_CARD_BG)
    card_alt = colors.HexColor(HEX_CARD_ALT)
    card_border = colors.HexColor(HEX_CARD_BORDER)
    accent_teal = colors.HexColor(HEX_TEAL)
    accent_amber = colors.HexColor(HEX_AMBER)
    text_primary = colors.HexColor(HEX_TEXT_PRIMARY)
    text_muted = colors.HexColor(HEX_TEXT_MUTED)

    base_font, bold_font, mono_font = _register_unicode_fonts(pdfmetrics, TTFont)
    align = TA_RIGHT if rtl else TA_LEFT
    margin = 1.75 * cm
    content_width = A4[0] - 2 * margin

    font_path = _ensure_arabic_font()
    pdfmetrics.registerFont(TTFont("ArabicBody", str(font_path)))
    arabic_font = "ArabicBody"

    if rtl:
        base_font = "ArabicBody"
        bold_font = "ArabicBody"

    def maybe_shape(text: str) -> str:
        return _shape_arabic(text) if rtl and _has_arabic(text) else text

    styles = getSampleStyleSheet()

    hero_badge_style = ParagraphStyle(
        "GuideHeroBadge",
        parent=styles["BodyText"],
        fontName=bold_font,
        fontSize=8.5,
        leading=12,
        alignment=align,
        textColor=accent_teal,
        spaceAfter=4,
    )
    h1_style = ParagraphStyle(
        "GuideH1",
        parent=styles["Title"],
        fontName=bold_font,
        fontSize=19,
        leading=24,
        alignment=align,
        textColor=text_primary,
        spaceAfter=4,
        spaceBefore=0,
    )
    hero_sub_style = ParagraphStyle(
        "GuideHeroSub",
        parent=styles["BodyText"],
        fontName=base_font,
        fontSize=9,
        leading=13,
        alignment=align,
        textColor=text_muted,
        spaceAfter=0,
    )
    h2_style = ParagraphStyle(
        "GuideH2",
        parent=styles["Heading2"],
        fontName=bold_font,
        fontSize=13.5,
        leading=18,
        alignment=align,
        textColor=accent_teal,
        spaceBefore=14,
        spaceAfter=4,
        keepWithNext=True,
    )
    h3_style = ParagraphStyle(
        "GuideH3",
        parent=styles["Heading3"],
        fontName=bold_font,
        fontSize=10.8,
        leading=15,
        alignment=align,
        textColor=accent_amber,
        spaceBefore=10,
        spaceAfter=4,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "GuideBody",
        parent=styles["BodyText"],
        fontName=base_font,
        fontSize=9.6,
        leading=14.6,
        alignment=align,
        textColor=text_primary,
        spaceAfter=7,
    )
    muted_body_style = ParagraphStyle(
        "GuideMutedBody",
        parent=body_style,
        textColor=text_muted,
        fontSize=9.0,
        leading=13.5,
    )
    bullet_style = ParagraphStyle(
        "GuideBullet",
        parent=body_style,
        leftIndent=0 if rtl else 12,
        rightIndent=12 if rtl else 0,
        spaceAfter=4.5,
    )
    quote_text_style = ParagraphStyle(
        "GuideQuoteText",
        parent=body_style,
        fontSize=9.3,
        leading=14.2,
        textColor=text_primary,
        spaceAfter=0,
    )
    cmd_header_style = ParagraphStyle(
        "GuideCmdHeader",
        parent=body_style,
        fontName=bold_font,
        fontSize=7.8,
        leading=10,
        textColor=accent_amber,
        spaceAfter=4,
    )
    cmd_line_style = ParagraphStyle(
        "GuideCmdLine",
        parent=body_style,
        fontName=mono_font,
        fontSize=8.4,
        leading=12.4,
        alignment=TA_LEFT,
        textColor=text_primary,
        spaceAfter=0,
    )

    def fmt_inline(raw: str, *, quote_mode: bool = False) -> str:
        return _render_inline(
            raw,
            rtl=rtl,
            arabic_font=arabic_font,
            code_font=mono_font,
            code_color=HEX_TEAL,
            bold_color=HEX_AMBER if quote_mode else HEX_TEXT_PRIMARY,
        )

    def render_code_line(raw_line: str) -> str:
        if not raw_line.strip():
            return "&nbsp;"
        leading_spaces = len(raw_line) - len(raw_line.lstrip(" "))
        indent = "&nbsp;" * leading_spaces
        content = raw_line.lstrip(" ")
        escaped = _escape_xml(content)
        if _has_arabic(escaped):
            shaped = _shape_arabic(escaped)
            styled = f"<font face='{arabic_font}'>{shaped}</font>"
        else:
            styled = escaped
        if content.startswith("#"):
            return f"{indent}<font color='{HEX_TEXT_MUTED}'>{styled}</font>"
        return f"{indent}{styled}"

    story = []
    for block in blocks:
        if isinstance(block, Heading):
            text = fmt_inline(block.text)
            if block.level == 1:
                badge = RLParagraph(
                    maybe_shape("GUIDE V1.0 · VIDEO EDIT AGENT — CLAUDE CODE + REMOTION + WHISPER + FFMPEG"),
                    hero_badge_style,
                )
                title_para = RLParagraph(text, h1_style)
                sub_para = RLParagraph(
                    maybe_shape("Local-first AI video editing, dialect-preserving Arabic captions, and Review-First Remotion Studio."),
                    hero_sub_style,
                )
                hero_card = RLTable(
                    [[[badge, title_para, sub_para]]],
                    colWidths=[content_width],
                    hAlign="RIGHT" if rtl else "LEFT",
                )
                hero_card.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, -1), card_bg),
                            ("BOX", (0, 0), (-1, -1), 0.8, card_border),
                            ("LINEABOVE", (0, 0), (-1, 0), 2.2, accent_teal),
                            ("LEFTPADDING", (0, 0), (-1, -1), 14),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 14),
                            ("TOPPADDING", (0, 0), (-1, -1), 12),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                        ]
                    )
                )
                story.append(hero_card)
                story.append(Spacer(1, 10))
            elif block.level == 2:
                story.append(
                    KeepTogether(
                        [
                            RLParagraph(text, h2_style),
                            HRFlowable(
                                width="100%",
                                thickness=1.1,
                                color=accent_teal,
                                spaceBefore=0,
                                spaceAfter=8,
                            ),
                        ]
                    )
                )
            else:
                story.append(RLParagraph(text, h3_style))

        elif isinstance(block, Paragraph):
            is_italic_lead = (
                block.text.startswith("*")
                and block.text.endswith("*")
                and not block.text.startswith("**")
            )
            style = muted_body_style if is_italic_lead else body_style
            story.append(RLParagraph(fmt_inline(block.text), style))

        elif isinstance(block, Quote):
            q_para = RLParagraph(fmt_inline(block.text, quote_mode=True), quote_text_style)
            accent_edge = "LINERIGHT" if rtl else "LINEBEFORE"
            quote_card = RLTable(
                [[q_para]],
                colWidths=[content_width],
                hAlign="RIGHT" if rtl else "LEFT",
            )
            quote_card.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), card_bg),
                        ("BOX", (0, 0), (-1, -1), 0.7, card_border),
                        (accent_edge, (0, 0), (0, -1), 2.6, accent_amber),
                        ("LEFTPADDING", (0, 0), (-1, -1), 12),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                        ("TOPPADDING", (0, 0), (-1, -1), 9),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                    ]
                )
            )
            story.append(quote_card)
            story.append(Spacer(1, 8))

        elif isinstance(block, BulletList):
            for idx, item in enumerate(block.items):
                rendered_item = fmt_inline(item)
                if block.ordered:
                    num_label = block.numbers[idx] if idx < len(block.numbers) else str(idx + 1)
                    marker = f"<font color='{HEX_TEAL}'><b>{num_label}.</b></font>"
                else:
                    marker = f"<font color='{HEX_TEAL}'><b>•</b></font>"
                line_html = f"{marker} {rendered_item}" if not rtl else f"{rendered_item} {marker}"
                story.append(RLParagraph(line_html, bullet_style))
            story.append(Spacer(1, 5))

        elif isinstance(block, CodeBlock):
            label_map = {
                "bash": "CLI COMMANDS",
                "powershell": "POWERSHELL COMMANDS",
                "text": "PROMPT / WORKFLOW",
            }
            box_label = label_map.get(block.lang.lower(), "COMMANDS")
            code_html = "<br/>".join(render_code_line(ln) for ln in block.lines)
            cell_flowables = [
                RLParagraph(box_label, cmd_header_style),
                RLParagraph(code_html, cmd_line_style),
            ]
            accent_edge = "LINERIGHT" if rtl else "LINEBEFORE"
            cmd_card = RLTable(
                [[cell_flowables]],
                colWidths=[content_width],
                hAlign="RIGHT" if rtl else "LEFT",
            )
            cmd_card.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), card_bg),
                        ("BOX", (0, 0), (-1, -1), 0.8, card_border),
                        (accent_edge, (0, 0), (0, -1), 2.6, accent_teal),
                        ("LEFTPADDING", (0, 0), (-1, -1), 12),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                        ("TOPPADDING", (0, 0), (-1, -1), 8),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                    ]
                )
            )
            story.append(cmd_card)
            story.append(Spacer(1, 9))

        elif isinstance(block, Table):
            col_count = len(block.header)
            norm_rows = [
                (r + [""] * col_count)[:col_count]
                for r in block.rows
            ]
            # Balanced column weights (sqrt-damped so one verbose column never crushes narrow columns)
            weights = [
                max(
                    10.0,
                    min(
                        60.0,
                        float(max([len(block.header[c])] + [len(r[c]) for r in norm_rows] or [1])),
                    ),
                )
                for c in range(col_count)
            ]
            total_weight = sum(weights) or float(col_count)
            col_widths = [content_width * w / total_weight for w in weights]

            header_cell_style = ParagraphStyle(
                "TableHeaderCell",
                parent=body_style,
                fontName=bold_font,
                fontSize=8.5,
                leading=11.5,
                textColor=accent_teal,
                alignment=align,
                spaceAfter=0,
            )
            primary_cell_style = ParagraphStyle(
                "TablePrimaryCell",
                parent=body_style,
                fontName=base_font,
                fontSize=8.3,
                leading=11.8,
                textColor=text_primary,
                alignment=align,
                spaceAfter=0,
            )
            secondary_cell_style = ParagraphStyle(
                "TableSecondaryCell",
                parent=primary_cell_style,
                textColor=text_muted,
            )

            header_cells = [RLParagraph(fmt_inline(c), header_cell_style) for c in block.header]
            data = [header_cells]
            for r in norm_rows:
                row_cells = []
                for c_idx, cell_raw in enumerate(r):
                    c_style = primary_cell_style if c_idx == 0 or col_count <= 2 else secondary_cell_style
                    if "**" in cell_raw or "`" in cell_raw:
                        c_style = primary_cell_style
                    row_cells.append(RLParagraph(fmt_inline(cell_raw), c_style))
                data.append(row_cells)

            tbl = RLTable(
                data,
                colWidths=col_widths,
                hAlign="RIGHT" if rtl else "LEFT",
                repeatRows=1,
            )
            tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), card_bg),
                        ("LINEBELOW", (0, 0), (-1, 0), 1.1, accent_teal),
                        ("GRID", (0, 0), (-1, -1), 0.5, card_border),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, card_alt]),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.append(tbl)
            story.append(Spacer(1, 10))

    def _paint_dark_page(canvas, doc):
        canvas.saveState()
        # Full-bleed dark navy background (#0B0F19)
        canvas.setFillColor(bg_navy)
        canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)

        # Subtle footer rule + metadata
        footer_y = 1.15 * cm
        canvas.setStrokeColor(card_border)
        canvas.setLineWidth(0.6)
        canvas.line(margin, footer_y + 0.35 * cm, A4[0] - margin, footer_y + 0.35 * cm)

        canvas.setFont(base_font, 7.8)
        canvas.setFillColor(text_muted)
        left_label = maybe_shape(f"VIDEO EDIT AGENT V1.0 — {title.upper()}")
        page_label = f"Page {doc.page}"
        canvas.drawString(margin, footer_y, left_label)
        canvas.drawRightString(A4[0] - margin, footer_y, page_label)
        canvas.restoreState()

    doc = BaseDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=1.85 * cm,
        title=f"video-edit-agent V1.0 — {title}",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body")
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame], onPage=_paint_dark_page)])
    doc.build(story)


def build_guide(md_path: Path, output_path: Path, *, rtl: bool, title: str) -> None:
    if not md_path.exists():
        _fail(f"source Markdown file not found: {md_path}")
    blocks = parse_markdown(md_path.read_text(encoding="utf-8"))
    render_pdf(blocks, output_path, rtl=rtl, title=title)
    print(f"Built {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--en-only", action="store_true", help="Build only the English PDF guide.")
    parser.add_argument("--ar-only", action="store_true", help="Target only the Arabic PDF (requires --force-ar).")
    parser.add_argument(
        "--force-ar",
        action="store_true",
        help="Explicitly unlock and regenerate docs/video-edit-agent-user-guide-ar.pdf.",
    )
    args = parser.parse_args()

    _require("reportlab")

    build_en = not args.ar_only
    ar_pdf_path = DOCS_DIR / "video-edit-agent-user-guide-ar.pdf"

    if build_en:
        build_guide(
            DOCS_DIR / "USER_GUIDE.md",
            DOCS_DIR / "video-edit-agent-user-guide.pdf",
            rtl=False,
            title="User Guide",
        )

    if not args.en_only:
        if args.force_ar:
            _require("arabic_reshaper")
            _require("bidi", extra_hint="docs")
            build_guide(
                DOCS_DIR / "USER_GUIDE.ar.md",
                ar_pdf_path,
                rtl=True,
                title="دليل المستخدم",
            )
        else:
            print(
                f"Skipping locked Arabic PDF: {ar_pdf_path} "
                "(protected by default; pass --force-ar explicitly to regenerate)."
            )


if __name__ == "__main__":
    main()
