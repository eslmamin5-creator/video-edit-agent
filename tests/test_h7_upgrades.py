"""Comprehensive tests for Commit H7 upgrades:
1. Transcript & Cue Review Gate (chronological captions + Behind-Subject Option A / Option B)
2. Matte Sync & Duration Guard (.meta.json, source_fps default, 10s limit + --allow-long-matte,
   progress flush, and tools.lint() MATTE_SYNC_MISMATCH detection)
3. AI Visual Enrichment via Asset Router (GEMINI_API_KEY + human approval + clean offline fallback)
4. User Local SFX/Fonts libraries (VIDEOEDIT_USER_SFX_DIR & VIDEOEDIT_USER_FONTS_DIR with Arabic
   Unicode paths + subfolders) alongside shipped 5x CC0-1.0 WAV defaults and Google Fonts OFL fallback
5. .env.example & .gitignore verification
"""
from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest
from typer.testing import CliRunner

from video_edit_agent.cli import main as cli_main
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.creative_motion import asset_router as ar
from video_edit_agent.creative_motion import production_brief as pb
from video_edit_agent.creative_motion import review as rv
from video_edit_agent.creative_motion import tools, workspace
from video_edit_agent.providers import gemini_client
from video_edit_agent.sound.registry import SFX_DIR_ENV, default_sfx_dir, load_registry

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_MD = REPO_ROOT / ".claude" / "skills" / "adaptive-visual-creative-director" / "SKILL.md"
GUIDANCE_02 = REPO_ROOT / "src" / "video_edit_agent" / "creative_motion" / "guidance" / "02_remotion.md"
GUIDANCE_03 = REPO_ROOT / "src" / "video_edit_agent" / "creative_motion" / "guidance" / "03_brief_and_qa.md"

runner = CliRunner()


def _write_wav(path: Path, *, payload: bytes = b"\x01\x00" * 200) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(payload)
    return path


def _make_minimal_lint_workspace(tmp_path: Path, *, fps: float = 30.0, duration_s: float = 15.0) -> tuple[Path, Path]:
    cdir = tmp_path / "edit" / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "public" / "matte").mkdir(parents=True, exist_ok=True)
    (ws / "package.json").write_text('{"name": "h7-test"}\n', encoding="utf-8")
    (ws / "src" / "index.ts").write_text("export {};\n", encoding="utf-8")
    (ws / "src" / "Root.tsx").write_text("export const Root = () => null;\n", encoding="utf-8")
    (ws / "public" / "clean.mp4").write_bytes(b"fake-clean-mp4")
    (ws / "public" / "meta.json").write_text(
        json.dumps(
            {
                "fps": fps,
                "width": 1080,
                "height": 1920,
                "durationInFrames": round(duration_s * fps),
                "duration_s": duration_s,
            }
        ),
        encoding="utf-8",
    )
    (cdir / "brief.md").write_text("USE: clean motion\nADAPT: layout\nDO NOT USE: clutter\n", encoding="utf-8")
    return cdir, ws


# ---------------------------------------------------------------------------
# 1. Transcript & Cue Review Gate (instructions, skill, guidance)
# ---------------------------------------------------------------------------


def test_transcript_and_cue_review_gate_present_in_all_required_docs():
    required_docs = (
        ("CLAUDE.md", REPO_ROOT / "CLAUDE.md"),
        ("agent/core_instructions.md", REPO_ROOT / "agent" / "core_instructions.md"),
        ("agent/adapters/claude.md", REPO_ROOT / "agent" / "adapters" / "claude.md"),
        ("SKILL.md", SKILL_MD),
        ("03_brief_and_qa.md", GUIDANCE_03),
    )
    for label, path in required_docs:
        text = path.read_text(encoding="utf-8")
        assert "Transcript & Cue Review Gate" in text, f"Missing gate title in {label}"
        assert "Option A" in text and "Option B" in text, f"Missing Option A / Option B in {label}"
        assert "Behind-Subject" in text, f"Missing Behind-Subject cue mention in {label}"
        assert "videoedit studio matte" in text, f"Missing pre-matte gate reference in {label}"
        low = text.lower()
        assert "chronological" in low or "time order" in low, f"Missing chronological caption order in {label}"
        assert "wait" in low and "approval" in low, f"Missing user approval wait in {label}"


# ---------------------------------------------------------------------------
# 2. Matte Sync & Duration Guard
# ---------------------------------------------------------------------------


