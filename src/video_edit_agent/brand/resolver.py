"""Provider-neutral brand profile resolution for an unstructured brand kit.

When a project's `brand/` folder holds loose assets and no `brand.yaml`, Python only INVENTORIES them (`brand.kit`).
Deciding what the brand's colours, typeface and logo are is a judgement about pictures and a PDF, so it is delegated
to an external agent through the same asynchronous request/submission hand-off the Creative Director uses -- no LLM
API is called from here and no palette is guessed in deterministic code.

The agent's answer is validated, then PERSISTED in the project (`<edit>/brand/resolved_profile.json`, never in the
repository) together with its provenance (source asset hashes, provider, which fields were inferred, confidence).
Every later stage -- stable edit, captions, Creative Director, DynamicCreativeScenes -- reads that exact persisted
profile; it is not re-inferred per scene. A changed kit (different asset hashes) invalidates it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field

from video_edit_agent.brand.kit import BrandKit, UnsafeDestinationError, materialize_fonts
from video_edit_agent.brand.schema import Brand, BrandColors, BrandLogo, BrandTypography
from video_edit_agent.core.stable_paths import persist_path

RESOLVER_ENV = "VEA_BRAND_RESOLVER"
PROFILE_SCHEMA = 1
PROFILE_FILENAME = "resolved_profile.json"

STATUS_READY = "ready"
STATUS_AWAITING = "awaiting_brand_profile"
STATUS_NO_RESOLVER = "no_brand_resolver"
STATUS_INVALID = "invalid_brand_profile"

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class ResolverUnavailable(RuntimeError):
    pass


class BrandProfileRequest(BaseModel):
    request_id: str
    kit_fingerprint: str
    kit_summary: dict = Field(default_factory=dict)
    assets: list[dict] = Field(default_factory=list)  # role, name (kit-relative), sha256, size, path (to read it)
    instructions: str = ""
    response_schema: dict = Field(default_factory=dict)


class SubmittedColors(BaseModel):
    primary: str
    secondary: str
    accent: str | None = None


class BrandProfileSubmission(BaseModel):
    """What the resolver hands back. Colour values are hex; the logo must be one of the inventoried candidates."""

    request_id: str
    resolver: str
    name: str
    colors: SubmittedColors
    typography: BrandTypography = Field(default_factory=BrandTypography)
    logo_asset: str | None = None  # a kit-relative name taken from the request's logo candidates
    characteristics: list[str] = Field(default_factory=list)  # general brand visual character, plain words
    logo_rules: str | None = None
    avoid: list[str] = Field(default_factory=list)
    confidence: dict[str, float] = Field(default_factory=dict)  # field path -> 0..1
    notes: str = ""


class BrandProfileResolver(ABC):
    name: str = "resolver"

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def submit(self, request: BrandProfileRequest) -> str: ...

    @abstractmethod
    def collect(self, ticket: str) -> BrandProfileSubmission | None: ...


class FileHandoffBrandResolver(BrandProfileResolver):
    def __init__(self, state_dir: str | Path):
        self.root = Path(state_dir) / "brand"
        self.requests = self.root / "requests"
        self.submissions = self.root / "submissions"

    def _path(self, base: Path, ident: str) -> Path:
        if not _SAFE_ID.match(ident):
            raise ValueError(f"unsafe request id: {ident!r}")
        return base / f"{ident}.json"

    def submit(self, request: BrandProfileRequest) -> str:
        self.requests.mkdir(parents=True, exist_ok=True)
        self.submissions.mkdir(parents=True, exist_ok=True)
        self._path(self.requests, request.request_id).write_text(
            json.dumps(request.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )
        return request.request_id

    def collect(self, ticket: str) -> BrandProfileSubmission | None:
        path = self._path(self.submissions, ticket)
        if not path.is_file():
            return None
        return BrandProfileSubmission.model_validate(json.loads(path.read_text(encoding="utf-8")))


class ClaudeCodeBrandResolver(FileHandoffBrandResolver):
    """First adapter: the Claude Code skill reads the request (and the listed assets) and writes the submission."""

    name = "claude_code"

    def is_available(self) -> bool:
        return bool(os.environ.get("CLAUDECODE")) or os.environ.get(RESOLVER_ENV, "").lower() == self.name


_FACTORIES: dict[str, type[BrandProfileResolver]] = {}


def register_resolver(name: str, factory: type[BrandProfileResolver]) -> None:
    _FACTORIES[name] = factory


def resolve_resolver(state_dir: str | Path, name: str | None = None) -> BrandProfileResolver | None:
    wanted = name or os.environ.get(RESOLVER_ENV) or ""
    if wanted:
        gen = _FACTORIES[wanted](state_dir) if wanted in _FACTORIES else None  # type: ignore[call-arg]
        return gen if gen is not None and gen.is_available() else None
    for factory in _FACTORIES.values():
        gen = factory(state_dir)  # type: ignore[call-arg]
        if gen.is_available():
            return gen
    return None


register_resolver(ClaudeCodeBrandResolver.name, ClaudeCodeBrandResolver)


# ------------------------------------------------------------------------------------------------ resolution


@dataclass
class KitResolution:
    status: str
    brand: Brand | None = None
    profile_id: str = ""
    profile_path: Path | None = None
    request_path: Path | None = None
    notes: list[str] = field(default_factory=list)


_INSTRUCTIONS = (
    "Inspect the listed brand assets (logo candidates, brand-guide PDF, background/reference images, fonts) and "
    "describe THIS brand as a profile. Use only what the assets show: take colours from the guide or the logo, the "
    "typeface family from the guide or the supplied font files, and pick the logo candidate that is the primary "
    "identity mark. Write hex colours. Give a confidence (0..1) for every field you inferred and leave out what you "
    "cannot determine. `logo_asset` must be one of the asset names with role 'logo'. Brand identity is separate from "
    "any editing-style references: do not describe motion or editing style here."
)


def _profile_id(profile: dict) -> str:
    blob = json.dumps(profile, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:12]


def profile_path(state_dir: Path | str) -> Path:
    return Path(state_dir) / "brand" / PROFILE_FILENAME


def _attach_runtime(brand: Brand, kit: BrandKit, cache_dir: Path) -> Brand:
    fonts_dir = materialize_fonts(kit, cache_dir)
    return brand.model_copy(update={"source_dir": str(kit.folder), "fonts_dir": str(fonts_dir) if fonts_dir else None})


def _validate(sub: BrandProfileSubmission, kit: BrandKit, request_id: str) -> list[str]:
    problems: list[str] = []
    if sub.request_id != request_id:
        problems.append("submission answers a different request")
    if not sub.name.strip():
        problems.append("brand name is empty")
    for label, value in (("primary", sub.colors.primary), ("secondary", sub.colors.secondary), ("accent", sub.colors.accent)):
        if value is not None and not _HEX.match(value):
            problems.append(f"colour {label} is not a #RRGGBB hex value")
    if sub.logo_asset is not None and sub.logo_asset not in {a.rel_path for a in kit.logos}:
        problems.append("logo_asset is not one of the inventoried logo candidates")
    return problems


def _persist(sub: BrandProfileSubmission, kit: BrandKit, state_dir: Path) -> tuple[Brand, str, Path]:
    brand = Brand(
        name=sub.name.strip(),
        colors=BrandColors(primary=sub.colors.primary.upper(), secondary=sub.colors.secondary.upper(),
                           accent=sub.colors.accent.upper() if sub.colors.accent else None),
        typography=sub.typography,
        logo=BrandLogo(asset=sub.logo_asset),
        logo_rules=sub.logo_rules,
        avoid=list(sub.avoid),
        broll_aesthetic=", ".join(sub.characteristics) or None,
    )
    profile = brand.model_dump(mode="json")
    pid = _profile_id(profile)
    inferred = {
        "name": True, "colors.primary": True, "colors.secondary": True, "colors.accent": sub.colors.accent is not None,
        "typography.arabic": sub.typography.arabic is not None, "typography.latin": sub.typography.latin is not None,
        "logo.asset": sub.logo_asset is not None, "broll_aesthetic": bool(sub.characteristics),
    }
    doc = {
        "schema": PROFILE_SCHEMA,
        "kit_fingerprint": kit.fingerprint,
        "profile_id": pid,
        "profile": profile,
        "provenance": {
            "provider": sub.resolver,
            "source_assets": [a.to_dict() for a in kit.assets],
            "fields": {
                k: {"origin": "inferred", **({"confidence": sub.confidence[k]} if k in sub.confidence else {})}
                for k, was_inferred in inferred.items() if was_inferred
            },
            "explicit_fields": [],
            "notes": sub.notes,
        },
    }
    path = profile_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return brand, pid, path


def load_persisted_profile(kit: BrandKit, state_dir: Path | str) -> tuple[Brand, str, Path] | None:
    path = profile_path(state_dir)
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("schema") != PROFILE_SCHEMA or doc.get("kit_fingerprint") != kit.fingerprint:
            return None  # the kit changed (or an old format): resolve again rather than trust a stale profile
        return Brand.model_validate(doc["profile"]), str(doc["profile_id"]), path
    except (OSError, ValueError, KeyError):
        return None


def resolve_kit_brand(
    kit: BrandKit,
    state_dir: Path | str,
    cache_dir: Path | str,
    *,
    resolver: BrandProfileResolver | None = None,
) -> KitResolution:
    """The brand of an unstructured kit: the persisted profile when it still matches the kit, else a fresh one from
    the provider-neutral resolver. Never substitutes the neutral default for a real, unresolved kit."""
    state_dir, cache_dir = Path(state_dir), Path(cache_dir)
    try:
        persisted = load_persisted_profile(kit, state_dir)
        if persisted is not None:
            brand, pid, path = persisted
            return KitResolution(STATUS_READY, _attach_runtime(brand, kit, cache_dir), pid, path,
                                 notes=[f"brand profile {pid} (persisted in the project)"])

        resolver = resolver or resolve_resolver(state_dir)
        rid = f"brand_{kit.fingerprint[:12]}"
        if resolver is None:
            msg = (
                "a brand kit was found but there is no brand.yaml and no provider is available to resolve it; "
                "supply a brand.yaml (or --brand-path) or run with a creative provider"
            )
            return KitResolution(STATUS_NO_RESOLVER, notes=[msg])

        sub = resolver.collect(rid)
        if sub is None:
            request = BrandProfileRequest(
                request_id=rid, kit_fingerprint=kit.fingerprint, kit_summary=kit.summary(),
                assets=[{**a.to_dict(), "path": persist_path(a.path, state_dir.parent)} for a in kit.assets],
                instructions=_INSTRUCTIONS, response_schema=BrandProfileSubmission.model_json_schema(),
            )
            resolver.submit(request)
            req_dir = resolver.requests if isinstance(resolver, FileHandoffBrandResolver) else None
            return KitResolution(STATUS_AWAITING, request_path=(req_dir / f"{rid}.json") if req_dir else None,
                                 notes=[f"brand profile request {rid} submitted; re-run once the provider answers"])
        problems = _validate(sub, kit, rid)
        if problems:
            return KitResolution(STATUS_INVALID, notes=["brand profile submission rejected: " + "; ".join(problems)])
        brand, pid, path = _persist(sub, kit, state_dir)
        return KitResolution(STATUS_READY, _attach_runtime(brand, kit, cache_dir), pid, path,
                             notes=[f"brand profile {pid} resolved by {sub.resolver} and persisted in the project"])
    except UnsafeDestinationError as exc:
        return KitResolution(STATUS_INVALID, notes=[str(exc)])
