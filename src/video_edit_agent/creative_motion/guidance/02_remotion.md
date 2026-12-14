# Remotion Execution Contract (HOW)

`workspace/` is a normal Remotion project managed by `videoedit studio`. Write any
TypeScript/React needed to execute the approved visual brief. Remotion is a
canvas; there is no scene schema, effect list or style catalog to fit into.

## Authority and Precedence

- **WHAT and WHY** belong exclusively to `.claude/skills/adaptive-visual-creative-director/SKILL.md`
  (and its `references/`), captured per project in `edit/creative/brief.md` and
  `edit/creative/production_brief.md`. User direction always outranks inferred
  choices, followed by the brief, real reference grammar, and brand identity
  (`user` -> `brief` -> `reference` -> `brand`).
- **HOW** belongs exclusively to this repository-owned Remotion Execution Contract:
  this index (`guidance/02_remotion.md`) plus all five modules under
  `guidance/remotion_contract/`. Read every module before writing TSX in `src/`.
- **Absolute precedence over external skills:** Never follow conflicting external
  skills installed on the machine—especially `video-ad-editor` (which assumes a
  Puppeteer/Canvas pipeline) or any external `remotion-best-practices` rule that
  bypasses `videoedit studio`, scaffolds a standalone Remotion project, or ignores
  `shared_remotion`. When any external skill conflicts with this contract or repo
  gates, this contract wins unconditionally.

## Execution Contract Modules (`guidance/remotion_contract/`)

Read all five contract modules before authoring or revising workspace TSX:

1. [motion_grammar.md](remotion_contract/motion_grammar.md) — Frame-deterministic
   animation (`useCurrentFrame`, `interpolate`, `spring`, `Easing`), prohibited
   non-deterministic patterns, meaning-driven spring tuning, motion craft
   (`anticipation`, `overshoot`, `velocity`, `stagger`, settle), and the 4-phase
   beat lifecycle (`entrance`, `build`, `hold`, `exit`).
2. [compositing_and_mattes.md](remotion_contract/compositing_and_mattes.md) —
   Subject-aware layer stacking (`zIndex` discipline), environment invasion vs
   background replacement, `videoedit studio matte` VP9 alpha WebM cutouts
   (`<OffthreadVideo transparent>`), edge feathering, contact shadows, color/light
   integration, and restrained parallax.
3. [arabic_rtl_and_typography.md](remotion_contract/arabic_rtl_and_typography.md) —
   `direction: "rtl"`, BiDi isolation for mixed Arabic/Latin/numbers, native
   browser Arabic shaping (no manual reversal, no `letter-spacing`, no per-letter
   animation), platform safe zones, generous `lineHeight`, brand `@font-face`
   loading, and non-negotiable Arabic dialect preservation.
4. [audio_and_sync.md](remotion_contract/audio_and_sync.md) — Voice clarity first,
   clean speech track preservation, `videoedit studio silent`, frame-accurate
   timestamp sync from `public/transcript.json` + `public/meta.json`, and
   disciplined use of licensed or user/brand-supplied audio under `public/sfx/`.
5. [workspace_and_runtime.md](remotion_contract/workspace_and_runtime.md) —
   Unified reading and ownership order, `staticFile(...)` asset boundaries,
   `shared_remotion` under `videoedit data-root`, prohibited raw CLI commands,
   and human approval provenance (`Model QA != User Approval`).

## Core Rules That Keep Every Render Correct

- **The clean video is the timeline.** `public/clean.mp4` is the cut video. Every
  timestamp in `public/transcript.json` and `public/captions.json` lives on that
  clean timeline. Do not re-cut, stretch, or slip audio or video inside the
  composition; the speech must stay locked in sync.
- **Local staged assets only.** Use `staticFile("...")` for everything under
  `public/` (`clean.mp4`, `meta.json`, `transcript.json`, `captions.json`,
  `brand/`, `matte/`, `assets/`, `sfx/`). Remote URLs are forbidden during render.
- **Derive canvas and timing from `public/meta.json`.** Read `fps`, `width`,
  `height`, and `durationInFrames` from `public/meta.json`. Never hard-code 30 fps
  or 1080x1920.
- **Deterministic frame math only.** Drive all motion from `useCurrentFrame()`,
  `interpolate()` (with clamped extrapolation), `spring()`, and `Easing`. Never
  use CSS `transition`/`animation`, `setTimeout`, `setInterval`,
  `requestAnimationFrame`, or unseeded `Math.random()`.
- **Fonts before first paint.** Load real brand or staged Arabic fonts via
  `@font-face` pointing at `staticFile("brand/fonts/...")` (staged via
  `stage_fonts`, which copies locally from `VIDEOEDIT_USER_FONTS_DIR` when
  present or downloads OFL fonts from Google Fonts) and wait for fonts to settle
  before rendering frames.
