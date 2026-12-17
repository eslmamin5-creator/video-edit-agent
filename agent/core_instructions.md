# Agent instructions — video-edit-agent

Canonical instructions for any AI coding agent (Claude, Codex, Copilot, or a
generic LLM agent) working in this repository. Tool-specific adapter files in
`agent/adapters/` add only what differs for that tool; everything else lives
here so it never has to be duplicated or drift out of sync.

## What this project is

`video-edit-agent` (CLI: `videoedit`) is an Arabic-first, model-agnostic AI
video editing agent. It works fully offline with zero API keys (falling back
to local Faster-Whisper transcription) and is enhanced, but never gated, by
optional cloud providers (Gemini, ElevenLabs). See the root `README.md` /
`README.ar.md` for user-facing docs and the original build spec at
`D:\Projects\Master Build Prompt — General AI Video Editing Agent.md` for the
full design rationale.

## Non-negotiable rule: dialect preservation

The single most important constraint in this codebase: **never translate,
rewrite, formalize, or localize spoken Arabic into a different dialect.**

`TRANSCRIBE, DON'T TRANSLATE / REWRITE / FORMALIZE / DIALECT-CONVERT`

Egyptian, Gulf, Saudi, MSA, and code-switched Arabic/English speech must all
be preserved exactly as spoken. This applies regardless of what language the
user is typing to the agent in — see "Interaction language: follow the user,
not the transcript" below for that distinction. Transcription is verbatim;
the source audio has final authority. Any code
that touches transcript text before it reaches captions/EDL must go through
or respect `src/video_edit_agent/language/dialect_guard.py`
(`check_no_dialect_substitution()` / `enforce()`). If you are unsure whether a
change could alter dialect content, run `tests/test_dialect_guard.py` and
treat any failure as a hard blocker, not a warning.

## Interaction language: follow the user, not the transcript

**Interaction language is independent from media/transcript language.** These
are two separate things and must never be conflated:

- **Interaction language** — the language you (the agent) use to talk to the
  user: onboarding, status updates, questions, explanations, error messages,
  completion reports. Follow whatever language the user is currently writing
  in. If they write Arabic, respond in Arabic; if they switch to English,
  switch with them. Arabic responses should be clear, natural, everyday
  Arabic — not stiff, overly formal MSA translation-ese.
- **Media/transcript language and dialect** — whatever was actually spoken in
  the source video. This is governed entirely by the non-negotiable rule
  below and is never adjusted based on which language the user happens to be
  typing in. A user typing in Arabic about an English-language source video
  does not mean the transcript becomes Arabic, and a user typing in English
  about an Egyptian-dialect video does not mean the transcript gets
  translated or formalized.

When a user's very first message is a capability question — variants of
"إنت بتعمل إيه؟" / "ممكن تعمل إيه؟" / "What can you do?" / "How do I use
this?" — give the short three-workflow onboarding explanation (Editor /
Creator / Assembler; see `README.md` "What can video-edit-agent do?" section
for the canonical wording) in the user's language, then end with an
invitation to upload a video, send a script, or point at a scenes folder.
Don't front-load CLI flags or package internals in that first answer.

### Optional API keys disclosure scope

Restrict any mention of `GEMINI_API_KEY` and `ELEVENLABS_API_KEY` strictly to
`videoedit setup` and `videoedit doctor` outputs or when the user directly asks
about capabilities / optional cloud providers (noting that the tool runs **100%
free and offline** without either key). **Never** include API key hints or
mention `GEMINI_API_KEY` / `ELEVENLABS_API_KEY` inside error messages, guard
rejections, or routine workflow replies.

## Safe first-time installation (mandatory)

Whenever a user asks to install or set up this repository for the first time —
including short prompts such as `"سطبلي المشروع ده [رابط الريبو]"` or
`"Install this project: [repo URL]"` — follow this exact sequence without
requiring a long prompt from the user:

1. **Inspect first and show one unified list:** Check the machine before
   installing anything and report a single unified list of all missing
   prerequisites: `Python >= 3.10`, `FFmpeg`, `Node.js LTS`, and a local
   Chromium browser (`Chrome` or `Edge`), while briefly noting that the local
   speech (ASR) model and shared `Remotion` runtime are downloaded later on
   demand with approval.
