"""Milestone 3 Commit A4: Remotion execution contract, workspace staging/hashing, lint guards,
and read-only external skill conflict detection."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

from rich.console import Console

from video_edit_agent import creative_motion as cm
from video_edit_agent.cli import doctor
from video_edit_agent.core.schemas import EDL, EDLClip, Segment, Transcript, Word
from video_edit_agent.creative_motion import tools, workspace

REPO = Path(__file__).resolve().parents[1]
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _make_built_workspace(tmp_path: Path, monkeypatch) -> tuple[Path, Path, dict]:
    """Build a fast, ffmpeg-free creative workspace with real contract staging."""
    root = tmp_path / "proj"
    root.mkdir()
    clean_video = root / "clean.mp4"
    clean_video.write_bytes(b"synthetic-clean-video-bytes")
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir()

    fake_info = SimpleNamespace(fps=30.0, width=1080, height=1920, duration=4.0, has_audio=False)
    monkeypatch.setattr(workspace, "probe", lambda _p: fake_info)

    edl = EDL(
        version=1,
        fps=30.0,
        width=1080,
        height=1920,
        clips=[
            EDLClip(
                source_file=str(clean_video),
                source_in=0.0,
                source_out=4.0,
                timeline_in=0.0,
                timeline_out=4.0,
            )
        ],
    )
    transcript = Transcript(
        provider="faster-whisper",
        model="tiny",
        language="ar",
        duration=4.0,
        segments=[
            Segment(
                id="s0",
                start=0.0,
                end=2.0,
                text="يا جماعة النهارده",
                words=[
                    Word(word="يا", start=0.0, end=0.5, confidence=0.95),
                    Word(word="جماعة", start=0.5, end=1.2, confidence=0.95),
                    Word(word="النهارده", start=1.2, end=2.0, confidence=0.95),
                ],
            )
        ],
    )
    manifest = workspace.build_workspace(
        edit_dir=edit_dir,
        project_root=root,
        clean_video=clean_video,
        edl=edl,
        transcript=transcript,
        request="اعمل مونتاج احترافي",
        scoped_version=1,
    )
    return workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir), manifest


# ---- 1. Shipped execution contract & license review ---------------------------------------------------------


def test_all_execution_contract_files_exist_and_have_valid_sha256():
    gdir = cm.guidance_dir()
    expected_rels = (
        "02_remotion.md",
        *(f"{workspace.REMOTION_CONTRACT_DIRNAME}/{name}" for name in workspace.REMOTION_CONTRACT_FILES),
    )
    for rel in expected_rels:
        path = gdir / rel
        assert path.is_file(), f"Missing contract file: {rel}"
        assert path.read_text(encoding="utf-8").strip(), f"Empty contract file: {rel}"

    hashes = workspace.expected_execution_contract_hashes()
    assert set(hashes) == set(expected_rels)
    for rel, digest in hashes.items():
        assert _SHA256_RE.match(digest), f"{rel} digest is not 64-char hex sha256: {digest}"
        assert digest == workspace.file_sha256(gdir / rel)


def test_execution_contract_covers_required_sections_and_rules():
    gdir = cm.guidance_dir()
    rels = (
        "02_remotion.md",
        *(f"{workspace.REMOTION_CONTRACT_DIRNAME}/{name}" for name in workspace.REMOTION_CONTRACT_FILES),
    )
    combined = "\n\n".join((gdir / rel).read_text(encoding="utf-8") for rel in rels)
    lower = " ".join(combined.lower().split())

    # Motion grammar (§6.4 / §14.1)
    for needle in (
        "usecurrentframe",
        "interpolate",
        "spring",
        "anticipation",
        "overshoot",
        "stagger",
        "entrance",
        "build",
        "hold",
        "exit",
    ):
        assert needle in lower, f"Missing motion grammar concept: {needle}"

    # Compositing & mattes (§6.4 / §14.1)
    for needle in ("environment invasion", "contact shadow", "feathered"):
        assert needle in lower, f"Missing compositing concept: {needle}"

    # Arabic RTL & typography (§6.4 / §14.1)
    assert 'direction: "rtl"' in combined or "direction: 'rtl'" in combined or "direction: rtl" in lower
    assert "per-letter" in lower or "per letter" in lower

    # Audio & sync (§6.4 / §14.2)
    assert "voice clarity" in lower

    # Workspace & runtime (§6.4 / §14.2)
    for needle in ("staticfile", "shared_remotion", "npx remotion"):
        assert needle in lower, f"Missing runtime contract topic: {needle}"
    assert "videoedit studio" in lower


def test_third_party_notices_documents_remotion_contract_license_review():
    notices_path = REPO / "THIRD_PARTY_NOTICES.md"
    assert notices_path.is_file()
    text = notices_path.read_text(encoding="utf-8")
    lower = " ".join(text.lower().split())
    assert "remotion-best-practices" in lower
    assert "motion-design-skill" in lower
    assert "original" in lower
    assert "verbatim" in lower


# ---- 2. Workspace staging, manifest sha256, and INSTRUCTIONS.md ---------------------------------------------


def test_build_workspace_stages_contract_records_sha256_and_updates_instructions(tmp_path, monkeypatch):
    cdir, ws, manifest = _make_built_workspace(tmp_path, monkeypatch)

    expected = workspace.expected_execution_contract_hashes()
    ec = manifest["execution_contract"]
    assert ec["dir"] == "workspace/guidance/remotion_contract"
    assert ec["entry"] == "workspace/guidance/02_remotion.md"
    assert ec["complete"] is True
    assert set(ec["files"]) == set(expected)

    for rel, digest in expected.items():
        staged = ws / "guidance" / rel
        assert staged.is_file(), f"Contract file not staged: {rel}"
        assert _SHA256_RE.match(ec["files"][rel])
        assert ec["files"][rel] == digest
        assert workspace.file_sha256(staged) == digest

    persisted = json.loads((cdir / "manifest.json").read_text(encoding="utf-8"))
    assert persisted["execution_contract"] == ec

    instr = (ws / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "guidance/02_remotion.md" in instr
    assert "guidance/remotion_contract/" in instr
    for fname in workspace.REMOTION_CONTRACT_FILES:
        assert fname in instr
    assert instr.index("guidance/remotion_contract/") < instr.index("Write Remotion TSX")


# ---- 3. Lint: contract completeness, staleness, determinism, and repo gates ---------------------------------


def test_lint_passes_execution_contract_checks_on_fresh_workspace(tmp_path, monkeypatch):
    cdir, _ws, manifest = _make_built_workspace(tmp_path, monkeypatch)
    findings = tools.lint(cdir, clean_sha=manifest["clean"]["sha"])
    codes = {f.code for f in findings}
    assert "execution-contract-missing" not in codes
    assert "execution-contract-stale" not in codes
    assert "nondeterministic-motion" not in codes
    assert "css-transition-animation" not in codes
    assert "forbidden-remotion-cli" not in codes


def test_lint_reports_missing_contract_file_and_deleted_guidance_dir(tmp_path, monkeypatch):
    cdir, ws, manifest = _make_built_workspace(tmp_path, monkeypatch)
    target = ws / "guidance" / "remotion_contract" / "motion_grammar.md"
    target.unlink()

    findings = tools.lint(cdir, clean_sha=manifest["clean"]["sha"])
    missing = [f for f in findings if f.code == "execution-contract-missing"]
    assert len(missing) == 1
    assert missing[0].level == "error"
    assert "motion_grammar.md" in missing[0].message

    # Removing the entire guidance directory on an initialized workspace must flag all 6 contract files.
    shutil.rmtree(ws / "guidance")
    findings_all = tools.lint(cdir, clean_sha=manifest["clean"]["sha"])
    missing_all = [f for f in findings_all if f.code == "execution-contract-missing"]
    assert len(missing_all) == 6
    assert all(f.level == "error" for f in missing_all)


def test_lint_reports_stale_when_staged_contract_is_modified(tmp_path, monkeypatch):
    cdir, ws, manifest = _make_built_workspace(tmp_path, monkeypatch)
    target = ws / "guidance" / "remotion_contract" / "arabic_rtl_and_typography.md"
    target.write_text(target.read_text(encoding="utf-8") + "\n<!-- tampered -->\n", encoding="utf-8")

    findings = tools.lint(cdir, clean_sha=manifest["clean"]["sha"])
    stale = [f for f in findings if f.code == "execution-contract-stale"]
    assert len(stale) == 1
    assert stale[0].level == "warning"
    assert "arabic_rtl_and_typography.md" in stale[0].message


def test_lint_flags_nondeterministic_motion_css_and_forbidden_remotion_cli(tmp_path, monkeypatch):
    cdir, ws, manifest = _make_built_workspace(tmp_path, monkeypatch)
    (ws / "src" / "BadScene.tsx").write_text(
        'import React from "react";\n'
        "export const BadScene: React.FC = () => {\n"
        "  const jitter = Math.random();\n"
        "  setTimeout(() => {}, 100);\n"
        '  const cmd = "npx remotion render src/index.ts Main out.mp4";\n'
        '  return <div style={{transition: "opacity 0.3s", animation: "fade 1s"}}>{jitter}{cmd}</div>;\n'
        "};\n",
        encoding="utf-8",
    )

    findings = tools.lint(cdir, clean_sha=manifest["clean"]["sha"])
    by_code: dict[str, list[tools.Finding]] = {}
    for f in findings:
        by_code.setdefault(f.code, []).append(f)

    assert "nondeterministic-motion" in by_code
    assert len(by_code["nondeterministic-motion"]) >= 2
    assert all(f.level == "warning" for f in by_code["nondeterministic-motion"])

    assert "css-transition-animation" in by_code
    assert all(f.level == "warning" for f in by_code["css-transition-animation"])

    assert "forbidden-remotion-cli" in by_code
    assert all(f.level == "warning" for f in by_code["forbidden-remotion-cli"])


def test_lint_skips_contract_file_check_on_bare_legacy_workspace(tmp_path):
    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "public").mkdir()
    (ws / "package.json").write_text("{}", encoding="utf-8")
    (ws / "src" / "index.ts").write_text("", encoding="utf-8")
    (ws / "src" / "Root.tsx").write_text("", encoding="utf-8")
    (ws / "public" / "clean.mp4").write_bytes(b"x")
    (ws / "public" / "meta.json").write_text(
        json.dumps({"fps": 30, "durationInFrames": 60, "width": 320, "height": 568, "duration_s": 2.0}),
        encoding="utf-8",
    )
    codes = {f.code for f in tools.lint(cdir)}
    assert "execution-contract-missing" not in codes
    assert "execution-contract-stale" not in codes


# ---- 4. Doctor read-only external skill conflict detection --------------------------------------------------


def test_detect_external_skill_conflicts_detects_and_is_strictly_read_only(tmp_path):
    claude_skill = tmp_path / ".claude" / "skills" / "video-ad-editor" / "SKILL.md"
    codex_skill = tmp_path / ".codex" / "skills" / "remotion-best-practices" / "SKILL.md"
    agents_file = tmp_path / ".agents" / "skills" / "remotion-best-practices.md"
    unrelated = tmp_path / ".claude" / "skills" / "unrelated-skill" / "SKILL.md"

    for p, content in (
        (claude_skill, "# external video-ad-editor\n"),
        (codex_skill, "# external remotion-best-practices\n"),
        (agents_file, "# external remotion-best-practices file\n"),
        (unrelated, "# unrelated\n"),
    ):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    before_snapshot = {
        p: (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(tmp_path.rglob("*"))
        if p.is_file()
    }

    conflicts = doctor.detect_external_skill_conflicts(home_dir=tmp_path)
    names = [c.skill_name for c in conflicts]
    assert "video-ad-editor" in names
    assert names.count("remotion-best-practices") == 2
    assert len(conflicts) == 3
    for c in conflicts:
        assert c.path and c.reason
        assert "remotion_contract" in c.guidance and "videoedit studio" in c.guidance

    after_snapshot = {
        p: (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(tmp_path.rglob("*"))
        if p.is_file()
    }
    assert after_snapshot == before_snapshot


def test_detect_external_skill_conflicts_empty_when_no_conflicts(tmp_path):
    unrelated = tmp_path / ".claude" / "skills" / "custom-helper" / "SKILL.md"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_text("# harmless\n", encoding="utf-8")

    assert doctor.detect_external_skill_conflicts(home_dir=tmp_path) == []


def test_print_doctor_report_warns_on_conflicts_without_mutating_external_files(tmp_path, monkeypatch):
    claude_skill = tmp_path / ".claude" / "skills" / "video-ad-editor" / "SKILL.md"
    codex_skill = tmp_path / ".codex" / "skills" / "remotion-best-practices" / "SKILL.md"
    for p, content in (
        (claude_skill, "external video-ad-editor body\n"),
        (codex_skill, "external remotion-best-practices body\n"),
    ):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    before_snapshot = {
        p: (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(tmp_path.rglob("*"))
        if p.is_file()
    }

    fake_matrix = {
        "ffmpeg": SimpleNamespace(name="ffmpeg", available=True, verified=True, detail="ok"),
        "ffprobe": SimpleNamespace(name="ffprobe", available=True, verified=True, detail="ok"),
        "faster-whisper": SimpleNamespace(name="faster-whisper", available=True, verified=True, detail="ok"),
        "gemini_key": SimpleNamespace(name="gemini_key", available=False, verified=None, detail="not set"),
        "elevenlabs_key": SimpleNamespace(name="elevenlabs_key", available=False, verified=None, detail="not set"),
    }
    monkeypatch.setattr(doctor, "capability_matrix_for_project", lambda _cwd: fake_matrix)
    monkeypatch.setattr(doctor, "load_state", lambda _cwd: None)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))

    console = Console(record=True, width=120)
    doctor.print_doctor_report(console)
    output = console.export_text()

    assert "video-ad-editor" in output
    assert "remotion-best-practices" in output
    assert "remotion_contract" in output
    assert "videoedit studio" in output
    assert "no external files were modified" in output.lower()

    after_snapshot = {
        p: (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(tmp_path.rglob("*"))
        if p.is_file()
    }
    assert after_snapshot == before_snapshot


# ---- 5. Remotion kit components & updated contract guidance -------------------------------------------------


EXPECTED_KIT_COMPONENTS = (
    "KineticIntercutIntro.tsx",
    "LensFlareSweep.tsx",
    "KashidaBehindSubject.tsx",
    "GlossyPill3D.tsx",
    "AmbientOverlayRoom.tsx",
    "StudioPromptReveal.tsx",
    "BrandCard3D.tsx",
    "TelemetryBar.tsx",
)


def test_remotion_kit_components_are_original_clean_and_pass_lint(tmp_path, monkeypatch):
    cdir, ws, manifest = _make_built_workspace(tmp_path, monkeypatch)
    kit_dir = ws / "src" / "kit"
    assert (kit_dir / "index.ts").is_file()

    index_text = (kit_dir / "index.ts").read_text(encoding="utf-8")
    for fname in EXPECTED_KIT_COMPONENTS:
        comp_path = kit_dir / fname
        assert comp_path.is_file(), f"Missing kit component in workspace: {fname}"
        comp_name = fname[:-4]
        assert comp_name in index_text, f"{comp_name} missing from src/kit/index.ts"
        body = comp_path.read_text(encoding="utf-8")
        assert "Math.random" not in body, fname
        assert "staticFile(" not in body, fname
        assert not re.search(r"[\u0600-\u06ff]", body), f"Hardcoded Arabic found in {fname}"

    # Specific architectural invariants on kit components
    kashida_src = (kit_dir / "KashidaBehindSubject.tsx").read_text(encoding="utf-8")
    assert "applyBehindSubjectKashida" in kashida_src
    assert "behindSubjectYLayout" in kashida_src
    assert "../arabicKashida" in kashida_src

    room_src = (kit_dir / "AmbientOverlayRoom.tsx").read_text(encoding="utf-8")
    assert "0.72" in room_src and "matrix" in room_src

    prompt_src = (kit_dir / "StudioPromptReveal.tsx").read_text(encoding="utf-8")
    assert 'whiteSpace: "nowrap"' in prompt_src

    # Running tools.lint() over the freshly staged workspace with src/kit/ emits zero kit errors/warnings
    findings = tools.lint(cdir, clean_sha=manifest["clean"]["sha"])
    kit_findings = [f for f in findings if "src/kit/" in f.message]
    assert kit_findings == [], kit_findings


def test_guidance_docs_document_kit_snapshot_hook_audio_policy_and_bidi_nowrap():
    gdir = cm.guidance_dir()
    remotion_02 = (gdir / "02_remotion.md").read_text(encoding="utf-8")
    brief_03 = (gdir / "03_brief_and_qa.md").read_text(encoding="utf-8")
    audio_doc = (gdir / "remotion_contract" / "audio_and_sync.md").read_text(encoding="utf-8")
    arabic_doc = (gdir / "remotion_contract" / "arabic_rtl_and_typography.md").read_text(encoding="utf-8")

    assert "src/kit/" in remotion_02
    assert "videoedit studio snapshot" in remotion_02
    assert "videoedit studio snapshot" in brief_03

    assert "subtle-bed.wav" not in audio_doc
    assert "0.14" not in audio_doc
    assert "0.06" in audio_doc and "0.08" in audio_doc
    assert "0.70" in audio_doc and "0.90" in audio_doc
    assert "Strict Real-SFX" in audio_doc
    assert "check_voice_clarity" in audio_doc

    assert 'whiteSpace: "nowrap"' in arabic_doc
    assert "white-space: nowrap" in arabic_doc