- **AI Visual Enrichment via Asset Router.** When `GEMINI_API_KEY` is configured
  (in the environment or project-root `.env`) and the user explicitly approves
  generation (`videoedit review asset present` -> user approval -> `approve`),
  prefer generating custom artistic backgrounds and bespoke visual scenes for
  key moments through the licensed Asset Router (`videoedit studio assets`,
  staged under `public/assets/generated/`) and integrating them in Remotion
  (`<Img src={staticFile("assets/generated/...")} />`) instead of relying solely
  on simple linear SVG icons. When `GEMINI_API_KEY` is absent or generation is
  declined, maintain a clean local/offline fallback path using project/brand
  assets, extracted source frames, or purposeful typography and framing.
- **Video and subject mattes.** Use `<OffthreadVideo>` for `public/clean.mp4` and
  video overlays. Subject cutouts from `videoedit studio matte` are VP9 alpha WebM
  files accompanied by `<name>.meta.json` (`start_sec`, `end_sec`, `source_fps`)
  and rendered with `<OffthreadVideo transparent muted>`. By default, mattes match
  `source_fps` and are capped at 10.0s (unless `--allow-long-matte` is passed) to
  prevent ghosting; align `<Sequence from={...}>` / `startFrom` exactly with
  `start_sec * source_fps` and never overlap two matte clips on the same frames
  (verified by `tools.lint()`'s `MATTE_SYNC_MISMATCH` check). Cutouts default to a
  practical width (`1080`, configurable via `--width N` or `0` for full canvas)
  and scale to the canvas; increase width only when inspected frames show edge
  softness or aliasing. Matte once per window, reuse across moments, and never run
  `videoedit studio matte` while a render is active.
- **Voice clarity first.** Keep the speaker's audio intact and unobstructed. Never
  accidentally mute all audio sources unless the project is explicitly marked
  silent via `videoedit studio silent`. Add licensed or user/brand-supplied
  SFX/music from `public/sfx/` only when `brief.md` / `production_brief.md` plans
  it for a clear purpose; silence remains a legitimate creative choice. Zero
  unlicensed downloads and zero random decorative SFX.
- **Arabic dialect preservation.** Set `direction: "rtl"` and animate Arabic by
  word or line—never per-letter and never with `letter-spacing`. Render active
  captions verbatim from `public/captions.json` (`text`). Never translate,
  formalize, or "correct" spoken Arabic dialect. Keep explicit provenance between
  spoken transcript words, user-supplied `edit/creative/script.txt`, and
  brand-approved `edit/creative/approved_text.txt`.

## Layout of `src/`

- `src/index.ts` registers the Remotion root.
- `src/Root.tsx` declares compositions using `public/meta.json` (or `recommended_duration_frames` when `production_brief.json` specifies a non-zero `outro_tail_s`).
- `src/Main.tsx` composes the full clean timeline.
- `src/kit/` (`src/kit/index.ts`) provides 8 optional, MIT-pure, frame-deterministic Remotion TSX building blocks (`KineticIntercutIntro`, `LensFlareSweep`, `KashidaBehindSubject`, `GlossyPill3D`, `AmbientOverlayRoom`, `StudioPromptReveal`, `BrandCard3D`, `TelemetryBar`). Use them selectively only when they fit the approved creative brief—they are optional primitives, never mandatory templates.
- Split individual designed beats into modular files under `src/moments/*.tsx`
  and shared visual helpers under `src/components/*.tsx` so dependency-bound
  stale detection stays scoped to each moment.

## Runtime and Licensing

- `videoedit studio status <video>` reports Node, npm, Remotion, and browser readiness.
- `videoedit studio install <video> --approve` installs Remotion once per
  toolchain version under the shared data root (`videoedit data-root`) and links
  it into each workspace (`shared_remotion`). It is never invoked without
  `--approve`.
- `videoedit studio relink <video> [--apply]` migrates an older workspace onto
  `shared_remotion` without downloading; the previous `node_modules` is preserved
  under `creative/_runtime_backup/`.
- `videoedit studio snapshot <video> [--frames 0,30,90,...]` bundles the
  workspace once and renders 5 critical QA stills + a contact sheet into
  `edit/creative/qa/snapshots/` BEFORE launching `videoedit studio preview`.
- `videoedit studio preview <video>` (alias of `videoedit studio review <video>`)
  launches Remotion Studio locally on the staged workspace for user visual
  inspection. It never renders, installs, or records approval; feedback and
  approval happen in chat with `--user-quote`.
- Remotion's license has conditions for some organizations. This product does not
  make legal determinations on your behalf; review
  https://www.remotion.dev/docs/license.