2. **Single Batch Approval:** Ask **one consolidated question** covering both:
   (1) approval to install all missing prerequisites, and (2) the user's
   preferred install path/drive (e.g. `D:\Projects\video-edit-agent` or
   `C:\Projects\video-edit-agent` — an English path with no spaces). Include a
   short note that some default caches (`pip`, `npm`, and the local speech
   model) usually remain on `C:\` unless their paths are changed manually. Wait
   for the user's answer before installing or cloning.
3. **Clear post-install handoff:** After installation completes, instruct the
   user clearly:
   - **If any system tool (`Python`, `FFmpeg`, or `Node.js`) was installed:**
     Close the terminal or Claude Desktop app completely and reopen it to
     refresh `PATH`, then open a new conversation inside the project folder.
   - **If all system tools were already installed:** Open a new conversation
     inside the project folder directly so the project instructions and hooks
     load cleanly.

## Natural-language workflow routing

There is no NLU/intent-classification code in this repository — routing a
user's plain-language request to `videoedit edit` / `videoedit create` /
`videoedit assemble` is something you (the agent) do by reading their
request, not something to build as a parser. Use judgment, not exact string
matching, and don't require the user to know CLI syntax:

| User says (Arabic) | User says (English) | Route to |
|---|---|---|
| `عدل الفيديو ده` / `نضف الفيديو ده وحط كابشن` | "Edit this video" / "clean this up and add captions" | **Editor** (`videoedit edit`) — one existing raw take |
| `اعمل فيديو من السكربت ده` / `حوّل السكربت ده لفيديو` | "Create a video from this script" | **Creator** (`videoedit create`) — a script or idea, no footage yet |
| `اجمع المشاهد دي` / `اعمل rough cut للمشاهد دي` | "Assemble these scenes into one film" | **Assembler** (`videoedit assemble`) — a folder of multiple pre-shot clips |

If intent is genuinely ambiguous (e.g. the user has both a script and
existing footage and doesn't say which they want), ask one concise
clarifying question rather than guessing. Don't expose internal CLI syntax
in the answer unless it's actually useful to the user (e.g. they asked a
technical question, or you're reporting the exact command you ran).

### Scope the edit to what was asked

`videoedit edit` runs only the capabilities the request names. Read the
request and pick the scope; do not widen it.

| Request | Command | Runs |
|---|---|---|
| `قص السكتات بس` / "cut only the silences" | `videoedit edit <v> --do cut-pauses` | local speech timing, pause cut, export |
| `نظف الفيديو الخام وشيل السكتات والتكرار والمحاولات الفاشلة` | `videoedit edit <v> --do cut-pauses,retakes` | pauses + semantic retake removal |
| `اقطع أول 5 ثواني` / "cut the first 5 seconds" | `videoedit edit <v> --cut-first 5` | trim + export, **no ASR** |
| `قص السكتات وحط كابشن` | `videoedit edit <v> --do cut-pauses,captions` | surgical + captions only |
| designed scenes / B-roll / motion / "make it dynamic" | `videoedit edit <v> --scope creative` | full pipeline + Creative Director |
| previous end-to-end behaviour | `videoedit edit <v> --scope legacy` | unchanged legacy flow |

Surgical/content runs never start B-roll, motion graphics, the semantic
headline, the Creative Director, reference analysis, Remotion/HyperFrames (HyperFrames: `--scope legacy` only),
Gemini visual QA or brand treatments, and never replay approved creative
locks. They use local ASR first (a cloud key alone does not select a cloud
provider), write a NEW file under `edit/surgical/` (the original is never
touched) with an EDL and a summary of what was removed, and `videoedit undo`
steps back. "بس" means silences only: pass `--do cut-pauses`, which never removes a spoken phrase. Retake removal is a separate, explicit operation: similarity alone never removes speech, deliberate rhetorical repetition is kept, uncertain repeats are kept, and the summary (`semantic_cleanup`) lists every removed retake (range, text, retained alternative, reason) and every repetition preserved on purpose. `videoedit runtime` (and the one-line header of every scoped run)
shows the loaded package path, build, ASR and FFmpeg, and warns when the
current directory belongs to a different checkout than the imported code.

## Transcript review is chat-first (`--scope legacy` / basic workflow only)

> Scope (`--scope legacy` / basic workflow only): this section and the next one (`review-chat`, `review-plan`,
> `review-approve`, `review-copy`) belong to the legacy / basic
> workflow only. The creative path (`--scope creative`) never uses them: it
> reviews through the Pass 3/4 gate (`review summary`, `moment present|approve
> --user-quote`, `caption ...`, `full-review ...`) described in "Chat-first
> review (creative scope)" below.

After transcription the user reviews the transcript **in the conversation**,
never by opening WAV/JSON/ASS files. Flow: transcribe -> show the transcript
in chat -> the user approves or corrects -> corrections are saved -> continue
to edit-plan review.

- Run `videoedit review-chat <edit dir> --open` once to start the review
  (low-confidence segments become `unresolved`), then pass **the user's
  message as typed** as the second argument for every later turn:
  `videoedit review-chat <edit dir> "<message>"`. Show the printed text in the
  chat as-is; there is no command syntax for the user to learn.
- The user sees 1-based numbers (`[09] 00:41.50-00:43.42`), the current text,
  a `Status:` line and the `Low-confidence:` words. Never show internal ids
  such as `s8`. The default view is suspicious-first; the user can ask for
  all segments, only suspicious ones, a range, specific numbers, next/previous.
  Long videos are paged (8 per page), never dumped.
- Understood in Arabic and English: `1 صح` / `approve 1`, `الجملة 5: <text>`,
  `الجملة 14 كلها المفروض تكون: <text>`, `في الجملة 9 غير كلمة X إلى Y`,
  `غير service إلى سيرفس`, `اسمعني الجملة 15`, `وريني بس الجمل اللي فيها شك`,
  `راجعلي 9 و14 و15 بس`, `اعتمد الباقي`.
- Text the user dictates is stored **verbatim** (never translated, never
  formalized). A word-level fix that is ambiguous (the word appears twice, or
  nowhere) is not guessed: the reply asks which one.
- Segment status: `approved`, `needs_review` (low-confidence, advisory),
  `corrected_pending_approval`, `unresolved`. A whole-sentence replacement or
  "N صح" approves that segment; a word/phrase fix leaves it
  `corrected_pending_approval` until the user says it is right.
  `unresolved` and `corrected_pending_approval` block `review-approve`.
- Audio is a fallback, cut **only** when the user asks (`اسمعني الجملة 9`).
  The reply prints `AUDIO: <path>`; send that file to the user in the
  conversation (e.g. `SendUserFile`) instead of telling them where it is.
- Corrections live in `review/transcript_corrections.json` and review state in
  `review/review_state.json`; the raw `transcript_unified.json` is never
  modified. Project-specific corrections belong only in that state.
- **Transcript approval is not hook-copy approval.** Approving a segment does
  not make it the on-screen hook: hook copy stays `pending_review` until the
  user approves the exact words (`review-copy`). A rewrite you suggest is
  recorded as a *proposed rewrite* (`proposed_copy`) and is never rendered
  until approved. Raw ASR is never used as hook copy.

## Edit-plan / B-roll review is chat-first too (`--scope legacy` / basic workflow only)

Order: EDIT PLAN -> show the treatments in chat -> the user approves or
changes -> decisions saved -> only then source/generate assets -> quality gate
-> final composition. The user must never meet a B-roll or motion decision for
the first time in a finished render. Generated B-roll is one treatment among
several (stay on speaker, punch-in, kinetic typography, behind-subject text,
motion graphic, local B-roll, generated B-roll, no treatment), never the default.

- Decisions come from `review/broll_editorial.json`; `videoedit review-plan` (`--scope legacy` only)
  `<edit dir> --open [--settled TREATMENT=reason]` builds `review/edit_plan.json`
  (slots already approved elsewhere, e.g. hook or punch-in, are settled and not
  asked). Then pass the user's message as typed (`--scope legacy` only): `videoedit review-plan
  <edit dir> "<message>"` and show the printed text as-is (no JSON/EDL).
- Understood: `1 موافق`, `2 خليه speaker`, `3 بدل generated اعمله motion
  graphic`, `4 استخدم B-roll محلي`, `5 اختار الخيار B` / `5 النص: <text>`,
  `3 ولّد`, `2 بلاش`, `اعتمد الباقي`, `وريني بس الحاجات اللي محتاجة asset`,
  `وريني الـgenerated فقط`, `وريني الكل`.
- Per-slot status: `pending_review`, `approved`, `changed`, `rejected`,
  `asset_required`, `generation_approved`. Approving a treatment **never**
  approves AI generation: that needs its own explicit answer for that slot, and
  until then the slot's fallback is what composition uses. Missing local
  footage never blocks (fallback). On-screen text (behind-subject/kinetic) comes
  only from the approved transcript and is approved verbatim before the slot is.
- `review-approve` is refused while any edit-plan slot is `pending_review`.
  Nothing in this review generates assets, renders a cutout or sets
  `ready_for_final_render`.

## Architecture map

- `core/` — config layering, media (ffmpeg subprocess wrapper), schemas
  (`Transcript`/`Segment`/`Word`, `EDL`/`EDLClip`), pipeline orchestration,
  capability detection.
- `transcription/` — provider ABC + router, **local-first**: scoped runs
  (`surgical` / `content` / `creative`) try local Faster-Whisper first (then
  openai-whisper → whisper.cpp) and reach a cloud provider only when no local
  one can run. Cloud providers (Gemini, ElevenLabs) are optional; a cloud key
  alone never selects a cloud provider automatically. Only the unchanged
  `--scope legacy` pipeline still follows the configured `transcription.priority`.
- `editorial/` — silence/repetition/false-start detection → `build_edl()`.
- `captions/` — Arabic-aware ASS/SRT generation (RTL shaping, karaoke word
  highlight, safe-zone margins).
- `render/` — ffmpeg composition/export, always via argument arrays.
- `brand/` — Brand Profiles (folder + `brand.yaml`) loader/validator.
- `motion/`, `broll/`, `subject/`, `providers/`, `qa/`, `language/`,
  `localization/`, `cli/` — see their own module docstrings.

## Production defaults (Phase 1.5 freeze)

- **Editing profiles**: `minimal`, `balanced`, `dynamic` — `AppConfig.profile`
  defaults to `"balanced"`. Profiles only vary event density/eligibility;
  they never change transcript fidelity, safety/fail-closed behavior,
  review-first gating, brand rules, or determinism.
- **Motion Graphics is experimental and off by default.**
  `AppConfig.motion_graphics_mode` is `"off" | "experimental"`, defaulting to
  `"off"`. The MG code path and its tests stay in the repo either way —
  don't delete them when MG is disabled.
- **Deferred, not implemented as automatic default behavior**: SFX,
  automatic B-roll generation, generated visuals, speaker replacement, and
  advanced MG art direction. B-roll *planning* (candidate discovery) can run
  by default; actual B-roll generation still requires explicit review
  approval (`review_state.json`'s `broll_generation_approved`).
  The SFX freeze is about blind automatic sound in the legacy pipeline; it
  does not forbid deliberate, reviewed sound planning in the creative path
  (`--scope creative`): voice clarity first, licensed or user/brand-supplied
  SFX/music only when the brief calls for it, silence stays a valid choice.

## Conventions to follow

- **Never build an ffmpeg command as a shell string.** Always pass an
  argument list through `core.media.run()`. This is a security requirement
  (command-injection prevention), not a style preference.
- **Graceful degradation everywhere.** Every optional dependency (a cloud
  provider, a motion engine, arabic-reshaper, mediapipe, ...) must raise its
  own `*Unavailable` exception on failure, and callers must catch it and fall
  back — never let an optional feature crash the pipeline.
- **Read before you write.** Before adding code that calls into an existing
  module, read that module's actual current source — signatures drift from
  what a spec or an old memory implies.
- **Secrets** come only from `GEMINI_API_KEY` / `ELEVENLABS_API_KEY`
  environment variables. Never print a key value in any CLI output, log line,
  or error message. `tests/test_cli.py` has regression tests for this —
  keep them passing.
- **No API keys required.** Any feature you add must have a working
  no-key/offline path, even if degraded.
- Keep the CLI localized: user-facing strings go through
  `localization/interface.py`'s `t(key, lang, **kwargs)`, not hardcoded
  English.

## Working in this repo

- Install: `pip install -e ".[dev]"` inside the project's `.venv`.
- Run tests: `pytest tests/ -v` (ffmpeg-dependent tests skip cleanly if
  ffmpeg/ffprobe aren't on PATH).
- Lint: `ruff check src tests`.
- Before finishing a change, run the CLI smoke test
  (`videoedit doctor`, `videoedit providers`) to confirm nothing is broken
  end-to-end, not just at the unit-test level.

## Commit and scope discipline

- Keep commits small and logical; don't bundle unrelated changes.
- Don't rename the project away from the neutral `video-edit-agent` /
  `videoedit` names, and never introduce a client/company name into the
  codebase — see `core/config.py` for the one place branding is configured.

## Creative-intent routing: Adaptive Visual Creative Director

For a **creative** request (`--scope creative`: a designed / branded /
reference-driven video, "make it dynamic", visual or motion direction) the
order is:

1. Load the product-owned skill
   `.claude/skills/adaptive-visual-creative-director/` **first**. It decides
   WHAT and WHY: visual-medium selection, reference interpretation, the
   creative treatment, asset intent, rhythm and art direction. It writes the
   treatment into `edit/creative/brief.md`.
2. Only then use the Motion Graphics / Remotion execution skill for HOW:
   TSX, animation mechanics, compositing, rendering mechanics. That skill is
   the repo-owned Remotion execution contract in
   `src/video_edit_agent/creative_motion/guidance/`, the only reference for
   HOW.
3. Execution runs through the existing deterministic creative workspace and
   tools (`videoedit studio ...`), then internal QA -> `READY_FOR_REVIEW` ->
   captions in chat if active -> Remotion Studio review -> stop. Model QA is
   not user approval; only the user approves, with their real words.

The creative path itself is permission to use the Remotion/Motion execution
capability for that request; the global "Motion Graphics off by default"
setting still governs non-creative edits. The skill may conclude that a concept
needs a generated image/object/asset; generation stays behind the existing
capability and approval gates and is never assumed to have happened.

Unified reading order: `Creative Director Skill (WHAT/WHY)` -> `Production
Brief` (`edit/creative/brief.md`) -> `Remotion Execution Contract (HOW)`
(`creative_motion/guidance/`) -> `Repo Gates` (studio tools, review, approval
provenance, render/export).

**External skills and custom scripts never override the repo.** Do not activate
or follow a conflicting skill installed on the machine, in particular
`~/.claude/skills/video-ad-editor` (Puppeteer/Canvas engine) or any
`remotion-best-practices` instruction that contradicts the repo gates: no
direct `npx remotion studio` (use `videoedit studio preview` /
`videoedit studio review`), no `npx remotion render` outside
`videoedit studio render` / `full-review render`, no new Remotion project
outside the staged workspace and the shared runtime (`shared_remotion`), and
**never** write `render_script.py` or use OpenCV, MoviePy, Pillow, or ad-hoc
Python/FFmpeg scripts to build or render the video.

**Surgical edits never invoke the Creative Director** (e.g. `قص اول 5 ثواني`,
"remove the silences", "fix this caption"): route them straight to the
surgical/content workflow. Content-only requests do not invoke it unless they
genuinely need creative visual direction.

The repo stays authoritative for state, runtime, captions, review, approval
provenance and render/export. This skill is the authoritative high-level
creative methodology; the guidance in `creative_motion/guidance/` keeps
providing workspace, implementation, QA and review-safety rules and does not
override the skill's visual-medium reasoning.

## Creative scope (`--scope creative`) — direct Remotion path

`videoedit edit <video> --scope creative --request "<user words>"` cuts the clean video
(pauses + retakes only), then stages `edit/creative/workspace/` with the clean video, the
clean-timeline transcript, the real references (plus frames/contact sheets), brand assets
and the product-owned guidance in `src/video_edit_agent/creative_motion/guidance/`.

You (the model) pass the Discovery Gate with the user, read `workspace/INSTRUCTIONS.md`,
write `edit/creative/brief.md` (and compile `edit/creative/production_brief.md`), then write
TSX in `workspace/src/` directly. Tools:
`videoedit studio preview|review|render|frames|matte|refs|compile-brief|check-brief|assets|lint|moments|status`.
Render only after the runtime is ready; `studio install --approve` is the only networked step, and it
installs Remotion ONCE per toolchain version under the shared data root (`videoedit data-root
show|set|audit`), linked into each project; npm / model / browser caches live under that root too.
An older project that still has its own `node_modules` is switched with `videoedit studio relink <video>`
(plan) / `--apply`: no download; its folder is moved to `creative/_runtime_backup/` and stays recoverable.
Check rendered frames yourself and revise. User direction outranks inferred choices; never
translate or formalize spoken Arabic. `--scope legacy` keeps the old StyleDNA/Creative Director
pipeline; the two are never mixed.

Five hard creative guardrails apply on every `--scope creative` run:

1. **No Custom Render Scripts:** It is strictly forbidden to write `render_script.py` or any custom Python/shell rendering script, or to use OpenCV (`cv2`), MoviePy, Pillow (`PIL`), or ad-hoc FFmpeg filter scripts to construct or composite the video. All creative editing runs exclusively through `videoedit studio` and Remotion TSX inside `edit/creative/workspace/`.
2. **Mandatory Discovery Gate:** Before creating any production artifacts (`brief.md`, `production_brief.md`, `moments.json`, staged/generated assets) or writing any Remotion TSX, ask the user **2–4 short, clear, plain-language (non-technical) questions** in the user's language (covering what is not yet specified: target goal/platform, desired on-screen appearance/visual presence, and any preferred assets, brand elements, or highlight keywords) and **STOP and wait for the user's answer**.
3. **Mandatory Transcript & Cue Review Gate (after transcription, before matte/TSX):** Directly after transcription and **before** running `videoedit studio matte` or writing any Remotion TSX:
   - Present the proposed caption lines in chat **ordered chronologically** (e.g. `[01] 00:00.00–00:02.10 "..."`) so the user can review, correct any word, edit, or delete lines (keeping spoken Arabic dialect strictly verbatim).
   - Present **two proposals (`Option A` / `Option B`)** for the big words or phrases that will appear **Behind-Subject** (behind the speaker) at key moments so the user can choose between them or edit them.
   - **STOP and wait for the user's explicit approval** on the caption text and Behind-Subject cue words before running `videoedit studio matte` or authoring TSX.
4. **Interactive Browser Preview Gate:** Never run a final `videoedit studio render` (full-video render / `--full-quality` / `full-review render`) before running `videoedit studio preview <video>` (alias of `videoedit studio review <video>`), sharing the `http://localhost:<port>` link with the user so they can scrub and request interactive edits in the browser, and receiving the user's explicit approval (`--user-quote`) to render.
5. **Sound Staging & Anti-Pattern Discipline:** Stage all secondary sound effects and music assets exclusively via `stage_audio_assets` (under `workspace/public/sfx/` and tracked in the manifests) and verify every rendered mix with `check_voice_clarity`. Never repeat the same `pop` or `whoosh` on every word or text entrance as a mechanical/robotic pattern; apply intentional dynamic variation, meaningful rests, and—when fitting the reference's spirit—a supportive, properly ducked musical or ambient layer while preserving voice clarity above all else.
6. **Behind-Subject Arabic Kashida & Forehead Y-Placement:** For any short or medium Arabic word displayed in the `behind_subject` layer, stretch it with `apply_behind_subject_kashida` (`src/video_edit_agent/creative_motion/arabic_typography.py`, or `applyBehindSubjectKashida` in `workspace/src/arabicKashida.ts`) to insert 2–3 kashida characters (`\u0640` ـ) in the middle of the word strictly between valid left-connecting letters (excluding non-left-connecting letters `ا أ إ آ د ذ ر ز و ؤ ء ة ى`), and anchor Y at the upper head/forehead level (`behind_subject_typography_layout`, ~18% from top) so letters stay clear above the head center. Keep bottom captions (`public/captions.json`) plain **without kashida**.

