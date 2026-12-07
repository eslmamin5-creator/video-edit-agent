# Audio, Voice Clarity, and Frame-Accurate Sync

The speaker's voice is the spine of the video. Visual motion and any secondary
sound exist to support comprehension and rhythm—never to compete with speech or
break audio continuity.

## 1. Voice Clarity First

- **Preserve the clean speech track:** Keep the original audio from
  `public/clean.mp4` audible across the full timeline. By default,
  `<OffthreadVideo src={staticFile("clean.mp4")} />` carries the clean speech
  track. If visual layering requires muting duplicate `<OffthreadVideo>` layers
  (such as a matte foreground or cropped cutaway), keep exactly one unmuted speech
  source—either the base `<OffthreadVideo>` or a single dedicated
  `<Audio src={staticFile("clean.mp4")} />`.
- **Never accidentally produce a silent render:** Muting every video/audio source
  triggers `lint()` (`no-audible-source`) and fails post-render audio validation.
  A silent output is permitted only when the project is explicitly marked
  intentionally silent via `videoedit studio silent`.
- **Never duplicate speech audio:** When stacking multiple `<OffthreadVideo>`
  references to `clean.mp4` (e.g. background + cropped inset + matte), mute every
  secondary video instance (`muted`) so speech does not double or phase-cancel.

## 2. Frame-Accurate Timing and Word Sync

- **Single timeline truth:** `public/transcript.json` word timestamps (`start`,
  `end` in seconds) are already mapped to the clean timeline of `public/clean.mp4`.
  Convert seconds to frames using `meta.fps` from `public/meta.json`:
  ```ts
  const toFrame = (seconds: number, fps: number) => Math.round(seconds * fps);
  ```
- **Perceptual anticipation:** Visual entrances feel most responsive when they
  begin right on the earning word's `start` frame—or 1–3 frames ahead—so the
  graphic is already arriving as the ear registers the word. Late visuals feel
  sluggish.
- **Phrase-aligned holds and exits:** Tie `hold` and `exit` boundaries to natural
  clause endings and pauses in `public/transcript.json` rather than arbitrary
  round second counts.
- **Never re-cut clean audio inside TSX:** Do not shift `clean.mp4` off frame `0`,
  change `playbackRate`, or drop speech segments inside the Remotion composition.

## 3. Secondary Audio (`public/sfx/` and `public/audio/`)

- **Planned, not decorative:** Add sound effects or music only when `brief.md` /
  `production_brief.md` explicitly plans them for a clear editorial reason.
  **Intentional silence is a valid, often superior creative choice.** Never scatter
  random whooshes, pops, or background loops just to fill space.
- **Licensed or user/brand-supplied assets only:** Stage approved sound files
  under `workspace/public/sfx/` (or `workspace/public/audio/`) and reference them
  via `staticFile("sfx/...")` (or `staticFile("audio/...")`). Zero unlicensed
  downloads and zero remote audio URLs.
- **Explicit volume and ducking under speech:** Always pass an explicit `volume`
  prop on secondary `<Audio>` elements. Keep music/ambience well below speech
  level and duck dynamically around spoken phrases using a deterministic
  frame-based volume function:
  ```tsx
  <Audio
    src={staticFile("sfx/subtle-bed.wav")}
    volume={(f) =>
      interpolate(f, [0, fadeFrames, duckStart, duckEnd], [0, 0.14, 0.14, 0.06], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    }
  />
  ```
- **Verify speech intelligibility:** Listen to targeted preview renders (not just
  contact-sheet stills) whenever secondary audio is introduced; if any SFX or bed
  masks consonants or competes with the speaker, lower its gain or remove it.
