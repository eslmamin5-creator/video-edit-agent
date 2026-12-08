# Default CC0-1.0 SFX Pack

This directory contains the small curated default sound-effect pack described by
`video_edit_agent.sound.registry`. It ships with **5 original, procedurally
synthesized `.wav` files dedicated to the public domain under `CC0-1.0`**, so
every installation has clean, legally safe, voice-friendly audio cues out of the
box without requiring any external download or paid library.

## Included assets (`CC0-1.0`)

- `soft_whoosh.wav` (`cc0_soft_whoosh`, `soft_whoosh`, 0.35s)
- `fast_whoosh.wav` (`cc0_fast_whoosh`, `fast_whoosh`, 0.22s)
- `transition_sweep.wav` (`cc0_transition_sweep`, `transition_sweep`, 0.45s)
- `impact_soft.wav` (`cc0_impact_soft`, `impact_soft`, 0.30s)
- `text_tick_soft.wav` (`cc0_text_tick_soft`, `text_tick_soft`, 0.12s)

All files are 44.1 kHz, 16-bit mono PCM peaked around -12 dBFS to protect voice
clarity. Users can optionally override/supplement this pack with their own local
SFX folder via `VIDEOEDIT_USER_SFX_DIR` (Unicode/Arabic paths supported), or a
brand drop-in under `brands/<brand>/sfx/`.

## Rules

- Only add files whose license allows redistribution, and record it in each
  entry's `license` field (`CC0-1.0` for repo defaults).
- Never stage or bundle unlicensed files of unknown origin.
- Every sound remains optional: silence is always a valid creative choice, and a
  render never fails if no SFX is staged.