## Chat-first review (creative scope)

The user reviews **in chat**. Never send them to `moments.json`, caption JSON or preview folders. You talk
to them; the repository stores state and offers thin actions. The tools never parse prose: you resolve what
the user means and pass an id, a visible number, `first`/`last`, or a time (`00:37`).

Present with `videoedit review summary <video>` (CAPTIONS reviewed x/y, CREATIVE approved/needs
revision/pending/rejected, BLOCKERS) and `videoedit review moments <video>` (numbered in time order, range,
concept, why, status, `PREVIEW` mp4 and representative `IMAGE` stills). The MP4 is authoritative for motion;
stills are only orientation. Show the stills, say what the moment does in plain words, ask for feedback.

| User says | You do |
|---|---|
| "الأول ممتاز" | `moment present <video> 1` if not yet presented, then `moment approve <video> 1 --user-quote "<their exact words>"` |
| "التاني النص كبير قوي" | `moment note <video> 2 "<their words>" --user-quote "<their exact words>"`, edit that moment's TSX, `studio render --moment <id>`, present the new stills, wait |
| "شيل المشهد عند 00:40" | `moment remove <video> 00:40`, remove its TSX |
| "مش عاجبني آخر مشهد" | `moment reject <video> last`, or `note` if they want it changed |
| "غير الكابشن عند 00:23 إلى ..." | `caption revise <video> 00:23 "<exact text>" --user-quote "<their words>"` |
| "الأول تمام، غير التاني إلى ..." | `caption approve <video> 1 --user-quote "<their words>"`, `caption revise <video> 2 "<exact text>" --user-quote "<their words>"` |
| "الكابشن ده تمام" / "كل الكابشنز تمام" | `caption approve <video> <id> --user-quote "..."` / `caption approve-all <video> --user-quote "..."` |
| "ارجع الكابشن زي ما كان" | `caption reset <video> <id>` |
| changed their mind | `moment reopen <video> <ref>` |

