"""One coherent review state for the first stop of a normal edit.

Everything here is a read-only view over artifacts that already exist (the EDL, the camera look, the treatment locks,
the Director's decision and status, the optional edit plan). It adds no decisions of its own and maps no semantic
category to a visual: the Creative Director owns the execution of every proposed moment.

The overview answers, in order: what was removed from the raw footage, what stable editing is planned, which creative
scenes are proposed (and why), which previews exist, what is still waiting, and what blocks the final render.
"""
from __future__ import annotations

import json
from pathlib import Path

from video_edit_agent.review import locked_treatments as locks

OVERVIEW_JSON = "editing_plan.json"
OVERVIEW_MD = "editing_plan.md"

PENDING, APPROVED, REJECTED, NEEDS_REVISION = "pending", "approved", "rejected", "needs revision"
CREATIVE_TYPES = (locks.TREATMENT_ADVANCED, locks.TREATMENT_DYNAMIC)
_MIN_GAP_S = 0.05
_SETTLED_CREATIVE_STATES = ("done", "scenes_ready", "no_advanced_scene", "no_generator")


def _review_dir(edit_dir: Path) -> Path:
    edit_dir = Path(edit_dir)
    return edit_dir if edit_dir.name == "review" else edit_dir / "review"


def pending_creative(review_dir: Path) -> list[locks.LockedTreatment]:
    """Creative treatments (designed scenes, advanced shots) still waiting for a decision."""
    return [
        lk for lk in locks.load_locks(Path(review_dir)).locks
        if lk.treatment_type in CREATIVE_TYPES and lk.approval_status == locks.PENDING
    ]


def preview_of(review_dir: Path, lk: locks.LockedTreatment) -> Path | None:
    """The preview that shows the lock's CURRENT recipe (a stale or missing one is None and never counts)."""
    if lk.treatment_type == locks.TREATMENT_DYNAMIC:
        from video_edit_agent.creative import workflow as dyn

        return dyn.current_preview(review_dir, lk)
    if lk.treatment_type == locks.TREATMENT_ADVANCED:
        from video_edit_agent.advanced import workflow as adv

        return adv.current_preview(review_dir, lk)
    if lk.approval_status == locks.APPROVED and lk.locked_preview_path:
        return Path(lk.locked_preview_path)
    from video_edit_agent.render import treatment_preview as tpreview

    if lk.treatment_type == locks.TREATMENT_HEADLINE:
        p = tpreview.headline_preview_path(review_dir, lk)
        return p if p.exists() else None
    return None


def lock_state(review_dir: Path, lk: locks.LockedTreatment) -> str:
    if lk.approval_status == locks.REJECTED:
        return REJECTED
    if lk.approval_status == locks.APPROVED:
        return APPROVED
    if lk.approval_status == locks.PENDING and preview_of(review_dir, lk) is not None:
        return PENDING
    return NEEDS_REVISION  # pending without a preview of its current recipe (new revision, stale or unrendered)


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None


def _removed(edl) -> dict:
    """What the cleanup took out of the raw timeline, from the EDL alone."""
    cuts: list[dict] = []
    kept_pauses: list[dict] = []
    clips = list(edl.clips)
    for i, c in enumerate(clips):
        if c.pause_kind and c.pause_after_s > 0:
            kept_pauses.append({"at": round(c.timeline_out, 2), "seconds": round(c.pause_after_s, 2), "kind": c.pause_kind})
        if i == 0 and c.source_in > _MIN_GAP_S:
            cuts.append({"source_start": 0.0, "source_end": round(c.source_in, 2), "seconds": round(c.source_in, 2), "where": "start"})
        if i + 1 < len(clips) and clips[i + 1].source_file == c.source_file:
            gap = clips[i + 1].source_in - c.source_out
            if gap > _MIN_GAP_S:
                cuts.append({
                    "source_start": round(c.source_out, 2), "source_end": round(clips[i + 1].source_in, 2),
                    "seconds": round(gap, 2), "where": "between takes", "at_timeline": round(c.timeline_out, 2),
                })
    return {
        "kept_seconds": round(edl.total_duration, 2),
        "removed_seconds": round(sum(c["seconds"] for c in cuts), 2),
        "cuts": cuts,
        "kept_pauses": kept_pauses,
    }


