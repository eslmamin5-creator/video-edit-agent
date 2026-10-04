"""Optional HyperFrames backend (HTML/GSAP composition rendered by the HyperFrames CLI).

It is the preferred backend for rich, designer-grade motion, but it is OPTIONAL: it needs Node + npx, the pinned
HyperFrames CLI and a locally vendored `gsap.min.js` (the shared motion template pulls GSAP from a CDN, which is not
offline safe). When any of that is missing `is_available()` is False and selection falls back to the deterministic
Pillow backend -- the pipeline never fails because of it.

Motion parity: the composition receives the per-frame state baked from `advanced.curves` (the same functions the
Pillow backend and the compositor use), so entrances and the active beat line up with the speaker move.
"""
from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from video_edit_agent.advanced.curves import beat_state, frame_count, headline_state
from video_edit_agent.advanced.renderers.base import AdvancedShotRenderer, RendererUnavailable
from video_edit_agent.advanced.spec import AdvancedShotSpec

GSAP_ENV = "VEA_GSAP_PATH"  # explicit path to a local gsap.min.js
_VENDORED = Path(__file__).parent / "assets" / "gsap.min.js"


def _gsap_path() -> Path | None:
    env = os.environ.get(GSAP_ENV)
    for p in (Path(env) if env else None, _VENDORED):
        if p is not None and p.is_file():
            return p
    return None


def _composition(spec: AdvancedShotSpec, states: list[dict]) -> str:
    W, H = spec.frame
    ex, ey, ew, eh = spec.explainer.px(W, H)
    st, ty = spec.style, spec.typography
    beats = "".join(
        f'<div class="beat" id="b{b.index}"><span class="n">{b.index + 1}</span>'
        f'<span class="t">{html.escape(b.text)}</span></div>' for b in spec.beats
    )
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8"/><meta name="viewport" content="width={W}, height={H}"/>
<script src="gsap.min.js"></script>
<style>
html,body{{margin:0;background:{st.background};font-family:'{ty.font_family or 'Tahoma'}',Tahoma,'Segoe UI',Arial,sans-serif;}}
#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden;background:linear-gradient({st.background},{st.background_2});}}
#panel{{position:absolute;left:{ex}px;top:{ey}px;width:{ew}px;height:{eh}px;display:flex;flex-direction:column;justify-content:center;gap:28px;}}
h1{{margin:0;color:{st.text};font-size:{ty.headline_px}px;line-height:{ty.line_height};}}
.beat{{display:flex;align-items:center;gap:20px;background:{st.card_fill};border-radius:{st.card_radius_px}px;padding:26px;color:{st.text};font-size:{ty.beat_px}px;font-weight:700;}}
.n{{flex:none;width:{round(ty.beat_px * 1.25)}px;height:{round(ty.beat_px * 1.25)}px;border-radius:50%;background:{st.accent};color:{st.background};display:grid;place-items:center;}}
</style></head><body>
<div id="root" data-composition-id="main" data-width="{W}" data-height="{H}"><div id="panel"><h1 id="h">{html.escape(spec.headline)}</h1>{beats}</div></div>
<script>const S={json.dumps(states)};const fps={spec.fps};
window.__frame=(i)=>{{const s=S[Math.min(i,S.length-1)];
 const h=document.getElementById('h');h.style.opacity=s.h[0];h.style.transform='translateX('+(-s.h[1]*90)+'px)';
 s.b.forEach((v,k)=>{{const e=document.getElementById('b'+k);e.style.opacity=v[0];e.style.transform='translateX('+(-v[1]*90)+'px)';}});}};
</script></body></html>"""


class HyperFramesRenderer(AdvancedShotRenderer):
    name = "hyperframes"
    optional = True

    def is_available(self) -> bool:
        try:
            from video_edit_agent.motion.hyperframes import adapter
        except ImportError:
            return False
        return bool(adapter.is_available()) and _gsap_path() is not None

    def layer_frames(self, spec: AdvancedShotSpec, workdir: Path) -> Iterator[np.ndarray]:
        from video_edit_agent.motion.hyperframes import adapter

        gsap = _gsap_path()
        if gsap is None or not adapter.is_available():
            raise RendererUnavailable("HyperFrames or a local GSAP is not available")
        workdir = Path(workdir).resolve()
        proj = workdir / "hf_project"
        proj.mkdir(parents=True, exist_ok=True)
        t0 = spec.window[0]
        states = []
        for i in range(frame_count(spec)):
            t = t0 + i / spec.fps
            ha, hs = headline_state(spec, t)
            states.append({"h": [round(ha, 4), round(hs, 4)],
                           "b": [[round(a, 4), round(s, 4)] for a, s, _ in (beat_state(spec, b, t) for b in spec.beats)]})
        shutil.copyfile(gsap, proj / "gsap.min.js")
        (proj / "index.html").write_text(_composition(spec, states), encoding="utf-8")
        out = (workdir / "hf_layer.mov").resolve()
        npx = shutil.which("npx")
        if npx is None:
            raise RendererUnavailable("npx not found")
        env = dict(os.environ, npm_config_cache=str(workdir / "npm-cache"))
        try:
            r = subprocess.run(
                [npx, "--yes", adapter._CLI_PACKAGE, "render", str(proj), "-o", str(out), "-f", str(spec.fps),
                 "--format", "mov", "--quiet"],
                cwd=str(proj), env=env, capture_output=True, text=True, timeout=900, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RendererUnavailable(f"HyperFrames failed to run: {exc}") from exc
        if r.returncode != 0 or not out.exists():
            raise RendererUnavailable(f"HyperFrames render failed: {r.stderr[-400:]}")
        yield from _read_rgb(out, spec)


def _read_rgb(path: Path, spec: AdvancedShotSpec) -> Iterator[np.ndarray]:
    from video_edit_agent.advanced.pipes import decode_frames

    W, H = spec.frame
    yield from decode_frames(path, W, H, limit=frame_count(spec))
