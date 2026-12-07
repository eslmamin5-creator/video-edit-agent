"""Tests for durable reference understanding (Commit A1):
schema validation, offline/local fallback, explicit Gemini opt-in, secret safety,
workspace/lint wiring, and `videoedit studio refs` CLI."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from typer.testing import CliRunner

from tests.conftest import make_transcript, requires_ffmpeg
from video_edit_agent.advanced.refs import RefsInventory
from video_edit_agent.cli import main as cli
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.creative_motion import reference_analysis as ra
from video_edit_agent.creative_motion import tools, workspace
from video_edit_agent.providers import gemini_client

runner = CliRunner()

FAKE_SECRET_KEY = "AIzaSuperSecretReferenceTestKey9876543210"


def _full_analysis_payload() -> dict:
    return {
        "composition": "Centered talking-head frame with generous negative space above shoulders.",
        "speaker_treatment": "Natural handheld framing, speaker remains primary anchor throughout.",
        "environment_behavior": "Warm studio background stays intact except during emphasis beats.",
        "material_language": "Matte editorial paper cards with subtle grain and crisp ink lines.",
        "asset_integration": "Contextual UI callouts anchored beside speaker gesture line.",
        "occlusion_depth": "Soft drop shadows and occasional behind-shoulder headline layering.",
        "masks_opacity": "Gentle feathered alpha masks on callout cards at 92% opacity.",
        "typography": "High-contrast sans headline paired with clean Arabic body copy.",
        "transitions": "Hard cuts on speech phrasing with brief whip-dissolve accents.",
        "motion_grammar": "Fast ease-out entrances, calm hold, minimal exit overshoot.",
        "sound": "Voice clarity first with subtle low-frequency riser on key reveals.",
        "pacing": "Brisk 2-4s beat cadence with deliberate breathing room on punchlines.",
        "density": "Sparse — one visual idea per beat, never crowded.",
        "signature_moves": ["Behind-speaker keyword reveal", "Paper-slip metric card slide"],
        "use_adapt_do_not_use": {
            "use": ["Voice-first pacing and one visual idea per beat"],
            "adapt": ["Editorial paper card materiality adapted to brand palette"],
            "do_not_use": ["Reference logo badges and stock English watermarks"],
        },
        "contradiction_audit": "No conflict with calm brand tone; fast whip cuts toned down.",
    }


def _valid_complete_doc(ref_id: str = "ref-01") -> dict:
    return {
        "version": ra.SCHEMA_VERSION,
        "created_at": "2026-12-07T20:00:00+00:00",
        "references": [
            {
                "ref_id": ref_id,
                "name": "ref_clip.mp4",
                "kind": "video",
                "reference_sha256": "a" * 64,
                "provider": ra.PROVIDER_GEMINI,
                "model": "gemini-2.5-flash",
                "fallback_reason": None,
                "limitations": [],
                "extracted_frames": [
                    {"path": f"refs/analysis_frames/{ref_id}/frame-01.jpg", "time_s": 0.5},
                    {"path": f"refs/analysis_frames/{ref_id}/frame-02.jpg", "time_s": 1.5},
                ],
                "contact_sheet": f"refs/analysis_frames/{ref_id}/sheet.jpg",
                "created_at": "2026-12-07T20:00:00+00:00",
                "status": ra.STATUS_COMPLETE,
                "analysis": _full_analysis_payload(),
            }
        ],
    }


def _fake_frames_and_sheet(video_path: Path, out_dir: Path, *, count: int = 6, prefix: str = "frame", sheet_name: str = "sheet.jpg", **kwargs):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    got: list[tuple[float, Path]] = []
    for i in range(1, min(count, 4) + 1):
        p = out_dir / f"{prefix}-{i:02d}.jpg"
        Image.new("RGB", (32, 32), (10 * i, 50, 120)).save(p)
        got.append((round(i * 0.5, 2), p))
    sheet = out_dir / sheet_name
    Image.new("RGB", (64, 64), (40, 40, 40)).save(sheet)
    return got, sheet


def _stage_lightweight_creative_workspace(tmp_path: Path, *, with_refs: bool = True) -> SimpleNamespace:
    """Builds a minimal valid creative workspace without requiring ffmpeg."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    video = tmp_path / "source.mp4"
    video.write_bytes(b"fake-source-video-bytes")
    edit_dir = tmp_path / "edit"
    cdir = workspace.creative_dir(edit_dir)
    ws = workspace.workspace_dir(edit_dir)
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "public" / "refs").mkdir(parents=True, exist_ok=True)
    (ws / "refs").mkdir(parents=True, exist_ok=True)

    (ws / "package.json").write_text('{"name": "test-ws"}', encoding="utf-8")
    (ws / "src" / "index.ts").write_text("export {};\n", encoding="utf-8")
    (ws / "src" / "Root.tsx").write_text("export const Root = () => null;\n", encoding="utf-8")
    (ws / "public" / "clean.mp4").write_bytes(b"fake-clean-video-bytes")
    (ws / "public" / "meta.json").write_text(
        json.dumps({"fps": 30, "width": 320, "height": 568, "durationInFrames": 60, "duration_s": 2.0}),
        encoding="utf-8",
    )
    (ws / "public" / "transcript.json").write_text(
        json.dumps({"timeline": "clean", "segments": [{"id": "s0", "start": 0.0, "end": 1.5, "text": "hello", "words": []}]}),
        encoding="utf-8",
    )
    (cdir / "brief.md").write_text("USE pacing.\nADAPT palette.\nDO NOT USE watermarks.\n", encoding="utf-8")
    (cdir / "request.txt").write_text("make it dynamic", encoding="utf-8")

    ref_entries: list[dict] = []
    ref_video: Path | None = None
    ref_img: Path | None = None
    if with_refs:
        ref_video = ws / "refs" / "ref-01-style_clip.mp4"
        ref_video.write_bytes(b"synthetic-reference-video-content-01")
        ref_img = ws / "public" / "refs" / "ref-02-look.png"
        Image.new("RGB", (48, 48), (180, 30, 30)).save(ref_img)
        ref_entries = [
            {
                "id": "ref-01",
                "name": "style_clip.mp4",
                "kind": "video",
                "file": "refs/ref-01-style_clip.mp4",
                "sha": workspace.file_sha(ref_video),
            },
            {
                "id": "ref-02",
                "name": "look.png",
                "kind": "image",
                "public": "refs/ref-02-look.png",
                "sha": workspace.file_sha(ref_img),
            },
        ]

    manifest = {
        "creative_motion": {"creative_motion_version": "1", "guidance_digest": "abc"},
        "updated_at": "2026-12-07T20:00:00+00:00",
        "clean": {
            "file": "workspace/public/clean.mp4",
            "sha": workspace.file_sha(ws / "public" / "clean.mp4"),
            "duration_s": 2.0,
            "fps": 30.0,
            "width": 320,
            "height": 568,
            "scoped_version": 1,
            "derived_from": "source.mp4",
        },
        "transcript": {"present": True},
        "references": ref_entries,
        "reference_analysis": {
            "json": ra.ANALYSIS_FILENAME,
            "markdown": ra.SUMMARY_FILENAME,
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
        manifest=manifest,
        ref_video=ref_video,
        ref_img=ref_img,
    )


# ---- 1. Schema validation (all 16 fields + provenance/fallback) -----------------------------------------------


def test_schema_has_all_16_required_fields_and_accepts_valid_complete_doc():
    assert len(ra.ANALYSIS_FIELDS) == 16
    doc = _valid_complete_doc()
    assert ra.validate_reference_analysis(doc, expected_ref_ids=["ref-01"], require_complete=True) == []


def test_validation_rejects_missing_analysis_field():
    doc = _valid_complete_doc()
    del doc["references"][0]["analysis"]["occlusion_depth"]
    issues = ra.validate_reference_analysis(doc, expected_ref_ids=["ref-01"], require_complete=True)
    assert any(i.level == "error" and "occlusion_depth" in i.message for i in issues)


def test_validation_rejects_empty_field_when_status_is_complete():
    doc = _valid_complete_doc()
    doc["references"][0]["analysis"]["motion_grammar"] = ""
    issues = ra.validate_reference_analysis(doc, expected_ref_ids=["ref-01"], require_complete=False)
    assert any(i.level == "error" and i.code == "empty-analysis-field" for i in issues)


def test_validation_rejects_invalid_provider():
    doc = _valid_complete_doc()
    doc["references"][0]["provider"] = "mystery_cloud"
    issues = ra.validate_reference_analysis(doc)
    assert any(i.level == "error" for i in issues)


def test_validation_requires_fallback_reason_on_local_provider():
    doc = _valid_complete_doc()
    doc["references"][0]["provider"] = ra.PROVIDER_LOCAL_FRAMES
    doc["references"][0]["fallback_reason"] = None
    issues = ra.validate_reference_analysis(doc)
    assert any(i.level == "error" and "fallback_reason" in i.message for i in issues)


def test_validation_reports_missing_expected_ref_id():
    doc = _valid_complete_doc(ref_id="ref-01")
    issues = ra.validate_reference_analysis(doc, expected_ref_ids=["ref-01", "ref-02"])
    assert any(i.level == "error" and i.code == "missing-reference" and "ref-02" in i.message for i in issues)


@pytest.mark.parametrize(
    "bad_path",
    ["/etc/passwd/frame.jpg", "C:\\Users\\secret\\frame.jpg", "D:/Projects/private/sheet.jpg", "\\\\server\\share\\x.jpg"],
)
def test_validation_rejects_absolute_paths_in_frames_and_contact_sheet(bad_path):
    doc1 = _valid_complete_doc()
    doc1["references"][0]["extracted_frames"][0]["path"] = bad_path
    issues1 = ra.validate_reference_analysis(doc1)
    assert any(i.level == "error" for i in issues1)

    doc2 = _valid_complete_doc()
    doc2["references"][0]["contact_sheet"] = bad_path
    issues2 = ra.validate_reference_analysis(doc2)
    assert any(i.level == "error" for i in issues2)


def test_validation_handles_pending_status_with_and_without_require_complete():
    doc = _valid_complete_doc()
    entry = doc["references"][0]
    entry["provider"] = ra.PROVIDER_LOCAL_FRAMES
    entry["model"] = None
    entry["fallback_reason"] = "local_default"
    entry["status"] = ra.STATUS_PENDING
    entry["analysis"] = ra.empty_analysis_fields()

    assert ra.validate_reference_analysis(doc, expected_ref_ids=["ref-01"], require_complete=False) == []
    issues = ra.validate_reference_analysis(doc, expected_ref_ids=["ref-01"], require_complete=True)
    assert any(i.level == "error" and i.code == "incomplete-analysis" for i in issues)


# ---- 2. Offline / no-key local path ---------------------------------------------------------------------------


def test_offline_no_key_local_path_writes_json_and_md_without_absolute_paths(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(frames_mod, "frames_and_sheet", _fake_frames_and_sheet)
    env = _stage_lightweight_creative_workspace(tmp_path, with_refs=True)

    doc = ra.prepare_reference_analysis(env.cdir, env.manifest, use_gemini=False, frame_count=4)
    assert doc["version"] == ra.SCHEMA_VERSION
    assert len(doc["references"]) == 2

    vid = next(r for r in doc["references"] if r["ref_id"] == "ref-01")
    img = next(r for r in doc["references"] if r["ref_id"] == "ref-02")

    assert vid["provider"] == ra.PROVIDER_LOCAL_FRAMES
    assert vid["fallback_reason"]
    assert vid["status"] == ra.STATUS_PENDING
    assert vid["reference_sha256"] == ra.compute_sha256(env.ref_video)
    assert len(vid["reference_sha256"]) == 64
    assert len(vid["extracted_frames"]) == 4
    assert vid["contact_sheet"] == "refs/analysis_frames/ref-01/sheet.jpg"
    assert set(vid["analysis"].keys()) == set(ra.ANALYSIS_FIELDS)

    assert img["provider"] == ra.PROVIDER_LOCAL_FRAMES
    assert img["fallback_reason"]
    assert img["reference_sha256"] == ra.compute_sha256(env.ref_img)
    assert img["extracted_frames"] and img["extracted_frames"][0]["path"] == "refs/ref-02-look.png"

    json_file = ra.analysis_json_path(env.cdir)
    md_file = ra.analysis_md_path(env.cdir)
    assert json_file.is_file() and md_file.is_file()

    # No private absolute paths persisted in JSON or Markdown
    raw_json = json_file.read_text(encoding="utf-8")
    raw_md = md_file.read_text(encoding="utf-8")
    for marker in (str(tmp_path), str(env.cdir), str(Path.home())):
        norm_marker = marker.replace("\\", "/")
        assert marker not in raw_json and norm_marker not in raw_json.replace("\\", "/")
        assert marker not in raw_md and norm_marker not in raw_md.replace("\\", "/")

    assert ra.validate_reference_analysis(doc, expected_ref_ids=["ref-01", "ref-02"], require_complete=False) == []


# ---- 3. Explicit opt-in rule (D06 / §7) -----------------------------------------------------------------------


def test_gemini_key_present_without_explicit_opt_in_makes_zero_gemini_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_SECRET_KEY)
    monkeypatch.setattr(frames_mod, "frames_and_sheet", _fake_frames_and_sheet)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)

    calls = {"count": 0}

    def _forbid_call(*args, **kwargs):
        calls["count"] += 1
        raise AssertionError("Gemini analyze_video_segment must not be called when use_gemini=False")

    monkeypatch.setattr(gemini_client, "analyze_video_segment", _forbid_call)
    env = _stage_lightweight_creative_workspace(tmp_path, with_refs=True)

    doc = ra.prepare_reference_analysis(env.cdir, env.manifest, use_gemini=False, frame_count=3)
    assert calls["count"] == 0
    assert all(r["provider"] == ra.PROVIDER_LOCAL_FRAMES for r in doc["references"])
    assert all(r["fallback_reason"] == "local_default" for r in doc["references"])