def _why_by_scene(review_dir: Path) -> dict[str, dict]:
    data = _load_json(review_dir / "creative" / "decision.json") or {}
    out: dict[str, dict] = {}
    for p in data.get("accepted", []):
        tid = f"dyn_{round(float(p.get('window_start', 0.0)) * 1000):07d}"
        out[tid] = {"why": p.get("why", ""), "idea": p.get("semantic_description", ""), "concept": p.get("concept", "")}
    return out


def _creative_entry(review_dir: Path, lk: locks.LockedTreatment, why: dict[str, dict]) -> dict:
    preview = preview_of(review_dir, lk)
    entry = {
        "id": lk.treatment_id, "kind": "designed scene" if lk.treatment_type == locks.TREATMENT_DYNAMIC else "advanced shot",
        "status": lock_state(review_dir, lk), "start": round(lk.start, 2), "end": round(lk.end, 2),
        "revision": lk.revision, "preview": str(preview) if preview else None, "why": "", "description": "",
    }
    if lk.dynamic is not None:
        info = why.get(lk.treatment_id, {})
        entry["description"] = lk.dynamic.description or info.get("concept", "")
        entry["why"] = info.get("why") or info.get("idea") or ""
        entry["revision"] = lk.dynamic.revision
        if lk.dynamic.change_note:
            entry["last_change"] = lk.dynamic.change_note
    elif lk.advanced is not None:
        from video_edit_agent.advanced import workflow as adv

        entry["why"] = " ".join(adv.reasons_text(lk.advanced, "en"))
    return entry


def build(edit_dir: Path) -> dict:
    """The review state as plain data (written to `review/editing_plan.json`)."""
    from video_edit_agent.editorial import edl as edl_io
    from video_edit_agent.review import camera_look, edit_plan, setup_choices

    edit_dir = Path(edit_dir)
    edit_dir = edit_dir.parent if edit_dir.name == "review" else edit_dir
    review_dir = edit_dir / "review"
    edl_path = edit_dir / "edl.json"
    out: dict = {"removed": None, "stable": {}, "creative": {"scenes": [], "kept_simple": [], "waiting": None}, "blocking": []}
    if edl_path.exists():
        out["removed"] = _removed(edl_io.load(edl_path))

    look = camera_look.load_look(review_dir).current
    choices = setup_choices.load_choices(review_dir)
    stable: dict = {
        "camera": "no camera movement" if look.zoom_scale == 0 else "subtle zoom moves to keep the picture alive",
        "camera_status": look.status,
        "captions": f"burned-in word-timed captions ({choices.caption_style or 'brand style'})" if choices else "burned-in word-timed captions",
        "treatments": [],
        "planned_moments": [],
    }
    store = locks.load_locks(review_dir)
    for lk in store.locks:
        if lk.treatment_type in CREATIVE_TYPES:
            continue
        stable["treatments"].append({
            "id": lk.treatment_id, "kind": lk.treatment_type, "text": lk.text, "status": lock_state(review_dir, lk),
            "start": round(lk.start, 2), "end": round(lk.end, 2),
            "preview": str(p) if (p := preview_of(review_dir, lk)) else None,
        })
    plan = edit_plan.load_plan(review_dir)
    if plan is not None:
        stable["planned_moments"] = [
            {"number": s.number, "start": round(s.timeline_start, 2), "end": round(s.timeline_end, 2),
             "treatment": s.effective_treatment, "status": getattr(s.status, "value", str(s.status)), "why": s.reason}
            for s in plan.slots
        ]
    out["stable"] = stable

    why = _why_by_scene(review_dir)
    out["creative"]["scenes"] = [
        _creative_entry(review_dir, lk, why) for lk in store.locks if lk.treatment_type in CREATIVE_TYPES
    ]
    decision = _load_json(review_dir / "creative" / "decision.json") or {}
    out["creative"]["kept_simple"] = [
        {"id": r.get("proposal_id", ""), "why": r.get("reason", "")} for r in decision.get("rejections", [])
    ] + [{"id": "", "why": n} for n in decision.get("notes", [])]
    if decision.get("no_advanced_scene") and decision.get("no_scene_reason"):
        out["creative"]["kept_simple"].append({"id": "", "why": decision["no_scene_reason"]})
    from video_edit_agent.creative import auto

    status = auto.load_status(review_dir)
    out["creative"]["status"] = status["status"] if status else None
    if status and status["status"] in (auto.AWAITING_PROPOSALS, auto.AWAITING_SCENES):
        out["creative"]["waiting"] = {
            "status": status["status"], "details": status.get("notes", []),
            "resume": "the next `videoedit edit` (or `videoedit creative run`) picks up the answer; nothing is lost",
        }
    out["blocking"] = [lk.treatment_id for lk in pending_creative(review_dir)]
    return out


