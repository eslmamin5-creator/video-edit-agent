# Workspace handoff, implementation QA, and human gates

Do not skip from "I looked at the references" straight to TSX. Follow the full chain in order:

content understanding -> reference analysis -> creative treatment -> timeline
storyboard -> self-challenge -> asset preparation -> Remotion implementation ->
per-moment visual QA -> whole-video QA

## Single owner for WHAT and WHY

`.claude/skills/adaptive-visual-creative-director/SKILL.md` and its `references/`
(`creative-method.md`, `reference-analysis.md`, `visual-vocabulary.md`,
`taste-and-quality.md`, `asset-planning.md`, `sound-and-rhythm.md`,
`treatment-output.md`) are the single authority for **WHAT** the video should do
visually and **WHY**:

- deciding *what visual idea best communicates* each beat's *visual purpose*
- reading reference frames as a visual *vocabulary* (*not a template*)
- defining whole-video art direction (subject treatment, colour roles, material
  and motion character, rests and rewards, sound approach)
- writing the *timeline storyboard* (including *entrance*, build, hold,
  transformation and *exit* so movement *flows into the next beat* and moments
  *connect*)
- running the art-direction *self-challenge* and the **Stronger-Idea Gate**

This file owns **HOW** the workspace consumes that treatment, verifies frames
and enforces review gates.

## 0. Mandatory Discovery Gate (ask before producing)

Before writing `edit/creative/brief.md`, compiling `edit/creative/production_brief.md`,
registering `edit/creative/moments.json`, or authoring any TSX in `workspace/src/`,
confirm the **Discovery Gate** is complete: ask the user **2–4 short, clear,
plain-language (non-technical) questions** in their language (target
goal/platform, desired on-screen appearance/visual presence, and any preferred
assets or highlight keywords) whenever the initial request leaves them open,
then **stop and wait** for their reply. Never ask the user about CLI flags,
file paths, or Remotion internals.

## 0.5 Mandatory Transcript & Cue Review Gate (after transcription, before matte or TSX)

Directly after transcription finishes and **before** running `videoedit studio matte`
or writing any Remotion TSX in `workspace/src/`:

1. **Chronological caption review in chat:** Display the proposed caption lines
   in time order (e.g. `[01] 00:00.00–00:02.10 "..."`) so the user can review
   every word, fix any transcription error, edit, or delete lines. Spoken Arabic
   dialect stays strictly verbatim unless the user explicitly provides an edit.
2. **Behind-Subject cue proposals (`Option A` / `Option B`):** Present two
   concrete proposals — **Option A** and **Option B** — for the large display
   words or phrases that will appear **Behind-Subject** (behind the speaker) at
   the key moments, so the user can choose one or customize the wording.
3. **Wait for explicit user approval:** **STOP and wait** for the user's
   confirmation on both the caption lines and the Behind-Subject cue words
   before running `videoedit studio matte` or authoring TSX.

## 1. Workspace brief contract (`edit/creative/brief.md`)

Write the treatment in `edit/creative/brief.md` (and consume
`edit/creative/production_brief.md` when compiled) as free Markdown in your own
words. There is no schema and no effect list to fit into. User direction
outranks every inference.

Before writing substantial TSX, make sure the brief and repo state carry the
handoff items that `videoedit studio lint` and the review pipeline enforce:

- **Reference-grammar audit**: classify each important reference characteristic
  using the exact verdicts **USE**, **ADAPT**, **DO NOT USE** with a reason,
  followed by the **contradiction check** (per `references/reference-analysis.md`).
- **Explicit caption decision**: record **INCLUDE**, **EXCLUDE** or **ASK_USER**
  with a short reason via `videoedit caption-decision set`. Never leave captions
  undecided (an open `ASK_USER` blocks zero blockers). `INCLUDE` requires
  `caption build`, then `caption present` in chat before any `caption approve`
  or `caption revise` with `--user-quote`; `EXCLUDE` records the reason in
  status and review.
- **Pre-TSX self-challenge & Stronger-Idea Gate confirmation**: confirm the
  storyboard avoids repeating the *same speaker scale*, preserves real *visual
  resets*, keeps *neighboring* designed scenes distinct, earns its *strongest
  visual surprise*, and ran the Stronger-Idea Gate whenever a beat defaulted to
  a plain label, a chip, a box, a count or a question mark (producing a stronger
  semantic alternative, or explicitly stating why simplicity won).

## 2. Asset preparation

Prepare what the brief specifies before coding scenes: subject cutouts
(`videoedit studio matte`), close crops, brand files, textures, simple graphics
drawn in code, masks, photographic fragments, or material inspired by the
references' visual language (never copying reference content, footage, logos or
text). Prefer real project assets first. Any cloud-generated asset stays behind
the human approval gate and is never assumed. Filler imagery that carries no
meaning is worse than none.