def test_make_matte_writes_meta_json_defaults_to_source_fps_and_flushes_progress(
    tmp_path: Path, monkeypatch, capsys
):
    import video_edit_agent.core.media as media_mod
    import video_edit_agent.subject.compositor as compositor_mod
    import video_edit_agent.subject.detect as detect_mod

    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=25.0, duration_s=20.0)
    clean_video = ws / "public" / "clean.mp4"
    cache_dir = tmp_path / "cache"
    fake_cut = tmp_path / "cutout.mov"
    fake_cut.write_bytes(b"fake-qtrle-mov")

    monkeypatch.setattr(detect_mod, "is_available", lambda: True)
    recorded_calls: list[dict] = []

    def fake_render_cutout(src, start, end, cdir_arg, **kwargs):
        recorded_calls.append({"start": start, "end": end, **kwargs})
        return fake_cut

    def fake_ffmpeg_run(cmd, **kwargs):
        out_file = Path(cmd[-1])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(b"fake-vp9-webm")
        return type("Proc", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(compositor_mod, "render_subject_cutout", fake_render_cutout)
    monkeypatch.setattr(media_mod, "run", fake_ffmpeg_run)

    res = tools.make_matte(
        ws,
        clean_video,
        cache_dir,
        start=2.0,
        end=5.5,
        name="hook_beat",
        generate_qa=False,
    )

    # Default sample_fps matches source_fps (25.0), NOT arbitrary 6.0
    assert res.sample_fps == 25.0
    assert len(recorded_calls) == 1
    assert recorded_calls[0]["sample_fps"] == 25.0
    assert recorded_calls[0]["output_fps"] == 25.0

    # Sidecar .meta.json exists beside .webm with required fields
    meta_file = ws / "public" / "matte" / "hook_beat.meta.json"
    assert res.meta_path == meta_file
    assert meta_file.is_file()
    meta_data = json.loads(meta_file.read_text(encoding="utf-8"))
    assert meta_data["start_sec"] == 2.0
    assert meta_data["end_sec"] == 5.5
    assert meta_data["source_fps"] == 25.0
    assert meta_data["sample_fps"] == 25.0
    assert meta_data["start_frame"] == 50
    assert meta_data["end_frame"] == 138

    # Progress lines printed
    out_text = capsys.readouterr().out
    assert "[matte]" in out_text
    assert "hook_beat" in out_text
    del cdir


def test_make_matte_rejects_clips_over_10s_unless_allow_long_matte(tmp_path: Path, monkeypatch):
    import video_edit_agent.core.media as media_mod
    import video_edit_agent.subject.compositor as compositor_mod
    import video_edit_agent.subject.detect as detect_mod

    _cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=25.0)
    clean_video = ws / "public" / "clean.mp4"
    cache_dir = tmp_path / "cache"
    fake_cut = tmp_path / "cut.mov"
    fake_cut.write_bytes(b"mov")

    monkeypatch.setattr(detect_mod, "is_available", lambda: True)
    monkeypatch.setattr(compositor_mod, "render_subject_cutout", lambda *a, **k: fake_cut)
    monkeypatch.setattr(
        media_mod,
        "run",
        lambda cmd, **kw: (
            Path(cmd[-1]).write_bytes(b"webm"),
            type("Proc", (), {"returncode": 0, "stderr": "", "stdout": ""})(),
        )[1],
    )

    with pytest.raises(ValueError, match=r"10\.0s.*--allow-long-matte"):
        tools.make_matte(ws, clean_video, cache_dir, start=0.0, end=12.5, name="too_long", generate_qa=False)

    # Allowed when allow_long_matte=True
    res = tools.make_matte(
        ws,
        clean_video,
        cache_dir,
        start=0.0,
        end=12.5,
        name="long_ok",
        generate_qa=False,
        allow_long_matte=True,
    )
    assert res.path.is_file()
    assert res.meta_path is not None and res.meta_path.is_file()


def test_cli_studio_matte_passes_allow_long_matte_flag(tmp_path: Path, monkeypatch):
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"stub")
    cdir, _ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=20.0)
    edit_dir = cdir.parent
    (cdir / "manifest.json").write_text(json.dumps({"version": 1}), encoding="utf-8")
    monkeypatch.setattr(studio_cli, "_edit_dir", lambda _v: edit_dir)

    seen_kwargs: list[dict] = []

    def fake_make_matte(ws_arg, clean_arg, cache_arg, **kwargs):
        seen_kwargs.append(kwargs)
        if kwargs["end"] - kwargs["start"] > 10.0 and not kwargs.get("allow_long_matte"):
            raise ValueError("Matte clip duration exceeds 10.0s limit; pass --allow-long-matte")
        p = ws_arg / "public" / "matte" / f"{kwargs['name']}.webm"
        mp = p.with_suffix(".meta.json")
        return tools.MatteResult(path=p, public_name=f"matte/{p.name}", sample_fps=30.0, meta_path=mp)

    monkeypatch.setattr(studio_cli.tools, "make_matte", fake_make_matte)

    blocked = runner.invoke(cli_main.app, ["studio", "matte", str(video), "--start", "0", "--end", "12"])
    assert blocked.exit_code == 1
    assert "--allow-long-matte" in blocked.output

    allowed = runner.invoke(
        cli_main.app,
        ["studio", "matte", str(video), "--start", "0", "--end", "12", "--allow-long-matte"],
    )
    assert allowed.exit_code == 0, allowed.output
    assert seen_kwargs[-1]["allow_long_matte"] is True


def _stage_matte_pair(ws: Path, name: str, start_sec: float, end_sec: float, source_fps: float = 30.0) -> None:
    matte_dir = ws / "public" / "matte"
    matte_dir.mkdir(parents=True, exist_ok=True)
    (matte_dir / f"{name}.webm").write_bytes(b"fake-webm")
    (matte_dir / f"{name}.meta.json").write_text(
        json.dumps({"start_sec": start_sec, "end_sec": end_sec, "source_fps": source_fps}),
        encoding="utf-8",
    )


def test_lint_matte_sync_mismatch_detects_offset_and_overlap_and_accepts_synced(tmp_path: Path):
    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=15.0)
    _stage_matte_pair(ws, "beat1", start_sec=3.0, end_sec=6.0, source_fps=30.0)
    _stage_matte_pair(ws, "beat2", start_sec=6.0, end_sec=9.0, source_fps=30.0)
    _stage_matte_pair(ws, "overlap", start_sec=5.0, end_sec=8.0, source_fps=30.0)

    main_tsx = ws / "src" / "Main.tsx"

    # 1. Properly synced non-overlapping mattes (startFrom omitted or 0) -> zero MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} transparent muted />
            </Sequence>
            <Sequence from={180} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat2.webm")} startFrom={0} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    findings = tools.lint(cdir)
    assert not any(f.code == "MATTE_SYNC_MISMATCH" for f in findings), findings

    # 2. Mismatched startFrom (double offset: Sequence from=90 AND startFrom=90) -> MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} startFrom={90} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    codes = [f.code for f in tools.lint(cdir)]
    assert "MATTE_SYNC_MISMATCH" in codes

    # 3. Missing Sequence offset on <Video> when start_sec=3.0 -> MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, Video, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <Video src={staticFile("clean.mp4")} />
            <Video src={staticFile("matte/beat1.webm")} transparent muted />
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    codes = [f.code for f in tools.lint(cdir)]
    assert "MATTE_SYNC_MISMATCH" in codes

    # 4. Overlapping mattes (beat1: 90..180 and overlap: 150..240) -> MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} transparent muted />
            </Sequence>
            <Sequence from={150} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/overlap.webm")} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    overlap_findings = [f for f in tools.lint(cdir) if f.code == "MATTE_SYNC_MISMATCH"]
    assert overlap_findings and any("overlaps" in f.message.lower() for f in overlap_findings)


