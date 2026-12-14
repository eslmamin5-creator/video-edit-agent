"""Tests for the Production Brief Compiler (Commit A2):
beat-level contract validation, absence of Style Enums (D01/D02), timing checks
against meta.json, NON-NEGOTIABLE Arabic dialect preservation, reference linkage,
drafting from brief.md + moments/transcript, workspace/lint wiring, and
`videoedit studio compile-brief` / `check-brief` CLI commands."""
from __future__ import annotations

import ast
import copy
import enum
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tests.conftest import make_transcript, requires_ffmpeg
from video_edit_agent.cli import main as cli
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import production_brief as pb
from video_edit_agent.creative_motion import reference_analysis as ra
from video_edit_agent.creative_motion import tools, workspace

runner = CliRunner()

EGYPTIAN_LINE = "عايز أقولك حاجة مهمة النهارده"
EGYPTIAN_LINE_2 = "الفكرة دي مش معقدة خالص دلوقتي"


def _sample_meta(*, fps: float = 30.0, duration_s: float = 6.0) -> dict:
    return {
        "fps": fps,
        "width": 1080,
        "height": 1920,
        "durationInFrames": round(duration_s * fps),
        "duration_s": duration_s,
    }


def _sample_transcript() -> dict:
    return {
        "timeline": "clean",
        "language": "ar",
        "provider": "faster-whisper",
        "model": "small",
        "duration": 6.0,
        "segments": [
            {
                "id": "s0",
                "start": 0.0,
                "end": 3.0,
                "text": EGYPTIAN_LINE,
                "words": [
                    {"word": "عايز", "start": 0.0, "end": 0.5, "confidence": 0.95},
                    {"word": "أقولك", "start": 0.5, "end": 1.1, "confidence": 0.94},
                    {"word": "حاجة", "start": 1.1, "end": 1.7, "confidence": 0.96},
                    {"word": "مهمة", "start": 1.7, "end": 2.3, "confidence": 0.95},
                    {"word": "النهارده", "start": 2.3, "end": 3.0, "confidence": 0.97},
                ],
            },
            {
                "id": "s1",
                "start": 3.0,
                "end": 5.8,
                "text": EGYPTIAN_LINE_2,
                "words": [
                    {"word": "الفكرة", "start": 3.0, "end": 3.6, "confidence": 0.95},
                    {"word": "دي", "start": 3.6, "end": 4.0, "confidence": 0.94},
                    {"word": "مش", "start": 4.0, "end": 4.4, "confidence": 0.96},
                    {"word": "معقدة", "start": 4.4, "end": 5.0, "confidence": 0.95},
                    {"word": "خالص", "start": 5.0, "end": 5.4, "confidence": 0.96},
                    {"word": "دلوقتي", "start": 5.4, "end": 5.8, "confidence": 0.97},
                ],
            },
        ],
    }


def _sample_reference_analysis(ref_ids: list[str] | None = None) -> dict:
    ids = ref_ids or ["ref-01"]
    return {
        "version": ra.SCHEMA_VERSION,
        "created_at": "2026-12-07T20:00:00+00:00",
        "references": [
            {
                "ref_id": rid,
                "name": f"{rid}.mp4",
                "kind": "video",
                "reference_sha256": "a" * 64,
                "provider": ra.PROVIDER_LOCAL_FRAMES,
                "model": None,
                "fallback_reason": "local_default",
                "limitations": [],
                "extracted_frames": [{"path": f"refs/analysis_frames/{rid}/frame-01.jpg", "time_s": 0.5}],
                "contact_sheet": f"refs/analysis_frames/{rid}/sheet.jpg",
                "created_at": "2026-12-07T20:00:00+00:00",
                "status": ra.STATUS_PENDING,
                "analysis": ra.empty_analysis_fields(),
            }
            for rid in ids
        ],
    }


def _wrap_doc(beats: list[dict], *, status: str = pb.STATUS_COMPLETE) -> dict:
    return {
        "version": pb.SCHEMA_VERSION,
        "status": status,
        "created_at": "2026-12-07T20:00:00+00:00",
        "beats": beats,
    }


