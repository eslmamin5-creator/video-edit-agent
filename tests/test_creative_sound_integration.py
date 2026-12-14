"""Creative-motion sound staging and voice-clarity guard integration tests."""
from __future__ import annotations

import json
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

from tests.conftest import make_transcript, requires_ffmpeg
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.creative_motion import audio_check, tools, workspace
from video_edit_agent.sound.registry import SFX_DIR_ENV


def _write_wav(path: Path, *, payload: bytes | None = None, seconds: float = 0.3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        if payload is not None:
            w.writeframes(payload)
        else:
            w.writeframes(b"\x00\x00" * int(8000 * seconds))
    return path


def _edl(video: Path, duration: float = 1.5) -> EDL:
    return EDL(
        version=1,
        fps=30.0,
        width=320,
        height=568,
        clips=[
            EDLClip(
                source_file=str(video),
                source_in=0.0,
                source_out=duration,
                timeline_in=0.0,
                timeline_out=duration,
            )
        ],
    )


def _make_tone_video(path: Path, *, amplitude: float | None, duration: float = 1.5, color: str = "blue") -> Path:
    """Create a synthetic MP4 with a sine tone at `amplitude` (or digital silence if None)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if amplitude is None:
        audio_src = f"anullsrc=r=16000:cl=mono:d={duration}"
    else:
        audio_src = f"aevalsrc={amplitude}*sin(2*PI*440*t):s=16000:d={duration}"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=320x568:d={duration}:r=30",
            "-f",
            "lavfi",
            "-i",
            audio_src,
            "-shortest",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(path),
        ],
        capture_output=True,
        check=True,
        timeout=60,
    )
    return path


@requires_ffmpeg
def test_default_empty_registry_stages_no_audio_and_succeeds(tmp_path, sample_video, monkeypatch):
    monkeypatch.delenv(SFX_DIR_ENV, raising=False)
    monkeypatch.delenv(workspace.USER_SFX_DIR_ENV, raising=False)
    root = tmp_path / "proj"
    root.mkdir()
    empty_sfx = tmp_path / "empty_sfx"
    empty_sfx.mkdir()
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    transcript = make_transcript([("أهلا بيكم", 0.0, 1.5)])

    manifest = workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=sample_video,
        edl=_edl(sample_video, 2.0),
        transcript=transcript,
        request="keep audio clean",
        sfx_dir=empty_sfx,
    )

    ws = workspace.workspace_dir(edit_dir)
    assert manifest["audio"] == []
    assert not (ws / "public" / "sfx").exists()
    persisted = json.loads(workspace.manifest_path(edit_dir).read_text(encoding="utf-8"))
    assert persisted["audio"] == []


@requires_ffmpeg
def test_licensed_sfx_pack_staging_skips_unlicensed_and_holds_no_private_paths(tmp_path, sample_video):
    root = tmp_path / "proj"
    root.mkdir()
    sfx_dir = tmp_path / "sfx_pack"
    sfx_dir.mkdir()
    _write_wav(sfx_dir / "whoosh_licensed.wav", payload=b"\x01\x00" * 400)
    _write_wav(sfx_dir / "whoosh_unlicensed.wav", payload=b"\x02\x00" * 400)
    _write_wav(sfx_dir / "missing_ignored.wav", payload=b"\x03\x00" * 400)
    (sfx_dir / "missing_ignored.wav").unlink()
    (sfx_dir / "registry.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "id": "whoosh_ok",
                        "category": "soft_whoosh",
                        "file": "whoosh_licensed.wav",
                        "duration_s": 0.4,
                        "license": "CC0-1.0",
                    },
                    {
                        "id": "whoosh_unlicensed",
                        "category": "soft_whoosh",
                        "file": "whoosh_unlicensed.wav",
                        "duration_s": 0.4,
                        "license": None,
                    },
                    {
                        "id": "whoosh_blank_license",
                        "category": "soft_whoosh",
                        "file": "whoosh_unlicensed.wav",
                        "duration_s": 0.4,
                        "license": "   ",
                    },
                    {
                        "id": "whoosh_missing",
                        "category": "soft_whoosh",
                        "file": "missing_ignored.wav",
                        "duration_s": 0.4,
                        "license": "CC0-1.0",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    manifest = workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=sample_video,
        edl=_edl(sample_video, 2.0),
        transcript=make_transcript([("كلام تجريبي", 0.0, 1.5)]),
        request="add subtle transition sound",
        sfx_dir=sfx_dir,
    )

    ws = workspace.workspace_dir(edit_dir)
    audio_entries = manifest["audio"]
    assert len(audio_entries) == 1
    entry = audio_entries[0]
    assert entry["registry_id"] == "whoosh_ok"
    assert entry["source"] == "licensed_sfx_pack"
    assert entry["license"] == "CC0-1.0"
    assert entry["public"] == "sfx/whoosh_licensed.wav"
    assert entry["name"] == "whoosh_licensed.wav"
    assert entry["sha"]
    assert entry["category"] == "soft_whoosh"

    assert (ws / "public" / "sfx" / "whoosh_licensed.wav").is_file()
    assert not (ws / "public" / "sfx" / "whoosh_unlicensed.wav").exists()

    manifest_text = workspace.manifest_path(edit_dir).read_text(encoding="utf-8")
    instr_text = (ws / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "sfx/whoosh_licensed.wav" in instr_text
    assert "CC0-1.0" in instr_text
    for marker in (str(tmp_path), str(root), str(edit_dir), str(sfx_dir), str(Path.home())):
        for text in (manifest_text, instr_text):
            assert marker not in text
            assert marker.replace("\\", "/") not in text.replace("\\", "/")


def test_user_and_brand_audio_staging_dedup_collision_and_asset_manifest(tmp_path):
    root = tmp_path / "proj"
    ws = tmp_path / "edit" / "creative" / "workspace"
    cdir = ws.parent
    cdir.mkdir(parents=True)
    ws.mkdir(parents=True)

    # Pre-existing asset_manifest.json with existing visual assets & metadata preserved
    asset_manifest_file = cdir / "asset_manifest.json"
    asset_manifest_file.write_text(
        json.dumps({"version": 1, "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00", "assets": [{"asset_id": "a1"}]}),
        encoding="utf-8",
    )

    explicit_user = _write_wav(tmp_path / "explicit" / "hit.wav", payload=b"\x10\x00" * 300)
    proj_audio = _write_wav(root / "audio" / "bed.mp3", payload=b"\x11\x00" * 300)
    # Duplicate content of explicit_user inside project_root/sfx -> must be deduplicated
    _write_wav(root / "sfx" / "hit_dup.wav", payload=b"\x10\x00" * 300)
    # Hidden & skipped output dirs -> must never be staged
    _write_wav(root / "sfx" / ".hidden.wav", payload=b"\x12\x00" * 300)
    _write_wav(root / "sfx" / "edit" / "ignored.wav", payload=b"\x13\x00" * 300)

    brand_dir = root / "brand"
    # Same filename 'hit.wav' as explicit_user but different bytes -> collision disambiguation
    _write_wav(brand_dir / "audio" / "hit.wav", payload=b"\x20\x00" * 300)
    # Brand SFX pack with one licensed entry, one unlicensed entry (must NOT fall back to brand_audio), and one loose SFX
    _write_wav(brand_dir / "sfx" / "pack_ok.wav", payload=b"\x21\x00" * 300)
    _write_wav(brand_dir / "sfx" / "pack_nolic.wav", payload=b"\x22\x00" * 300)
    _write_wav(brand_dir / "sfx" / "loose_brand.wav", payload=b"\x23\x00" * 300)
    (brand_dir / "sfx" / "registry.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "id": "brand_ok",
                        "category": "impact_soft",
                        "file": "pack_ok.wav",
                        "duration_s": 0.3,
                        "license": "Brand-Owned",
                    },
                    {
                        "id": "brand_nolic",
                        "category": "impact_soft",
                        "file": "pack_nolic.wav",
                        "duration_s": 0.3,
                        "license": None,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    empty_sfx_dir = tmp_path / "empty_sfx"
    empty_sfx_dir.mkdir()
    entries = workspace.stage_audio_assets(
        ws,
        creative_dir=cdir,
        sfx_dir=empty_sfx_dir,
        brand_folder=brand_dir,
        user_audio_files=[explicit_user],
        project_root=root,
        record_in_asset_manifest=True,
    )

    assert proj_audio.is_file()
    public_paths = [e["public"] for e in entries]
    assert len(public_paths) == len(set(public_paths)) == 5
    by_pub = {e["public"]: e for e in entries}

    assert by_pub["sfx/hit.wav"]["source"] == "user_audio"
    assert by_pub["sfx/hit.wav"]["license"] == "user_supplied"
    assert by_pub["sfx/bed.mp3"]["source"] == "user_audio"
    assert by_pub["sfx/hit_2.wav"]["source"] == "brand_audio"
    assert by_pub["sfx/hit_2.wav"]["license"] == "brand_owned"
    assert by_pub["sfx/loose_brand.wav"]["source"] == "brand_audio"
    assert by_pub["sfx/pack_ok.wav"]["source"] == "brand_sfx_pack"
    assert by_pub["sfx/pack_ok.wav"]["license"] == "Brand-Owned"
    assert by_pub["sfx/pack_ok.wav"]["registry_id"] == "brand_ok"

    assert not (ws / "public" / "sfx" / "hit_dup.wav").exists()
    assert not (ws / "public" / "sfx" / ".hidden.wav").exists()
    assert not (ws / "public" / "sfx" / "ignored.wav").exists()
    assert not (ws / "public" / "sfx" / "pack_nolic.wav").exists()

    for e in entries:
        assert (ws / "public" / e["public"]).is_file()

    updated_manifest = json.loads(asset_manifest_file.read_text(encoding="utf-8"))
    assert updated_manifest["assets"] == [{"asset_id": "a1"}]
    assert updated_manifest["audio_assets"] == entries
    raw_asset_manifest = asset_manifest_file.read_text(encoding="utf-8")
    assert str(tmp_path) not in raw_asset_manifest
    assert str(tmp_path).replace("\\", "/") not in raw_asset_manifest.replace("\\", "/")


@requires_ffmpeg
def test_build_workspace_accepts_audio_assets_and_brand_folder(tmp_path, sample_video):
    root = tmp_path / "proj"
    brand_dir = root / "brand"
    _write_wav(brand_dir / "audio" / "stinger.wav", payload=b"\x30\x00" * 200)
    extra_user = _write_wav(tmp_path / "user_cue.wav", payload=b"\x31\x00" * 200)
    brand_source = SimpleNamespace(
        source="folder",
        status="ready",
        notes=[],
        blocked=False,
        folder=brand_dir,
        brand=SimpleNamespace(name="TestBrand", fonts_dir=None, model_dump=lambda mode="json": {"name": "TestBrand"}),
    )
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    empty_sfx = tmp_path / "empty_sfx"
    empty_sfx.mkdir()

    manifest = workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=sample_video,
        edl=_edl(sample_video, 2.0),
        transcript=make_transcript([("تجربة صوت", 0.0, 1.5)]),
        request="use brand stinger",
        brand_source=brand_source,
        audio_assets=[extra_user],
        sfx_dir=empty_sfx,
    )

    assert len(manifest["audio"]) == 2
    assert {e["source"] for e in manifest["audio"]} == {"user_audio", "brand_audio"}


@requires_ffmpeg
def test_voice_clarity_balanced_speech_passes(tmp_path):
    clean = _make_tone_video(tmp_path / "clean.mp4", amplitude=0.1585, duration=1.5)  # ~ -16 dBFS peak
    render = _make_tone_video(tmp_path / "render.mp4", amplitude=0.1585, duration=1.5, color="green")

    res = audio_check.check_render_audio(render, clean)
    assert res.ok is True
    assert res.voice_clarity_ok is True
    assert res.warnings == []
    assert res.render_metrics is not None
    assert res.reference_metrics is not None
    assert res.render_metrics.max_volume_dbfs is not None
    as_dict = res.as_dict()
    assert as_dict["voice_clarity_ok"] is True
    assert isinstance(as_dict["render_metrics"], dict)


@requires_ffmpeg
def test_voice_clarity_detects_clipping_render(tmp_path):
    clean = _make_tone_video(tmp_path / "clean.mp4", amplitude=0.1585, duration=1.5)
    # Amplitude 1.0 peaks at ~0.0 dBFS (>= -0.3 dBFS clipping threshold)
    clipping = _make_tone_video(tmp_path / "clipping.mp4", amplitude=1.0, duration=1.5, color="red")

    res = audio_check.check_render_audio(clipping, clean)
    assert res.ok is True  # presence/duration checks pass
    assert res.voice_clarity_ok is False
    assert any("clipping" in w.lower() or "dbfs" in w.lower() for w in res.warnings)


@requires_ffmpeg
def test_voice_clarity_detects_overpowered_sfx_mix(tmp_path):
    # Clean speech around -22 dBFS peak; render mixed/overpowered at -6 dBFS peak (delta >> 4.5 dB, below clipping)
    clean = _make_tone_video(tmp_path / "clean.mp4", amplitude=0.0794, duration=1.5)
    overpowered = _make_tone_video(tmp_path / "overpowered.mp4", amplitude=0.501, duration=1.5, color="yellow")

    res = audio_check.check_render_audio(overpowered, clean)
    assert res.ok is True
    assert res.voice_clarity_ok is False
    assert any("overpower" in w.lower() or "speech" in w.lower() for w in res.warnings)


@requires_ffmpeg
def test_voice_clarity_respects_intentional_silence_and_documented_brief_silence(tmp_path):
    clean = _make_tone_video(tmp_path / "clean.mp4", amplitude=0.1585, duration=1.5)
    silent_audio = _make_tone_video(tmp_path / "silent_audio.mp4", amplitude=None, duration=1.5, color="black")

    # Undocumented effective silence while clean video has speech -> flagged by clarity guard
    undoc_dir = tmp_path / "c_undoc"
    undoc_dir.mkdir()
    res_undoc = audio_check.check_render_audio(silent_audio, clean, creative_dir=undoc_dir)
    assert res_undoc.ok is True
    assert res_undoc.voice_clarity_ok is False
    assert any("silent" in w.lower() or "muted" in w.lower() for w in res_undoc.warnings)

    # 1. allow_silent=True
    res_allow = audio_check.check_render_audio(silent_audio, clean, allow_silent=True)
    assert res_allow.ok is True
    assert res_allow.voice_clarity_ok is True
    assert res_allow.warnings == []

    # 2. set_intentionally_silent(cdir, True)
    cdir_intent = tmp_path / "c_intent"
    audio_check.set_intentionally_silent(cdir_intent, True, "visual pause beat")
    res_intent = audio_check.check_render_audio(silent_audio, clean, creative_dir=cdir_intent)
    assert res_intent.ok is True
    assert res_intent.voice_clarity_ok is True
    assert res_intent.warnings == []

    # 3. Documented silence in production_brief.md
    cdir_md = tmp_path / "c_md"
    cdir_md.mkdir()
    (cdir_md / "production_brief.md").write_text("## Beat 1\n- Sound Cues: intentional silence for emphasis\n", encoding="utf-8")
    assert audio_check.has_documented_silence_intent(cdir_md) is True
    res_md = audio_check.check_render_audio(silent_audio, clean, creative_dir=cdir_md)
    assert res_md.ok is True
    assert res_md.voice_clarity_ok is True
    assert res_md.warnings == []

    # 4. Documented silence in production_brief.json (Arabic or English)
    cdir_json = tmp_path / "c_json"
    cdir_json.mkdir()
    (cdir_json / "production_brief.json").write_text(
        json.dumps({"beats": [{"beat_id": "b1", "sound_cues": "صمت مقصود للتركيز"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert audio_check.has_documented_silence_intent(cdir_json) is True
    res_json = audio_check.check_render_audio(silent_audio, clean, creative_dir=cdir_json)
    assert res_json.ok is True
    assert res_json.voice_clarity_ok is True
    assert res_json.warnings == []


def test_measure_audio_levels_graceful_fallback_on_missing_or_corrupt_file(tmp_path):
    missing = audio_check.measure_audio_levels(tmp_path / "nope.mp4")
    assert missing == audio_check.AudioMetrics()
    corrupt = tmp_path / "bad.mp4"
    corrupt.write_bytes(b"not a media file")
    assert audio_check.measure_audio_levels(corrupt) == audio_check.AudioMetrics()


@requires_ffmpeg
def test_lint_secondary_audio_and_volume_checks(tmp_path, sample_video):
    root = tmp_path / "proj"
    root.mkdir()
    whoosh = _write_wav(tmp_path / "inputs" / "whoosh.wav", payload=b"\x01\x00" * 200)
    bed = _write_wav(tmp_path / "inputs" / "bed.wav", payload=b"\x02\x00" * 200)
    empty_sfx = tmp_path / "empty_sfx"
    empty_sfx.mkdir()

    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=sample_video,
        edl=_edl(sample_video, 2.0),
        transcript=make_transcript([("كلام تجريبي", 0.0, 1.5)]),
        request="subtle whoosh and bed",
        audio_assets=[whoosh, bed],
        sfx_dir=empty_sfx,
    )
    cdir = workspace.creative_dir(edit_dir)
    ws = workspace.workspace_dir(edit_dir)
    main_tsx = ws / "src" / "Main.tsx"

    # 1. Valid secondary <Audio> + dynamic arrow volume={(f) => 0.15} + primary clean.mp4 <Audio>
    main_tsx.write_text(
        'import {Audio, Html5Audio, OffthreadVideo, staticFile} from "remotion";\n'
        "export const Main = () => (\n"
        "  <>\n"
        '    <OffthreadVideo src={staticFile("clean.mp4")} muted />\n'
        '    <Audio src={staticFile("clean.mp4")} />\n'
        '    <Audio src={staticFile("sfx/whoosh.wav")} volume={0.3} />\n'
        '    <Html5Audio src={staticFile("sfx/bed.wav")} volume={(f) => 0.15} />\n'
        "  </>\n"
        ");\n",
        encoding="utf-8",
    )
    codes_valid = {f.code for f in tools.lint(cdir)}
    assert "undocumented-secondary-audio" not in codes_valid
    assert "secondary-audio-missing-volume" not in codes_valid
    assert "missing-asset" not in codes_valid
    assert "remote-audio-source" not in codes_valid
    assert "no-audible-source" not in codes_valid

    # 2. Undocumented secondary <Audio> missing volume & missing file
    main_tsx.write_text(
        'import {Audio, OffthreadVideo, staticFile} from "remotion";\n'
        "export const Main = () => (\n"
        "  <>\n"
        '    <OffthreadVideo src={staticFile("clean.mp4")} muted />\n'
        '    <Audio src={staticFile("clean.mp4")} />\n'
        '    <Audio src={staticFile("sfx/mystery.wav")} />\n'
        "  </>\n"
        ");\n",
        encoding="utf-8",
    )
    codes_missing = {f.code for f in tools.lint(cdir)}
    assert "secondary-audio-missing-volume" in codes_missing
    assert "undocumented-secondary-audio" in codes_missing
    assert "missing-asset" in codes_missing

    # 3. Remote <Audio> URL emits remote-audio-source error
    main_tsx.write_text(
        'import {Audio, OffthreadVideo, staticFile} from "remotion";\n'
        "export const Main = () => (\n"
        "  <>\n"
        '    <OffthreadVideo src={staticFile("clean.mp4")} muted />\n'
        '    <Audio src={staticFile("clean.mp4")} />\n'
        '    <Audio src="https://example.com/sound.mp3" volume={0.2} />\n'
        "  </>\n"
        ");\n",
        encoding="utf-8",
    )
    remote_findings = [f for f in tools.lint(cdir) if f.code == "remote-audio-source"]
    assert remote_findings and remote_findings[0].level == "error"


def test_stage_audio_assets_scans_extended_case_insensitive_folders_and_builds_inventory(tmp_path):
    root = tmp_path / "proj"
    ws = tmp_path / "edit" / "creative" / "workspace"
    cdir = ws.parent
    cdir.mkdir(parents=True)
    ws.mkdir(parents=True)

    _write_wav(root / "Sound Effect" / "whoosh_fast.wav", payload=b"\x01\x00" * 100)
    _write_wav(root / "Sound Effects" / "ui_pop_click.wav", payload=b"\x02\x00" * 100)
    _write_wav(root / "sound_effects" / "slide_pass.wav", payload=b"\x03\x00" * 100)
    _write_wav(root / "Music" / "chill_lofi.mp3", payload=b"\x04\x00" * 100)
    _write_wav(root / "BGM" / "ambient_pad.wav", payload=b"\x05\x00" * 100)

    empty_sfx = tmp_path / "empty_sfx"
    empty_sfx.mkdir()
    entries = workspace.stage_audio_assets(
        ws,
        creative_dir=cdir,
        sfx_dir=empty_sfx,
        project_root=root,
    )
    staged_names = {e["name"] for e in entries}
    assert staged_names == {
        "whoosh_fast.wav",
        "ui_pop_click.wav",
        "slide_pass.wav",
        "chill_lofi.mp3",
        "ambient_pad.wav",
    }

    inv = workspace.build_audio_inventory(entries)
    assert inv["total_files"] == 5
    assert "whoosh_transition" in inv["present_categories"]
    assert "ui_click_pop" in inv["present_categories"]
    assert "bg_music" in inv["present_categories"]
    assert "sub_bass_impact" in inv["missing_core_categories"]
    assert "sub_bass_impact" in inv["missing_notice"]


def test_discover_project_and_videoedit_open_report_audio_count(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from video_edit_agent.cli import main as cli_main
    from video_edit_agent.product import home
    from video_edit_agent.product.discovery import discover_project

    proj = tmp_path / "video_proj"
    proj.mkdir()
    (proj / "talk.mp4").write_bytes(b"fake-video")
    _write_wav(proj / "Sound Effects" / "whoosh.wav", payload=b"\x01\x00" * 80)
    _write_wav(proj / "music" / "theme.mp3", payload=b"\x02\x00" * 80)
    _write_wav(proj / "bgm" / "bed.wav", payload=b"\x03\x00" * 80)

    inv = discover_project(proj)
    assert len(inv.audio) == 3

    monkeypatch.setattr(home, "remember_project", lambda *_a, **_k: None)
    runner = CliRunner()
    res = runner.invoke(cli_main.app, ["open", str(proj)])
    assert res.exit_code == 0, res.output
    assert "3 audio/SFX file(s)" in res.output


@requires_ffmpeg
def test_check_render_audio_respects_outro_tail_s_tolerance(tmp_path):
    clean = _make_tone_video(tmp_path / "clean.mp4", amplitude=0.15, duration=2.0)
    # Render has 3.8s video with 2.0s speech audio (1.8s outro tail)
    render_tail = tmp_path / "render_tail.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x568:d=3.8:r=30",
            "-f", "lavfi", "-i", "aevalsrc=0.15*sin(2*PI*440*t):s=16000:d=2.0",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac",
            str(render_tail),
        ],
        capture_output=True,
        check=True,
        timeout=60,
    )

    # Without outro_tail_s -> fails (speech stops early relative to 3.8s video)
    without_tail = audio_check.check_render_audio(render_tail, clean, check_clarity=False)
    assert without_tail.ok is False

    # With outro_tail_s=2.0 -> passes cleanly
    with_tail = audio_check.check_render_audio(render_tail, clean, outro_tail_s=2.0, check_clarity=False)
    assert with_tail.ok is True

    # Reading outro_tail_s automatically from creative_dir/production_brief.json
    cdir = tmp_path / "creative"
    cdir.mkdir()
    (cdir / "production_brief.json").write_text(json.dumps({"outro_tail_s": 2.0}), encoding="utf-8")
    from_brief = audio_check.check_render_audio(render_tail, clean, creative_dir=cdir, check_clarity=False)
    assert from_brief.ok is True
