"""PASS 2: the thin creative path (clean video -> direct Remotion workspace) and the legacy escape hatch."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tests.conftest import HAS_FFMPEG, make_transcript, requires_ffmpeg
from video_edit_agent import creative_motion as cm
from video_edit_agent.advanced.refs import RefsInventory
from video_edit_agent.cli import main as cli
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.core import runtime_identity
from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import runtime as runtime_mod
from video_edit_agent.creative_motion import tools, workspace

runner = CliRunner()


def _edl(video: Path, a=0.0, b=2.0) -> EDL:
    return EDL(
        version=1, fps=30.0, width=320, height=568,
        clips=[EDLClip(source_file=str(video), source_in=a, source_out=b, timeline_in=0.0, timeline_out=b - a)],
    )


def _make_clip(path: Path, color: str = "red", d: float = 2.0) -> Path:
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x568:d={d}:r=30",
         "-pix_fmt", "yuv420p", "-c:v", "libx264", str(path)],
        capture_output=True, check=True, timeout=60,
    )
    return path


@pytest.fixture
def built(tmp_path, sample_video):
    """A workspace built from a synthetic clip, a real reference video + image, and a brand-like object."""
    root = tmp_path / "proj"
    refs_dir = root / "refs"
    refs_dir.mkdir(parents=True)
    ref_video = _make_clip(refs_dir / "ref clip.mp4", "green")
    from PIL import Image

    ref_img = refs_dir / "look.png"
    Image.new("RGB", (64, 64), (200, 10, 10)).save(ref_img)
    brand_dir = root / "brand"
    brand_dir.mkdir()
    (brand_dir / "logo-main.png").write_bytes(ref_img.read_bytes())
    refs = RefsInventory(folder=refs_dir, folders=[refs_dir], images=[ref_img], videos=[ref_video])
    brand = SimpleNamespace(
        source="folder", status="ready", notes=[], blocked=False, folder=brand_dir,
        brand=SimpleNamespace(name="Acme", fonts_dir=None, model_dump=lambda mode="json": {"name": "Acme"}),
    )
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()
    transcript = make_transcript([("يا جماعة النهارده هنتكلم", 0.0, 1.0), ("about the launch", 1.0, 1.8)])
    manifest = workspace.build_workspace(
        edit_dir=edit_dir, project_root=root, clean_video=sample_video, edl=_edl(sample_video),
        transcript=transcript, request="make the number pop, keep it calm", refs=refs, brand_source=brand,
        scoped_version=1,
    )
    return SimpleNamespace(edit_dir=edit_dir, manifest=manifest, ws=workspace.workspace_dir(edit_dir),
                           root=root, video=sample_video, ref_video=ref_video, ref_img=ref_img,
                           transcript=transcript)


# ---- scope routing ------------------------------------------------------------------------------------------


class _Forbidden:
    def __init__(self, name):
        self.name = name

    def __call__(self, *a, **k):
        raise AssertionError(f"{self.name} must not run on the creative path")


def test_creative_scope_enters_new_path_and_never_the_old_stack(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    seen = {}

    def fake_prepare(v, **kw):
        seen["video"], seen["kw"] = v, kw
        return {
            "clean": {"duration_s": 1.0}, "references": [], "brand": {"present": False},
            "creative_motion": {"creative_motion_version": cm.VERSION},
        }

    monkeypatch.setattr(studio_cli, "prepare_workspace", fake_prepare)
    monkeypatch.setattr(cli, "run_pipeline", _Forbidden("run_pipeline"))
    monkeypatch.setattr(cli, "run_creative_for", _Forbidden("run_creative_for"))
    out = runner.invoke(cli.app, ["edit", str(video), "--scope", "creative", "--request", "hello", "--offline"])
    assert out.exit_code == 0, out.output
    assert seen["kw"]["request"] == "hello"
    assert "legacy" in out.output.lower()


def test_legacy_scope_reaches_the_old_path_not_the_creative_one(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    seen = {"pipeline": 0}

    def fake_pipeline(*a, **kw):
        seen["pipeline"] += 1
        return SimpleNamespace(
            ready_for_final_render=True, review_dir=None, warnings=[], final_output=tmp_path / "f.mp4",
            draft_output=None, qa_report=None,
        )

    monkeypatch.setattr(cli, "run_pipeline", fake_pipeline)
    monkeypatch.setattr(cli, "run_creative_for", lambda *a, **k: None)
    monkeypatch.setattr(studio_cli, "prepare_workspace", _Forbidden("creative workspace"))
    out = runner.invoke(cli.app, ["edit", str(video), "--scope", "legacy", "--yes"])
    assert out.exit_code == 0, out.output
    assert seen["pipeline"] == 1


@requires_ffmpeg
def test_creative_end_to_end_on_a_synthetic_clip(sample_video, monkeypatch):
    t = make_transcript([("hello world", 0.0, 0.7), ("and more words", 1.3, 1.9)], provider="faster-whisper")

    class _Router:
        def transcribe(self, audio_path, **kw):
            return t

        def cache_is_valid(self, cached, *, accept_any=False):
            return accept_any

    import video_edit_agent.transcription.router as router_mod

    monkeypatch.setattr(router_mod, "TranscriptionRouter", lambda *a, **k: _Router())
    monkeypatch.setattr(cli, "run_pipeline", _Forbidden("run_pipeline"))
    monkeypatch.setattr(cli, "run_creative_for", _Forbidden("run_creative_for"))
    before = sample_video.read_bytes()
    out = runner.invoke(
        cli.app, ["edit", str(sample_video), "--scope", "creative", "--request", "كلمة بالنص", "--offline"],
    )
    assert out.exit_code == 0, out.output
    assert sample_video.read_bytes() == before  # original untouched
    edit_dir = ProjectPaths.for_source(sample_video).edit_dir
    ws = workspace.workspace_dir(edit_dir)
    assert (ws / "public" / "clean.mp4").is_file()
    assert (ws / "public" / "transcript.json").is_file()
    assert (ws / "INSTRUCTIONS.md").is_file()
    assert (workspace.creative_dir(edit_dir) / "request.txt").read_text(encoding="utf-8") == "كلمة بالنص"
    # none of the old creative state was created
    for forbidden in ("style_dna", "creative_director", "dynamic_scenes"):
        assert not list(edit_dir.rglob(f"*{forbidden}*"))


# ---- the package and the workspace ----------------------------------------------------------------------------


def test_creative_motion_package_data_ships_with_the_package():
    names = {p.name for p in cm.guidance_files()}
    assert {"01_principles.md", "02_remotion.md", "03_brief_and_qa.md"} <= names
    tpl = cm.template_dir()
    for rel in ("package.json", "tsconfig.json", "src/index.ts", "src/Root.tsx", "src/Main.tsx"):
        assert (tpl / rel).is_file(), rel
    m = cm.manifest()
    assert m["creative_motion_version"] == cm.VERSION and m["guidance_digest"]
    # user direction outranks inferred choices, and WHAT/WHY delegates to the Creative Director skill
    raw = " ".join(p.read_text(encoding="utf-8") for p in cm.guidance_files())
    assert ".claude/skills/adaptive-visual-creative-director/SKILL.md" in raw
    text = raw.lower()
    assert "user" in text and "reference" in text and "brand" in text


def test_workspace_instructions_state_unified_loading_order(tmp_path):
    manifest = {
        "clean": {"duration_s": 3, "width": 320, "height": 568, "fps": 30},
        "references": [],
        "brand": {"present": False},
        "creative_motion": {"creative_motion_version": cm.VERSION},
    }
    instr = workspace._instructions(manifest, "اعمل مونتاج", tmp_path)
    p_skill = instr.index(".claude/skills/adaptive-visual-creative-director/SKILL.md")
    p_brief = instr.index("../brief.md")
    p_prod = instr.index("../production_brief.md")
    p_how = instr.index("`guidance/`")
    p_gates = instr.index("Repo gates:")
    assert p_skill < p_brief < p_prod < p_how < p_gates
    assert "reference_analysis" in instr


def test_hatch_wheel_does_not_exclude_package_data():
    cfg = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'packages = ["src/video_edit_agent"]' in cfg  # hatch includes every file under the package dir
    gi = Path(__file__).resolve().parents[1] / ".gitignore"
    if gi.is_file():
        ignored = gi.read_text(encoding="utf-8")
        assert "creative_motion" not in ignored and "template" not in ignored.replace("templates", "")


@requires_ffmpeg
def test_workspace_has_clean_video_transcript_references_brand_guidance_and_request(built):
    ws = built.ws
    assert (ws / "public" / "clean.mp4").is_file()
    assert (ws / "package.json").is_file() and (ws / "src" / "Root.tsx").is_file()
    doc = json.loads((ws / "public" / "transcript.json").read_text(encoding="utf-8"))
    assert doc["timeline"] == "clean"
    assert doc["segments"][0]["text"] == "يا جماعة النهارده هنتكلم"  # dialect preserved verbatim
    assert [p.name for p in cm.guidance_files()] == sorted(p.name for p in (ws / "guidance").glob("*.md"))
    instr = (ws / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "make the number pop, keep it calm" in instr  # the user request, verbatim
    assert ".claude/skills/adaptive-visual-creative-director/SKILL.md" in instr
    refs = built.manifest["references"]
    assert len(refs) == 2
    kinds = {r["kind"] for r in refs}
    assert kinds == {"image", "video"}
    vid = next(r for r in refs if r["kind"] == "video")
    assert vid["frames"] and (ws / "public" / vid["contact_sheet"]).is_file()
    assert (ws / "public" / "brand" / "profile.json").is_file()
    assert any(f.startswith("brand/logos/") for f in built.manifest["brand"]["files"])
    # the real reference bytes were staged, not a description
    staged = next(p for p in (ws / "public" / "refs").glob("ref-*.png"))
    assert staged.read_bytes() == built.ref_img.read_bytes()


@requires_ffmpeg
def test_persisted_manifests_hold_no_private_absolute_paths(built):
    texts = [
        json.dumps(built.manifest),
        (built.ws / "public" / "meta.json").read_text(encoding="utf-8"),
        (built.ws / "INSTRUCTIONS.md").read_text(encoding="utf-8"),
        workspace.manifest_path(built.edit_dir).read_text(encoding="utf-8"),
    ]
    markers = [str(built.root), str(built.edit_dir), str(built.video.parent), str(Path.home())]
    for text in texts:
        for m in markers:
            assert m not in text and m.replace("\\", "/") not in text.replace("\\", "/")


@requires_ffmpeg
def test_refresh_keeps_model_owned_files(built):
    (built.ws / "src" / "Main.tsx").write_text("// model wrote this\n", encoding="utf-8")
    brief = workspace.creative_dir(built.edit_dir) / "brief.md"
    brief.write_text("my brief", encoding="utf-8")
    workspace.build_workspace(
        edit_dir=built.edit_dir, project_root=built.root, clean_video=built.video, edl=_edl(built.video),
        transcript=built.transcript, request="new request",
    )
    assert (built.ws / "src" / "Main.tsx").read_text(encoding="utf-8") == "// model wrote this\n"
    assert brief.read_text(encoding="utf-8") == "my brief"
    assert "new request" in (built.ws / "INSTRUCTIONS.md").read_text(encoding="utf-8")


# ---- frames ---------------------------------------------------------------------------------------------------


@requires_ffmpeg
def test_frame_extraction_and_contact_sheet_on_a_synthetic_clip(tmp_path):
    clip = _make_clip(tmp_path / "ref.mp4", "purple", d=3.0)
    got, sheet = frames_mod.frames_and_sheet(clip, tmp_path / "out", count=4, prefix="f", sheet_name="sheet.jpg")
    assert len(got) == 4 and all(p.is_file() for _, p in got)
    assert sheet.is_file() and sheet.stat().st_size > 0
    times = [t for t, _ in got]
    assert times == sorted(times) and times[-1] < 3.0


def test_frame_extraction_fails_clearly_on_unreadable_media(tmp_path):
    bad = tmp_path / "x.mp4"
    bad.write_bytes(b"not a video")
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg not on PATH")
    with pytest.raises(frames_mod.FrameExtractionError):
        frames_mod.extract_frames(bad, tmp_path / "o")


# ---- runtime / render -----------------------------------------------------------------------------------------


@requires_ffmpeg
def test_render_fails_clearly_when_the_runtime_is_missing(built, tmp_path, monkeypatch):
    monkeypatch.setattr(
        runtime_mod, "detect",
        lambda ws=None: runtime_mod.StudioRuntime(problems=["Remotion is not installed in the workspace"]),
    )
    with pytest.raises(runtime_mod.StudioUnavailable) as exc:
        tools.render(built.ws, tmp_path / "o.mp4", start=0.0, end=1.0)
    assert "not ready" in str(exc.value) and "Remotion" in str(exc.value)


def test_install_requires_explicit_approval(tmp_path):
    with pytest.raises(runtime_mod.StudioUnavailable):
        runtime_mod.install_dependencies(tmp_path, approved=False)


def test_frame_range_maps_seconds_to_inclusive_frames():
    meta = {"fps": 30, "durationInFrames": 60}
    assert tools.frame_range(None, None, meta) is None
    assert tools.frame_range(0.0, 1.0, meta) == (0, 29)
    assert tools.frame_range(1.0, None, meta) == (30, 59)
    with pytest.raises(ValueError):
        tools.frame_range(1.0, 1.0, meta)


@requires_ffmpeg
def test_cli_render_and_frames_report_unavailable_runtime(built, monkeypatch):
    monkeypatch.setattr(
        runtime_mod, "detect",
        lambda ws=None: runtime_mod.StudioRuntime(problems=["Node.js and npm are required"]),
    )
    monkeypatch.setattr(studio_cli, "_edit_dir", lambda v: built.edit_dir)
    out = runner.invoke(cli.app, ["studio", "render", str(built.video), "--start", "0", "--end", "1"])
    assert out.exit_code != 0
    assert "Node.js" in out.output or "not ready" in out.output.lower()


# ---- moments registry -----------------------------------------------------------------------------------------


@requires_ffmpeg
def test_moments_registry_is_bookkeeping_only_and_goes_stale_with_the_sources(built):
    cdir = workspace.creative_dir(built.edit_dir)
    moments_mod.save(cdir, {"version": 1, "moments": [
        {"id": "m1", "start": 0.2, "end": 1.0, "concept": "number pops", "why": "the key claim",
         "status": "draft"},
    ]})
    m = moments_mod.find(moments_mod.load(cdir), "m1")
    assert set(m) <= set(moments_mod.CORE_KEYS)
    visual_words = ("effect", "style", "treatment", "animation", "scene_type", "layout", "font", "color")
    assert not [k for k in m if any(w in k.lower() for w in visual_words)]

    sha = built.manifest["clean"]["sha"]
    h1 = moments_mod.source_hash(built.ws, sha)
    assert moments_mod.is_stale(m, h1) is False  # nothing rendered yet
    moments_mod.record_preview(cdir, "m1", preview="previews/m1.mp4", screenshots=["a.jpg"], current_hash=h1)
    m = moments_mod.find(moments_mod.load(cdir), "m1")
    assert m["status"] == "previewed" and not moments_mod.is_stale(m, h1)

    (built.ws / "src" / "Main.tsx").write_text("// changed\n", encoding="utf-8")  # a source edit
    h2 = moments_mod.source_hash(built.ws, sha)
    assert h2 != h1 and moments_mod.is_stale(m, h2)
    assert moments_mod.source_hash(built.ws, "other-clean-sha") != h2  # a new clean video invalidates too


# ---- lint -----------------------------------------------------------------------------------------------------


@requires_ffmpeg
def test_lint_is_technical_and_never_mutates(built):
    cdir = workspace.creative_dir(built.edit_dir)
    tp = built.ws / "public" / "transcript.json"
    tsx = built.ws / "src" / "Title.tsx"
    tsx.write_text(
        'import {staticFile} from "remotion";\n'
        'export const a = staticFile("brand/logos/missing.png");\n'
        'export const spoken = "يا جماعة";\n'
        'export const invented = "عبارة مختلفة تماما";\n',
        encoding="utf-8",
    )
    before_t, before_s = tp.read_bytes(), tsx.read_bytes()
    findings = tools.lint(cdir, clean_sha=built.manifest["clean"]["sha"])
    codes = {f.code for f in findings}
    assert "missing-asset" in codes
    ar = [f for f in findings if f.code == "arabic-text-not-from-speech"]
    assert ar and all(f.level == "warning" for f in ar)
    assert any("عبارة" in f.message for f in ar) and not any("يا جماعة" in f.message for f in ar)
    assert tp.read_bytes() == before_t and tsx.read_bytes() == before_s
    assert not any("score" in c or "similar" in c for c in codes)


# ---- Pass 1 unchanged -----------------------------------------------------------------------------------------


def test_surgical_default_is_unchanged_and_not_creative():
    from video_edit_agent.core.scope import EditScope

    s = EditScope.from_request()
    assert s.mode == "surgical" and s.cut_pauses and s.remove_retakes and not s.is_creative
    c = EditScope.from_request("creative")
    assert c.is_creative and not c.runs_full_pipeline and c.needs_asr


def test_runtime_identity_still_reports_the_checkout(tmp_path):
    ident = runtime_identity.collect_identity(tmp_path, offline=True)
    assert ident.version and ident.package_path
