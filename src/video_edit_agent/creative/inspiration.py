"""Inspiration Library loader.

The library is guidance for a creative agent. It is deliberately NOT a lookup
table: entries carry no semantic-type field, nothing here selects an entry for a
moment, and entries are returned in a fixed alphabetical order that implies no
preference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

LIBRARY_DIR = Path(__file__).parent / "inspiration_library"

PRINCIPLES: tuple[str, ...] = (
    ("Never imitate the surface form of an inspiration example when a different visual "
     "metaphor better communicates the current moment. Extract principles, not layouts."),
    "These are creative references, not templates.",
    "Do not try to use every idea.",
)

# A front-matter key that would turn guidance into a selector is a defect.
FORBIDDEN_KEYS = frozenset({"semantic_type", "use_when_type", "maps_to", "template"})

SECTIONS = (
    "Idea",
    "Helps with",
    "Primitives",
    "Example director prompt",
    "Constraints",
    "Avoid",
    "Reference notes",
)


class InspirationLibraryError(ValueError):
    """The library on disk violates the guidance-not-lookup contract."""


@dataclass(frozen=True)
class InspirationEntry:
    entry_id: str
    name: str
    status: str
    prerequisites: tuple[str, ...]
    sections: dict[str, str] = field(default_factory=dict)

    @property
    def experimental(self) -> bool:
        return self.status == "experimental"


@dataclass(frozen=True)
class InspirationLibrary:
    principles: tuple[str, ...]
    readme: str
    entries: tuple[InspirationEntry, ...]

    def get(self, entry_id: str) -> InspirationEntry | None:
        return next((e for e in self.entries if e.entry_id == entry_id), None)

    def as_guidance(self) -> str:
        """Render the whole library as reading material for the generator brief."""
        parts = [self.readme.strip()]
        for e in self.entries:
            tag = " (experimental)" if e.experimental else ""
            parts.append(f"### {e.name}{tag}")
            if e.prerequisites:
                parts.append("Prerequisites: " + "; ".join(e.prerequisites))
            for sec in SECTIONS:
                if sec in e.sections:
                    parts.append(f"**{sec}**\n{e.sections[sec]}")
        return "\n\n".join(parts)


def _split_front_matter(text: str, source: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise InspirationLibraryError(f"{source}: missing front matter")
    _, fm, body = text.split("---", 2)
    meta = yaml.safe_load(fm) or {}
    if not isinstance(meta, dict):
        raise InspirationLibraryError(f"{source}: front matter must be a mapping")
    return meta, body


def _parse_sections(body: str) -> dict[str, str]:
    out: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def load_library(directory: Path | None = None) -> InspirationLibrary:
    root = Path(directory) if directory else LIBRARY_DIR
    readme_path = root / "README.md"
    if not readme_path.is_file():
        raise InspirationLibraryError("inspiration library README is missing")
    readme = readme_path.read_text(encoding="utf-8")
    for principle in PRINCIPLES:
        if principle not in readme:
            raise InspirationLibraryError(f"README lacks required principle: {principle[:48]}...")

    entries: list[InspirationEntry] = []
    for path in sorted(root.glob("*.md"), key=lambda p: p.name):
        if path.name.lower() == "readme.md":
            continue
        meta, body = _split_front_matter(path.read_text(encoding="utf-8"), path.name)
        bad = FORBIDDEN_KEYS & set(meta)
        if bad:
            raise InspirationLibraryError(f"{path.name}: forbidden selector keys {sorted(bad)}")
        status = str(meta.get("status", "stable"))
        if status not in {"stable", "experimental"}:
            raise InspirationLibraryError(f"{path.name}: bad status {status!r}")
        entries.append(
            InspirationEntry(
                entry_id=path.stem,
                name=str(meta.get("name", path.stem)),
                status=status,
                prerequisites=tuple(str(p) for p in (meta.get("prerequisites") or [])),
                sections=_parse_sections(body),
            )
        )
    if not entries:
        raise InspirationLibraryError("inspiration library has no entries")
    return InspirationLibrary(principles=PRINCIPLES, readme=readme, entries=tuple(entries))
