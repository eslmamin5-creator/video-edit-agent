"""The product's shared data root: one configurable place for the heavy, reusable, per-machine data.

  <data_root>/runtime/remotion/<toolchain-version>/   the ONE Remotion install every project links to
  <data_root>/cache/npm                                npm's download cache
  <data_root>/cache/models                             speech / vision models
  <data_root>/cache/browser                            browser downloads (Playwright / Puppeteer)
  <data_root>/cache/tmp                                scratch for product work that has no project of its own

Resolution (first hit wins), so a machine with a small system drive can move everything without a code change:
  1. `VIDEOEDIT_DATA_ROOT` environment variable (an explicit override: tests, portable installs),
  2. the persisted choice (`data_root.json` in the per-user folder, written by `videoedit data-root set`),
  3. a safe platform default: the per-user folder itself (`product.home.user_data_dir()`).

Nothing here hard-codes a drive. Nothing here mutates this process's environment, and the system TEMP/TMP are
never touched: `controlled_env` returns a COPY for child processes.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

DATA_ENV = "VIDEOEDIT_DATA_ROOT"
CONFIG_NAME = "data_root.json"
_SUBDIRS = ("runtime", "cache/npm", "cache/models", "cache/browser", "cache/tmp")


@dataclass(frozen=True)
class DataRoot:
    path: Path
    source: str  # "env" | "config" | "default"

    @property
    def runtime(self) -> Path:
        return self.path / "runtime"

    @property
    def remotion_runtime(self) -> Path:
        return self.path / "runtime" / "remotion"

    def cache(self, kind: str) -> Path:
        return self.path / "cache" / kind

    def describe(self) -> str:
        return f"{self.path}  [{self.source}]"


def config_path() -> Path:
    """Where the persisted choice lives. Tiny, and in the per-user folder so a fresh process always finds it."""
    from video_edit_agent.product.home import user_data_dir

    return user_data_dir() / CONFIG_NAME


def resolve() -> DataRoot:
    """Pure resolution: nothing is created."""
    env = os.environ.get(DATA_ENV, "").strip()
    if env:
        return DataRoot(Path(env).expanduser(), "env")
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        saved = str(data.get("data_root", "")).strip()
        if saved:
            return DataRoot(Path(saved).expanduser(), "config")
    except (OSError, ValueError, AttributeError):
        pass
    from video_edit_agent.product.home import user_data_dir

    return DataRoot(user_data_dir(), "default")


def set_data_root(path: Path | str) -> DataRoot:
    """Persists the choice and creates the folder skeleton."""
    root = Path(path).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    for sub in _SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)
    cfg = config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps({"data_root": str(root)}, ensure_ascii=False, indent=2), encoding="utf-8")
    return DataRoot(root, "config")


def apply_cache_env(env: dict[str, str]) -> dict[str, str]:
    """Points the download caches in `env` (mutated and returned) at the data root."""
    root = resolve()
    npm, models, browser = root.cache("npm"), root.cache("models"), root.cache("browser")
    for d in (npm, models, browser):
        d.mkdir(parents=True, exist_ok=True)
    env["npm_config_cache"] = str(npm)
    env["HF_HOME"] = str(models / "huggingface")
    env["TORCH_HOME"] = str(models / "torch")
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(browser)
    env["PUPPETEER_CACHE_DIR"] = str(browser)
    return env


def controlled_env(base: dict[str, str] | None = None, *, temp: Path | None = None) -> dict[str, str]:
    """A COPY of the environment whose download caches live under the data root.

    npm, Hugging Face / torch model downloads and browser downloads are redirected; TEMP/TMP/TMPDIR are set to
    `temp` when given (a project's own scratch) and are otherwise left alone. The caller's environment, and so the
    user's Windows TEMP/TMP, is never changed."""
    env = apply_cache_env(dict(os.environ if base is None else base))
    if temp is not None:
        Path(temp).mkdir(parents=True, exist_ok=True)
        for var in ("TEMP", "TMP", "TMPDIR"):
            env[var] = str(temp)
    return env


def models_dir() -> Path:
    return resolve().cache("models")


def whisper_root() -> Path:
    d = resolve().cache("models") / "whisper"
    d.mkdir(parents=True, exist_ok=True)
    return d


def tmp_dir() -> Path:
    d = resolve().cache("tmp")
    d.mkdir(parents=True, exist_ok=True)
    return d


__all__ = [
    "CONFIG_NAME",
    "DATA_ENV",
    "DataRoot",
    "apply_cache_env",
    "config_path",
    "controlled_env",
    "models_dir",
    "resolve",
    "set_data_root",
    "tmp_dir",
    "whisper_root",
]
