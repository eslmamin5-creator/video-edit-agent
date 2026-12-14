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

## 3. Secondary Audio (`public/sfx/` and `public/audio/`) & Strict Real-SFX Policy

- **Strict Real-SFX Policy:** Always discover and stage real audio files via
  `stage_audio_assets` (which scans case-insensitive project folders `sfx`,
  `audio`, `sound effect`, `sound effects`, `sound_effects`, `music`, `bgm`,
  brand audio folders, `VIDEOEDIT_USER_SFX_DIR`, and licensed CC0 packs) into
  `workspace/public/sfx/`. Check `audio_inventory` in `manifest.json` /
  `INSTRUCTIONS.md`: when core categories (such as `sub_bass_impact` or
  `bg_music`) are missing, **ask the user before rendering** whether to supply
  real files or proceed without them. **Never** synthesize fake SFX via
  `ffmpeg -f lavfi` (`aevalsrc`, `anoisesrc`, `sine`) when real SFX files are
  available (only `anullsrc` is permitted for technical silence padding/concat).
- **Planned, not decorative:** Add sound effects or music only when `brief.md` /
  `production_brief.md` explicitly plans them for a clear editorial reason.
  **Intentional silence is a valid, often superior creative choice.** Never scatter
  random whooshes, pops, or background loops just to fill space.
- **Licensed or user/brand-supplied assets only:** Reference staged sound files
  under `workspace/public/sfx/` via `staticFile("sfx/...")`. Zero unlicensed
  downloads and zero remote audio URLs.
- **Hook Silence/Delay Rule & Dynamic Gain Balance:** Keep `bg_music` muted or
  delayed through the opening hook (until `hookEndFrame`, typically the end of
  the opening hook beat) so the speaker's first words and sharp hook accents cut
  through cleanly. After the hook, fade `bg_music` in gently and hold it ducked
  at **`0.06`–`0.08`** under speech, while crisp transient SFX hits/whooshes
  sit at **`0.70`–`0.90`** for brief accent impact — always letting
  `check_voice_clarity` serve as the final technical arbiter against clipping
  (`>= -0.3 dBFS`) or overpowering speech clarity:
  ```tsx
  {/* Delay/mute bg_music during the hook, then duck at 0.06-0.08 under speech */}
  <Sequence from={hookEndFrame}>
    <Audio
      src={staticFile("sfx/bg-music.mp3")}
      volume={(f) =>
        interpolate(f, [0, fadeInFrames], [0, 0.07], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        })
      }
    />
  </Sequence>

  {/* Short crisp SFX accent at 0.70-0.90 (verified by check_voice_clarity) */}
  <Sequence from={impactFrame} durationInFrames={impactDurFrames}>
    <Audio src={staticFile("sfx/sub-impact.wav")} volume={0.8} />
  </Sequence>
  ```
- **Verify speech intelligibility:** Listen to targeted preview renders (not just
  contact-sheet stills) whenever secondary audio is introduced; if
  `check_voice_clarity` flags clipping or speech masking, lower secondary gain
  or remove competing layers immediately.
