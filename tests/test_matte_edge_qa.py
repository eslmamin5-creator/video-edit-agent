"""Matte edge QA sheet and sample_fps normalization tests (Commit A5)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from typer.testing import CliRunner

from tests.conftest import requires_ffmpeg
from video_edit_agent.cli import main as cli
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.core.media import run
from video_edit_agent.creative_motion import runtime as runtime_mod
from video_edit_agent.creative_motion import tools as studio_tools
from video_edit_agent.subject.compositor import (
    MatteEdgeQAResult,
    build_matte_edge_qa_sheet,
    composite_matte_qa_row,
    load_subject_clip,
    plan_behind_subject_overlay,
    render_subject_cutout,
)
from video_edit_agent.subject.detect import SubjectDetectionUnavailable
from video_edit_agent.subject.segment import (
    DEFAULT_SAMPLE_FPS,
    SegmentedClip,
    resolve_sample_fps,
    segment_clip,
)


def test_resolve_sample_fps_defaults_and_valid_values():
    assert resolve_sample_fps() == DEFAULT_SAMPLE_FPS == 6.0
    assert resolve_sample_fps(None) == 6.0
    assert resolve_sample_fps(12.0) == 12.0
    assert resolve_sample_fps(15) == 15.0


@pytest.mark.parametrize(
    "bad_fps",
    [0, 0.0, -2, -0.5, float("nan"), float("inf"), float("-inf"), True, False, "bad"],
)
def test_resolve_sample_fps_rejects_invalid_values(bad_fps):
    with pytest.raises(ValueError, match="sample_fps must be a positive finite number"):
        resolve_sample_fps(bad_fps)


@requires_ffmpeg
def test_custom_and_default_sample_fps_cache_paths_and_backcompat(sample_video: Path, tmp_path: Path, monkeypatch):
    import video_edit_agent.subject.compositor as compositor_module

    seen_fps: list[float] = []

    def fake_segment_clip(source_path: Path, start: float, end: float, sample_fps: float | None = DEFAULT_SAMPLE_FPS):
        fps = resolve_sample_fps(sample_fps)
        seen_fps.append(fps)
        mask = np.ones((568, 320), dtype=np.float32)
        return SegmentedClip(
            source_path=str(source_path),
            fps_sampled=fps,
            frame_times=[0.0, 0.5, 1.0],
            masks=[mask, mask, mask],
        )

    monkeypatch.setattr(compositor_module, "segment_clip", fake_segment_clip)

    mask_cache_dir = tmp_path / "mask_cache"
    plan_omitted = plan_behind_subject_overlay(sample_video, 0.0, 1.0, mask_cache_dir)
    plan_none = plan_behind_subject_overlay(sample_video, 0.0, 1.0, mask_cache_dir, sample_fps=None)
    plan_custom = plan_behind_subject_overlay(sample_video, 0.0, 1.0, mask_cache_dir, sample_fps=12.0)

    assert plan_omitted.behind_subject is True
    assert plan_none.behind_subject is True
    assert plan_custom.behind_subject is True
    assert plan_omitted.mask_frames_path == plan_none.mask_frames_path
    assert plan_custom.mask_frames_path != plan_omitted.mask_frames_path
    assert seen_fps == [6.0, 12.0]  # plan_none hit the 6.0 cache written by plan_omitted

    cutout_cache_dir = tmp_path / "cutout_cache"
    cutout_omitted = render_subject_cutout(sample_video, 0.0, 1.0, cutout_cache_dir, output_fps=10.0)
    cutout_none = render_subject_cutout(sample_video, 0.0, 1.0, cutout_cache_dir, sample_fps=None, output_fps=10.0)
    cutout_custom = render_subject_cutout(sample_video, 0.0, 1.0, cutout_cache_dir, sample_fps=12.0, output_fps=10.0)

    assert cutout_omitted is not None and cutout_omitted.exists()
    assert cutout_none == cutout_omitted
    assert cutout_custom is not None and cutout_custom.exists()
    assert cutout_custom != cutout_omitted

    with pytest.raises(ValueError, match="sample_fps"):
        plan_behind_subject_overlay(sample_video, 0.0, 1.0, mask_cache_dir, sample_fps=0.0)
    with pytest.raises(ValueError, match="sample_fps"):
        load_subject_clip(sample_video, 0.0, 1.0, mask_cache_dir, sample_fps=-1.0)
    with pytest.raises(ValueError, match="sample_fps"):
        render_subject_cutout(sample_video, 0.0, 1.0, cutout_cache_dir, sample_fps=True)


def test_mediapipe_unavailable_degrades_gracefully(tmp_path: Path, monkeypatch):
    import video_edit_agent.subject.detect as detect_module
    import video_edit_agent.subject.segment as segment_module

    monkeypatch.setattr(detect_module, "is_available", lambda: False)
    monkeypatch.setattr(
        segment_module,
        "_extract_sampled_frames",
        lambda *_a, **_kw: [(0.0, np.zeros((32, 32, 3), dtype=np.uint8))],
    )

    fake_source = tmp_path / "clip.mp4"
    fake_source.write_bytes(b"stub")

    with pytest.raises(SubjectDetectionUnavailable):
        segment_clip(fake_source, 0.0, 1.0, sample_fps=None)

    plan = plan_behind_subject_overlay(fake_source, 0.0, 1.0, tmp_path / "mask_cache")
    assert plan.behind_subject is False
    assert plan.mask_frames_path is None
    assert plan.reason

    cutout = render_subject_cutout(fake_source, 0.0, 1.0, tmp_path / "cutout_cache")
    assert cutout is None


def test_composite_matte_qa_row_pixel_accuracy():
    size = 128
    checker_size = 16
    source_rgb = np.full((size, size, 3), (30, 80, 190), dtype=np.uint8)
    source_rgb[64:, 64:] = (200, 150, 90)

    matte_rgba = np.zeros((size, size, 4), dtype=np.uint8)
    # Bottom-left: alpha = 0 (background only)
    matte_rgba[64:, :64, :3] = (255, 255, 255)
    matte_rgba[64:, :64, 3] = 0
    # Bottom-right: alpha = 255 (opaque foreground)
    fg_opaque = np.array([10, 200, 50], dtype=np.uint8)
    matte_rgba[64:, 64:, :3] = fg_opaque
    matte_rgba[64:, 64:, 3] = 255
    # Middle-right band: alpha = 128 (semi-transparent edge)
    fg_semi = np.array([100, 200, 20], dtype=np.uint8)
    matte_rgba[40:64, 64:, :3] = fg_semi
    matte_rgba[40:64, 64:, 3] = 128

    row = composite_matte_qa_row(
        source_rgb,
        matte_rgba,
        label="t=0.50s",
        thumb_width=size,
        checker_size=checker_size,
        magenta_rgb=(255, 0, 255),
    )
    assert row.mode == "RGB"
    assert row.size == (size * 3, size)

    arr = np.array(row)
    p1 = arr[:, :size]
    p2 = arr[:, size : 2 * size]
    p3 = arr[:, 2 * size :]

    # Panel 1 matches original source (below the top-left label pill)
    assert np.array_equal(p1[40:, :], source_rgb[40:, :])

    # Alpha=0 region: checkerboard 220/60 in panel 2, exact magenta (255, 0, 255) in panel 3
    # (64, 0) -> (64//16 + 0//16) % 2 == 0 -> 220; (64, 16) -> (4 + 1) % 2 == 1 -> 60
    assert tuple(p2[64, 0]) == (220, 220, 220)
    assert tuple(p2[79, 15]) == (220, 220, 220)
    assert tuple(p2[64, 16]) == (60, 60, 60)
    assert tuple(p2[80, 0]) == (60, 60, 60)
    assert np.all(p3[64:, :64] == np.array([255, 0, 255], dtype=np.uint8))

    # Alpha=255 region: exact foreground RGB in panels 2 and 3
    assert np.all(p2[64:, 64:] == fg_opaque)
    assert np.all(p3[64:, 64:] == fg_opaque)

    # Semi-transparent edge (alpha=128): blends cleanly with checkerboard and magenta
    alpha_f = 128.0 / 255.0
    # At (y=48, x=64): (48//16 + 64//16) = 3 + 4 = 7 -> dark checker (60)
    expected_checker_dark = np.rint(fg_semi * alpha_f + np.array([60.0, 60.0, 60.0]) * (1.0 - alpha_f))
    # At (y=48, x=80): (48//16 + 80//16) = 3 + 5 = 8 -> light checker (220)
    expected_checker_light = np.rint(fg_semi * alpha_f + np.array([220.0, 220.0, 220.0]) * (1.0 - alpha_f))
    expected_magenta = np.rint(fg_semi * alpha_f + np.array([255.0, 0.0, 255.0]) * (1.0 - alpha_f))
    assert np.max(np.abs(p2[48, 64].astype(np.int16) - expected_checker_dark)) <= 1
    assert np.max(np.abs(p2[48, 80].astype(np.int16) - expected_checker_light)) <= 1
    assert np.max(np.abs(p3[48, 64].astype(np.int16) - expected_magenta)) <= 1


def _make_synthetic_alpha_inputs(tmp_path: Path, matte_ext: str) -> tuple[Path, Path]:
    src_video = tmp_path / "source.mp4"
    r_src = run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=navy:s=160x120:d=1.2:r=15",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", str(src_video),
        ],
        timeout=60,
    )
    assert r_src.returncode == 0, r_src.stderr

    frames_dir = tmp_path / f"rgba_{matte_ext}"
    frames_dir.mkdir()
    for i in range(18):
        rgba = np.zeros((120, 160, 4), dtype=np.uint8)
        # Transparent border (alpha=0) and opaque moving center box (alpha=255)
        x0 = 40 + (i * 2) % 30
        rgba[30:90, x0 : x0 + 50, :3] = (40, 220, 90)
        rgba[30:90, x0 : x0 + 50, 3] = 255
        Image.fromarray(rgba, mode="RGBA").save(frames_dir / f"f_{i:04d}.png")

    matte_video = tmp_path / f"matte.{matte_ext}"
    if matte_ext == "mov":
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-framerate", "15", "-i", str(frames_dir / "f_%04d.png"),
            "-c:v", "qtrle", str(matte_video),
        ]
    elif matte_ext == "webm":
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-framerate", "15", "-i", str(frames_dir / "f_%04d.png"),
            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", str(matte_video),
        ]
    else:
        raise ValueError(matte_ext)

    r_matte = run(cmd, timeout=60)
    assert r_matte.returncode == 0, r_matte.stderr
    return src_video, matte_video


@requires_ffmpeg
@pytest.mark.parametrize("matte_ext", ["mov", "webm"])
def test_build_matte_edge_qa_sheet_end_to_end(tmp_path: Path, matte_ext: str):
    src_video, matte_video = _make_synthetic_alpha_inputs(tmp_path, matte_ext)
    out_sheet = tmp_path / "qa" / f"matte_qa_{matte_ext}.jpg"

    result = build_matte_edge_qa_sheet(
        src_video,
        matte_video,
        out_sheet,
        count=4,
        thumb_width=160,
        checker_size=16,
    )

    assert isinstance(result, MatteEdgeQAResult)
    assert result.qa_sheet_path == out_sheet
    assert out_sheet.exists() and out_sheet.stat().st_size > 0
    assert result.frame_count == 4
    assert len(result.timestamps_s) == 4
    assert result.timestamps_s == sorted(result.timestamps_s)
    assert all(0.0 <= t < 1.2 for t in result.timestamps_s)
    assert result.background_modes == ("original", "checkerboard", "magenta")

    with Image.open(out_sheet) as img:
        assert img.size == (160 * 3, 120 * 4)
        sheet_arr = np.array(img.convert("RGB"))

    # Bottom-left corner of panel 3 on row 0 is alpha=0, so it must render near magenta (not black)
    panel3_bg_px = sheet_arr[110, 160 * 2 + 10]
    assert panel3_bg_px[0] > 210 and panel3_bg_px[1] < 45 and panel3_bg_px[2] > 210


def test_build_matte_edge_qa_sheet_validation(tmp_path: Path):
    existing = tmp_path / "exists.mp4"
    existing.write_bytes(b"stub")
    missing = tmp_path / "missing.mp4"

    with pytest.raises(FileNotFoundError):
        build_matte_edge_qa_sheet(missing, existing, tmp_path / "out.jpg")
    with pytest.raises(FileNotFoundError):
        build_matte_edge_qa_sheet(existing, missing, tmp_path / "out.jpg")
    with pytest.raises(ValueError, match="count"):
        build_matte_edge_qa_sheet(existing, existing, tmp_path / "out.jpg", count=0)
    with pytest.raises(ValueError, match="end"):
        build_matte_edge_qa_sheet(existing, existing, tmp_path / "out.jpg", start=2.0, end=2.0)


def _setup_studio_workspace(tmp_path: Path, src_video: Path) -> tuple[Path, Path, Path]:
    edit_dir = tmp_path / "edit"
    cdir = edit_dir / "creative"
    ws = cdir / "workspace"
    pub = ws / "public"
    pub.mkdir(parents=True, exist_ok=True)
    clean_video = pub / "clean.mp4"
    clean_video.write_bytes(src_video.read_bytes())
    (pub / "meta.json").write_text(
        json.dumps({"width": 160, "height": 120, "fps": 15.0, "durationInFrames": 18}),
        encoding="utf-8",
    )
    (cdir / "manifest.json").write_text(json.dumps({"version": 1}), encoding="utf-8")
    return edit_dir, ws, clean_video


@requires_ffmpeg
def test_tools_make_matte_sample_fps_qa_and_cache_invalidation(tmp_path: Path, monkeypatch):
    import video_edit_agent.subject.compositor as compositor_module
    import video_edit_agent.subject.detect as detect_module

    src_video, mov_cutout = _make_synthetic_alpha_inputs(tmp_path, "mov")
    edit_dir, ws, clean_video = _setup_studio_workspace(tmp_path, src_video)
    cache_dir = tmp_path / "cache"

    monkeypatch.setattr(detect_module, "is_available", lambda: True)
    cutout_calls: list[float] = []

    def fake_render_cutout(*_args, **kwargs):
        cutout_calls.append(kwargs["sample_fps"])
        return mov_cutout

    monkeypatch.setattr(compositor_module, "render_subject_cutout", fake_render_cutout)

    res1 = studio_tools.make_matte(
        ws,
        clean_video,
        cache_dir,
        start=0.0,
        end=1.0,
        name="speaker",
        width=None,
        sample_fps=12.0,
    )
    expected_qa = edit_dir / "creative" / "qa" / "matte_speaker_edges.jpg"
    assert res1.sample_fps == 12.0
    assert res1.qa_sheet_path == expected_qa
    assert expected_qa.is_file()
    with Image.open(expected_qa) as qa_img:
        assert qa_img.format == "JPEG"
        assert qa_img.width > 0 and qa_img.height > 0
    assert cutout_calls == [12.0]

    # Same sample_fps hits the .webm.key cache without calling render_subject_cutout again
    res_cached = studio_tools.make_matte(
        ws,
        clean_video,
        cache_dir,
        start=0.0,
        end=1.0,
        name="speaker",
        width=None,
        sample_fps=12.0,
    )
    assert res_cached.sample_fps == 12.0
    assert cutout_calls == [12.0]

    # Changing sample_fps invalidates the .webm.key cache and re-renders
    res2 = studio_tools.make_matte(
        ws,
        clean_video,
        cache_dir,
        start=0.0,
        end=1.0,
        name="speaker",
        width=None,
        sample_fps=6.0,
    )
    assert res2.sample_fps == 6.0
    assert cutout_calls == [12.0, 6.0]
    stamp_text = (ws / "public" / "matte" / "speaker.webm.key").read_text(encoding="utf-8")
    assert stamp_text.endswith("|6.00")


def test_tools_make_matte_missing_mediapipe_and_invalid_sample_fps(tmp_path: Path, monkeypatch):
    import video_edit_agent.subject.detect as detect_module

    stub_video = tmp_path / "stub.mp4"
    stub_video.write_bytes(b"stub")
    edit_dir, ws, clean_video = _setup_studio_workspace(tmp_path, stub_video)
    del edit_dir

    monkeypatch.setattr(detect_module, "is_available", lambda: False)
    with pytest.raises(runtime_mod.StudioUnavailable):
        studio_tools.make_matte(
            ws,
            clean_video,
            tmp_path / "cache",
            start=0.0,
            end=1.0,
            name="speaker",
        )

    monkeypatch.setattr(detect_module, "is_available", lambda: True)
    with pytest.raises(ValueError, match="sample_fps"):
        studio_tools.make_matte(
            ws,
            clean_video,
            tmp_path / "cache",
            start=0.0,
            end=1.0,
            name="speaker",
            sample_fps=0.0,
        )


@requires_ffmpeg
def test_tools_extract_matte_qa_sheet_default_path_resolution(tmp_path: Path):
    src_video, webm_cutout = _make_synthetic_alpha_inputs(tmp_path, "webm")
    edit_dir, ws, clean_video = _setup_studio_workspace(tmp_path, src_video)

    ws_matte = ws / "public" / "matte" / "host.webm"
    ws_matte.parent.mkdir(parents=True, exist_ok=True)
    ws_matte.write_bytes(webm_cutout.read_bytes())

    qa_path = studio_tools.extract_matte_qa_sheet(clean_video, ws_matte, start=0.0, end=1.0)
    expected = edit_dir / "creative" / "qa" / "matte_host_edges.jpg"
    assert qa_path == expected
    assert expected.is_file()
    with Image.open(expected) as qa_img:
        assert qa_img.format == "JPEG"


def test_cli_studio_matte_sample_fps_and_qa_options(tmp_path: Path, monkeypatch):
    runner = CliRunner()
    video = tmp_path / "input.mp4"
    video.write_bytes(b"stub")
    edit_dir, ws, _ = _setup_studio_workspace(tmp_path, video)

    monkeypatch.setattr(studio_cli, "_edit_dir", lambda _v: edit_dir)

    calls: list[dict] = []

    def fake_make_matte(workspace_arg, clean_arg, cache_arg, **kwargs):
        calls.append({"workspace": workspace_arg, "clean": clean_arg, "cache": cache_arg, **kwargs})
        qa_path = (
            edit_dir / "creative" / "qa" / f"matte_{kwargs['name']}_edges.jpg"
            if kwargs.get("generate_qa")
            else None
        )
        return studio_tools.MatteResult(
            path=ws / "public" / "matte" / f"{kwargs['name']}.webm",
            public_name=f"matte/{kwargs['name']}.webm",
            sample_fps=kwargs["sample_fps"] if kwargs["sample_fps"] is not None else 6.0,
            qa_sheet_path=qa_path,
        )

    monkeypatch.setattr(studio_cli.tools, "make_matte", fake_make_matte)

    res = runner.invoke(
        cli.app,
        ["studio", "matte", str(video), "--start", "0", "--end", "1", "--sample-fps", "12"],
    )
    assert res.exit_code == 0, res.output
    assert len(calls) == 1
    assert calls[0]["sample_fps"] == 12.0
    assert calls[0]["generate_qa"] is True
    assert 'staticFile("matte/subject.webm")' in res.output
    assert "Matte edge QA sheet:" in res.output

    res_no_qa = runner.invoke(
        cli.app,
        ["studio", "matte", str(video), "--start", "0", "--end", "1", "--no-qa"],
    )
    assert res_no_qa.exit_code == 0, res_no_qa.output
    assert calls[1]["sample_fps"] is None
    assert calls[1]["generate_qa"] is False
    assert "Matte edge QA sheet:" not in res_no_qa.output

    def fake_make_matte_invalid(*_args, **_kwargs):
        raise ValueError("sample_fps must be a positive finite number")

    monkeypatch.setattr(studio_cli.tools, "make_matte", fake_make_matte_invalid)
    res_bad = runner.invoke(
        cli.app,
        ["studio", "matte", str(video), "--start", "0", "--end", "1", "--sample-fps", "0"],
    )
    assert res_bad.exit_code == 1
    assert "sample_fps must be a positive finite number" in res_bad.output
