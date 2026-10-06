"""VisualHistory: what the project's dynamic scenes already look like, for repetition / diversity bookkeeping only."""
from __future__ import annotations

from pathlib import Path

from video_edit_agent.creative.models import VisualDescriptor
from video_edit_agent.creative.restraint import Placed
from video_edit_agent.review import locked_treatments as locks


def dynamic_locks(review_dir: Path) -> list[locks.LockedTreatment]:
    """Approved and pending dynamic scenes (rejected ones no longer shape the edit)."""
    return [
        lk for lk in locks.load_locks(review_dir).locks
        if lk.treatment_type == locks.TREATMENT_DYNAMIC and lk.dynamic is not None and lk.approval_status != locks.REJECTED
    ]


def visual_history(review_dir: Path) -> list[VisualDescriptor]:
    return [lk.dynamic.descriptor for lk in dynamic_locks(review_dir) if lk.dynamic is not None]


def placed_scenes(review_dir: Path) -> list[Placed]:
    return [Placed(lk.start, lk.end, lk.dynamic.descriptor) for lk in dynamic_locks(review_dir) if lk.dynamic is not None]
