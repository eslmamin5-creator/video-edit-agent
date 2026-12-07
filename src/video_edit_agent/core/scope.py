"""EditScope: what a request actually asks for, so only that capability set runs.

There is deliberately no natural-language parsing here. The agent (or the user) reads the request and names the
scope; this module only validates the contract and derives which systems the scope needs. "Cut only the pauses" must
not wake captions, B-roll, motion, references, Gemini or the Creative Director.

Modes:
  surgical  cut pauses / retakes / trim the head or tail. Minimum capability set, local-first.
  content   surgical + captions.
  creative  a clean cut (pauses + retakes) staged into a direct-Remotion workspace the model designs in.
            It does NOT run the legacy pipeline, StyleDNA or the Creative Director.
  legacy    the previous end-to-end behaviour, unchanged.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

SURGICAL = "surgical"
CONTENT = "content"
CREATIVE = "creative"
LEGACY = "legacy"
MODES = (SURGICAL, CONTENT, CREATIVE, LEGACY)
DEFAULT_MODE = SURGICAL

OP_CUT_PAUSES = "cut-pauses"
OP_RETAKES = "retakes"
OP_CAPTIONS = "captions"
OPERATIONS = (OP_CUT_PAUSES, OP_RETAKES, OP_CAPTIONS)

# Systems a scoped (surgical/content) run never initialises. Recorded in the persisted summary for audit only.
_NEVER_IN_SCOPED_RUNS = (
    "b-roll", "motion graphics", "semantic headline", "creative director", "reference analysis",
    "hyperframes", "remotion", "gemini visual qa", "brand treatments",
)


@dataclass(frozen=True)
class EditScope:
    mode: str = DEFAULT_MODE
    cut_pauses: bool = False
    remove_retakes: bool = False
    cut_first: float = 0.0  # seconds removed from the start of the source
    cut_last: float = 0.0  # seconds removed from the end of the source
    captions: bool = False

    @classmethod
    def from_request(
        cls,
        scope: str | None = None,
        ops: Sequence[str] = (),
        *,
        cut_first: float = 0.0,
        cut_last: float = 0.0,
    ) -> EditScope:
        mode = (scope or DEFAULT_MODE).strip().lower()
        if mode not in MODES:
            raise ValueError(f"scope must be one of: {', '.join(MODES)}")
        if cut_first < 0 or cut_last < 0:
            raise ValueError("cut-first / cut-last must not be negative")
        if mode in (CREATIVE, LEGACY):
            return cls(mode=mode)
        named = {o.strip().lower() for o in ops if o and o.strip()}
        unknown = named - set(OPERATIONS)
        if unknown:
            raise ValueError(
                f"unknown operation(s): {', '.join(sorted(unknown))}; use {', '.join(OPERATIONS)} or a wider --scope"
            )
        trims = cut_first > 0 or cut_last > 0
        captions = OP_CAPTIONS in named or mode == CONTENT
        cut_pauses = OP_CUT_PAUSES in named
        retakes = OP_RETAKES in named
        if not (cut_pauses or retakes or trims or OP_CAPTIONS in named):
            # Nothing narrower was named: the minimum useful cleanup (pauses + retakes), and captions for `content`.
            cut_pauses = retakes = True
        # Taking retakes out is a take decision, and its default pause handling comes with it.
        cut_pauses = cut_pauses or retakes
        return cls(
            mode=CONTENT if captions else SURGICAL, cut_pauses=cut_pauses, remove_retakes=retakes,
            cut_first=float(cut_first), cut_last=float(cut_last), captions=captions,
        )

    @property
    def runs_full_pipeline(self) -> bool:
        """Only `legacy` runs the old end-to-end pipeline."""
        return self.mode == LEGACY

    @property
    def is_creative(self) -> bool:
        return self.mode == CREATIVE

    @property
    def trims(self) -> bool:
        return self.cut_first > 0 or self.cut_last > 0

    @property
    def needs_asr(self) -> bool:
        """Word timing is needed only for pause/retake decisions and captions. A pure trim never transcribes."""
        return self.runs_full_pipeline or self.is_creative or self.cut_pauses or self.remove_retakes or self.captions

    def active(self) -> list[str]:
        """Human-readable capabilities this scope will use (what the run announces)."""
        if self.is_creative:
            return ["clean cut", "direct Remotion workspace"]
        if self.runs_full_pipeline:
            return ["full editing pipeline (legacy)"]
        out: list[str] = []
        if self.needs_asr:
            out.append("local speech timing")
        if self.remove_retakes:
            out.append("retake removal")
        if self.cut_pauses:
            out.append("pause cutting")
        if self.trims:
            out.append("trim")
        if self.captions:
            out.append("captions")
        out.append("export")
        return out

    def skipped(self) -> list[str]:
        if self.runs_full_pipeline or self.is_creative:
            return []
        extra = [] if self.captions else ["captions"]
        return extra + list(_NEVER_IN_SCOPED_RUNS)


__all__ = [
    "CONTENT", "CREATIVE", "DEFAULT_MODE", "LEGACY", "MODES", "OPERATIONS", "OP_CAPTIONS", "OP_CUT_PAUSES",
    "OP_RETAKES", "SURGICAL", "EditScope",
]