# ---- 4. Gemini opt-in success ---------------------------------------------------------------------------------


def test_gemini_opt_in_success_populates_complete_analysis_and_preserves_on_rerun(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_SECRET_KEY)
    monkeypatch.setattr(frames_mod, "frames_and_sheet", _fake_frames_and_sheet)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)

    calls = {"count": 0}

    def _fake_analyze(video_path, prompt, model=None):
        calls["count"] += 1
        return "```json\n" + json.dumps(_full_analysis_payload(), ensure_ascii=False) + "\n```"

    monkeypatch.setattr(gemini_client, "analyze_video_segment", _fake_analyze)
    env = _stage_lightweight_creative_workspace(tmp_path, with_refs=True)

    doc = ra.prepare_reference_analysis(env.cdir, env.manifest, use_gemini=True, frame_count=3)
    assert calls["count"] == 1
    vid = next(r for r in doc["references"] if r["ref_id"] == "ref-01")
    assert vid["provider"] == ra.PROVIDER_GEMINI
    assert vid["status"] == ra.STATUS_COMPLETE
    assert vid["fallback_reason"] is None
    assert vid["analysis"]["composition"] == _full_analysis_payload()["composition"]

    # Validate the video entry as complete
    single_doc = {
        "version": doc["version"],
        "created_at": doc["created_at"],
        "references": [vid],
    }
    assert ra.validate_reference_analysis(single_doc, expected_ref_ids=["ref-01"], require_complete=True) == []

    # Re-run with overwrite=False preserves completed entry with matching SHA-256
    doc2 = ra.prepare_reference_analysis(env.cdir, env.manifest, use_gemini=True, frame_count=3, overwrite=False)
    assert calls["count"] == 1
    vid2 = next(r for r in doc2["references"] if r["ref_id"] == "ref-01")
    assert vid2["provider"] == ra.PROVIDER_GEMINI and vid2["status"] == ra.STATUS_COMPLETE


