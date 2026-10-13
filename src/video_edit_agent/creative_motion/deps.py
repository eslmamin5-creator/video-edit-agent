"""Per-moment source dependency hashing.

A moment's approval and preview must go stale only when something *that moment shows* changed, not whenever any
TSX file in the workspace was touched. This module computes a thin, deterministic fingerprint of exactly that:

  - the clean video (the timeline) and the moment's own time range,
  - the moment's source text: the top-level declarations that implement it, plus the declarations they reference
    (helpers, shared kit components) found by plain identifier matching, plus the lines of other files that
    place the moment on the timeline (a `<Sequence>` in `Main.tsx`),
  - the staged assets (matte, brand, refs, ...) that text mentions by file stem,
  - the effective displayed caption edits that overlap the moment's time range.

There is no visual schema and no parsing of what a design looks like. A moment may also *register* the workspace
files it depends on (`"files"` in `moments.json`); those whole files then replace the automatic discovery. When
the implementation of a moment cannot be found automatically the fingerprint falls back to all of `src/`, which
is broad but never wrong.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

PREFIX = "d1-"  # marks a dependency-scoped hash (anything else is a legacy whole-src hash)
SKIP_PUBLIC = {"clean.mp4", "transcript.json", "meta.json", "captions.json"}

_DECL = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:const|let|var|function\*?|class|type|interface|enum)\s+([A-Za-z_$][\w$]*)"
)
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_IMPORT_START = re.compile(r"^\s*import\b")
_SEQ_HINT = re.compile(r"Sequence|Series|\bfrom\s*=|\bstart\w*\s*=|\bduration\w*\s*=")


@dataclass
class Chunk:
    rel: str
    name: str | None
    text: str


def _pascal(s: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^0-9A-Za-z]+", s) if p)


def names_for(moment_id: str) -> set[str]:
    """The identifiers a moment id may be spelled as in code: acc-owner -> acc-owner, AccOwner, accOwner."""
    pas = _pascal(str(moment_id))
    out = {str(moment_id), pas}
    if pas:
        out.add(pas[:1].lower() + pas[1:])
    return {n for n in out if n}


def _is_owner(declared: str, names: set[str]) -> bool:
    flat = {re.sub(r"[^0-9a-z]", "", n.lower()) for n in names}
    return declared in names or re.sub(r"[^0-9a-z]", "", declared.lower()) in flat


def _chunks(rel: str, text: str) -> list[Chunk]:
    """Splits a TSX/TS file at column-0 declarations. The comment lines directly above a declaration belong to it.
    Whatever precedes the first declaration (the import block) is a nameless preamble chunk."""
    lines = text.splitlines()
    starts: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        m = _DECL.match(line)
        if not m:
            continue
        j = i
        while j > 0 and lines[j - 1][:2] in ("//", "/*", " *", "*/") and (not starts or j - 1 > starts[-1][0]):
            j -= 1
        starts.append((j, m.group(1)))
    if not starts:
        return [Chunk(rel, None, text)]
    out = [Chunk(rel, None, "\n".join(lines[: starts[0][0]]))]
    for k, (s, name) in enumerate(starts):
        e = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        out.append(Chunk(rel, name, "\n".join(lines[s:e])))
    return out


def _strip_imports(text: str) -> list[str]:
    """Lines without import statements (single or multi-line): imports carry no timeline or visual content."""
    out, skipping = [], False
    for line in text.splitlines():
        if skipping:
            if re.search(r"""\bfrom\s+["'][^"']+["']\s*;?\s*$|^\s*["'][^"']+["']\s*;?\s*$""", line):
                skipping = False
            continue
        if _IMPORT_START.match(line):
            if not re.search(r"""["'][^"']+["']\s*;?\s*$""", line):
                skipping = True
            continue
        out.append(line)
    return out


class Index:
    """Parsed `src/` of one workspace. Build once, ask for many moments."""

    def __init__(self, workspace: Path):
        self.ws = Path(workspace)
        self.files: dict[str, str] = {}
        src = self.ws / "src"
        for p in sorted(src.rglob("*")) if src.is_dir() else []:
            if p.is_file():
                self.files[p.relative_to(self.ws).as_posix()] = p.read_text(encoding="utf-8", errors="ignore")
        self.chunks: list[Chunk] = [c for rel, t in self.files.items() for c in _chunks(rel, t)]
        self.by_name: dict[str, list[Chunk]] = {}
        for c in self.chunks:
            if c.name:
                self.by_name.setdefault(c.name, []).append(c)

    def _other_moment_names(self, moment_id: str, all_ids: list[str]) -> set[str]:
        mine = names_for(moment_id)
        return {n for i in all_ids if str(i) != str(moment_id) for n in names_for(i)} - mine

    def dependency(self, moment: dict, all_ids: list[str]) -> list[tuple[str, str]]:
        """[(label, text)] making up what the moment's source consists of."""
        explicit = [f for f in (moment.get("files") or []) if isinstance(f, str)]
        if explicit:
            out = []
            for f in sorted(set(explicit)):
                p = self.ws / f
                if p.is_file():
                    out.append((f, p.read_text(encoding="utf-8", errors="ignore")))
                else:
                    out.append((f, "<missing>"))
            return out
        mid = str(moment.get("id"))
        mine = names_for(mid)
        owners = [c for c in self.chunks if c.name and _is_owner(c.name, mine)]
        if not owners:
            return sorted(self.files.items())  # cannot localize: depend on everything (broad, never wrong)
        theirs = self._other_moment_names(mid, all_ids)
        picked: dict[int, Chunk] = {id(c): c for c in owners}
        queue = list(owners)
        while queue:
            c = queue.pop()
            for ident in set(_IDENT.findall(c.text)):
                if ident in theirs and ident not in mine:
                    continue
                for dep in self.by_name.get(ident, ()):
                    if id(dep) not in picked and not (dep.name in theirs and dep.name not in mine):
                        picked[id(dep)] = dep
                        queue.append(dep)
        parts = [(f"{c.rel}#{c.name}", c.text) for c in picked.values()]
        parts += self._placement_lines(mid, mine, theirs, {c.rel for c in owners})
        return sorted(parts)

    def _placement_lines(self, mid: str, mine: set[str], theirs: set[str], owner_files: set[str]) -> list[tuple[str, str]]:
        """Lines elsewhere that mention the moment (its Sequence on the timeline, its mount point), with the lines
        directly above them up to the enclosing Sequence-like opening, never reaching into another moment's lines."""
        word = re.compile(r"(?<![\w$-])(?:" + "|".join(re.escape(n) for n in sorted(mine, key=len, reverse=True)) + r")(?![\w$-])")
        other = (
            re.compile(r"(?<![\w$-])(?:" + "|".join(re.escape(n) for n in sorted(theirs, key=len, reverse=True)) + r")(?![\w$-])")
            if theirs else None
        )
        out: list[tuple[str, str]] = []
        for rel, text in self.files.items():
            lines = _strip_imports(text)
            taken: list[str] = []
            for i, line in enumerate(lines):
                if not word.search(line) or line.lstrip().startswith(("//", "/*", "*", "{/*")):
                    continue  # prose in a comment is not a placement
                # a declaration of the moment itself is already covered through its chunk
                if _DECL.match(line) and rel in owner_files:
                    continue
                block = [line]
                if not _SEQ_HINT.search(line):
                    j = i - 1
                    while j >= 0 and i - j <= 4:
                        if other and other.search(lines[j]):
                            break
                        block.insert(0, lines[j])
                        if _SEQ_HINT.search(lines[j]):
                            break
                        j -= 1
                taken.append("\n".join(block))
            if taken:
                out.append((f"{rel}@{mid}", "\n---\n".join(taken)))
        return out