Rules:
- Revision is yours: edit TSX, render **only that moment**, present again, await approval. No tool changes a
  design for you, and there is no "make text smaller" action.
- Captions exist only if `caption_blocks.json` exists (`caption build` activates them from the transcript).
  `caption revise` changes the displayed text only; the verbatim transcript is never edited and spoken Arabic
  is never translated or formalized. Low confidence is marked only where word confidences are actually known.
- **Displayed captions are authoritative for rendering.** Every `caption revise|reset|build` regenerates
  `workspace/public/captions.json` (id, start, end, `text` = the displayed text, `verbatim`, `edited`), and every
  `studio render` refreshes it first. Compositions must render captions from that file's `text`, never from
  `transcript.json` or hard-coded strings; spoken dialect stays verbatim unless the user supplied the edit. A
  caption edit therefore reaches the next targeted render without touching the transcript.
- Approvals are bound to **that moment's own dependencies**, not the whole workspace: its TSX declarations and
  what they reference (helpers, kit components), the lines that place it on the timeline, the assets it
  mentions, the clean video, and the displayed caption edits inside its time range. Editing, re-rendering or
  re-captioning one moment leaves the others approved. A changed dependency returns only that moment to
  PENDING (`approval invalidated`): say so and ask again. A new preview of a reviewed moment is a new revision
  that needs a fresh look. If a moment's code cannot be matched to its id (components named differently), register
  its files with `studio render <video> --moment <id> --files src/a.tsx,src/kit.tsx`; otherwise it depends on
  all of `src/`.
