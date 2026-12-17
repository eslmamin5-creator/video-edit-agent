# SKILL.md

Skill/capability summary for agents or tools that discover repositories via a
`SKILL.md` convention. Full instructions: [`agent/core_instructions.md`](agent/core_instructions.md).

**What this repo builds:** `videoedit` — an Arabic-first, model-agnostic CLI
that turns a raw video + optional Brand Profile into an edited, captioned,
re-renderable result. No API keys required; cloud providers (Gemini,
ElevenLabs) enhance it when configured but are never load-bearing.

## Setting this up as a Claude Code Skill

If you (the agent) have been asked to install or set up `video-edit-agent` for
the first time — including short prompts like `"سطبلي المشروع ده [رابط الريبو]"`
or `"set up video-edit-agent and verify it"` — follow this safe first-time
installation sequence first, then run the bootstrap and stop there (do not start
editing videos until it reports ready):

### Safe First-Time Installation (Mandatory)

1. **Inspect the machine first:** Check for missing prerequisites and present
   one unified list covering `Python >= 3.10`, `FFmpeg`, `Node.js LTS`, and
   `Chrome`/`Edge` (noting that the local ASR speech model and shared
   `Remotion` runtime are downloaded later on demand with approval).
2. **Single Batch Approval:** Ask **one consolidated question** covering:
   (1) approval to install all missing prerequisites, and (2) the preferred
   install path/drive (e.g. `D:\Projects\video-edit-agent` or
   `C:\Projects\video-edit-agent` — an English path without spaces), with a
   brief note that some default caches (`pip`, `npm`, and the speech model)
   usually stay on `C:\` unless their paths are changed manually. Wait for the
   user's approval before installing or cloning.
3. **Bootstrap inside the chosen project folder:**
   1. `cd` into this repo.
   2. Run `videoedit setup --profile full-local` if `videoedit` is already on
      PATH; otherwise run `python3 -m pip install -e .` (or `py -3.11 -m pip
      install -e .` on Windows) once to get the base CLI, then run
      `videoedit setup --profile full-local`.
   3. This builds a private runtime at `.runtime/venv` (never the system
      Python), installs the offline profile, checks ffmpeg/ffprobe and
      Node/npm, and prints a plain readiness report ending in `Ready.` or
      `Not fully ready yet` with exact next steps (e.g. an OS-specific ffmpeg
      install command). It never installs OS-level software itself and never
      stores any API key.
   4. Re-running `videoedit setup` is always safe (idempotent) — use it to
      verify readiness at any time. `videoedit setup --check` does the same
      check without changing anything. `videoedit setup --repair` force-rebuilds
      the private runtime from scratch, even if it currently appears healthy.
   5. Once it reports ready, use the private runtime's own CLI going forward:
      `.runtime/venv/bin/videoedit` (`.runtime\venv\Scripts\videoedit.exe` on
      Windows) — or just `videoedit` if that path is on PATH.
4. **Clear post-install handoff:**
   - If any system tool (`Python`, `FFmpeg`, or `Node.js`) was installed:
     instruct the user to close the terminal or Claude Desktop app completely
     and reopen it so `PATH` refreshes, then open a new conversation inside the
     project folder.
   - If all system tools were already present: instruct the user to open a new
     conversation inside the project folder directly so instructions and hooks
     load cleanly.

Full bootstrap implementation: `src/video_edit_agent/bootstrap/`
(`detect.py`, `runtime.py`, `dependencies.py`, `ffmpeg.py`, `node.py`,
`capabilities.py`, `report.py`, `setup.py`). `videoedit doctor` after setup
shows the full capability matrix plus the last setup run's summary.

**Key entry points:**
- CLI: `src/video_edit_agent/cli/main.py` (`videoedit edit|doctor|providers|setup|config|brand|project`)
- Bootstrap/install UX: `src/video_edit_agent/bootstrap/`
- Pipeline orchestration: `src/video_edit_agent/core/pipeline.py`
- Tests: `pytest tests/ -v`

**Hard constraint:** dialect-preserving transcription only — see
`src/video_edit_agent/language/dialect_guard.py` and the "Non-negotiable
rule" section of `agent/core_instructions.md`.
`TRANSCRIBE, DON'T TRANSLATE / REWRITE / FORMALIZE / DIALECT-CONVERT`.

## Talking to the user

This is a conversational agent, not a CLI the user has to memorize. Match
your interaction language (onboarding, status, questions, completion
reports) to whatever language the user is typing in — Arabic in, Arabic out;
English in, English out. This is independent of the transcript/media
language, which is never adjusted and never dialect-converted. See
"Interaction language: follow the user, not the transcript" and
"Natural-language workflow routing" in `agent/core_instructions.md` for the
full rules and the Editor/Creator/Assembler routing table. If a user's first
message is a capability question ("إنت بتعمل إيه؟" / "What can you do?"),
give the short three-workflow explanation from `README.md` before doing
anything else.

**Transcript review is chat-first.** Show the numbered transcript in the
conversation (`videoedit review-chat`), let the user answer naturally
(`9: <sentence>`, `14 صح`, `15 غير كلمة X إلى Y`, `اسمعني الجملة 15`), save
their corrections, then continue to edit-plan review. Never send them to open
WAV/JSON/ASS files; audio is on demand only. Approving a transcript segment
does not approve hook copy. Details: "Transcript review is chat-first" in
`agent/core_instructions.md`.
