"""Generic product fixes (U3-U6, ASR policy): reference discovery, private brand loading, creative context
propagation and the review draft. Synthetic data only; nothing here knows a client, a brand or a benchmark."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_pipeline_review_mode import (  # noqa: F401
    pipeline_env,
    planned_specs,
    three_clip_edl,
)
from tests.test_v024_phase_c_creative import (
    LOGO,
    _decide,
    _edl,
    _FakeRenderer,
    _proposal,
    _submission,
    _transcript,
)
from video_edit_agent.advanced.refs import discover_refs
from video_edit_agent.brand.loader import (
    SOURCE_BUILTIN,
    SOURCE_DEFAULT,
    SOURCE_EXPLICIT,
    SOURCE_PROJECT,
    BrandNotFoundError,
    resolve_brand_source,
    resolve_logo_path,
)
from video_edit_agent.core import pipeline as pipeline_mod
from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.creative import builder
from video_edit_agent.creative import replay as dyn_replay
from video_edit_agent.creative import workflow as dyn
from video_edit_agent.creative.inspiration import load_library
from video_edit_agent.creative.models import AssetRef
from video_edit_agent.creative.scene_store import SceneStore
from video_edit_agent.review import locked_treatments as lt
from video_edit_agent.transcription.providers import faster_whisper as fw

REPO = Path(__file__).resolve().parents[1]


def _touch(p: Path, data: bytes = b"x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _brand_dir(path: Path, name: str = "acme-private") -> Path:
    path.mkdir(parents=True)
    (path / "brand.yaml").write_text(f"name: {name}\n", encoding="utf-8")
    (path / "logos").mkdir()
    (path / "logos" / "logo.png").write_bytes(b"\x89PNG-private")
    return path


def _listing(root: Path) -> set[str]:
    return {p.name for p in root.iterdir()} if root.exists() else set()


# ------------------------------------------------------------------ U4: reference discovery


def test_references_discovered_from_references_and_refs_folders(tmp_path):
    _touch(tmp_path / "references" / "one.png")
    _touch(tmp_path / "refs" / "two.mp4")
    inv = discover_refs(tmp_path)
    assert {p.name for p in inv.all_files} == {"one.png", "two.mp4"}
    assert len(inv.folders) == 2


def test_explicit_reference_path_is_used_and_not_duplicated(tmp_path):
    outside = tmp_path / "elsewhere"
    _touch(outside / "mood.png")
    project = tmp_path / "proj"
    _touch(project / "references" / "own.png")
    inv = discover_refs(project, explicit=outside)
    assert {p.name for p in inv.all_files} == {"mood.png", "own.png"}
    again = discover_refs(project, explicit=[outside, project / "references"])
    assert len(again.all_files) == 2
    single = discover_refs(project, explicit=outside / "mood.png")
    assert {p.name for p in single.all_files} == {"mood.png", "own.png"}


def test_no_reference_folders_is_an_empty_inventory(tmp_path):
    assert discover_refs(tmp_path).empty


# ------------------------------------------------------------------ U5: private brand loading


def test_private_external_brand_loaded_without_copying_into_the_repo(tmp_path):
    ext = _brand_dir(tmp_path / "private" / "mybrand")
    before = _listing(REPO / "brands")
    src = resolve_brand_source("mybrand", brand_path=ext, builtin_root=REPO / "brands")
    assert src.source == SOURCE_EXPLICIT and src.brand.name == "acme-private"
    assert resolve_logo_path(src.brand) == ext / "logos" / "logo.png"
    assert _listing(REPO / "brands") == before
    assert "source_dir" not in src.brand.model_dump()  # a private path never leaks into serialised data


def test_brand_precedence_explicit_then_project_then_builtin_then_default(tmp_path):
    builtin = tmp_path / "builtin"
    _brand_dir(builtin / "shared", "builtin-shared")
    project = tmp_path / "project"
    _brand_dir(project / "brand", "project-local")
    ext = _brand_dir(tmp_path / "ext", "explicit-one")

    got = resolve_brand_source("shared", brand_path=ext, project_root=project, builtin_root=builtin)
    assert got.source == SOURCE_EXPLICIT and got.brand.name == "explicit-one"
    got = resolve_brand_source("shared", project_root=project, builtin_root=builtin)
    assert got.source == SOURCE_PROJECT and got.brand.name == "project-local"
    got = resolve_brand_source("shared", project_root=tmp_path / "none", builtin_root=builtin)
    assert got.source == SOURCE_BUILTIN and got.brand.name == "builtin-shared"
    assert resolve_brand_source(None, builtin_root=builtin).source == SOURCE_DEFAULT
    with pytest.raises(BrandNotFoundError):
        resolve_brand_source("x", brand_path=tmp_path / "empty", builtin_root=builtin)


# ------------------------------------------------------------------ U3: creative context propagation


def test_automatic_creative_pass_receives_references_brand_and_assets(tmp_path, monkeypatch):
    from video_edit_agent.cli import main as cli

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    _touch(tmp_path / "references" / "look.png", b"\x89PNG-ref")
    _brand_dir(tmp_path / "brand", "local-brand")
    paths = ProjectPaths.for_source(video)
    (paths.edit_dir / "review").mkdir(parents=True)
    captured: dict = {}

    monkeypatch.setattr(cli, "_advanced_context_quiet", lambda v: (paths, paths.edit_dir / "review", _edl(), _transcript()))

    def fake_pass(review_dir, project_dir, edl, transcript, **kw):
        captured.update(kw)
        return "ok"

    monkeypatch.setattr("video_edit_agent.creative.auto.run_creative_pass", fake_pass)
    assert cli.run_creative_for(video, render_previews=False) == "ok"

    assert captured["brand"] and "local-brand" in json.dumps(captured["brand"])
    assert {"logo", "reference_frame"} <= {a.role for a in captured["assets"]}
    assert any("look.png" in s for s in captured["style_references"])
    assert captured["style_dna"]
    assert captured["project_context"]["brand_source"] == SOURCE_PROJECT
    for a in captured["assets"]:  # staged inside the project as safe relative names, never private paths
        assert not Path(a.path).is_absolute() and (paths.edit_dir / a.path).is_file()
    assert str(tmp_path) not in json.dumps(captured["brand"]) + json.dumps(captured["project_context"])


# ------------------------------------------------------------------ U6: review draft


@pytest.fixture
def draft_env(pipeline_env, monkeypatch):  # noqa: F811
    rendered: dict = {"overlays": None}

    def fake_render(plan, out, preset):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"render")
        rendered["overlays"] = len(plan.overlays)
        rendered["out"] = Path(out)
        return Path(out)

    def fake_base(edl, window, out):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"b")
        return Path(out)

    def fake_clip(scene, store, base, out, work, **kw):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"c")
        return Path(out)

    monkeypatch.setattr(pipeline_mod, "render_ffmpeg", fake_render)
    monkeypatch.setattr(dyn_replay, "render_base_clip", fake_base)
    monkeypatch.setattr(dyn_replay, "render_scene_clip", fake_clip)

    project = pipeline_env.parent
    review = ProjectPaths.for_source(pipeline_env).edit_dir / "review"
    review.mkdir(parents=True, exist_ok=True)
    (project / LOGO).write_bytes(b"\x89PNG-generic")
    prop = _decide([_proposal(assets=[AssetRef(role="logo", path=LOGO)])]).accepted[0]
    brief = builder.build_brief(prop, assets=[AssetRef(role="logo", path=LOGO)], library=load_library())
    scene = builder.scene_from_submission(
        _submission(), brief, SceneStore(review), project, scene_id="dyn_0000500", timeline_window=(0.5, 2.5),
        source_window=(0.5, 2.5), runtime={"hyperframes_cli": "hyperframes@0.8.46"},
    )
    lock = dyn.register_scene(review, scene)
    return {"video": pipeline_env, "review": review, "lock": lock, "scene": scene, "rendered": rendered}


def _the_lock(env) -> lt.LockedTreatment:
    (lk,) = [x for x in lt.load_locks(env["review"]).locks if x.treatment_id == env["lock"].treatment_id]
    return lk


def test_pending_scene_is_in_the_review_draft_and_recipe_hash_is_recorded(draft_env):
    res = pipeline_mod.run_pipeline(
        draft_env["video"], review_draft=True, scene_renderer=_FakeRenderer({"hyperframes_cli": "hyperframes@0.8.46"}), enable_broll=False, enable_motion=False,
    )
    assert res.final_output is None and res.draft_output is not None and res.draft_output.exists()
    assert res.draft_output.name == "draft.mp4" and "draft" in res.draft_output.parts
    manifest = json.loads((draft_env["review"] / "draft" / "draft_manifest.json").read_text(encoding="utf-8"))
    (entry,) = manifest["pending_scenes"]
    scene = draft_env["scene"]
    assert entry["treatment_id"] == draft_env["lock"].treatment_id and entry["status"] == lt.PENDING
    assert entry["recipe_hash"] == scene.recipe_hash == scene.compute_recipe_hash()
    assert entry["revision"] == draft_env["lock"].revision
    assert manifest["final"] is False
    assert draft_env["rendered"]["overlays"] >= 1  # the pending scene reached the render plan


def test_pending_scene_stays_unapproved_after_the_draft_even_with_yes(draft_env):
    from video_edit_agent.review import state as review_state

    res = pipeline_mod.run_pipeline(
        draft_env["video"], review=False, review_draft=True, scene_renderer=_FakeRenderer({"hyperframes_cli": "hyperframes@0.8.46"}),
        enable_broll=False, enable_motion=False,
    )
    assert res.draft_output is not None
    assert _the_lock(draft_env).approval_status == lt.PENDING
    assert not review_state.load_review_state(draft_env["review"]).ready_for_final_render  # --yes did not bypass
    assert not ProjectPaths.for_source(draft_env["video"]).final_mp4.exists()


def test_final_render_never_includes_or_approves_an_unapproved_scene(draft_env):
    res = pipeline_mod.run_pipeline(draft_env["video"], review=False, enable_broll=False, enable_motion=False)
    assert res.draft_output is None and res.final_output is not None
    assert draft_env["rendered"]["overlays"] == 0  # the pending scene is NOT drawn into the final
    assert _the_lock(draft_env).approval_status == lt.PENDING
    with pytest.raises(lt.LockedTreatmentFidelityError):  # and the render gate itself refuses it
        lt.require_renderable(_the_lock(draft_env))


# ------------------------------------------------------------------ ASR model selection


def test_auto_model_prefers_the_best_locally_cached_one(tmp_path):
    hub = tmp_path / "hub"
    assert fw.select_model("auto", [hub]) == fw.DEFAULT_MODEL  # nothing cached: the documented default
    for name in ("small", "medium"):
        snap = hub / f"models--Systran--faster-whisper-{name}" / "snapshots" / "abc"
        snap.mkdir(parents=True)
        (snap / "model.bin").write_bytes(b"w")
    assert fw.select_model("auto", [hub]) == "medium"
    assert fw.select_model("large-v3", [hub]) == "large-v3"  # an explicit choice always wins


def _cache_model(hub: Path, repo: str) -> None:
    snap = hub / ("models--" + repo.replace("/", "--")) / "snapshots" / "rev1"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"w")


def test_cached_turbo_is_detected_under_its_own_repository_owner(tmp_path):
    assert fw.model_repo("large-v3-turbo") == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert fw.model_repo("small") == "Systran/faster-whisper-small"
    _cache_model(tmp_path, "mobiuslabsgmbh/faster-whisper-large-v3-turbo")
    assert fw.cached_models([tmp_path]) == ["large-v3-turbo"]
    other = tmp_path / "wrong-owner"  # the turbo weights under the wrong owner are not mistaken for it
    _cache_model(other, "Systran/faster-whisper-large-v3-turbo")
    assert fw.cached_models([other]) == []


def test_auto_selects_turbo_when_best_cached_and_small_is_the_fallback(tmp_path):
    only_small = tmp_path / "a"
    _cache_model(only_small, "Systran/faster-whisper-small")
    assert fw.select_model("auto", [only_small]) == "small"
    both = tmp_path / "b"
    _cache_model(both, "Systran/faster-whisper-small")
    _cache_model(both, "mobiuslabsgmbh/faster-whisper-large-v3-turbo")
    assert fw.select_model("auto", [both]) == "large-v3-turbo"
    assert fw.MODEL_PREFERENCE == ("large-v3", "large-v2", "large-v3-turbo", "medium", "small")
    _cache_model(both, "Systran/faster-whisper-large-v3")
    assert fw.select_model("auto", [both]) == "large-v3"  # the documented preference order is unchanged


def test_explicit_model_wins_over_auto(tmp_path):
    _cache_model(tmp_path, "mobiuslabsgmbh/faster-whisper-large-v3-turbo")
    assert fw.select_model("medium", [tmp_path]) == "medium"
    assert fw.FasterWhisperProvider(model="small").model_size == "small"


def test_model_discovery_does_not_touch_the_network(tmp_path, monkeypatch):
    import socket

    def no_network(*_a, **_k):
        raise AssertionError("model discovery must not use the network")

    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    try:
        import faster_whisper.utils as fwu
        monkeypatch.setattr(fwu, "download_model", no_network)
    except ImportError:
        pass
    assert fw.select_model("auto", [tmp_path]) == fw.DEFAULT_MODEL
    fw.select_model("auto")  # the real cache locations, filesystem only
