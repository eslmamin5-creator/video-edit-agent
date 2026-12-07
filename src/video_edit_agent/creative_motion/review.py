"""Chat-first review state for the direct-Remotion creative path.

The model talks to the user; this module only stores state and answers thin, deterministic questions:

  - per-moment review status (PENDING / APPROVED / NEEDS_REVISION / REJECTED), an optional note, a revision counter
    and the sources an approval was given for (so an approval never stays silently valid after the TSX, the clean
    video or a referenced asset changed),
  - caption blocks (only when captions are active) with a DISPLAY override layer: the verbatim transcript is never
    written to,
  - the blocker count and the explicit full-review permission gate, plus revisioned `full_review_vNNN.mp4` records,
  - HUMAN PROVENANCE: an approval (moment, full-review permission, whole video) is only recorded together with the
    user's own words and only after the item was PRESENTED to the user for the current revision. Internal QA
    (a valid render, passing checks) makes a moment READY_FOR_REVIEW, never approved,
  - the persisted caption decision (INCLUDE / EXCLUDE / ASK_USER) that a creative review needs before it can finish.

Nothing here interprets natural language and nothing describes how a moment looks: what a moment looks like is
the TSX. `review.json` sits beside `moments.json` (which the model owns) so neither overwrites the other.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from video_edit_agent.creative_motion import deps as deps_mod
from video_edit_agent.creative_motion import moments as moments_mod

PENDING, APPROVED, NEEDS_REVISION, REJECTED = "PENDING", "APPROVED", "NEEDS_REVISION", "REJECTED"
STATUSES = (PENDING, APPROVED, NEEDS_REVISION, REJECTED)

# Review stage of a moment (derived). Only USER_APPROVED counts towards "zero blockers".
NEEDS_PREVIEW, READY_FOR_REVIEW, PRESENTED_FOR_REVIEW, USER_APPROVED = (
    "NEEDS_PREVIEW", "READY_FOR_REVIEW", "PRESENTED_FOR_REVIEW", "USER_APPROVED")

CAPTION_DECISION_FILE = "caption_decision.json"
INCLUDE, EXCLUDE, ASK_USER = "INCLUDE", "EXCLUDE", "ASK_USER"
CAPTION_DECISIONS = (INCLUDE, EXCLUDE, ASK_USER)

ASSET_PENDING, ASSET_PRESENTED, ASSET_APPROVED, ASSET_REJECTED = (
    "PENDING", "PRESENTED", "APPROVED", "REJECTED",
)
ASSET_STATUSES = (ASSET_PENDING, ASSET_PRESENTED, ASSET_APPROVED, ASSET_REJECTED)

REVIEW_FILE = "review.json"
CAPTION_BLOCKS_FILE = "caption_blocks.json"
CAPTION_OVERRIDES_FILE = "caption_overrides.json"
FULL_PREFIX = "full_review_v"
LOW_CONFIDENCE = 0.5  # a word below this is "genuinely known to be doubtful"
NEAR_S = 1.5  # a timestamp this close to a block / moment still resolves to it
_SKIP_PUBLIC = {"clean.mp4", "transcript.json", "meta.json", "captions.json"}


class ReviewError(Exception):
    """A refused or unresolvable review action; the message is meant to be shown to the user."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def fmt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes):02d}:{rest:05.2f}"


def parse_time(text: str) -> float:
    """`00:37`, `1:02.5`, `@37`, `37s` or `37.5` -> seconds. Raises ValueError otherwise."""
    s = str(text).strip().lstrip("@").rstrip("sS").strip()
    if ":" in s:
        parts = [float(p) for p in s.split(":")]
        if not 2 <= len(parts) <= 3:
            raise ValueError(text)
        total = 0.0
        for p in parts:
            total = total * 60 + p
        return total
    return float(s)


# ---- state file ----------------------------------------------------------------------------------------------


def _state(creative_dir: Path) -> dict:
    s = _read(Path(creative_dir) / REVIEW_FILE, {})
    if not isinstance(s, dict):
        s = {}
    s.setdefault("version", 1)
    s.setdefault("moments", {})
    s.setdefault("removed", [])
    s.setdefault("full", {"permission": None, "versions": [], "final": None})
    s.setdefault("captions", {"presented": None})
    if not isinstance(s.get("asset_generations"), dict):
        s["asset_generations"] = {}
    return s


def _save(creative_dir: Path, state: dict) -> None:
    _write(Path(creative_dir) / REVIEW_FILE, state)


# ---- assets referenced by a moment's sources -----------------------------------------------------------------


def _file_fingerprint(p: Path) -> str:
    size = p.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with p.open("rb") as fh:
        h.update(fh.read(1 << 20))
        if size > (2 << 20):
            fh.seek(-(1 << 20), 2)
            h.update(fh.read(1 << 20))
    return h.hexdigest()[:12]


def assets_hash(workspace: Path, files: list[str] | None = None) -> str:
    """Hash of the staged assets (matte, brand, refs, fonts, ...) that the moment's sources mention by file stem.
    A plain textual reference check: no analysis. Large files are fingerprinted (size + head/tail), not read fully."""
    ws = Path(workspace)
    src = ws / "src"
    srcs = [ws / f for f in files] if files else sorted(src.rglob("*")) if src.is_dir() else []
    text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in srcs if p.is_file())
    pub = ws / "public"
    h = hashlib.sha256()
    if pub.is_dir():
        for p in sorted(pub.rglob("*")):
            if not p.is_file() or p.name in _SKIP_PUBLIC or p.suffix == ".key" or p.name.startswith("."):
                continue
            if p.stem in text or p.name in text:
                h.update(p.relative_to(pub).as_posix().encode())
                h.update(_file_fingerprint(p).encode())
    return h.hexdigest()[:16]


# ---- creative moments ----------------------------------------------------------------------------------------


