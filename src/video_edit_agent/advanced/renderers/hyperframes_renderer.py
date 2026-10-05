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
from video_edit_agent.advanced.fonts import resolve_font
from video_edit_agent.advanced.renderers.base import AdvancedShotRenderer, RendererUnavailable
from video_edit_agent.advanced.spec import COMPOSITION_LAYERS, AdvancedShotSpec

GSAP_ENV = "VEA_GSAP_PATH"  # explicit path to a local gsap.min.js
_VENDORED = Path(__file__).parent / "assets" / "gsap.min.js"


def _gsap_path() -> Path | None:
    """Local GSAP only (never a CDN): explicit env var, the vendored copy, or the project-local runtime cache."""
    env = os.environ.get(GSAP_ENV)
    local = Path.cwd() / ".runtime" / "vendor" / "gsap" / "node_modules" / "gsap" / "dist" / "gsap.min.js"
    for p in (Path(env) if env else None, _VENDORED, local):
        if p is not None and p.is_file():
            return p
    return None


def _npm_cache(workdir: Path) -> Path:
    """A stable, project-local npm cache (so the pinned CLI is fetched once, never into the global cache)."""
    env = os.environ.get("VEA_HF_CACHE")
    root = Path(env) if env else Path.cwd() / ".runtime" / "hyperframes-cache"
    try:
        root.mkdir(parents=True, exist_ok=True)
        return root
    except OSError:
        return workdir / "npm-cache"


def _css_font(path: Path | None) -> str:
    if path is None:
        return ""
    return f"@font-face{{font-family:'VEAShotFont';src:url('{path.name}');font-weight:100 900;}}"


def _composition(spec: AdvancedShotSpec, states: list[dict], font_name: str | None) -> str:
    """HyperFrames composition contract: `data-composition-id` root + ONE paused GSAP timeline on `window.__timelines`.

    Every frame's state comes from `advanced.curves` (shared with the Pillow backend and the compositor) and is baked
    into the timeline as per-frame sets, so seeking is exact and the speaker move and the beats stay in lock-step.
    """
    if spec.extra.get("composition") == COMPOSITION_LAYERS:
        return _layers_composition(spec, states, font_name)
    W, H = spec.frame
    ex, ey, ew, eh = spec.explainer.px(W, H)
    st, ty = spec.style, spec.typography
    dur = len(states) / spec.fps
    badge = round(ty.beat_px * 1.25)
    numbered = st.icon_style != "none"
    beats = "".join(
        f'<div class="beat" id="b{b.index}">'
        + (f'<span class="n" id="n{b.index}">{b.index + 1}</span>' if numbered else "")
        + f'<span class="t">{html.escape(b.text)}</span></div>'
        for b in spec.beats
    )
    family = "'VEAShotFont'," if font_name else ""
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8"/><meta name="viewport" content="width={W}, height={H}"/>
<script src="gsap.min.js"></script>
<style>
{_css_font(Path(font_name) if font_name else None)}
html,body{{margin:0;background:{st.background};font-family:{family}Tahoma,'Segoe UI',Arial,sans-serif;font-weight:700;}}
#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden;}}
#bg{{position:absolute;inset:0;background:linear-gradient({st.background},{st.background_2});}}
#panel{{position:absolute;left:{ex}px;top:{ey}px;width:{ew}px;height:{eh}px;display:flex;flex-direction:column;justify-content:center;gap:{round(ty.beat_px * 0.55)}px;}}
.bar{{width:22%;height:{max(8, round(ty.headline_px * 0.12))}px;background:{st.accent};border-radius:6px;margin-bottom:{round(ty.headline_px * 0.1)}px;}}
h1{{margin:0;color:{st.text};font-size:{ty.headline_px}px;line-height:{ty.line_height};text-align:right;}}
.beat{{display:flex;align-items:center;gap:{round(ty.beat_px * 0.4)}px;background:{st.card_fill};border-radius:{st.card_radius_px}px;padding:{round(ew * 0.06)}px;color:{st.text};font-size:{ty.beat_px}px;line-height:{ty.line_height};border:{max(st.card_border_px, 3)}px solid transparent;box-sizing:border-box;}}
.n{{flex:none;width:{badge}px;height:{badge}px;border-radius:50%;background:{st.muted};color:{st.background};display:grid;place-items:center;font-size:{round(ty.beat_px * 0.8)}px;}}
.t{{flex:1;text-align:right;}}
</style></head><body>
<div id="root" data-composition-id="main" data-width="{W}" data-height="{H}" data-start="0" data-duration="{dur:.3f}">
<div id="bg"></div><div id="panel"><div class="bar" id="bar"></div><h1 id="h">{html.escape(spec.headline)}</h1>{beats}</div></div>
<script>
const S={json.dumps(states)};const fps={spec.fps};const K={spec.motion.intensity};const SL=90*K;
const ACC={json.dumps(st.accent)},NONE="rgba(0,0,0,0)",MUTED={json.dumps(st.muted)};
window.__timelines=window.__timelines||{{}};
const tl=gsap.timeline({{paused:true}});
S.forEach((s,i)=>{{const t=i/fps;
 tl.set("#h",{{opacity:s.h[0],x:-s.h[1]*SL}},t);
 tl.set("#bar",{{opacity:s.h[0],x:-s.h[1]*SL}},t);
 s.b.forEach((v,k)=>{{
  tl.set("#b"+k,{{opacity:v[0],x:-v[1]*SL,borderColor:v[2]?ACC:NONE}},t);
  const n=document.getElementById("n"+k);if(n)tl.set(n,{{backgroundColor:v[2]?ACC:MUTED}},t);}});}});
