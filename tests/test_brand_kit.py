"""Generic unstructured brand-kit support: a project `brand/` folder of loose assets and no brand.yaml.

All fixtures are synthetic; nothing here names a real brand, font or layout."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from video_edit_agent.brand import kit as kit_mod
from video_edit_agent.brand import resolver as res_mod
from video_edit_agent.brand.kit import (
    UnsafeArchiveError,
    UnsafeDestinationError,
    discover_brand_kit,
    extract_font_archive,
    materialize_fonts,
)
from video_edit_agent.brand.loader import (
    SOURCE_BUILTIN,
    SOURCE_EXPLICIT,
    SOURCE_KIT,
    SOURCE_KIT_PENDING,
    SOURCE_PROJECT,
    resolve_brand_source,
    resolve_fonts_dir,
)
from video_edit_agent.brand.resolver import (
    STATUS_AWAITING,
    STATUS_NO_RESOLVER,
    BrandProfileRequest,
    BrandProfileResolver,
    BrandProfileSubmission,
    SubmittedColors,
    resolve_kit_brand,
)
from video_edit_agent.brand.schema import BrandTypography
from video_edit_agent.core.project_context import resolve_project_context
from video_edit_agent.creative.context import build_creative_context

PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic"


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _kit_project(tmp_path: Path) -> Path:
    """A project with a loose, unstructured brand folder (no brand.yaml, no logos/ subfolder)."""
    root = tmp_path / "proj"
    b = root / "brand"
    _write(b / "logo-primary.png", PNG + b"1")
    _write(b / "Company Logo alt.svg", b"<svg/>")
    _write(b / "nested" / "deep" / "wordmark.webp", b"webp")
    _write(b / "guide.pdf", b"%PDF-1.4 synthetic")
    _write(b / "backdrop.jpg", b"jpg-bg")
    _write(b / "Sans-Regular.ttf", b"ttf1")
    _write(b / "extra" / "Sans-Bold.otf", b"otf1")
    _write(root / "input" / "main.mp4", b"video")
    return root


def _fonts_zip(path: Path, members: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


class FakeResolver(BrandProfileResolver):
    """In-memory provider-neutral resolver recording what it was handed."""

    name = "fake"

    def __init__(self, answer: BrandProfileSubmission | None = None):
        self.answer = answer
        self.requests: list[BrandProfileRequest] = []

    def is_available(self) -> bool:
        return True

    def submit(self, request: BrandProfileRequest) -> str:
        self.requests.append(request)
        return request.request_id

    def collect(self, ticket: str) -> BrandProfileSubmission | None:
        if self.answer is None:
            return None
        return self.answer.model_copy(update={"request_id": ticket})


def _answer(logo: str | None = "logo-primary.png") -> BrandProfileSubmission:
    return BrandProfileSubmission(
        request_id="x", resolver="fake", name="Synthetic Co",
        colors=SubmittedColors(primary="#112233", secondary="#EEEEEE", accent="#FF8800"),
        typography=BrandTypography(arabic="Sans", latin="Sans"), logo_asset=logo,
        characteristics=["clean", "calm"], confidence={"colors.primary": 0.9},
    )


# 1-4 ------------------------------------------------------------------------------------------ discovery


def test_project_brand_without_yaml_is_discovered(tmp_path):
    kit = discover_brand_kit(_kit_project(tmp_path) / "brand")
    assert not kit.empty
    assert kit.summary() == {"logos": 3, "fonts": 2, "font_archives": 0, "brand_guides": 1, "visual_references": 1}


def test_loose_and_nested_logo_candidates_are_inventoried(tmp_path):
    kit = discover_brand_kit(_kit_project(tmp_path) / "brand")
    names = {a.rel_path for a in kit.logos}
    assert "Company Logo alt.svg" in names
    assert "nested/deep/wordmark.webp" in names  # no logos/ subfolder required, nesting is fine
    assert all(a.sha256 and not Path(a.rel_path).is_absolute() for a in kit.logos)


def test_direct_ttf_and_otf_fonts_are_discovered(tmp_path):
    kit = discover_brand_kit(_kit_project(tmp_path) / "brand")
    assert {a.rel_path for a in kit.fonts} == {"Sans-Regular.ttf", "extra/Sans-Bold.otf"}


def test_guide_pdf_and_backgrounds_are_inventoried_without_rendering(tmp_path, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda *_a, **_k: None)  # no Poppler / external tools needed
    kit = discover_brand_kit(_kit_project(tmp_path) / "brand")
    assert [a.rel_path for a in kit.guides] == ["guide.pdf"]
    assert [a.rel_path for a in kit.visual_references] == ["backdrop.jpg"]


# 5-6 ------------------------------------------------------------------------------------------ fonts / zip


def test_font_zip_is_extracted_safely_outside_the_repo(tmp_path):
    root = _kit_project(tmp_path)
    zip_path = _fonts_zip(root / "brand" / "fonts.zip", {"pack/Face-Regular.ttf": b"f1", "pack/readme.txt": b"no"})
    before = zip_path.read_bytes()
    kit = discover_brand_kit(root / "brand")
    assert [a.rel_path for a in kit.font_archives] == ["fonts.zip"]

    cache = tmp_path / "cache"
    folder = materialize_fonts(kit, cache)
    assert folder is not None and folder.is_relative_to(cache)
    assert not folder.resolve().is_relative_to(kit_mod._REPO_ROOT)
    assert {p.name for p in folder.iterdir()} == {"Face-Regular.ttf", "Sans-Regular.ttf", "Sans-Bold.otf"}
    assert zip_path.read_bytes() == before  # original untouched
    assert materialize_fonts(kit, cache) == folder  # deterministic / content-addressed


@pytest.mark.parametrize("evil", ["../escape.ttf", "/abs/escape.ttf", "a/../../escape.ttf", "c:/win/escape.ttf", "a\\..\\escape.ttf"])
def test_malicious_zip_entry_is_rejected_and_nothing_written(tmp_path, evil):
    archive = _fonts_zip(tmp_path / "evil.zip", {"ok.ttf": b"fine", evil: b"bad"})
    dest = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        extract_font_archive(archive, dest)
    assert not list(dest.rglob("*.ttf")) if dest.exists() else True
    assert not (tmp_path / "escape.ttf").exists()


def test_extraction_inside_the_repo_is_refused(tmp_path):
    archive = _fonts_zip(tmp_path / "a.zip", {"f.ttf": b"f"})
    with pytest.raises(UnsafeDestinationError):
        extract_font_archive(archive, kit_mod._REPO_ROOT / "tmp_should_not_exist")
    assert not (kit_mod._REPO_ROOT / "tmp_should_not_exist").exists()


def test_bad_archive_is_skipped_with_a_warning_other_fonts_survive(tmp_path):
    root = _kit_project(tmp_path)
    _write(root / "brand" / "broken.zip", b"not a zip")
    kit = discover_brand_kit(root / "brand")
    folder = materialize_fonts(kit, tmp_path / "cache")
    assert folder is not None and {p.name for p in folder.iterdir()} == {"Sans-Regular.ttf", "Sans-Bold.otf"}
    assert any("broken.zip" in w for w in kit.warnings)


# 7-9 ------------------------------------------------------------------------------------------- precedence


def test_brand_yaml_in_project_is_authoritative_over_kit(tmp_path):
    root = _kit_project(tmp_path)
    (root / "brand" / "brand.yaml").write_text("name: Explicit Yaml\ncolors:\n  primary: '#010203'\n", encoding="utf-8")
    fake = FakeResolver(_answer())
    src = resolve_brand_source(None, project_root=root, state_dir=root / "edit", resolver=fake)
    assert src.source == SOURCE_PROJECT and src.brand.name == "Explicit Yaml"
    assert fake.requests == []  # the kit resolver is never consulted


def test_explicit_brand_path_wins_over_project_discovery(tmp_path):
    root = _kit_project(tmp_path)
    ext = tmp_path / "external"
    ext.mkdir()
    (ext / "brand.yaml").write_text("name: External\n", encoding="utf-8")
    src = resolve_brand_source(None, brand_path=ext, project_root=root, state_dir=root / "edit", resolver=FakeResolver(_answer()))
    assert src.source == SOURCE_EXPLICIT and src.brand.name == "External"


def test_kit_wins_over_builtin_and_default(tmp_path):
    root = _kit_project(tmp_path)
    builtin = tmp_path / "brands"
    (builtin / "other").mkdir(parents=True)
    (builtin / "other" / "brand.yaml").write_text("name: other\n", encoding="utf-8")
    src = resolve_brand_source("other", project_root=root, builtin_root=builtin, state_dir=root / "edit",
                               resolver=FakeResolver(_answer()))
    assert src.source == SOURCE_KIT
    # without a kit the built-in still applies
    assert resolve_brand_source("other", project_root=tmp_path / "empty", builtin_root=builtin).source == SOURCE_BUILTIN


# 10-12 ------------------------------------------------------------------------------------------ resolver


def test_unstructured_kit_is_passed_to_the_provider_neutral_resolver(tmp_path):
    root = _kit_project(tmp_path)
    fake = FakeResolver(None)
    src = resolve_brand_source(None, project_root=root, state_dir=root / "edit", resolver=fake)
    assert src.blocked and src.status == STATUS_AWAITING
    (req,) = fake.requests
    roles = {a["role"] for a in req.assets}
    assert {"logo", "font", "brand_guide", "visual_reference"} <= roles
    assert all("sha256" in a for a in req.assets)


def test_inferred_profile_is_persisted_with_provenance_and_reused(tmp_path):
    root = _kit_project(tmp_path)
    state = root / "edit"
    src = resolve_brand_source(None, project_root=root, state_dir=state, resolver=FakeResolver(_answer()))
    assert src.source == SOURCE_KIT and src.brand.name == "Synthetic Co"
    doc = json.loads((state / "brand" / "resolved_profile.json").read_text(encoding="utf-8"))
    prov = doc["provenance"]
    assert prov["provider"] == "fake" and prov["source_assets"] and all(a["sha256"] for a in prov["source_assets"])
    assert prov["fields"]["colors.primary"] == {"origin": "inferred", "confidence": 0.9}
    assert doc["kit_fingerprint"] == src.kit.fingerprint and doc["profile_id"] == src.profile_id
    # a second run reads the persisted profile; the resolver is not asked again
    again = FakeResolver(None)
    src2 = resolve_brand_source(None, project_root=root, state_dir=state, resolver=again)
    assert src2.profile_id == src.profile_id and src2.brand.colors.primary == "#112233" and again.requests == []
    # a changed kit invalidates it
    _write(root / "brand" / "new-logo.png", PNG + b"2")
    src3 = resolve_brand_source(None, project_root=root, state_dir=state, resolver=again)
    assert src3.blocked and again.requests


def test_invalid_submission_is_rejected(tmp_path):
    root = _kit_project(tmp_path)
    bad = _answer(logo="not-in-kit.png")
    src = resolve_brand_source(None, project_root=root, state_dir=root / "edit", resolver=FakeResolver(bad))
    assert src.blocked and "logo_asset" in " ".join(src.notes)
    assert not (root / "edit" / "brand" / "resolved_profile.json").exists()


def test_unresolved_real_kit_never_silently_uses_the_neutral_default(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.delenv(res_mod.RESOLVER_ENV, raising=False)
    root = _kit_project(tmp_path)
    src = resolve_brand_source(None, project_root=root, state_dir=root / "edit")
    assert src.source == SOURCE_KIT_PENDING and src.status == STATUS_NO_RESOLVER and src.blocked


def test_pipeline_stops_clearly_when_kit_is_unresolved(tmp_path, monkeypatch):
    from video_edit_agent.core import pipeline as pipeline_mod

    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.delenv(res_mod.RESOLVER_ENV, raising=False)
    root = _kit_project(tmp_path)
    result = pipeline_mod.run_pipeline(root / "input" / "main.mp4", offline=True)
    assert result.final_output is None
    assert result.warnings and "unresolved" in result.warnings[0]


# 13-14 ------------------------------------------------------------------------------------------ same profile


def test_stable_edit_and_creative_director_receive_the_same_profile(tmp_path):
    root = _kit_project(tmp_path)
    video = root / "input" / "main.mp4"
    first = resolve_project_context(video, brand_resolver=FakeResolver(_answer()))
    second = resolve_project_context(video, brand_resolver=FakeResolver(None))  # reads the persisted profile
    assert first.brand_source.profile_id == second.brand_source.profile_id
    assert first.brand.model_dump(mode="json") == second.brand.model_dump(mode="json")

    review = root / "input" / "edit" / "review"
    cctx = build_creative_context(second, root / "input" / "edit", review)
    assert cctx.brand["profile_id"] == first.brand_source.profile_id
    assert cctx.brand["colors"]["primary"] == "#112233"
    ident = cctx.project_context["brand_identity_references"]
    assert ident["brand_guides"] == ["guide.pdf"] and ident["brand_backgrounds"] == ["backdrop.jpg"]
    # identity references are not editing-style references
    assert "guide.pdf" not in cctx.project_context["references"]
    assert resolve_fonts_dir(second.brand) is not None


def test_resolved_logo_and_fonts_point_at_the_kit(tmp_path):
    root = _kit_project(tmp_path)
    res = resolve_kit_brand(discover_brand_kit(root / "brand"), root / "edit", root / "edit" / "cache",
                            resolver=FakeResolver(_answer()))
    from video_edit_agent.brand.loader import resolve_brand_logo

    logo = resolve_brand_logo(res.brand)
    assert logo is not None and logo.name == "logo-primary.png"
    fonts = resolve_fonts_dir(res.brand)
    assert fonts is not None and {p.name for p in fonts.iterdir()} == {"Sans-Regular.ttf", "Sans-Bold.otf"}


# 15 -------------------------------------------------------------------------------------------- privacy


def test_nothing_private_is_written_into_the_repo(tmp_path):
    root = _kit_project(tmp_path)
    repo = kit_mod._REPO_ROOT

    def snapshot() -> set[Path]:
        return {p for d in ("src", "tests", "brands") if (repo / d).is_dir() for p in (repo / d).rglob("*")
                if p.is_file() and "__pycache__" not in p.parts}

    before = snapshot()
    resolve_project_context(root / "input" / "main.mp4", brand_resolver=FakeResolver(_answer()))
    after = snapshot()
    assert after == before
    assert (root / "input" / "edit" / "brand" / "resolved_profile.json").is_file()  # artifacts live in the project
