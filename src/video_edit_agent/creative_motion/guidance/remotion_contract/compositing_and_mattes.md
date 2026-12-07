# Compositing, Layering, and Subject Mattes

Visual elements should feel like they inhabit the camera's world rather than
floating as pasted stickers on top of the speaker. This module defines the layer
stack, matte workflow, and depth integration craft.

## 1. Subject-Aware Layer Stacking (`zIndex` Discipline)

Maintain a clear, explicit `zIndex` hierarchy inside `<AbsoluteFill>` containers
so foreground, behind-subject, and environment layers never fight each other:

1. **Base scene / real environment (`zIndex: 10`):**
   `<OffthreadVideo src={staticFile("clean.mp4")} />` — the authoritative timeline
   footage and speaker environment.
2. **Behind-subject graphics (`zIndex: 20`):**
   Typography, diagrams, lighting washes, texture planes, or staged imagery
   positioned behind the speaker's silhouette. Only use this layer when a real
   subject matte covers the exact active frame range.
3. **Subject matte foreground (`zIndex: 30`):**
   `<OffthreadVideo src={staticFile("matte/<clip>.webm")} transparent muted />` —
   places the speaker cleanly back in front of the behind-subject layer, locked to
   the exact timeline frames (`<Sequence from={matteStartFrame}>` and matching
   `startFrom` if needed).
4. **Foreground accents & captions (`zIndex: 40`–`60`):**
   Subtle foreground highlights, intentional over-subject callouts (never blocking
   the speaker's eyes or mouth), and active captions from `public/captions.json`
   at the topmost UI-safe layer.

Never fake a behind-subject composite with rough CSS boxes or approximate crops.
If a beat needs graphics behind the speaker, generate a real matte with
`videoedit studio matte`.

## 2. Environment Invasion vs Background Replacement

Choose the lightest compositing intervention that fulfills the treatment in
`brief.md` / `production_brief.md`:

- **Environment invasion (default):** Keep the speaker's real room, lighting, and
  depth intact. Let typography, light planes, framed cards, or visual motifs enter
  that physical space behind or beside the speaker. Environment invasion avoids
  artificial cutout edges and preserves photographic authenticity.
- **Background replacement (explicit exception only):** Replace the full backdrop
  behind a matted speaker only when both the reference analysis and the written
  treatment explicitly justify a full environment shift or cutaway world. When
  replacing the background, pay extra attention to edge feathering, spill control,
  color temperature matching, and subtle depth blur so the speaker does not look
  like a flat sticker pasted onto an unrelated canvas.

## 3. Subject Matte Workflow (`videoedit studio matte`)

- **Format and component:** Subject mattes are VP9 WebM files with an alpha
  channel stored under `workspace/public/matte/`. Always render them with
  `<OffthreadVideo src={staticFile("matte/...")} transparent muted />` (muting
  the matte overlay so speech audio plays only once from the base timeline).
- **Resolution and `--width`:** Mattes default to a practical width (`1080`,
  adjustable via `--width N` or `--width 0` for full canvas) and scale cleanly to
  the composition size. Because edge-refinement cost grows with pixel count, start
  at the default width and request a higher width only after inspecting rendered
  frames and spotting visible edge aliasing or haloing around hair/shoulders.
- **Window reuse:** Generate one matte window covering a continuous phrase or
  adjacent moments and reuse it across beats rather than fragmenting into
  duplicate overlapping matte jobs.
- **No concurrent matte + render:** Never run `videoedit studio matte` while a
  Remotion render is running; matte extraction and headless Chrome rendering
  compete heavily for CPU/RAM and can corrupt or starve renders.

## 4. Edge, Depth, and Light Integration

Even an accurate alpha matte looks synthetic if behind-subject graphics ignore
camera optics and lighting:

- **Masks and feathered edges:** Use CSS `maskImage` gradients, SVG masks, or
  soft radial/linear feathering so behind-subject plates, glows, and images merge
  into the frame smoothly instead of terminating in hard rectangular seams.
- **Opacity curves:** Ease behind-subject layers in and out across 6–12 frames
  (scaled to `fps`) rather than cutting in on a single frame. Soft opacity ramps
  prevent sudden contrast jumps along the subject's hair or shoulder edge.
- **Contact shadow and contact cues:** Where a graphic plane passes close behind
  the speaker or rests visually against a real surface, add a restrained, soft
  directional `contact shadow` or ambient darkening cue (low opacity, wide blur
  radius) to anchor spatial depth.
- **Color and light integration:** Match graphic luminance, black floor, highlight
  warmth/coolness, and light direction to the clean video footage. Avoid pure
  uncalibrated `#000000` or clipped `#FFFFFF` overlays over natural camera footage
  when a slightly lifted shadow or footage-matched highlight sits more naturally;
  optional ultra-subtle texture/grain helps vector layers match camera footage.
- **Restrained parallax:** Separate background environment, behind-subject layer,
  and foreground accents with gentle differential translation or scale (typically
  a few pixels or 1–3% scale across a beat). Keep parallax calm and purposeful so
  it conveys depth without distracting from the speaker's face or creating motion
  sickness.
- **Face and mouth clearance:** Keep the speaker's eyes, face, and mouth clear in
  every rendered frame unless the treatment explicitly plans a full-frame visual
  moment over voice-only narration.
