"""Shared-runtime migration, Remotion Studio browser review, and the caption presentation flow.

Synthetic fixtures only (no private project, no real Remotion, no network, no browser)."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests import human_gate as hg
from video_edit_agent.core import data_root as dr
from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import review as rv
from video_edit_agent.creative_motion import runtime as runtime_mod
from video_edit_agent.creative_motion import shared_remotion as sr
from video_edit_agent.creative_motion import studio_review as sv

SHA = "cleansha0001"
PKG = {"dependencies": {"remotion": "4.0.535", "react": "18.0.0"}, "devDependencies": {"typescript": "5.0.0"}}


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path / "data"
    monkeypatch.setenv(dr.DATA_ENV, str(r))
    monkeypatch.setenv("VIDEOEDIT_HOME", str(tmp_path / "home"))
    return r


def _install_shared(tmp_path: Path, version: str = "4.0.535") -> sr.Toolchain:
    """A stand-in installed shared runtime (no npm, no network)."""
    tc = sr.toolchain_for(PKG)
    nm = sr.node_modules_of(tc)
    (nm / ".bin").mkdir(parents=True)
    (nm / ".bin" / "remotion").write_text("x", encoding="utf-8")
    (nm / ".bin" / "remotion.cmd").write_text("x", encoding="utf-8")
    (nm / "remotion").mkdir()
    (nm / "remotion" / "package.json").write_text(json.dumps({"version": version}), encoding="utf-8")
    return tc


def _project(tmp_path: Path, *, local_version: str | None = "4.0.534"):
    """creative/ + workspace/ with a REAL local node_modules folder (what every old project has)."""
    cdir = tmp_path / "proj" / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "public").mkdir()
    (ws / "package.json").write_text(json.dumps(PKG), encoding="utf-8")
    (ws / "src" / "index.ts").write_text("export {};", encoding="utf-8")
    if local_version:
        nm = ws / "node_modules"
        (nm / "remotion").mkdir(parents=True)
        (nm / "remotion" / "package.json").write_text(json.dumps({"version": local_version}), encoding="utf-8")
        (nm / "keep.txt").write_text("precious", encoding="utf-8")
    return cdir, ws


# ---- REAL PROJECT RESOLVES THE SHARED RUNTIME ---------------------------------------------------------------


def test_migration_moves_local_node_modules_aside_and_links_shared(tmp_path, root):
    tc = _install_shared(tmp_path)
    cdir, ws = _project(tmp_path)
    assert sr.link_kind(ws) == "local"
    plan = sr.plan_migration(ws, cdir)
    assert plan.ok and plan.previous == "directory" and plan.local_version == "4.0.534"
    assert plan.shared_version == "4.0.535"
    assert not (cdir / sr.BACKUP_NAME).exists()  # planning changes nothing
    sr.migrate_workspace(ws, cdir)
    assert sr.link_kind(ws) == "shared"
    assert sr.is_installed(tc)
    # module resolution through the link reaches the shared package
    assert (ws / "node_modules" / "remotion" / "package.json").is_file()
    assert json.loads((ws / "node_modules" / "remotion" / "package.json").read_text())["version"] == "4.0.535"
    # recoverable: the original folder is intact and a note says how to put it back
    saved = cdir / sr.BACKUP_NAME
    assert (saved / "node_modules" / "keep.txt").read_text() == "precious"
    note = json.loads((saved / sr.MIGRATION_FILE).read_text(encoding="utf-8"))
    assert note["previous"] == "directory" and note["remotion"] == "4.0.534"
    info = sr.record(cdir, ws)
    assert info["kind"] == "shared" and (cdir / "runtime.json").is_file()
    assert str(tmp_path) not in (cdir / "runtime.json").read_text(encoding="utf-8")


def test_migration_is_idempotent_and_restorable(tmp_path, root):
    _install_shared(tmp_path)
    cdir, ws = _project(tmp_path)
    sr.migrate_workspace(ws, cdir)
    assert sr.migrate_workspace(ws, cdir).previous == "shared"
    # restore: drop the junction/symlink (target untouched), move the backup back
    link = ws / "node_modules"
    if link.is_symlink():
        os.unlink(link)
    else:
        os.rmdir(link)
    os.rename(cdir / sr.BACKUP_NAME / "node_modules", ws / "node_modules")
    assert (ws / "node_modules" / "keep.txt").read_text() == "precious"
    assert sr.node_modules_of(sr.toolchain_for(ws)).is_dir()  # shared runtime was never harmed


def test_migration_unlinks_a_foreign_link_without_touching_its_target(tmp_path, root):
    _install_shared(tmp_path)
    cdir, ws = _project(tmp_path, local_version=None)
    backup = tmp_path / "old_backup" / "node_modules"
    (backup / "remotion").mkdir(parents=True)
    (backup / "remotion" / "package.json").write_text(json.dumps({"version": "4.0.534"}), encoding="utf-8")
    (backup / "keep.txt").write_text("elsewhere", encoding="utf-8")
    sr._make_link(backup, ws / "node_modules")
    plan = sr.plan_migration(ws, cdir)
    assert plan.previous == "link" and plan.previous_target
    sr.migrate_workspace(ws, cdir)
    assert sr.link_kind(ws) == "shared"
    assert (backup / "keep.txt").read_text() == "elsewhere"


def test_migration_refuses_when_unsafe_and_never_installs(tmp_path, root, monkeypatch):
    cdir, ws = _project(tmp_path)
    monkeypatch.setattr(sr, "install", lambda *a, **k: pytest.fail("a migration must never install"))
    # the shared runtime is not installed: refused, nothing moved
    with pytest.raises(sr.SharedRuntimeError, match="not installed"):
        sr.migrate_workspace(ws, cdir)
    assert (ws / "node_modules" / "keep.txt").is_file() and not (cdir / sr.BACKUP_NAME).exists()
    # a different Remotion major is refused too
    _install_shared(tmp_path, version="5.0.0")
    with pytest.raises(sr.SharedRuntimeError, match="major"):
        sr.migrate_workspace(ws, cdir)
    assert (ws / "node_modules" / "keep.txt").is_file()


def test_existing_backup_is_never_overwritten(tmp_path, root):
    _install_shared(tmp_path)
    cdir, ws = _project(tmp_path)
    (cdir / sr.BACKUP_NAME / "node_modules").mkdir(parents=True)
    with pytest.raises(sr.SharedRuntimeError, match="backup"):
        sr.migrate_workspace(ws, cdir)
    assert (ws / "node_modules" / "keep.txt").is_file()


# ---- STUDIO REVIEW ------------------------------------------------------------------------------------------


class _FakeProc:
    def __init__(self, pid: int = 4242, exit_code: int | None = None):
        self.pid, self._code = pid, exit_code

    def poll(self):
        return self._code


class _Popen:
    def __init__(self, proc=None):
        self.calls: list[dict] = []
        self.proc = proc or _FakeProc()

    def __call__(self, cmd, **kw):
        self.calls.append({"cmd": cmd, **kw})
        return self.proc


@pytest.fixture
def ready(monkeypatch):
    """The browser / node / ffmpeg probes say 'fine'; only the workspace's Remotion link is real."""
    def fake_detect(workspace=None):
        cli = runtime_mod._remotion_cli(workspace) if workspace is not None else None
        rt = runtime_mod.StudioRuntime(node="v22", npm="10", ffmpeg=True, browser="chrome", browser_source="test")
        rt.remotion_cli = cli
        if cli is None:
            rt.problems.append("Remotion is not installed in the workspace")
        return rt

    monkeypatch.setattr(runtime_mod, "detect", fake_detect)


