# video-edit-agent — User Guide (V1.0)

*Version 1.0 — User-facing product guide. For architectural decisions and internal contracts, see `docs/VISION.md` and `agent/core_instructions.md`.*

This Markdown file (`docs/USER_GUIDE.md`) is the single source of truth for the English PDF guide (`docs/video-edit-agent-user-guide.pdf`, built via `scripts/build_user_guide.py`). Edit this file rather than hand-editing the generated PDF.

## What is video-edit-agent?

**video-edit-agent** (CLI: `videoedit`) is an Arabic-first, model-agnostic AI video editing and creative direction agent built for **Claude Code**, powered by **Claude Code + Remotion + Faster-Whisper + FFmpeg**.

Talk to it in plain Arabic or English — no timeline juggling and no rigid templates. Acting as a Senior Video Editor and Creative Director, the agent listens to every spoken word with millisecond timing, preserves spoken Arabic dialect verbatim, removes silences and failed retakes, isolates the speaker layer, composites Arabic captions and Behind-Subject motion graphics, opens a live browser preview in **Remotion Studio**, and exports the final MP4 only after your explicit human approval.

The entire core stack runs **locally on your machine with zero required API keys**, protecting your footage privacy while remaining optionally enhanced (never gated) by cloud providers (`GEMINI_API_KEY` and `ELEVENLABS_API_KEY`).

## Start Here — One-Step Installation

### Recommended Setup (Inside Claude Code, Zero Coding Required)

1. Open **Claude Code** on your computer in a new conversation.
2. Copy and send this setup prompt:

```text
Install and set up Video Edit Agent on my machine from:
https://github.com/eslmamin5-creator/video-edit-agent.git

Use the recommended setup from the repository. Check my system and tell me
if any system-level tool (Python, Node.js, or FFmpeg) is missing before
installing it, and let me know as soon as the project is ready to use.
```

Claude detects your OS and a compatible Python version (Python 3.11 preferred), builds a project-owned runtime environment, installs the local offline profile, verifies `ffmpeg`, `Node.js`, and the shared Remotion runtime, and confirms readiness in your language. No API key is required.

3. Once setup finishes, open a conversation in your video folder and state what you want naturally:

- English: `"Clean up this video and add captions"` · `"Make a designed edit matching my reference video"` · `"Create a video from this script"` · `"Assemble these scenes into one film"`
- Arabic: `عدل الفيديو ده وشيل السكتات وحط كابشن` · `اعمل مونتاج إبداعي بنفس روح الريفرنس` · `اعمل فيديو من السكربت ده` · `اجمع المشاهد دي`

### Power Users (Direct Manual CLI Setup)

```bash
git clone https://github.com/eslmamin5-creator/video-edit-agent.git
cd video-edit-agent
python -m pip install -e .
videoedit setup --profile full-local
videoedit doctor
```

To install optional cloud SDKs directly into an editable environment, run `pip install -e ".[gemini]"` or `pip install -e ".[all]"`.

## What to Put in Your Project Folder (Automatic Fonts & SFX Included)

Dropping **only your raw video file** into a plain folder is enough to get started (`"Use this folder"` / `videoedit open <folder>`).

> **Automatic Arabic Fonts & Sound Effects:** Even if you do not have custom fonts or sound effects ready, the agent automatically provides and selects appropriate open-licensed Arabic typography (including smart Arabic Kashida stretching for Behind-Subject words) and stages suitable licensed/default sound effects automatically — verifying every mix with `check_voice_clarity` so effects never overpower the speaker's voice.

When you want deeper customization, simply drop optional assets alongside your video and the agent discovers them automatically:

