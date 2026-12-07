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
- Transcript review (`--scope legacy` / basic workflow only): use
  `videoedit review-chat` (see "Transcript review is chat-first" in the core
  instructions). The creative path (`--scope creative`) reviews through the
  Pass 3/4 gate instead (`review summary`, `moment present|approve
  --user-quote`, `caption ...`, `full-review ...`). Paste the command's output into your
  reply, pass the user's next message to it unchanged, and when it prints
  `AUDIO: <path>` deliver that clip with `SendUserFile` rather than pointing
  the user at `edit/review/audio/`. Ask one thing per turn.
- Creative requests (`--scope creative`): load
  `.claude/skills/adaptive-visual-creative-director/` before the Motion
  Graphics / Remotion skill (see "Creative-intent routing" in the core
  instructions). Never load it for surgical edits. Reading order:
  `Creative Director Skill (WHAT/WHY)` -> `Production Brief`
  (`edit/creative/brief.md`) -> `Remotion Execution Contract (HOW)`
  (`src/video_edit_agent/creative_motion/guidance/`) -> `Repo Gates`
  (`videoedit studio ...`, review, approval, render).
- The "Motion Graphics / Remotion skill" means the repo-owned Remotion
  execution contract in `src/video_edit_agent/creative_motion/guidance/`; it is
  the only authority for HOW. Do NOT activate or follow any conflicting skill
  installed on the machine, in particular `~/.claude/skills/video-ad-editor`
  (Puppeteer/Canvas engine) or any `remotion-best-practices` instruction that
  contradicts the repo gates: no direct `npx remotion studio` (use
  `videoedit studio review`), no `npx remotion render` outside
  `videoedit studio render` / `full-review render`, and no new Remotion project
  outside the staged workspace and the shared runtime (`shared_remotion`).

## Legacy Creative Path (`--scope legacy` only)

> **Warning:** everything in this section applies ONLY to `videoedit edit <video> --scope legacy` (the old
> StyleDNA / Phase C Creative Director pipeline). It is NOT the default creative path. A creative request goes to
> `--scope creative` (direct Remotion TSX in the staged workspace + `videoedit studio ...`, see "Creative scope" in
> the core instructions). Never mix the two. The legacy code is kept on purpose; do not delete it.

Claude Code is the first adapter of a provider-neutral creative interface; Python contains no LLM client. A
`videoedit edit --scope legacy` run executes the legacy Creative Director pass and hands work over through files
under `<edit>/review/creative/`:

1. `requests/propose_*.json` -> write `submissions/<same id>.json` (a `ProposalSubmission`). Return zero proposals when
   the stable edit is enough; that is a valid answer. Consult `src/video_edit_agent/creative/inspiration_library/` as
   guidance, not templates: do not try to use every idea, and never copy a layout.
2. `requests/build_*.json` / `revise_*.json` -> write a `SceneSubmission` (HyperFrames HTML, `--scope legacy` only). Visible text only from
   `allowed_text` (verbatim Arabic, never translated or formalized), only brief-supplied assets, no network, local
   `gsap.min.js`, one paused timeline on `window.__timelines`.
3. Run `videoedit creative run <video>` to ingest. Previews are shown for approval; after `videoedit creative approve`
   NOTHING is regenerated: the final render replays the persisted source and fails clearly if a locked artifact is
   missing or changed. Pre-approval you may revise freely.

Set `VEA_CREATIVE_GENERATOR=claude_code` (or run inside Claude Code) to make the legacy provider available; use
`--no-creative` on `edit` to skip the legacy pass (`--scope legacy` only).

## Conversation-first (Pass 4)

See "Conversation-first operation" in `agent/core_instructions.md`: use `videoedit open/status/check/guide`, route intent to scope yourself, never ask the user for flags, ask before model downloads and before any full render.

## Human approval gate (RC recovery)

After presenting moments, the full review or the final video, STOP and wait for the user's next message. Do not run `moment approve`, `full-review allow` or `full-review approve` yourself, do not add user notes, and do not invent quotes; these need `--user-quote` with the user's real words and a prior `present`. Unit tests may call the APIs; real acceptance waits for the real user.
