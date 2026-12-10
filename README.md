# video-edit-agent

**video-edit-agent is an AI video editing and production agent inside Claude
Code.** Talk to it in plain language — Arabic or English:

- Have raw footage? It edits it.
- Have a script? It turns it into a video.
- Have finished scenes? It assembles them into a film.

Fully offline if you want it, enhanced by cloud providers if you give it API
keys. CLI command: `videoedit`.

**English | [العربية](README.ar.md)**

📘 **[User Guide (English) — PDF](docs/video-edit-agent-user-guide.pdf) · [Markdown](docs/USER_GUIDE.md)**
📗 **[دليل المستخدم (العربية) — PDF](docs/video-edit-agent-user-guide-ar.pdf) · [Markdown](docs/USER_GUIDE.ar.md)**

---

## Start here

Already installed? See the [Quick Start](docs/QUICK_START.md): `videoedit edit my_video.mp4` → Review-First (`review` / `studio preview`) → `revise` → `approve` → MP4.

**Step 1.** Open Claude Code locally.

**Step 2.** Give Claude the repo and ask it to install/set it up:

```text
Install and set up:
https://github.com/eslmamin5-creator/video-edit-agent

Use the recommended setup from the repository.
Tell me if any system-level tool is missing before installing it.
```

Claude bootstraps everything: detects your OS and a compatible Python,
builds a private runtime this project owns, installs the offline profile,
checks `ffmpeg`/Node, and reports readiness in whichever language you're
talking to it in. No API key is ever required or stored. See
[Install with Claude Code](#install-with-claude-code) below for the full
detail.

**Step 3.** Once setup reports ready, just ask naturally — no CLI commands
needed for this path:

Arabic:
- `عدل الفيديو ده`
- `اعمل فيديو من السكربت ده`
- `اجمع المشاهد دي`

English:
- "Edit this video"
- "Create a video from this script"
- "Assemble these scenes"

## Which workflow do I need?

You don't need to pick — describe what you have, and the agent routes your
request to the right one:

| You have... | You say (example) | It runs |
|---|---|---|
| One raw take (talking-head, ad, interview) | "Edit this video" / "عدل الفيديو ده" | **Editor** |
| A script or an idea, no footage yet | "Create a video from this script" / "اعمل فيديو من السكربت ده" | **Creator** |
| Several pre-shot scenes/clips | "Assemble these scenes into one film" / "اجمع المشاهد دي" | **Assembler** |

If what you want is genuinely ambiguous, the agent asks one short
clarifying question instead of guessing.

## What happens after I ask?

**Editor** (raw footage in — Review-First):
1. Drop your raw video in a folder (even without custom fonts or SFX — the agent automatically provides Arabic typography and balanced sound effects, or uses yours if supplied).
2. The agent checks local tools (`ffmpeg`, Faster-Whisper, and Node/Remotion for creative edits).
3. It transcribes your speech locally, preserving spoken Arabic dialect verbatim.
4. It removes silences and failed retakes while keeping your original file untouched.
5. For creative or reviewed edits, it presents captions, Behind-Subject keywords, treatment previews, or a live browser preview in **Remotion Studio** (`videoedit studio preview`).
6. You request revisions in plain language (`revise` / chat feedback) and explicitly approve (`approve` / `review-approve` / `full-review approve`) before the final `final.mp4` is exported.

**Creator** (script in):
1. You give a script or idea.
2. The agent understands its structure.
3. It splits the idea into scenes.
4. It builds a storyboard and asset plan.
5. It produces a timeline and motion treatment.
6. It renders and checks the result.

**Assembler** (scenes in):
1. You give a folder of scenes.
2. The agent discovers the scenes.
3. It preserves (or follows your requested) order.
4. It makes a rough cut.
5. You can review/adjust.
6. It finishes transitions/audio.
7. It delivers the final film.

## What do I receive?

You get the final video, plus the files that explain what the agent
changed, so you can review the decisions or continue the project later:
captions/transcript where applicable, and editable, re-renderable edit
decisions. See [Outputs / project artifacts](#outputs--project-artifacts)
for exactly what those files are.

## Editor / Creator / Assembler

### Editor — one raw take in, a finished video out
For a talking-head recording, explainer, or ad take that already exists.
Scales cleanly to what you ask (`--scope surgical | content | creative | legacy`): instant trims (`--cut-first`), pause and retake cleanup, RTL Arabic captions with word-level highlight, Behind-Subject typography (with smart Arabic Kashida) and speaker matte compositing, automatic Arabic font and SFX provisioning, live browser previews in **Remotion Studio** (`videoedit studio preview`), brand styling, and Review-First human approval before exporting `final.mp4`. Run with `videoedit edit <video>`.

### Creator — a script or idea in, a finished video out
For when you don't have footage yet, just an idea or written script.
Handles: script parsing, scene planning, analysis, storyboard, asset plan,
MasterTimeline, motion treatment, render, QA. Run with
`videoedit create <script>`.

### Assembler — many existing clips in, one film out
For a folder of scenes you've already shot. Handles: scene discovery, order
preservation, a fast rough cut, continuity planning, real transitions, audio
crossfade, loudness normalization, and finish/resume. Run with
`videoedit assemble <scenes_dir> --rough` then `--finish`.

## Asking for changes, in your own words

The conversation doesn't stop at the first result — keep talking to it:

Arabic:
- `شيل الجملة دي`
- `خلي الفيديو أسرع`
- `الكابشن كبير زيادة`
- `حافظ على اللهجة المصرية زي ما هي`
- `خلي المشهد ده أقصر`
- `اشتغل من غير Cloud`

English:
- "Remove this line"
- "Make the video faster"
- "The captions are too big"
- "Keep the Egyptian dialect as it is"
- "Make this scene shorter"
- "Work without cloud"

Because every stage is a re-renderable, inspectable decision (not a baked
video you'd have to redo from scratch), the agent can apply a change and
re-render just the affected part.

## Arabic-first, dialect-preserving

Talking to it in Arabic is a product benefit, not just technical RTL
handling:

- You talk to Claude in Arabic and get Arabic back — naturally, not
  translated from an English template.
- Captions display correctly: RTL, properly shaped, karaoke-style word
  highlighting, and mixed Arabic/English on the same line.
- Egyptian, Gulf, Saudi, and MSA dialects are preserved exactly as spoken —
  the agent never silently turns dialect into formal Arabic.
- **Interaction language never forces transcript translation.** If you talk
  to Claude in Arabic about an English-language video, the video's own
  transcript and captions stay in English; the agent's explanations to you
  are in Arabic. Either direction, your source audio is never rewritten
  just because of the language you used to ask.

The mechanics behind this (RTL shaping, glyph joining, dialect-guard logic)
are detailed in the [User Guide](docs/USER_GUIDE.md) for anyone who wants
them.

## Troubleshooting, in plain language

**"الكابشن مكتوب غلط" / "The caption text is wrong"**
Tell Claude the correct word and ask it to update the caption.

**"الفيديو طويل" / "The video is too long"**
Ask it to shorten the video or remove a specific part.

**"عايز Offline فقط" / "I want offline only"**
Tell it: "Work offline only" / `اشتغل Offline فقط`.

**"أداة ناقصة" / "A system tool is missing"**
Claude tells you exactly which system-level tool (like `ffmpeg`) is
missing and asks before installing or changing anything on your system —
it never installs OS-level software silently.

**"الشغل وقف" / "The work stopped partway"**
Ask Claude to inspect the project state and continue from the saved
project. Every stage is a plain file it can re-read, so it can pick up
supported workflows without starting over — though not every interruption
is guaranteed to resume cleanly; ask it to check first.

## Key features

- **Editing intelligence** — transcript-driven editing, silence/repetition/
  false-start handling, an inspectable EDL, re-renderable edit decisions
  (change a decision, re-render — no need to redo the whole pipeline), and
  a persistent `project.md` memory of what the agent decided and why.
- **Arabic** — RTL captions, Arabic shaping, karaoke-style word highlighting,
  Egyptian/Gulf/Saudi/MSA preservation, mixed Arabic/English text, and no
  hidden dialect conversion, ever.
- **Motion** — a built-in simple motion engine that always works offline,
  optional Remotion rendering, automatic motion-engine fallback, behind-
  subject compositing status reporting, and brand-aware styling.
- **B-roll** — planning with provider fallback, a fully offline path, and
  optional cloud enhancement (Gemini image/video) when keys are set.
- **Creator pipeline** — script → analysis → scenes → storyboard → asset
  plan → timeline → render.
- **Assembler pipeline** — rough cut → finish, preserving scene order, with
  continuity planning, real transitions, audio crossfade, and loudness
  normalization.
- **Brand Profiles** — reusable colors, fonts, and caption presets per brand,
  no source changes needed to add one.
- **Inspectability** — every stage is a plain file you can open:
  `project.md`, transcript, EDL, MasterTimeline, motion/B-roll/QA plans, and
  the final video.

## Offline vs. Cloud

**You can use the core workflows — Editor, Creator, and Assembler — with
zero API keys.** Cloud providers only add optional enhancements on top:

| | Works with zero API keys | What it adds when configured |
|---|---|---|
| Transcription | Yes — local Faster-Whisper | `GEMINI_API_KEY` / `ELEVENLABS_API_KEY` unlock cloud transcription |
| Captions, RTL shaping, karaoke highlight | Yes, fully local | — |
| Editing (silence/repetition/false-start, EDL) | Yes, fully local | — |
| Motion graphics | Yes — built-in simple engine | Remotion (needs Node/npm, still no API key) for richer motion |
| B-roll | Local library/planning fallback | Gemini image/video generation for AI-generated B-roll |
| Visual QA | Basic local checks | Gemini vision for richer QA |
| Brand Profiles, EDL, render, Assembler rough/finish | Yes, fully local | — |

No API key is ever required for the core pipeline to complete. Keys are read
only from `GEMINI_API_KEY` / `ELEVENLABS_API_KEY` environment variables —
never written to a config file, logged, or printed by any command.

## Install with Claude Code

1. Clone or install this repo into your Claude Code skills directory.
2. Open (or restart) Claude Code.
3. Say: **"Set up video-edit-agent and verify it."**

Claude bootstraps everything for you: detects your OS and a compatible
Python (prefers 3.11), builds a private runtime this project owns
(`.runtime/venv` — never your global/system Python), installs the offline
profile, checks `ffmpeg`/`ffprobe` and Node/npm, and reports readiness in
plain language (in whichever language you're talking to it in). It never
installs OS-level software silently — if `ffmpeg` is missing it gives you
the exact command for your OS (`winget`/`choco`/`scoop` on Windows,
Homebrew on macOS, your distro's package manager on Linux) and waits for you
to run it. No API key is ever required or stored.

You never need to understand Python virtual environments, pip extras, or
provider routing to use this path.

## First conversation examples

Arabic:
- `عدل الفيديو ده وخليه أسرع وأنضف`
- `حط كابشن عربي وحافظ على اللهجة المصرية`
- `اعمل فيديو من السكربت ده`
- `اجمع المشاهد دي واعمل rough cut`
- `طبّق البراند ده على الكابشن والموتشن`
- `اشتغل Offline فقط`

English:
- "Edit this video and make it faster and cleaner"
- "Add Arabic captions and keep the Egyptian dialect"
- "Create a video from this script"
- "Assemble these scenes into a rough cut"
- "Apply this brand to the captions and motion"
- "Work offline only"

Once the setup reports ready, just talk to it:

> ارفع فيديو، أو ابعت سكربت، أو حدّد فولدر المشاهد وقلّي عايز تعمل إيه.
> *(Upload a video, send a script, or point me at a folder of scenes and
> tell me what you want.)*

## Technical CLI usage

### Source install (power users)

```bash
git clone https://github.com/eslmamin5-creator/video-edit-agent
cd video-edit-agent
python3 -m pip install -e .          # base CLI only
videoedit setup --profile full-local # builds .runtime/venv, installs the offline profile
```

On Windows (PowerShell), no WSL required:

```powershell
git clone https://github.com/eslmamin5-creator/video-edit-agent
cd video-edit-agent
py -3.11 -m pip install -e .
videoedit setup --profile full-local
```

`videoedit setup` supports:

| Command | What it does |
|---|---|
| `videoedit setup` | Full bootstrap with the recommended `full-local` (offline) profile. |
| `videoedit setup --profile local\|subject\|motion\|core` | Bootstrap with a narrower install profile. |
| `videoedit setup --check` | Read-only: reports readiness, changes nothing. |
| `videoedit setup --repair` | Force-rebuilds the private runtime from scratch, even if it currently appears healthy; never touches anything outside `.runtime/`. |

Re-running `videoedit setup` is always safe — it's idempotent and reuses a
healthy runtime instead of reinstalling.

Installing from PyPI (`pip install video-edit-agent`) still works for the
base CLI and any individual extra (`pip install "video-edit-agent[local]"`),
but a GitHub/source install plus `videoedit setup` is the first-class,
fully-supported path — PyPI is not the only story.

**Supported OS:** Windows (PowerShell, no WSL needed), macOS, Linux.
**Python:** 3.10+ required; 3.11 preferred and auto-selected when available.
**ffmpeg/ffprobe:** required for any rendering; `videoedit setup`/`doctor`
detect it and give exact install guidance if missing — never installed for
you automatically.
**Node/npm:** optional — only needed for the Remotion motion engine; the
built-in simple motion engine works fully offline without it.
**API keys:** always optional. Zero keys is a fully supported, fully
functional setup.

Run `videoedit doctor` any time to see the full capability matrix and the
last `videoedit setup` run's summary.

### Quickstart

```bash
videoedit setup           # one-time bootstrap: private runtime + offline profile + capability check
videoedit doctor           # see the full capability matrix
videoedit edit my_take.mp4
```

Output lands in `my_take_edit/` (an `edit/` folder next to the source video):
`final.mp4`, `transcript_unified.json`, `edl.json`, `captions.ass`, `project.md`,
and QA/B-roll/motion plan JSON files.

### Commands

| Command | Purpose |
|---|---|
| `videoedit open [folder]` / `videoedit status` | Inspect a project folder read-only and view project, runtime, and review state |
| `videoedit check` / `videoedit guide` / `videoedit runtime` | Check basic vs. creative readiness, list example prompts, or inspect active runtime |
| `videoedit edit <video> [--scope surgical\|content\|creative\|legacy]` | Scoped video editing: surgical cuts, captions, direct Remotion Studio creative direction, or treatment-board pipeline |
| `videoedit create <script> [--style ...] [--preset ...]` | Turn a script (`.txt`/`.md`/`.docx`/`.pdf`) into storyboard → asset plan → MasterTimeline → MP4 |
| `videoedit assemble <scenes_dir> --rough` / `--finish` | Build a fast rough cut, then finish with real `xfade`/`acrossfade` transitions and `loudnorm` |
| `videoedit review` / `review-chat` / `review-plan` | Inspect edit cards, review/correct transcript in chat, or approve edit-plan & B-roll treatments |
| `videoedit review-approve-visual` / `review-copy` | Approve visual animation props and exact on-screen copy independently |
| `videoedit revise` / `approve` / `undo` / `remove` / `review-approve` | Request revisions, lock previews, undo edits, and unlock final MP4 rendering |
| `videoedit studio init\|status\|install\|preview\|render\|matte\|refs\|compile-brief\|assets\|lint` | Direct Remotion creative workspace tools and live localhost browser preview |
| `videoedit caption` / `moment` / `full-review` | Creative human-approval gates (`--user-quote`) and versioned full-review renders |
| `videoedit doctor` / `videoedit providers` | Print the capability matrix (`ffmpeg`, Node, providers, engines) |
| `videoedit setup [--profile ...] [--check] [--repair]` | Bootstrap the private runtime and check environment readiness |
| `videoedit config show / set` / `videoedit data-root` | Inspect/edit layered config (never secrets) or manage shared Remotion/model caches |
| `videoedit brand init / validate` / `videoedit project inspect <dir>` | Create/validate a Brand Profile or print a project's `project.md` memory |

## Capability status (V1.0)

Honest per-capability status, using six categories:
`VERIFIED LOCALLY` (a real, non-mocked local acceptance run passed),
`VERIFIED WITH CLOUD` (a real live API call succeeded), `OPTIONAL` (not
required for the core pipeline), `FALLBACK AVAILABLE` (degrades gracefully
to a working alternative), `NOT VERIFIED` (code exists but has no real
acceptance evidence), `REQUIRES API KEY` (blocked until you set one). Run
`videoedit doctor` for a live, machine-specific view of this same matrix.

| Capability | Status | Notes |
|---|---|---|
| Local Arabic & English transcription (Faster-Whisper) | VERIFIED LOCALLY | Local-first transcription runs end-to-end offline with zero API keys while `dialect_guard` preserves Egyptian, Gulf, Saudi, Levantine, MSA, and code-switched speech verbatim. |
| Gemini transcription & visual enrichment | REQUIRES API KEY / OPTIONAL | Optional enhancement when `GEMINI_API_KEY` is set (AI asset generation with explicit approval, reference analysis, vision QA). |
| ElevenLabs transcription | REQUIRES API KEY / OPTIONAL | Optional ultra-high-accuracy bilingual transcription when `ELEVENLABS_API_KEY` is set; never required for local workflows. |
| Arabic captions & Behind-Subject Kashida | VERIFIED LOCALLY | RTL shaping, karaoke word highlight, mixed AR/EN lines, brand fonts, and smart Behind-Subject Arabic Kashida (`ـ`) anchored cleanly at upper-head height. |
| Remotion Studio creative workspace & motion rendering | VERIFIED LOCALLY | Shared Remotion runtime (`videoedit data-root` / `videoedit studio`), beat-level compiled production briefs, TSX rendering, and live `http://localhost:<port>` browser preview (`videoedit studio preview`). |
| Automatic Arabic fonts & SFX provisioning | VERIFIED LOCALLY | Automatically supplies open-licensed Arabic fonts and stages balanced SFX (`stage_audio_assets` + `check_voice_clarity`) when the user provides only raw video, or uses custom user/brand fonts and SFX automatically. |
| HyperFrames motion engine (legacy identifier) | FALLBACK AVAILABLE | Legacy compatibility identifier (`--scope legacy` only); router deterministically falls back to a working engine (`Remotion` or `Simple`) and logs every fallback in `MotionPlanItem.fallback_log`. |
| Motion engine fallback (Remotion/HyperFrames -> Simple) | VERIFIED LOCALLY | Automated regression tests verify unavailable engines degrade cleanly to the built-in Simple offline engine with full audit logging (`tests/test_motion_router.py`). |
| Behind-Subject mask detection, matte & video compositing | VERIFIED LOCALLY | Real MediaPipe (`mediapipe==0.10.21`) + FFmpeg RGBA/alpha WebM speaker isolation (`videoedit studio matte` and legacy compositor) placing typography and graphics visibly behind the speaker. |
| Brand Profiles | VERIFIED LOCALLY | Brand-driven fonts, colors, logos, and caption presets flow through both classic and Remotion Studio pipelines. |
| Offline mode (no API keys) | VERIFIED LOCALLY | `videoedit edit --offline`, `videoedit create --offline`, and `videoedit assemble --offline` each produce a validated `final.mp4` with zero network calls. |
| Real video & audio transitions + loudness normalization (Assembler) | VERIFIED LOCALLY | Renders real FFmpeg `xfade` video blends, `acrossfade` audio transitions, and conservative `loudnorm` normalization without NaN failure on digital silence. |
| J-Cut / L-Cut audio-lead/audio-trail edits | NOT IMPLEMENTED | Intentionally deferred in V1.0; Assembler uses hard cuts, short crossfades, and dissolves. |

## Outputs / project artifacts

Every stage of every pipeline is a plain, inspectable file next to your
video/project — nothing is hidden inside opaque state:

`project.md` (human-readable memory of decisions and why), `transcript_unified.json`,
`edl.json`, `captions.ass`, motion/B-roll/QA plan JSON files, and `final.mp4`.

## Secrets

`GEMINI_API_KEY` and `ELEVENLABS_API_KEY` are read from environment variables
only. They are never written to a config file, never logged, and never printed
by any command, including `doctor`.

## Brand Profiles

Brands live as plain folders under `brands/<name>/` (colors, fonts, avoid-list,
preferred motion engine, caption preset). No source changes needed to add one:

```bash
videoedit brand init my_brand
videoedit brand validate my_brand
videoedit edit my_take.mp4 --brand my_brand
```

## Filming guidelines & V1.0 boundaries

**For studio-grade results in V1.0:**
- Lock your camera on a tripod or steady mount, light your face clearly, and leave distance between yourself and the background wall for sharp Behind-Subject speaker isolation.
- Leave open negative space in the frame (or hold an open hand steady for ~1 second on gesture beats) so icons and callouts anchor cleanly.

**Honest V1.0 boundaries:**
- V1.0 layers typography and visuals behind the speaker inside their real environment — it does not perform Clean Plate room erasure, dynamic frame-by-frame hand tracking, or heavy 3D/physics engine rendering (Blender / Three.js physics).
- J-Cut/L-Cut audio-lead transitions in Assembler remain deferred past V1.0, and `HyperFrames` is a legacy identifier that logs and falls back cleanly to a working motion engine.
- See the [User Guide](docs/USER_GUIDE.md) ([PDF](docs/video-edit-agent-user-guide.pdf)) and [دليل المستخدم](docs/USER_GUIDE.ar.md) ([PDF](docs/video-edit-agent-user-guide-ar.pdf)) for full details.

## Attribution

Inspired by, not forked from, [majedphotos/video-ad-editor](https://github.com/majedphotos/video-ad-editor)
and [browser-use/video-use](https://github.com/browser-use/video-use). See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for exactly what was adapted
versus independently implemented.

## License

MIT — see [LICENSE](LICENSE).