@dataclass
class MomentView:
    ordinal: int
    id: str
    start: float
    end: float
    concept: str
    why: str
    status: str
    stale: bool
    note: str
    revision: int
    preview: str | None
    screenshots: list[str] = field(default_factory=list)
    invalidated: str | None = None
    presented: bool = False  # a presentation receipt exists for exactly this revision / hash
    approval: dict | None = None  # {actor, quote, at, hash, revision, presented_at}: only a user approval is here
    agent_note: str = ""  # the model's own remark: never user feedback, never changes a status

    @property
    def has_preview(self) -> bool:
        return bool(self.preview)

    @property
    def stage(self) -> str:
        if self.status == APPROVED:
            return USER_APPROVED
        if self.status in (NEEDS_REVISION, REJECTED):
            return self.status
        if not self.has_preview or self.stale:
            return NEEDS_PREVIEW
        return PRESENTED_FOR_REVIEW if self.presented else READY_FOR_REVIEW


def _ordered(data: dict) -> list[dict]:
    return sorted(data["moments"], key=lambda m: (float(m.get("start", 0) or 0), str(m.get("id"))))


def displayed_edits(creative_dir: Path) -> list[dict]:
    """The caption edits that are actually displayed: valid overrides only (a stale override is ignored)."""
    cdir = Path(creative_dir)
    if not captions_active(cdir):
        return []
    return [{"id": c.id, "start": c.start, "end": c.end, "text": c.displayed} for c in caption_views(cdir) if c.edited]


def moment_hash(
    creative_dir: Path, workspace: Path, clean_sha: str, moment: dict, *, data: dict | None = None,
    edits: list[dict] | None = None, index: deps_mod.Index | None = None,
) -> str:
    """The dependency-scoped fingerprint of one moment: its own sources, assets, time range and the displayed
    caption edits inside that range. Editing another moment's code or a caption elsewhere does not change it."""
    d = data if data is not None else moments_mod.load(Path(creative_dir))
    ids = [str(x.get("id")) for x in d["moments"]]
    ed = edits if edits is not None else displayed_edits(creative_dir)
    return deps_mod.moment_hash(workspace, clean_sha, moment, ids, ed, index=index)


def sync(creative_dir: Path, workspace: Path, clean_sha: str) -> list[MomentView]:
    """Brings review state in line with the registry and the current sources, persists it and returns the views.

    The invalidation rules (all deterministic, all scoped to the moment's own dependencies):
      - a new preview (different source hash) of an APPROVED or NEEDS_REVISION moment makes it PENDING again and
        bumps its revision: the revision has to be looked at,
      - an APPROVED moment whose own sources (its TSX and what it references, the clean video, its assets, the
        displayed captions inside its time range) changed since approval is PENDING again with `invalidated`
        saying why, even when nobody re-rendered yet. Other moments keep their approval."""
    cdir = Path(creative_dir)
    data = moments_mod.load(cdir)
    state = _state(cdir)
    views: list[MomentView] = []
    live = set()
    index = deps_mod.Index(workspace)
    edits = displayed_edits(cdir)
    dirty = False
    for n, m in enumerate(_ordered(data), start=1):
        mid = str(m.get("id"))
        live.add(mid)
        rec = state["moments"].setdefault(
            mid, {"status": PENDING, "note": "", "revision": 0, "last_hash": None, "approved_hash": None,
                  "approved_assets": None, "invalidated": None,
                  "presented": None, "approval": None, "agent_note": ""},
        )
        for k, v0 in (("presented", None), ("approval", None), ("agent_note", "")):
            rec.setdefault(k, v0)
        cur = moment_hash(cdir, workspace, clean_sha, m, data=data, edits=edits, index=index)
        # Records written before dependency scoping carry a whole-src hash. Adopt them only when they were still
        # current under the old rule: the move to the scoped hash must not invent or erase a review decision.
        legacy = None
        old = m.get("source_hash")
        if old and not str(old).startswith(deps_mod.PREFIX):
            legacy = legacy or (moments_mod.source_hash(workspace, clean_sha, m.get("files")), assets_hash(workspace, m.get("files")))
            if old == legacy[0]:
                if rec["last_hash"] == old:
                    rec["last_hash"] = cur
                m["source_hash"], dirty = cur, True
        ah = rec.get("approved_hash")
        if rec["status"] == APPROVED and ah and not str(ah).startswith(deps_mod.PREFIX):
            legacy = legacy or (moments_mod.source_hash(workspace, clean_sha, m.get("files")), assets_hash(workspace, m.get("files")))
            if ah == legacy[0] and rec.get("approved_assets") == legacy[1]:
                rec["approved_hash"], rec["approved_assets"] = cur, None
        shown = m.get("source_hash")
        if shown and shown != rec["last_hash"]:
            rec["revision"] = rec["revision"] + 1 if rec["last_hash"] else max(1, rec["revision"])
            if rec["last_hash"] and rec["status"] in (APPROVED, NEEDS_REVISION):
                rec["status"], rec["approved_hash"], rec["approved_assets"] = PENDING, None, None
                rec["approval"] = None
                rec["invalidated"] = "a new preview was rendered since the last review: it needs a fresh look"
            rec["last_hash"] = shown
        if rec["status"] == APPROVED and rec["approved_hash"] != cur:
            rec["status"], rec["approved_hash"], rec["approved_assets"] = PENDING, None, None
            rec["approval"] = None
            rec["invalidated"] = "this moment's sources (TSX, clean video, assets or captions in its range) changed since approval"
        if rec["status"] == APPROVED and not (rec.get("approval") or {}).get("quote"):
            # An approval with no recorded user action is not an approval (written before provenance existed, or
            # by something that was not the user): it never counts again until the user confirms.
            rec["status"], rec["approved_hash"], rec["approved_assets"] = PENDING, None, None
            rec["approval"] = None
            rec["invalidated"] = "this approval has no recorded user action: show it to the user and ask again"
        pres = rec.get("presented")
        if pres and pres.get("hash") != cur:
            rec["presented"] = None  # the presentation receipt belonged to a revision that no longer exists
        stale = moments_mod.is_stale(m, cur)
        views.append(MomentView(
            ordinal=n, id=mid, start=float(m.get("start", 0) or 0), end=float(m.get("end", 0) or 0),
            concept=str(m.get("concept", "")), why=str(m.get("why", "")), status=rec["status"], stale=stale,
            note=rec.get("note", ""), revision=rec["revision"], preview=m.get("preview"),
            screenshots=list(m.get("screenshots") or []), invalidated=rec.get("invalidated"),
            presented=bool(rec.get("presented")), approval=rec.get("approval"),
            agent_note=rec.get("agent_note", ""),
        ))
    for gone in [k for k in state["moments"] if k not in live]:
        del state["moments"][gone]
    if dirty:
        moments_mod.save(cdir, data)
    _save(cdir, state)
    return views