# ---------------------------------------------------------------------------
# 3. AI Visual Enrichment via Asset Router
# ---------------------------------------------------------------------------


def test_ai_visual_enrichment_docs_and_asset_router_behavior(tmp_path: Path, monkeypatch):
    # Verify docs mention AI Visual Enrichment + GEMINI_API_KEY + fallback
    for label, path in (("SKILL.md", SKILL_MD), ("02_remotion.md", GUIDANCE_02)):
        text = path.read_text(encoding="utf-8")
        assert "GEMINI_API_KEY" in text, label
        assert "Asset Router" in text, label
        assert "SVG" in text, label

    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=10.0)
    beat = {
        "beat_id": "beat-hero",
        "timing": {
            "start_s": 0.0,
            "end_s": 4.0,
            "start_frame": 0,
            "end_frame": 120,
            "transcript_sync": "دي الفكرة الأساسية",
        },
        "meaning": "Introduce the core visual metaphor.",
        "visual_purpose": "Custom artistic background behind key message.",
        "medium": "Custom illustrated backdrop behind subject",
        "composition": "Full-bleed editorial background with clean depth.",
        "speaker_treatment": "Matted speaker over bespoke scene.",
        "assets": [
            {
                "name": "hero-art-background",
                "required": True,
                "usage": "Custom artistic background scene for key moment",
                "candidate_source": "remotion_vector",
            }
        ],
        "layering_depth_opacity": "BG generated art -> subject matte.",
        "color_treatment": "Warm studio grade.",
        "motion_choreography": {
            "entrance": "Soft fade-in",
            "build": "Subtle scale",
            "hold": "Steady hold",
            "exit": "Dissolve",
            "easing_dynamics": "Smooth ease-out",
        },
        "sound_cues": "Voice primary.",
        "transitions": "Clean cut.",
        "remotion_constraints": "Local staticFile assets only.",
        "rejected_shortcuts": ["Do not replace with simple linear SVG icons."],
        "scene_acceptance_criteria": ["Matches brief."],
        "on_screen_text": [],
        "reference_links": [],
    }
    pb.save_production_brief(
        cdir,
        {
            "version": pb.SCHEMA_VERSION,
            "status": pb.STATUS_COMPLETE,
            "created_at": "2026-12-08T00:00:00+00:00",
            "beats": [beat],
        },
    )

    # Case A: GEMINI_API_KEY absent -> clean offline fallback, never silently degrades to SVG vector
    monkeypatch.chdir(tmp_path)
    empty_repo = tmp_path / "empty_repo_root"
    empty_repo.mkdir()
    monkeypatch.setattr(ar, "_repo_root", lambda: empty_repo)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(gemini_client, "is_available", lambda: False)
    status_off = ar.ai_enrichment_status(cdir)
    assert status_off["enabled"] is False
    assert status_off["fallback_mode"] == "local_clean"

    doc_off = ar.route_assets(cdir, allow_gemini=True, materialize=True)
    entry_off = doc_off["assets"][0]
    assert entry_off["selected_tier"] != ar.TIER_REMOTION_VECTOR
    assert entry_off["silent_degradation_blocked"] is True
    assert entry_off["status"] == ar.STATUS_UNRESOLVED
    assert entry_off["fallback_plan"]

    # Case B: GEMINI_API_KEY present in project .env + available -> requires human approval, then generates
    (tmp_path / ".env").write_text("GEMINI_API_KEY=AIzaSyTestFakeKey1234567890\n", encoding="utf-8")
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)
    status_on = ar.ai_enrichment_status(cdir)
    assert status_on["enabled"] is True
    assert status_on["key_present"] is True
    assert status_on["requires_user_approval"] is True

    doc_pending = ar.route_assets(cdir, allow_gemini=True, materialize=True, overwrite=True)
    assert doc_pending["assets"][0]["selected_tier"] == ar.TIER_GEMINI_GENERATED
    assert doc_pending["assets"][0]["status"] == ar.STATUS_PENDING_APPROVAL

    def fake_gen(prompt: str, output_path: Path, model: str = "gemini-2.5-flash-image") -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"\x89PNG\r\n\x1a\nfake-art")
        return output_path

    monkeypatch.setattr(gemini_client, "generate_image", fake_gen)
    aid = doc_pending["assets"][0]["asset_id"]
    rv.present_asset_generation(cdir, aid, prompt="Custom artistic background")
    rv.approve_asset_generation(cdir, aid, user_quote="موافق ولّد الخلفية الفنية")

    doc_gen = ar.route_assets(cdir, allow_gemini=True, materialize=True, overwrite=True)
    entry_gen = doc_gen["assets"][0]
    assert entry_gen["selected_tier"] == ar.TIER_GEMINI_GENERATED
    assert entry_gen["status"] == ar.STATUS_GENERATED
    assert entry_gen["public_path"] and (ws / "public" / entry_gen["public_path"]).is_file()


# ---------------------------------------------------------------------------
# 4. User Local SFX Library (VIDEOEDIT_USER_SFX_DIR) & Shipped CC0-1.0 Pack
# ---------------------------------------------------------------------------


