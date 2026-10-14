# Adapter: Claude

Read [`../core_instructions.md`](../core_instructions.md) first — everything
below is additive, not a replacement.

- Root `CLAUDE.md` in this repository re-exports the core instructions; that
  is what Claude Code loads automatically at session start.
- When using tools that shell out (`Bash`), prefer the project's own
  `pytest`/`ruff` invocations shown in the core instructions over ad-hoc
  commands.
- If asked to extend a provider or motion engine, follow the existing
  ABC/adapter pattern in that module rather than introducing a new
  abstraction style.
- Transcript review: use `videoedit review-chat` (see "Transcript review is
  chat-first" in the core instructions). Paste the command's output into your
  reply, pass the user's next message to it unchanged, and when it prints
  `AUDIO: <path>` deliver that clip with `SendUserFile` rather than pointing
  the user at `edit/review/audio/`. Ask one thing per turn.
- Creative requests (`--scope creative`): load
  `.claude/skills/adaptive-visual-creative-director/` before the Motion
  Graphics / Remotion skill (see "Creative-intent routing" in the core
  instructions). Never load it for surgical edits.

## Creative Director (generation provider)

Claude Code is the first adapter of a provider-neutral creative interface; Python contains no LLM client. A normal
`videoedit edit` runs the Creative Director pass automatically and hands work over through files under
`<edit>/review/creative/`:

1. `requests/propose_*.json` -> write `submissions/<same id>.json` (a `ProposalSubmission`). Return zero proposals when
   the stable edit is enough; that is a valid answer. Consult `src/video_edit_agent/creative/inspiration_library/` as
   guidance, not templates: do not try to use every idea, and never copy a layout.
2. `requests/build_*.json` / `revise_*.json` -> write a `SceneSubmission` (HyperFrames HTML). Visible text only from
   `allowed_text` (verbatim Arabic, never translated or formalized), only brief-supplied assets, no network, local
   `gsap.min.js`, one paused timeline on `window.__timelines`.
3. Run `videoedit creative run <video>` to ingest. Previews are shown for approval; after `videoedit creative approve`
   NOTHING is regenerated: the final render replays the persisted source and fails clearly if a locked artifact is
   missing or changed. Pre-approval you may revise freely.

Set `VEA_CREATIVE_GENERATOR=claude_code` (or run inside Claude Code) to make the provider available; use
`--no-creative` on `edit` to skip the pass.

## Conversation-first (Pass 4)

See "Conversation-first operation" in `agent/core_instructions.md`: use `videoedit open/status/check/guide`, route intent to scope yourself, never ask the user for flags, ask before model downloads and before any full render.

## Human approval gate (RC recovery)

After presenting moments, the full review or the final video, STOP and wait for the user's next message. Do not run `moment approve`, `full-review allow` or `full-review approve` yourself, do not add user notes, and do not invent quotes; these need `--user-quote` with the user's real words and a prior `present`. Unit tests may call the APIs; real acceptance waits for the real user.