def _complete_beat(
    beat_id: str = "beat-01",
    *,
    start_s: float = 0.0,
    end_s: float = 2.5,
    fps: float = 30.0,
    duration_in_frames: int = 180,
    transcript_sync: str = EGYPTIAN_LINE,
    medium: str = "Tactile editorial paper cutout anchored behind the live speaker",
    on_screen_text: list[str] | None = None,
    reference_links: list[str] | None = None,
) -> dict:
    start_frame, end_frame = pb.seconds_to_frame_bounds(start_s, end_s, fps, duration_in_frames)
    beat = {
        "beat_id": beat_id,
        "timing": {
            "start_s": start_s,
            "end_s": end_s,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "transcript_sync": transcript_sync,
        },
        "meaning": "Speaker hooks attention before revealing the key takeaway.",
        "visual_purpose": "Anchor curiosity with spatial depth while keeping the speaker primary.",
        "medium": medium,
        "composition": "Center-weighted portrait framing; headline rests across upper-mid safe zone.",
        "speaker_treatment": "Original studio room stays intact; speaker matte overlaps foreground text.",
        "assets": [
            {
                "name": "speaker-matte-01",
                "required": True,
                "usage": "Foreground speaker occlusion layer covering 0.0s..2.5s.",
                "candidate_source": "local_matte_cutout",
            },
            {
                "name": "editorial-paper-grain",
                "required": False,
                "usage": "Subtle matte paper card texture behind headline.",
                "candidate_source": "remotion_vector",
            },
        ],
        "layering_depth_opacity": "BG clean video (100%) -> matte paper card (92% opacity, soft shadow) -> Arabic title -> speaker matte foreground.",
        "color_treatment": "Warm off-white card with deep charcoal ink harmonized to studio skin tones.",
        "motion_choreography": {
            "entrance": "Card rises 24px with ease-out cubic over 10 frames on beat onset.",
            "build": "Keyword scales 0.96 -> 1.00 synced to 'حاجة مهمة' with 3-frame stagger.",
            "hold": "Calm micro-drift (2px) during full phrase so Arabic remains effortless to read.",
            "exit": "Fast opacity + 12px upward settle over 8 frames cleanly before next beat.",
        },
        "sound_cues": "Voice clarity first; subtle soft paper whoosh at -18 dB on entrance only.",
        "transitions": "Clean hard cut into beat-02 on phrase boundary.",
        "remotion_constraints": "RTL Arabic via logical order without pre-shaping; all assets loaded via staticFile(); fps-derived frames.",
        "rejected_shortcuts": [
            "No generic floating pill/chip badges around keywords",
            "No flat ungrounded cutout stickers without shadow/occlusion",
        ],
        "scene_acceptance_criteria": [
            "Speaker shoulder cleanly occludes headline without halo artifacts",
            "Entrance, build, hold, and exit are distinct and readable at 0.5x preview",
        ],
        "on_screen_text": [EGYPTIAN_LINE] if on_screen_text is None else on_screen_text,
        "reference_links": ["ref-01"] if reference_links is None else reference_links,
    }
    return beat