# ---- 5. Gemini failure fallback & secret redaction ------------------------------------------------------------


@pytest.mark.parametrize(
    "mode",
    ["unavailable", "request_error", "malformed_json"],
)
def test_gemini_failures_fall_back_gracefully_and_never_leak_api_key(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_SECRET_KEY)
    monkeypatch.setattr(frames_mod, "frames_and_sheet", _fake_frames_and_sheet)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)

    def _failing_analyze(video_path, prompt, model=None):
        if mode == "unavailable":
            raise gemini_client.GeminiUnavailable(f"Gemini unavailable for {FAKE_SECRET_KEY}")
        if mode == "request_error":
            raise gemini_client.GeminiRequestError(f"403 forbidden with key {FAKE_SECRET_KEY}")
        return f"NOT VALID JSON {{{FAKE_SECRET_KEY}"

    monkeypatch.setattr(gemini_client, "analyze_video_segment", _failing_analyze)
    env = _stage_lightweight_creative_workspace(tmp_path, with_refs=True)

    doc = ra.prepare_reference_analysis(env.cdir, env.manifest, use_gemini=True, frame_count=3)
    vid = next(r for r in doc["references"] if r["ref_id"] == "ref-01")
    assert vid["provider"] == ra.PROVIDER_LOCAL_FRAMES
    assert vid["status"] == ra.STATUS_PENDING
    assert vid["fallback_reason"]
    assert vid["extracted_frames"]

    raw_json = ra.analysis_json_path(env.cdir).read_text(encoding="utf-8")
    raw_md = ra.analysis_md_path(env.cdir).read_text(encoding="utf-8")
    assert FAKE_SECRET_KEY not in raw_json
    assert FAKE_SECRET_KEY not in raw_md
    assert FAKE_SECRET_KEY not in json.dumps(doc)


