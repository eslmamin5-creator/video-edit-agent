"""Pass 2.1 product hardening: checkout isolation, product temp root, audio validation, natural asset discovery,
clean-timeline transcript boundaries. Synthetic fixtures only."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.conftest import make_scene_video, requires_ffmpeg
from video_edit_agent.advanced import refs as refs_mod
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.core import runtime_identity
from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.core.schemas import EDL, EDLClip, Segment, Transcript, Word
from video_edit_agent.creative_motion import audio_check, tools, workspace
from video_edit_agent.creative_motion import runtime as runtime_mod

REPO = Path(__file__).resolve().parent.parent


# ---- 1. checkout / runtime isolation -----------------------------------------------------------------------


def _fake_checkout(root: Path) -> Path:
    (root / "src" / "video_edit_agent").mkdir(parents=True)
    (root / "src" / "video_edit_agent" / "__init__.py").write_text("", encoding="utf-8")
    return root


def test_mismatch_only_for_another_videoedit_checkout(tmp_path):
    other = _fake_checkout(tmp_path / "other-worktree")
    plain = tmp_path / "someones-video-project"
    plain.mkdir()
    for d in (other, plain):
        subprocess.run(["git", "init", "-q", str(d)], check=True, capture_output=True)
    ident = runtime_identity.collect_identity(other, offline=True)
    if ident.checkout_root:
        assert ident.mismatch and str(other) in ident.mismatch and "videoedit" in ident.mismatch
        assert "launcher" in ident.mismatch.lower() or "scripts" in ident.mismatch
    assert runtime_identity.collect_identity(plain, offline=True).mismatch is None


def test_launchers_exist_and_pin_the_checkout_source():
    cmd = (REPO / "scripts" / "videoedit.cmd").read_text(encoding="utf-8")
    sh = (REPO / "scripts" / "videoedit").read_text(encoding="utf-8")
    for text in (cmd, sh):
        assert "PYTHONPATH" in text and "src" in text and "video_edit_agent" in text
        assert runtime_identity.LAUNCHER_ENV in text


def test_python_dash_m_with_checkout_src_runs_this_checkouts_code(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONIOENCODING="utf-8")
    r = subprocess.run(
        [sys.executable, "-c",
         "import video_edit_agent, pathlib; print(pathlib.Path(video_edit_agent.__file__).resolve())"],
        capture_output=True, text=True, env=env, cwd=str(tmp_path), check=True,
    )
    assert Path(r.stdout.strip()).is_relative_to((REPO / "src").resolve())
    assert (REPO / "src" / "video_edit_agent" / "__main__.py").is_file()


def test_runtime_report_names_temp_root_and_launcher(monkeypatch, tmp_path):
    monkeypatch.setenv(temp_mod.TEMP_ENV, str(tmp_path / "scratch"))
    monkeypatch.setenv(runtime_identity.LAUNCHER_ENV, "X:/co/scripts/videoedit.cmd")
    ident = runtime_identity.collect_identity(tmp_path, offline=True)
    assert ident.temp_root == str(tmp_path / "scratch") and ident.temp_root_source == "env"
    text = "\n".join(runtime_identity.format_report(ident))
    assert "temp root" in text and "videoedit.cmd" in text


# ---- 2. product temp root ------------------------------------------------------------------------------------


def test_temp_root_resolution_order(tmp_path, monkeypatch):
    monkeypatch.delenv(temp_mod.TEMP_ENV, raising=False)
    edit = tmp_path / "edit"
    assert temp_mod.resolve_temp_root(edit_dir=edit).source == "project"
    assert temp_mod.resolve_temp_root(edit_dir=edit).path == edit / "cache" / "tmp"
    assert temp_mod.resolve_temp_root().source == "system"
    cfg = SimpleNamespace(temp_root=str(tmp_path / "cfg"))
    assert temp_mod.resolve_temp_root(config=cfg, edit_dir=edit).source == "config"
    monkeypatch.setenv(temp_mod.TEMP_ENV, str(tmp_path / "env"))
    r = temp_mod.resolve_temp_root(config=cfg, edit_dir=edit)
    assert r.source == "env" and r.path == tmp_path / "env"


def test_subprocess_env_is_a_copy_and_never_touches_global_temp(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", "C:/system-temp")
    monkeypatch.setenv("TMP", "C:/system-temp")
    root = temp_mod.TempRoot(tmp_path / "scratch", "env")
    env = temp_mod.subprocess_env(root)
    assert env["TEMP"] == env["TMP"] == str(tmp_path / "scratch")
    assert (tmp_path / "scratch").is_dir()
    assert os.environ["TEMP"] == "C:/system-temp" and os.environ["TMP"] == "C:/system-temp"


@pytest.fixture
def ws_ready(tmp_path, monkeypatch):
    """A minimal workspace dir under <video dir>/edit/creative/workspace with meta, runtime faked as ready."""
    ws = tmp_path / "vid" / "edit" / "creative" / "workspace"
    (ws / "public").mkdir(parents=True)
    (ws / "public" / "meta.json").write_text(
        json.dumps({"fps": 30, "durationInFrames": 90, "width": 320, "height": 568, "duration_s": 3.0}),
        encoding="utf-8",
    )
    rt = SimpleNamespace(remotion_cli=Path("remotion"), browser=Path("chrome"))
    monkeypatch.setattr(runtime_mod, "require_ready", lambda w: rt)
    monkeypatch.delenv(temp_mod.TEMP_ENV, raising=False)
    return ws


def test_render_passes_the_product_temp_root_to_remotion_only(ws_ready, tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    monkeypatch.setenv(temp_mod.TEMP_ENV, str(scratch))
    monkeypatch.setenv("TEMP", "C:/untouched")
    monkeypatch.setenv("TMP", "C:/untouched")
    seen = {}

    def fake_run(cmd, **kw):
        seen["env"] = kw.get("env")
        Path(cmd[4]).write_bytes(b"x")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(tools.subprocess, "run", fake_run)
    tools.render(ws_ready, tmp_path / "o.mp4", start=0.0, end=1.0)
    assert seen["env"]["TEMP"] == seen["env"]["TMP"] == str(scratch)
    assert os.environ["TEMP"] == "C:/untouched" and os.environ["TMP"] == "C:/untouched"


def test_low_disk_fails_before_rendering_and_tight_disk_warns(ws_ready, tmp_path, monkeypatch):
    monkeypatch.setenv(temp_mod.TEMP_ENV, str(tmp_path / "scratch"))
    called = []
    monkeypatch.setattr(tools.subprocess, "run", lambda *a, **k: called.append(1))
    monkeypatch.setattr(temp_mod, "free_bytes", lambda p: 10 * 1024 * 1024)
    with pytest.raises(runtime_mod.StudioUnavailable) as exc:
        tools.render(ws_ready, tmp_path / "o.mp4")
    assert "disk space" in str(exc.value) and temp_mod.TEMP_ENV in str(exc.value)
    assert not called

    need = temp_mod.estimate_render_bytes(frames=90, width=320, height=568, scale=0.5)
    chk = temp_mod.check_disk_space(tmp_path, need)
    assert not chk.ok
    monkeypatch.setattr(temp_mod, "free_bytes", lambda p: 5 * 1024 ** 3)
    big = temp_mod.check_disk_space(tmp_path, 4 * 1024 ** 3)
    assert big.ok and big.warning and "tight" in big.warning
    monkeypatch.setattr(temp_mod, "free_bytes", lambda p: 100 * 1024 ** 3)
    assert temp_mod.check_disk_space(tmp_path, 4 * 1024 ** 3).warning is None


# ---- 3. audio validation -------------------------------------------------------------------------------------


@requires_ffmpeg
def test_missing_audio_in_render_is_detected(tmp_path):
    clean = make_scene_video(tmp_path / "clean.mp4", color="blue", duration=2.0, width=320, height=568)
    silent = make_scene_video(tmp_path / "render.mp4", color="red", duration=2.0, width=320, height=568,
                              with_audio=False)
    res = audio_check.check_render_audio(silent, clean)
    assert not res.ok and res.expected_audio and not res.has_audio
    assert "no audio track" in res.problems[0] and "studio silent" in res.problems[0]


@requires_ffmpeg
def test_render_with_audio_passes_and_short_audio_fails(tmp_path):
    clean = make_scene_video(tmp_path / "clean.mp4", color="blue", duration=3.0, width=320, height=568)
    good = make_scene_video(tmp_path / "good.mp4", color="red", duration=3.0, width=320, height=568)
    assert audio_check.check_render_audio(good, clean).ok
    short = tmp_path / "short.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x568:d=3:r=30",
         "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=1", "-t", "3", "-pix_fmt", "yuv420p",
         "-c:v", "libx264", "-c:a", "aac", str(short)],
        capture_output=True, check=True, timeout=60,
    )
    res = audio_check.check_render_audio(short, clean)
    assert not res.ok and "stops early" in res.problems[0]


@requires_ffmpeg
def test_intentionally_silent_render_is_allowed(tmp_path):
    clean = make_scene_video(tmp_path / "clean.mp4", color="blue", duration=2.0, width=320, height=568)
    silent = make_scene_video(tmp_path / "render.mp4", color="red", duration=2.0, width=320, height=568,
                              with_audio=False)
    assert audio_check.check_render_audio(silent, clean, allow_silent=True).ok
    cdir = tmp_path / "creative"
    assert not audio_check.is_intentionally_silent(cdir)
    audio_check.set_intentionally_silent(cdir, True, "music-only teaser")
    assert audio_check.is_intentionally_silent(cdir)
    audio_check.set_intentionally_silent(cdir, False)
    assert not audio_check.is_intentionally_silent(cdir)


@requires_ffmpeg
def test_lint_flags_a_composition_that_would_be_silent(tmp_path):
    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "public").mkdir()
    make_scene_video(ws / "public" / "clean.mp4", color="blue", duration=2.0, width=320, height=568)
    (ws / "package.json").write_text("{}", encoding="utf-8")
    (ws / "src" / "index.ts").write_text("", encoding="utf-8")
    (ws / "src" / "Root.tsx").write_text("", encoding="utf-8")
    (ws / "public" / "meta.json").write_text(
        json.dumps({"fps": 30, "durationInFrames": 60, "width": 320, "height": 568, "duration_s": 2.0}),
        encoding="utf-8",
    )
    main = ws / "src" / "Main.tsx"
    main.write_text('<OffthreadVideo src={staticFile("clean.mp4")} muted />', encoding="utf-8")
    codes = {f.code for f in tools.lint(cdir)}
    assert "no-audible-source" in codes
    main.write_text('<OffthreadVideo src={staticFile("clean.mp4")} /><Audio src={staticFile("clean.mp4")} />',
                    encoding="utf-8")
    assert "no-audible-source" not in {f.code for f in tools.lint(cdir)}
    main.write_text('<OffthreadVideo src={staticFile("clean.mp4")} muted />', encoding="utf-8")
    audio_check.set_intentionally_silent(cdir, True)
    assert "no-audible-source" not in {f.code for f in tools.lint(cdir)}


# ---- 4. natural asset discovery ------------------------------------------------------------------------------


def _touch(p: Path, data: bytes = b"x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_loose_root_assets_are_classified_without_any_folder_layout(tmp_path):
    video = _touch(tmp_path / "talk.mp4")
    _touch(tmp_path / "ref one.mp4")
    _touch(tmp_path / "moodboard.png")
    _touch(tmp_path / "company-logo.png")
    _touch(tmp_path / "color palette.png")
    _touch(tmp_path / "Cairo.ttf")
    _touch(tmp_path / "guidelines.pdf")
    _touch(tmp_path / "script.txt")
    _touch(tmp_path / ".hidden.png")
    found = refs_mod.discover_root_assets(tmp_path, exclude=[video])
    names = lambda ps: sorted(p.name for p in ps)
    assert names(found.reference_videos) == ["ref one.mp4"]
    assert names(found.reference_images) == ["moodboard.png"]
    assert names(found.logos) == ["company-logo.png"]
    assert names(found.palettes) == ["color palette.png"]
    assert names(found.fonts) == ["Cairo.ttf"]
    assert names(found.guides) == ["guidelines.pdf"]
    assert names(found.scripts) == ["script.txt"]
    assert video not in found.references


def test_generated_output_folders_are_never_references(tmp_path):
    video = _touch(tmp_path / "talk.mp4")
    for d in ("edit", "output", "renders", "cache"):
        _touch(tmp_path / d / "preview.mp4")
        assert refs_mod.discover_root_assets(tmp_path / d).empty
    found = refs_mod.discover_root_assets(tmp_path, exclude=[video])
    assert found.empty  # sub-folders are never entered


def _prepare_inputs(tmp_path):
    video = _touch(tmp_path / "talk.mp4")
    _touch(tmp_path / "ref.mp4")
    _touch(tmp_path / "logo.png", b"png")
    _touch(tmp_path / "Cairo.ttf", b"font")
    _touch(tmp_path / "notes.txt", b"hello")
    return video


def test_unstructured_loose_kit_resolves_and_is_staged_not_blocked(tmp_path):
    from video_edit_agent.brand.loader import resolve_brand_source

    video = _prepare_inputs(tmp_path)
    edit = tmp_path / "edit"
    edit.mkdir()
    _touch(edit / "output.mp4")
    loose = studio_cli._loose_assets(video, tmp_path, edit)
    assert loose.kit is not None and loose.kit.assets
    assert [p.name for p in loose.references] == ["ref.mp4"]
    assert [p.name for p in loose.scripts] == ["notes.txt"]
    bsrc = resolve_brand_source(None, brand_path=None, project_root=tmp_path, state_dir=edit,
                                cache_dir=tmp_path / "cache", loose_kit=loose.kit)
    assert bsrc.kit is loose.kit and bsrc.source != "default"
    ws = tmp_path / "ws"
    info = workspace._stage_brand(bsrc, ws)
    assert info["present"] and info["origin"] == "project_root_files"
    staged = {f for f in info["files"]}
    assert any(f.startswith("brand/logos/") for f in staged)
    assert any(f.startswith("brand/fonts/") for f in staged)
    assert all((ws / "public" / f).is_file() for f in staged)
    blob = json.dumps(info)
    assert str(tmp_path) not in blob  # names / relative paths only


def test_merge_loose_references_dedupes_and_records_provenance(tmp_path):
    video = _prepare_inputs(tmp_path)
    (tmp_path / "refs").mkdir()
    _touch(tmp_path / "refs" / "a.mp4", b"different")
    edit = tmp_path / "edit"
    edit.mkdir()
    inv = refs_mod.discover_refs(tmp_path)
    loose = studio_cli._loose_assets(video, tmp_path, edit)
    origins = studio_cli._merge_loose_references(inv, loose, edit, explicit=False)
    assert sorted(p.name for p in inv.videos) == ["a.mp4", "ref.mp4"]
    by_name = {Path(k).name: v for k, v in origins.items()}
    assert by_name["a.mp4"] == "refs_folder" and by_name["ref.mp4"] == "loose_root"
    again = studio_cli._merge_loose_references(inv, loose, edit, explicit=False)
    assert len(inv.videos) == 2 and again


# ---- 5. clean-timeline transcript mapping ---------------------------------------------------------------------


def _tr(words: list[tuple[str, float, float]]) -> Transcript:
    ws = [Word(word=w, start=s, end=e, confidence=0.9) for w, s, e in words]
    seg = Segment(id="s0", start=ws[0].start, end=ws[-1].end, text=" ".join(w.word for w in ws), words=ws)
    return Transcript(provider="t", language="ar", duration=seg.end, segments=[seg])


def _two_clip_edl(a: tuple[float, float], b: tuple[float, float]) -> EDL:
    d1 = a[1] - a[0]
    return EDL(version=1, fps=30.0, width=320, height=568, clips=[
        EDLClip(source_file="s.mp4", source_in=a[0], source_out=a[1], timeline_in=0.0, timeline_out=d1),
        EDLClip(source_file="s.mp4", source_in=b[0], source_out=b[1], timeline_in=d1,
                timeline_out=d1 + (b[1] - b[0])),
    ])


def _words(out: dict) -> list[dict]:
    return [w for s in out["segments"] for w in s["words"]]


def test_edge_words_overlapping_a_range_boundary_are_kept_once_and_in_range():
    # Retained 0..1.0 and 2.0..3.0. "نهارده" 0.8..1.1 straddles the first cut: owned by clip 0 (0.2s of 0.3 inside).
    tr = _tr([("يا", 0.0, 0.4), ("جماعة", 0.4, 0.8), ("النهارده", 0.8, 1.1), ("cut", 1.2, 1.8),
              ("هنبدأ", 1.95, 2.3), ("دلوقتي", 2.3, 2.9)])
    out = workspace.clean_timeline_transcript(tr, _two_clip_edl((0.0, 1.0), (2.0, 3.0)))
    ws = _words(out)
    assert [w["word"] for w in ws] == ["يا", "جماعة", "النهارده", "هنبدأ", "دلوقتي"]
    for w in ws:
        assert 0.0 <= w["start"] <= w["end"] <= 2.0 + 1e-6
    straddler = next(w for w in ws if w["word"] == "النهارده")
    assert straddler["end"] <= 1.0 + 1e-6  # clamped to the first range's edge on the clean timeline
    assert next(w for w in ws if w["word"] == "هنبدأ")["start"] >= 1.0 - 1e-6


def test_word_exactly_on_and_around_boundaries_is_never_duplicated_or_dropped():
    tr = _tr([("a", 0.0, 1.0), ("b", 1.0, 2.0), ("c", 2.0, 3.0)])
    # adjacent ranges sharing the boundary at 1.0 / 2.0: each word belongs to exactly one clip
    edl = _two_clip_edl((0.0, 2.0), (2.0, 3.0))
    ws = _words(workspace.clean_timeline_transcript(tr, edl))
    assert [w["word"] for w in ws] == ["a", "b", "c"]
    assert [round(w["start"], 3) for w in ws] == [0.0, 1.0, 2.0]
    # a word wholly inside a cut is dropped; a word starting exactly at a range end belongs to the next range
    edl2 = _two_clip_edl((0.0, 1.0), (2.0, 3.0))
    ws2 = _words(workspace.clean_timeline_transcript(tr, edl2))
    assert [w["word"] for w in ws2] == ["a", "c"]


def test_wording_is_preserved_verbatim_through_remap():
    tr = _tr([("إزيّك", 0.0, 0.5), ("يا", 0.5, 0.7), ("باشا", 0.7, 1.2)])
    out = workspace.clean_timeline_transcript(tr, _two_clip_edl((0.0, 0.6), (0.6, 1.2)))
    assert [w["word"] for w in _words(out)] == ["إزيّك", "يا", "باشا"]


# ---- creative treatment quality (guidance content) -------------------------------------------------------------


def _guidance_text() -> str:
    from video_edit_agent import creative_motion as cm

    raw = " ".join(p.read_text(encoding="utf-8") for p in cm.guidance_files()).lower()
    return " ".join(raw.split())


@pytest.mark.parametrize("needles", [
    ("what visual idea best communicates", "visual purpose"),      # semantic visual purpose
    ("timeline storyboard", "entrance", "exit"),                    # timeline treatment + motion
    ("same speaker scale", "visual resets", "neighboring"),         # scene variety
    ("self-challenge", "strongest visual surprise"),                # self-challenge
    ("flows into the next beat", "connect"),                        # motion continuity
    ("asset preparation", "cutouts", "prefer real project assets"),  # asset thinking
    ("reference analysis", "vocabulary", "not a template"),         # reference grammar
    ("user", "outranks"),                                           # user direction wins
])
def test_guidance_covers_the_treatment_principles(needles):
    text = _guidance_text()
    for n in needles:
        assert n in text, n


def test_guidance_orders_the_phases_and_forbids_skipping_to_tsx():
    text = _guidance_text()
    order = ["content understanding", "reference analysis", "creative treatment", "timeline storyboard",
             "self-challenge", "asset preparation", "remotion implementation", "whole-video"]
    pos = [text.find(k) for k in order]
    assert all(p >= 0 for p in pos) and pos == sorted(pos)
    assert "do not skip" in text


def test_guidance_is_free_markdown_with_no_schema_or_effect_taxonomy_or_private_material():
    text = _guidance_text()
    assert "no schema" in text and "no effect list" in text
    import re

    for banned in (r"\bbrand a\b", r"\bneu\b", "dynamiccreativescene", "styledna", "hyperframes", r"\benum\b"):
        assert not re.search(banned, text), banned
    # no Python-side scene-mode taxonomy was introduced
    src = (REPO / "src" / "video_edit_agent" / "creative_motion")
    code = "\n".join(p.read_text(encoding="utf-8") for p in src.glob("*.py")).lower()
    for mode in ("takeover", "collage", "quiet reset"):
        assert mode not in code, mode


def test_instructions_direct_treatment_before_tsx(tmp_path):
    manifest = {
        "clean": {"duration_s": 3, "width": 320, "height": 568, "fps": 30}, "references": [],
        "brand": {"present": False}, "creative_motion": {"creative_motion_version": "x"},
    }
    text = workspace._instructions(manifest, "اعمل مونتاج بنفس روح الريفرنسات", tmp_path)
    assert text.index("storyboard") < text.index("Write Remotion TSX")
    assert "before writing substantial tsx" in " ".join(text.lower().split()) and "اعمل مونتاج بنفس روح الريفرنسات" in text


def test_identical_reference_in_refs_and_root_is_one_reference(tmp_path):
    video = _touch(tmp_path / "talk.mp4")
    _touch(tmp_path / "look.jpg", b"same-bytes")
    _touch(tmp_path / "refs" / "look.jpg", b"same-bytes")
    edit = tmp_path / "edit"
    edit.mkdir()
    inv = refs_mod.discover_refs(tmp_path)
    studio_cli._merge_loose_references(inv, studio_cli._loose_assets(video, tmp_path, edit), edit, explicit=False)
    assert len(inv.images) == 1
