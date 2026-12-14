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
6. **Behind-Subject Arabic Kashida & Forehead Placement:** For any short/medium
   Arabic word placed in the `behind_subject` layer, stretch it with
   `apply_behind_subject_kashida` (or `applyBehindSubjectKashida` in
   `src/arabicKashida.ts`), inserting 2–3 kashida characters (`\u0640` ـ) in the
   middle strictly between valid left-connecting letters (never after
   `ا أ إ آ د ذ ر ز و ؤ ء ة ى`) and positioning its Y coordinate at the upper
   head/forehead band (`behind_subject_typography_layout`, ~18% from top) so
   letters are not occluded behind the speaker's head. Bottom captions
   (`public/captions.json`) MUST remain plain without kashida.

## Optional API Keys Disclosure Scope

Only mention `GEMINI_API_KEY` or `ELEVENLABS_API_KEY` when reporting
`videoedit setup` / `videoedit doctor` output or when the user directly asks
about capabilities and optional cloud providers (reassuring them that the tool
runs 100% free and fully offline without either key). **Never** append API key
tips or mention `GEMINI_API_KEY` / `ELEVENLABS_API_KEY` inside error messages,
guard/hook rejections, or routine turn replies.