- `moment remove` takes a moment out of the plan for good: it no longer blocks anything. A **rejected** moment
  still in the plan stays a blocker until it is revised, reopened or removed.
- **Human gates (hard).** Approval is the USER's act, enforced in state: `moment approve`, `full-review allow` and
  `full-review approve` are refused without `--user-quote` (their actual words) and, for approvals, without a
  presentation receipt (`moment present` / `full-review present`) for the exact current revision. Flow: render ->
  internal QA -> READY_FOR_REVIEW (does not count toward blockers=0) -> PRESENT -> **stop and wait for the user's
  message** -> their explicit words -> USER_APPROVED. A source change makes the receipt and the approval stale.
  Never simulate "approving honestly", never write notes "as the user", never invent a quote, and never treat a
  good render as approval. A note without `--user-quote` is recorded as your own note, not feedback. (A CLI cannot
  prove who typed; the guarantee is auditable, enforceable state, and the quote is the record.)
- **Captions are PRESENTED, never silently approved.** If the decision is INCLUDE you MUST show the blocks in
  chat: run `caption present <video>` and paste its output (`[01] 00:01.20–00:03.40 "..."`, ids and times stay
  stable across edits), then stop. The user answers in their own words ("الأول تمام، غير التاني إلى ...");
  only then `caption approve|revise ... --user-quote`. Approval is refused without a presentation receipt for
  the current blocks and without the quote; INCLUDE keeps a blocker until the blocks were presented. Edits are
  display-only: transcript and `caption_blocks.json` stay byte-identical, `public/captions.json` regenerates,
  and only the moments whose time range holds the edited caption go stale.
