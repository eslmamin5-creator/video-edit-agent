"""Tests for Commit A3: Asset Router, asset_manifest.json, human-gated Gemini routing (D09),
graceful degradation without GEMINI_API_KEY (D06), anti-silent-degradation, CLI commands, and
tools.lint() integration."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tests import human_gate as hg
from video_edit_agent.cli.main import app
from video_edit_agent.creative_motion import asset_router as ar
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import production_brief as pb
from video_edit_agent.creative_motion import review as rv
from video_edit_agent.creative_motion import tools
from video_edit_agent.providers import gemini_client

runner = CliRunner()
CLEAN_SHA = "cleansha_a3_0001"
FAKE_GEMINI_SECRET = "AIzaSyFakeSecret1234567890"


def _make_beat(
    beat_id: str,
    assets: list[dict],
    *,
    start_s: float = 0.0,
    end_s: float = 3.0,
    rejected_shortcuts: list[str] | None = None,
) -> dict:
    start_f, end_f = pb.seconds_to_frame_bounds(start_s, end_s, 30.0, 300)
    return {
        "beat_id": beat_id,
        "timing": {
            "start_s": start_s,
            "end_s": end_s,
            "start_frame": start_f,
            "end_frame": end_f,
            "transcript_sync": "عايز أقولك حاجة مهمة النهارده",
        },
        "meaning": "Introduce the key product insight clearly.",
        "visual_purpose": "Support the spoken point with grounded editorial visuals.",
        "medium": "Editorial documentary layering anchored to the live speaker",
        "composition": "Center-weighted 9:16 framing with safe caption zone.",
        "speaker_treatment": "Keep speaker intact on screen.",
        "assets": assets,
        "layering_depth_opacity": "BG clean video -> visual accent -> speaker foreground.",
        "color_treatment": "Warm neutral studio palette.",
        "motion_choreography": {
            "entrance": "Soft 10-frame settle.",
            "build": "Measured reveal synced to spoken emphasis.",
            "hold": "Steady readable hold.",
            "exit": "Clean dissolve out.",
            "easing_dynamics": "Critically damped ease-out.",
        },
        "sound_cues": "Speaker voice primary; no automatic SFX.",
        "transitions": "Clean cut on phrase boundary.",
        "remotion_constraints": "Use staticFile() for all public assets; 30fps deterministic.",
        "rejected_shortcuts": rejected_shortcuts
        if rejected_shortcuts is not None
        else ["Do not replace rich visuals with generic shapes or placeholder boxes."],
        "scene_acceptance_criteria": ["Asset matches brief visual usage without clipping."],
        "on_screen_text": [],
        "reference_links": [],
    }


def _stage_workspace(tmp_path: Path, beats: list[dict] | None = None) -> SimpleNamespace:
    edit_dir = tmp_path / "edit"
    cdir = edit_dir / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "public").mkdir(parents=True, exist_ok=True)
    (ws / "package.json").write_text('{"name": "test-ws"}\n', encoding="utf-8")
    (ws / "src" / "index.ts").write_text("export {};\n", encoding="utf-8")
    (ws / "src" / "Root.tsx").write_text(
        'import {staticFile} from "remotion";\n'
        'export const Root = () => <video src={staticFile("clean.mp4")} />;\n',
        encoding="utf-8",
    )
    (ws / "public" / "clean.mp4").write_bytes(b"fake-clean-mp4")
    (ws / "public" / "meta.json").write_text(
        json.dumps(
            {
                "fps": 30.0,
                "width": 1080,
                "height": 1920,
                "durationInFrames": 300,
                "duration_s": 10.0,
            }
        ),
        encoding="utf-8",
    )
    (ws / "public" / "transcript.json").write_text(
        json.dumps(
            {
                "segments": [
                    {"id": "s0", "start": 0.0, "end": 3.0, "text": "عايز أقولك حاجة مهمة النهارده"}
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (cdir / "manifest.json").write_text(
        json.dumps({"clean": {"sha": CLEAN_SHA, "duration_s": 10.0}, "references": [], "brand": {"present": False}}),
        encoding="utf-8",
    )
    (cdir / "brief.md").write_text("USE: clean pacing\nADAPT: cards\nDO NOT USE: generic shapes\n", encoding="utf-8")

    pb_doc = None
    if beats is not None:
        pb_doc = {
            "version": pb.SCHEMA_VERSION,
            "status": pb.STATUS_COMPLETE,
            "created_at": "2026-12-07T20:00:00+00:00",
            "beats": beats,
        }
        pb.save_production_brief(cdir, pb_doc)

    return SimpleNamespace(edit_dir=edit_dir, cdir=cdir, ws=ws, pb_doc=pb_doc)


def _entry_by_name(doc: dict, name: str) -> dict:
    for item in doc["assets"]:
        if item["name"] == name:
            return item
    raise KeyError(f"No asset entry named {name!r} in {[a.get('name') for a in doc['assets']]}")


# ---- 1. Strict 7-tier priority ladder -------------------------------------------------------------------------


def test_tier_order_matches_approved_seven_tier_ladder():
    assert tuple(ar.TIER_ORDER) == (
        ar.TIER_USER_ASSET,
        ar.TIER_BRAND_ASSET,
        ar.TIER_SOURCE_FRAME,
        ar.TIER_LOCAL_MATTE,
        ar.TIER_REMOTION_VECTOR,
        ar.TIER_GEMINI_GENERATED,
        ar.TIER_EXTERNAL_MANUAL,
    )
    assert tuple(ar.TIER_ORDER) == (
        "user_asset",
        "brand_asset",
        "source_frame_extracted",
        "local_matte_cutout",
        "remotion_vector",
        "gemini_generated",
        "external_manual",
    )


def test_tier1_user_asset_outranks_tier2_brand_asset(tmp_path):
    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "hero-mark",
                "required": True,
                "usage": "Primary mark shown in opening frame.",
                "candidate_source": "brand_asset",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    # Place matching file in BOTH user assets AND brand assets -> user_asset MUST win
    (env.ws / "public" / "assets").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "assets" / "hero-mark.png").write_bytes(b"user-png")
    (env.ws / "public" / "brand").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "brand" / "hero-mark.png").write_bytes(b"brand-png")

    doc = ar.route_assets(env.cdir, allow_gemini=False)
    entry = _entry_by_name(doc, "hero-mark")
    assert entry["selected_tier"] == ar.TIER_USER_ASSET
    assert entry["provider"] == "local_user"
    assert entry["status"] == ar.STATUS_SOURCED
    assert entry["public_path"] == "assets/hero-mark.png"
    assert (env.ws / "public" / entry["public_path"]).read_bytes() == b"user-png"


def test_tier1_extra_user_assets_dir_stages_into_public_assets(tmp_path):
    extra_dir = tmp_path / "client_uploads"
    extra_dir.mkdir()
    (extra_dir / "product-shot.png").write_bytes(b"client-product")

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "product-shot",
                "required": True,
                "usage": "Product hero visual.",
                "candidate_source": "user_asset",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    doc = ar.route_assets(env.cdir, user_assets_dir=extra_dir, allow_gemini=False)
    entry = _entry_by_name(doc, "product-shot")
    assert entry["selected_tier"] == ar.TIER_USER_ASSET
    assert entry["status"] == ar.STATUS_SOURCED
    assert entry["public_path"] and (env.ws / "public" / entry["public_path"]).is_file()
    # Never persist private absolute paths in asset_manifest.json
    raw = ar.asset_manifest_path(env.cdir).read_text(encoding="utf-8")
    assert str(extra_dir) not in raw


def test_all_seven_tiers_routing_and_priority(tmp_path, monkeypatch):
    # Prepare beats covering tiers 2..7 (tier 1 verified above, plus included here too)
    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "user-photo",
                "required": True,
                "usage": "User supplied photo.",
                "candidate_source": "user_asset",
            },
            {
                "name": "brand-logo",
                "required": True,
                "usage": "Brand watermark logo.",
                "candidate_source": "brand_asset",
            },
            {
                "name": "still-frame",
                "required": True,
                "usage": "Freeze frame from clean video at 1.2s.",
                "candidate_source": "source_frame_extracted",
                "source_frame_time_s": 1.2,
            },
            {
                "name": "speaker-cutout",
                "required": True,
                "usage": "Foreground speaker matte cutout.",
                "candidate_source": "local_matte_cutout",
            },
            {
                "name": "metric-diagram",
                "required": False,
                "usage": "Lightweight SVG progress diagram.",
                "candidate_source": "remotion_vector",
            },
            {
                "name": "editorial-illustration",
                "required": True,
                "usage": "Custom editorial collage illustration for beat climax.",
                "candidate_source": "gemini_generated",
            },
            {
                "name": "higgsfield-shot",
                "required": False,
                "usage": "Bespoke cinematic motion shot from Higgsfield.",
                "candidate_source": "external_manual",
            },
        ],
        start_s=0.0,
        end_s=3.0,
    )
    env = _stage_workspace(tmp_path, [beat])

    # Tier 1 file
    (env.ws / "public" / "assets").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "assets" / "user-photo.jpg").write_bytes(b"jpg-data")
    # Tier 2 file
    (env.ws / "public" / "brand").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "brand" / "brand-logo.png").write_bytes(b"brand-logo")

    # Tier 3 mock: extract_frames
    def fake_extract_frames(video_path, out_dir, *, times=None, count=1, height=None, prefix="frame"):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"{prefix}-01.jpg"
        out_file.write_bytes(b"extracted-frame-jpg")
        t = times[0] if times else 0.0
        return [(t, out_file)]

    monkeypatch.setattr(frames_mod, "extract_frames", fake_extract_frames)

    # Tier 4 mock: make_matte
    def fake_make_matte(workspace, clean_video, cache_dir, *, start, end, name, width=tools.MATTE_DEFAULT_WIDTH):
        out_file = Path(workspace) / "public" / "matte" / f"{name}.webm"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(b"alpha-webm")
        return tools.MatteResult(path=out_file, public_name=f"matte/{out_file.name}")

    monkeypatch.setattr(tools, "make_matte", fake_make_matte)

    # Tier 6: Gemini available + approved
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_SECRET)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)

    def fake_generate_image(prompt: str, output_path: Path, model: str = "gemini-2.5-flash-image") -> Path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"generated-png")
        return output_path

    monkeypatch.setattr(gemini_client, "generate_image", fake_generate_image)

    aid_gemini = ar.make_asset_id("beat-01", "editorial-illustration")
    rv.present_asset_generation(env.cdir, aid_gemini, prompt="Editorial collage illustration")
    rv.approve_asset_generation(env.cdir, aid_gemini, user_quote="موافق ولّد الصورة دي")

    doc = ar.route_assets(env.cdir, cache_dir=tmp_path / "cache", allow_gemini=True, materialize=True)

    e1 = _entry_by_name(doc, "user-photo")
    assert (e1["selected_tier"], e1["provider"], e1["status"]) == (ar.TIER_USER_ASSET, "local_user", ar.STATUS_SOURCED)

    e2 = _entry_by_name(doc, "brand-logo")
    assert (e2["selected_tier"], e2["provider"], e2["status"]) == (ar.TIER_BRAND_ASSET, "local_brand", ar.STATUS_SOURCED)

    e3 = _entry_by_name(doc, "still-frame")
    assert (e3["selected_tier"], e3["provider"], e3["status"]) == (
        ar.TIER_SOURCE_FRAME,
        "local_frames",
        ar.STATUS_SOURCED,
    )
    assert e3["public_path"] and (env.ws / "public" / e3["public_path"]).is_file()

    e4 = _entry_by_name(doc, "speaker-cutout")
    assert (e4["selected_tier"], e4["provider"], e4["status"]) == (
        ar.TIER_LOCAL_MATTE,
        "local_matte",
        ar.STATUS_SOURCED,
    )
    assert e4["public_path"] == "matte/speaker-cutout.webm" or (env.ws / "public" / e4["public_path"]).is_file()

    e5 = _entry_by_name(doc, "metric-diagram")
    assert e5["selected_tier"] == ar.TIER_REMOTION_VECTOR
    assert e5["status"] == ar.STATUS_SOURCED

    e6 = _entry_by_name(doc, "editorial-illustration")
    assert (e6["selected_tier"], e6["provider"], e6["status"]) == (
        ar.TIER_GEMINI_GENERATED,
        "gemini",
        ar.STATUS_GENERATED,
    )
    assert e6["public_path"] and (env.ws / "public" / e6["public_path"]).is_file()
    assert e6["approval_provenance"]["actor"] == "user"
    assert e6["approval_provenance"]["quote"] == "موافق ولّد الصورة دي"
    assert e6["visually_inspected"] is False

    e7 = _entry_by_name(doc, "higgsfield-shot")
    assert (e7["selected_tier"], e7["provider"], e7["status"]) == (
        ar.TIER_EXTERNAL_MANUAL,
        "external_manual",
        ar.STATUS_UNRESOLVED,
    )
    assert e7["fallback_reason"] == "manual_external_required"
    assert e7["fallback_plan"]


# ---- 2. Manifest schema, persistence, validation & path safety ------------------------------------------------


def test_asset_manifest_schema_completeness_validation_and_inspection(tmp_path):
    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "brand-seal",
                "required": True,
                "usage": "Corner seal graphic.",
                "candidate_source": "brand_asset",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    (env.ws / "public" / "brand").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "brand" / "brand-seal.png").write_bytes(b"seal")

    doc = ar.route_assets(env.cdir, allow_gemini=False)
    manifest_file = ar.asset_manifest_path(env.cdir)
    assert manifest_file.is_file()

    loaded = ar.load_asset_manifest(env.cdir)
    assert loaded == doc
    assert loaded is not None
    assert loaded["version"] == ar.SCHEMA_VERSION
    assert loaded["created_at"] and loaded["updated_at"]
    assert loaded["production_brief_sha256"]
    assert len(loaded["assets"]) == 1

    required_entry_keys = {
        "asset_id",
        "beat_id",
        "name",
        "required",
        "visual_usage",
        "crop_aspect_resolution",
        "candidate_source",
        "selected_tier",
        "provider",
        "license_note",
        "status",
        "public_path",
        "source_path",
        "fallback_plan",
        "fallback_reason",
        "approval_provenance",
        "visually_inspected",
        "silent_degradation_blocked",
    }
    entry = loaded["assets"][0]
    assert required_entry_keys.issubset(entry.keys())
    assert entry["visually_inspected"] is False

    # Valid manifest has zero errors
    issues = ar.validate_asset_manifest(loaded, workspace=env.ws, production_brief=env.pb_doc)
    assert not any(i.level == "error" for i in issues), issues

    # mark_visually_inspected persists
    updated = ar.mark_visually_inspected(env.cdir, entry["asset_id"], inspected=True)
    assert updated["visually_inspected"] is True
    reloaded = ar.load_asset_manifest(env.cdir)
    assert reloaded["assets"][0]["visually_inspected"] is True

    # Absolute path in source_path / public_path must fail validation
    bad_abs = json.loads(json.dumps(reloaded))
    bad_abs["assets"][0]["source_path"] = r"C:\Users\private\secret\brand-seal.png"
    abs_issues = ar.validate_asset_manifest(bad_abs, workspace=env.ws)
    assert any(i.level == "error" for i in abs_issues)

    # Forged generated entry without user approval provenance must fail validation
    bad_gen = json.loads(json.dumps(reloaded))
    bad_gen["assets"][0]["selected_tier"] = ar.TIER_GEMINI_GENERATED
    bad_gen["assets"][0]["provider"] = "gemini"
    bad_gen["assets"][0]["status"] = ar.STATUS_GENERATED
    bad_gen["assets"][0]["approval_provenance"] = None
    gen_issues = ar.validate_asset_manifest(bad_gen, workspace=env.ws)
    assert any(i.level == "error" for i in gen_issues)


# ---- 3. Anti-silent-degradation -------------------------------------------------------------------------------


def test_required_rich_visual_never_silently_degrades_to_remotion_vector(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(gemini_client, "is_available", lambda: False)

    beat = _make_beat(
        "beat-02",
        [
            {
                "name": "photoreal-cafe-scene",
                "required": True,
                "usage": "Photorealistic Cairo coffee shop table illustration behind headline.",
                "candidate_source": "remotion_vector",
            }
        ],
        rejected_shortcuts=["Never substitute rich photographic scenes with generic shapes."],
    )
    env = _stage_workspace(tmp_path, [beat])

    doc = ar.route_assets(env.cdir, allow_gemini=True)
    entry = _entry_by_name(doc, "photoreal-cafe-scene")
    assert entry["selected_tier"] != ar.TIER_REMOTION_VECTOR
    assert entry["silent_degradation_blocked"] is True
    assert entry["status"] in (ar.STATUS_UNRESOLVED, ar.STATUS_PENDING_APPROVAL)
    assert entry["fallback_plan"] and entry["fallback_plan"].strip()


# ---- 4. Human-gated Gemini (D09) ------------------------------------------------------------------------------


def test_gemini_refused_without_human_approval_makes_zero_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_SECRET)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)
    calls: list[dict] = []

    def spy_generate_image(*args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        raise AssertionError("generate_image must NOT be called without human approval")

    monkeypatch.setattr(gemini_client, "generate_image", spy_generate_image)

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "hero-artwork",
                "required": True,
                "usage": "Bespoke illustrated editorial card.",
                "candidate_source": "gemini_generated",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    doc = ar.route_assets(env.cdir, allow_gemini=True, materialize=True)
    entry = _entry_by_name(doc, "hero-artwork")
    assert calls == []
    assert entry["selected_tier"] == ar.TIER_GEMINI_GENERATED
    assert entry["status"] == ar.STATUS_PENDING_APPROVAL
    assert entry["fallback_reason"] == "missing_human_approval"
    assert entry["approval_provenance"] is None
    assert "review asset approve" in entry["fallback_plan"]


def test_review_asset_approval_requires_presentation_and_user_quote(tmp_path):
    env = _stage_workspace(tmp_path, [])
    aid = "beat-01:hero-artwork"

    # Approving without prior presentation -> ReviewError
    with pytest.raises(rv.ReviewError):
        rv.approve_asset_generation(env.cdir, aid, user_quote="موافق")
    assert rv.asset_generation_approval(env.cdir, aid) is None

    # Present first
    pres = rv.present_asset_generation(env.cdir, aid, prompt="Warm editorial collage")
    assert pres.status == rv.ASSET_PRESENTED
    assert pres.presented and pres.presented["prompt"] == "Warm editorial collage"
    assert rv.asset_generation_approval(env.cdir, aid) is None

    # Approving without user_quote -> ReviewError
    with pytest.raises(rv.ReviewError):
        rv.approve_asset_generation(env.cdir, aid, user_quote=None)
    with pytest.raises(rv.ReviewError):
        rv.approve_asset_generation(env.cdir, aid, user_quote="   ")
    assert rv.asset_generation_approval(env.cdir, aid) is None

    # Approving with user_quote succeeds
    approved = rv.approve_asset_generation(env.cdir, aid, user_quote="ايوه ولّدها")
    assert approved.status == rv.ASSET_APPROVED
    prov = rv.asset_generation_approval(env.cdir, aid)
    assert prov is not None
    assert prov["actor"] == "user"
    assert prov["quote"] == "ايوه ولّدها"
    assert prov["presented_at"] == pres.presented["at"]

    # Reject clears approval
    rejected = rv.reject_asset_generation(env.cdir, aid, user_quote="بلاش توليد")
    assert rejected.status == rv.ASSET_REJECTED
    assert rv.asset_generation_approval(env.cdir, aid) is None

    # Present + approve + revoke clears approval & presentation
    rv.present_asset_generation(env.cdir, aid, prompt="Updated prompt")
    rv.approve_asset_generation(env.cdir, aid, user_quote="تمام المرة دي")
    assert rv.asset_generation_approval(env.cdir, aid) is not None
    revoked = rv.revoke_asset_generation(env.cdir, aid)
    assert revoked.status == rv.ASSET_PENDING
    assert revoked.presented is None
    assert rv.asset_generation_approval(env.cdir, aid) is None


def test_moment_approval_never_unlocks_gemini_asset_generation(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_SECRET)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)
    calls: list[int] = []
    monkeypatch.setattr(gemini_client, "generate_image", lambda *a, **k: calls.append(1))

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "hero-artwork",
                "required": True,
                "usage": "Custom editorial artwork.",
                "candidate_source": "gemini_generated",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])

    # Register and user-approve a creative moment in review.py
    moments_mod.save(
        env.cdir,
        {"version": 1, "moments": [{"id": "beat-01", "start": 0.0, "end": 3.0, "concept": "hook", "why": "intro"}]},
    )
    hg.decide_captions(env.cdir)
    h = rv.moment_hash(env.cdir, env.ws, CLEAN_SHA, moments_mod.find(moments_mod.load(env.cdir), "beat-01"))
    (env.cdir / "previews").mkdir(exist_ok=True)
    (env.cdir / "previews" / "moment-beat-01.mp4").write_bytes(b"mp4")
    moments_mod.record_preview(env.cdir, "beat-01", preview="previews/moment-beat-01.mp4", screenshots=[], current_hash=h)
    mv = hg.user_approve(env.cdir, env.ws, CLEAN_SHA, "beat-01")
    assert mv.status == rv.APPROVED

    # Even with the moment user-approved, Gemini asset generation MUST remain blocked!
    doc = ar.route_assets(env.cdir, allow_gemini=True, materialize=True)
    entry = _entry_by_name(doc, "hero-artwork")
    assert calls == []
    assert entry["status"] == ar.STATUS_PENDING_APPROVAL
    assert entry["fallback_reason"] == "missing_human_approval"


def test_gemini_generation_succeeds_after_present_and_user_quote_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_SECRET)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)
    calls: list[dict] = []

    def fake_generate_image(prompt: str, output_path: Path, model: str = "gemini-2.5-flash-image") -> Path:
        calls.append({"prompt": prompt, "output_path": Path(output_path), "model": model})
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_bytes(b"fake-png-bytes")
        return Path(output_path)

    monkeypatch.setattr(gemini_client, "generate_image", fake_generate_image)

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "hero-artwork",
                "required": True,
                "usage": "Custom editorial artwork for intro.",
                "candidate_source": "gemini_generated",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    aid = ar.make_asset_id("beat-01", "hero-artwork")
    rv.present_asset_generation(env.cdir, aid, prompt="Editorial paper collage of coffee beans")
    rv.approve_asset_generation(env.cdir, aid, user_quote="تمام اعمل الصورة دي")

    doc = ar.route_assets(env.cdir, allow_gemini=True, materialize=True)
    entry = _entry_by_name(doc, "hero-artwork")
    assert len(calls) == 1
    assert entry["status"] == ar.STATUS_GENERATED
    assert entry["selected_tier"] == ar.TIER_GEMINI_GENERATED
    assert entry["public_path"] and (env.ws / "public" / entry["public_path"]).is_file()
    assert entry["approval_provenance"]["actor"] == "user"
    assert entry["approval_provenance"]["quote"] == "تمام اعمل الصورة دي"


# ---- 5. Graceful degradation & secret redaction (D06) ---------------------------------------------------------


def test_missing_gemini_api_key_degrades_gracefully_with_zero_calls(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    empty_repo = tmp_path / "empty_repo"
    empty_repo.mkdir()
    monkeypatch.setattr(ar, "_repo_root", lambda: empty_repo)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(gemini_client, "is_available", lambda: False)
    calls: list[int] = []
    monkeypatch.setattr(gemini_client, "generate_image", lambda *a, **k: calls.append(1))

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "hero-artwork",
                "required": True,
                "usage": "Editorial illustration.",
                "candidate_source": "gemini_generated",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    doc = ar.route_assets(env.cdir, allow_gemini=True, materialize=True)
    entry = _entry_by_name(doc, "hero-artwork")
    assert calls == []
    assert entry["status"] == ar.STATUS_UNRESOLVED
    assert entry["fallback_reason"] == "missing_api_key"
    assert entry["fallback_plan"]


@pytest.mark.parametrize("exc_cls", [gemini_client.GeminiUnavailable, gemini_client.GeminiRequestError])
def test_gemini_error_redacts_api_key_from_manifest_and_cli(tmp_path, monkeypatch, exc_cls):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_SECRET)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)

    def boom(*args, **kwargs):
        raise exc_cls(f"Request failed using key={FAKE_GEMINI_SECRET} on endpoint")

    monkeypatch.setattr(gemini_client, "generate_image", boom)

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "hero-artwork",
                "required": True,
                "usage": "Editorial illustration.",
                "candidate_source": "gemini_generated",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    aid = ar.make_asset_id("beat-01", "hero-artwork")
    rv.present_asset_generation(env.cdir, aid, prompt="Editorial art")
    rv.approve_asset_generation(env.cdir, aid, user_quote="موافق")

    res = runner.invoke(app, ["studio", "assets", str(env.edit_dir), "--overwrite"])
    assert res.exit_code == 0, res.output
    assert FAKE_GEMINI_SECRET not in res.output

    res_json = runner.invoke(app, ["studio", "assets", str(env.edit_dir), "--overwrite", "--json"])
    assert res_json.exit_code == 0, res_json.output
    assert FAKE_GEMINI_SECRET not in res_json.output
    payload = json.loads(res_json.output)
    assert payload["ok"] is True

    raw_manifest = ar.asset_manifest_path(env.cdir).read_text(encoding="utf-8")
    assert FAKE_GEMINI_SECRET not in raw_manifest
    doc = json.loads(raw_manifest)
    entry = _entry_by_name(doc, "hero-artwork")
    assert entry["status"] == ar.STATUS_UNRESOLVED
    assert entry["fallback_reason"] in ("gemini_unavailable", "gemini_request_error")


# ---- 6. CLI tests (`studio assets` & `review asset`) ----------------------------------------------------------


def test_cli_studio_assets_dry_run_check_json_and_no_gemini(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_SECRET)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)
    calls: list[int] = []
    monkeypatch.setattr(gemini_client, "generate_image", lambda *a, **k: calls.append(1))

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "brand-badge",
                "required": True,
                "usage": "Brand corner badge.",
                "candidate_source": "brand_asset",
            },
            {
                "name": "concept-art",
                "required": False,
                "usage": "Optional illustrated backdrop.",
                "candidate_source": "gemini_generated",
            },
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    (env.ws / "public" / "brand").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "brand" / "brand-badge.png").write_bytes(b"badge")

    # --check before manifest exists -> exit code 1
    missing_check = runner.invoke(app, ["studio", "assets", str(env.edit_dir), "--check", "--json"])
    assert missing_check.exit_code == 1
    assert json.loads(missing_check.output)["ok"] is False

    # --dry-run --no-gemini --json
    dry = runner.invoke(app, ["studio", "assets", str(env.edit_dir), "--dry-run", "--no-gemini", "--json"])
    assert dry.exit_code == 0, dry.output
    assert FAKE_GEMINI_SECRET not in dry.output
    dry_payload = json.loads(dry.output)
    assert dry_payload["ok"] is True
    assert dry_payload["dry_run"] is True
    assert dry_payload["allow_gemini"] is False
    art_entry = _entry_by_name(dry_payload["manifest"], "concept-art")
    assert art_entry["fallback_reason"] == "gemini_disabled"
    assert calls == []

    # --check after routing -> exit code 0
    ok_check = runner.invoke(app, ["studio", "assets", str(env.edit_dir), "--check", "--json"])
    assert ok_check.exit_code == 0, ok_check.output
    assert json.loads(ok_check.output)["ok"] is True


def test_cli_review_asset_present_approve_reject_revoke_and_status(tmp_path):
    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "hero-artwork",
                "required": True,
                "usage": "Editorial illustration.",
                "candidate_source": "gemini_generated",
            }
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    aid = ar.make_asset_id("beat-01", "hero-artwork")

    # approve without present -> exit 1
    res_no_pres = runner.invoke(app, ["review", "asset", "approve", str(env.edit_dir), aid, "--user-quote", "ok"])
    assert res_no_pres.exit_code == 1

    # present -> exit 0
    res_pres = runner.invoke(
        app, ["review", "asset", "present", str(env.edit_dir), aid, "--prompt", "Editorial ink card"]
    )
    assert res_pres.exit_code == 0, res_pres.output
    assert "Stop here" in res_pres.output

    # approve without --user-quote -> exit 1
    res_no_quote = runner.invoke(app, ["review", "asset", "approve", str(env.edit_dir), aid])
    assert res_no_quote.exit_code == 1

    # approve with --user-quote -> exit 0
    res_app = runner.invoke(
        app, ["review", "asset", "approve", str(env.edit_dir), aid, "--user-quote", "موافق على الصورة"]
    )
    assert res_app.exit_code == 0, res_app.output
    assert "APPROVED" in res_app.output

    # status shows approval
    res_status = runner.invoke(app, ["review", "asset", "status", str(env.edit_dir)])
    assert res_status.exit_code == 0, res_status.output
    assert aid in res_status.output
    assert "موافق على الصورة" in res_status.output

    # reject -> exit 0
    res_rej = runner.invoke(
        app, ["review", "asset", "reject", str(env.edit_dir), aid, "--user-quote", "لا بلاش"]
    )
    assert res_rej.exit_code == 0, res_rej.output
    assert "REJECTED" in res_rej.output
    assert rv.asset_generation_approval(env.cdir, aid) is None

    # revoke -> exit 0
    res_rev = runner.invoke(app, ["review", "asset", "revoke", str(env.edit_dir), aid])
    assert res_rev.exit_code == 0, res_rev.output
    assert "PENDING" in res_rev.output


# ---- 7. tools.lint() asset manifest integration ---------------------------------------------------------------


def test_lint_stays_silent_when_no_manifest_and_no_brief_assets(tmp_path):
    env = _stage_workspace(tmp_path, beats=None)
    findings = tools.lint(env.cdir)
    assert not any("asset" in f.code for f in findings)


def test_lint_warns_missing_asset_manifest_when_brief_declares_assets(tmp_path):
    beat = _make_beat(
        "beat-01",
        [{"name": "brand-logo", "required": True, "usage": "Logo.", "candidate_source": "brand_asset"}],
    )
    env = _stage_workspace(tmp_path, [beat])
    findings = tools.lint(env.cdir)
    missing = [f for f in findings if f.code == "missing-asset-manifest"]
    assert missing and missing[0].level == "warning"


def test_lint_flags_required_unresolved_pending_and_untracked_static_assets(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_SECRET)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)

    beat = _make_beat(
        "beat-01",
        [
            {
                "name": "brand-logo",
                "required": True,
                "usage": "Brand logo.",
                "candidate_source": "brand_asset",
            },
            {
                "name": "needs-approval-art",
                "required": True,
                "usage": "Illustrated backdrop.",
                "candidate_source": "gemini_generated",
            },
            {
                "name": "manual-shot",
                "required": True,
                "usage": "External bespoke shot.",
                "candidate_source": "external_manual",
            },
        ],
    )
    env = _stage_workspace(tmp_path, [beat])
    (env.ws / "public" / "brand").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "brand" / "brand-logo.png").write_bytes(b"logo")
    (env.ws / "public" / "assets").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "assets" / "rogue.png").write_bytes(b"rogue")
    (env.ws / "public" / "refs").mkdir(parents=True, exist_ok=True)
    (env.ws / "public" / "refs" / "ref-01.jpg").write_bytes(b"ref")

    ar.route_assets(env.cdir, allow_gemini=True, materialize=True)

    # TSX references tracked brand asset, core files + refs (ignored), AND untracked rogue.png
    (env.ws / "src" / "Root.tsx").write_text(
        'import {staticFile} from "remotion";\n'
        'export const Root = () => (\n'
        '  <div>\n'
        '    <video src={staticFile("clean.mp4")} />\n'
        '    <img src={staticFile("refs/ref-01.jpg")} />\n'
        '    <img src={staticFile("brand/brand-logo.png")} />\n'
        '    <img src={staticFile("assets/rogue.png")} />\n'
        '  </div>\n'
        ');\n',
        encoding="utf-8",
    )

    findings = tools.lint(env.cdir)
    codes = {f.code for f in findings}
    assert "missing-asset-manifest" not in codes
    assert "required-asset-pending-approval" in codes
    assert "required-asset-unresolved" in codes
    untracked = [f for f in findings if f.code == "untracked-static-asset"]
    assert len(untracked) == 1
    assert "assets/rogue.png" in untracked[0].message
    # Core files and refs/ are NOT flagged as untracked
    assert not any("clean.mp4" in f.message or "refs/ref-01.jpg" in f.message for f in untracked)
    assert all(FAKE_GEMINI_SECRET not in f.message for f in findings)