# ---- 6. tools.lint() integration ------------------------------------------------------------------------------


def test_lint_reference_analysis_missing_pending_malformed_complete_and_no_refs(tmp_path, monkeypatch):
    monkeypatch.setattr(frames_mod, "frames_and_sheet", _fake_frames_and_sheet)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    # (a) Refs exist & reference_analysis.json missing -> warning
    env = _stage_lightweight_creative_workspace(tmp_path / "with_refs", with_refs=True)
    findings = tools.lint(env.cdir)
    missing = [f for f in findings if f.code == "missing-reference-analysis"]
    assert missing and missing[0].level == "warning"
    assert "studio refs" in missing[0].message
    assert not any("score" in f.code or "similar" in f.code for f in findings)

    # (b) Exists with pending_claude_review -> warning reference-analysis-incomplete
    ra.prepare_reference_analysis(env.cdir, env.manifest, use_gemini=False, frame_count=3)
    findings_pending = tools.lint(env.cdir)
    codes_pending = {f.code for f in findings_pending}
    assert "missing-reference-analysis" not in codes_pending
    inc = [f for f in findings_pending if f.code == "reference-analysis-incomplete"]
    assert inc and inc[0].level == "warning"
    assert not any(f.level == "error" and "reference-analysis" in f.code for f in findings_pending)

    # (c) Complete & valid -> no reference-analysis findings
    complete_doc = ra.load_reference_analysis(env.cdir)
    for entry in complete_doc["references"]:
        entry["status"] = ra.STATUS_COMPLETE
        entry["analysis"] = _full_analysis_payload()
    ra.save_reference_analysis(env.cdir, complete_doc)
    findings_ok = tools.lint(env.cdir)
    assert not [f for f in findings_ok if "reference-analysis" in f.code]

    # (d) Malformed schema -> error
    ra.analysis_json_path(env.cdir).write_text("{not valid json", encoding="utf-8")
    findings_bad = tools.lint(env.cdir)
    ref_errors = [f for f in findings_bad if f.level == "error" and f.code.startswith("reference-analysis-")]
    assert ref_errors

    # (e) 0 refs -> quiet (no reference-analysis warnings or errors)
    env_no_refs = _stage_lightweight_creative_workspace(tmp_path / "no_refs", with_refs=False)
    findings_quiet = tools.lint(env_no_refs.cdir)
    assert not [f for f in findings_quiet if "reference-analysis" in f.code]