- **Reference videos or images (`refs/` or beside the source video):** clips whose pacing, framing, and motion grammar you admire. The agent produces a durable `reference_analysis.json` to adapt their visual spirit without rigid template copying.
- **Brand assets (`brand/` or `brands/<name>/`):** your logo, `brand.yaml` palette/typography config, or product screenshots and visuals to weave into explanations.
- **Custom fonts or SFX (optional):** place custom `.ttf`/`.otf` font files or `.wav`/`.mp3` sound effects inside your project folder (`sfx/`, `audio/`, `brand/`) or point `VIDEOEDIT_USER_SFX_DIR` to your personal sound library, and the agent uses them automatically instead of the built-in defaults.

## The Three Core Workflows: Editor, Creator, and Assembler

Describe what you have and the agent routes your request to the matching workflow, scoping execution strictly to what you asked for:

| You have... | What you say | Workflow invoked |
|---|---|---|
| One raw recording (talking-head, explainer, ad take) | `"Clean up pauses and add captions"` / `"Design this like my reference"` | **Editor** (`videoedit edit`) |
| A written script or concept, no footage yet | `"Create a video from this script"` | **Creator** (`videoedit create`) |
| Multiple pre-shot clips or scenes | `"Assemble these scenes into one film"` | **Assembler** (`videoedit assemble`) |

### 1. Raw Footage → Editor (`videoedit edit`)

`videoedit edit` scopes work across four explicit modes (`--scope`) so a quick trim never triggers heavy rendering:

- **Surgical cleanup (`--scope surgical` — default):** fast local pause removal and semantic retake cleanup (preserving intentional rhetorical repetition), or instant head/tail trims (`--cut-first` / `--cut-last`) with zero transcription overhead. Your original file is never modified; output lands under `edit/surgical/` with an EDL, cut summary, and instant `videoedit undo`.
- **Content cleanup + captions (`--scope content`):** runs surgical cleanup and generates shaped RTL Arabic / English captions with word-level highlight sync.
- **Direct Remotion creative direction (`--scope creative`):** produces the clean cut first, then stages the **Remotion Studio** workspace (`edit/creative/workspace/`) with your clean video, word-timed transcript, reference contact sheets, brand assets, speaker matte tooling, and Remotion TSX execution contract.
- **Classic treatment-board pipeline (`--scope legacy`):** runs the full profile-driven pipeline (`minimal`, `balanced`, `dynamic`) with B-roll planning and treatment-card previews.

```bash
# Instant trim of the first 5 seconds (no ASR required)
videoedit edit my_take.mp4 --cut-first 5

# Cut pauses only, or cut pauses + retakes and add captions
videoedit edit my_take.mp4 --do cut-pauses
videoedit edit my_take.mp4 --scope content --do cut-pauses,retakes,captions

# Launch the Creative Director + Remotion Studio workspace with references and brand
videoedit edit my_take.mp4 --scope creative --brand my_brand --refs ./refs --request "Dynamic edit matching the reference spirit"

# Run the classic treatment-board workflow with a balanced profile for Reels
videoedit edit my_take.mp4 --scope legacy --profile balanced --preset reel --brand my_brand
```

Key `videoedit edit` options:
`--scope surgical|content|creative|legacy` · `--do cut-pauses,retakes,captions` · `--cut-first <sec>` · `--cut-last <sec>` · `--profile minimal|balanced|dynamic` · `--preset reel|tiktok|shorts|square|landscape` · `--brand <name>` · `--brand-path <dir>` · `--refs <path>` · `--project <dir>` · `--caption-style <name>` · `--request "<text>"` · `--draft` · `--no-creative` · `--yes / --no-review` · `--offline` · `--allow-model-download`.

### 2. Script or Idea → Creator (`videoedit create`)

Use Creator when starting from a written script (`.txt`, `.md`, `.docx`, or `.pdf`) with no camera footage yet. It parses structure and pacing, plans scenes, generates a storyboard and asset plan, builds a re-renderable `MasterTimeline`, applies brand-aware motion treatments, renders, and runs QA.

```bash
videoedit create my_script.txt --style mixed --preset reel --brand my_brand
videoedit create my_script.md --style infographic --preset landscape --offline
```

