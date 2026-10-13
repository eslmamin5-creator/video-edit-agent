"""One concise project status: PROJECT, RUNTIME, EDIT STATE and the next step.

`collect_status` returns plain data (the model reads it, the CLI prints it); `render_status` turns it into the
short localized lines a user sees. Internals (hashes, paths of moments.json, scope flags) are not part of it.
"""
from __future__ import annotations

from pathlib import Path

from video_edit_agent.localization.interface import t
from video_edit_agent.product import final_export
from video_edit_agent.product.discovery import discover_project


def _fmt_dur(seconds: float | None) -> str:
    if not seconds:
        return "?"
    m, s = divmod(round(seconds), 60)
    return f"{m}:{s:02d}" if m else f"{s}s"


def _project(target: Path) -> tuple[dict, Path | None, Path]:
    inv = discover_project(target)
    root = Path(inv.folder)
    src = (root / inv.source) if inv.source else None
    duration = None
    if src is not None and src.is_file():
        try:
            from video_edit_agent.core.media import probe

            duration = round(probe(src).duration, 1)
        except Exception:  # noqa: BLE001 - status must never fail on unreadable media
            duration = None
    data = {
        "folder": inv.folder, "source": inv.source, "source_candidates": inv.sources if not inv.source else [],
        "duration_s": duration, "references": len(inv.references), "brand_files": len(inv.logos) + len(inv.fonts)
        + len(inv.guides), "script": bool(inv.scripts), "ambiguities": [a.message for a in inv.ambiguities],
        "excluded": inv.excluded,
    }
    return data, src, root


def _runtime(root: Path, edit_dir: Path, ws: Path | None) -> dict:
    import shutil

    from video_edit_agent.core.config import AppConfig
    from video_edit_agent.core.temp_root import resolve_temp_root
    from video_edit_agent.product import preflight

    cfg = AppConfig.load(project_dir=root)
    provider, model, local = preflight.asr_model_state(cfg)
    tr = resolve_temp_root(config=cfg, edit_dir=edit_dir)
    free = tr.free_bytes()
    creative = preflight.check_creative(ws if ws is not None and ws.is_dir() else None)
    return {
        "asr": f"{provider} / {model}", "asr_local": local,
        "ffmpeg": shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None,
        "creative_ready": all(n.ok or not n.blocking for n in creative),
        "creative_missing": [n.key for n in creative if not n.ok],
        "temp_free_gb": None if free is None else round(free / 1024 ** 3, 1),
    }


def _edit_state(edit_dir: Path) -> dict:
    from video_edit_agent.core import scoped_edit
    from video_edit_agent.creative_motion import review as rv
    from video_edit_agent.creative_motion import workspace

    st: dict = {
        "first_cut": None, "captions": None, "moments": None, "blockers": None, "full": "none", "final": None,
        "creative": False,
    }
    cur = scoped_edit.current_version(edit_dir)
    if cur:
        st["first_cut"] = {"version": cur.get("n"), "duration_s": cur.get("duration_s")}
    manifest = workspace.load_manifest(edit_dir)
    if manifest is not None:
        st["creative"] = True
        if st["first_cut"] is None:
            st["first_cut"] = {"version": None, "duration_s": None}
        cdir, ws = workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir)
        try:
            s = rv.summary(cdir, ws, manifest["clean"]["sha"])
            c = s.counts()
            st["moments"] = {"approved": c.get(rv.APPROVED, 0), "total": len(s.moments)}
            if s.captions is not None:
                st["captions"] = {
                    "approved": sum(1 for x in s.captions if x.status == rv.APPROVED), "total": len(s.captions),
                }
            st["blockers"] = len(s.blockers)
            full = rv.full_state(cdir)
            vers = full.get("versions", [])
            if full.get("final"):
                st["full"] = f"approved:{int(full['final']['version'])}"
            elif vers:
                st["full"] = f"rendered:{int(vers[-1]['version'])}"
            elif full.get("permission"):
                st["full"] = "permitted"
            st["full_versions"] = len(vers)
        except Exception as exc:  # noqa: BLE001 - a damaged review file must not hide the rest of the status
            st["review_error"] = str(exc)
    fin = final_export.load_final(edit_dir)
    if fin:
        st["final"] = {"file": fin["file"], "duration_s": fin.get("duration_s")}
    return st


