# CLAUDE.md

This file is Claude Code's entry point for this repository. The canonical,
tool-agnostic instructions live in
[`agent/core_instructions.md`](agent/core_instructions.md) — read that file
in full before making changes. Claude-specific notes are in
[`agent/adapters/claude.md`](agent/adapters/claude.md).

In short: this is an Arabic-first, offline-capable AI video editing agent.
The one rule that overrides everything else is **never translate or
formalize spoken Arabic dialect** — see the "Non-negotiable rule" section in
`agent/core_instructions.md`.

For creative video edits (`--scope creative`), five execution gates are
non-negotiable (see `agent/core_instructions.md` and `agent/adapters/claude.md`):

1. **No Custom Render Scripts:** Never write `render_script.py` or build video
   with OpenCV, MoviePy, Pillow, or ad-hoc Python/FFmpeg scripts. Every
   creative edit runs exclusively through `videoedit studio` and
   `edit/creative/workspace/` (Remotion TSX).
2. **Discovery Gate:** Before creating production files (`brief.md`,
   `production_brief.md`, `moments.json`) or writing Remotion TSX, ask 2–4
   short, plain-language, non-technical discovery questions (goal/platform,
   visual/appearance style, preferred assets or highlight keywords) and wait
   for the user's answer.
3. **Transcript & Cue Review Gate (before matte or TSX):** Directly after
   transcription and BEFORE running `videoedit studio matte` or writing any
   Remotion TSX, present in chat: (a) the proposed caption lines ordered
   chronologically so the user can review, correct, edit, or delete any words
   (keeping spoken Arabic dialect verbatim), and (b) two options (**Option A**
   / **Option B**) for the large **Behind-Subject** highlight words/phrases at
   key moments so the user can choose or edit them. **STOP and wait for the
   user's approval** on both the caption text and Behind-Subject cues before
   running `videoedit studio matte` or writing TSX.
4. **Interactive Browser Preview Gate:** Never run a final
   `videoedit studio render` (or `full-review render`) before launching
   `videoedit studio preview <video>`, sharing the `http://localhost:<port>`
   URL with the user for interactive browser review/adjustments, and getting
   their explicit approval (`--user-quote`) to render.
5. **Sound Staging & Anti-Pattern:** Route all SFX/music through
   `stage_audio_assets` and verify every render with `check_voice_clarity`.
   Never repeat the same `pop`/`whoosh` mechanically on every word without
   dynamic variation or a supportive musical/ambient layer fitting the
   reference's spirit.