def _nearest(items: list, t: float, what: str):
    """The item containing `t`, else the closest one within NEAR_S (edge distance, then centre)."""
    def gap(x) -> float:
        return 0.0 if x.start - 1e-6 <= t <= x.end + 1e-6 else min(abs(t - x.start), abs(t - x.end))

    pool = [x for x in items if gap(x) <= NEAR_S]
    if not pool:
        raise ReviewError(f"No {what} at {fmt_time(t)}.")
    return min(pool, key=lambda x: (gap(x), abs(t - (x.start + x.end) / 2)))


def resolve_moment(views: list[MomentView], ref: str) -> MomentView:
    """id -> `first`/`last` -> visible ordinal -> timestamp (`00:37`, `@37`, `37s`). Raises ReviewError."""
    if not views:
        raise ReviewError("No creative moments are registered yet.")
    r = str(ref).strip()
    by_id = next((v for v in views if v.id == r), None)
    if by_id:
        return by_id
    low = r.lower().lstrip("#")
    if low in ("first", "الأول", "الاول"):
        return views[0]
    if low in ("last", "آخر", "اخر"):
        return views[-1]
    if re.fullmatch(r"\d+", low):
        n = int(low)
        if 1 <= n <= len(views):
            return views[n - 1]
        raise ReviewError(f"There is no moment number {n}; there are {len(views)}.")
    try:
        t = parse_time(r)
    except ValueError:
        raise ReviewError(f"Cannot resolve moment '{ref}': use an id, a number, first/last or a time like 00:37.") from None
    return _nearest(views, t, "moment")


def _hash_for(workspace: Path, clean_sha: str, creative_dir: Path, moment_id: str) -> str:
    m = moments_mod.find(moments_mod.load(creative_dir), moment_id) or {}
    return moment_hash(creative_dir, workspace, clean_sha, m)


def _need_quote(quote: str | None, what: str) -> str:
    q = (quote or "").strip()
    if not q:
        raise ReviewError(
            f"{what} needs the user's own words (--user-quote): a human decision, in a message the user sent after "
            "the item was shown to them. The agent cannot approve its own work."
        )
    return q


def moment_action(
    creative_dir: Path, workspace: Path, clean_sha: str, ref: str, action: str, *, note: str | None = None,
    keep_status: bool = False, user_quote: str | None = None,
) -> MomentView:
    """present | approve | reject | reopen | note | remove. Returns the (updated) view; for `remove` the view as it
    was.

    `present` records a presentation receipt (the moment, as it is now, was put in front of the user). `approve`
    needs that receipt for the current hash AND the user's quote, and stores both as the approval's provenance.
    A `note` carries user feedback only together with `user_quote`; without it the note is the agent's own remark
    and changes nothing."""
    cdir = Path(creative_dir)
    view = resolve_moment(sync(cdir, workspace, clean_sha), ref)
    state = _state(cdir)
    rec = state["moments"][view.id]
    if action == "present":
        if not view.has_preview:
            raise ReviewError(f"Moment {view.id} has no preview yet: render it first.")
        if view.stale:
            raise ReviewError(f"The preview of moment {view.id} is stale (sources changed): render it again first.")
        cur = _hash_for(workspace, clean_sha, cdir, view.id)
        rec["presented"] = {"at": _now(), "hash": cur, "revision": rec["revision"]}
    elif action == "approve":
        quote = _need_quote(user_quote, f"Approving moment {view.id}")
        if not view.has_preview:
            raise ReviewError(f"Moment {view.id} has no preview yet: render it first.")
        if view.stale:
            raise ReviewError(f"The preview of moment {view.id} is stale (sources changed): render it again first.")
        cur = _hash_for(workspace, clean_sha, cdir, view.id)
        pres = rec.get("presented")
        if not pres or pres.get("hash") != cur:
            raise ReviewError(
                f"Moment {view.id} was not presented to the user for this revision: present it, stop, and wait "
                "for the user's answer before recording an approval."
            )
        rec["approved_hash"], rec["approved_assets"] = cur, None
        rec["approval"] = {"actor": "user", "quote": quote, "at": _now(), "hash": cur,
                           "revision": rec["revision"], "presented_at": pres.get("at")}
        rec["status"], rec["invalidated"] = APPROVED, None
    elif action == "reject":
        rec["status"], rec["approved_hash"], rec["approved_assets"] = REJECTED, None, None
        rec["approval"] = None
        if (user_quote or "").strip():
            rec["feedback"] = {"actor": "user", "quote": user_quote.strip(), "at": _now()}
    elif action == "reopen":
        rec["status"], rec["approved_hash"], rec["approved_assets"], rec["invalidated"] = PENDING, None, None, None
        rec["approval"] = None
    elif action == "note":
        text = (note or "").strip()
        if (user_quote or "").strip():
            rec["note"] = text
            rec["feedback"] = {"actor": "user", "quote": user_quote.strip(), "at": _now()}
            if not keep_status and rec["note"] and rec["status"] != REJECTED:
                rec["status"], rec["approved_hash"], rec["approved_assets"] = NEEDS_REVISION, None, None
                rec["approval"] = None
        else:
            rec["agent_note"] = text  # the model's remark: it is not the user's feedback and changes no status
    elif action == "remove":
        state["removed"].append({"id": view.id, "start": view.start, "end": view.end, "concept": view.concept,
                                 "at": _now()})
        data = moments_mod.load(cdir)
        data["moments"] = [m for m in data["moments"] if str(m.get("id")) != view.id]
        moments_mod.save(cdir, data)
        state["moments"].pop(view.id, None)
        _save(cdir, state)
        return view
    else:
        raise ReviewError(f"unknown action {action}")
    _save(cdir, state)
    return next(v for v in sync(cdir, workspace, clean_sha) if v.id == view.id)


# ---- representative frames -----------------------------------------------------------------------------------


def _signature(path: Path) -> list[int]:
    from PIL import Image

    im = Image.open(path).convert("L").resize((24, 40))
    flat = getattr(im, "get_flattened_data", None) or im.getdata
    return list(flat())