# ---- 7. CLI `videoedit studio refs` tests ---------------------------------------------------------------------


def test_cli_studio_refs_default_check_json_and_secret_safe_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(frames_mod, "frames_and_sheet", _fake_frames_and_sheet)
    env = _stage_lightweight_creative_workspace(tmp_path, with_refs=True)
    monkeypatch.setattr(studio_cli, "_edit_dir", lambda v: env.edit_dir)

    # --check before running fails (exit 1) and supports --json
    chk_missing = runner.invoke(cli.app, ["studio", "refs", str(env.video), "--check", "--json"])
    assert chk_missing.exit_code == 1, chk_missing.output
    chk_missing_data = json.loads(chk_missing.stdout)
    assert chk_missing_data["ok"] is False
    assert chk_missing_data["present"] is False
    assert chk_missing_data["issues"]

    # Default run (offline, no key)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    res_default = runner.invoke(cli.app, ["studio", "refs", str(env.video)])
    assert res_default.exit_code == 0, res_default.output
    assert "claude_local_frames" in res_default.output
    assert "local_default" in res_default.output
    assert ra.analysis_json_path(env.cdir).is_file()
    assert ra.analysis_md_path(env.cdir).is_file()

    # --check passes for pending when --require-complete is False, fails when True
    chk_ok = runner.invoke(cli.app, ["studio", "refs", str(env.video), "--check"])
    assert chk_ok.exit_code == 0, chk_ok.output

    chk_strict = runner.invoke(cli.app, ["studio", "refs", str(env.video), "--check", "--require-complete", "--json"])
    assert chk_strict.exit_code == 1, chk_strict.output
    strict_data = json.loads(chk_strict.stdout)
    assert strict_data["ok"] is False
    assert any(i["code"] == "incomplete-analysis" for i in strict_data["issues"])

    # --use-gemini fallback with secret in exception MUST NOT leak secret in stdout/stderr/files
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_SECRET_KEY)
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)
    monkeypatch.setattr(
        gemini_client,
        "analyze_video_segment",
        lambda *a, **k: (_ for _ in ()).throw(
            gemini_client.GeminiRequestError(f"upstream error key={FAKE_SECRET_KEY}")
        ),
    )
    res_fb = runner.invoke(cli.app, ["studio", "refs", str(env.video), "--use-gemini", "--overwrite"])
    assert res_fb.exit_code == 0, res_fb.output
    assert FAKE_SECRET_KEY not in res_fb.output
    assert FAKE_SECRET_KEY not in ra.analysis_json_path(env.cdir).read_text(encoding="utf-8")
    assert FAKE_SECRET_KEY not in ra.analysis_md_path(env.cdir).read_text(encoding="utf-8")

    # --json mode for prepare produces pure parseable JSON without leaking key
    res_json = runner.invoke(cli.app, ["studio", "refs", str(env.video), "--use-gemini", "--overwrite", "--json"])
    assert res_json.exit_code == 0, res_json.output
    assert FAKE_SECRET_KEY not in res_json.stdout
    parsed = json.loads(res_json.stdout)
    assert parsed["reference_count"] == 2
    assert len(parsed["references"]) == 2
    assert parsed["references"][0]["provider"] == ra.PROVIDER_LOCAL_FRAMES