`videoedit create` options:
`--brand <name>` · `--style motion|cinematic|infographic|mixed` (default `mixed`) · `--preset reel|tiktok|shorts|square|landscape` (default `reel`) · `--offline`.

### 3. Pre-Shot Scenes → Assembler (`videoedit assemble`)

Use Assembler when you have a folder of pre-shot clips ready to become one cohesive film. It discovers scenes, respects your ordering policy (discovered order, filename order, or script-aligned order), builds a fast preview rough cut (`--rough` → `edit/rough_cut.mp4`), and finishes (`--finish`) by reusing that exact plan to render real `xfade` video transitions, `acrossfade` audio blends, and conservative `loudnorm` loudness normalization. Interrupted runs can be safely resumed from `--rough` to `--finish`.

```bash
# Fast rough cut with strict scene-order preservation
videoedit assemble my_scenes_dir --rough --preserve-order

# Final polished film reusing the rough cut plan with transitions and loudness normalization
videoedit assemble my_scenes_dir --finish --preset landscape --brand my_brand

# Align scenes automatically against a written script
videoedit assemble my_scenes_dir --rough --order script --script story.md
```

`videoedit assemble` options:
`--rough` · `--finish` · `--preserve-order` · `--order filename|script` · `--script <path>` · `--brand <name>` · `--preset reel|tiktok|shorts|square|landscape` · `--offline`.

## Review-First Workflow & Remotion Studio Workspace

V1.0 enforces a strict **Review-First** philosophy: **no unexpected B-roll or motion appears for the first time in a finished export, and automated model QA never counts as user approval.**

### A. Treatment-Board & Chat-First Review Cycle

In the review-gated editing pipeline, decisions flow through explicit, inspectable checkpoints before final MP4 export:

1. **Inspect Plan, Transcript & Edit Decisions (`review` / `review-chat` / `review-plan`):**
   - `videoedit review <video>`: displays cut statistics, stable camera/caption settings, and treatment cards with micro-previews.
   - `videoedit review-chat <edit_dir> --open` followed by `videoedit review-chat <edit_dir> "<your message>"`: chat-first transcript review with low-confidence flags, on-demand audio snippets, and verbatim corrections (`review-correct`, `review-flag`, `review-resolve`) without ever mutating raw ASR output.
   - `videoedit review-plan <edit_dir> --open` followed by `videoedit review-plan <edit_dir> "<your message>"`: chat-first edit-plan and B-roll review before any assets are generated or rendered. Approving a slot treatment never silently approves cloud AI image generation without explicit consent.
2. **Decoupled Visual & Copy Approval (`review-approve-visual` / `review-copy`):**
   - `videoedit review-approve-visual <edit_dir> [treatment]`: approves how a headline or hook title looks and animates independently of its wording, locking its visual props.
   - `videoedit review-copy <edit_dir> "<approved text>" --treatment hook_title`: locks the exact on-screen copy without resetting visual approval.
3. **Iterate & Lock Previews (`revise` / `approve`):**
   - `videoedit revise <video> "Soften the zoom and raise the headline"` (or `--id <scene>`, `videoedit remove`, `videoedit undo`): invalidates only the changed treatment's prior approval and renders a fresh preview.
   - `videoedit approve <video>`: locks every reviewed treatment to reproduce its preview faithfully.
4. **Final Render Gate & MP4 Export (`review-approve` → Final MP4):**
   - `videoedit review-approve <edit_dir>`: verifies zero unresolved transcript segments or pending plan slots remain and flips `ready_for_final_render=true`.
   - Re-running `videoedit edit <video> --yes` (or `videoedit edit <video>` after `approve`) exports the verified H.264/AAC `final.mp4`.

```text
review / review-chat / review-plan
        ↓
review-approve-visual / review-copy
        ↓
revise (or undo / remove) ──→ approve
        ↓
  review-approve
        ↓
Final MP4 Export (final.mp4)
```

### B. Direct Remotion Creative Workspace (`videoedit studio`)