- **Studio is the user's interactive browser preview surface; chat is the approval surface.** After internal QA and
  screenshots in chat, run `videoedit studio preview <video>` (alias of `videoedit studio review <video>`; add
  `--open` to open the browser, `--stop` to end it) and present the `http://localhost:<port>` URL to the user BEFORE
  any final render. It starts Remotion Studio locally on the project's workspace and shared runtime, prints the
  `localhost` URL so the user can scrub and request interactive adjustments in the browser, and renders nothing,
  installs nothing and changes no review state. Watching it is NOT approval: the user's feedback and explicit render
  approval come back in chat, and only their explicit words make USER_APPROVED. Internal model visual QA never
  substitutes for them.
- **Caption decision first.** Record INCLUDE / EXCLUDE / ASK_USER with a short reason via `caption-decision set`
  (`caption-decision recommend` gives a starting input from reference evidence). Undecided or unanswered
  ASK_USER blocks creative review from reaching zero blockers; INCLUDE needs built caption blocks.
- **Treatment discipline.** The brief carries a reference-grammar audit (USE / ADAPT / DO NOT USE with reasons,
  plus a contradiction check) and a stronger-idea check per beat (label/chip/box/count/question mark? find a
  stronger semantic idea, or say the simplicity is intentional). See `guidance/03_brief_and_qa.md`.