def _dist(a: list[int], b: list[int]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / (len(a) * 255.0)


def pick_review_times(times: list[float], sigs: list[list[int]], *, max_frames: int = 5) -> list[float]:
    """Start/build, peak/middle and end frame from candidate frames, by plain pixel change (no semantics).

    Start = first candidate, end = last, peak = the middle candidate that differs most from both. A flat clip
    collapses to fewer frames; a clip with hard visual changes (a scene transform) gets the frames on both sides of
    the biggest ones, up to `max_frames`."""
    n = len(times)
    if n <= 1:
        return list(times)
    picks = {0, n - 1}
    if n > 2:
        picks.add(max(range(1, n - 1), key=lambda i: _dist(sigs[i], sigs[0]) + _dist(sigs[i], sigs[-1])))
    steps = sorted(range(1, n), key=lambda i: -_dist(sigs[i], sigs[i - 1]))
    for i in steps:
        if len(picks) >= max_frames or _dist(sigs[i], sigs[i - 1]) < 0.18:
            break
        picks.update({i - 1, i})
    chosen = sorted(picks)[:max_frames]
    # drop near-duplicates of the previous pick (a static moment is one picture, not three)
    out = [chosen[0]]
    for i in chosen[1:]:
        if _dist(sigs[i], sigs[out[-1]]) >= 0.02:
            out.append(i)
    return [times[i] for i in out]


def review_frames(creative_dir: Path, view: MomentView, *, candidates: int = 9) -> list[str]:
    """Representative stills of a moment's MP4 preview, relative to the creative dir, cached per preview."""
    from video_edit_agent.creative_motion import frames as frames_mod

    cdir = Path(creative_dir)
    if not view.preview or not (cdir / view.preview).is_file():
        return []
    mp4 = cdir / view.preview
    out_dir = cdir / "previews" / f"review-{view.id}"
    stamp = f"{mp4.stat().st_size}-{mp4.stat().st_mtime_ns}"
    marker = out_dir / "stamp.txt"
    existing = sorted(out_dir.glob("review-*.jpg")) if out_dir.is_dir() else []
    if existing and marker.is_file() and marker.read_text(encoding="utf-8") == stamp:
        return [p.relative_to(cdir).as_posix() for p in existing]
    if out_dir.is_dir():
        shutil.rmtree(out_dir, ignore_errors=True)
    cand = frames_mod.extract_frames(mp4, out_dir / "_c", count=candidates, height=160, prefix="c")
    try:
        sigs = [_signature(p) for _, p in cand]
        times = pick_review_times([t for t, _ in cand], sigs)
    finally:
        shutil.rmtree(out_dir / "_c", ignore_errors=True)
    got = frames_mod.extract_frames(mp4, out_dir, times=times, prefix="review")
    marker.write_text(stamp, encoding="utf-8")
    return [p.relative_to(cdir).as_posix() for _, p in got]


# ---- captions (only when active) -----------------------------------------------------------------------------


def captions_active(creative_dir: Path) -> bool:
    return (Path(creative_dir) / CAPTION_BLOCKS_FILE).is_file()


def build_caption_blocks(creative_dir: Path, transcript_path: Path) -> list[dict]:
    """Activates captions: one block per transcript segment (verbatim text, never edited), ids stable from here
    on. The transcript file itself is read, never written."""
    tr = _read(transcript_path, {})
    blocks = []
    for n, seg in enumerate(tr.get("segments", []), start=1):
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        confs = [w.get("confidence") for w in seg.get("words", []) if isinstance(w.get("confidence"), (int, float))]
        blocks.append({
            "id": n, "start": float(seg.get("start", 0)), "end": float(seg.get("end", 0)), "text": text,
            "min_confidence": round(min(confs), 3) if confs else None,
        })
    _write(Path(creative_dir) / CAPTION_BLOCKS_FILE, {"version": 1, "blocks": blocks})
    write_displayed_captions(creative_dir)
    return blocks


@dataclass
class CaptionView:
    id: int
    start: float
    end: float
    verbatim: str
    displayed: str
    status: str  # PENDING | APPROVED
    edited: bool
    low_confidence: bool
    override_stale: bool = False


def caption_views(creative_dir: Path) -> list[CaptionView]:
    cdir = Path(creative_dir)
    blocks = _read(cdir / CAPTION_BLOCKS_FILE, {}).get("blocks", [])
    ov = _read(cdir / CAPTION_OVERRIDES_FILE, {}).get("overrides", {})
    out = []
    for b in blocks:
        o = ov.get(str(b["id"]))
        valid = bool(o) and o.get("verbatim") == b["text"]  # an override only applies to the text it was made for
        mc = b.get("min_confidence")
        out.append(CaptionView(
            id=int(b["id"]), start=float(b["start"]), end=float(b["end"]), verbatim=b["text"],
            displayed=o["text"] if valid and o.get("text") else b["text"],
            status=APPROVED if o and o.get("approved") and (o.get("approval") or {}).get("quote")
            and (valid or not o.get("text")) else PENDING,
            edited=valid and bool(o.get("text")), low_confidence=mc is not None and mc < LOW_CONFIDENCE,
            override_stale=bool(o) and not valid and bool(o.get("text")),
        ))
    return out


def resolve_caption(views: list[CaptionView], ref: str) -> CaptionView:
    r = str(ref).strip()
    if re.fullmatch(r"\d+", r):
        v = next((x for x in views if x.id == int(r)), None)
        if v:
            return v
        raise ReviewError(f"There is no caption block {r}.")
    try:
        t = parse_time(r)
    except ValueError:
        raise ReviewError(f"Cannot resolve caption '{ref}': use a block id or a time like 00:23.") from None
    return _nearest(views, t, "caption block")


def caption_set_hash(creative_dir: Path) -> str:
    """Identity of the caption blocks a user was shown: ids, times and the verbatim text. Rebuilding the blocks
    from a changed transcript changes it; a display edit does not."""
    blocks = _read(Path(creative_dir) / CAPTION_BLOCKS_FILE, {}).get("blocks", [])
    h = hashlib.sha256()
    for b in blocks:
        h.update(f"{b['id']}|{b['start']}|{b['end']}|{b['text']}\n".encode())
    return h.hexdigest()[:16]


def present_captions(creative_dir: Path) -> list[CaptionView]:
    """Records that the caption blocks, as they are now, were put in front of the user (in chat, with ids and
    timestamps). Approving captions needs this receipt; the user's reply is what approves, never the receipt."""
    cdir = Path(creative_dir)
    if not captions_active(cdir):
        raise ReviewError("Captions are not active for this project (no caption blocks exist).")
    st = _state(cdir)
    st["captions"]["presented"] = {"at": _now(), "hash": caption_set_hash(cdir)}
    _save(cdir, st)
    return caption_views(cdir)


def captions_presented(creative_dir: Path) -> bool:
    pres = (_state(creative_dir).get("captions") or {}).get("presented")
    return bool(pres) and pres.get("hash") == caption_set_hash(creative_dir)


def caption_action(
    creative_dir: Path, ref: str | None, action: str, *, text: str | None = None, user_quote: str | None = None,
) -> list[CaptionView]:
    """approve | revise | reset | approve-all. Display-only: `caption_blocks.json` and the transcript are untouched.

    `approve` / `approve-all` need the user's quote AND a presentation receipt for the current blocks; `revise`
    (the user dictates the displayed wording) needs the quote. `reset` only drops a display edit."""
    cdir = Path(creative_dir)
    if not captions_active(cdir):
        raise ReviewError("Captions are not active for this project (no caption blocks exist).")
    quote = ""
    if action in ("approve", "approve-all", "revise"):
        quote = _need_quote(user_quote, f"Caption {action}")
    if action in ("approve", "approve-all") and not captions_presented(cdir):
        raise ReviewError(
            "The caption blocks were not presented to the user yet: show them in chat (`caption present`), stop, "
            "and wait for the user's wording review before recording an approval."
        )
    views = caption_views(cdir)
    store = _read(cdir / CAPTION_OVERRIDES_FILE, {"version": 1, "overrides": {}})
    ov = store.setdefault("overrides", {})
    prov = {"actor": "user", "quote": quote, "at": _now()}
    if action == "approve-all":
        for v in views:
            o = ov.setdefault(str(v.id), {"verbatim": v.verbatim, "text": None})
            o["approved"], o["approval"] = True, dict(prov)
            o["updated"] = prov["at"]
        touched = views
    else:
        v = resolve_caption(views, str(ref))
        o = ov.setdefault(str(v.id), {"verbatim": v.verbatim, "text": None})
        if action == "approve":
            o["approved"], o["approval"], o["updated"] = True, prov, prov["at"]
        elif action == "revise":
            if not (text or "").strip():
                raise ReviewError("The replacement caption text is empty.")
            o.update({"verbatim": v.verbatim, "text": text.strip(), "approved": True, "approval": prov,
                      "updated": prov["at"], "start": v.start, "end": v.end})
        elif action == "reset":
            ov.pop(str(v.id), None)
        else:
            raise ReviewError(f"unknown action {action}")
        touched = [v]
    _write(cdir / CAPTION_OVERRIDES_FILE, store)
    write_displayed_captions(cdir)
    fresh = {c.id: c for c in caption_views(cdir)}
    return [fresh[t.id] for t in touched]


DISPLAYED_CAPTIONS_FILE = "captions.json"  # in the workspace's public/: what a composition should render


def write_displayed_captions(creative_dir: Path) -> Path | None:
    """Writes `workspace/public/captions.json`: every caption block with the text to DISPLAY (the override while it
    is valid, else the verbatim text), so a composition renders what the user approved. Generated, never edited by
    hand; the transcript and `caption_blocks.json` are only read. Returns None when captions are not active or the
    workspace does not exist."""
    cdir = Path(creative_dir)
    pub = cdir / "workspace" / "public"
    if not captions_active(cdir) or not pub.is_dir():
        return None
    doc = {
        "version": 1,
        "note": "Generated by the product from caption_blocks.json + caption_overrides.json. Render `text`; "
                "`verbatim` is the spoken transcript text and is never changed.",
        "captions": [
            {"id": v.id, "start": v.start, "end": v.end, "text": v.displayed, "verbatim": v.verbatim,
             "edited": v.edited}
            for v in caption_views(cdir)
        ],
    }
    out = pub / DISPLAYED_CAPTIONS_FILE
    new = json.dumps(doc, ensure_ascii=False, indent=2)
    try:
        if out.is_file() and out.read_text(encoding="utf-8") == new:
            return out
    except OSError:
        pass
    out.write_text(new, encoding="utf-8")
    return out


def displayed_captions(creative_dir: Path) -> list[dict]:
    """What the composition should show: id, start, end, text. The verbatim text where nothing was overridden."""
    return [{"id": v.id, "start": v.start, "end": v.end, "text": v.displayed} for v in caption_views(creative_dir)]


# ---- the caption decision (creative edits) ------------------------------------------------------------------


def caption_decision(creative_dir: Path) -> dict | None:
    """The persisted decision, or None while undecided. A project whose caption blocks already exist (made before
    the decision was recorded) counts as an implicit INCLUDE so nothing silently regresses."""
    cdir = Path(creative_dir)
    d = _read(cdir / CAPTION_DECISION_FILE, None)
    if isinstance(d, dict) and d.get("decision") in CAPTION_DECISIONS:
        return d
    if captions_active(cdir):
        return {"decision": INCLUDE, "reason": "caption blocks already exist", "implicit": True, "evidence": [],
                "decided_by": "agent"}
    return None


def set_caption_decision(
    creative_dir: Path, decision: str, reason: str, *, evidence: list[str] | None = None,
    user_quote: str | None = None,
) -> dict:
    """Records INCLUDE / EXCLUDE / ASK_USER with a short reason and the evidence it rests on (user request,
    references, spoken content, target format). ASK_USER can only be resolved by the user's own answer."""
    cdir = Path(creative_dir)
    dec = str(decision).strip().upper().replace("-", "_")
    if dec not in CAPTION_DECISIONS:
        raise ReviewError(f"The caption decision must be one of {', '.join(CAPTION_DECISIONS)}.")
    why = (reason or "").strip()
    if not why:
        raise ReviewError("A caption decision needs a short reason.")
    prev = _read(cdir / CAPTION_DECISION_FILE, None)
    if isinstance(prev, dict) and prev.get("decision") == ASK_USER and dec != ASK_USER and not (user_quote or "").strip():
        raise ReviewError("The caption question is waiting for the user: record their answer with --user-quote.")
    rec = {"decision": dec, "reason": why, "evidence": [str(e) for e in (evidence or [])], "at": _now(),
           "decided_by": "user" if (user_quote or "").strip() else "agent"}
    if (user_quote or "").strip():
        rec["quote"] = user_quote.strip()
    _write(cdir / CAPTION_DECISION_FILE, rec)
    return rec


def recommend_caption_decision(
    *, user_request: str | None = None, references_total: int = 0, references_with_captions: int = 0,
    has_spoken_content: bool = True, target_format: str = "",
) -> dict:
    """A deterministic starting point for the decision, NOT the decision. `user_request` is "yes" / "no" / None
    (what the user asked for explicitly). Consistent captions in every reference are strong evidence to INCLUDE;
    conflicting or thin evidence is ASK_USER; nothing spoken means there is nothing to caption."""
    ur = (user_request or "").strip().lower()
    if ur in ("no", "none", "exclude", "false"):
        return {"decision": EXCLUDE, "reason": "the user asked for no captions", "strength": "explicit"}
    if ur in ("yes", "include", "true"):
        return {"decision": INCLUDE, "reason": "the user asked for captions", "strength": "explicit"}
    if not has_spoken_content:
        return {"decision": EXCLUDE, "reason": "there is no spoken content to caption", "strength": "strong"}
    if references_total > 0:
        if references_with_captions == references_total:
            return {"decision": INCLUDE, "strength": "strong",
                    "reason": f"all {references_total} reference video(s) caption their speech"}
        if references_with_captions == 0:
            return {"decision": EXCLUDE, "strength": "moderate",
                    "reason": f"none of the {references_total} reference video(s) show captions"}
        return {"decision": ASK_USER, "strength": "conflicting",
                "reason": f"{references_with_captions} of {references_total} references caption: conflicting"}
    return {"decision": ASK_USER, "strength": "none",
            "reason": f"no reference evidence and no request; spoken content in a {target_format or 'this'} format"}


# ---- summary, blockers and the full-review gate --------------------------------------------------------------


@dataclass
class Summary:
    moments: list[MomentView]
    captions: list[CaptionView] | None
    blockers: list[str]
    caption_decision: dict | None = None

    def counts(self) -> dict:
        c = {s: 0 for s in STATUSES}
        for m in self.moments:
            c[m.status] += 1
        return c


def summary(creative_dir: Path, workspace: Path, clean_sha: str) -> Summary:
    views = sync(creative_dir, workspace, clean_sha)
    caps = caption_views(creative_dir) if captions_active(creative_dir) else None
    blockers: list[str] = []
    for v in views:
        if v.status != APPROVED:
            why = {PENDING: "waiting for review", NEEDS_REVISION: "needs revision", REJECTED: "rejected"}[v.status]
            if v.invalidated and v.status == PENDING:
                why = "approval invalidated: " + v.invalidated
            elif v.status == PENDING and not v.has_preview:
                why = "no preview rendered yet"
            elif v.status == PENDING and v.stale:
                why = "preview is stale: render it again"
            blockers.append(f"moment {v.id} ({fmt_time(v.start)}-{fmt_time(v.end)}): {why}")
        elif v.stale:
            blockers.append(f"moment {v.id}: preview is stale")
    if not views:
        blockers.append("no creative moments are registered")
    cdec = caption_decision(creative_dir)
    if cdec is None:
        blockers.append("caption decision not made: choose INCLUDE, EXCLUDE or ASK_USER (with a reason)")
    elif cdec["decision"] == ASK_USER:
        blockers.append("caption decision is waiting for the user's answer")
    elif cdec["decision"] == INCLUDE and caps is None:
        blockers.append("captions are decided INCLUDE but the caption blocks are not built yet")
    if cdec is not None and cdec["decision"] == INCLUDE and caps is not None and not captions_presented(creative_dir):
        blockers.append("captions are decided INCLUDE but were not presented to the user for wording review")
    for c in caps or []:
        if c.status != APPROVED and c.low_confidence:
            blockers.append(f"caption {c.id} ({fmt_time(c.start)}): low confidence, not yet reviewed")
        if c.override_stale:
            blockers.append(f"caption {c.id}: the displayed edit no longer matches its source text")
    return Summary(views, caps, blockers, cdec)


def _fingerprint(s: Summary, clean_sha: str) -> str:
    h = hashlib.sha256(clean_sha.encode())
    for m in s.moments:
        h.update(f"{m.id}:{m.status}:{m.revision}".encode())
    for c in s.captions or []:
        h.update(f"{c.id}:{c.displayed}".encode())
    return h.hexdigest()[:16]


def full_state(creative_dir: Path) -> dict:
    """The full-review state. A permission, an approval or a final without a recorded USER action (written before
    provenance existed, or by something that was not the user) is reported as absent."""
    full = _state(creative_dir)["full"]
    perm = full.get("permission")
    if perm and not perm.get("quote"):
        full["permission"] = None
    for v in full.get("versions", []):
        if v.get("approved") and not (v.get("approval") or {}).get("quote"):
            v["approved"] = False
    fin = full.get("final")
    if fin and not fin.get("quote"):
        full["final"] = None
    return full


def grant_full_review(creative_dir: Path, workspace: Path, clean_sha: str, *, user_quote: str | None = None) -> dict:
    """Records the user's explicit permission to spend a full render. Refused while blockers remain, and refused
    without the user's own words: the permission is a human decision, not an agent step."""
    quote = _need_quote(user_quote, "The full-review permission")
    s = summary(creative_dir, workspace, clean_sha)
    if s.blockers:
        raise ReviewError(f"{len(s.blockers)} blocker(s) remain; a full review render is not available yet.")
    st = _state(creative_dir)
    st["full"]["permission"] = {"granted_at": _now(), "fingerprint": _fingerprint(s, clean_sha),
                                "actor": "user", "quote": quote}
    _save(creative_dir, st)
    return st["full"]["permission"]


def revoke_full_review(creative_dir: Path) -> None:
    st = _state(creative_dir)
    st["full"]["permission"] = None
    _save(creative_dir, st)


def require_full_review_permission(creative_dir: Path, workspace: Path, clean_sha: str) -> Summary:
    """Deterministic gate in front of the full render: blockers 0, permission granted, and still valid for the
    current reviewed state (anything that changed after the permission was given voids it)."""
    s = summary(creative_dir, workspace, clean_sha)
    if s.blockers:
        raise ReviewError(f"{len(s.blockers)} blocker(s) remain; no full review render.")
    perm = full_state(creative_dir).get("permission")
    if not perm:
        raise ReviewError("The user has not given permission for the full review render yet.")
    if perm.get("fingerprint") != _fingerprint(s, clean_sha):
        revoke_full_review(creative_dir)
        raise ReviewError("The reviewed state changed after permission was given: ask again.")
    return s


def next_full_version(creative_dir: Path) -> int:
    prev = Path(creative_dir) / "previews"
    nums = [int(m.group(1)) for p in prev.glob(f"{FULL_PREFIX}*.mp4") if (m := re.search(r"v(\d+)", p.stem))] if prev.is_dir() else []
    nums += [int(v["version"]) for v in full_state(creative_dir).get("versions", [])]
    return max(nums, default=0) + 1


def record_full_review(
    creative_dir: Path, workspace: Path, clean_sha: str, *, version: int, rel_path: str, duration_s: float | None,
    audio: dict, expected_duration_s: float | None,
) -> dict:
    """Persists build/source hashes, archives the exact TSX sources reviewed, and consumes the permission."""
    cdir = Path(creative_dir)
    s = summary(cdir, workspace, clean_sha)
    archive = cdir / "previews" / f"{FULL_PREFIX}{version:03d}_sources"
    if archive.exists():
        raise ReviewError(f"{archive.name} already exists; full reviews are never overwritten.")
    src = Path(workspace) / "src"
    if src.is_dir():
        shutil.copytree(src, archive)
    rec = {
        "version": version, "file": rel_path, "created_at": _now(), "duration_s": duration_s,
        "expected_duration_s": expected_duration_s, "audio": audio, "clean_sha": clean_sha,
        "source_hash": moments_mod.source_hash(workspace, clean_sha),
        "moments": {m.id: {"revision": m.revision, "status": m.status} for m in s.moments},
        "captions": [{"id": c.id, "text": c.displayed} for c in (s.captions or [])],
        "sources_archive": archive.relative_to(cdir).as_posix(), "approved": False,
    }
    st = _state(cdir)
    st["full"]["versions"].append(rec)
    st["full"]["permission"] = None
    _save(cdir, st)
    return rec


def present_full_review(creative_dir: Path, workspace: Path, clean_sha: str, version: int | None = None) -> dict:
    """Records that the full review render was put in front of the user (a presentation receipt for exactly the
    sources it was rendered from). Whole-video approval needs it."""
    cdir = Path(creative_dir)
    st = _state(cdir)
    versions = st["full"]["versions"]
    if not versions:
        raise ReviewError("There is no full review render to present yet.")
    rec = versions[-1] if version is None else next((v for v in versions if int(v["version"]) == int(version)), None)
    if rec is None or rec is not versions[-1]:
        raise ReviewError("Only the latest full review render can be presented.")
    if rec["source_hash"] != moments_mod.source_hash(workspace, clean_sha):
        raise ReviewError("The sources changed after this full review was rendered: render it again first.")
    rec["presented"] = {"at": _now(), "source_hash": rec["source_hash"]}
    _save(cdir, st)
    return rec


def approve_full_review(
    creative_dir: Path, workspace: Path, clean_sha: str, version: int | None = None, *,
    user_quote: str | None = None,
) -> dict:
    """Whole-video approval, separate from moment approvals. Only the latest, still-current, PRESENTED version
    qualifies, and only together with the user's own words."""
    cdir = Path(creative_dir)
    quote = _need_quote(user_quote, "Approving the whole video")
    st = _state(cdir)
    versions = st["full"]["versions"]
    if not versions:
        raise ReviewError("There is no full review render to approve yet.")
    rec = versions[-1] if version is None else next((v for v in versions if int(v["version"]) == int(version)), None)
    if rec is None:
        raise ReviewError(f"No full review version {version}.")
    if rec is not versions[-1] and version is not None and int(version) != int(versions[-1]["version"]):
        raise ReviewError(f"Version {version} is superseded; review the latest (v{int(versions[-1]['version']):03d}).")
    if rec["source_hash"] != moments_mod.source_hash(workspace, clean_sha):
        raise ReviewError("The sources changed after this full review was rendered: it is no longer what would ship.")
    pres = rec.get("presented")
    if not pres or pres.get("source_hash") != rec["source_hash"]:
        raise ReviewError(
            "This full review was not presented to the user: present it, stop, and wait for their answer first."
        )
    rec["approved"] = True
    rec["approval"] = {"actor": "user", "quote": quote, "at": _now(), "presented_at": pres.get("at")}
    st["full"]["final"] = {"version": rec["version"], "file": rec["file"], "approved_at": _now(),
                           "actor": "user", "quote": quote}
    _save(cdir, st)
    return rec


# ---- cloud asset generation approvals (separate from moments/captions/full) ----------------------------------


@dataclass
class AssetApprovalView:
    asset_id: str
    status: str
    prompt: str
    presented: dict | None = None
    approval: dict | None = None
    feedback: dict | None = None


def _need_asset_id(asset_id: str) -> str:
    aid = str(asset_id or "").strip()
    if not aid:
        raise ReviewError("An asset_id is required.")
    return aid


def _valid_asset_approval(rec: dict | None) -> dict | None:
    if not isinstance(rec, dict) or rec.get("status") != ASSET_APPROVED:
        return None
    appr = rec.get("approval")
    if not isinstance(appr, dict):
        return None
    if appr.get("actor") != "user":
        return None
    if not str(appr.get("quote") or "").strip():
        return None
    if not str(appr.get("presented_at") or "").strip():
        return None
    return dict(appr)


def _asset_view(asset_id: str, rec: dict) -> AssetApprovalView:
    raw_status = str(rec.get("status") or ASSET_PENDING)
    valid_appr = _valid_asset_approval(rec)
    pres = rec.get("presented") if isinstance(rec.get("presented"), dict) else None
    fb = rec.get("feedback") if isinstance(rec.get("feedback"), dict) else None
    if raw_status == ASSET_APPROVED and valid_appr is None:
        status = ASSET_PRESENTED if pres and pres.get("at") else ASSET_PENDING
    elif raw_status in ASSET_STATUSES:
        status = raw_status
    else:
        status = ASSET_PENDING
    return AssetApprovalView(
        asset_id=asset_id,
        status=status,
        prompt=str(rec.get("prompt") or ""),
        presented=dict(pres) if pres else None,
        approval=valid_appr,
        feedback=dict(fb) if fb else None,
    )


def present_asset_generation(creative_dir: Path, asset_id: str, *, prompt: str = "") -> AssetApprovalView:
    """Records that a cloud asset generation request was presented to the user. Then stop and wait for their reply."""
    aid = _need_asset_id(asset_id)
    cdir = Path(creative_dir)
    st = _state(cdir)
    rec = st["asset_generations"].setdefault(
        aid, {"status": ASSET_PENDING, "prompt": "", "presented": None, "approval": None, "feedback": None},
    )
    clean_prompt = str(prompt or "").strip()
    rec["presented"] = {"at": _now(), "prompt": clean_prompt}
    if clean_prompt:
        rec["prompt"] = clean_prompt
    rec["status"] = ASSET_PRESENTED
    rec["approval"] = None
    _save(cdir, st)
    return _asset_view(aid, rec)


def approve_asset_generation(
    creative_dir: Path, asset_id: str, *, user_quote: str | None = None, prompt: str | None = None,
) -> AssetApprovalView:
    """Records the USER's explicit approval to generate one cloud asset. Refused without --user-quote or a prior
    presentation receipt. Completely separate from moment, treatment, or caption approvals."""
    aid = _need_asset_id(asset_id)
    quote = _need_quote(user_quote, f"Approving asset generation for {aid}")
    cdir = Path(creative_dir)
    st = _state(cdir)
    rec = st["asset_generations"].get(aid)
    pres = rec.get("presented") if isinstance(rec, dict) else None
    if not isinstance(pres, dict) or not str(pres.get("at") or "").strip():
        raise ReviewError(
            f"Asset generation for {aid} was not presented to the user yet: present it first "
            f"(`videoedit review asset present <video> {aid}`), stop, and wait for the user's answer."
        )
    if prompt is not None and str(prompt).strip():
        rec["prompt"] = str(prompt).strip()
    rec["status"] = ASSET_APPROVED
    rec["approval"] = {"actor": "user", "quote": quote, "at": _now(), "presented_at": pres.get("at")}
    _save(cdir, st)
    return _asset_view(aid, rec)


def reject_asset_generation(
    creative_dir: Path, asset_id: str, *, user_quote: str | None = None,
) -> AssetApprovalView:
    """Rejects cloud generation for this asset and clears any prior approval."""
    aid = _need_asset_id(asset_id)
    cdir = Path(creative_dir)
    st = _state(cdir)
    rec = st["asset_generations"].setdefault(
        aid, {"status": ASSET_PENDING, "prompt": "", "presented": None, "approval": None, "feedback": None},
    )
    rec["status"] = ASSET_REJECTED
    rec["approval"] = None
    if (user_quote or "").strip():
        rec["feedback"] = {"actor": "user", "quote": user_quote.strip(), "at": _now()}
    _save(cdir, st)
    return _asset_view(aid, rec)


def revoke_asset_generation(creative_dir: Path, asset_id: str) -> AssetApprovalView:
    """Resets an asset generation approval back to PENDING and clears both approval and presentation receipts."""
    aid = _need_asset_id(asset_id)
    cdir = Path(creative_dir)
    st = _state(cdir)
    rec = st["asset_generations"].setdefault(
        aid, {"status": ASSET_PENDING, "prompt": "", "presented": None, "approval": None, "feedback": None},
    )
    rec["status"] = ASSET_PENDING
    rec["approval"] = None
    rec["presented"] = None
    _save(cdir, st)
    return _asset_view(aid, rec)


def asset_generation_approval(creative_dir: Path, asset_id: str) -> dict | None:
    """Fail-closed reader for cloud asset generation approval provenance. Returns the approval dict ONLY when
    status is APPROVED with actor == 'user', a non-empty quote, and a presentation timestamp; otherwise None."""
    aid = str(asset_id or "").strip()
    if not aid:
        return None
    rec = (_state(Path(creative_dir)).get("asset_generations") or {}).get(aid)
    return _valid_asset_approval(rec)


def asset_generation_views(creative_dir: Path) -> list[AssetApprovalView]:
    """Sorted views for all tracked cloud asset generation approvals."""
    assets = _state(Path(creative_dir)).get("asset_generations") or {}
    return [
        _asset_view(str(aid), rec)
        for aid, rec in sorted(assets.items())
        if isinstance(rec, dict)
    ]


__all__ = [
    "APPROVED",
    "ASK_USER",
    "ASSET_APPROVED",
    "ASSET_PENDING",
    "ASSET_PRESENTED",
    "ASSET_REJECTED",
    "ASSET_STATUSES",
    "CAPTION_DECISIONS",
    "EXCLUDE",
    "INCLUDE",
    "NEEDS_PREVIEW",
    "NEEDS_REVISION",
    "PENDING",
    "PRESENTED_FOR_REVIEW",
    "READY_FOR_REVIEW",
    "REJECTED",
    "STATUSES",
    "USER_APPROVED",
    "AssetApprovalView",
    "CaptionView",
    "MomentView",
    "ReviewError",
    "Summary",
    "approve_asset_generation",
    "approve_full_review",
    "asset_generation_approval",
    "asset_generation_views",
    "assets_hash",
    "build_caption_blocks",
    "caption_action",
    "caption_decision",
    "caption_views",
    "captions_active",
    "displayed_captions",
    "displayed_edits",
    "fmt_time",
    "full_state",
    "grant_full_review",
    "moment_action",
    "moment_hash",
    "next_full_version",
    "parse_time",
    "pick_review_times",
    "present_asset_generation",
    "present_full_review",
    "recommend_caption_decision",
    "record_full_review",
    "reject_asset_generation",
    "require_full_review_permission",
    "resolve_caption",
    "resolve_moment",
    "review_frames",
    "revoke_asset_generation",
    "revoke_full_review",
    "set_caption_decision",
    "summary",
    "sync",
    "write_displayed_captions",
]
