"""RC recovery: human approval provenance, the caption decision, treatment discipline and the shared runtime."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from tests import human_gate as hg
from video_edit_agent.core import data_root as dr
from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import review as rv
from video_edit_agent.creative_motion import runtime as runtime_mod
from video_edit_agent.creative_motion import shared_remotion as sr

SHA = "cleansha0001"
GUIDANCE = Path(__file__).resolve().parents[1] / "src" / "video_edit_agent" / "creative_motion" / "guidance"
PKG = {"dependencies": {"remotion": "4.0.1", "react": "18.0.0"}, "devDependencies": {"typescript": "5.0.0"}}


def _env(tmp_path: Path, n: int = 2, *, decide: bool = True):
    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "a.tsx").write_text("export const A = 1;", encoding="utf-8")
    ms = [{"id": f"m{i + 1}", "start": 10.0 * i, "end": 10.0 * i + 4, "concept": "c", "why": "w"} for i in range(n)]
    moments_mod.save(cdir, {"version": 1, "moments": ms})
    if decide:
        hg.decide_captions(cdir)
    for m in ms:
        h = rv.moment_hash(cdir, ws, SHA, moments_mod.find(moments_mod.load(cdir), m["id"]))
        (cdir / "previews").mkdir(exist_ok=True)
        (cdir / "previews" / f"moment-{m['id']}.mp4").write_bytes(b"mp4")
        moments_mod.record_preview(cdir, m["id"], preview=f"previews/moment-{m['id']}.mp4", screenshots=[],
                                   current_hash=h)
    return cdir, ws


def _view(cdir, ws, ref):
    return rv.resolve_moment(rv.sync(cdir, ws, SHA), ref)


# ---- APPROVAL ------------------------------------------------------------------------------------------------


def test_internal_qa_cannot_approve_and_stage_is_ready_for_review(tmp_path):
    cdir, ws = _env(tmp_path)
    v = _view(cdir, ws, "1")
    assert v.stage == rv.READY_FOR_REVIEW
    assert v.status != rv.APPROVED
    s = rv.summary(cdir, ws, SHA)
    assert s.blockers  # READY_FOR_REVIEW does not count toward blockers=0


def test_approval_needs_presentation_then_user_words(tmp_path):
    cdir, ws = _env(tmp_path)
    with pytest.raises(rv.ReviewError):
        rv.moment_action(cdir, ws, SHA, "1", "approve", user_quote=hg.QUOTE)  # never presented
    rv.moment_action(cdir, ws, SHA, "1", "present")
    assert _view(cdir, ws, "1").stage == rv.PRESENTED_FOR_REVIEW
    with pytest.raises(rv.ReviewError):
        rv.moment_action(cdir, ws, SHA, "1", "approve")  # no user quote
    with pytest.raises(rv.ReviewError):
        rv.moment_action(cdir, ws, SHA, "1", "approve", user_quote="   ")
    rv.moment_action(cdir, ws, SHA, "1", "approve", user_quote="ممتاز")
    v = _view(cdir, ws, "1")
    assert v.stage == rv.USER_APPROVED and v.status == rv.APPROVED
    assert v.approval["quote"] == "ممتاز" and v.approval["actor"] == "user"
    assert v.approval["hash"] and v.approval["at"]


def test_changed_source_makes_presentation_and_approval_stale(tmp_path):
    cdir, ws = _env(tmp_path)
    hg.user_approve(cdir, ws, SHA, "1")
    rv.moment_action(cdir, ws, SHA, "2", "present")
    (ws / "src" / "a.tsx").write_text("export const A = 2;", encoding="utf-8")
    v1, v2 = _view(cdir, ws, "1"), _view(cdir, ws, "2")
    assert v1.status != rv.APPROVED and v1.stage != rv.USER_APPROVED
    assert v2.stage != rv.PRESENTED_FOR_REVIEW and not v2.presented


def test_model_note_is_not_user_feedback(tmp_path):
    cdir, ws = _env(tmp_path)
    hg.user_approve(cdir, ws, SHA, "1")
    rv.moment_action(cdir, ws, SHA, "1", "note", note="make it smaller")  # no quote: an agent note only
    v = _view(cdir, ws, "1")
    assert v.status == rv.APPROVED
    assert v.agent_note == "make it smaller"
    rv.moment_action(cdir, ws, SHA, "1", "note", note="make it smaller", user_quote="خليه أصغر")
    assert _view(cdir, ws, "1").status == rv.NEEDS_REVISION


def test_legacy_approval_without_provenance_is_downgraded(tmp_path):
    cdir, ws = _env(tmp_path)
    hg.user_approve(cdir, ws, SHA, "1")
    path = cdir / "review.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for rec in data["moments"].values():
        rec.pop("approval", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    v = _view(cdir, ws, "1")
    assert v.status != rv.APPROVED and v.invalidated


def test_full_review_allow_and_approve_need_user_provenance(tmp_path):
    cdir, ws = _env(tmp_path)
    for ref in ("1", "2"):
        hg.user_approve(cdir, ws, SHA, ref)
    with pytest.raises(rv.ReviewError):
        rv.grant_full_review(cdir, ws, SHA)  # no quote
    hg.user_grant(cdir, ws, SHA)
    (cdir / "previews" / "full_review_v001.mp4").write_bytes(b"one")
    rv.record_full_review(cdir, ws, SHA, version=1, rel_path="previews/full_review_v001.mp4", duration_s=1,
                          audio={}, expected_duration_s=1)
    with pytest.raises(rv.ReviewError):
        rv.approve_full_review(cdir, ws, SHA, user_quote=hg.QUOTE)  # not presented
    rv.present_full_review(cdir, ws, SHA)
    with pytest.raises(rv.ReviewError):
        rv.approve_full_review(cdir, ws, SHA)  # presented but no quote
    rv.approve_full_review(cdir, ws, SHA, user_quote="تمام كده")
    final = rv.full_state(cdir)["final"]
    assert final["quote"] == "تمام كده"


# ---- CAPTIONS ------------------------------------------------------------------------------------------------


def test_undecided_captions_block_completion(tmp_path):
    cdir, ws = _env(tmp_path, decide=False)
    for ref in ("1", "2"):
        hg.user_approve(cdir, ws, SHA, ref)
    s = rv.summary(cdir, ws, SHA)
    assert any("caption" in b.lower() for b in s.blockers)
    with pytest.raises(rv.ReviewError):
        rv.grant_full_review(cdir, ws, SHA, user_quote=hg.QUOTE)
    hg.decide_captions(cdir)
    assert not rv.summary(cdir, ws, SHA).blockers


def test_exclude_records_reason_and_ask_user_needs_the_user(tmp_path):
    cdir, ws = _env(tmp_path, decide=False)
    rec = rv.set_caption_decision(cdir, "EXCLUDE", "references show no captions")
    assert rec["reason"] == "references show no captions"
    assert rv.summary(cdir, ws, SHA).caption_decision["decision"] == rv.EXCLUDE
    rv.set_caption_decision(cdir, "ASK_USER", "references conflict")
    assert any("caption" in b.lower() for b in rv.summary(cdir, ws, SHA).blockers)
    with pytest.raises(rv.ReviewError):
        rv.set_caption_decision(cdir, "INCLUDE", "agent decided")
    assert rv.set_caption_decision(cdir, "INCLUDE", "user asked", user_quote="أيوه كابشن")["decided_by"] == "user"
    with pytest.raises(rv.ReviewError):
        rv.set_caption_decision(cdir, "EXCLUDE", "")


def test_include_without_blocks_blocks_then_build_activates_path(tmp_path):
    cdir, ws = _env(tmp_path, decide=False)
    rv.set_caption_decision(cdir, "INCLUDE", "all references caption")
    assert any("caption" in b.lower() for b in rv.summary(cdir, ws, SHA).blockers)
    transcript = tmp_path / "t.json"
    transcript.write_text(json.dumps({"segments": [{"start": 0, "end": 2, "text": "إزيك يا باشا", "words": [
        {"word": "إزيك", "start": 0, "end": 1, "confidence": 0.9}, {"word": "يا", "start": 1, "end": 1.5},
        {"word": "باشا", "start": 1.5, "end": 2}]}]}), encoding="utf-8")
    blocks = rv.build_caption_blocks(cdir, transcript)
    assert blocks and rv.captions_active(cdir)
    assert "إزيك" in " ".join(b.get("text", "") for b in rv.caption_views(cdir) and blocks if isinstance(b, dict))


def test_reference_evidence_drives_the_recommendation():
    r = rv.recommend_caption_decision(references_total=3, references_with_captions=3)
    assert r["decision"] == rv.INCLUDE and r["strength"] == "strong"
    assert rv.recommend_caption_decision(references_total=3, references_with_captions=1)["decision"] == rv.ASK_USER
    assert rv.recommend_caption_decision(references_total=2, references_with_captions=0)["decision"] == rv.EXCLUDE
    assert rv.recommend_caption_decision(user_request="no", references_total=3,
                                         references_with_captions=3)["decision"] == rv.EXCLUDE


# ---- TREATMENT -----------------------------------------------------------------------------------------------


def test_guidance_requires_the_reference_audit_and_challenges():
    skill_dir = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "adaptive-visual-creative-director"
    skill_text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(skill_dir.rglob("*.md")))
    for needle in ("USE", "ADAPT", "DO NOT USE", "Contradiction audit", "Stronger-Idea Gate",
                   "INCLUDE / EXCLUDE / ASK_USER"):
        assert needle in skill_text, needle
    text = (GUIDANCE / "03_brief_and_qa.md").read_text(encoding="utf-8")
    assert ".claude/skills/adaptive-visual-creative-director/SKILL.md" in text
    for needle in ("USE", "ADAPT", "DO NOT USE", "contradiction check", "Stronger-Idea Gate",
                   "label, a chip, a box", "stronger semantic alternative",
                   "INCLUDE", "EXCLUDE", "ASK_USER", "stop\nand wait"):
        assert needle in text or needle.replace("\n", " ") in " ".join(text.split()), needle
    for forbidden in ("Brand A", "video 4", "Video 4"):
        assert forbidden not in text and forbidden not in skill_text


def test_lint_flags_a_brief_without_the_audit(tmp_path):
    from video_edit_agent.creative_motion import tools

    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "public").mkdir()
    (cdir / "brief.md").write_text("just a vibe", encoding="utf-8")
    for rel in ("package.json", "src/index.ts", "src/Root.tsx", "public/clean.mp4"):
        (ws / rel).write_text("x", encoding="utf-8")
    (ws / "public" / "meta.json").write_text(json.dumps({"duration_s": 5}), encoding="utf-8")
    codes = {f.code for f in tools.lint(cdir)}
    assert "no-treatment-audit" in codes
    (cdir / "brief.md").write_text("USE: x. ADAPT: y. DO NOT USE: z.", encoding="utf-8")
    assert "no-treatment-audit" not in {f.code for f in tools.lint(cdir)}


# ---- RUNTIME -------------------------------------------------------------------------------------------------


def _fake_npm(tmp_path: Path) -> str:
    """A stand-in `npm`: creates node_modules/.bin/remotion in its cwd, so no network is used."""
    script = tmp_path / "fake_npm.py"
    script.write_text(
        "import os, pathlib, sys\n"
        "nm = pathlib.Path.cwd() / 'node_modules' / '.bin'\n"
        "nm.mkdir(parents=True, exist_ok=True)\n"
        "(nm / 'remotion').write_text('x'); (nm / 'remotion.cmd').write_text('x')\n"
        "pathlib.Path.cwd().joinpath('npm_env.txt').write_text(\n"
        "    os.environ.get('npm_config_cache', '') + '|' + os.environ.get('TEMP', ''))\n",
        encoding="utf-8",
    )
    if sys.platform == "win32":
        bat = tmp_path / "fake_npm.cmd"
        bat.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
        return str(bat)
    sh = tmp_path / "fake_npm.sh"
    sh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
    sh.chmod(0o755)
    return str(sh)


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path / "data"
    monkeypatch.setenv(dr.DATA_ENV, str(r))
    monkeypatch.setenv("VIDEOEDIT_HOME", str(tmp_path / "home"))
    return r


def _ws(tmp_path: Path, name: str) -> Path:
    w = tmp_path / name / "workspace"
    w.mkdir(parents=True)
    (w / "package.json").write_text(json.dumps(PKG), encoding="utf-8")
    return w


def test_data_root_resolution_order(tmp_path, monkeypatch):
    monkeypatch.setenv("VIDEOEDIT_HOME", str(tmp_path / "home"))
    monkeypatch.delenv(dr.DATA_ENV, raising=False)
    assert dr.resolve().source == "default"
    dr.set_data_root(tmp_path / "saved")
    got = dr.resolve()
    assert got.source == "config" and got.path == tmp_path / "saved"
    assert (tmp_path / "saved" / "cache" / "npm").is_dir()
    monkeypatch.setenv(dr.DATA_ENV, str(tmp_path / "env"))
    assert dr.resolve().source == "env" and dr.resolve().path == tmp_path / "env"


def test_two_projects_share_one_runtime_and_no_local_node_modules(tmp_path, root):
    a, b = _ws(tmp_path, "p1"), _ws(tmp_path, "p2")
    tc = sr.toolchain_for(a)
    assert tc == sr.toolchain_for(b)
    with pytest.raises(sr.SharedRuntimeError):
        sr.install(tc, approved=False)
    sr.install(tc, approved=True, npm_cmd=_fake_npm(tmp_path))
    assert sr.is_installed(tc)
    assert sr.link_workspace(a, tc) == "shared" and sr.link_workspace(b, tc) == "shared"
    assert sr.link_kind(a) == "shared" and sr.link_kind(b) == "shared"
    assert runtime_mod._remotion_cli(a) is not None and runtime_mod._remotion_cli(b) is not None
    assert a.joinpath("node_modules").resolve() == b.joinpath("node_modules").resolve()
    # exactly one real install exists under the data root
    installs = [p for p in (root / "runtime" / "remotion").iterdir() if p.is_dir()]
    assert len(installs) == 1
    assert sr.describe(a)["toolchain"] == tc.version


def test_install_uses_controlled_roots_and_not_global_temp(tmp_path, root, monkeypatch):
    before = {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR", "npm_config_cache")}
    tc = sr.toolchain_for(PKG)
    target = sr.install(tc, approved=True, npm_cmd=_fake_npm(tmp_path))
    seen = (target / "npm_env.txt").read_text(encoding="utf-8")
    cache, temp = seen.split("|")
    assert Path(cache) == root / "cache" / "npm"
    assert Path(temp).is_relative_to(root)
    assert {k: os.environ.get(k) for k in before} == before  # this process's environment is untouched


def test_local_node_modules_is_never_replaced(tmp_path, root):
    w = _ws(tmp_path, "legacy")
    (w / "node_modules" / ".bin").mkdir(parents=True)
    (w / "node_modules" / ".bin" / "remotion").write_text("x")
    tc = sr.toolchain_for(w)
    assert sr.link_kind(w) == "local"
    assert runtime_mod.install_dependencies(w, approved=False) == "local"  # nothing downloaded, nothing changed
    assert sr.link_workspace(w, tc) == "local"
    assert (w / "node_modules" / ".bin" / "remotion").is_file()


def test_changed_dependencies_make_a_new_toolchain():
    other = {"dependencies": {"remotion": "4.0.2", "react": "18.0.0"}, "devDependencies": PKG["devDependencies"]}
    assert sr.toolchain_for(PKG).version != sr.toolchain_for(other).version


def test_subprocess_env_has_controlled_caches_without_touching_temp(tmp_path, root):
    scratch = tmp_path / "scratch"
    env = temp_mod.subprocess_env(scratch, base={"PATH": "x", "TEMP": "C:\\Windows\\Temp"})
    assert env["TEMP"] == str(scratch) and env["TMP"] == str(scratch)
    assert Path(env["npm_config_cache"]) == root / "cache" / "npm"
    assert Path(env["HF_HOME"]).is_relative_to(root / "cache" / "models")
    assert Path(env["PLAYWRIGHT_BROWSERS_PATH"]).is_relative_to(root / "cache")


def test_whisper_models_use_the_shared_cache_first(tmp_path, root):
    from video_edit_agent.transcription.providers import faster_whisper as fw

    assert dr.whisper_root() == root / "cache" / "models" / "whisper"
    assert fw._hub_dirs()[0] == root / "cache" / "models" / "whisper"


def test_surgical_path_does_not_need_remotion():
    import ast

    for mod in ("video_edit_agent.agents.assembler.pipeline", "video_edit_agent.core.data_root"):
        src = Path(__import__(mod, fromlist=["x"]).__file__).read_text(encoding="utf-8")
        names = {n.module for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
        assert not any("shared_remotion" in (m or "") or "creative_motion.runtime" in (m or "") for m in names)


def test_a_link_to_somewhere_else_is_left_alone(tmp_path, root):
    w = _ws(tmp_path, "linked")
    backup = tmp_path / "backup_nm"
    (backup / ".bin").mkdir(parents=True)
    (backup / ".bin" / "remotion").write_text("x")
    sr._make_link(backup, w / "node_modules")
    tc = sr.toolchain_for(w)
    assert sr.link_kind(w) == "local"  # a project's own link is not the shared runtime
    assert sr.link_workspace(w, tc) == "local"
    assert (w / "node_modules" / ".bin" / "remotion").is_file()
