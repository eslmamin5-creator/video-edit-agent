"""Build the user-facing dark-mode PDF guides from docs/USER_GUIDE.md and docs/USER_GUIDE.ar.md.

Primary renderer: modern HTML5/CSS3 (full RTL Arabic HarfBuzz shaping, side-by-side
Before/After Visual Proof cards, and V1.0 dark visual identity) printed to PDF via a local
headless Chromium / Chrome / Microsoft Edge binary.
Fallback renderer: ReportLab dark-theme builder (preserving offline CI portability and
unit-tested ``_render_inline`` helpers).

Usage:
    python scripts/build_user_guide.py              # builds both English and Arabic dark PDFs
    python scripts/build_user_guide.py --en-only    # builds English PDF only
    python scripts/build_user_guide.py --ar-only    # builds Arabic PDF only
"""
from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
AUTHOR_SIGNATURE = "Eslam Amin · AI Systems Builder"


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
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/tahoma.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        Path("/System/Library/Fonts/GeezaPro.ttc"),
    ]


def _ensure_arabic_font() -> Path:
    """Return a usable Arabic TTF path (cached OFL font, system font, or one-time download)."""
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
    except Exception as exc:  # noqa: BLE001
        if cached.exists():
            cached.unlink()
        _fail(
            "could not obtain an Arabic-capable font and none is cached or installed locally. "
            f"Network download failed ({exc}). Place an Arabic TTF file at {cached}."
        )
    raise AssertionError("unreachable")


# --- Minimal Markdown AST ---------------------------------------------------


class Block:
    pass


class Divider(Block):
    pass


class Heading(Block):
    def __init__(self, level: int, text: str):
        self.level = level
        self.text = text


class Paragraph(Block):
    def __init__(self, text: str):
        self.text = text


class BulletList(Block):
    def __init__(
        self,
        items: list[str],
        *,
        ordered: bool = False,
        numbers: list[str] | None = None,
    ):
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


class ImageBlock(Block):
    def __init__(self, alt: str, src: str):
        self.alt = alt
        self.src = src


_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_STANDALONE_IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")
_LEADING_IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)\s*(?:<br\s*/?>)?\s*(.*)$", re.DOTALL)
_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)]*)\)")
_INLINE_SPAN_RE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\*([^*]+?)\*")
_ORDERED_ITEM_RE = re.compile(r"^(\d+)\.\s+(.+)$")
_HR_RE = re.compile(r"^-{3,}$|^\*{3,}$|^_{3,}$")
_PROOF_SLOT_RE = re.compile(r"^`?\[([^\]]+)\]`?\s*(.*)$", re.DOTALL)
_HTML_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)


def _escape_xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _shape_arabic(text: str) -> str:
    import arabic_reshaper
    from bidi.algorithm import get_display

    return get_display(arabic_reshaper.reshape(text))


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06ff" for ch in text)


def _render_inline(
    text: str,
    *,
    rtl: bool,
    arabic_font: str = "Helvetica",
    code_font: str = "Courier",
    code_color: str | None = None,
    bold_color: str | None = None,
) -> str:
    """Turn Markdown inline syntax into ReportLab markup without corrupting XML tags."""

    def shape(segment: str) -> str:
        escaped = _escape_xml(segment)
        if not _has_arabic(escaped):
            return escaped
        shaped = _shape_arabic(escaped)
        if rtl:
            return shaped
        return f"<font face='{arabic_font}'>{shaped}</font>"

    text = _IMAGE_RE.sub(lambda m: f"[{m.group(1)}]" if m.group(1) else "", text)
    text = _HTML_BR_RE.sub(" ", text)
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
                    out.append(
                        f"<font face='{code_face}' color='{code_color}'>{shape(code_text)}</font>"
                    )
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
        _HR_RE.match(stripped) is not None
        or _STANDALONE_IMAGE_RE.match(stripped) is not None
        or stripped.startswith(("#", ">", "|", "```", "- ", "* "))
        or _ORDERED_ITEM_RE.match(stripped) is not None
    )


def parse_markdown(md_text: str) -> list[Block]:
    lines = md_text.splitlines()
    blocks: list[Block] = []
    i = 0
    n = len(lines)
    while i < n:
        stripped = lines[i].strip()

        if not stripped:
            i += 1
            continue

        if _HR_RE.match(stripped):
            blocks.append(Divider())
            i += 1
            continue

        img_match = _STANDALONE_IMAGE_RE.match(stripped)
        if img_match is not None:
            blocks.append(ImageBlock(img_match.group(1).strip(), img_match.group(2).strip()))
            i += 1
            continue

        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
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
                [
                    cell.strip().replace(r"\|", "|")
                    for cell in re.split(r"(?<!\\)\|", tl.strip("|"))
                ]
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


def _is_before_after_table(tbl: Table) -> bool:
    if len(tbl.header) != 2 or not tbl.rows:
        return False
    h0 = tbl.header[0].lower()
    h1 = tbl.header[1].lower()
    is_before = "قبل" in h0 or "before" in h0
    is_after = "بعد" in h1 or "after" in h1
    return is_before and is_after


_NEW_PAGE_STATION_RE = re.compile(r"^(?:المحطة|Station)\s+[2-5]\b", re.IGNORECASE)


def _is_new_page_station_h2(text: str) -> bool:
    return _NEW_PAGE_STATION_RE.match(text.strip()) is not None


def _is_closing_h2(text: str) -> bool:
    lowered = text.strip().lower()
    return "ابدأ اليوم" in text or "start today" in lowered


def _is_connect_h3(text: str) -> bool:
    lowered = text.strip().lower()
    return "تواصل وتابع" in text or "follow & connect" in lowered


# --- Modern HTML5/CSS3 Dark PDF Renderer (Primary) --------------------------


def _find_headless_browser() -> Path | None:
    env_browser = os.environ.get("VIDEOEDIT_PDF_BROWSER")
    if env_browser and Path(env_browser).is_file():
        return Path(env_browser)

    candidates = [
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
        Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ]
    for path in candidates:
        if path.is_file():
            return path

    for binary in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "msedge"):
        found = shutil.which(binary)
        if found:
            return Path(found)
    return None


def _resolve_asset_path(raw_src: str, base_dir: Path) -> Path | None:
    src = raw_src.strip()
    if not src or src.startswith(("http://", "https://", "data:")):
        return None
    candidate = (base_dir / src).resolve()
    if candidate.is_file():
        return candidate
    repo_candidate = (REPO_ROOT / src).resolve()
    if repo_candidate.is_file():
        return repo_candidate
    return None