def assets_text_hash(workspace: Path, text: str) -> str:
    """Hash of the staged assets the given source text mentions by file stem (head/tail fingerprint of large files)."""
    pub = Path(workspace) / "public"
    h = hashlib.sha256()
    if pub.is_dir():
        for p in sorted(pub.rglob("*")):
            if not p.is_file() or p.name in SKIP_PUBLIC or p.suffix == ".key" or p.name.startswith("."):
                continue
            if p.stem in text or p.name in text:
                size = p.stat().st_size
                h.update(p.relative_to(pub).as_posix().encode())
                h.update(str(size).encode())
                with p.open("rb") as fh:
                    h.update(fh.read(1 << 20))
                    if size > (2 << 20):
                        fh.seek(-(1 << 20), 2)
                        h.update(fh.read(1 << 20))
    return h.hexdigest()[:16]


def moment_hash(
    workspace: Path, clean_sha: str, moment: dict, all_ids: list[str], edits: list[dict] | None = None,
    *, index: Index | None = None,
) -> str:
    """The dependency-scoped fingerprint of one moment (see the module docstring)."""
    idx = index or Index(workspace)
    h = hashlib.sha256(clean_sha.encode())
    start, end = float(moment.get("start", 0) or 0), float(moment.get("end", 0) or 0)
    h.update(f"|{start:.3f}-{end:.3f}|".encode())
    dep = idx.dependency(moment, all_ids)
    for label, text in dep:
        h.update(label.encode())
        h.update(b"\0")
        h.update(text.encode("utf-8", errors="ignore"))
        h.update(b"\0")
    h.update(assets_text_hash(workspace, "\n".join(t for _, t in dep)).encode())
    for e in sorted((e for e in edits or [] if float(e["start"]) < end and float(e["end"]) > start), key=lambda e: e["id"]):
        h.update(f"|cap{e['id']}:{float(e['start']):.3f}-{float(e['end']):.3f}:{e['text']}".encode())
    return PREFIX + h.hexdigest()[:16]


__all__ = ["PREFIX", "Index", "assets_text_hash", "moment_hash", "names_for"]