def _next_step(proj: dict, st: dict) -> str:
    if not proj["source"]:
        return "choose-source"
    if st["final"]:
        return "done"
    if st["creative"]:
        if st.get("review_error"):
            return "review-error"
        if (st["blockers"] or 0) > 0:
            return "review-moments"
        full = st["full"]
        if full == "none":
            return "ask-full-permission"
        if full == "permitted":
            return "render-full"
        if full.startswith("rendered"):
            return "approve-full"
        return "export"
    if st["first_cut"]:
        return "review-cut"
    return "start"


def collect_status(target: Path | str) -> dict:
    proj, _src, root = _project(Path(target))
    edit_dir = root / "edit"
    ws = edit_dir / "creative" / "workspace"
    data = {"project": proj, "runtime": _runtime(root, edit_dir, ws), "edit": _edit_state(edit_dir)}
    data["next"] = _next_step(proj, data["edit"])
    return data


def render_status(data: dict, lang: str = "en") -> list[str]:
    p, r, e = data["project"], data["runtime"], data["edit"]
    yes, no, none = t("p4_yes", lang), t("p4_no", lang), t("p4_none", lang)
    out = [t("p4_h_project", lang)]
    if p["source"]:
        out.append("  " + t("p4_source", lang, name=p["source"], dur=_fmt_dur(p["duration_s"])))
    else:
        out.append("  " + t("p4_no_source", lang))
        for m in p["ambiguities"]:
            out.append("  ! " + m)
        for c in p["source_candidates"]:
            out.append("    - " + c)
    out.append("  " + t(
        "p4_assets", lang, refs=p["references"] or none, brand=p["brand_files"] or none, script=yes if p["script"] else no,
    ))
    out.append(t("p4_h_runtime", lang))
    out.append("  " + t("p4_rt_asr", lang, v=r["asr"] + ("" if r["asr_local"] else " " + t("p4_rt_asr_dl", lang))))
    out.append("  " + t("p4_rt_ffmpeg", lang, v=t("p4_ready", lang) if r["ffmpeg"] else t("p4_missing", lang)))
    out.append("  " + t(
        "p4_rt_creative", lang,
        v=t("p4_ready", lang) if r["creative_ready"] else t("p4_needs_setup", lang) + " (" + ", ".join(r["creative_missing"]) + ")",
    ))
    if r["temp_free_gb"] is not None:
        out.append("  " + t("p4_rt_temp", lang, v=f"{r['temp_free_gb']} GB"))
    out.append(t("p4_h_edit", lang))
    fc = e["first_cut"]
    out.append("  " + t("p4_ed_first_cut", lang, v=(
        none if not fc else (f"v{fc['version']:03d}" if fc.get("version") else t("p4_ready", lang))
    )))
    if e["creative"]:
        cap = e["captions"]
        out.append("  " + t("p4_ed_captions", lang, v=none if cap is None else f"{cap['approved']}/{cap['total']}"))
        mo = e["moments"]
        out.append("  " + t("p4_ed_moments", lang, v=none if mo is None else f"{mo['approved']}/{mo['total']}"))
        out.append("  " + t("p4_ed_blockers", lang, n=e["blockers"] if e["blockers"] is not None else "?"))
        full = e["full"]
        label = {"none": t("p4_full_none", lang), "permitted": t("p4_full_permitted", lang)}.get(full)
        if label is None:
            kind, _, n = full.partition(":")
            label = t("p4_full_rendered" if kind == "rendered" else "p4_full_approved", lang, n=n)
        out.append("  " + t("p4_ed_full", lang, v=label))
    fin = e["final"]
    out.append("  " + t("p4_ed_final", lang, v=(t("p4_final_done", lang, file=fin["file"]) if fin else none)))
    out.append(t("p4_next", lang, v=t(f"p4_step_{data['next']}", lang)))
    return out


__all__ = ["collect_status", "render_status"]