def _tree_digest(root_dir: Path, skip: set[str]) -> dict[str, str]:
    out = {}
    for p in sorted(root_dir.rglob("*")):
        if p.is_file() and p.name not in skip and "node_modules" not in p.parts:
            out[str(p.relative_to(root_dir))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_studio_review_uses_the_shared_runtime_and_detached_no_open(tmp_path, root, ready, monkeypatch):
    _install_shared(tmp_path)
    cdir, ws = _project(tmp_path)
    sr.migrate_workspace(ws, cdir)
    sr_install = monkeypatch.setattr(sr, "install", lambda *a, **k: pytest.fail("studio review must not install"))
    assert sr_install is None
    monkeypatch.setattr(runtime_mod, "install_dependencies", lambda *a, **k: pytest.fail("must not install"))
    popen = _Popen()
    temp = temp_mod.TempRoot(tmp_path / "scratch", "project")
    before_env = {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")}
    s = sv.start(ws, cdir, temp=temp, port=39417, popen=popen, port_open=lambda p: True, sleep=lambda s: None)
    assert s.url == "http://localhost:39417" or s.url.startswith("http://localhost:")
    call = popen.calls[0]
    assert call["cmd"][1:3] == ["studio", "src/index.ts"] and "--no-open" in call["cmd"]
    assert "render" not in call["cmd"]
    # it launched the CLI that lives behind the workspace link, i.e. the shared runtime
    assert Path(call["cmd"][0]).resolve().is_relative_to(sr.runtime_dir(sr.toolchain_for(ws)).resolve())
    assert Path(call["cwd"]) == ws
    # child-only scratch: the child env points at the project scratch, the parent's TEMP/TMP are unchanged
    assert call["env"]["TEMP"] == call["env"]["TMP"] == str(temp.path)
    assert {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")} == before_env
    assert sv.read_session(cdir).pid == 4242


def test_studio_review_changes_no_review_or_approval_state(tmp_path, root, ready):
    _install_shared(tmp_path)
    cdir, ws = _project(tmp_path)
    moments_mod.save(cdir, {"version": 1, "moments": [{"id": "m1", "start": 0.0, "end": 4.0, "concept": "c", "why": "w"}]})
    hg.decide_captions(cdir)
    h = rv.moment_hash(cdir, ws, SHA, moments_mod.find(moments_mod.load(cdir), "m1"))
    (cdir / "previews").mkdir()
    (cdir / "previews" / "moment-m1.mp4").write_bytes(b"mp4")
    moments_mod.record_preview(cdir, "m1", preview="previews/moment-m1.mp4", screenshots=[], current_hash=h)
    sr.migrate_workspace(ws, cdir)
    rv.moment_action(cdir, ws, SHA, "m1", "present")
    skip = {sv.SESSION_FILE, sv.LOG_FILE, "runtime.json"}
    before = _tree_digest(cdir, skip)
    stage_before = rv.resolve_moment(rv.sync(cdir, ws, SHA), "m1").stage
    sv.start(ws, cdir, temp=temp_mod.TempRoot(tmp_path / "s", "project"), port=39418, popen=_Popen(),
             port_open=lambda p: True, sleep=lambda s: None)
    # nothing the review state is made of moved; watching Studio is not an approval
    assert _tree_digest(cdir, skip) == before
    v = rv.resolve_moment(rv.sync(cdir, ws, SHA), "m1")
    assert v.stage == stage_before == rv.PRESENTED_FOR_REVIEW and v.stage != rv.USER_APPROVED
    assert v.status != rv.APPROVED
    assert rv.summary(cdir, ws, SHA).blockers


def test_studio_review_refuses_when_not_linked_and_installs_nothing(tmp_path, root, ready, monkeypatch):
    cdir, ws = _project(tmp_path, local_version=None)
    monkeypatch.setattr(sr, "install", lambda *a, **k: pytest.fail("must not install"))
    popen = _Popen()
    with pytest.raises(sv.StudioReviewError):
        sv.start(ws, cdir, temp=temp_mod.TempRoot(tmp_path / "s", "project"), popen=popen,
                 port_open=lambda p: True, sleep=lambda s: None)
    assert popen.calls == [] and not (ws / "node_modules").exists()
    assert not (cdir / sv.SESSION_FILE).exists()


def test_studio_review_reports_an_early_exit_with_the_log(tmp_path, root, ready):
    _install_shared(tmp_path)
    cdir, ws = _project(tmp_path)
    sr.migrate_workspace(ws, cdir)
    popen = _Popen(_FakeProc(exit_code=1))
    with pytest.raises(sv.StudioReviewError, match="exited"):
        sv.start(ws, cdir, temp=temp_mod.TempRoot(tmp_path / "s", "project"), port=39419, popen=popen,
                 port_open=lambda p: False, sleep=lambda s: None, wait_s=5)
    assert not (cdir / sv.SESSION_FILE).exists()


def test_cli_registers_studio_review_relink_and_caption_present():
    from video_edit_agent.cli.main import app

    r = CliRunner()
    out = r.invoke(app, ["studio", "--help"]).output
    for c in ("review", "relink"):
        assert c in out
    assert "present" in r.invoke(app, ["caption", "--help"]).output


# ---- CAPTION PRESENTATION / DISPLAY-ONLY OVERRIDES ------------------------------------------------------------


def _caption_env(tmp_path: Path):
    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "public").mkdir()
    (ws / "src" / "a.tsx").write_text("export const A = 1;", encoding="utf-8")
    ms = [{"id": f"m{i + 1}", "start": 10.0 * i, "end": 10.0 * i + 4, "concept": "c", "why": "w"} for i in range(2)]
    moments_mod.save(cdir, {"version": 1, "moments": ms})
    tp = ws / "public" / "transcript.json"
    tp.write_text(json.dumps({"segments": [
        {"id": "s0", "start": 1.2, "end": 3.4, "text": "إزيك يا باشا", "words": [
            {"word": "إزيك", "confidence": 0.9}, {"word": "يا", "confidence": 0.9}, {"word": "باشا", "confidence": 0.9}]},
        {"id": "s1", "start": 12.0, "end": 13.5, "text": "تمام كده", "words": [
            {"word": "تمام", "confidence": 0.9}, {"word": "كده", "confidence": 0.9}]},
    ]}, ensure_ascii=False), encoding="utf-8")
    return cdir, ws, tp


def test_include_requires_presentation_before_captions_count_as_reviewed(tmp_path):
    cdir, ws, tp = _caption_env(tmp_path)
    rv.set_caption_decision(cdir, "INCLUDE", "all references caption", user_quote="أيوه كابشن")
    rv.build_caption_blocks(cdir, tp)
    assert any("not presented" in b for b in rv.summary(cdir, ws, SHA).blockers)
    # approving something the user was never shown is refused, and a quote alone does not bypass it
    with pytest.raises(rv.ReviewError, match="not presented"):
        rv.caption_action(cdir, "1", "approve", user_quote=hg.QUOTE)
    rv.present_captions(cdir)
    assert not any("not presented" in b for b in rv.summary(cdir, ws, SHA).blockers)
    # presented is still not approved: nothing auto-approves captions
    assert all(c.status != rv.APPROVED for c in rv.caption_views(cdir))
    with pytest.raises(rv.ReviewError):
        rv.caption_action(cdir, "1", "approve")  # no user words
    assert rv.caption_action(cdir, "1", "approve", user_quote="الأول تمام")[0].status == rv.APPROVED


def test_rebuilding_blocks_invalidates_the_presentation(tmp_path):
    cdir, _ws, tp = _caption_env(tmp_path)
    rv.set_caption_decision(cdir, "INCLUDE", "x", user_quote="q")
    rv.build_caption_blocks(cdir, tp)
    rv.present_captions(cdir)
    assert rv.captions_presented(cdir)
    data = json.loads(tp.read_text(encoding="utf-8"))
    data["segments"][1]["text"] = "كلام تاني"
    data["segments"][1].pop("words")
    tp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    rv.build_caption_blocks(cdir, tp)
    assert not rv.captions_presented(cdir)


def test_a_display_edit_keeps_ids_and_times_and_does_not_unpresent(tmp_path):
    cdir, ws, tp = _caption_env(tmp_path)
    rv.set_caption_decision(cdir, "INCLUDE", "x", user_quote="q")
    rv.build_caption_blocks(cdir, tp)
    rv.present_captions(cdir)
    before = [(c.id, c.start, c.end, c.verbatim) for c in rv.caption_views(cdir)]
    transcript_bytes = tp.read_bytes()
    blocks_bytes = (cdir / rv.CAPTION_BLOCKS_FILE).read_bytes()
    c = rv.caption_action(cdir, "2", "revise", text="تمام كده يا فندم", user_quote="غير التاني إلى تمام كده يا فندم")[0]
    assert c.displayed == "تمام كده يا فندم" and c.verbatim == "تمام كده" and c.edited
    assert [(c.id, c.start, c.end, c.verbatim) for c in rv.caption_views(cdir)] == before  # stable ids/times
    assert tp.read_bytes() == transcript_bytes and (cdir / rv.CAPTION_BLOCKS_FILE).read_bytes() == blocks_bytes
    assert rv.captions_presented(cdir)
    # the edit reaches the artifact the composition renders; the other block still shows verbatim text
    doc = json.loads((ws / "public" / rv.DISPLAYED_CAPTIONS_FILE).read_text(encoding="utf-8"))
    shown = {x["id"]: x for x in doc["captions"]}
    assert shown[2]["text"] == "تمام كده يا فندم" and shown[2]["verbatim"] == "تمام كده" and shown[2]["edited"]
    assert shown[1]["text"] == "إزيك يا باشا" and not shown[1]["edited"]
    # reset returns to the verbatim text and rewrites the artifact
    rv.caption_action(cdir, "2", "reset")
    doc = json.loads((ws / "public" / rv.DISPLAYED_CAPTIONS_FILE).read_text(encoding="utf-8"))
    assert {x["id"]: x["text"] for x in doc["captions"]}[2] == "تمام كده"
    assert tp.read_bytes() == transcript_bytes


def test_a_caption_edit_makes_only_the_affected_moment_stale(tmp_path):
    cdir, ws, tp = _caption_env(tmp_path)
    rv.set_caption_decision(cdir, "INCLUDE", "x", user_quote="q")
    rv.build_caption_blocks(cdir, tp)
    for m in ("m1", "m2"):
        h = rv.moment_hash(cdir, ws, SHA, moments_mod.find(moments_mod.load(cdir), m))
        (cdir / "previews").mkdir(exist_ok=True)
        (cdir / "previews" / f"moment-{m}.mp4").write_bytes(b"mp4")
        moments_mod.record_preview(cdir, m, preview=f"previews/moment-{m}.mp4", screenshots=[], current_hash=h)
    rv.present_captions(cdir)
    rv.caption_action(cdir, "1", "revise", text="أهلا يا باشا", user_quote="غير الأول")  # inside m1 (0–4 s)
    s = rv.sync(cdir, ws, SHA)
    assert rv.resolve_moment(s, "m1").stale
    assert not rv.resolve_moment(s, "m2").stale


def test_caption_present_prints_stable_ids_and_timestamps(tmp_path, monkeypatch):
    from video_edit_agent.cli import review_cli

    cdir, ws, tp = _caption_env(tmp_path)
    rv.set_caption_decision(cdir, "INCLUDE", "x", user_quote="q")
    rv.build_caption_blocks(cdir, tp)
    monkeypatch.setattr(review_cli, "_ctx", lambda video: (tmp_path, cdir, ws, SHA))
    r = CliRunner().invoke(review_cli.caption_app, ["present", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert "[01] 00:01.20–00:03.40" in r.output and "[02] 00:12.00–00:13.50" in r.output
    assert "إزيك يا باشا" in r.output
    assert rv.captions_presented(cdir)
    assert all(c.status != rv.APPROVED for c in rv.caption_views(cdir))  # presenting never approves


def test_default_temp_environment_is_untouched_by_helpers(tmp_path):
    before = {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")}
    env = temp_mod.subprocess_env(temp_mod.TempRoot(tmp_path / "t", "project"))
    assert env["TEMP"] == str(tmp_path / "t")
    assert {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")} == before
    assert sys.platform  # keep the import used on every OS