def _stage_lightweight_creative_workspace(
    tmp_path: Path,
    *,
    with_brief: bool = True,
    with_moments: bool = False,
    with_refs: bool = True,
    transcript: dict | None = None,
) -> SimpleNamespace:
    """Minimal valid creative workspace on disk (no ffmpeg needed)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    video = tmp_path / "source.mp4"
    video.write_bytes(b"fake-source-video")
    edit_dir = tmp_path / "edit"
    cdir = workspace.creative_dir(edit_dir)
    ws = workspace.workspace_dir(edit_dir)
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "public").mkdir(parents=True, exist_ok=True)

    (ws / "package.json").write_text('{"name": "test-ws"}', encoding="utf-8")
    (ws / "src" / "index.ts").write_text("export {};\n", encoding="utf-8")
    (ws / "src" / "Root.tsx").write_text("export const Root = () => null;\n", encoding="utf-8")
    (ws / "public" / "clean.mp4").write_bytes(b"fake-clean-video")

    meta = _sample_meta()
    (ws / "public" / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    tdoc = transcript if transcript is not None else _sample_transcript()
    (ws / "public" / "transcript.json").write_text(
        json.dumps(tdoc, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    if with_brief:
        (cdir / "brief.md").write_text(
            "# Creative Treatment\n\n"
            "## Reference Audit\n"
            "- USE: Calm pacing and one visual idea per beat.\n"
            "- ADAPT: Paper materiality adapted to brand tone.\n"
            "- DO NOT USE: Reference logos or watermarks.\n",
            encoding="utf-8",
        )
    (cdir / "request.txt").write_text("اعمل مونتاج احترافي بنفس روح الريفرنس", encoding="utf-8")

    if with_moments:
        moments_mod.save(
            cdir,
            {
                "version": 1,
                "moments": [
                    {
                        "id": "m-hook",
                        "start": 0.0,
                        "end": 2.8,
                        "concept": "Editorial opener behind speaker",
                        "why": "Highlight the opening hook",
                        "status": "draft",
                    },
                    {
                        "id": "m-clarify",
                        "start": 3.0,
                        "end": 5.5,
                        "concept": "Visual contrast diagram",
                        "why": "Clarify the core claim",
                        "status": "draft",
                    },
                ],
            },
        )

    if with_refs:
        ra.save_reference_analysis(cdir, _sample_reference_analysis(["ref-01"]))

    manifest = {
        "creative_motion": {"creative_motion_version": "1", "guidance_digest": "abc"},
        "updated_at": "2026-12-07T20:00:00+00:00",
        "clean": {
            "file": "workspace/public/clean.mp4",
            "sha": workspace.file_sha(ws / "public" / "clean.mp4"),
            "duration_s": meta["duration_s"],
            "fps": meta["fps"],
            "width": meta["width"],
            "height": meta["height"],
            "scoped_version": 1,
            "derived_from": "source.mp4",
        },
        "transcript": {"present": True},
        "references": [],
        "reference_analysis": {
            "json": ra.ANALYSIS_FILENAME,
            "markdown": ra.SUMMARY_FILENAME,
            "present": with_refs,
        },
        "production_brief": {
            "markdown": pb.PRODUCTION_BRIEF_MD,
            "json": pb.PRODUCTION_BRIEF_JSON,
            "present": False,
        },
        "documents": [],
        "brand": {"present": False},
        "request_sha": "1234",
    }
    workspace.manifest_path(edit_dir).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return SimpleNamespace(
        video=video,
        edit_dir=edit_dir,
        cdir=cdir,
        ws=ws,
        meta=meta,
        transcript=tdoc,
        manifest=manifest,
    )


# ---- 1. Full 14-item beat compilation & Markdown + JSON generation --------------------------------------------


def test_compile_full_14_item_beats_generates_clean_md_and_json_without_private_paths(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_refs=True)
    beats = [
        _complete_beat("beat-01", start_s=0.0, end_s=2.8, transcript_sync=EGYPTIAN_LINE),
        _complete_beat(
            "beat-02",
            start_s=3.0,
            end_s=5.6,
            transcript_sync=EGYPTIAN_LINE_2,
            medium="Hand-drawn blueprint callout layered over dimmed clean footage",
            on_screen_text=[EGYPTIAN_LINE_2],
            reference_links=["ref-01"],
        ),
    ]

    doc = pb.compile_production_brief(
        env.cdir,
        beats=beats,
        title="Launch Reel Production Brief",
        creative_direction_summary="Editorial tactile motion anchored on live speaker.",
        status=pb.STATUS_COMPLETE,
    )
    assert doc["version"] == pb.SCHEMA_VERSION
    assert doc["status"] == pb.STATUS_COMPLETE
    assert len(doc["beats"]) == 2
    assert set(pb.REQUIRED_BEAT_FIELDS) <= set(doc["beats"][0].keys())

    md_path = pb.production_brief_md_path(env.cdir)
    json_path = pb.production_brief_json_path(env.cdir)
    assert md_path.is_file() and json_path.is_file()

    issues = pb.validate_production_brief(
        doc,
        meta=env.meta,
        transcript=env.transcript,
        reference_analysis=ra.load_reference_analysis(env.cdir),
        require_complete=True,
    )
    assert issues == []

    # Rendered Markdown includes beat ids, motion lifecycle, and spoken dialect verbatim
    raw_md = md_path.read_text(encoding="utf-8")
    raw_json = json_path.read_text(encoding="utf-8")
    assert "beat-01" in raw_md and "beat-02" in raw_md
    assert EGYPTIAN_LINE in raw_md
    assert EGYPTIAN_LINE_2 in raw_md

    # NO private absolute paths persisted in either Markdown or JSON
    for marker in (str(tmp_path), str(env.cdir), str(Path.home())):
        norm = marker.replace("\\", "/")
        assert marker not in raw_md and norm not in raw_md.replace("\\", "/")
        assert marker not in raw_json and norm not in raw_json.replace("\\", "/")


# ---- 2. Rejecting incomplete beats ----------------------------------------------------------------------------


def test_validation_rejects_missing_required_beat_field():
    doc = _wrap_doc([_complete_beat()])
    del doc["beats"][0]["composition"]
    issues = pb.validate_production_brief(doc, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and "composition" in i.message for i in issues)


def test_validation_rejects_empty_field_when_complete():
    doc = _wrap_doc([_complete_beat()])
    doc["beats"][0]["visual_purpose"] = "   "
    issues = pb.validate_production_brief(doc, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and "visual_purpose" in i.message for i in issues)


@pytest.mark.parametrize("phase", ["entrance", "build", "hold", "exit"])
def test_validation_rejects_missing_or_empty_motion_lifecycle_phase(phase):
    doc_missing = _wrap_doc([_complete_beat()])
    del doc_missing["beats"][0]["motion_choreography"][phase]
    issues_missing = pb.validate_production_brief(doc_missing, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and phase in i.message for i in issues_missing)

    doc_empty = _wrap_doc([_complete_beat()])
    doc_empty["beats"][0]["motion_choreography"][phase] = ""
    issues_empty = pb.validate_production_brief(doc_empty, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and phase in i.message for i in issues_empty)


def test_validation_rejects_invalid_assets_entry():
    doc_bad_type = _wrap_doc([_complete_beat()])
    doc_bad_type["beats"][0]["assets"] = "not-a-list"
    issues1 = pb.validate_production_brief(doc_bad_type, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and i.code == "invalid-assets" for i in issues1)

    doc_bad_item = _wrap_doc([_complete_beat()])
    doc_bad_item["beats"][0]["assets"] = [{"bad": "entry"}]
    issues2 = pb.validate_production_brief(doc_bad_item, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and i.code == "invalid-asset-entry" for i in issues2)


@pytest.mark.parametrize("field", ["rejected_shortcuts", "scene_acceptance_criteria"])
def test_validation_rejects_empty_shortcuts_or_acceptance_criteria(field):
    doc = _wrap_doc([_complete_beat()])
    doc["beats"][0][field] = []
    issues = pb.validate_production_brief(doc, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and field in i.message for i in issues)


def test_validation_rejects_duplicate_beat_id():
    b1 = _complete_beat("beat-dup", start_s=0.0, end_s=2.0)
    b2 = _complete_beat("beat-dup", start_s=2.5, end_s=4.5, transcript_sync=EGYPTIAN_LINE_2, on_screen_text=[EGYPTIAN_LINE_2])
    doc = _wrap_doc([b1, b2])
    issues = pb.validate_production_brief(doc, meta=_sample_meta(), require_complete=True)
    assert any(i.level == "error" and i.code == "duplicate-beat-id" and "beat-dup" in i.message for i in issues)


# ---- 3. Absence of Style Enums (D01 / D02) --------------------------------------------------------------------


def test_production_brief_defines_zero_enum_subclasses_ast_and_runtime():
    src_path = Path(inspect.getsourcefile(pb))
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    enum_bases = {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"}

    ast_enum_classes: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                base_name = base.id if isinstance(base, ast.Name) else (
                    base.attr if isinstance(base, ast.Attribute) else ""
                )
                if base_name in enum_bases:
                    ast_enum_classes.append(node.name)

    assert ast_enum_classes == [], f"D01/D02 violation: found Enum subclasses in production_brief.py: {ast_enum_classes}"

    runtime_enums = [
        name
        for name, obj in vars(pb).items()
        if isinstance(obj, type) and issubclass(obj, enum.Enum)
    ]
    assert runtime_enums == [], f"D01/D02 violation: found runtime Enum types in production_brief: {runtime_enums}"


@pytest.mark.parametrize(
    "free_text_medium",
    [
        "كولاج ورقي معاصر مع إضاءة دافئة وطباعة عربية حرة خلف المتحدث",
        "Mixed-media Risograph zine textures with kinetic architectural drafting lines",
        "Quiet documentary stillness — bare studio frame with one whispered ink underline",
        "3D-inspired parallax diorama constructed from staged user photos and soft ambient occlusion",
    ],
)
def test_arbitrary_free_text_medium_strings_are_accepted_freely(free_text_medium):
    beat = _complete_beat(medium=free_text_medium)
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(
        doc,
        meta=_sample_meta(),
        transcript=_sample_transcript(),
        reference_analysis=_sample_reference_analysis(),
        require_complete=True,
    )
    assert issues == []


# ---- 4. meta.json timing checks -------------------------------------------------------------------------------


def test_seconds_to_frame_bounds_helper():
    assert pb.seconds_to_frame_bounds(0.0, 1.0, 30.0, 180) == (0, 29)
    assert pb.seconds_to_frame_bounds(1.0, 2.0, 30.0, 180) == (30, 59)


def test_timing_rejects_end_s_beyond_duration_s():
    meta = _sample_meta(fps=30.0, duration_s=6.0)
    beat = _complete_beat(start_s=4.0, end_s=5.5)
    beat["timing"]["end_s"] = 7.5
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(doc, meta=meta, require_complete=True)
    assert any(i.level == "error" and i.code == "beat-timing-out-of-bounds" for i in issues)


def test_timing_rejects_end_frame_at_or_beyond_duration_in_frames():
    meta = _sample_meta(fps=30.0, duration_s=6.0)
    beat = _complete_beat(start_s=4.0, end_s=6.0)
    beat["timing"]["end_frame"] = meta["durationInFrames"]  # >= durationInFrames (0-indexed)
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(doc, meta=meta, require_complete=True)
    assert any(i.level == "error" and i.code == "beat-frame-out-of-bounds" for i in issues)


def test_timing_rejects_frame_second_mismatch():
    meta = _sample_meta(fps=30.0, duration_s=6.0)
    beat = _complete_beat(start_s=0.0, end_s=2.0)
    beat["timing"]["end_frame"] = 10  # expected ~59 at 30fps
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(doc, meta=meta, require_complete=True)
    assert any(i.level == "error" and i.code == "beat-frame-mismatch" for i in issues)


@pytest.mark.parametrize(("start_s", "end_s"), [(2.0, 2.0), (3.0, 1.0)])
def test_timing_rejects_start_s_greater_or_equal_end_s(start_s, end_s):
    meta = _sample_meta(fps=30.0, duration_s=6.0)
    beat = _complete_beat(start_s=0.0, end_s=2.0)
    beat["timing"]["start_s"] = start_s
    beat["timing"]["end_s"] = end_s
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(doc, meta=meta, require_complete=True)
    assert any(i.level == "error" and i.code == "invalid-timing" for i in issues)


# ---- 5. Dialect preservation (NON-NEGOTIABLE) -----------------------------------------------------------------


def test_egyptian_dialect_kept_verbatim_passes_validation():
    beat = _complete_beat(
        start_s=0.0,
        end_s=2.8,
        transcript_sync=EGYPTIAN_LINE,
        on_screen_text=[EGYPTIAN_LINE],
    )
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(
        doc,
        meta=_sample_meta(),
        transcript=_sample_transcript(),
        reference_analysis=_sample_reference_analysis(),
        require_complete=True,
    )
    assert issues == []


@pytest.mark.parametrize(
    "bad_rewrite",
    [
        "أريد أقولك حاجة مهمة الآن",  # Egyptian "عايز" formalized to MSA "أريد"
        "أبي أقولك حاجة مهمة الحين",  # Egyptian "عايز" shifted to Gulf "أبي"
    ],
)
def test_dialect_substitution_in_on_screen_text_fails_validation(bad_rewrite):
    beat = _complete_beat(
        start_s=0.0,
        end_s=2.8,
        transcript_sync=EGYPTIAN_LINE,
        on_screen_text=[bad_rewrite],
    )
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(
        doc,
        meta=_sample_meta(),
        transcript=_sample_transcript(),
        reference_analysis=_sample_reference_analysis(),
        require_complete=True,
    )
    assert any(i.level == "error" and i.code == "dialect-substitution" for i in issues), issues


@pytest.mark.parametrize(
    "bad_sync",
    [
        "أريد أن أقول لك حاجة مهمة الآن",
        "أبي أقولك حاجة مهمة الحين",
    ],
)
def test_dialect_substitution_in_transcript_sync_fails_validation(bad_sync):
    beat = _complete_beat(
        start_s=0.0,
        end_s=2.8,
        transcript_sync=bad_sync,
        on_screen_text=[EGYPTIAN_LINE],
    )
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(
        doc,
        meta=_sample_meta(),
        transcript=_sample_transcript(),
        reference_analysis=_sample_reference_analysis(),
        require_complete=True,
    )
    assert any(i.level == "error" and i.code == "dialect-substitution" for i in issues), issues


# ---- 6. Reference linkage check -------------------------------------------------------------------------------


def test_unknown_reference_link_produces_error():
    beat = _complete_beat(reference_links=["ref-99"])
    doc = _wrap_doc([beat])
    issues = pb.validate_production_brief(
        doc,
        meta=_sample_meta(),
        transcript=_sample_transcript(),
        reference_analysis=_sample_reference_analysis(["ref-01"]),
        require_complete=True,
    )
    assert any(i.level == "error" and i.code == "unknown-reference-id" and "ref-99" in i.message for i in issues), issues


# ---- 7. Drafting from brief.md + moments.json / transcript.json -----------------------------------------------


def test_compile_missing_brief_raises_file_not_found(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=False)
    with pytest.raises(FileNotFoundError):
        pb.compile_production_brief(env.cdir)


def test_compile_draft_from_moments_and_transcript_preserves_spoken_arabic_verbatim(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=True)
    doc = pb.compile_production_brief(env.cdir)
    assert doc["status"] == pb.STATUS_DRAFT
    assert len(doc["beats"]) == 2
    sync_texts = [b["timing"]["transcript_sync"] for b in doc["beats"]]
    combined = " ".join(sync_texts)
    assert "عايز" in combined
    assert "أريد" not in combined and "أبي" not in combined

    # Draft validates cleanly when require_complete=False, and fails when require_complete=True
    assert pb.validate_production_brief(
        doc,
        meta=env.meta,
        transcript=env.transcript,
        reference_analysis=ra.load_reference_analysis(env.cdir),
        require_complete=False,
    ) == []
    strict_issues = pb.validate_production_brief(
        doc,
        meta=env.meta,
        transcript=env.transcript,
        reference_analysis=ra.load_reference_analysis(env.cdir),
        require_complete=True,
    )
    assert any(i.level == "error" for i in strict_issues)


def test_compile_draft_from_transcript_when_no_moments(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=False)
    doc = pb.compile_production_brief(env.cdir)
    assert doc["status"] == pb.STATUS_DRAFT
    assert len(doc["beats"]) >= 1
    assert any("عايز" in b["timing"]["transcript_sync"] for b in doc["beats"])


# ---- 8. tools.lint() integration ------------------------------------------------------------------------------


def test_lint_production_brief_missing_draft_errors_empty_and_complete(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=True, with_refs=True)

    # (a) Missing production_brief.md -> warning
    findings_missing = tools.lint(env.cdir)
    missing = [f for f in findings_missing if f.code == "missing-production-brief"]
    assert missing and missing[0].level == "warning"
    assert "compile-brief" in missing[0].message
    assert not any("score" in f.code or "similar" in f.code for f in findings_missing)

    # (b) Draft brief -> warning production-brief-incomplete, no production-brief errors
    pb.compile_production_brief(env.cdir)
    findings_draft = tools.lint(env.cdir)
    codes_draft = {f.code for f in findings_draft}
    assert "missing-production-brief" not in codes_draft
    inc = [f for f in findings_draft if f.code == "production-brief-incomplete"]
    assert inc and inc[0].level == "warning"
    assert not any(f.level == "error" and "production-brief" in f.code for f in findings_draft)

    # (c) Complete & valid brief -> zero production-brief findings
    pb.compile_production_brief(
        env.cdir,
        beats=[_complete_beat("beat-01", start_s=0.0, end_s=2.8)],
        status=pb.STATUS_COMPLETE,
        overwrite=True,
    )
    findings_ok = tools.lint(env.cdir)
    assert not [f for f in findings_ok if "production-brief" in f.code]
    assert not any("score" in f.code or "similar" in f.code for f in findings_ok)

    # (d) Invalid timing & dialect substitution -> errors
    bad_beat = _complete_beat("beat-bad", start_s=0.0, end_s=2.8, on_screen_text=["أريد أقولك حاجة مهمة الآن"])
    bad_beat["timing"]["end_s"] = 99.0
    bad_doc = copy.deepcopy(pb.load_production_brief(env.cdir))
    bad_doc["beats"] = [bad_beat]
    pb.save_production_brief(env.cdir, bad_doc)
    findings_bad = tools.lint(env.cdir)
    pb_errors = [f for f in findings_bad if f.level == "error" and f.code.startswith("production-brief-")]
    assert pb_errors
    assert any(f.code == "production-brief-dialect-substitution" for f in pb_errors)

    # (e) Empty production_brief.md without JSON -> error production-brief-empty
    pb.production_brief_json_path(env.cdir).unlink()
    pb.production_brief_md_path(env.cdir).write_text("   \n\t ", encoding="utf-8")
    findings_empty = tools.lint(env.cdir)
    assert any(f.level == "error" and f.code == "production-brief-empty" for f in findings_empty)


# ---- 9. CLI tests (`compile-brief` and `check-brief`) ---------------------------------------------------------


def test_cli_compile_brief_and_check_brief_workflows(tmp_path, monkeypatch):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=True, with_refs=True)
    monkeypatch.setattr(studio_cli, "_edit_dir", lambda v: env.edit_dir)

    # check-brief before compile fails (exit 1) and supports --json
    chk_missing = runner.invoke(cli.app, ["studio", "check-brief", str(env.video), "--json"])
    assert chk_missing.exit_code == 1, chk_missing.output
    missing_payload = json.loads(chk_missing.stdout)
    assert missing_payload["ok"] is False
    assert missing_payload["issues"]

    # Default compile-brief creates a draft
    res_draft = runner.invoke(cli.app, ["studio", "compile-brief", str(env.video)])
    assert res_draft.exit_code == 0, res_draft.output
    assert "draft" in res_draft.output.lower()
    assert pb.production_brief_md_path(env.cdir).is_file()
    assert pb.production_brief_json_path(env.cdir).is_file()

    # check-brief defaults to --require-complete (fails on draft), --allow-draft succeeds
    chk_strict = runner.invoke(cli.app, ["studio", "check-brief", str(env.video), "--json"])
    assert chk_strict.exit_code == 1, chk_strict.output
    strict_payload = json.loads(chk_strict.stdout)
    assert strict_payload["ok"] is False
    assert strict_payload["issues"]

    chk_draft = runner.invoke(cli.app, ["studio", "check-brief", str(env.video), "--allow-draft", "--json"])
    assert chk_draft.exit_code == 0, chk_draft.output
    draft_payload = json.loads(chk_draft.stdout)
    assert draft_payload["ok"] is True

    # compile-brief with --beats-file + --overwrite + --json produces complete brief
    beats_file = tmp_path / "beats.json"
    beats_file.write_text(
        json.dumps(
            {
                "title": "CLI Compiled Brief",
                "creative_direction_summary": "Tactile speaker-first direction.",
                "status": pb.STATUS_COMPLETE,
                "beats": [_complete_beat("beat-01", start_s=0.0, end_s=2.8)],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    res_complete = runner.invoke(
        cli.app,
        [
            "studio",
            "compile-brief",
            str(env.video),
            "--beats-file",
            str(beats_file),
            "--overwrite",
            "--json",
        ],
    )
    assert res_complete.exit_code == 0, res_complete.output
    compiled_payload = json.loads(res_complete.stdout)
    assert compiled_payload["ok"] is True
    assert compiled_payload["status"] == pb.STATUS_COMPLETE
    assert compiled_payload["beat_count"] == 1

    # check-brief --require-complete now passes
    chk_ok = runner.invoke(cli.app, ["studio", "check-brief", str(env.video), "--require-complete", "--json"])
    assert chk_ok.exit_code == 0, chk_ok.output
    ok_payload = json.loads(chk_ok.stdout)
    assert ok_payload["ok"] is True
    assert ok_payload["issues"] == []


def test_cli_compile_brief_handles_missing_brief_cleanly(tmp_path, monkeypatch):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=False)
    monkeypatch.setattr(studio_cli, "_edit_dir", lambda v: env.edit_dir)

    res = runner.invoke(cli.app, ["studio", "compile-brief", str(env.video), "--json"])
    assert res.exit_code == 1
    payload = json.loads(res.stdout)
    assert payload["ok"] is False
    assert payload["error"]


# ---- 10. workspace.py manifest & INSTRUCTIONS.md checks -------------------------------------------------------


def test_workspace_instructions_document_production_brief_step_and_tools(tmp_path):
    manifest = {
        "clean": {"duration_s": 6.0, "width": 1080, "height": 1920, "fps": 30.0},
        "references": [],
        "brand": {"present": False},
        "production_brief": {
            "markdown": pb.PRODUCTION_BRIEF_MD,
            "json": pb.PRODUCTION_BRIEF_JSON,
            "present": False,
        },
        "creative_motion": {"creative_motion_version": "1"},
    }
    instr = workspace._instructions(manifest, "اعمل مونتاج", tmp_path)
    assert "../production_brief.md" in instr
    assert "../production_brief.json" in instr
    assert "compile-brief" in instr
    assert "check-brief" in instr
    p_brief = instr.index("../brief.md")
    p_prod = instr.index("../production_brief.md")
    p_how = instr.index("`guidance/`")
    assert p_brief < p_prod < p_how


@requires_ffmpeg
def test_build_workspace_records_path_free_production_brief_manifest(tmp_path, sample_video):
    root = tmp_path / "proj"
    root.mkdir(parents=True)
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    edl = EDL(
        version=1,
        fps=30.0,
        width=320,
        height=568,
        clips=[EDLClip(source_file=str(sample_video), source_in=0.0, source_out=2.0, timeline_in=0.0, timeline_out=2.0)],
    )
    manifest = workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=sample_video,
        edl=edl,
        transcript=make_transcript([(EGYPTIAN_LINE, 0.0, 1.5)]),
        request="اعمل مونتاج",
        scoped_version=1,
    )
    assert manifest["production_brief"] == {
        "markdown": "production_brief.md",
        "json": "production_brief.json",
        "present": False,
    }
    raw_manifest = json.dumps(manifest)
    for marker in (str(root), str(edit_dir), str(tmp_path), str(Path.home())):
        assert marker not in raw_manifest and marker.replace("\\", "/") not in raw_manifest.replace("\\", "/")

    # After creating production_brief.md and refreshing workspace, present flips to True
    cdir = workspace.creative_dir(edit_dir)
    (cdir / "production_brief.md").write_text("# Production Brief\n", encoding="utf-8")
    refreshed = workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=sample_video,
        edl=edl,
        transcript=make_transcript([(EGYPTIAN_LINE, 0.0, 1.5)]),
        request="اعمل مونتاج",
        scoped_version=1,
    )
    assert refreshed["production_brief"] == {
        "markdown": "production_brief.md",
        "json": "production_brief.json",
        "present": True,
    }


# ---- 11. D04/D05 top-level APIs, scenes table, behind_subject kashida, timed sound_cues & lint ---------------


def test_creative_motion_exports_explicit_d04_and_d05_savers_and_renders_full_brief_tables(tmp_path):
    from video_edit_agent import creative_motion as cm

    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=True, with_refs=True)

    # D04: explicit top-level saver writes edit/creative/reference_analysis.json
    ref_doc = {
        "version": ra.SCHEMA_VERSION,
        "created_at": "2026-12-09T12:00:00+00:00",
        "references": [
            {
                "ref_id": "ref-01",
                "name": "ref_video.mp4",
                "kind": "video",
                "provider": ra.PROVIDER_LOCAL_FRAMES,
                "model": None,
                "fallback_reason": "local_only",
                "reference_sha256": "a" * 64,
                "limitations": [],
                "extracted_frames": [{"path": "refs/frames/ref-01/frame-01.jpg", "time_s": 0.5}],
                "contact_sheet": "refs/frames/ref-01/sheet.jpg",
                "created_at": "2026-12-09T12:00:00+00:00",
                "status": ra.STATUS_PENDING,
                "analysis": ra.empty_analysis_fields(),
            }
        ],
    }
    json_path, md_ref_path = cm.save_reference_analysis(env.cdir, ref_doc)
    assert json_path == env.cdir / "reference_analysis.json" and json_path.is_file()
    assert md_ref_path == env.cdir / "reference_analysis.md" and md_ref_path.is_file()
    assert tools.load_reference_analysis(env.cdir)["references"][0]["ref_id"] == "ref-01"

    # D05: compile_production_brief renders Scenes Table, Behind-Subject Kashida + Y, and Sound Cues Timeline
    beat = _complete_beat("beat-01", start_s=0.0, end_s=2.8)
    beat["behind_subject"] = [
        {
            "text": "المحتوى",
            "start_s": 0.4,
            "end_s": 2.4,
            "matte": "matte/beat1.webm",
        }
    ]
    beat["sound_cues"] = [
        {
            "time_s": 0.4,
            "cue": "soft_whoosh.wav",
            "volume": 0.2,
            "purpose": "behind-subject entrance",
        },
        {
            "time_s": 1.6,
            "cue": "text_tick_soft.wav",
            "volume": 0.15,
            "purpose": "keyword emphasis",
        },
    ]

    doc = cm.compile_production_brief(
        env.cdir,
        beats=[beat],
        title="Full D05 Production Plan",
        creative_direction_summary="Editorial depth with kashida behind-subject display and timed SFX.",
        status=pb.STATUS_COMPLETE,
        overwrite=True,
    )

    # Behind-subject enriched with kashida and forehead Y, sound_cues enriched with ceil frame
    bs = doc["beats"][0]["behind_subject"][0]
    assert bs["text"] == "المحتوى"
    assert cm.apply_behind_subject_kashida("المحتوى") == bs["display_text"]
    assert "\u0640" in bs["display_text"]
    assert "و\u0640" not in bs["display_text"]
    assert 0.12 <= bs["y_ratio"] <= 0.28
    assert bs["y_px"] == round(bs["y_ratio"] * 1920)
    assert doc["beats"][0]["sound_cues"][0]["frame"] == 12

    # Validated cleanly with require_complete=True
    issues = cm.validate_production_brief(
        doc,
        meta=env.meta,
        transcript=env.transcript,
        reference_analysis=cm.load_reference_analysis(env.cdir),
        require_complete=True,
    )
    assert issues == [], issues

    md_path = env.cdir / "production_brief.md"
    assert md_path.is_file()
    md_text = md_path.read_text(encoding="utf-8")
    assert "## Scenes Table" in md_text
    assert "## Behind-Subject Cues (Kashida & Y Placement)" in md_text
    assert "## Sound Cues Timeline" in md_text
    assert bs["display_text"] in md_text
    assert bs["y_percent"] in md_text
    assert "soft_whoosh.wav" in md_text
    assert "`0.4s`" in md_text
    assert "`12`" in md_text

    # Out-of-bounds sound_cues timing is rejected by validator
    bad_doc = copy.deepcopy(doc)
    bad_doc["beats"][0]["sound_cues"][0]["time_s"] = 99.0
    bad_issues = cm.validate_production_brief(bad_doc, meta=env.meta, require_complete=True)
    assert any(i.code == "sound-cue-out-of-bounds" for i in bad_issues)


def test_lint_warns_missing_production_brief_when_creative_motion_scenes_exist(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=True, with_refs=False)
    moments_dir = env.ws / "src" / "moments"
    moments_dir.mkdir(parents=True, exist_ok=True)
    (moments_dir / "HookScene.tsx").write_text(
        'import {Sequence} from "remotion";\nexport const HookScene = () => <Sequence from={0}><div /></Sequence>;\n',
        encoding="utf-8",
    )

    findings = tools.lint(env.cdir)
    missing = [f for f in findings if f.code == "missing-production-brief"]
    assert missing and missing[0].level == "warning"
    assert "creative_motion scenes detected" in missing[0].message
    assert "production_brief.md" in missing[0].message

    # Once compiled via creative_motion.compile_production_brief, warning clears
    pb.compile_production_brief(
        env.cdir,
        beats=[_complete_beat("beat-01", start_s=0.0, end_s=2.8)],
        status=pb.STATUS_COMPLETE,
        overwrite=True,
    )
    assert not any(f.code == "missing-production-brief" for f in tools.lint(env.cdir))


def test_outro_tail_s_recommended_duration_frames_and_cta_caption_overlap(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=False, with_refs=False)
    # Write public/captions.json ending at 5.8s
    (env.ws / "public" / "captions.json").write_text(
        json.dumps([
            {"id": "c1", "start": 0.0, "end": 3.0, "text": EGYPTIAN_LINE},
            {"id": "c2", "start": 3.0, "end": 5.8, "text": EGYPTIAN_LINE_2},
        ], ensure_ascii=False),
        encoding="utf-8",
    )

    # 1. Default outro_tail_s is 0.0 for full backwards compatibility
    doc_default = pb.compile_production_brief(
        env.cdir,
        beats=[_complete_beat("beat-01", start_s=0.0, end_s=3.0, reference_links=[])],
        status=pb.STATUS_COMPLETE,
        overwrite=True,
    )
    assert doc_default["outro_tail_s"] == 0.0
    assert doc_default["recommended_duration_frames"] == 180
    assert doc_default["cta_safe_start_s"] == 5.8

    # 2. Explicit outro_tail_s=2.0 computes ceil((5.8 + 2.0) * 30) = 234 frames and allows CTA beat into tail
    cta_beat = _complete_beat(
        "beat-cta",
        start_s=5.8,
        end_s=7.6,
        fps=30.0,
        duration_in_frames=240,
        transcript_sync="",
        on_screen_text=[],
        reference_links=[],
    )
    cta_beat["meaning"] = "Outro CTA end-card inviting the viewer to follow."
    doc_tail = pb.compile_production_brief(
        env.cdir,
        beats=[
            _complete_beat("beat-01", start_s=0.0, end_s=3.0, reference_links=[]),
            cta_beat,
        ],
        outro_tail_s=2.0,
        status=pb.STATUS_COMPLETE,
        overwrite=True,
    )
    assert doc_tail["outro_tail_s"] == 2.0
    assert doc_tail["recommended_duration_frames"] == 234  # ceil((5.8 + 2.0) * 30)
    assert doc_tail["cta_safe_start_s"] == 5.8

    issues_ok = pb.validate_production_brief(
        doc_tail,
        meta=env.meta,
        transcript=env.transcript,
        captions=json.loads((env.ws / "public" / "captions.json").read_text(encoding="utf-8")),
        require_complete=True,
    )
    assert issues_ok == [], issues_ok

    # 3. CTA beat starting BEFORE last_caption_end_s (5.8s) triggers `cta-caption-overlap` warning
    overlapping_doc = copy.deepcopy(doc_tail)
    overlapping_doc["beats"][1]["timing"]["start_s"] = 4.5
    overlapping_doc["beats"][1]["timing"]["start_frame"] = 135
    overlap_issues = pb.validate_production_brief(
        overlapping_doc,
        meta=env.meta,
        transcript=env.transcript,
        captions=json.loads((env.ws / "public" / "captions.json").read_text(encoding="utf-8")),
        require_complete=True,
    )
    assert any(i.code == "cta-caption-overlap" for i in overlap_issues)

    # 4. tools.lint() respects outro_tail_s tolerance for both brief beats and moments.json
    moments_mod.save(
        env.cdir,
        {
            "version": 1,
            "moments": [
                {"id": "m-cta", "start": 5.8, "end": 7.6, "concept": "Outro CTA", "why": "End card"},
            ],
        },
    )
    lint_findings = tools.lint(env.cdir)
    assert not any(f.code in ("moment-timing", "production-brief-beat-timing-out-of-bounds") for f in lint_findings)


def test_multiword_latin_in_arabic_adds_nowrap_constraint_and_lints_missing_nowrap(tmp_path):
    env = _stage_lightweight_creative_workspace(tmp_path, with_brief=True, with_moments=False, with_refs=False)
    mixed_line = "بنستخدم Claude Code و Google Fonts في المشروع"
    (env.ws / "public" / "transcript.json").write_text(
        json.dumps(
            {
                "timeline": "clean",
                "language": "ar",
                "duration": 6.0,
                "segments": [{"id": "s0", "start": 0.0, "end": 3.0, "text": mixed_line, "words": []}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    beat = _complete_beat(
        "beat-01",
        start_s=0.0,
        end_s=3.0,
        transcript_sync=mixed_line,
        on_screen_text=[mixed_line],
        reference_links=[],
    )
    doc = pb.compile_production_brief(env.cdir, beats=[beat], status=pb.STATUS_COMPLETE, overwrite=True)
    constraints = doc["beats"][0]["remotion_constraints"]
    assert "white-space: nowrap" in constraints
    assert "Claude Code" in constraints

    # TSX with <span dir="ltr"> multi-word Latin WITHOUT nowrap -> lightweight warning
    (env.ws / "src" / "Main.tsx").write_text(
        'import React from "react";\n'
        'export const Main = () => <p dir="rtl">تجربة <span dir="ltr">Claude Code</span> الآن</p>;\n',
        encoding="utf-8",
    )
    warn_findings = [f for f in tools.lint(env.cdir) if f.code == "bidi-ltr-missing-nowrap"]
    assert warn_findings and warn_findings[0].level == "warning"

    # Adding whiteSpace: "nowrap" clears the warning
    (env.ws / "src" / "Main.tsx").write_text(
        'import React from "react";\n'
        'export const Main = () => <p dir="rtl">تجربة <bdi dir="ltr" style={{whiteSpace: "nowrap"}}>Claude Code</bdi> الآن</p>;\n',
        encoding="utf-8",
    )
    assert not any(f.code == "bidi-ltr-missing-nowrap" for f in tools.lint(env.cdir))