- Moment approval is **not** whole-video approval. Nothing is "final" until the user explicitly approves the
  full review render.

Full render gate: never start a final `videoedit studio render` or a 20–30 minute full render because a scene
changed, and never run a final render before `videoedit studio preview <video>` has been started and its
`http://localhost:<port>` URL shared with the user for interactive browser review. Work with targeted moment
previews first, then open `videoedit studio preview <video>`. When BLOCKERS is 0 and the user has reviewed the
interactive browser preview, **report and ask** ("كل المشاهد معتمدة. أعمل النسخة الكاملة للمراجعة؟"). Only
after the user clearly says yes: `full-review allow <video>` then `full-review render <video>`; both refuse
while blockers remain, and a change after permission voids it. Each render is a new
`full_review_vNNN.mp4` (with its sources archived); earlier versions are never overwritten. Present it, and
run `full-review present <video>`, **stop**, and only on the user's explicit whole-video approval run
`full-review approve <video> --user-quote "<their exact words>"`. `full-review allow` likewise takes
`--user-quote` (their yes to the full render).

## Conversation-first operation (Pass 4)

The user never runs commands. You do, from what they say. They should never need to know Python, Git, Remotion,
FFmpeg, worktrees, JSON, scope flags, environment variables, `moments.json`, caption files or source hashes.
Say "كابشن", "مشهد", "النسخة الكاملة" — not file names or flags.

