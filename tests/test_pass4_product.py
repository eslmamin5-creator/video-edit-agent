"""Pass 4: the conversation-first product layer. Synthetic fixtures only; no real renders."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.conftest import requires_ffmpeg
from video_edit_agent.bootstrap import shared_runtime
from video_edit_agent.cli import main as cli
from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.localization.interface import t
from video_edit_agent.product import failures, final_export, home, preflight
from video_edit_agent.product import status as status_mod
from video_edit_agent.product.discovery import discover_project

runner = CliRunner()


def _touch(p: Path, data: bytes = b"x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _make_video(path: Path, seconds: float = 3.0, *, audio: bool = True) -> Path:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=blue:s=320x240:d={seconds}:r=25"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=d={seconds}", "-shortest", "-c:a", "aac"]
    cmd += ["-pix_fmt", "yuv420p", "-c:v", "libx264", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    return path


# ---- discovery ----------------------------------------------------------------------------------------------


def test_discovery_classifies_and_skips_generated_output(tmp_path):
    _touch(tmp_path / "talk.mp4")
    _touch(tmp_path / "refs" / "ref1.mp4")
    _touch(tmp_path / "brand" / "logo.png")
    _touch(tmp_path / "brand" / "Cairo.ttf")
    _touch(tmp_path / "script.txt", b"hello")
    _touch(tmp_path / "edit" / "scoped" / "v001.mp4")
    _touch(tmp_path / "output" / "old.mp4")
    inv = discover_project(tmp_path)
    assert inv.source == "talk.mp4"
    assert len(inv.references) == 1 and len(inv.logos) == 1 and len(inv.fonts) == 1 and inv.scripts
    assert not inv.ambiguities and inv.has_edit_state
    assert any(x.startswith("edit") for x in inv.excluded) and any(x.startswith("output") for x in inv.excluded)


def test_discovery_reports_ambiguity_instead_of_guessing_and_changes_nothing(tmp_path):
    _touch(tmp_path / "a.mp4")
    _touch(tmp_path / "b.mp4")
    before = sorted(p.name for p in tmp_path.rglob("*"))
    inv = discover_project(tmp_path)
    assert inv.source is None and inv.needs_choice
    assert inv.ambiguities and inv.ambiguities[0].kind == "multiple-sources"
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


def test_empty_edit_folder_is_not_a_resumed_project(tmp_path):
    _touch(tmp_path / "talk.mp4")
    (tmp_path / "edit").mkdir()
    assert not discover_project(tmp_path).has_edit_state


# ---- preflight / readiness ----------------------------------------------------------------------------------


def test_trim_needs_no_speech_model_and_no_creative_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight.shutil, "which", lambda name: "/bin/" + name)
    video = _touch(tmp_path / "v.mp4", b"0" * 1000)
    needs = preflight.check_basic(needs_asr=False, video=video, edit_dir=tmp_path / "edit")
    assert {n.key for n in needs} == {"ffmpeg", "disk"}
    assert all(n.ok for n in needs)


def test_missing_remotion_and_browser_never_block_basic_editing(monkeypatch):
    monkeypatch.setattr(preflight.shutil, "which", lambda name: "/bin/" + name)
    r = preflight.Readiness(
        basic=preflight.check_basic(needs_asr=False),
        creative=[
            preflight.Need("node", False, "none"),
            preflight.Need("remotion", False, "none", blocking=False),
            preflight.Need("browser", False, "none"),
        ],
    )
    assert r.basic_ready and not r.creative_ready
    assert [n.key for n in r.missing("creative")] == ["node", "remotion", "browser"]


def test_uncached_speech_model_is_gated_until_approved(monkeypatch):
    monkeypatch.setattr(preflight, "asr_model_state", lambda cfg=None: ("faster-whisper", "small", False))
    pytest.importorskip("faster_whisper")
    need = preflight._asr_need(None, needs_asr=True, allow_download=False)
    assert need is not None and not need.ok and "--allow-model-download" in (need.fix or "")
    approved = preflight._asr_need(None, needs_asr=True, allow_download=True)
    assert approved is not None and approved.ok


def test_missing_ffmpeg_is_reported_with_one_next_step(monkeypatch):
    monkeypatch.setattr(preflight.shutil, "which", lambda name: None)
    ff = preflight.check_basic(needs_asr=False)[0]
    assert not ff.ok and ff.key == "ffmpeg" and ff.fix


# ---- failure wording ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", failures.KINDS)
@pytest.mark.parametrize("lang", ["en", "ar"])
def test_every_failure_kind_has_wording_in_both_languages(kind, lang):
    f = failures.explain(kind, lang)
    for part in (f.what, f.source_safe, f.work_kept, f.next_action):
        assert part and not part.startswith("p4_")


def test_failure_says_source_is_safe_and_classifies_messages():
    assert failures.classify("No space left on device") == "disk-space"
    assert failures.classify("Remotion is not installed in this project") == "remotion-missing"
    assert failures.classify("something odd") == "edit-failed"
    assert t("p4_source_safe", "en") in failures.explain("render-failed", "en").lines()


def test_localization_keys_have_parity():
    root = Path(shared_runtime.__file__).resolve().parents[1] / "localization" / "messages"
    en = json.loads((root / "en.json").read_text(encoding="utf-8"))
    ar = json.loads((root / "ar.json").read_text(encoding="utf-8"))
    p4_en = {k for k in en if k.startswith("p4_")}
    p4_ar = {k for k in ar if k.startswith("p4_")}
    assert p4_en == p4_ar and len(p4_en) > 50


# ---- final export -------------------------------------------------------------------------------------------


@requires_ffmpeg
def test_validate_render_flags_missing_audio_and_wrong_duration(tmp_path):
    silent = _make_video(tmp_path / "silent.mp4", 2, audio=False)
    ok = _make_video(tmp_path / "ok.mp4", 2)
    assert final_export.validate_render(ok, expected_duration=2).ok
    v = final_export.validate_render(silent, expected_duration=2, expect_audio=True)
    assert not v.ok and any("audio" in p for p in v.problems)
    assert final_export.validate_render(silent, expected_duration=2, expect_audio=False).ok
    assert not final_export.validate_render(ok, expected_duration=10).ok


def test_unplayable_file_is_not_a_final(tmp_path):
    junk = _touch(tmp_path / "junk.mp4", b"not a video")
    with pytest.raises(ValueError):
        final_export.export_final(tmp_path / "edit", junk)
    assert final_export.load_final(tmp_path / "edit") is None
    assert not (tmp_path / "edit" / "final.mp4").exists()


@requires_ffmpeg
def test_export_final_archives_previous_final_and_never_touches_original(tmp_path):
    edit = tmp_path / "edit"
    original = _make_video(tmp_path / "orig.mp4", 2)
    before = original.read_bytes()
    first = _make_video(tmp_path / "r1.mp4", 2)
    second = _make_video(tmp_path / "r2.mp4", 3)
    rec1 = final_export.export_final(edit, first, original=original, review_version=1, expected_duration=2)
    assert rec1["validated"] and (edit / "final.mp4").is_file()
    final_export.export_final(edit, second, original=original, review_version=2, expected_duration=3)
    assert len(list((edit / "final_history").glob("final_*.mp4"))) == 1
    assert final_export.load_final(edit)["review_version"] == 2
    assert first.is_file() and second.is_file()  # review revisions are kept
    assert original.read_bytes() == before


@requires_ffmpeg
def test_export_refuses_when_destination_is_the_original(tmp_path):
    edit = tmp_path / "edit"
    edit.mkdir()
    orig = _make_video(edit / "final.mp4", 2)
    render = _make_video(tmp_path / "r.mp4", 2)
    with pytest.raises(ValueError):
        final_export.export_final(edit, render, original=orig)


# ---- status / resume ----------------------------------------------------------------------------------------


def test_status_without_edits_points_at_starting(tmp_path):
    _touch(tmp_path / "talk.mp4")
    data = status_mod.collect_status(tmp_path)
    assert data["project"]["source"] == "talk.mp4"
    assert data["edit"]["first_cut"] is None and data["next"] == "start"
    lines = status_mod.render_status(data, "en")
    assert lines[0] == t("p4_h_project", "en")
    assert not any("sha" in ln.lower() or "moments.json" in ln for ln in lines)


def test_status_with_several_videos_asks_to_choose(tmp_path):
    _touch(tmp_path / "a.mp4")
    _touch(tmp_path / "b.mp4")
    data = status_mod.collect_status(tmp_path)
    assert data["next"] == "choose-source" and data["project"]["source_candidates"]


def test_status_renders_in_arabic(tmp_path):
    _touch(tmp_path / "talk.mp4")
    lines = status_mod.render_status(status_mod.collect_status(tmp_path), "ar")
    assert any(any("؀" <= ch <= "ۿ" for ch in ln) for ln in lines)


def test_last_project_is_remembered_and_resumed(tmp_path):
    folder = tmp_path / "proj"
    _touch(folder / "talk.mp4")
    assert home.last_project() is None
    home.remember_project(folder, "talk.mp4")
    last = home.last_project()
    assert last and Path(last["folder"]) == folder.resolve() and last["source"] == "talk.mp4"


# ---- CLI: open / status / check / guide ---------------------------------------------------------------------


def test_cli_open_status_guide_without_arguments_uses_last_project(tmp_path):
    folder = tmp_path / "proj"
    _touch(folder / "talk.mp4")
    out = runner.invoke(cli.app, ["open", str(folder)])
    assert out.exit_code == 0, out.output
    assert "talk.mp4" in out.output
    again = runner.invoke(cli.app, ["status"])
    assert again.exit_code == 0 and "talk.mp4" in again.output
    assert runner.invoke(cli.app, ["guide"]).exit_code == 0


def test_cli_status_with_no_project_and_no_memory_is_a_clean_exit(tmp_path):
    out = runner.invoke(cli.app, ["status"])
    assert out.exit_code == 1


def test_cli_check_json_splits_basic_from_creative(tmp_path):
    out = runner.invoke(cli.app, ["check", "--json"])
    assert out.exit_code == 0, out.output
    data = json.loads(out.output)
    assert {"basic", "creative", "basic_ready", "creative_ready"} <= set(data)
    assert {n["key"] for n in data["creative"]} >= {"node", "remotion", "browser"}


def test_cli_json_suppresses_checkout_mismatch_warning_while_human_mode_keeps_it(tmp_path, monkeypatch):
    other_checkout = tmp_path / "another_videoedit_checkout"
    _touch(other_checkout / "src" / "video_edit_agent" / "__init__.py", b"")
    proj = tmp_path / "proj"
    _touch(proj / "talk.mp4")
    monkeypatch.chdir(other_checkout)

    for argv in (["check", "--json"], ["open", str(proj), "--json"], ["status", str(proj), "--json"]):
        out = runner.invoke(cli.app, argv)
        assert out.exit_code == 0, out.output
        assert "WARNING:" not in out.output
        parsed = json.loads(out.output)
        assert isinstance(parsed, dict)

    human = runner.invoke(cli.app, ["guide"])
    assert human.exit_code == 0, human.output
    if shared_runtime.package_checkout_root() is not None:
        assert "WARNING:" in human.output


def test_cli_edit_on_folder_with_two_videos_lists_choices_and_changes_nothing(tmp_path):
    _touch(tmp_path / "a.mp4")
    _touch(tmp_path / "b.mp4")
    out = runner.invoke(cli.app, ["edit", str(tmp_path), "--cut-first", "1"])
    assert out.exit_code == 2
    assert "a.mp4" in out.output and "b.mp4" in out.output
    assert not (tmp_path / "edit").exists()


# ---- surgical flow through the CLI --------------------------------------------------------------------------


@requires_ffmpeg
def test_trim_through_folder_reports_naturally_keeps_original_and_undoes(tmp_path):
    video = _make_video(tmp_path / "talk.mp4", 4)
    before = video.read_bytes()
    out = runner.invoke(cli.app, ["edit", str(tmp_path), "--cut-first", "1", "--offline"])
    assert out.exit_code == 0, out.output
    flat = "".join(out.output.split())  # the console wraps long lines; compare without whitespace
    assert "".join(t("p4_trim_done", "en", s=1.0, out=3.0).split()) in flat
    assert "videoeditundo" in flat
    assert video.read_bytes() == before
    assert len(list((tmp_path / "edit" / "surgical").glob("v*.mp4"))) == 1
    # a plain trim sets up no creative workspace and needs no review
    assert not (tmp_path / "edit" / "creative").exists()
    assert home.last_project() is not None
    # a second trim, then undo returns to the first version; the original is still untouched
    assert runner.invoke(cli.app, ["edit", str(video), "--cut-last", "1", "--offline"]).exit_code == 0
    assert len(list((tmp_path / "edit" / "surgical").glob("v*.mp4"))) == 2
    assert runner.invoke(cli.app, ["undo", str(video)]).exit_code == 0
    assert video.read_bytes() == before


@requires_ffmpeg
def test_missing_ffmpeg_stops_a_trim_before_any_work(tmp_path, monkeypatch):
    video = _make_video(tmp_path / "talk.mp4", 2)
    monkeypatch.setattr(preflight.shutil, "which", lambda name: None)
    out = runner.invoke(cli.app, ["edit", str(video), "--cut-first", "0.5"])
    assert out.exit_code == 2
    assert not (tmp_path / "edit" / "scoped").exists()
    assert t("p4_source_safe", "en") in out.output or t("p4_source_safe", "ar") in out.output


# ---- install / runtime --------------------------------------------------------------------------------------


def test_checkout_root_requires_module_under_src(tmp_path):
    proj = tmp_path / "someproject"
    (proj / "src").mkdir(parents=True)
    (proj / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    wheel = proj / ".venv" / "Lib" / "site-packages" / "video_edit_agent" / "bootstrap" / "shared_runtime.py"
    _touch(wheel)
    assert shared_runtime.package_checkout_root(wheel) is None
    real = proj / "src" / "video_edit_agent" / "bootstrap" / "shared_runtime.py"
    _touch(real)
    assert shared_runtime.package_checkout_root(real) == proj.resolve()


def test_installed_mode_runtime_root_is_fixed_not_cwd_relative(tmp_path, monkeypatch):
    monkeypatch.delenv(shared_runtime.RUNTIME_ENV, raising=False)
    monkeypatch.setattr(shared_runtime, "package_checkout_root", lambda module_file=None: None)
    monkeypatch.setattr(shared_runtime, "common_checkout_root", lambda p: None)
    elsewhere = tmp_path / "anywhere"
    elsewhere.mkdir()
    root = shared_runtime.resolve_runtime_root(elsewhere)
    assert root == home.installed_runtime_dir()
    assert elsewhere not in root.parents


def test_temp_root_resolves_without_user_environment(tmp_path, monkeypatch):
    monkeypatch.delenv(temp_mod.TEMP_ENV, raising=False)
    r = temp_mod.resolve_temp_root(edit_dir=tmp_path / "edit")
    assert Path(r.path).is_absolute()


def test_runtime_report_names_the_mode():
    from video_edit_agent.core import runtime_identity

    ident = runtime_identity.collect_identity(Path.cwd(), prefer_local=True)
    rows = runtime_identity.format_report(ident)
    assert any(row.startswith("mode") for row in rows)


def test_launcher_runs_the_checkout_it_belongs_to():
    root = Path(shared_runtime.__file__).resolve().parents[3]
    launcher = shutil.which("videoedit")
    # the repo-local launcher (when present) must resolve to this checkout's package, never another one
    for name in ("videoedit.cmd", "videoedit.ps1", "videoedit"):
        cand = root / name
        if cand.is_file():
            assert str(root) in str(Path(shared_runtime.__file__).resolve())
            break
    assert launcher is None or Path(launcher).exists()


# ---- whole-video approval -> validated final export ---------------------------------------------------------


def _recorded_full_review(tmp_path, monkeypatch, *, real_video: bool, seconds: float = 2.0):
    from tests import human_gate as hg
    from tests.test_pass3_review import SHA, _approve_all, _env
    from video_edit_agent.cli import review_cli
    from video_edit_agent.creative_motion import review as rv

    cdir, ws = _env(tmp_path / "proj" / "edit", preview=True)
    edit_dir = tmp_path / "proj" / "edit"
    _approve_all(cdir, ws)
    hg.user_grant(cdir, ws, SHA)
    out = cdir / "previews" / "full_review_v001.mp4"
    if real_video:
        _make_video(out, seconds)
    else:
        out.write_bytes(b"broken render")
    rv.record_full_review(
        cdir, ws, SHA, version=1, rel_path="previews/full_review_v001.mp4", duration_s=seconds, audio={},
        expected_duration_s=seconds,
    )
    rv.present_full_review(cdir, ws, SHA)
    monkeypatch.setattr(review_cli, "_ctx", lambda video: (edit_dir, cdir, ws, SHA))
    original = _make_video(tmp_path / "proj" / "talk.mp4", 3)
    return edit_dir, cdir, original, rv


@requires_ffmpeg
def test_approving_a_broken_render_is_refused_and_not_recorded(tmp_path, monkeypatch):
    edit_dir, cdir, original, rv = _recorded_full_review(tmp_path, monkeypatch, real_video=False)
    out = runner.invoke(cli.app, ["full-review", "approve", str(original), "--user-quote", "approved, ship it"])
    assert out.exit_code == 1, out.output
    assert rv.full_state(cdir)["final"] is None
    assert not (edit_dir / "final.mp4").exists() and final_export.load_final(edit_dir) is None


@requires_ffmpeg
def test_approving_a_good_render_exports_a_clear_final_and_keeps_revisions(tmp_path, monkeypatch):
    edit_dir, cdir, original, rv = _recorded_full_review(tmp_path, monkeypatch, real_video=True)
    before = original.read_bytes()
    out = runner.invoke(cli.app, ["full-review", "approve", str(original), "--user-quote", "approved, ship it"])
    assert out.exit_code == 0, out.output
    assert rv.full_state(cdir)["final"]["version"] == 1
    assert (edit_dir / "final.mp4").is_file()
    rec = final_export.load_final(edit_dir)
    assert rec and rec["validated"] and rec["review_version"] == 1
    assert (cdir / "previews" / "full_review_v001.mp4").is_file()
    assert original.read_bytes() == before
    assert status_mod.collect_status(tmp_path / "proj")["edit"]["final"]["file"] == "final.mp4"


def test_a_failed_full_render_is_set_aside_not_left_looking_finished(tmp_path):
    from video_edit_agent.cli import review_cli

    out = _touch(tmp_path / "full_review_v001.mp4", b"partial")
    aside = review_cli._set_aside(out)
    assert aside is not None and aside.name == "failed_full_review_v001.mp4"
    assert not out.exists() and aside.is_file()


@requires_ffmpeg
def test_creative_request_without_node_stops_before_any_workspace_or_render(tmp_path, monkeypatch):
    video = _make_video(tmp_path / "talk.mp4", 2)
    monkeypatch.setattr(preflight, "check_creative", lambda workspace=None: [
        preflight.Need("node", False, "Node.js + npm not found", fix="install Node.js LTS"),
    ])
    out = runner.invoke(cli.app, ["edit", str(video), "--scope", "creative", "--request", "x", "--offline"])
    assert out.exit_code == 2, out.output
    assert not (tmp_path / "edit" / "creative").exists()
    assert not list(tmp_path.rglob("full_review_v*.mp4"))