def test_shipped_cc0_default_sfx_pack_has_5_wavs_and_stages_cleanly(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(SFX_DIR_ENV, raising=False)
    monkeypatch.delenv(tools.USER_SFX_DIR_ENV, raising=False)

    sfx_root = default_sfx_dir()
    reg = load_registry(sfx_root)
    assert len(reg.assets) == 5
    for asset in reg.assets:
        assert asset.license == "CC0-1.0"
        resolved = reg.path(asset.id)
        assert resolved is not None and resolved.is_file()
        assert resolved.suffix.lower() == ".wav"

    cdir, ws = _make_minimal_lint_workspace(tmp_path)
    entries = tools.stage_audio_assets(ws, creative_dir=cdir)
    assert len(entries) == 5
    assert all(e["license"] == "CC0-1.0" for e in entries)
    assert all(e["source"] == "licensed_sfx_pack" for e in entries)
    assert all((ws / "public" / e["public"]).is_file() for e in entries)


def test_stage_audio_assets_reads_user_sfx_dir_arabic_path_and_prefers_clean_sfx(tmp_path: Path, monkeypatch):
    arabic_sfx_dir = (
        tmp_path
        / "ملفاتي كتابة المحتوى والتسويق الالكتروني"
        / "07 - البراند الشخصي LinkedIn"
        / "06 - الأصول والتصميم"
        / "sound effect"
    )
    _write_wav(arabic_sfx_dir / "Swooshes" / "Swoosh Clean 01.wav", payload=b"\x01\x00" * 150)
    _write_wav(arabic_sfx_dir / "Icon Button Pop.wav", payload=b"\x02\x00" * 150)
    _write_wav(arabic_sfx_dir / "Tech_Appear_Soft.wav", payload=b"\x03\x00" * 150)
    _write_wav(arabic_sfx_dir / "Zoom In Fast.wav", payload=b"\x04\x00" * 150)
    _write_wav(arabic_sfx_dir / "Ting Correct.wav", payload=b"\x05\x00" * 150)
    _write_wav(arabic_sfx_dir / "Wrong Answer Buzzer.wav", payload=b"\x06\x00" * 150)
    _write_wav(arabic_sfx_dir / "Paper Slide.wav", payload=b"\x07\x00" * 150)
    _write_wav(arabic_sfx_dir / "Digital Next Page Transition.wav", payload=b"\x08\x00" * 150)
    # Noisy unrelated file should be skipped when clean preferred matches exist
    _write_wav(arabic_sfx_dir / "Random Meme Airhorn.wav", payload=b"\x09\x00" * 150)

    monkeypatch.setenv(tools.USER_SFX_DIR_ENV, str(arabic_sfx_dir))
    empty_reg = tmp_path / "empty_reg"
    empty_reg.mkdir()
    cdir, ws = _make_minimal_lint_workspace(tmp_path)

    entries = tools.stage_audio_assets(ws, creative_dir=cdir, sfx_dir=empty_reg)
    staged_names = {e["name"] for e in entries}
    assert len(entries) == 8
    assert "Swoosh Clean 01.wav" in staged_names
    assert "Icon Button Pop.wav" in staged_names
    assert "Tech_Appear_Soft.wav" in staged_names
    assert "Zoom In Fast.wav" in staged_names
    assert "Ting Correct.wav" in staged_names
    assert "Wrong Answer Buzzer.wav" in staged_names
    assert "Paper Slide.wav" in staged_names
    assert "Digital Next Page Transition.wav" in staged_names
    assert "Random Meme Airhorn.wav" not in staged_names
    assert all(e["source"] == "user_sfx_library" for e in entries)
    assert all((ws / "public" / e["public"]).is_file() for e in entries)

    # Path hygiene: private Arabic directory path must never leak into returned entries
    serialized = json.dumps(entries, ensure_ascii=False)
    assert "ملفاتي كتابة المحتوى" not in serialized
    assert str(tmp_path) not in serialized


# ---------------------------------------------------------------------------
# 5. User Local Fonts Library (VIDEOEDIT_USER_FONTS_DIR) + Google Fonts OFL Fallback
# ---------------------------------------------------------------------------


def test_stage_fonts_copies_from_user_fonts_dir_direct_and_subfolders(tmp_path: Path, monkeypatch):
    arabic_fonts_dir = (
        tmp_path
        / "ملفاتي كتابة المحتوى والتسويق الالكتروني"
        / "07 - البراند الشخصي LinkedIn"
        / "06 - الأصول والتصميم"
        / "fonts"
    )
    arabic_fonts_dir.mkdir(parents=True)
    # Direct font files
    (arabic_fonts_dir / "Lalezar-Regular.ttf").write_bytes(b"TTF-LALEZAR-DATA")
    (arabic_fonts_dir / "Cairo-Bold.ttf").write_bytes(b"TTF-CAIRO-DATA")
    (arabic_fonts_dir / "Tajawal-Regular.ttf").write_bytes(b"TTF-TAJAWAL-DATA")
    # Subfolder (like IBM/)
    ibm_dir = arabic_fonts_dir / "IBM"
    ibm_dir.mkdir()
    (ibm_dir / "IBMPlexSansArabic-Regular.ttf").write_bytes(b"TTF-IBM-REG")
    (ibm_dir / "IBMPlexSansArabic-Bold.ttf").write_bytes(b"TTF-IBM-BOLD")
    # Unrelated font should NOT be copied
    (arabic_fonts_dir / "UnrelatedFont.ttf").write_bytes(b"TTF-OTHER")

    monkeypatch.setenv(workspace.USER_FONTS_DIR_ENV, str(arabic_fonts_dir))
    cdir, ws = _make_minimal_lint_workspace(tmp_path)

    download_called: list[str] = []

    def fail_if_downloaded(url: str, dest: Path) -> Path | None:
        download_called.append(url)
        return None

    entries = workspace.stage_fonts(
        ws,
        ["Lalezar", "IBM Plex Sans Arabic", "Cairo", "Tajawal"],
        downloader=fail_if_downloaded,
        creative_dir=cdir,
    )

    assert download_called == [], "Local fonts must be copied without hitting Google Fonts"
    staged = [e for e in entries if e["status"] == "staged"]
    staged_names = {e["name"] for e in staged}
    assert staged_names == {
        "Lalezar-Regular.ttf",
        "IBMPlexSansArabic-Regular.ttf",
        "IBMPlexSansArabic-Bold.ttf",
        "Cairo-Bold.ttf",
        "Tajawal-Regular.ttf",
    }
    assert all(e["source"] == "user_fonts_library" for e in staged)
    assert all((ws / "public" / e["public"]).is_file() for e in staged)
    assert not (ws / "public" / "brand" / "fonts" / "UnrelatedFont.ttf").exists()

    # Path hygiene: private directory must never appear in entries
    serialized = json.dumps(entries, ensure_ascii=False)
    assert "ملفاتي كتابة المحتوى" not in serialized
    assert str(tmp_path) not in serialized


def test_stage_fonts_falls_back_to_google_fonts_ofl_and_handles_offline_cleanly(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(workspace.USER_FONTS_DIR_ENV, raising=False)
    cdir, ws = _make_minimal_lint_workspace(tmp_path)

    downloaded_urls: list[str] = []

    def mock_ofl_downloader(url: str, dest: Path) -> Path:
        downloaded_urls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"OFL-TTF-BYTES")
        return dest

    entries = tools.stage_fonts(
        ws,
        ["Lalezar", "IBM Plex Sans Arabic", "Cairo"],
        downloader=mock_ofl_downloader,
        creative_dir=cdir,
    )

    assert len(downloaded_urls) >= 3
    assert all("raw.githubusercontent.com/google/fonts/main/ofl/" in u for u in downloaded_urls)
    assert all(e["status"] == "staged" for e in entries)
    assert all(e["source"] == "google_fonts_ofl" for e in entries)
    assert all(e["license"] == "OFL-1.1" for e in entries)
    assert all((ws / "public" / e["public"]).is_file() for e in entries)

    # Offline / failed download degrades cleanly without raising
    cdir2, ws2 = _make_minimal_lint_workspace(tmp_path / "offline_case")
    offline_entries = tools.stage_fonts(
        ws2,
        ["Tajawal"],
        downloader=lambda _u, _d: None,
        creative_dir=cdir2,
    )
    assert len(offline_entries) == 1
    assert offline_entries[0]["status"] == "fallback_unavailable"
    assert offline_entries[0]["fallback_reason"] == "download_failed"
    assert offline_entries[0]["fallback_urls"]


# ---------------------------------------------------------------------------
# 6. .env.example & .gitignore
# ---------------------------------------------------------------------------


def test_env_example_and_gitignore_cover_h7_variables():
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for var in ("GEMINI_API_KEY", "VIDEOEDIT_USER_SFX_DIR", "VIDEOEDIT_USER_FONTS_DIR"):
        assert var in env_example, f"{var} missing from .env.example"

    gitignore_lines = [
        line.strip() for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    ]
    assert ".env" in gitignore_lines
    assert "!.env.example" in gitignore_lines


# ---------------------------------------------------------------------------
# 7. Commit H7.1: Frame-accurate matte trim, strict 1-frame lint, Arabic kashida, key hints
# ---------------------------------------------------------------------------


def test_matte_ffmpeg_commands_are_frame_accurate_without_pre_input_ss(tmp_path: Path, monkeypatch):
    import video_edit_agent.core.media as media_mod
    import video_edit_agent.subject.compositor as compositor_mod
    import video_edit_agent.subject.detect as detect_mod
    import video_edit_agent.subject.segment as segment_mod

    # 1. segment._extract_sampled_frames uses trim + setpts=PTS-STARTPTS after -i (no -ss before -i)
    seg_cmds: list[list[str]] = []

    def fake_seg_run(cmd, **_kwargs):
        seg_cmds.append(list(cmd))
        return type("Proc", (), {"returncode": 1, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(segment_mod, "run", fake_seg_run)
    segment_mod._extract_sampled_frames(tmp_path / "clean.mp4", 3.25, 6.25, 30.0)
    assert len(seg_cmds) == 1
    cmd = seg_cmds[0]
    assert "-i" in cmd
    if "-ss" in cmd:
        assert cmd.index("-ss") > cmd.index("-i")
    vf_val = cmd[cmd.index("-vf") + 1]
    assert "trim=start=3.250000:end=6.250000" in vf_val
    assert "setpts=PTS-STARTPTS" in vf_val

    # 2. tools.make_matte encodes with trim + setpts=PTS-STARTPTS after -i
    _cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=15.0)
    clean_video = ws / "public" / "clean.mp4"
    fake_cut = tmp_path / "cut.mov"
    fake_cut.write_bytes(b"qtrle-mov")
    encode_cmds: list[list[str]] = []

    monkeypatch.setattr(detect_mod, "is_available", lambda: True)
    monkeypatch.setattr(compositor_mod, "render_subject_cutout", lambda *a, **k: fake_cut)

    def fake_encode_run(c, **_kwargs):
        encode_cmds.append(list(c))
        Path(c[-1]).write_bytes(b"vp9-webm")
        return type("Proc", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(media_mod, "run", fake_encode_run)
    res = tools.make_matte(ws, clean_video, tmp_path / "cache", start=3.2, end=6.2, name="fa_clip", generate_qa=False)

    assert len(encode_cmds) == 1
    enc_cmd = encode_cmds[0]
    assert "-i" in enc_cmd
    if "-ss" in enc_cmd:
        assert enc_cmd.index("-ss") > enc_cmd.index("-i")
    assert "setpts=PTS-STARTPTS" in enc_cmd[enc_cmd.index("-vf") + 1]

    meta_data = json.loads(res.meta_path.read_text(encoding="utf-8"))
    assert meta_data["start_frame"] == round(3.2 * 30.0) == 96
    assert meta_data["end_frame"] == round(6.2 * 30.0) == 186


def test_lint_matte_sync_mismatch_rejects_even_single_frame_drift(tmp_path: Path):
    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=15.0)
    matte_dir = ws / "public" / "matte"
    matte_dir.mkdir(parents=True, exist_ok=True)
    (matte_dir / "exact.webm").write_bytes(b"fake-webm")
    (matte_dir / "exact.meta.json").write_text(
        json.dumps(
            {
                "start_sec": 3.0,
                "end_sec": 6.0,
                "source_fps": 30.0,
                "start_frame": 90,
                "end_frame": 180,
            }
        ),
        encoding="utf-8",
    )

    main_tsx = ws / "src" / "Main.tsx"

    # Exact match (from=90) -> passes
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/exact.webm")} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    assert not any(f.code == "MATTE_SYNC_MISMATCH" for f in tools.lint(cdir))

    # Even a +1 or -1 frame drift MUST be rejected by MATTE_SYNC_MISMATCH
    for drifted_from in (89, 91):
        main_tsx.write_text(
            f"""
            import {{AbsoluteFill, OffthreadVideo, Sequence, staticFile}} from "remotion";
            export const Main = () => (
              <AbsoluteFill>
                <OffthreadVideo src={{staticFile("clean.mp4")}} />
                <Sequence from={{{drifted_from}}} durationInFrames={{90}}>
                  <OffthreadVideo src={{staticFile("matte/exact.webm")}} transparent muted />
                </Sequence>
              </AbsoluteFill>
            );
            """,
            encoding="utf-8",
        )
        drift_findings = [f for f in tools.lint(cdir) if f.code == "MATTE_SYNC_MISMATCH"]
        assert drift_findings, f"Expected MATTE_SYNC_MISMATCH for 1-frame drift from={drifted_from}"


def test_apply_behind_subject_kashida_respects_non_connecting_letters_and_forehead_y(tmp_path: Path):
    kashida = tools.KASHIDA
    non_left = tools.NON_LEFT_CONNECTING_LETTERS

    # Words with valid left-connecting letters get 2-3 kashidas in the middle
    for word in ("فيديو", "المحتوى", "براند", "نجاح", "الذكاء", "صناعة المحتوى"):
        stretched = tools.apply_behind_subject_kashida(word)
        assert kashida in stretched, f"Expected kashida in {word!r} -> {stretched!r}"
        # Never insert kashida immediately after a non-left-connecting letter (ا أ إ آ د ذ ر ز و ؤ ء ة ى)
        for idx, ch in enumerate(stretched[:-1]):
            if ch in non_left and ch != kashida:
                assert stretched[idx + 1] != kashida, (
                    f"Illegal kashida after non-connecting letter {ch!r} in {word!r} -> {stretched!r}"
                )
        # Stripping kashida recovers the exact original Arabic text (dialect-safe)
        assert stretched.replace(kashida, "") == word

    # Specifically verify د, و, ا never receive a trailing kashida
    assert "د" + kashida not in tools.apply_behind_subject_kashida("فيديو")
    assert "و" + kashida not in tools.apply_behind_subject_kashida("المحتوى")
    assert "ا" + kashida not in tools.apply_behind_subject_kashida("براند")
    assert "ا" + kashida not in tools.apply_behind_subject_kashida("الذكاء")

    # Words whose letters are all non-left-connecting remain completely untouched
    for unstretchable in ("ورد", "أداة", "دور", "زوار", "لا"):
        assert tools.apply_behind_subject_kashida(unstretchable) == unstretchable

    # Mixed English / digits remain untouched while Arabic word is stretched
    mixed = tools.apply_behind_subject_kashida("AI فيديو 2026")
    assert mixed.startswith("AI ") and mixed.endswith(" 2026") and kashida in mixed

    # Idempotent: calling twice does not double-insert kashida
    once = tools.apply_behind_subject_kashida("المحتوى")
    assert tools.apply_behind_subject_kashida(once) == once

    # Forehead / upper-head Y layout helper
    layout = tools.behind_subject_typography_layout("فيديو", frame_height=1920)
    assert layout.kashida_applied is True
    assert layout.anchor == "upper_head_forehead"
    assert 0.12 <= layout.y_ratio <= 0.28
    assert layout.y_px == round(layout.y_ratio * 1920)

    # Remotion template TypeScript helper exists
    ts_helper = REPO_ROOT / "src" / "video_edit_agent" / "creative_motion" / "template" / "src" / "arabicKashida.ts"
    assert ts_helper.is_file()
    ts_text = ts_helper.read_text(encoding="utf-8")
    assert "applyBehindSubjectKashida" in ts_text and "behindSubjectYLayout" in ts_text

    # Kashida-stretched behind-subject word from transcript does NOT trigger false lint warning
    cdir, ws = _make_minimal_lint_workspace(tmp_path)
    (ws / "public" / "transcript.json").write_text(
        json.dumps({"segments": [{"id": "s0", "start": 0.0, "end": 3.0, "text": "صناعة المحتوى"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    stretched_title = tools.apply_behind_subject_kashida("المحتوى")
    (ws / "src" / "Main.tsx").write_text(
        f'export const Main = () => <div>{stretched_title}</div>;\n',
        encoding="utf-8",
    )
    assert not any(f.code == "arabic-text-not-from-speech" for f in tools.lint(cdir))


def test_h7_1_kashida_rule_and_scoped_api_key_disclosure_in_instructions():
    claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    core_md = (REPO_ROOT / "agent" / "core_instructions.md").read_text(encoding="utf-8")
    adapter_md = (REPO_ROOT / "agent" / "adapters" / "claude.md").read_text(encoding="utf-8")

    # Kashida rule documented in CLAUDE.md and core_instructions.md (bottom captions without kashida)
    for label, text in (("CLAUDE.md", claude_md), ("agent/core_instructions.md", core_md)):
        assert "apply_behind_subject_kashida" in text, label
        assert "behind_subject" in text, label
        assert "without kashida" in text.lower(), label

    # Scoped API-key disclosure rule (setup/doctor/capability only; forbidden in errors/guard replies)
    for label, text in (
        ("CLAUDE.md", claude_md),
        ("agent/core_instructions.md", core_md),
        ("agent/adapters/claude.md", adapter_md),
    ):
        low = text.lower()
        assert "GEMINI_API_KEY" in text, label
        assert "ELEVENLABS_API_KEY" in text, label
        assert "first-reply optional api keys hint" not in low, label
        assert "first-reply optional api key hints" not in low, label
        assert "videoedit setup" in low and "videoedit doctor" in low, label
        assert "error" in low and "guard" in low, label
        assert "offline" in low and "free" in low, label


# ---------------------------------------------------------------------------
# 8. Commit H7.2: ceil start_frame boundary, strict matte lint, repo-root .env fallback
# ---------------------------------------------------------------------------


def test_make_matte_uses_ceil_frame_boundary_for_midpoint_timestamps(tmp_path: Path, monkeypatch):
    import video_edit_agent.core.media as media_mod
    import video_edit_agent.subject.compositor as compositor_mod
    import video_edit_agent.subject.detect as detect_mod

    _cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=30.0)
    clean_video = ws / "public" / "clean.mp4"
    fake_cut = tmp_path / "cut.mov"
    fake_cut.write_bytes(b"qtrle-mov")

    monkeypatch.setattr(detect_mod, "is_available", lambda: True)
    monkeypatch.setattr(compositor_mod, "render_subject_cutout", lambda *a, **k: fake_cut)
    monkeypatch.setattr(
        media_mod,
        "run",
        lambda cmd, **kw: (
            Path(cmd[-1]).write_bytes(b"vp9-webm"),
            type("Proc", (), {"returncode": 0, "stderr": "", "stdout": ""})(),
        )[1],
    )

    # 17.95s * 30fps = 538.5 -> round() gives 538 (off by 1 from ffmpeg trim!), ceil(538.5 - 1e-6) gives 539
    res_mid = tools.make_matte(
        ws, clean_video, tmp_path / "cache", start=17.95, end=20.95, name="mid_frame", generate_qa=False
    )
    meta_mid = json.loads(res_mid.meta_path.read_text(encoding="utf-8"))
    assert meta_mid["start_frame"] == 539
    assert meta_mid["end_frame"] == 629

    # Exact integer boundary 3.0s * 30fps = 90.0 -> ceil(90.0 - 1e-6) stays 90 (not 91)
    res_exact = tools.make_matte(
        ws, clean_video, tmp_path / "cache", start=3.0, end=6.0, name="exact_frame", generate_qa=False
    )
    meta_exact = json.loads(res_exact.meta_path.read_text(encoding="utf-8"))
    assert meta_exact["start_frame"] == 90
    assert meta_exact["end_frame"] == 180


def test_lint_rejects_nonzero_startfrom_and_mismatched_playback_rate_on_matte(tmp_path: Path):
    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=15.0)
    _stage_matte_pair(ws, "beat1", start_sec=3.0, end_sec=6.0, source_fps=30.0)
    main_tsx = ws / "src" / "Main.tsx"

    # 1. Non-zero startFrom on <OffthreadVideo> matte MUST be rejected even if Sequence from - startFrom == 90
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={105} durationInFrames={75}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} startFrom={15} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    findings = [f for f in tools.lint(cdir) if f.code == "MATTE_SYNC_MISMATCH"]
    assert findings and any("startfrom" in f.message.lower() for f in findings)

    # 2. Non-zero startFrom on <Video> matte MUST also be rejected
    main_tsx.write_text(
        """
        import {AbsoluteFill, Sequence, Video, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <Video src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <Video src={staticFile("matte/beat1.webm")} startFrom={1} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    findings_vid = [f for f in tools.lint(cdir) if f.code == "MATTE_SYNC_MISMATCH"]
    assert findings_vid and any("startfrom" in f.message.lower() for f in findings_vid)

    # 3. Mismatched playbackRate on matte vs base video MUST be rejected
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} playbackRate={1.0} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} playbackRate={1.25} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    findings_rate = [f for f in tools.lint(cdir) if f.code == "MATTE_SYNC_MISMATCH"]
    assert findings_rate and any("playbackrate" in f.message.lower() for f in findings_rate)

    # 4. Matching playbackRate and startFrom={0} passes cleanly
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} playbackRate={1.0} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} startFrom={0} playbackRate={1.0} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    assert not any(f.code == "MATTE_SYNC_MISMATCH" for f in tools.lint(cdir))


def test_asset_router_loads_repo_root_dotenv_fallback_with_proper_precedence(tmp_path: Path, monkeypatch):
    import os

    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()
    repo_key = "AIzaSyRepoRootFallbackKey9876543210"
    (fake_repo / ".env").write_text(f"GEMINI_API_KEY={repo_key}\n", encoding="utf-8")

    # Separate external video project directory with NO local .env
    external_project = tmp_path / "external_videos" / "client_video"
    cdir, _ws = _make_minimal_lint_workspace(external_project, fps=30.0, duration_s=10.0)
    monkeypatch.chdir(external_project)
    monkeypatch.setattr(ar, "_repo_root", lambda: fake_repo)

    # Register undo with monkeypatch so teardown always restores original os.environ state
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    # 1. Fallback loads GEMINI_API_KEY from repo_root/.env when absent from os.environ and project folder
    loaded = ar.load_repo_env_fallback(cdir)
    assert "GEMINI_API_KEY" in loaded
    assert repo_key not in loaded  # never returns secret values
    assert os.environ.get("GEMINI_API_KEY") == repo_key

    # 2. Video project .env takes precedence over repo_root/.env
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    proj_key = "AIzaSyProjectLocalKey1111111111"
    (external_project / ".env").write_text(f"GEMINI_API_KEY={proj_key}\n", encoding="utf-8")
    ar.load_repo_env_fallback(cdir)
    assert os.environ.get("GEMINI_API_KEY") == proj_key

    # 3. Existing os.environ takes precedence over both project .env and repo_root/.env
    os_key = "AIzaSyOsProcessEnvKey2222222222"
    monkeypatch.setenv("GEMINI_API_KEY", os_key)
    loaded_none = ar.load_repo_env_fallback(cdir)
    assert "GEMINI_API_KEY" not in loaded_none
    assert os.environ.get("GEMINI_API_KEY") == os_key

    # 4. route_assets() automatically invokes repo-root fallback when video folder has no .env
    (external_project / ".env").unlink()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    pb.save_production_brief(
        cdir,
        {
            "version": pb.SCHEMA_VERSION,
            "status": pb.STATUS_COMPLETE,
            "created_at": "2026-12-09T00:00:00+00:00",
            "beats": [
                {
                    "beat_id": "beat-01",
                    "timing": {
                        "start_s": 0.0,
                        "end_s": 3.0,
                        "start_frame": 0,
                        "end_frame": 90,
                        "transcript_sync": "مثال",
                    },
                    "meaning": "Key visual scene.",
                    "visual_purpose": "Custom artistic background.",
                    "medium": "Illustrated scene",
                    "composition": "Center weighted.",
                    "speaker_treatment": "Intact.",
                    "assets": [
                        {
                            "name": "repo-env-art",
                            "required": True,
                            "usage": "Custom artistic background",
                            "candidate_source": "gemini_generated",
                        }
                    ],
                    "layering_depth_opacity": "BG -> speaker.",
                    "color_treatment": "Neutral.",
                    "motion_choreography": {
                        "entrance": "Fade",
                        "build": "Scale",
                        "hold": "Hold",
                        "exit": "Out",
                        "easing_dynamics": "Ease",
                    },
                    "sound_cues": "Voice primary.",
                    "transitions": "Cut.",
                    "remotion_constraints": "Local only.",
                    "rejected_shortcuts": ["No generic shapes."],
                    "scene_acceptance_criteria": ["Clear."],
                    "on_screen_text": [],
                    "reference_links": [],
                }
            ],
        },
    )
    monkeypatch.setattr(gemini_client, "is_available", lambda: bool(os.environ.get("GEMINI_API_KEY")))
    doc = ar.route_assets(cdir, allow_gemini=True, materialize=True)
    assert os.environ.get("GEMINI_API_KEY") == repo_key
    assert doc["assets"][0]["selected_tier"] == ar.TIER_GEMINI_GENERATED
    assert doc["assets"][0]["status"] == ar.STATUS_PENDING_APPROVAL
    # Secret must never leak into persisted asset_manifest.json
    assert repo_key not in ar.asset_manifest_path(cdir).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 9. Single-bundle `tools.render_stills()` and `videoedit studio snapshot` CLI
# ---------------------------------------------------------------------------


def test_render_stills_bundles_once_renders_five_stills_and_builds_contact_sheet(tmp_path: Path, monkeypatch):
    from PIL import Image

    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=10.0)
    fake_rt = type(
        "FakeRT",
        (),
        {"remotion_cli": tmp_path / "remotion.cmd", "browser": str(tmp_path / "chrome.exe"), "ready": True},
    )()
    monkeypatch.setattr(tools.runtime_mod, "require_ready", lambda _ws: fake_rt)

    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        recorded_cmds.append(list(cmd))
        sub = cmd[1]
        if sub == "bundle":
            out_idx = cmd.index("--out-dir") + 1
            Path(cmd[out_idx]).mkdir(parents=True, exist_ok=True)
            (Path(cmd[out_idx]) / "index.html").write_text("<html></html>", encoding="utf-8")
        elif sub == "still":
            out_png = Path(cmd[4])
            out_png.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (180, 320), (30, 80, 140)).save(out_png)
        return type("Proc", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(tools.subprocess, "run", fake_run)

    res = tools.render_stills(ws, cdir)
    assert res.out_dir == cdir / "qa" / "snapshots"
    assert len(res.frames) == 5
    assert res.contact_sheet.is_file()
    assert res.contact_sheet.parent == res.out_dir

    # Critical perf invariant: `remotion bundle` called ONCE, `remotion still` called 5 times reusing that bundle dir
    bundle_cmds = [c for c in recorded_cmds if c[1] == "bundle"]
    still_cmds = [c for c in recorded_cmds if c[1] == "still"]
    assert len(bundle_cmds) == 1
    assert len(still_cmds) == 5
    bundle_dir = bundle_cmds[0][bundle_cmds[0].index("--out-dir") + 1]
    assert all(c[2] == bundle_dir for c in still_cmds)


def test_cli_studio_snapshot_supports_manual_frames_override(tmp_path: Path, monkeypatch):
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"stub")
    cdir, _ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=10.0)
    edit_dir = cdir.parent
    (cdir / "manifest.json").write_text(json.dumps({"version": 1}), encoding="utf-8")
    monkeypatch.setattr(studio_cli, "_edit_dir", lambda _v: edit_dir)

    seen: list[dict] = []

    def fake_render_stills(ws_arg, cdir_arg, **kwargs):
        seen.append(kwargs)
        snap_dir = cdir_arg / "qa" / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)
        sheet = snap_dir / "snapshots-sheet.jpg"
        sheet.write_bytes(b"jpg")
        frames_arg = kwargs.get("frames") or [10, 60, 120, 180, 240]
        return tools.SnapshotResult(
            out_dir=snap_dir,
            frames=[(f, round(f / 30.0, 3), snap_dir / f"still-f{f:05d}.png") for f in frames_arg],
            contact_sheet=sheet,
        )

    monkeypatch.setattr(studio_cli.tools, "render_stills", fake_render_stills)

    res = runner.invoke(cli_main.app, ["studio", "snapshot", str(video), "--frames", "0,45,90,150,250", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["ok"] is True
    assert [f["frame"] for f in data["frames"]] == [0, 45, 90, 150, 250]
    assert seen[-1]["frames"] == [0, 45, 90, 150, 250]


