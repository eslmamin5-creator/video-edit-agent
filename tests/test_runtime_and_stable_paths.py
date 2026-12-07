"""Runtime discovery that does not depend on the current directory, and persisted paths that do not either.

All fixtures are synthetic temp directories; nothing names a real checkout, worktree or private project."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from video_edit_agent.bootstrap import shared_runtime as sr
from video_edit_agent.brand.kit import discover_brand_kit
from video_edit_agent.brand.resolver import (
    STATUS_AWAITING,
    FileHandoffBrandResolver,
    resolve_kit_brand,
)
from video_edit_agent.core.project_context import find_project_root
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.core.stable_paths import persist_path, resolve_persisted
from video_edit_agent.creative import renderer as cr
from video_edit_agent.editorial import edl as edl_io

REPO = Path(__file__).resolve().parents[1]


def _gsap(root: Path) -> Path:
    p = root / ".runtime" / sr._GSAP_REL
    p.parent.mkdir(parents=True)
    p.write_text("/* gsap */", encoding="utf-8")
    return p


def _runtime_gsap(runtime_dir: Path) -> Path:
    """A GSAP inside a directory that IS the runtime (what VEA_RUNTIME_DIR points at)."""
    p = runtime_dir / sr._GSAP_REL
    p.parent.mkdir(parents=True)
    p.write_text("/* gsap */", encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in (sr.RUNTIME_ENV, sr.GSAP_ENV, sr.HF_CACHE_ENV):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(sr, "_git_common_dir", lambda start: None)


# ---- runtime resolution ------------------------------------------------------------------------------------------


def test_runtime_found_from_package_checkout_when_cwd_is_outside(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    gsap = _gsap(checkout)
    project = tmp_path / "elsewhere" / "user-project"
    project.mkdir(parents=True)
    monkeypatch.chdir(project)
    monkeypatch.setattr(sr, "package_checkout_root", lambda: checkout)
    assert sr.find_gsap() == gsap
    assert sr.resolve_runtime_root() == checkout / ".runtime"
    assert sr.hyperframes_cache() == checkout / ".runtime" / "hyperframes-cache"


def test_package_checkout_is_derived_from_the_module_not_the_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = sr.package_checkout_root()
    assert root is not None and (root / "pyproject.toml").is_file()
    assert Path(sr.__file__).resolve().is_relative_to(root)
    assert root != tmp_path and tmp_path not in root.parents


def test_explicit_runtime_dir_wins_over_everything(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    _gsap(checkout)
    override = tmp_path / "override"
    own = _runtime_gsap(override)
    monkeypatch.setattr(sr, "package_checkout_root", lambda: checkout)
    monkeypatch.setenv(sr.RUNTIME_ENV, str(override))
    monkeypatch.chdir(tmp_path)
    assert sr.candidate_runtime_dirs()[0] == override
    assert sr.find_gsap() == own
    assert sr.resolve_runtime_root() == override


def test_project_local_runtime_precedes_the_package_runtime(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    _gsap(checkout)
    project = tmp_path / "proj"
    local = _gsap(project)
    monkeypatch.setattr(sr, "package_checkout_root", lambda: checkout)
    assert sr.find_gsap(project) == local


def test_legacy_env_vars_keep_working(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    _gsap(checkout)
    legacy = tmp_path / "legacy-gsap.js"
    legacy.write_text("/* gsap */", encoding="utf-8")
    cache = tmp_path / "hf-cache"
    monkeypatch.setattr(sr, "package_checkout_root", lambda: checkout)
    monkeypatch.setenv(sr.GSAP_ENV, str(legacy))
    monkeypatch.setenv(sr.HF_CACHE_ENV, str(cache))
    assert sr.find_gsap(tmp_path) == legacy
    assert sr.hyperframes_cache(tmp_path) == cache


def test_runtime_override_beats_legacy_gsap_var(tmp_path, monkeypatch):
    override = tmp_path / "override"
    own = _runtime_gsap(override)
    legacy = tmp_path / "legacy.js"
    legacy.write_text("x", encoding="utf-8")
    monkeypatch.setenv(sr.RUNTIME_ENV, str(override))
    monkeypatch.setenv(sr.GSAP_ENV, str(legacy))
    assert sr.find_gsap(tmp_path) == own


def test_worktree_package_uses_the_main_checkout_runtime_without_naming_it(tmp_path, monkeypatch):
    main = tmp_path / "main"
    gsap = _gsap(main)
    worktree = tmp_path / "anywhere" / "wt"
    (worktree / "src").mkdir(parents=True)
    (worktree / "pyproject.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(sr, "package_checkout_root", lambda: worktree)
    monkeypatch.setattr(sr, "_git_common_dir", lambda start: main / ".git")
    monkeypatch.chdir(tmp_path)
    assert sr.find_gsap() == gsap


def test_resolver_sources_name_no_checkout_or_machine_path():
    text = (REPO / "src/video_edit_agent/bootstrap/shared_runtime.py").read_text(encoding="utf-8")
    for needle in ("D:\\", "C:\\Users", "/Users/", "worktrees\\", "creative-director"):
        assert needle not in text


# ---- strict HyperFrames availability from an external project directory -----------------------------------------------


def test_strict_hyperframes_available_from_an_external_directory(tmp_path, monkeypatch):
    from video_edit_agent.motion.hyperframes import adapter

    checkout = tmp_path / "checkout"
    _gsap(checkout)
    project = tmp_path / "external" / "project"
    project.mkdir(parents=True)
    monkeypatch.chdir(project)
    monkeypatch.setattr(sr, "package_checkout_root", lambda: checkout)
    monkeypatch.setattr(adapter, "is_available", lambda: True)
    r = cr.select_scene_renderer(cr.BACKEND_HYPERFRAMES, strict=True)  # the backend a locked scene records
    assert r.name == cr.BACKEND_HYPERFRAMES and r.is_available()
    assert r.runtime_info()["gsap_sha256"]


def test_strict_hyperframes_refuses_when_no_runtime_exists_anywhere(tmp_path, monkeypatch):
    from video_edit_agent.motion.hyperframes import adapter

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sr, "package_checkout_root", lambda: None)
    monkeypatch.setattr(adapter, "is_available", lambda: True)
    with pytest.raises(cr.RendererUnavailable, match="strict replay: no substitute"):
        cr.select_scene_renderer(cr.BACKEND_HYPERFRAMES, strict=True)


# ---- stable persisted paths ------------------------------------------------------------------------------------------


def test_persist_path_is_project_relative_inside_and_absolute_outside(tmp_path):
    base = tmp_path / "proj"
    inside = base / "input" / "raw" / "a b.mov"
    outside = tmp_path / "other" / "x.png"
    assert persist_path(inside, base) == "input/raw/a b.mov"
    assert persist_path(outside, base) == outside.as_posix()
    assert resolve_persisted("input/raw/a b.mov", base) == base / "input" / "raw" / "a b.mov"
    assert resolve_persisted(outside.as_posix(), base) == outside


def _edl(source: str) -> EDL:
    clip = EDLClip(source_file=source, source_in=0.0, source_out=2.0, timeline_in=0.0, timeline_out=2.0)
    return EDL(version=1, fps=30, width=1080, height=1920, clips=[clip])


def test_edl_source_paths_are_stable_whatever_the_cwd(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    media = proj / "input" / "raw" / "clip.mov"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"x")
    edl_path = media.parent / "edit" / "edl.json"
    monkeypatch.chdir(proj)  # the video was named relative to the project folder
    edl_io.save(_edl(os.path.join("input", "raw", "clip.mov")), edl_path)
    stored = json.loads(edl_path.read_text(encoding="utf-8"))["clips"][0]["source_file"]
    assert stored == "clip.mov"  # project-relative POSIX, no cwd-dependent text
    for cwd in (proj, tmp_path, tmp_path.parent):
        monkeypatch.chdir(cwd)
        assert Path(edl_io.load(edl_path).clips[0].source_file) == media


def test_edl_external_source_is_stored_normalized_absolute(tmp_path, monkeypatch):
    ext = tmp_path / "ext" / "clip.mov"
    ext.parent.mkdir()
    ext.write_bytes(b"x")
    edl_path = tmp_path / "proj" / "edit" / "edl.json"
    monkeypatch.chdir(ext.parent)
    edl_io.save(_edl("clip.mov"), edl_path)
    stored = json.loads(edl_path.read_text(encoding="utf-8"))["clips"][0]["source_file"]
    assert Path(stored).is_absolute() and Path(stored) == ext


def test_legacy_cwd_relative_edl_still_loads(tmp_path, monkeypatch):
    media = tmp_path / "v.mov"
    media.write_bytes(b"x")
    edl_path = tmp_path / "edit" / "edl.json"
    edl_path.parent.mkdir()
    edl_path.write_text(json.dumps(_edl("v.mov").model_dump(mode="json")), encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)
    assert Path(edl_io.load(edl_path).clips[0].source_file) == media


class _Handoff(FileHandoffBrandResolver):
    def is_available(self) -> bool:
        return True


def _kit_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    for name in ("logo-main.png", "backdrop.jpg"):
        (root / "brand").mkdir(parents=True, exist_ok=True)
        (root / "brand" / name).write_bytes(b"synthetic-" + name.encode())
    return root


def test_brand_request_paths_do_not_depend_on_the_cwd(tmp_path, monkeypatch):
    root = _kit_project(tmp_path)
    monkeypatch.chdir(root)
    kit = discover_brand_kit("brand")  # typed relative to the current directory
    edit = root / "edit"
    res = resolve_kit_brand(kit, edit, edit / "cache", resolver=_Handoff(edit))
    assert res.status == STATUS_AWAITING
    request = json.loads(res.request_path.read_text(encoding="utf-8"))
    paths = sorted(a["path"] for a in request["assets"])
    assert paths == ["brand/backdrop.jpg", "brand/logo-main.png"]  # project-relative, forward slashes
    for rel in paths:
        monkeypatch.chdir(tmp_path.parent)
        assert resolve_persisted(rel, root).is_file()


def test_project_root_is_the_same_however_the_video_is_named(tmp_path, monkeypatch):
    root = _kit_project(tmp_path)
    (root / "input" / "raw").mkdir(parents=True)
    video = root / "input" / "raw" / "v.mov"
    video.write_bytes(b"x")
    monkeypatch.chdir(root)
    rel = find_project_root(Path("input") / "raw" / "v.mov")
    monkeypatch.chdir(tmp_path)
    absolute = find_project_root(video)
    assert rel == absolute == root