For sound, pass every secondary SFX or music file exclusively through
`stage_audio_assets` into `workspace/public/sfx/` (tracked in `manifest.json` /
`asset_manifest.json`). Never repeat the same `pop` or `whoosh` on every word or
text entrance as a mechanical pattern: vary dynamics and spacing intentionally,
leave real rests, and—when fitting the spirit of the references—pair sparse
accents with a supportive, ducked musical or ambient layer so speech clarity
always leads.

## 3. Moments registry (`edit/creative/moments.json`)

Register the designed moments in `edit/creative/moments.json` (`id`, `start`,
`end`, `concept`, `why`). Keep it concise: it drives targeted previews, review
tracking and dependency-bound stale detection, while `brief.md` remains the
design document.

## 4. Remotion implementation: build, then look

**No Custom Render Scripts:** Never write `render_script.py` or any standalone
Python/shell video renderer, and never use OpenCV, MoviePy, or Pillow to build,
composite, or export creative video frames. All creative editing runs
exclusively through `videoedit studio` and Remotion TypeScript/React inside
`workspace/src/`.

Write the TSX in `workspace/src/` (reusing optional primitives from `src/kit/` only when they fit the approved brief), starting with the strongest moment rather than the entire timeline.

1. `videoedit studio snapshot <video>` (optional `--frames f1,f2,...`) bundles
   the composition once and renders 5 critical QA stills + a contact sheet into
   `edit/creative/qa/snapshots/` BEFORE launching `videoedit studio preview` or
   rendering a full MP4. Inspect those stills first to catch layout, BiDi wrap,
   matte alignment, or CTA-caption collisions cheaply.
2. `videoedit studio render <video> --moment <id>` renders the moment preview
   MP4 and a contact sheet of frames.
3. Inspect rendered frames at full size alongside the staged reference frames in
   `workspace/public/refs/`: check hierarchy, scale, layering, spacing, timing
   feel and restraint.
4. Name weaknesses plainly (flat, crowded, late, repeats the previous scene,
   text fights the face, cramped Arabic, missing brand identity), revise the
   TSX, and re-check with `studio snapshot` / `studio render --moment` until
   the moment communicates its beat cleanly.

## 5. Whole-video QA and frame checklist

After individual moments work, run `videoedit studio snapshot <video>` and
inspect the whole-video sequence: scale and density over time, distinct
neighboring scenes, real resets, scene-to-scene motion continuity, CTA/caption
clearance (`cta_safe_start_s`), and an ending as considered as the opening
(with optional `outro_tail_s` when an end-card/CTA beat needs breathing room).
Run `videoedit studio lint <video>` for technical validity checks only; there
is no automated aesthetic score.

Before marking any moment `READY_FOR_REVIEW`, verify in the rendered frames:

- the speaker's face and mouth stay clear (unless voice-only is intentional)
- Arabic text matches the spoken or user/brand-supplied wording verbatim, never
  translated or formalized
- nothing is cut off at platform safe margins
- text fit, checked visually in the rendered frame at actual output scale: every
  important word sits inside the frame and safe area, nothing is accidentally clipped,
  nothing wraps unintentionally, and type stays legible at output size.
  The rendered frame you inspected is the authority; no tool scores this.
- visual timing aligns with word timestamps in `public/transcript.json`
- audio mix passes `check_voice_clarity` (invoked during `studio render`):
  speech is clear and unclipped, secondary `<Audio>` layers use explicit ducked
  `volume`, and there is no robotic word-by-word `pop`/`whoosh` repetition

## 6. Human gates and interactive browser preview: you stop here

**Interactive Browser Preview Gate:** Never run a final `videoedit studio render`
(full-video render / `--full-quality` / `full-review render`) before launching
`videoedit studio preview <video>` (alias of `videoedit studio review <video>`),
sharing the `http://localhost:<port>` URL with the user so they can scrub and
request interactive adjustments in the browser, and receiving their explicit
approval (`--user-quote`) in chat to render.

Rendering targeted moment previews, internal visual QA and `READY_FOR_REVIEW`
belong to you; approval
belongs strictly to the user. After presenting captions, a moment, Remotion
Studio (`videoedit studio preview` / `videoedit studio review`), the full review or the final video, **stop
and wait for the user's next message**. Never run `moment approve`,
`caption approve`, `full-review allow` or `full-review approve` from your own
judgment, never write notes "as the user", never simulate "approving honestly",
and never invent a user quote. Every approval requires `--user-quote` with the
user's real words after a prior `present` receipt for the current revision.
