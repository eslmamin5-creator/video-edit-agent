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

from video_edit_agent.advanced.curves import (
    ELEMENT_FIELDS,
    MARK_FIELDS,
    background_shift,
    beat_state,
    element_frame,
    explainer_geom,
    frame_count,
    headline_state,
    mark_frame,
    speaker_geom,
)
from video_edit_agent.advanced.fonts import resolve_font
from video_edit_agent.advanced.label_safety import LABEL_ANCHOR, label_font_px
from video_edit_agent.advanced.renderers.base import AdvancedShotRenderer, RendererUnavailable
from video_edit_agent.advanced.spec import (
    COMPOSITION_LAYERS,
    COMPOSITION_MULTI_STATE,
    AdvancedShotSpec,
)

GSAP_ENV = "VEA_GSAP_PATH"  # explicit path to a local gsap.min.js
_VENDORED = Path(__file__).parent / "assets" / "gsap.min.js"


def _gsap_path() -> Path | None:
    """Local GSAP only (never a CDN): explicit env var, the vendored copy, or the shared project-local runtime (this
    checkout's `.runtime`, or the main checkout's when running in a worktree)."""
    from video_edit_agent.bootstrap import shared_runtime

    env = os.environ.get(GSAP_ENV)
    for p in (Path(env) if env else None, _VENDORED):
        if p is not None and p.is_file():
            return p
    return shared_runtime.find_gsap()


def _npm_cache(workdir: Path) -> Path:
    """A stable, project-local npm cache shared by every worktree (the pinned CLI is fetched once, never into the
    global cache)."""
    from video_edit_agent.bootstrap import shared_runtime

    root = shared_runtime.hyperframes_cache()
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
    if spec.states:
        return _multi_state_composition(spec, states, font_name)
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


