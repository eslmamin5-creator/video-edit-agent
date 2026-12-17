# Quick Start — Video Edit Agent (`V1.0`)

📘 **Full Creator Guides:** **[English Guide (Markdown)](USER_GUIDE.md) · [English Dark PDF](video-edit-agent-user-guide.pdf) · [دليل صانع المحتوى (Markdown)](USER_GUIDE.ar.md) · [الدليل العربي (Dark PDF)](video-edit-agent-user-guide-ar.pdf)**
🏠 **Storefronts:** **[English README](../README.md) · [الواجهة العربية](../README.ar.md)**

---

## 1. Fastest Start for Creators (Inside Claude Code — Zero CLI Needed)

1. **One-time setup (~15–25 minutes depending on internet speed):** Make sure **Claude Code** is installed on Windows, Mac, or Linux, open it, and send one short message:

```text
Install this project: https://github.com/eslmamin5-creator/video-edit-agent.git
```

*(Arabic: `سطبلي المشروع ده: https://github.com/eslmamin5-creator/video-edit-agent.git`)*

   - The agent inspects your machine first and asks **one consolidated approval (Single Batch Approval)** covering any missing prerequisites and your preferred install drive/folder (`C:` or `D:`, English path without spaces — noting that default `pip`/`npm`/speech-model caches usually stay on `C:` unless changed manually).
   - This one-time setup downloads the rendering libraries, local speech model, and dependencies once; starting new video projects afterward is much faster without reinstalling.
   - **After setup finishes:** If any system tool (`Python`, `FFmpeg`, or `Node.js`) was newly installed, close your terminal or Claude Desktop completely and reopen it so `PATH` refreshes, then open a new chat inside the project folder. If those tools were already installed, just open a new chat inside the project folder directly.

2. **Drop your video in the project folder and tell it:**
   - Arabic: حط الفيديو في فولدر المشروع وقوله: `اعملي مونتاج للفيديو ده`
   - English: *"Edit this video for me."*
   - **Optional reference video:** Place a reference video in `refs/` or alongside your video so the agent draws inspiration from its overall vibe and pacing while staying faithful to your brand identity (with optional deeper video analysis via `GEMINI_API_KEY`). You can also add your logo/colors in `brand/` (if you don't have custom Arabic fonts or SFX, the agent supplies licensed Arabic fonts and balanced sound effects automatically).

3. **Review gates before final export:**
   - If your request is broad/ambiguous, the agent asks a quick scope question (clean cut + captions vs. full creative edit).
   - In the creative path, it walks you through: **(1) 2–4 quick discovery questions**, **(2) transcript, captions, and two options for the large Behind-Subject words** right in chat (keeping your spoken Arabic dialect verbatim, with sentence-number editing/deletion), and **(3) the live interactive browser preview (`Remotion Studio`)** before exporting `edit/final.mp4` (your original video is never modified).

---

## 2. Four Golden Filming Rules for Studio Output

1. **Lock your camera on a tripod** for rock-solid framing and Behind-Subject layers.
2. **Use clear front lighting and step away from your real background wall** for sharp speaker edges on Windows and Mac.
3. **Speak key anchor words clearly** so visual entrances and sound accents lock onto your words to the millisecond.
4. **Hold your open hand steady for ~1 second** whenever you gesture for an icon or callout card to appear above your palm.

---

## 3. Technical Appendix (For Developers & Power Users)

### 3.1 Manual CLI Installation from Source (Alternative to Claude Code Setup)

```bash
git clone https://github.com/eslmamin5-creator/video-edit-agent.git
cd video-edit-agent
python -m pip install -e .
videoedit setup --profile full-local
videoedit doctor
```

On Windows PowerShell (no WSL needed): replace line 3 with `py -3.11 -m pip install -e .`.

### 3.2 Optional Cloud Enhancement Keys

Optional environment variables (`GEMINI_API_KEY` and `ELEVENLABS_API_KEY`) are read locally from `.env` or your shell environment only, are never logged or printed by any command, and are never required for the local pipeline.

### 3.3 Concise `videoedit` CLI Reference

| Command | Purpose |
|---|---|
| `videoedit open [folder]` / `videoedit status` | Inspect a project folder read-only and display current state and next step |
| `videoedit check` / `videoedit doctor` | Verify local readiness (`FFmpeg`, `Faster-Whisper`, `Node`, `Remotion`) |
| `videoedit edit <video> [--scope surgical\|content\|creative]` | Edit filmed footage: clean cuts, synced captions, or full creative direction |
| `videoedit studio preview <video> --open` | Launch the live interactive browser preview (`Remotion Studio`) |
| `videoedit review summary\|moments <video>` | View caption and creative moment approval status in chat |
| `videoedit caption` / `videoedit moment` / `videoedit full-review` | Human review gates for captions, scenes, and validated `edit/final.mp4` export |
| `videoedit brand init\|validate <name>` | Scaffold or validate a Brand Profile folder under `brands/<name>/` |
| `videoedit undo <video>` | Step back one edit immediately while keeping the original source file untouched |
| `videoedit create <script>` *(Experimental)* | Experimental CLI workflow for turning a written script into a draft video |
| `videoedit assemble <scenes_dir> --rough\|--finish` *(Experimental)* | Experimental CLI workflow for joining multiple pre-shot clips into one video |

### 3.4 Common Direct CLI Examples

```bash
# Fast clean cut (silences + failed retakes) or instant head trim
videoedit edit my_video.mp4 --do cut-pauses,retakes
videoedit edit my_video.mp4 --cut-first 5

# Clean cut + synchronized RTL Arabic / English captions
videoedit edit my_video.mp4 --scope content --do cut-pauses,retakes,captions

# Full Creative Director + Remotion Studio live browser preview
videoedit edit my_video.mp4 --scope creative --brand my_brand --refs ./refs --request "Dynamic branded edit matching the reference"
videoedit studio preview my_video.mp4 --open
videoedit review summary my_video.mp4
```

> *This is Version 1.0 — all-new capabilities are on the way. Follow along for upcoming updates from **Eslam Amin · AI Systems Builder** on [LinkedIn](https://www.linkedin.com/in/eslam-amin-999621344/) and [GitHub](https://github.com/eslmamin5-creator/video-edit-agent).*
