# Quick Start — Video Edit Agent (`V1.0`)

📘 **Full Creator Guides:** **[English Guide (Markdown)](USER_GUIDE.md) · [English Dark PDF](video-edit-agent-user-guide.pdf) · [دليل صانع المحتوى (Markdown)](USER_GUIDE.ar.md) · [الدليل العربي (Dark PDF)](video-edit-agent-user-guide-ar.pdf)**
🏠 **Storefronts:** **[English README](../README.md) · [الواجهة العربية](../README.ar.md)**

---

## 1. Fastest Start for Creators (Inside Claude Code — Zero CLI Needed)

1. **One-time 60-second setup:** Open **Claude Code** on Windows, Mac, or Linux and send:

```text
Install and set up Video Edit Agent on my machine from:
https://github.com/eslmamin5-creator/video-edit-agent.git

Use the recommended setup from the repository. Check my system and ask me
before installing any missing system-level tool (Python, Node.js, or FFmpeg),
and confirm as soon as the studio is ready to use.
```

2. **Drop your raw video into a folder** (optional: drop a reference video in `refs/` and your logo/colors in `brand/`. Don't have custom Arabic fonts or SFX? The agent supplies licensed Arabic fonts and balanced sound effects automatically).
3. **Ask in plain Arabic or English:**
   - **Clean Cut + Verbatim Dialect Captions:**
     `نظّف الفيديو ده من السكتات والإعادات، وحط كابشن عربي يحافظ على لهجتي زي ما هي.`
     *"Clean up pauses and failed retakes, and add synchronized captions keeping my exact spoken dialect."*
   - **Full Reference-Led Creative Studio Edit (Behind-Subject + 3D-Depth Cards):**
     `اعمل مونتاج إبداعي للفيديو ده بنفس روح الريفرنس وبهوية البراند، ضيف الكلمات المهمة ورايا وبطاقات 3D متحركة، وافتح لي المعاينة في المتصفح.`
     *"Create a branded edit matching my reference video's rhythm, place stretched keywords behind me with 3D-depth cards, and open the live browser preview before exporting."*
4. **Preview & Direct Live:** Scrub the interactive `Remotion Studio` preview in your browser, tweak any second or delete any sentence by its number in chat, and approve to export `edit/final.mp4` (your original video is never modified).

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