def render_markdown(data: dict) -> str:
    lines = ["# Editing plan", ""]
    removed = data.get("removed")
    lines += ["## 1. Removed from the raw footage"]
    if removed is None:
        lines.append("- (no cleanup timeline yet)")
    else:
        lines.append(f"- kept {removed['kept_seconds']}s; cut {removed['removed_seconds']}s in {len(removed['cuts'])} place(s)")
        lines += [f"- cut {c['seconds']}s {c['where']} (source {c['source_start']}-{c['source_end']}s)" for c in removed["cuts"][:20]]
        lines += [f"- pause kept: {p['seconds']}s ({p['kind']}) at {p['at']}s" for p in removed["kept_pauses"][:20]]
    st = data["stable"]
    lines += ["", "## 2. Stable editing planned", f"- camera: {st['camera']} ({st['camera_status']})", f"- captions: {st['captions']}"]
    for t in st["treatments"]:
        lines.append(f"- {t['kind']} «{t['text']}» {t['start']}-{t['end']}s: {t['status']}" + (f" - preview {t['preview']}" if t["preview"] else ""))
    for m in st["planned_moments"]:
        lines.append(f"- planned moment {m['number']} {m['start']}-{m['end']}s: {m['treatment']} ({m['status']}) {m['why']}".rstrip())
    cr = data["creative"]
    lines += ["", "## 3. Creative scenes proposed"]
    if not cr["scenes"]:
        lines.append("- none yet")
    for s in cr["scenes"]:
        lines.append(f"- {s['id']} ({s['kind']}) {s['start']}-{s['end']}s: **{s['status']}** (revision {s['revision']})")
        if s["why"]:
            lines.append(f"  - why: {s['why']}")
        if s["description"]:
            lines.append(f"  - idea: {s['description']}")
        lines.append(f"  - preview: {s['preview'] or 'none for the current version'}")
    if cr["kept_simple"]:
        lines += ["", "### Moments kept simple"] + [f"- {k['id']} {k['why']}".replace("-  ", "- ") for k in cr["kept_simple"]]
    if cr["waiting"]:
        lines += ["", f"### Waiting: {cr['waiting']['status']}"] + [f"- {d}" for d in cr["waiting"]["details"]] + [f"- {cr['waiting']['resume']}"]
    lines += ["", "## 4. Before the final render"]
    lines.append("- decide (approve / reject / remove): " + ", ".join(data["blocking"]) if data["blocking"] else "- no creative scene is waiting for a decision")
    return "\n".join(lines) + "\n"


def write(edit_dir: Path) -> dict:
    data = build(edit_dir)
    review_dir = _review_dir(edit_dir)
    review_dir.mkdir(parents=True, exist_ok=True)
    (review_dir / OVERVIEW_JSON).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (review_dir / OVERVIEW_MD).write_text(render_markdown(data), encoding="utf-8")
    return data


def draft_readiness(edit_dir: Path, *, creative_enabled: bool = True) -> str | None:
    """None when a review draft is meaningful; otherwise why it is too early (never a stable-only draft by accident)."""
    from video_edit_agent.creative import auto

    review_dir = _review_dir(edit_dir)
    if not (review_dir / "timeline_review.json").exists():
        return "The editing plan has not been prepared yet. Run `videoedit edit <video>` first: it analyses the footage and stops for your review."
    if creative_enabled:
        status = auto.load_status(review_dir)
        has_scenes = any(lk.treatment_type == locks.TREATMENT_DYNAMIC for lk in locks.load_locks(review_dir).locks)
        if status is None and not has_scenes:
            return "The creative review has not run yet. Run `videoedit edit <video>` (without --draft) so proposed scenes and their previews exist, or pass --no-creative to draft the stable edit only."
        if status is not None and status["status"] in (auto.AWAITING_PROPOSALS, auto.AWAITING_SCENES):
            return (f"The creative review is still waiting on the creative generator ({status['status']}). "
                    "Run `videoedit edit <video>` again once it has answered, or pass --no-creative to draft the stable edit only.")
    return None
