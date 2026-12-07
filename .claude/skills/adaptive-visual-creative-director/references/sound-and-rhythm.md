# Sound and rhythm

Editing is temporal direction. Read the audio before deciding picture.

## What to listen for

- speech cadence and tempo changes
- emphasised words
- breaths
- pauses
- rhetorical turns (setup → turn → payoff)
- emotional shifts
- music, if any
- silence
- natural gestures
- impact points

## Choose a driver per section

- **Speech-driven:** picture follows the speaker's emphasis and cadence.
- **Sound-driven:** music/effects set the cut and motion rhythm.
- **Silence-driven:** a deliberate gap carries the beat.
- **Neutral:** no sound design; the content is the point.

State which and why, per section; it can change over the film.

## Warnings and anti-patterns

- Repeating the same `pop` or `whoosh` on every word or caption token as a
  robotic, mechanical pattern without dynamic variation, rests, or an
  appropriate musical/ambient layer supporting the reference's spirit.
- A whoosh on everything.
- An impact on every text entrance.
- Trailer sound language on restrained references.
- Music that competes with the intelligibility of the speech.

## Workspace staging and clarity discipline

- Pass every approved SFX or music asset through `stage_audio_assets` (staged
  under `workspace/public/sfx/` and recorded in the workspace manifests) — never
  hard-code unverified paths or remote audio URLs.
- Verify every rendered mix with `check_voice_clarity`: speech stays clear,
  unclipped, and dominant, with secondary beds and accents explicitly attenuated
  and ducked under spoken phrases.
- Sound effects and music remain subject to the product's own deferral and
  review rules; plan the intent, do not assume it is generated automatically.