# ---- 8. Workspace integration (real build_workspace + real ffmpeg when available) -----------------------------


def _make_clip(path: Path, color: str = "green", d: float = 2.0) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x568:d={d}:r=30",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", str(path),
        ],
        capture_output=True, check=True, timeout=60,
    )
    return path


@requires_ffmpeg
def test_workspace_manifest_and_instructions_wire_reference_analysis(tmp_path, sample_video):
    root = tmp_path / "proj"
    refs_dir = root / "refs"
    refs_dir.mkdir(parents=True)
    ref_video = _make_clip(refs_dir / "ref_style.mp4", "green", d=2.0)
    refs = RefsInventory(folder=refs_dir, folders=[refs_dir], videos=[ref_video])
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    edl = EDL(
        version=1, fps=30.0, width=320, height=568,
        clips=[EDLClip(source_file=str(sample_video), source_in=0.0, source_out=2.0, timeline_in=0.0, timeline_out=2.0)],
    )
    manifest = workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=sample_video,
        edl=edl,
        transcript=make_transcript([("يا جماعة", 0.0, 1.0)]),
        request="اعمل مونتاج",
        refs=refs,
        scoped_version=1,
    )

    ra_meta = manifest["reference_analysis"]
    assert ra_meta == {
        "json": "reference_analysis.json",
        "markdown": "reference_analysis.md",
        "present": False,
    }
    raw_manifest = json.dumps(manifest)
    for marker in (str(root), str(edit_dir), str(tmp_path), str(Path.home())):
        assert marker not in raw_manifest and marker.replace("\\", "/") not in raw_manifest.replace("\\", "/")

    instr = (workspace.workspace_dir(edit_dir) / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "../reference_analysis.json" in instr
    assert "../reference_analysis.md" in instr
    assert "videoedit studio refs <video> [--use-gemini]" in instr

    # Run real ffmpeg frame extraction via prepare_reference_analysis
    cdir = workspace.creative_dir(edit_dir)
    doc = ra.prepare_reference_analysis(cdir, manifest, use_gemini=False, frame_count=4)
    assert len(doc["references"]) == 1
    entry = doc["references"][0]
    assert entry["provider"] == ra.PROVIDER_LOCAL_FRAMES
    assert len(entry["extracted_frames"]) == 4
    assert (workspace.workspace_dir(edit_dir) / "public" / entry["contact_sheet"]).is_file()