def _render_html_inline(text: str, *, base_dir: Path = DOCS_DIR) -> str:
    """Convert inline Markdown spans (images, links, bold, italic, inline code) into safe HTML5."""
    tokens: list[tuple[str, str]] = []

    def _stash_image(match: re.Match[str]) -> str:
        alt = match.group(1).strip()
        src = match.group(2).strip()
        token = f"\x00IMG{len(tokens)}\x00"
        resolved = _resolve_asset_path(src, base_dir)
        if resolved is not None:
            uri = html.escape(resolved.as_uri(), quote=True)
            rendered = f'<img src="{uri}" alt="{html.escape(alt, quote=True)}" class="inline-img" />'
        else:
            rendered = f'<span class="frame-caption">{html.escape(alt)}</span>'
        tokens.append((token, rendered))
        return token

    def _stash_link(match: re.Match[str]) -> str:
        label = match.group(1).strip()
        href = match.group(2).strip()
        token = f"\x00LINK{len(tokens)}\x00"
        inner_label = _render_html_spans(label)
        if href.startswith(("http://", "https://", "mailto:")):
            safe_href = html.escape(href, quote=True)
            rendered = f'<a href="{safe_href}" class="md-link" dir="auto"><bdi>{inner_label}</bdi></a>'
        else:
            rendered = f'<span class="md-link" dir="auto"><bdi>{inner_label}</bdi></span>'
        tokens.append((token, rendered))
        return token

    cleaned = _HTML_BR_RE.sub("\x00BR\x00", text)
    staged = _IMAGE_RE.sub(_stash_image, cleaned)
    staged = _LINK_RE.sub(_stash_link, staged)
    rendered_text = _render_html_spans(staged)
    rendered_text = re.sub(
        r"(\x00LINK\d+\x00)\s*[·•]\s*(?=\x00LINK\d+\x00)",
        r'\1<span class="link-sep" aria-hidden="true">·</span>',
        rendered_text,
    )
    rendered_text = rendered_text.replace("\x00BR\x00", "<br/>")
    for token, replacement in tokens:
        rendered_text = rendered_text.replace(token, replacement)
    return rendered_text


def _render_html_spans(segment: str, *, in_bold: bool = False, in_italic: bool = False) -> str:
    out: list[str] = []
    idx = 0
    for match in _INLINE_SPAN_RE.finditer(segment):
        if match.start() > idx:
            out.append(html.escape(segment[idx : match.start()]))
        if match.group(1) is not None and not in_bold:
            inner = _render_html_spans(match.group(1), in_bold=True, in_italic=in_italic)
            out.append(f"<strong>{inner}</strong>")
        elif match.group(2) is not None:
            code_txt = html.escape(match.group(2))
            out.append(f'<code class="inline-code" dir="ltr">{code_txt}</code>')
        elif match.group(3) is not None and not in_italic:
            inner = _render_html_spans(match.group(3), in_bold=in_bold, in_italic=True)
            out.append(f"<em>{inner}</em>")
        else:
            out.append(html.escape(match.group(0)))
        idx = match.end()
    if idx < len(segment):
        out.append(html.escape(segment[idx:]))
    return "".join(out)


def _parse_proof_cell(
    cell_text: str, base_dir: Path
) -> tuple[tuple[str, str] | None, str | None, str]:
    """Return ((img_uri, img_alt) | None, slot_placeholder | None, description)."""
    stripped = cell_text.strip()
    img_match = _LEADING_IMAGE_RE.match(stripped)
    if img_match is not None:
        alt = img_match.group(1).strip()
        raw_src = img_match.group(2).strip()
        remainder = img_match.group(3).strip()
        resolved = _resolve_asset_path(raw_src, base_dir)
        if resolved is not None:
            return (resolved.as_uri(), alt), None, remainder
        return None, alt or raw_src, remainder

    match = _PROOF_SLOT_RE.match(stripped)
    if not match:
        return None, None, stripped
    slot_title = match.group(1).strip()
    remainder = match.group(2).strip()
    return None, slot_title, remainder