For bespoke creative edits (`--scope creative`), the agent works inside `edit/creative/workspace/` backed by a shared Remotion installation (`videoedit studio install <video> --approve`, installed once per toolchain version under `videoedit data-root` and linked cleanly across projects):

1. **Discovery & Transcript/Cue Gates:** the agent asks 2–4 short, plain-language discovery questions first, then presents chronological caption blocks (`videoedit caption present`) plus two Behind-Subject keyword options (`Option A` / `Option B`) and waits for your explicit choice before cutting mattes or authoring TSX.
2. **Reference Analysis, Compiled Production Brief, Assets & Matte:** records durable reference insights (`videoedit studio refs`), compiles `brief.md` into a beat-level `production_brief.md` (`videoedit studio compile-brief` & `check-brief`), routes assets across a 7-tier priority ladder (`videoedit studio assets`), extracts an alpha speaker layer (`videoedit studio matte`), and runs technical checks (`videoedit studio lint`).
3. **Moment Previews & Live Browser Preview (`Remotion Studio`):** renders targeted moment previews (`videoedit studio render`, `videoedit review summary|moments`) and launches **Remotion Studio** locally in your browser before any final render:

```bash
videoedit studio preview my_take.mp4 --open
```

Open the printed `http://localhost:<port>` link to scrub frame-by-frame, inspect typography, depth, and audio mix live, and direct changes in plain language with timestamps (for example: *"At 0:06 the word behind my head sits too low — move it up slightly"*). Each approval is bound strictly to your own words (`videoedit moment approve <video> 1 --user-quote "..."`) and invalidated automatically only if that specific moment's dependencies change.
4. **Full-Review Gate & Validated Final Export (`full-review`):** once `BLOCKERS: 0` is reached and you authorize the full render:
   - `videoedit full-review allow <video> --user-quote "..."` → `videoedit full-review render <video>` (archives a versioned `full_review_vNNN.mp4` without overwriting earlier cuts) → `videoedit full-review present <video>` → `videoedit full-review approve <video> --user-quote "..."`, which validates video/audio streams and duration before writing `edit/final.mp4` and `edit/final.json`.

## Arabic-First Experience & Non-Negotiable Dialect Preservation

- **Verbatim Dialect Preservation:** Egyptian, Gulf, Saudi, Levantine, MSA, and code-switched Arabic/English speech are transcribed and captioned **exactly as spoken**. `dialect_guard` actively blocks silent normalization or translation into formal MSA.
- **Independent Interaction Language:** talk to the agent in Arabic about an English video, or in English about an Egyptian-dialect video — your conversation language never alters or translates the source transcript.
- **RTL Shaping & Smart Behind-Subject Kashida:** bottom captions render with accurate RTL glyph joining, bidi ordering, and karaoke word highlighting (kept clean without Kashida). Short and medium Arabic keywords placed **Behind-Subject** automatically apply smart Arabic Kashida (`ـ` / `U+0640`, e.g., `مـــونتاج`) strictly between valid connecting letter pairs and anchor near upper-head/forehead height (~18% from top) so letters remain crisp and readable around the speaker.

## Filming Guidelines for Best V1.0 Results & Honest V1.0 Boundaries

### 4 Filming Tips for Studio-Grade Output

1. **Lock your camera on a tripod or fixed mount:** steady framing eliminates background drift so speaker segmentation (`matte`) and Behind-Subject typography stay rock-solid without edge jitter.
2. **Use clean front lighting and step away from the back wall:** good illumination on your face plus physical separation from the background gives sharp matte edges around hair, shoulders, and hands when graphics pass behind you.
3. **Leave breathing room in the frame or hold an open hand steady for ~1 second:** if you want an icon, stat card, or visual callout placed beside you or resting above your palm, leave open negative space in the frame or hold your open hand steady for roughly one full second on the key phrase so the layout anchors cleanly.
4. **Enunciate key anchor words clearly:** visual entrances and subtle sound accents lock onto word-level timestamps to the millisecond.

