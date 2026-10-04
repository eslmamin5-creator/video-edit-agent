"""Font resolution for advanced-shot renderers: project/brand fonts first, then common system fonts."""
from __future__ import annotations

import os
from pathlib import Path

_SYSTEM_DIRS = [
    Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
    Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path("/Library/Fonts"), Path("/System/Library/Fonts"),
    Path.home() / "Library/Fonts", Path.home() / ".fonts",
]
# Arabic-capable first (the shot is Arabic-first); all ship with the common OSes.
_BOLD_FALLBACKS = ("tahomabd.ttf", "segoeuib.ttf", "arialbd.ttf", "NotoSansArabic-Bold.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf")
_REG_FALLBACKS = ("tahoma.ttf", "segoeui.ttf", "arial.ttf", "NotoSansArabic-Regular.ttf", "DejaVuSans.ttf", "Arial.ttf")


def _find_named(name: str, dirs: list[Path]) -> Path | None:
    low = name.lower()
    for d in dirs:
        if not d.is_dir():
            continue
        try:
            for p in d.rglob("*"):
                if p.is_file() and p.name.lower() == low:
                    return p
        except OSError:
            continue
    return None


def resolve_font(family: str = "", fonts_dir: Path | None = None, *, bold: bool = True, font_file: str = "") -> Path | None:
    """The font file for a family: explicit file, then a file in the brand/project fonts dir matching the family,
    then a bundled/system fallback. `None` only when the machine has no usable TrueType font at all."""
    if font_file and Path(font_file).is_file():
        return Path(font_file)
    if fonts_dir is not None and Path(fonts_dir).is_dir():
        files = [p for p in Path(fonts_dir).rglob("*") if p.suffix.lower() in (".ttf", ".otf")]
        key = "".join(ch for ch in family.lower() if ch.isalnum())
        match = [p for p in files if key and key in "".join(ch for ch in p.stem.lower() if ch.isalnum())]
        pool = match or files
        want = [p for p in pool if ("bold" in p.stem.lower()) == bold]
        for p in want or pool:
            return p
    for name in _BOLD_FALLBACKS if bold else _REG_FALLBACKS:
        hit = _find_named(name, _SYSTEM_DIRS)
        if hit is not None:
            return hit
    return None