def _clean_proof_heading(raw_header: str, *, base_dir: Path = DOCS_DIR) -> str:
    cleaned = raw_header.replace("🔴", "").replace("🟢", "").strip()
    cleaned = re.sub(
        r"^(?:قبل\s*\(Before\)|بعد\s*\(After\)|Before|After)\s*[—–-]\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    return _render_html_inline(cleaned, base_dir=base_dir)


def _arabic_font_faces_css() -> str:
    rules: list[str] = []
    dubai_weights = [
        (Path("C:/Windows/Fonts/DUBAI-REGULAR.TTF"), 400),
        (Path("C:/Windows/Fonts/DUBAI-MEDIUM.TTF"), 500),
        (Path("C:/Windows/Fonts/DUBAI-BOLD.TTF"), 700),
    ]
    for font_file, weight in dubai_weights:
        if font_file.is_file():
            rules.append(
                f"""
        @font-face {{
            font-family: 'DubaiLocal';
            src: url('{font_file.resolve().as_uri()}') format('truetype');
            font-weight: {weight};
            font-style: normal;
        }}"""
            )
    if Path("C:/Windows/Fonts/DUBAI-BOLD.TTF").is_file():
        bold_uri = Path("C:/Windows/Fonts/DUBAI-BOLD.TTF").resolve().as_uri()
        rules.append(
            f"""
        @font-face {{
            font-family: 'DubaiLocal';
            src: url('{bold_uri}') format('truetype');
            font-weight: 800;
            font-style: normal;
        }}"""
        )

    cached_font = FONT_CACHE_DIR / ARABIC_FONT_NAME
    if cached_font.is_file():
        font_uri = cached_font.resolve().as_uri()
        rules.append(
            f"""
        @font-face {{
            font-family: 'NotoNaskhCached';
            src: url('{font_uri}') format('truetype');
            font-weight: 100 900;
            font-style: normal;
        }}"""
        )
    return "\n".join(rules)


def build_guide_html(
    blocks: list[Block], *, rtl: bool, title: str, base_dir: Path = DOCS_DIR
) -> str:
    lang = "ar" if rtl else "en"
    direction = "rtl" if rtl else "ltr"
    font_face_css = _arabic_font_faces_css()

    badge_text = (
        "الإصدار V1.0 · استوديو المونتاج والإخراج الإبداعي المحلي داخل CLAUDE CODE"
        if rtl
        else "RELEASE V1.0 · LOCAL AI VIDEO EDITOR & CREATIVE DIRECTOR INSIDE CLAUDE CODE"
    )
    proof_ribbon = (
        "دليل إثبات بصري · مقارنة قبل / بعد"
        if rtl
        else "VISUAL PROOF · BEFORE / AFTER COMPARISON"
    )
    studio_ribbon = (
        "معاينة المتصفح التفاعلية الحية · REMOTION STUDIO"
        if rtl
        else "LIVE INTERACTIVE BROWSER PREVIEW · REMOTION STUDIO"
    )
    before_pill_html = (
        '<span class="proof-pill pill-before" dir="rtl">'
        '<span class="pill-ar" lang="ar" dir="rtl">قبل</span>'
        '<span class="pill-sep" aria-hidden="true">·</span>'
        '<span class="pill-en" lang="en" dir="ltr">BEFORE</span>'
        "</span>"
        if rtl
        else '<span class="proof-pill pill-before" dir="ltr">'
        '<span class="pill-en" lang="en" dir="ltr">BEFORE</span>'
        "</span>"
    )
    after_pill_html = (
        '<span class="proof-pill pill-after" dir="rtl">'
        '<span class="pill-ar" lang="ar" dir="rtl">بعد</span>'
        '<span class="pill-sep" aria-hidden="true">·</span>'
        '<span class="pill-en" lang="en" dir="ltr">AFTER</span>'
        "</span>"
        if rtl
        else '<span class="proof-pill pill-after" dir="ltr">'
        '<span class="pill-en" lang="en" dir="ltr">AFTER</span>'
        "</span>"
    )
    footer_left = (
        f"VIDEO EDIT AGENT V1.0 — {title}"
        if not rtl
        else f"{title} — VIDEO EDIT AGENT V1.0"
    )

    body_parts: list[str] = []
    idx = 0
    total = len(blocks)
    in_closing_section = False
    in_connect_card = False

    def _close_open_sections(*, close_closing: bool = True) -> None:
        nonlocal in_closing_section, in_connect_card
        if in_connect_card:
            body_parts.append("</div>")
            in_connect_card = False
        if close_closing and in_closing_section:
            body_parts.append("</section>")
            in_closing_section = False

    while idx < total:
        block = blocks[idx]

        if isinstance(block, Divider):
            next_block = blocks[idx + 1] if (idx + 1 < total) else None
            if (
                isinstance(next_block, Heading)
                and next_block.level == 2
                and (_is_new_page_station_h2(next_block.text) or _is_closing_h2(next_block.text))
            ):
                idx += 1
                continue
            body_parts.append('<hr class="section-divider" />')
            idx += 1
            continue

        if isinstance(block, Heading):
            if block.level <= 2:
                _close_open_sections(close_closing=True)
            if block.level == 1:
                subtitle_html = ""
                if (
                    idx + 1 < total
                    and isinstance(blocks[idx + 1], Paragraph)
                    and blocks[idx + 1].text.startswith("*")
                    and blocks[idx + 1].text.endswith("*")
                    and not blocks[idx + 1].text.startswith("**")
                ):
                    raw_sub = blocks[idx + 1].text.strip("*").strip()
                    subtitle_html = (
                        f'<p class="hero-subtitle">{_render_html_inline(raw_sub, base_dir=base_dir)}</p>'
                    )
                    idx += 1
                body_parts.append(
                    f"""
                    <section class="hero-card">
                        <div class="hero-top-row">
                            <span class="hero-badge">{html.escape(badge_text)}</span>
                            <span class="hero-author">{html.escape(AUTHOR_SIGNATURE)}</span>
                        </div>
                        <h1 class="hero-title">{_render_html_inline(block.text, base_dir=base_dir)}</h1>
                        {subtitle_html}
                    </section>
                    """
                )
            elif block.level == 2:
                if _is_closing_h2(block.text):
                    body_parts.append('<section class="closing-section">')
                    in_closing_section = True
                    wrap_cls = "h2-wrap closing-h2-wrap"
                elif _is_new_page_station_h2(block.text):
                    wrap_cls = "h2-wrap station-page-start"
                else:
                    wrap_cls = "h2-wrap"
                body_parts.append(
                    f"""
                    <div class="{wrap_cls}">
                        <h2 class="section-h2">{_render_html_inline(block.text, base_dir=base_dir)}</h2>
                    </div>
                    """
                )
            else:
                if _is_connect_h3(block.text):
                    _close_open_sections(close_closing=False)
                    body_parts.append('<div class="connect-card">')
                    in_connect_card = True
                    body_parts.append(
                        f'<h3 class="section-h3 connect-h3">{_render_html_inline(block.text, base_dir=base_dir)}</h3>'
                    )
                else:
                    h_cls = "proof-h3" if (
                        "دليل بصري" in block.text or "Visual Proof" in block.text
                    ) else "section-h3"
                    body_parts.append(
                        f'<h3 class="{h_cls}">{_render_html_inline(block.text, base_dir=base_dir)}</h3>'
                    )
            idx += 1
            continue

        if isinstance(block, ImageBlock):
            resolved_img = _resolve_asset_path(block.src, base_dir)
            if resolved_img is not None:
                img_uri = html.escape(resolved_img.as_uri(), quote=True)
                alt_esc = html.escape(block.alt, quote=True)
                caption_html = (
                    f'<p class="studio-showcase-caption">{html.escape(block.alt)}</p>'
                    if block.alt
                    else ""
                )
                body_parts.append(
                    f"""
                    <section class="studio-showcase-card">
                        <div class="proof-card-bar">
                            <span class="proof-ribbon">{html.escape(studio_ribbon)}</span>
                            <span class="proof-brand">V1.0 STUDIO</span>
                        </div>
                        <div class="studio-showcase-body">
                            <img src="{img_uri}" alt="{alt_esc}" class="studio-showcase-img" />
                            {caption_html}
                        </div>
                    </section>
                    """
                )
            idx += 1
            continue

        if isinstance(block, Paragraph):
            is_italic_lead = (
                block.text.startswith("*")
                and block.text.endswith("*")
                and not block.text.startswith("**")
            )
            p_cls = "lead-muted" if is_italic_lead else "body-p"
            body_parts.append(
                f'<p class="{p_cls}">{_render_html_inline(block.text, base_dir=base_dir)}</p>'
            )
            idx += 1
            continue

        if isinstance(block, Quote):
            is_teaser = (
                "الإصدار الأول" in block.text
                or "Version 1.0 — all-new" in block.text
            )
            q_cls = "quote-card teaser-card" if is_teaser else "quote-card"
            body_parts.append(
                f'<blockquote class="{q_cls}">{_render_html_inline(block.text, base_dir=base_dir)}</blockquote>'
            )
            idx += 1
            continue

        if isinstance(block, BulletList):
            is_pitch_trio = (
                not block.ordered
                and len(block.items) == 3
                and (
                    block.items[0].startswith(("**المشكلة", "**The Problem"))
                )
            )
            if is_pitch_trio:
                cards_html: list[str] = []
                tone_classes = ["pitch-problem", "pitch-solution", "pitch-result"]
                for item_idx, item in enumerate(block.items):
                    tone = tone_classes[min(item_idx, 2)]
                    cards_html.append(
                        f'<div class="pitch-row {tone}">{_render_html_inline(item, base_dir=base_dir)}</div>'
                    )
                body_parts.append(f'<div class="pitch-stack">{"".join(cards_html)}</div>')
            elif block.ordered:
                li_html = []
                for item_idx, item in enumerate(block.items):
                    num = block.numbers[item_idx] if item_idx < len(block.numbers) else str(
                        item_idx + 1
                    )
                    li_html.append(
                        f'<li><span class="step-num">{html.escape(num)}</span>'
                        f'<div class="li-body">{_render_html_inline(item, base_dir=base_dir)}</div></li>'
                    )
                body_parts.append(f'<ol class="styled-ol">{"".join(li_html)}</ol>')
            else:
                li_html = []
                for item in block.items:
                    rendered_item = _render_html_inline(item, base_dir=base_dir)
                    body_cls = (
                        "li-body link-bar-row"
                        if 'class="link-sep"' in rendered_item
                        else "li-body"
                    )
                    li_html.append(
                        f'<li><span class="bullet-dot"></span>'
                        f'<div class="{body_cls}">{rendered_item}</div></li>'
                    )
                body_parts.append(f'<ul class="styled-ul">{"".join(li_html)}</ul>')
            idx += 1
            continue

        if isinstance(block, CodeBlock):
            lang_key = block.lang.lower().strip()
            label_map = {
                "text": "CLAUDE CODE · READY-TO-COPY PROMPT" if not rtl else "رسالة جاهزة للنسخ في CLAUDE CODE",
                "bash": "TERMINAL · CLI COMMANDS",
                "powershell": "WINDOWS POWERSHELL",
            }
            label = label_map.get(lang_key, "CODE / PROMPT")
            has_ar_lines = any(_has_arabic(ln) for ln in block.lines)
            code_dir = "rtl" if (rtl and has_ar_lines and lang_key == "text") else "ltr"
            escaped_code = "\n".join(html.escape(ln) for ln in block.lines)
            body_parts.append(
                f"""
                <div class="code-card">
                    <div class="code-header">{html.escape(label)}</div>
                    <pre class="code-pre" dir="{code_dir}"><code>{escaped_code}</code></pre>
                </div>
                """
            )
            idx += 1
            continue

        if isinstance(block, Table):
            if _is_before_after_table(block):
                row = (block.rows[0] + ["", ""])[:2]
                b_img, b_slot, b_desc = _parse_proof_cell(row[0], base_dir)
                a_img, a_slot, a_desc = _parse_proof_cell(row[1], base_dir)
                if b_img is not None:
                    b_media_html = (
                        f'<div class="proof-media proof-media-before">'
                        f'<img src="{html.escape(b_img[0], quote=True)}" '
                        f'alt="{html.escape(b_img[1], quote=True)}" class="proof-img" />'
                        f"</div>"
                    )
                elif b_slot:
                    b_media_html = (
                        f'<div class="proof-frame proof-frame-before">'
                        f'<span class="frame-icon">▣</span>'
                        f'<span class="frame-caption">{html.escape(b_slot)}</span>'
                        f"</div>"
                    )
                else:
                    b_media_html = ""

                if a_img is not None:
                    a_media_html = (
                        f'<div class="proof-media proof-media-after">'
                        f'<img src="{html.escape(a_img[0], quote=True)}" '
                        f'alt="{html.escape(a_img[1], quote=True)}" class="proof-img" />'
                        f"</div>"
                    )
                elif a_slot:
                    a_media_html = (
                        f'<div class="proof-frame proof-frame-after">'
                        f'<span class="frame-icon">✦</span>'
                        f'<span class="frame-caption">{html.escape(a_slot)}</span>'
                        f"</div>"
                    )
                else:
                    a_media_html = ""

                body_parts.append(
                    f"""
                    <section class="proof-card">
                        <div class="proof-card-bar">
                            <span class="proof-ribbon">{html.escape(proof_ribbon)}</span>
                            <span class="proof-brand">V1.0 STUDIO</span>
                        </div>
                        <div class="proof-grid">
                            <div class="proof-col proof-before">
                                <div class="proof-col-head">
                                    {before_pill_html}
                                    <span class="proof-col-title">{_clean_proof_heading(block.header[0], base_dir=base_dir)}</span>
                                </div>
                                {b_media_html}
                                <p class="proof-desc">{_render_html_inline(b_desc, base_dir=base_dir)}</p>
                            </div>
                            <div class="proof-col proof-after">
                                <div class="proof-col-head">
                                    {after_pill_html}
                                    <span class="proof-col-title">{_clean_proof_heading(block.header[1], base_dir=base_dir)}</span>
                                </div>
                                {a_media_html}
                                <p class="proof-desc">{_render_html_inline(a_desc, base_dir=base_dir)}</p>
                            </div>
                        </div>
                    </section>
                    """
                )
            else:
                col_count = len(block.header)
                th_html = "".join(
                    f"<th>{_render_html_inline(col, base_dir=base_dir)}</th>"
                    for col in block.header
                )
                tr_list = []
                for raw_row in block.rows:
                    norm = (raw_row + [""] * col_count)[:col_count]
                    tds = "".join(
                        f"<td>{_render_html_inline(cell, base_dir=base_dir)}</td>"
                        for cell in norm
                    )
                    tr_list.append(f"<tr>{tds}</tr>")
                body_parts.append(
                    f"""
                    <div class="table-wrap">
                        <table class="data-table">
                            <thead><tr>{th_html}</tr></thead>
                            <tbody>{"".join(tr_list)}</tbody>
                        </table>
                    </div>
                    """
                )
            idx += 1
            continue

        idx += 1

    _close_open_sections(close_closing=True)

    border_side = "border-right" if rtl else "border-left"
    align_dir = "right" if rtl else "left"
    body_font_stack = (
        "'DubaiLocal', 'Dubai', 'NotoNaskhCached', 'Tahoma', 'Arial', sans-serif"
        if rtl
        else "'Segoe UI', 'DubaiLocal', 'NotoNaskhCached', 'Tahoma', 'Arial', system-ui, sans-serif"
    )
    heading_letter_spacing = "0" if rtl else "0.35px"

    return f"""<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8" />
<title>{html.escape(title)} — Video Edit Agent V1.0</title>
<style>
    {font_face_css}
    @page {{
        size: A4;
        margin: 0;
    }}
    * {{
        box-sizing: border-box;
        -webkit-print-color-adjust: exact !important;
        print-color-adjust: exact !important;
    }}
    html, body {{
        margin: 0;
        padding: 0;
        background-color: {HEX_BG_NAVY};
        color: {HEX_TEXT_PRIMARY};
        font-family: {body_font_stack};
        font-size: 10pt;
        line-height: 1.62;
        direction: {direction};
        text-align: {align_dir};
    }}
    .page-bg {{
        position: fixed;
        inset: 0;
        background: {HEX_BG_NAVY};
        z-index: -10;
    }}
    table.doc-shell {{
        width: 100%;
        border-collapse: collapse;
    }}
    table.doc-shell > thead > tr > td {{
        height: 13mm;
        padding: 0;
        border: none;
    }}
    table.doc-shell > tfoot > tr > td {{
        height: 15mm;
        padding: 0 15mm;
        border: none;
        vertical-align: middle;
    }}
    table.doc-shell > tbody > tr > td.doc-content {{
        padding: 0 15mm;
        border: none;
        vertical-align: top;
    }}
    .footer-bar {{
        border-top: 1px solid {HEX_CARD_BORDER};
        padding-top: 2.5mm;
        display: flex;
        justify-content: space-between;
        align-items: center;
        font-size: 7.8pt;
        color: {HEX_TEXT_MUTED};
    }}
    .footer-sig {{
        color: {HEX_TEAL};
        font-weight: 600;
    }}
    .hero-card {{
        background: linear-gradient(145deg, {HEX_CARD_BG} 0%, {HEX_CARD_ALT} 100%);
        border: 1px solid {HEX_CARD_BORDER};
        border-top: 3px solid {HEX_TEAL};
        border-radius: 10px;
        padding: 15px 18px;
        margin-bottom: 13px;
        break-inside: avoid;
    }}
    .hero-top-row {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 10px;
        margin-bottom: 7px;
        flex-wrap: wrap;
    }}
    .hero-badge {{
        font-size: 7.6pt;
        font-weight: 700;
        letter-spacing: {heading_letter_spacing};
        color: {HEX_TEAL};
        background: rgba(20, 184, 166, 0.12);
        border: 1px solid rgba(20, 184, 166, 0.35);
        padding: 2.5px 11px;
        border-radius: 999px;
    }}
    .hero-author {{
        font-size: 8pt;
        font-weight: 600;
        color: {HEX_AMBER};
    }}
    .hero-title {{
        margin: 0 0 6px 0;
        font-size: 18.5pt;
        line-height: 1.3;
        color: {HEX_TEXT_PRIMARY};
        font-weight: 800;
    }}
    .hero-subtitle {{
        margin: 0;
        font-size: 9.4pt;
        color: {HEX_TEXT_MUTED};
        line-height: 1.55;
    }}
    .section-divider {{
        border: none;
        border-top: 1px solid {HEX_CARD_BORDER};
        margin: 13px 0;
    }}
    .h2-wrap {{
        margin-top: 14px;
        margin-bottom: 8px;
        padding-bottom: 5px;
        border-bottom: 1.5px solid rgba(20, 184, 166, 0.45);
        page-break-after: avoid;
        break-after: avoid;
    }}
    .station-page-start {{
        page-break-before: always;
        break-before: page;
        margin-top: 0;
    }}
    .closing-section {{
        page-break-inside: avoid;
        break-inside: avoid;
        margin-top: 10px;
    }}
    .closing-h2-wrap {{
        margin-top: 2px;
    }}
    .connect-card {{
        background: {HEX_CARD_BG};
        border: 1px solid {HEX_CARD_BORDER};
        border-top: 2.5px solid {HEX_TEAL};
        border-radius: 10px;
        padding: 9px 14px 7px 14px;
        margin-top: 9px;
        page-break-inside: avoid;
        break-inside: avoid;
    }}
    .connect-card .connect-h3 {{
        margin: 0 0 4px 0;
    }}
    .connect-card .body-p {{
        margin: 0 0 5px 0;
    }}
    .connect-card .styled-ul {{
        margin: 4px 0 2px 0;
    }}
    .connect-card .styled-ul li {{
        margin-bottom: 4px;
    }}
    .section-h2 {{
        margin: 0;
        font-size: 13.5pt;
        font-weight: 800;
        color: {HEX_TEAL};
        line-height: 1.35;
    }}
    .section-h3 {{
        margin: 11px 0 6px 0;
        font-size: 10.6pt;
        font-weight: 700;
        color: {HEX_AMBER};
        break-after: avoid;
    }}
    .proof-h3 {{
        margin: 11px 0 6px 0;
        font-size: 10pt;
        font-weight: 700;
        color: {HEX_AMBER};
        break-after: avoid;
    }}
    .body-p {{
        margin: 0 0 8px 0;
        color: {HEX_TEXT_PRIMARY};
        font-size: 9.7pt;
    }}
    .lead-muted {{
        margin: 0 0 8px 0;
        color: {HEX_TEXT_MUTED};
        font-size: 9.2pt;
    }}
    .md-link {{
        color: {HEX_TEAL};
        text-decoration: none;
        font-weight: 600;
        unicode-bidi: isolate;
        display: inline-flex;
        align-items: center;
        background: rgba(20, 184, 166, 0.09);
        border: 1px solid rgba(20, 184, 166, 0.28);
        border-radius: 6px;
        padding: 1px 8px;
        margin: 1px 2px;
        line-height: 1.45;
    }}
    .link-sep {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        color: {HEX_AMBER};
        font-weight: 800;
        margin: 0 3px;
        unicode-bidi: isolate;
    }}
    .link-bar-row {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 8px;
        row-gap: 6px;
    }}
    .link-bar-row .md-link {{
        margin: 0;
    }}
    .link-bar-row .link-sep {{
        margin: 0 2px;
    }}
    .inline-code {{
        font-family: 'Consolas', 'Courier New', monospace;
        font-size: 8.6pt;
        color: {HEX_TEAL};
        background: rgba(20, 184, 166, 0.11);
        border: 1px solid rgba(20, 184, 166, 0.25);
        border-radius: 4px;
        padding: 1px 5px;
        unicode-bidi: embed;
    }}
    .pitch-stack {{
        display: flex;
        flex-direction: column;
        gap: 6px;
        margin: 8px 0 11px 0;
        break-inside: avoid;
    }}
    .pitch-row {{
        background: {HEX_CARD_BG};
        border: 1px solid {HEX_CARD_BORDER};
        border-radius: 8px;
        padding: 7px 11px;
        font-size: 9.4pt;
        line-height: 1.55;
    }}
    .pitch-problem {{
        {border_side}: 3px solid {HEX_AMBER};
    }}
    .pitch-solution {{
        {border_side}: 3px solid {HEX_TEAL};
    }}
    .pitch-result {{
        {border_side}: 3px solid #38BDF8;
        background: rgba(20, 184, 166, 0.06);
    }}
    .pitch-row strong {{
        color: {HEX_TEXT_PRIMARY};
    }}
    .pitch-problem strong {{
        color: {HEX_AMBER};
    }}
    .pitch-solution strong {{
        color: {HEX_TEAL};
    }}
    .quote-card {{
        margin: 9px 0 11px 0;
        background: {HEX_CARD_BG};
        border: 1px solid {HEX_CARD_BORDER};
        {border_side}: 3.5px solid {HEX_AMBER};
        border-radius: 8px;
        padding: 9px 13px;
        font-size: 9.3pt;
        color: {HEX_TEXT_PRIMARY};
        break-inside: avoid;
    }}
    .teaser-card {{
        background: linear-gradient(135deg, rgba(245, 158, 11, 0.12), rgba(20, 184, 166, 0.10));
        border-color: rgba(245, 158, 11, 0.4);
        text-align: center;
        font-size: 10pt;
        font-weight: 700;
        color: {HEX_AMBER};
    }}
    .styled-ul, .styled-ol {{
        list-style: none;
        margin: 6px 0 10px 0;
        padding: 0;
    }}
    .styled-ul li, .styled-ol li {{
        display: flex;
        align-items: flex-start;
        gap: 9px;
        margin-bottom: 6px;
        font-size: 9.4pt;
    }}
    .bullet-dot {{
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: {HEX_TEAL};
        margin-top: 7px;
        flex-shrink: 0;
    }}
    .step-num {{
        min-width: 21px;
        height: 21px;
        border-radius: 6px;
        background: rgba(20, 184, 166, 0.16);
        border: 1px solid rgba(20, 184, 166, 0.45);
        color: {HEX_TEAL};
        font-weight: 800;
        font-size: 8.3pt;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
        margin-top: 1px;
    }}
    .li-body {{
        flex: 1;
    }}
    .code-card {{
        background: {HEX_CARD_BG};
        border: 1px solid {HEX_CARD_BORDER};
        {border_side}: 3.5px solid {HEX_TEAL};
        border-radius: 8px;
        margin: 8px 0 11px 0;
        overflow: hidden;
        break-inside: avoid;
    }}
    .code-header {{
        background: rgba(20, 184, 166, 0.10);
        border-bottom: 1px solid {HEX_CARD_BORDER};
        padding: 4px 11px;
        font-size: 7.5pt;
        font-weight: 700;
        letter-spacing: 0.4px;
        color: {HEX_AMBER};
    }}
    .code-pre {{
        margin: 0;
        padding: 9px 12px;
        font-family: 'Consolas', 'Segoe UI', monospace;
        font-size: 8.4pt;
        line-height: 1.5;
        color: {HEX_TEXT_PRIMARY};
        white-space: pre-wrap;
        word-break: break-word;
    }}
    .code-pre[dir="ltr"] {{
        text-align: left;
    }}
    /* Before / After Visual Proof Card */
    .proof-card {{
        background: {HEX_CARD_BG};
        border: 1px solid {HEX_CARD_BORDER};
        border-radius: 10px;
        margin: 9px 0 13px 0;
        overflow: hidden;
        break-inside: avoid;
    }}
    .proof-card-bar {{
        background: {HEX_CARD_ALT};
        border-bottom: 1px solid {HEX_CARD_BORDER};
        padding: 5px 12px;
        display: flex;
        justify-content: space-between;
        align-items: center;
    }}
    .proof-ribbon {{
        font-size: 7.6pt;
        font-weight: 800;
        color: {HEX_AMBER};
        letter-spacing: {heading_letter_spacing};
    }}
    .proof-brand {{
        font-size: 7.3pt;
        font-weight: 700;
        color: {HEX_TEAL};
        direction: ltr;
        unicode-bidi: isolate;
    }}
    .proof-grid {{
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 10px;
        padding: 10px 12px;
    }}
    .proof-col {{
        border-radius: 8px;
        padding: 9px 11px;
        display: flex;
        flex-direction: column;
        gap: 8px;
    }}
    .proof-before {{
        background: rgba(15, 23, 42, 0.85);
        border: 1px solid rgba(245, 158, 11, 0.32);
    }}
    .proof-after {{
        background: rgba(20, 184, 166, 0.08);
        border: 1px solid rgba(20, 184, 166, 0.48);
    }}
    .proof-col-head {{
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 5px;
    }}
    .proof-pill {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        padding: 2.5px 12px;
        border-radius: 999px;
        line-height: 1.45;
        letter-spacing: 0;
        white-space: nowrap;
        flex-shrink: 0;
    }}
    .proof-pill .pill-ar {{
        font-size: 7.8pt;
        font-weight: 700;
        letter-spacing: 0 !important;
        padding: 0 1px;
    }}
    .proof-pill .pill-sep {{
        font-size: 7.4pt;
        opacity: 0.78;
    }}
    .proof-pill .pill-en {{
        font-size: 7.0pt;
        font-weight: 800;
        letter-spacing: 0.4px;
    }}
    .pill-before {{
        background: rgba(245, 158, 11, 0.16);
        color: {HEX_AMBER};
        border: 1px solid rgba(245, 158, 11, 0.44);
    }}
    .pill-after {{
        background: rgba(20, 184, 166, 0.18);
        color: {HEX_TEAL};
        border: 1px solid rgba(20, 184, 166, 0.52);
    }}
    .proof-col-title {{
        font-size: 8.7pt;
        font-weight: 700;
        color: {HEX_TEXT_PRIMARY};
        line-height: 1.4;
    }}
    .proof-media {{
        border-radius: 7px;
        padding: 6px;
        display: flex;
        align-items: center;
        justify-content: center;
        background: #070A12;
    }}
    .proof-media-before {{
        border: 1px solid rgba(245, 158, 11, 0.30);
    }}
    .proof-media-after {{
        border: 1px solid rgba(20, 184, 166, 0.45);
    }}
    .proof-img {{
        display: block;
        max-width: 100%;
        max-height: 245px;
        width: auto;
        height: auto;
        border-radius: 5px;
        object-fit: contain;
    }}
    .inline-img {{
        display: block;
        max-width: 100%;
        max-height: 260px;
        width: auto;
        height: auto;
        border-radius: 6px;
        margin: 4px auto;
    }}
    .studio-showcase-card {{
        background: {HEX_CARD_BG};
        border: 1px solid rgba(20, 184, 166, 0.45);
        border-radius: 10px;
        margin: 9px 0 13px 0;
        overflow: hidden;
        break-inside: avoid;
    }}
    .studio-showcase-body {{
        padding: 10px 12px;
        background: #070A12;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 7px;
    }}
    .studio-showcase-img {{
        display: block;
        width: 100%;
        max-height: 250px;
        height: auto;
        object-fit: contain;
        border-radius: 6px;
        border: 1px solid {HEX_CARD_BORDER};
    }}
    .studio-showcase-caption {{
        margin: 0;
        font-size: 8.3pt;
        color: {HEX_TEXT_MUTED};
        text-align: center;
    }}
    .proof-frame {{
        border-radius: 6px;
        padding: 8px 9px;
        display: flex;
        align-items: center;
        gap: 7px;
        font-size: 7.9pt;
        font-weight: 600;
    }}
    .proof-frame-before {{
        background: rgba(245, 158, 11, 0.07);
        border: 1px dashed rgba(245, 158, 11, 0.42);
        color: {HEX_AMBER};
    }}
    .proof-frame-after {{
        background: rgba(20, 184, 166, 0.11);
        border: 1px dashed rgba(20, 184, 166, 0.55);
        color: {HEX_TEAL};
    }}
    .frame-icon {{
        font-size: 10pt;
        flex-shrink: 0;
    }}
    .proof-desc {{
        margin: 0;
        font-size: 8.6pt;
        line-height: 1.52;
        color: {HEX_TEXT_PRIMARY};
    }}
    .proof-before .proof-desc {{
        color: {HEX_TEXT_MUTED};
    }}
    /* Standard Technical Appendix Table */
    .table-wrap {{
        margin: 8px 0 12px 0;
    }}
    table.data-table {{
        width: 100%;
        border-collapse: collapse;
        background: {HEX_CARD_BG};
        border: 1px solid {HEX_CARD_BORDER};
        border-radius: 8px;
        overflow: hidden;
        font-size: 8.4pt;
    }}
    table.data-table th {{
        background: {HEX_CARD_ALT};
        color: {HEX_TEAL};
        font-weight: 700;
        padding: 6px 9px;
        border-bottom: 1.5px solid {HEX_TEAL};
        border-left: 1px solid {HEX_CARD_BORDER};
        border-right: 1px solid {HEX_CARD_BORDER};
        text-align: {align_dir};
    }}
    table.data-table td {{
        padding: 5.5px 9px;
        border-top: 1px solid {HEX_CARD_BORDER};
        border-left: 1px solid {HEX_CARD_BORDER};
        border-right: 1px solid {HEX_CARD_BORDER};
        color: {HEX_TEXT_PRIMARY};
        vertical-align: top;
    }}
    table.data-table tbody tr:nth-child(even) td {{
        background: {HEX_CARD_ALT};
    }}
</style>
</head>
<body>
    <div class="page-bg"></div>
    <table class="doc-shell">
        <thead><tr><td></td></tr></thead>
        <tbody>
            <tr>
                <td class="doc-content">
                    {"".join(body_parts)}
                </td>
            </tr>
        </tbody>
        <tfoot>
            <tr>
                <td>
                    <div class="footer-bar">
                        <span>{html.escape(footer_left)}</span>
                        <span class="footer-sig">{html.escape(AUTHOR_SIGNATURE)}</span>
                    </div>
                </td>
            </tr>
        </tfoot>
    </table>
</body>
</html>
"""


def _render_pdf_via_browser(
    blocks: list[Block],
    output_path: Path,
    *,
    rtl: bool,
    title: str,
    browser_path: Path,
    base_dir: Path = DOCS_DIR,
) -> bool:
    html_doc = build_guide_html(blocks, rtl=rtl, title=title, base_dir=base_dir)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="videoedit_pdf_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        html_file = tmp_root / ("guide_ar.html" if rtl else "guide_en.html")
        profile_dir = tmp_root / "browser_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        temp_pdf = tmp_root / "out.pdf"
        html_file.write_text(html_doc, encoding="utf-8")

        cmd = [
            str(browser_path),
            "--headless",
            "--no-sandbox",
            "--allow-file-access-from-files",
            "--disable-gpu",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            "--no-pdf-header-footer",
            f"--user-data-dir={profile_dir}",
            f"--print-to-pdf={temp_pdf}",
            html_file.resolve().as_uri(),
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if proc.returncode == 0 and temp_pdf.is_file() and temp_pdf.stat().st_size > 1000:
            shutil.copyfile(temp_pdf, output_path)
            return True
    return False


# --- ReportLab Dark-Theme Fallback (for headless CI without Chromium) -------


def _register_unicode_fonts(pdfmetrics, ttfont_cls) -> tuple[str, str, str]:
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


def render_pdf_reportlab(
    blocks: list[Block],
    output_path: Path,
    *,
    rtl: bool,
    title: str,
    base_dir: Path = DOCS_DIR,
) -> None:
    _require("reportlab")
    if rtl:
        _require("arabic_reshaper")
        _require("bidi", extra_hint="docs")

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
    from reportlab.platypus import Paragraph as RLParagraph
    from reportlab.platypus import Table as RLTable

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
    margin = 1.65 * cm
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
    badge_style = ParagraphStyle(
        "GuideBadge",
        parent=styles["BodyText"],
        fontName=bold_font,
        fontSize=8.2,
        leading=11,
        alignment=align,
        textColor=accent_teal,
        spaceAfter=4,
    )
    h1_style = ParagraphStyle(
        "GuideH1",
        parent=styles["Title"],
        fontName=bold_font,
        fontSize=18,
        leading=23,
        alignment=align,
        textColor=text_primary,
        spaceAfter=4,
        spaceBefore=0,
    )
    h2_style = ParagraphStyle(
        "GuideH2",
        parent=styles["Heading2"],
        fontName=bold_font,
        fontSize=13,
        leading=17.5,
        alignment=align,
        textColor=accent_teal,
        spaceBefore=12,
        spaceAfter=4,
        keepWithNext=True,
    )
    h3_style = ParagraphStyle(
        "GuideH3",
        parent=styles["Heading3"],
        fontName=bold_font,
        fontSize=10.4,
        leading=14.5,
        alignment=align,
        textColor=accent_amber,
        spaceBefore=9,
        spaceAfter=4,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "GuideBody",
        parent=styles["BodyText"],
        fontName=base_font,
        fontSize=9.5,
        leading=14.4,
        alignment=align,
        textColor=text_primary,
        spaceAfter=6,
    )
    muted_style = ParagraphStyle(
        "GuideMuted",
        parent=body_style,
        textColor=text_muted,
        fontSize=8.9,
    )
    bullet_style = ParagraphStyle(
        "GuideBullet",
        parent=body_style,
        leftIndent=0 if rtl else 11,
        rightIndent=11 if rtl else 0,
        spaceAfter=4,
    )
    cmd_line_style = ParagraphStyle(
        "GuideCmdLine",
        parent=body_style,
        fontName=mono_font,
        fontSize=8.3,
        leading=12.2,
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

    story = []
    for block in blocks:
        if isinstance(block, Divider):
            story.append(
                HRFlowable(width="100%", thickness=0.6, color=card_border, spaceBefore=4, spaceAfter=6)
            )
        elif isinstance(block, Heading):
            text = fmt_inline(block.text)
            if block.level == 1:
                hero = RLTable(
                    [
                        [
                            [
                                RLParagraph(maybe_shape(f"V1.0 · {AUTHOR_SIGNATURE}"), badge_style),
                                RLParagraph(text, h1_style),
                            ]
                        ]
                    ],
                    colWidths=[content_width],
                )
                hero.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, -1), card_bg),
                            ("BOX", (0, 0), (-1, -1), 0.8, card_border),
                            ("LINEABOVE", (0, 0), (-1, 0), 2.2, accent_teal),
                            ("LEFTPADDING", (0, 0), (-1, -1), 12),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                            ("TOPPADDING", (0, 0), (-1, -1), 10),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                        ]
                    )
                )
                story.extend([hero, Spacer(1, 8)])
            elif block.level == 2:
                story.append(
                    KeepTogether(
                        [
                            RLParagraph(text, h2_style),
                            HRFlowable(width="100%", thickness=1.0, color=accent_teal, spaceAfter=6),
                        ]
                    )
                )
            else:
                story.append(RLParagraph(text, h3_style))
        elif isinstance(block, Paragraph):
            is_lead = (
                block.text.startswith("*")
                and block.text.endswith("*")
                and not block.text.startswith("**")
            )
            story.append(RLParagraph(fmt_inline(block.text), muted_style if is_lead else body_style))
        elif isinstance(block, Quote):
            q_tbl = RLTable([[RLParagraph(fmt_inline(block.text, quote_mode=True), body_style)]], colWidths=[content_width])
            edge = "LINERIGHT" if rtl else "LINEBEFORE"
            q_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), card_bg),
                        ("BOX", (0, 0), (-1, -1), 0.7, card_border),
                        (edge, (0, 0), (0, -1), 2.5, accent_amber),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 8),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ]
                )
            )
            story.extend([q_tbl, Spacer(1, 7)])
        elif isinstance(block, BulletList):
            for idx_item, item in enumerate(block.items):
                rendered_item = fmt_inline(item)
                if block.ordered:
                    num_lbl = block.numbers[idx_item] if idx_item < len(block.numbers) else str(idx_item + 1)
                    marker = f"<font color='{HEX_TEAL}'><b>{num_lbl}.</b></font>"
                else:
                    marker = f"<font color='{HEX_TEAL}'><b>•</b></font>"
                line_html = f"{marker} {rendered_item}" if not rtl else f"{rendered_item} {marker}"
                story.append(RLParagraph(line_html, bullet_style))
            story.append(Spacer(1, 4))
        elif isinstance(block, CodeBlock):
            code_lines = []
            for ln in block.lines:
                esc = _escape_xml(ln) if ln.strip() else "&nbsp;"
                if _has_arabic(esc):
                    esc = f"<font face='{arabic_font}'>{_shape_arabic(esc)}</font>"
                code_lines.append(esc)
            c_tbl = RLTable([[RLParagraph("<br/>".join(code_lines), cmd_line_style)]], colWidths=[content_width])
            edge = "LINERIGHT" if rtl else "LINEBEFORE"
            c_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), card_bg),
                        ("BOX", (0, 0), (-1, -1), 0.8, card_border),
                        (edge, (0, 0), (0, -1), 2.5, accent_teal),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 8),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ]
                )
            )
            story.extend([c_tbl, Spacer(1, 8)])
        elif isinstance(block, ImageBlock):
            resolved_img = _resolve_asset_path(block.src, base_dir)
            if resolved_img is not None:
                from reportlab.lib.utils import ImageReader
                from reportlab.platypus import Image as RLImage

                iw, ih = ImageReader(str(resolved_img)).getSize()
                scale = min(content_width / max(iw, 1), (7.5 * cm) / max(ih, 1), 1.0)
                story.extend([RLImage(str(resolved_img), width=iw * scale, height=ih * scale), Spacer(1, 7)])
        elif isinstance(block, Table):
            from reportlab.lib.utils import ImageReader
            from reportlab.platypus import Image as RLImage

            def _rl_cell(raw_cell: str, max_w: float):
                lead = _LEADING_IMAGE_RE.match(raw_cell.strip())
                if lead is not None:
                    resolved_img = _resolve_asset_path(lead.group(2).strip(), base_dir)
                    desc_txt = lead.group(3).strip()
                    flow = []
                    if resolved_img is not None:
                        iw, ih = ImageReader(str(resolved_img)).getSize()
                        scale = min((max_w - 16) / max(iw, 1), (6.5 * cm) / max(ih, 1), 1.0)
                        flow.append(RLImage(str(resolved_img), width=iw * scale, height=ih * scale))
                        flow.append(Spacer(1, 4))
                    if desc_txt:
                        flow.append(RLParagraph(fmt_inline(desc_txt), body_style))
                    if flow:
                        return flow
                return RLParagraph(fmt_inline(raw_cell), body_style)

            col_count = len(block.header)
            col_widths = [content_width / max(col_count, 1)] * col_count
            headers = [block.header[1], block.header[0]] if (rtl and col_count == 2) else block.header
            header_cells = [RLParagraph(fmt_inline(f"**{c}**", quote_mode=True), body_style) for c in headers]
            data = [header_cells]
            for raw_row in block.rows:
                norm = (raw_row + [""] * col_count)[:col_count]
                cells = [norm[1], norm[0]] if (rtl and col_count == 2) else norm
                data.append([_rl_cell(c, col_widths[0]) for c in cells])
            tbl = RLTable(data, colWidths=col_widths, repeatRows=1)
            tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), card_alt),
                        ("LINEBELOW", (0, 0), (-1, 0), 1.1, accent_teal),
                        ("GRID", (0, 0), (-1, -1), 0.6, card_border),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [card_bg, card_alt]),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ]
                )
            )
            story.extend([tbl, Spacer(1, 9)])

    def _paint_dark_page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(bg_navy)
        canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
        footer_y = 1.1 * cm
        canvas.setStrokeColor(card_border)
        canvas.setLineWidth(0.6)
        canvas.line(margin, footer_y + 0.35 * cm, A4[0] - margin, footer_y + 0.35 * cm)
        canvas.setFont(base_font, 7.8)
        canvas.setFillColor(text_muted)
        canvas.drawString(margin, footer_y, maybe_shape(f"VIDEO EDIT AGENT V1.0 — {title}"))
        canvas.setFillColor(accent_teal)
        canvas.drawRightString(A4[0] - margin, footer_y, f"{AUTHOR_SIGNATURE} · Page {doc.page}")
        canvas.restoreState()

    doc = BaseDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=1.8 * cm,
        title=f"Video Edit Agent V1.0 — {title}",
        author=AUTHOR_SIGNATURE,
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body")
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame], onPage=_paint_dark_page)])
    doc.build(story)