### Honest V1.0 Boundaries

To keep V1.0 fast, deterministic, privacy-preserving, and free of uncanny artifacts, this release has clear architectural boundaries:

- **No Clean Plate background removal or full room replacement:** V1.0 isolates the speaker to layer typography and visuals *behind* you inside your real room (*environment invasion*), rather than erasing backgrounds via a clean plate or pasting artificial sticker cutouts onto synthetic backdrops.
- **No continuous frame-by-frame hand tracking:** on-screen elements anchor to deliberate spatial zones and timed speech beats rather than tracking a moving hand across frames — holding a gesture steady for ~1 second produces the sharpest visual lock.
- **No heavy 3D or physics engines:** V1.0 deliberately avoids heavy external 3D/physics runtimes (such as Blender, Three.js Rapier physics, or sprawling animation library stacks) in favor of deterministic local Remotion + FFmpeg compositing.
- **Additional transparent scope notes:** J-Cut and L-Cut audio-lead transitions are not enabled in Assembler in V1.0; `HyperFrames` remains a legacy compatibility identifier that always logs and falls back cleanly to a working engine (`Remotion` or `Simple`).

## Offline vs. Cloud Capabilities

Local Arabic/English speech transcription (Faster-Whisper), Remotion motion rendering and browser previews, Behind-Subject compositing, and all three workflows (`edit`, `create`, `assemble`) are verified and run locally with **zero API keys**:

| Capability | Works Locally (Zero API Keys) | Optional Cloud Enhancement |
|---|---|---|
| Arabic & English Transcription (ASR) | Yes — verified local **Faster-Whisper** with dialect guard | `ELEVENLABS_API_KEY` or `GEMINI_API_KEY` for ultra-high bilingual terminology accuracy |
| Motion Graphics & Live Browser Preview | Built-in simple engine + local **Remotion Studio** (Node/npm, no API key) | — |
| Behind-Subject Matte & Arabic Typography | Yes — fully local (MediaPipe + FFmpeg + RTL/Kashida) | — |
| Arabic Fonts & Sound Effects (SFX) | Built-in automatic provisioning + local user/brand folders | — |
| Visual Assets, B-roll & Reference Analysis | Local library, extracted contact sheets & Claude frame analysis | `GEMINI_API_KEY` for bespoke AI-generated illustrations (with approval) & extended vision QA |

`GEMINI_API_KEY` and `ELEVENLABS_API_KEY` are read strictly from environment variables or a local `.env` file — never stored in config files and never printed or logged by any CLI command (including `videoedit doctor`).

## What You Receive (Inspectable Artifacts)

Every decision is stored as a plain, human-inspectable file beside your project — your original source video is never modified:

- **Approved Final Video:** `edit/final.mp4` (paired with `edit/final.json`, history under `edit/final_history/`, and surgical cuts under `edit/surgical/`).
- **Transcript & Captions:** `transcript_unified.json`, `captions.ass`, and rendered display captions `workspace/public/captions.json`.
- **Editorial & Creative Plans:** `edl.json`, `project.md`, and for creative studio projects: `edit/creative/reference_analysis.json`, `brief.md`, `production_brief.md`, `asset_manifest.json`, and versioned full-review renders `full_review_vNNN.mp4`.

## Ready-to-Copy Prompts & Troubleshooting

### Prompts to Copy into Claude Code

- **Fast Daily Social Edit (Cleanup + Captions + Brand):**
  `"Edit the video in this folder: remove pauses and failed retakes, add accurate Arabic captions preserving my exact spoken dialect, apply my brand colors, and show me the review summary before final export."`
- **Full Creative Edit (Remotion Motion + Behind-Subject):**
  `"Create a 1080x1920 creative edit for the video in this folder: clean up the audio, add crisp bottom captions, place key concepts as bold Behind-Subject typography and visuals behind me with subtle sound design, and open the live browser preview so I can review before rendering MP4."`