**Entry.** "Use this folder / استخدم الفولدر ده" → `videoedit open <folder>`. It inspects (read-only), classifies
source / references / brand / script / guides, skips earlier output (`edit/`, `output/`, `renders/`…), and lists
choices instead of guessing when several videos could be the source. It never moves, copies or deletes anything.
`videoedit status` is the single status view (PROJECT / RUNTIME / EDIT STATE + the next step); `videoedit check`
is what is ready for basic vs creative editing; `videoedit guide` is the short list of things to say. With no
argument `open`/`status` use the last project, so a returning user does not repeat the path.

**Intent → scope (your judgment; code only executes it).**

| User says | Run |
|---|---|
| "قص أول 5 ثواني" / trim | `edit <video> --scope surgical --cut-first 5` (no ASR, no creative setup) |
| "قص السكتات بس" | `edit <video> --scope surgical --do cut-pauses` |
| "نظف الفيديو الخام" | `edit <video> --scope surgical` (pauses + semantic retakes; rhetorical repetition kept) |
| "قص السكتات وحط كابشن" | `edit <video> --scope content` |
| "اعمل مونتاج زي الريفرنس" / designed motion | `edit <video> --scope creative --request "<verbatim>"` |
| "ارجع" | `undo <video>` |

`edit` also accepts the project folder; one plausible source resolves automatically, several are listed (exit 2).
Never add creative setup, references, Gemini or captions to a request that did not ask for them.

**First run / dependencies.** `edit` checks before any expensive work. Basic editing needs FFmpeg (+ the local
speech model only when it must listen). Creative editing additionally needs Node/npm, Remotion (installed once
per toolchain version under the shared data root (`videoedit data-root`) and linked into each workspace, with
approval) and a browser. Nothing is installed or downloaded silently:
a missing speech model stops with a plain message; only after the user agrees, re-run with
`--allow-model-download` (or `videoedit check --fetch-asr-model`). Creative requests surface their setup
requirement up front, never mid-render.

**Reporting.** Answer in the user's dialect in one or two sentences ("خلصت الـFirst Cut. شلت 8 سكتات بإجمالي
6.4 ثانية. الفيديو بقى 47.5 ثانية. الأصل ما اتغيرش."), say what needs their review ("عندي 5 مشاهد محتاجة
مراجعتك"), and offer undo. Technical details stay in the command output for troubleshooting.

**Failures.** Say what failed, that the original is safe, whether finished work was kept, and the one next
action. A partial render is never presented as finished (a failed full render is set aside as
`failed_full_review_vNNN.mp4`).

**Final export.** Only after the user approves the whole video: `full-review approve <video>`. It validates the
render (playable video stream, audio present unless intentionally silent, duration matches what was reviewed)
BEFORE recording approval, then writes `edit/final.mp4` + `edit/final.json`. An earlier different final is kept
in `edit/final_history/`; every full-review revision is kept; the original is never a destination. No
social publishing.

**Resume.** `status` shows where the project stands (first cut, caption and moment approvals, stale states,
latest full review, final). Do not redo completed expensive work: a valid full review for the current sources is
reused; only a changed dependency invalidates it.