def build_guide(md_path: Path, output_path: Path, *, rtl: bool, title: str) -> None:
    if not md_path.exists():
        _fail(f"source Markdown file not found: {md_path}")
    base_dir = md_path.resolve().parent
    blocks = parse_markdown(md_path.read_text(encoding="utf-8"))
    browser = _find_headless_browser()
    if browser is not None and _render_pdf_via_browser(
        blocks, output_path, rtl=rtl, title=title, browser_path=browser, base_dir=base_dir
    ):
        print(f"Built {output_path} (HTML/CSS dark theme via {browser.name})")
        return
    render_pdf_reportlab(blocks, output_path, rtl=rtl, title=title, base_dir=base_dir)
    print(f"Built {output_path} (ReportLab dark theme fallback)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--en-only", action="store_true", help="Build only the English PDF guide.")
    parser.add_argument("--ar-only", action="store_true", help="Build only the Arabic PDF guide.")
    parser.add_argument(
        "--force-ar",
        action="store_true",
        help="Compatibility flag (both English and Arabic PDFs now build by default).",
    )
    args = parser.parse_args()

    if not args.ar_only:
        build_guide(
            DOCS_DIR / "USER_GUIDE.md",
            DOCS_DIR / "video-edit-agent-user-guide.pdf",
            rtl=False,
            title="The Creator's Guide",
        )

    if not args.en_only:
        build_guide(
            DOCS_DIR / "USER_GUIDE.ar.md",
            DOCS_DIR / "video-edit-agent-user-guide-ar.pdf",
            rtl=True,
            title="دليل صانع المحتوى",
        )


if __name__ == "__main__":
    main()