### Quick Troubleshooting

- **Fix a caption word or adjust timing/position:** tell Claude the sentence number or timestamp (*"At 0:14 change that word and raise the text slightly"*) — only the affected segment or moment re-renders.
- **Step back one change:** say `"Undo"` or run `videoedit undo <video>`.
- **Check machine and project readiness anytime:**

```bash
videoedit status
videoedit check
videoedit doctor
videoedit setup --check
```

## Technical Appendix — Complete V1.0 CLI Command Reference

| Command | Purpose |
|---|---|
| `videoedit open [folder]` | Inspect and remember a project folder (source video, references, brand, scripts) read-only |
| `videoedit status` | Concise view of `PROJECT`, `RUNTIME`, `EDIT STATE`, and the next action |
| `videoedit check [--fetch-asr-model]` | Readiness split into basic vs. creative editing (downloads local ASR model only when permitted) |
| `videoedit guide` | Print a concise cheat sheet of natural-language requests |
| `videoedit runtime` | Show active `videoedit` version, checkout path, commit, runtime root, FFmpeg, Node, and ASR |
| `videoedit edit <video> [options]` | Edit a raw video across `surgical`, `content`, `creative`, or `legacy` scopes |
| `videoedit create <script> [options]` | Turn a script (`.txt`/`.md`/`.docx`/`.pdf`) into storyboard, asset plan, timeline, and MP4 |
| `videoedit assemble <scenes_dir> [--rough\|--finish]` | Assemble pre-shot scene clips into a fast rough cut or finished film with transitions & loudnorm |
| `videoedit review [summary\|moments\|moment\|captions\|asset] <video>` | Show editing plan cards, or creative caption/moment review status and blocker count |
| `videoedit review-chat <edit_dir> ["<msg>"] [--open]` | Interactive chat-first transcript review and verbatim corrections |
| `videoedit review-plan <edit_dir> ["<msg>"] [--open]` | Interactive chat-first edit-plan and B-roll treatment review |
| `videoedit review-approve-visual <edit_dir> [treatment]` | Approve visual look and motion of a text treatment independently of its copy |
| `videoedit review-copy <edit_dir> "<text>" [--treatment ...]` | Approve exact on-screen copy without resetting visual approval |
| `videoedit revise <video> "<request>" [--id <scene>]` | Request a treatment or creative scene revision and render an updated preview |
| `videoedit approve <video>` | Lock reviewed treatments to match their exact previews |
| `videoedit review-approve <edit_dir>` | Flip `ready_for_final_render=true` once all review blockers are resolved |
| `videoedit undo <video>` / `videoedit remove <video> <id>` | Revert to the previous edit state or remove a treatment |
| `videoedit studio init\|status\|install\|relink\|preview\|review\|render\|frames\|matte\|refs\|compile-brief\|check-brief\|assets\|lint\|moments` | Direct Remotion creative workspace tools and live localhost browser preview |
| `videoedit caption-decision` / `videoedit caption` | Manage caption inclusion decisions and display-only caption revisions (`--user-quote`) |
| `videoedit moment present\|approve\|note\|reject\|reopen\|remove` | Per-moment creative presentation receipts and human approvals (`--user-quote`) |
| `videoedit full-review status\|allow\|render\|present\|approve` | Revisioned full-video render gate and final validated export to `edit/final.mp4` |
| `videoedit brand init\|validate <name>` | Scaffold or validate a Brand Profile under `brands/<name>/` |
| `videoedit data-root show\|set\|audit` | Manage the shared Remotion runtime, model cache, and npm cache root |
| `videoedit doctor` / `videoedit providers` | Print full capability matrix and transcription/motion provider availability |
| `videoedit setup [--profile ...] [--check] [--repair]` | Bootstrap, verify, or rebuild the private `.runtime/` environment |
| `videoedit config show\|set` / `videoedit project inspect <dir>` | Inspect/update layered configuration or print `project.md` decision history |