tl.set("#root",{{}},{dur:.3f});
window.__timelines["main"]=tl;
</script></body></html>"""


def _layers_composition(spec: AdvancedShotSpec, states: list[dict], font_name: str | None) -> str:
    """Layered-glass composition for a contrast: one tilted glass layer per side, exactly one active at a time.

    No headline and no numbering. The active layer comes forward (scale, glow, accent edge, a progress line that
    fills while it is spoken) and the other recedes behind it; everything keeps drifting until the exit. Text is the
    verified spoken wording only. Arabic is never letter-spaced (it would break joining); the shaping is the browser's.
    """
    W, H = spec.frame
    ex, ey, ew, eh = spec.explainer.px(W, H)
    st, ty = spec.style, spec.typography
    dur = len(states) / spec.fps
    n = len(spec.beats)
    longest = max((len(b.text) for b in spec.beats), default=1)
    fs = round(min(ty.beat_px * 1.35, (ew * 0.8) / max(longest * 0.42, 1)))
    ph = round(eh * (0.62 / max(n, 1)))
    gap = round(eh * 0.07)
    layers = "".join(
        f'<div class="layer" id="L{b.index}" style="top:{round(eh * 0.5 - (n * ph + (n - 1) * gap) / 2 + b.index * (ph + gap))}px">'
        f'<div class="plate p2"></div><div class="plate p1"></div>'
        f'<div class="face"><span class="t">{html.escape(b.text)}</span><i class="prog" id="P{b.index}"></i></div></div>'
        for b in spec.beats
    )
    family = "'VEAShotFont'," if font_name else ""
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8"/><meta name="viewport" content="width={W}, height={H}"/>
<script src="gsap.min.js"></script>
<style>
{_css_font(Path(font_name) if font_name else None)}
html,body{{margin:0;background:{st.background};font-family:{family}Tahoma,'Segoe UI',Arial,sans-serif;font-weight:700;}}
#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden;}}
#bg{{position:absolute;inset:0;background:radial-gradient(ellipse 70% 38% at 30% 52%,{st.secondary}55,transparent 70%),linear-gradient({st.background},{st.background_2});}}
#stage{{position:absolute;left:{ex}px;top:{ey}px;width:{ew}px;height:{eh}px;perspective:1500px;}}
.layer{{position:absolute;left:0;width:{ew}px;height:{ph}px;transform-style:preserve-3d;opacity:0;}}
.plate,.face{{position:absolute;inset:0;border-radius:{st.card_radius_px}px;box-sizing:border-box;}}
.plate{{border:2px solid {st.secondary}66;background:{st.secondary}14;}}
.p1{{transform:translate({round(ew * 0.035)}px,{round(ph * 0.13)}px);}}
.p2{{transform:translate({round(ew * 0.07)}px,{round(ph * 0.26)}px);opacity:.55;}}
.face{{display:flex;align-items:center;justify-content:center;overflow:hidden;
 background:linear-gradient(135deg,rgba(255,255,255,.16),rgba(255,255,255,.05));border:3px solid {st.secondary};
 box-shadow:0 0 0 rgba(0,0,0,0);}}
.t{{color:{st.text};font-size:{fs}px;line-height:1.25;letter-spacing:0;word-spacing:normal;text-align:center;
 padding:0 {round(ew * 0.06)}px;text-rendering:geometricPrecision;}}
.prog{{position:absolute;bottom:0;right:0;height:{max(6, round(fs * 0.09))}px;width:0;background:{st.accent};}}
</style></head><body>
<div id="root" data-composition-id="main" data-width="{W}" data-height="{H}" data-start="0" data-duration="{dur:.3f}">
<div id="bg"></div><div id="stage">{layers}</div></div>
<script>
const S={json.dumps(states)};const fps={spec.fps};const K={spec.motion.intensity};const N={n};
const ACC={json.dumps(st.accent)},SEC={json.dumps(st.secondary)};
const tot=Array(N).fill(0);S.forEach(s=>s.b.forEach((v,k)=>{{if(v[2])tot[k]++;}}));
const act=Array(N).fill(0),done=Array(N).fill(0);
window.__timelines=window.__timelines||{{}};
const tl=gsap.timeline({{paused:true}});
S.forEach((s,i)=>{{const t=i/fps;
 s.b.forEach((v,k)=>{{
  act[k]+=(v[2]-act[k])*0.2;if(v[2])done[k]++;
  const a=act[k],al=v[0],rise=v[1];
  const drift=Math.sin(t*2.1+k*1.7)*7*K;
  const rank=(k-(N-1)/2);
  tl.set("#L"+k,{{opacity:al*(0.5+0.5*a),x:rise*70*K,y:rise*40*K+drift-a*16*K,scale:0.9+0.1*a,
   rotationY:-15+7*a,rotationX:5-3*a,transformPerspective:1500,zIndex:Math.round(a*10)+k}},t);
  const f=document.querySelector("#L"+k+" .face");
  tl.set(f,{{borderColor:a>0.5?ACC:SEC,boxShadow:"0 "+Math.round(24*a)+"px "+Math.round(70*a)+"px "+SEC+Math.round(15+95*a).toString(16).padStart(2,"0")}},t);
  tl.set("#P"+k,{{width:(tot[k]?Math.min(1,done[k]/tot[k]):0)*100+"%",opacity:a}},t);}});}});
tl.set("#root",{{}},{dur:.3f});
window.__timelines["main"]=tl;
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
                           "b": [[round(a, 4), round(s, 4), int(act >= 0.5)] for a, s, act in (beat_state(spec, b, t) for b in spec.beats)]})
        shutil.copyfile(gsap, proj / "gsap.min.js")
        font = resolve_font(spec.typography.font_family, Path(spec.extra["fonts_dir"]) if spec.extra.get("fonts_dir") else None,
                            bold=True, font_file=spec.typography.font_file)
        font_name = None
        if font is not None:
            shutil.copyfile(font, proj / font.name)
            font_name = font.name
        (proj / "index.html").write_text(_composition(spec, states, font_name), encoding="utf-8")
        out = (workdir / "hf_layer.mov").resolve()
        npx = shutil.which("npx")
        if npx is None:
            raise RendererUnavailable("npx not found")
        env = dict(os.environ, npm_config_cache=str(_npm_cache(workdir)))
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