def _mix_hex(a: str, b: str, p: float) -> str:
    ca = [int(a.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#{:02X}{:02X}{:02X}".format(*(round(x + (y - x) * p) for x, y in zip(ca, cb, strict=True)))


def _layers_composition(spec: AdvancedShotSpec, states: list[dict], font_name: str | None) -> str:
    """Layered-glass composition for a contrast: one tilted glass layer per side, exactly one active at a time.

    No headline, no numbering and no invented text: only the verified spoken wording, plus purely graphic detail
    (depth ticks, registration marks). The canvas is near-black with the brand base and secondary only as
    light falloff. The active layer springs forward (overshoot, a short accent pulse, a light sweep) while the other
    recedes (smaller, dimmer, softly blurred); the whole stage shifts on the pivot and the layers converge just before
    the exit, so every state maps onto the contrast. Arabic is never letter-spaced; shaping is the browser's.
    """
    W, H = spec.frame
    ex, ey, ew, eh = spec.explainer.px(W, H)
    sx = spec.layout.rect.px(W, H)[0]
    overlap = max(ex + ew - sx, 0)  # layers tuck behind the speaker card: one integrated composition
    st, ty = spec.style, spec.typography
    dur = len(states) / spec.fps
    n = len(spec.beats)
    dark = _mix_hex(st.background, "#000000", 0.90)
    pad_r = overlap + round(ew * 0.035)
    textw = ew - pad_r - round(ew * 0.05)
    def _lines(text: str) -> list[str]:  # an intentional, balanced break: one word per line for two words, else halves
        words = text.split()
        if len(words) < 2:
            return words or [text]
        cut = (len(words) + 1) // 2
        return [" ".join(words[:cut]), " ".join(words[cut:])]

    longest_line = max((len(x) for b in spec.beats for x in _lines(b.text)), default=1)
    fs = round(min(ty.beat_px * 2.0, textw * 0.96 / max(longest_line * 0.44, 1)))
    ph = round(eh * (0.80 / max(n, 1)) * 0.72)
    gap = round(eh * 0.10)
    top0 = eh * 0.5 - (n * ph + (n - 1) * gap) / 2
    layers = "".join(
        f'<div class="layer" id="L{b.index}" style="top:{round(top0 + b.index * (ph + gap))}px">'
        f'<div class="plate p3"></div><div class="plate p2"></div><div class="plate p1"></div>'
        f'<div class="face"><i class="sweep" id="W{b.index}"></i><i class="tick"></i><i class="tick t2"></i>'
        f'<span class="reg r1"></span><span class="reg r2"></span>'
                f'<i class="bar" id="B{b.index}"></i>'
        f'<span class="t">{"<br>".join(html.escape(x) for x in _lines(b.text))}</span><i class="prog" id="P{b.index}"></i></div></div>'
        for b in spec.beats
    )
    family = "'VEAShotFont'," if font_name else ""
    r = st.card_radius_px
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8"/><meta name="viewport" content="width={W}, height={H}"/>
<script src="gsap.min.js"></script>
<style>
{_css_font(Path(font_name) if font_name else None)}
html,body{{margin:0;background:{dark};font-family:{family}Tahoma,'Segoe UI',Arial,sans-serif;font-weight:700;}}
#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden;}}
#bg{{position:absolute;inset:0;background:
 radial-gradient(ellipse 62% 30% at 22% 46%,{st.secondary}33,transparent 72%),
 radial-gradient(ellipse 85% 52% at 12% 62%,{st.background}d9,transparent 78%),
 radial-gradient(ellipse 120% 40% at 50% 112%,{st.background}99,transparent 70%),
 linear-gradient(172deg,{_mix_hex(st.background, "#000000", 0.80)},{dark} 55%,#020106);}}
#glow{{position:absolute;left:0;width:{ex + ew}px;top:{round(ey + eh * 0.22)}px;height:{round(eh * 0.56)}px;background:radial-gradient(ellipse 60% 50% at 38% 50%,{st.secondary}3d,transparent 72%);}}
#vig{{position:absolute;inset:0;background:radial-gradient(ellipse 95% 80% at 50% 50%,transparent 55%,rgba(0,0,0,.55));}}
#stage{{position:absolute;left:{ex}px;top:{ey}px;width:{ew}px;height:{eh}px;perspective:1300px;}}
.layer{{position:absolute;left:0;width:{ew}px;height:{ph}px;transform-style:preserve-3d;opacity:0;}}
.plate,.face{{position:absolute;inset:0;border-radius:{r}px;box-sizing:border-box;}}
.plate{{border:2px solid {st.secondary}80;background:{st.secondary}12;}}
.p1{{transform:translate({round(ew * 0.045)}px,{round(ph * 0.15)}px);opacity:.75;}}
.p2{{transform:translate({round(ew * 0.09)}px,{round(ph * 0.30)}px);opacity:.42;}}
.p3{{transform:translate({round(ew * 0.135)}px,{round(ph * 0.45)}px);opacity:.2;}}
.face{{display:flex;align-items:center;justify-content:flex-start;overflow:hidden;padding:0 {pad_r}px 0 {round(ew * 0.05)}px;
 background:linear-gradient(135deg,rgba(255,255,255,.20),rgba(255,255,255,.05) 60%,rgba(126,76,252,.10));
 border:2px solid {st.secondary}cc;backdrop-filter:blur(6px);}}
.t{{position:relative;color:{st.text};font-size:{fs}px;line-height:1.2;letter-spacing:0;word-spacing:normal;text-align:right;
 text-rendering:geometricPrecision;}}
.bar{{position:absolute;top:12%;bottom:12%;right:0;width:{max(6, round(fs * 0.07))}px;background:{st.accent};transform-origin:50% 50%;transform:scaleY(0);border-radius:3px;}}
.prog{{position:absolute;bottom:0;right:0;height:{max(5, round(fs * 0.06))}px;width:0;background:{st.accent};}}
.tick{{position:absolute;left:{round(ew * 0.05)}px;top:{round(ph * 0.18)}px;width:{round(ew * 0.16)}px;height:2px;background:{st.text}59;}}
.t2{{top:{round(ph * 0.18) + 14}px;width:{round(ew * 0.08)}px;background:{st.secondary};}}
.reg{{position:absolute;width:{round(ph * 0.08)}px;height:{round(ph * 0.08)}px;border:2px solid {st.text}55;}}
.r1{{left:{round(ew * 0.05)}px;bottom:{round(ph * 0.14)}px;border-width:0 0 2px 2px;}}
.r2{{left:{round(ew * 0.05) + round(ph * 0.08) + 10}px;bottom:{round(ph * 0.14)}px;border-width:0 0 2px 0;}}
.sweep{{position:absolute;top:0;bottom:0;width:38%;left:-45%;background:linear-gradient(100deg,transparent,{st.accent}55,transparent);opacity:0;}}
</style></head><body>
<div id="root" data-composition-id="main" data-width="{W}" data-height="{H}" data-start="0" data-duration="{dur:.3f}">
<div id="bg"></div><div id="glow"></div><div id="vig"></div><div id="stage">{layers}</div></div>
<script>
const S={json.dumps(states)};const fps={spec.fps};const K={spec.motion.intensity};const N={n};const GAP={gap};
const EXIT={spec.motion.exit_start - spec.window[0]:.4f};
const ACC={json.dumps(st.accent)},SEC={json.dumps(st.secondary)};
const tot=Array(N).fill(0);S.forEach(s=>s.b.forEach((v,k)=>{{if(v[2])tot[k]++;}}));
const act=Array(N).fill(0),vel=Array(N).fill(0),done=Array(N).fill(0),since=Array(N).fill(99);
const sm=x=>{{x=Math.max(0,Math.min(1,x));return x*x*(3-2*x);}};
window.__timelines=window.__timelines||{{}};
const tl=gsap.timeline({{paused:true}});
S.forEach((s,i)=>{{const t=i/fps;
 const lastAct=act[N-1];
 tl.set("#stage",{{rotationY:-3+5*lastAct,rotationX:1.5-2.5*lastAct,y:-10*lastAct*K,transformPerspective:1300}},t);  // camera eases on the pivot
 s.b.forEach((v,k)=>{{
  act[k]+=(v[2]-act[k])*0.13;                        // plain exponential ease: no spring, no overshoot
  since[k]=v[2]&&!(i>0&&S[i-1].b[k][2])?0:since[k]+1;if(v[2])done[k]++;
  const ac=Math.max(0,Math.min(1,act[k])),al=v[0],rise=v[1],back=1-ac;
  const receding=(done[k]>0&&!v[2])?back:0;          // only a layer that has been foreground can recede
  const drift=Math.sin(t*1.9+k*1.7)*5*K, par=(t*8*K)*(k?1.5:1);
  const sc=0.78+0.26*ac, y=rise*(k?150:90)*K+drift-ac*14*K-receding*{round(ph * 0.26)};
  tl.set("#L"+k,{{opacity:al*(0.36+0.64*ac),x:rise*(k?-60:70)*K-par*0.4+ac*10*K+receding*26,y:y,z:-150*back+30*ac,scale:sc,
   rotationY:-23+13*ac,rotationX:7-5*ac,transformPerspective:1300,zIndex:Math.round(ac*10)+k,
   filter:"blur("+(back*2.8).toFixed(2)+"px)"}},t);
  const f=document.querySelector("#L"+k+" .face");
  tl.set(f,{{borderColor:"rgba(255,255,255,"+(0.12+0.58*ac).toFixed(2)+")",
   boxShadow:"0 "+Math.round(22*ac)+"px "+Math.round(24+46*ac)+"px "+SEC+Math.round(14+80*ac).toString(16).padStart(2,"0")}},t);
  tl.set("#L"+k+" .t",{{opacity:0.45+0.55*ac}},t);
  tl.set("#L"+k+" .p1",{{opacity:0.22+0.5*ac}},t);tl.set("#L"+k+" .p2",{{opacity:0.1+0.3*ac}},t);tl.set("#L"+k+" .p3",{{opacity:0.05+0.15*ac}},t);
  tl.set("#B"+k,{{scaleY:ac}},t);                    // the lime accent hands over from one layer to the next
  tl.set("#W"+k,{{left:(-45+190*Math.min(1,since[k]/18))+"%",opacity:v[2]&&since[k]<18?0.7:0}},t);
  tl.set("#P"+k,{{width:(tot[k]?Math.min(1,done[k]/tot[k]):0)*100+"%",opacity:ac}},t);
 }});
 tl.set("#glow",{{y:(-0.5*act[0]*(1-act[N-1])+0.5*act[N-1])*{round(eh * 0.2)},opacity:0.75+0.25*Math.max(act[0],act[N-1])}},t);  // light follows focus
}});
tl.set("#root",{{}},{dur:.3f});
window.__timelines["main"]=tl;
</script></body></html>"""


def _multi_state_frame(spec: AdvancedShotSpec, t: float) -> dict:
    """One output frame, read ONLY from the persisted states (never re-planned)."""
    return {
        "e": [[round(v[f], 4) for f in ELEMENT_FIELDS] for v in element_frame(spec, t)],
        "m": [[round(v[f], 4) for f in MARK_FIELDS] for v in mark_frame(spec, t)],
        "x": [round(v, 5) for v in explainer_geom(spec, t)],
        "g": round(background_shift(spec, t), 4),
        "s": [round(v, 5) for v in speaker_geom(spec, t)[:4]],
    }


_RINGS = '<path d="M50 0 V8 M50 92 V100 M0 50 H8 M92 50 H100" class="tk"/>'
_ART = {
    # abstract, unlabelled graphics per form (no text, no values). All three are centred concentric systems, so the
    # research core, the audience system's core and the market rings line up and one can grow out of the other.
    "focus": (
        '<svg class="art" viewBox="0 0 100 100"><circle cx="50" cy="50" r="46" class="rg dash"/><circle cx="50" cy="50" r="34" class="rg"/>'
        '<circle cx="50" cy="50" r="21" class="rg f"/><g class="sweep"><path d="M50 50 L50 6 A44 44 0 0 1 84 22 Z" class="sw"/>'
        '<path d="M50 50 L50 4" class="sl"/></g>' + _RINGS + '<path d="M50 50 L83 38 M50 50 L30 77 M50 50 L72 80" class="hl"/>'
        '<circle cx="83" cy="38" r="2.4" class="sat"/><circle cx="30" cy="77" r="2" class="sat"/><circle cx="72" cy="80" r="1.8" class="sat"/>'
        '<path d="M70 70 L86 86" class="hd"/><circle cx="50" cy="50" r="5" class="ac"/></svg>'
    ),
    "system": (
        '<svg class="art" viewBox="0 0 100 100"><circle cx="50" cy="50" r="47" class="rg dash"/><circle cx="50" cy="50" r="36" class="rg"/>'
        '<circle cx="50" cy="50" r="22" class="rg f"/><circle cx="50" cy="50" r="10" class="rg"/>' + _RINGS
        + '<circle cx="50" cy="50" r="4.2" class="ac"/></svg>'
    ),
    "context": (
        '<svg class="art" viewBox="0 0 100 100"><circle cx="50" cy="50" r="50" class="rg"/><circle cx="50" cy="50" r="38" class="rg dash"/>'
        '<circle cx="50" cy="50" r="26" class="rg"/><circle cx="50" cy="50" r="14" class="rg dash"/>'
        '<path d="M50 0 V100 M0 50 H100 M15 15 L85 85 M85 15 L15 85" class="tk"/>'
        '<circle cx="86" cy="32" r="1.3" class="sat"/><circle cx="18" cy="24" r="1.3" class="sat"/><circle cx="74" cy="88" r="1.3" class="sat"/>'
        '<circle cx="8" cy="64" r="1.3" class="sat"/></svg>'
    ),
}
_FORM_Z = {"context": 1, "system": 20, "focus": 30}
_FORM_IDX = {"focus": 0, "system": 1, "context": 2}
# per form: glass chrome (active, receded), border alpha (active, receded), ring-art width % (active, receded)
_FORM_CHROME = {"focus": (0.45, 1.0, 0.36, 0.32, 86, 86), "system": (0.12, 1.0, 0.10, 0.30, 165, 100), "context": (1.0, 1.0, 0.40, 0.40, 150, 150)}


def _label_css() -> str:
    # label anchors come from `label_safety` so the layout-safety rule and the renderer can never disagree
    return "".join(
        f".{form} .t{{{edge}:{round(v_in * 100, 2)}%;right:{round(r_in * 100, 2)}%;}}" for form, (edge, v_in, r_in) in LABEL_ANCHOR.items()
    )


def _multi_state_composition(spec: AdvancedShotSpec, frames: list[dict], font_name: str | None) -> str:
    """Multi-state composition: a focused -> detailed -> broad progression, one paused GSAP timeline, values baked per frame.

    Three surface FORMS (compact focus node, audience system, wide market field) share one stage. A transition moves
    and rescales the same surfaces (earlier states nest smaller and recede in depth), grows the explainer region, and
    carries the abstract, unlabelled marks out of the system's core into an arc and then into the nested system. The
    primary labels hand over without ever overlapping (the outgoing one recedes before the incoming one rises), and a
    small accent pulse carries the hand-off. Everything comes from the persisted states via `advanced.curves`.
    """
    if spec.extra.get("composition") != COMPOSITION_MULTI_STATE:
        raise RendererUnavailable("multi-state spec without composition=multi_state")
    W, H = spec.frame
    st, ty = spec.style, spec.typography
    dur = len(frames) / spec.fps
    first = spec.states[0]
    ex, ey, ew, eh = (round(first.explainer.x * W), round(first.explainer.y * H),
                      round(first.explainer.w * W), round(first.explainer.h * H))
    dark = _mix_hex(st.background, "#000000", 0.90)
    by_ref = {s.index: s for s in spec.states}
    r = st.card_radius_px
    layers, dims = [], []
    for e in first.elements:
        s = by_ref[e.ref]
        ref_w = e.w * s.explainer.w * W  # the surface's width in the state where it is the active one
        fs = label_font_px(ty.beat_px, e.form, ref_w, s.label)
        layers.append(
            f'<div class="layer {e.form}" id="L{e.ref}"><div class="plate"></div><div class="face"><div class="gl"></div>{_ART[e.form]}'
            f'<i class="bar" id="B{e.ref}"></i><span class="t" style="font-size:{fs}px">{html.escape(s.label)}</span></div></div>'
        )
        dims.append([e.w, e.h, _FORM_Z[e.form], *_FORM_CHROME[e.form], _FORM_IDX[e.form]])
    marks = "".join(f'<div class="mk" id="K{k}"><i></i></div>' for k in range(len(first.marks)))
    sys_idx = next((j for j, e in enumerate(first.elements) if e.form == "system"), -1)
    n = len(first.elements)
    links = "".join(f'<line id="C{j}" class="cn"/>' for j in range(n - 1))
    mlines = "".join(f'<line id="N{k}" class="cn"/>' for k in range(len(first.marks)))
    mk_d = round(W * 0.11)
    family = "'VEAShotFont'," if font_name else ""
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8"/><meta name="viewport" content="width={W}, height={H}"/>
<script src="gsap.min.js"></script>
<style>
{_css_font(Path(font_name) if font_name else None)}
html,body{{margin:0;background:{dark};font-family:{family}Tahoma,'Segoe UI',Arial,sans-serif;font-weight:700;}}
#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden;}}
#bg{{position:absolute;inset:0;background:linear-gradient(172deg,{_mix_hex(st.background, "#000000", 0.80)},{dark} 55%,#020106);}}
#glow{{position:absolute;left:0;width:{W}px;height:{round(H * 0.40)}px;top:{round(H * 0.28)}px;background:radial-gradient(ellipse 55% 50% at 36% 50%,{st.secondary}3d,transparent 72%);}}
#vig{{position:absolute;inset:0;background:radial-gradient(ellipse 95% 80% at 50% 50%,transparent 55%,rgba(0,0,0,.55));}}
#lk{{position:absolute;left:0;top:0;width:{W}px;height:{H}px;overflow:visible;}}
#stage{{position:absolute;left:{ex}px;top:{ey}px;width:{ew}px;height:{eh}px;perspective:1200px;}}
#cnv{{position:absolute;left:0;top:0;width:100%;height:100%;overflow:visible;z-index:5;}}
.cn{{stroke:{st.secondary};stroke-width:2;stroke-dasharray:3 9;stroke-linecap:round;opacity:0;}}
#LK{{stroke:{st.secondary};stroke-width:2;stroke-dasharray:2 10;stroke-linecap:round;opacity:0;}}
.layer{{position:absolute;left:50%;top:50%;transform-style:preserve-3d;opacity:0;}}
.plate,.face,.gl{{position:absolute;inset:0;border-radius:{r}px;box-sizing:border-box;}}
.plate{{border:2px solid {st.secondary}80;background:{st.secondary}12;transform:translate(14px,18px);}}
.face{{border:2px solid rgba(255,255,255,.3);}}
.context .face{{overflow:hidden;}}
.gl{{background:linear-gradient(135deg,rgba(255,255,255,.20),rgba(255,255,255,.05) 60%,{st.secondary}1a);}}
.context .gl{{background:radial-gradient(circle,rgba(255,255,255,.14) 2px,transparent 2.5px) 0 0/44px 44px,linear-gradient(135deg,rgba(255,255,255,.06),{st.secondary}12);}}
.art{{position:absolute;left:50%;top:50%;width:86%;height:auto;aspect-ratio:1/1;transform:translate(-50%,-50%);overflow:visible;}}
.focus .art{{top:44%;}}
.context .art{{left:28%;top:52%;}}
.rg{{fill:none;stroke:{st.text};stroke-opacity:.42;stroke-width:1.6;vector-effect:non-scaling-stroke;}}
.context .rg{{stroke:{st.secondary};stroke-opacity:.62;}}
.rg.f{{stroke:{st.secondary};stroke-opacity:1;stroke-width:2.2;}}
.dash{{stroke-dasharray:2 5;}}
.ac{{fill:{st.accent};}}
.hd{{stroke:{st.text};stroke-opacity:.65;stroke-width:2.6;stroke-linecap:round;fill:none;vector-effect:non-scaling-stroke;}}
.tk{{stroke:{st.text};stroke-opacity:.30;stroke-width:1.4;fill:none;vector-effect:non-scaling-stroke;}}
.hl{{stroke:{st.secondary};stroke-opacity:.55;stroke-width:1.2;fill:none;vector-effect:non-scaling-stroke;stroke-dasharray:2 4;}}
.sw{{fill:{st.secondary};fill-opacity:.24;}}
.sl{{stroke:{st.secondary};stroke-width:1.8;fill:none;vector-effect:non-scaling-stroke;}}
.sat{{fill:{st.secondary};}}
.t{{position:absolute;z-index:3;color:{st.text};line-height:1.2;letter-spacing:0;word-spacing:normal;text-align:right;text-rendering:geometricPrecision;white-space:nowrap;}}
{_label_css()}
.bar{{position:absolute;top:38%;bottom:38%;right:-1px;width:5px;background:{st.accent};transform:scaleY(0);border-radius:3px;}}
.system .bar,.context .bar{{display:none;}}
.mk{{position:absolute;left:50%;top:50%;width:{mk_d}px;height:{mk_d}px;border-radius:50%;z-index:25;opacity:0;box-sizing:border-box;
 border:2px solid {st.secondary};background:radial-gradient(circle at 35% 30%,rgba(255,255,255,.26),{st.secondary}33 70%);display:grid;place-items:center;}}
.mk i{{display:block;width:26%;height:26%;border-radius:50%;background:{st.secondary};}}
#HO{{position:absolute;left:0;top:0;width:18px;height:18px;border-radius:50%;background:{st.accent};z-index:40;opacity:0;box-shadow:0 0 22px 6px {st.accent}99;}}
</style></head><body>
<div id="root" data-composition-id="main" data-width="{W}" data-height="{H}" data-start="0" data-duration="{dur:.3f}">
<div id="bg"></div><div id="glow"></div><div id="vig"></div><svg id="lk"><line id="LK"/></svg><div id="stage">{"".join(layers)}
<svg id="cnv">{links}{mlines}</svg>{marks}<i id="HO"></i></div></div>
<script>
const S={json.dumps(frames)};const fps={spec.fps};const DIM={json.dumps(dims)};const SYS={sys_idx};const NL={n};
const SEC={json.dumps(st.secondary)},WHITE="rgba(255,255,255,";
const ss=x=>{{x=Math.min(1,Math.max(0,x));return x*x*(3-2*x);}};
window.__timelines=window.__timelines||{{}};
const tl=gsap.timeline({{paused:true}});
S.forEach((s,i)=>{{const t=i/fps;const sw=s.x[2]*{W},sh=s.x[3]*{H};
 tl.set("#stage",{{left:s.x[0]*{W},top:s.x[1]*{H},width:sw,height:sh}},t);
 tl.set("#glow",{{y:(s.g-0.5)*{round(H * 0.12)},opacity:0.55+0.45*s.g,scaleY:0.85+0.35*s.g}},t);
 tl.set(".sweep",{{rotation:t*70,svgOrigin:"50 50"}},t);
 const C=[];
 s.e.forEach((v,j)=>{{const d=DIM[j],e=v[7];C.push([sw/2+v[2]*sw,sh/2+v[3]*sh,v[0],v[1],d[0]*sw,e,d[9]]);
  tl.set("#L"+j,{{opacity:v[0],scale:v[1],x:v[2]*sw,y:v[3]*sh,xPercent:-50,yPercent:-50,width:d[0]*sw,height:d[1]*sh,z:v[4],rotationY:v[5],transformPerspective:1200,
   zIndex:d[2],filter:"blur("+v[6].toFixed(2)+"px)"}},t);
  const ch=d[4]+(d[3]-d[4])*e+0*e, ba=d[5]*e+d[6]*(1-e), chrome=d[3]*e+d[4]*(1-e);
  tl.set("#L"+j+" .gl",{{opacity:chrome}},t);
  tl.set("#L"+j+" .plate",{{opacity:0.55*chrome}},t);
  tl.set("#L"+j+" .art",{{width:(d[8]+(d[7]-d[8])*e).toFixed(1)+"%"}},t);
  // primary labels hand over: the outgoing one recedes first, the incoming one rises only once it has the stage
  tl.set("#L"+j+" .t",{{opacity:Math.min(1,ss((e-0.65)/0.35)+0.7*ss((0.4-e)/0.3))}},t);
  tl.set("#B"+j,{{scaleY:e}},t);
  tl.set("#L"+j+" .face",{{borderColor:WHITE+ba.toFixed(2)+")",boxShadow:chrome>0.3?"0 "+Math.round(18*e)+"px "+Math.round(20+40*e)+"px "+SEC+Math.round((10+70*e)*chrome).toString(16).padStart(2,"0"):"none"}},t);}});
 for(let j=0;j<NL-1;j++){{const a=C[j],b=C[j+1];
  tl.set("#C"+j,{{attr:{{x1:a[0],y1:a[1],x2:b[0],y2:b[1]}},opacity:b[6]===2?0:0.55*Math.min(a[2],b[2])}},t);}}
 s.m.forEach((m,k)=>{{const cx=sw/2+m[0]*sw,cy=sh/2+m[1]*sh;
  tl.set("#K"+k,{{x:m[0]*sw,y:m[1]*sh,xPercent:-50,yPercent:-50,scale:m[2],opacity:m[3]}},t);
  const c=SYS>=0?C[SYS]:[sw/2,sh/2,0,1];
  tl.set("#N"+k,{{attr:{{x1:c[0],y1:c[1],x2:cx,y2:cy}},opacity:0.7*m[3]*Math.min(1,c[2])}},t);}});
 // lime hand-off: a small pulse carries the research core into the audience system while the labels swap
 let ho=0,hx=0,hy=0;
 for(let j=0;j<NL-1;j++){{if(DIM[j+1][9]!==1)continue;const p=C[j+1][5],u=4*p*(1-p);
  if(u>ho){{ho=u;hx=C[j][0]+(C[j+1][0]-C[j][0])*p;hy=C[j][1]+(C[j+1][1]-C[j][1])*p;}}}}
 tl.set("#HO",{{x:hx,y:hy,xPercent:-50,yPercent:-50,opacity:Math.min(1,ho*1.3)}},t);
 // the active surface stays tied to the speaker card by one faint hairline (shared alignment, connected motion)
 let ws=0,ox=0,oy=0;
 C.forEach(c=>{{if(c[6]===2)return;const w=c[5]*Math.min(1,c[2]);ws+=w;ox+=w*(s.x[0]*{W}+c[0]+c[4]*c[3]*0.45);oy+=w*(s.x[1]*{H}+c[1]);}});
 if(ws>0.02){{ox/=ws;oy/=ws;}}
 tl.set("#LK",{{attr:{{x1:ox,y1:oy,x2:s.s[0]*{W},y2:(s.s[1]+s.s[3]/2)*{H}}},opacity:0.42*Math.min(1,ws)}},t);}});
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
            if spec.states:
                states.append(_multi_state_frame(spec, t))
                continue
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
    W, H = spec.frame
    yield from _read_rgb_frames(path, W, H, frame_count(spec))


def _read_rgb_frames(path: Path, width: int, height: int, limit: int) -> Iterator[np.ndarray]:
    from video_edit_agent.advanced.pipes import decode_frames

    yield from decode_frames(path, width, height, limit=limit)
