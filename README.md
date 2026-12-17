# Video Edit Agent (`V1.0`)

**Your AI Senior Video Editor & Creative Director inside Claude Code — built for Talking-Head videos, Reels, and Ads.**

Talk to it in everyday **Arabic or English**. Drop a raw recording into a folder, and let the agent cut awkward pauses, preserve your exact spoken Arabic dialect word-for-word, glide bold typography **behind your back** on Windows and Mac, craft reference-driven scenes with **3D-depth motion cards**, and open a live interactive preview in your browser before exporting your final MP4 — **100% locally on your machine with zero required API keys.**

**English | [العربية](README.ar.md)**

📘 **[Creator's Guide (English) — Dark PDF](docs/video-edit-agent-user-guide.pdf) · [Markdown](docs/USER_GUIDE.md)**
📗 **[دليل صانع المحتوى (العربية) — Dark PDF](docs/video-edit-agent-user-guide-ar.pdf) · [Markdown](docs/USER_GUIDE.ar.md)**
⚡ **[Quick Start](docs/QUICK_START.md)**

---

## Visual Proof — Before vs. After (`V1.0`)

| 🔴 Before — Raw Camera Take | 🟢 After — Studio-Directed `V1.0` Output |
|---|---|
| ![Before — Raw Camera Take Before Pause Cleanup](docs/assets/d12/shot_01_before.jpg)<br/>**1. Raw Camera Take:** Unedited talking-head clip with dead air, stumbles, and zero caption styling. | ![After — Silence Cut & Dialect Guard ON](docs/assets/d12/shot_01_after.jpg)<br/>**1. Smart Pause Cut + Dialect Guard (`-1.78s`):** Automatic silence cleanup and word-synced Arabic captions keeping exact spoken dialect (`dialect_guard: ON`). |
| ![Before — Flat Talking-Head Frame](docs/assets/d12/shot_02_before.jpg)<br/>**2. Flat Framing:** Standard vertical talking-head shot with no depth separation between speaker and room. | ![After — Behind-Subject Smart Arabic Kashida](docs/assets/d12/shot_02_after.jpg)<br/>**2. Behind-Subject + Smart Kashida:** Local speaker isolation with 3D card tilt and stretched Arabic typography (`الــكــشــيــدة`) gliding behind the speaker on Windows & Mac. |
| ![Before — Open-Palm Gesture Without Visuals](docs/assets/d12/shot_03_before.jpg)<br/>**3. Plain Gesture:** Strong spoken explanation and hand cues left visually empty on screen. | ![After — Palm-Anchored Emblem & 3D Brand Cards](docs/assets/d12/shot_03_after.jpg)<br/>**3. Reference-Led 3D Brand Cards:** Glowing emblem anchored above the right palm decomposing into three 3D-depth brand cards above the left palm. |
| ![Before — Frame Prior to Live Studio Tweak](docs/assets/d12/shot_04_before.jpg)<br/>**4. Before Live Tweak:** Traditional workflows force a full re-render just to resize or recolor one card. | ![After — Instant Plain-Language Gold Card Tweak](docs/assets/d12/shot_04_after.jpg)<br/>**4. Plain-Language Direction:** One chat prompt (*"كبّر البطاقة وخليها دهبي"*) scales and restyles the card (`scale x1.2 · gold`, `#F59E0B`) on the exact beat. |

### Live Interactive Browser Preview (`Remotion Studio`)

![Live Interactive Preview in Remotion Studio](docs/assets/d12/shot_05_remotion_studio.png)

*Scrub frame-by-frame on `localhost` inside **Remotion Studio**, inspect audio/video tracks, request instant plain-language tweaks, and export `edit/final.mp4` only after your explicit approval.*

---

## Simple One-Time Setup (Zero Coding · Zero API Keys)

*Initial one-time setup typically takes **~15–25 minutes** depending on your internet speed (downloading the rendering libraries, local speech model, and dependencies once). After that, starting new video projects is much faster without reinstalling.*

1. Make sure **Claude Code** is installed on your **Windows, Mac, or Linux** computer, open it, and send this short message:

```text
Install this project: https://github.com/eslmamin5-creator/video-edit-agent.git
```

   - The agent inspects your machine first and asks for **one consolidated approval (Single Batch Approval)** covering any missing prerequisites and your preferred install drive/folder (e.g., `D:\Projects\video-edit-agent` or `C:\Projects\video-edit-agent` — an English path without spaces; default caches for `pip`/`npm`/speech model usually stay on `C:\` unless changed manually).
   - **After setup finishes:** if any system tool (`Python`, `FFmpeg`, or `Node.js`) was newly installed, close your terminal or Claude Desktop completely and reopen it to refresh `PATH`, then open a new chat inside the project folder. If those tools were already installed, simply open a new chat inside the project folder directly.

2. **Drop your video in the project folder and tell it:** *"Edit this video for me."*
   - **Optional reference video:** Place a reference video in `refs/` or alongside your video so the agent draws inspiration from its overall vibe and pacing while staying faithful to your brand identity (with optional deeper video analysis via `GEMINI_API_KEY`).
   - **Clear review gates before final export:** If your request is broad, the agent first confirms the scope (clean cut + captions vs. creative edit). In the creative path, it asks **2–4 quick discovery questions**, lets you review the transcript, captions, and **two options for the large words behind the speaker** right in chat, and opens the **live browser preview** (`Remotion Studio`) so you can approve before exporting `edit/final.mp4`.

---

## Why Creators & Brands Choose `V1.0`

### 1. Smart Pause Cleanup & Dialect-True Captions
Cuts silences, stumbles, and failed retakes automatically while keeping your original file untouched. Captions sync to the millisecond, support editing words or **deleting whole sentences by their number** right in chat, and preserve **Egyptian, Gulf, Saudi, Levantine, MSA, and mixed Arabic/English** speech verbatim — never rewriting your dialect into stiff formal Arabic.

### 2. Words Pass Behind Your Back (`Behind-Subject` + Smart Arabic Kashida)
High-end speaker isolation works locally on **both Windows and Mac** (not exclusive to Mac devices) as well as Linux. Anchor Arabic keywords automatically stretch with **Smart Arabic Kashida (`ـ`, e.g., `مـــونتاج`)** at optimal upper-head height behind your shoulders inside your real room, while bottom captions stay crisp and clean.

### 3. A Reference-Led Creative Director (Never Cookie-Cutter Templates)
Optional: place a reference video in `refs/` or alongside your video with your logo and brand palette. Instead of forcing recycled presets, the agent draws inspiration from your reference's overall vibe and pacing while staying faithful to your own brand identity to design custom scenes with **3D-depth animated cards and typography** (with optional deeper video analysis via `GEMINI_API_KEY`) — and if you don't have custom Arabic fonts or a sound-effects library, it supplies licensed Arabic fonts, stages fitting sound cues, and balances voice clarity automatically.

### 4. You Are the Director (Live Browser Preview)
No blind 20-minute renders. Before exporting any final file, the agent opens **Remotion Studio** live in your browser so you can scrub frame-by-frame and tweak any second in plain language (*"At 0:06 raise the word behind me slightly"*). Your final `edit/final.mp4` exports only after your explicit approval.

---

## 4 Golden Filming Rules for Studio-Grade Output

1. **Lock your camera steady:** Mount your phone or camera on a tripod for rock-solid framing and sharp Behind-Subject layers.
2. **Clear front lighting + distance from your real background:** Light your face evenly and step forward from the wall behind you for clean speaker edges and natural depth.
3. **Speak key anchor words clearly:** Motion cards and sound accents lock onto your words to the millisecond.
4. **Hold your hand steady for one second for floating icons:** Leave breathing room in the frame — or hold an open palm steady for ~1 second when gesturing — so icons anchor cleanly right above your hand.

---

## Local Privacy First, Cloud Optional

Every core workflow runs **100% free and locally on your machine** (local speech transcription, speaker isolation, Arabic typography, and Remotion Studio rendering) so raw client or personal footage stays private. Optional cloud keys (`GEMINI_API_KEY` for AI visual generation and extended reference vision; `ELEVENLABS_API_KEY` for additional bilingual terminology precision) can be added in `.env` anytime as bonus enhancements — never required.

---

> *This is Version 1.0 — all-new capabilities are on the way. Follow along for upcoming updates.*

### Follow & Connect

**Eslam Amin · AI Systems Builder**
- **LinkedIn:** [linkedin.com/in/eslam-amin-999621344](https://www.linkedin.com/in/eslam-amin-999621344/)
- **GitHub:** [github.com/eslmamin5-creator/video-edit-agent](https://github.com/eslmamin5-creator/video-edit-agent)

---

<details>
<summary><strong>For Developers: Manual CLI Installation & Command Reference</strong></summary>

### Manual Source Installation

```bash
git clone https://github.com/eslmamin5-creator/video-edit-agent.git
cd video-edit-agent
python -m pip install -e .
videoedit setup --profile full-local
videoedit doctor
```

*(On Windows PowerShell without WSL, use `py -3.11 -m pip install -e .` on line 3.)*

### Concise CLI Reference

| Command | Purpose |
|---|---|
| `videoedit open [folder]` / `videoedit status` | Inspect a project folder read-only and view current project/review state |
| `videoedit check` / `videoedit doctor` | Check local readiness and capability matrix (`FFmpeg`, `Faster-Whisper`, `Node`, `Remotion`) |
| `videoedit edit <video> [--scope surgical\|content\|creative]` | Edit filmed footage: clean cuts, synced captions, or full creative studio direction |
| `videoedit studio preview <video> --open` | Open the live interactive browser preview (`Remotion Studio` on `localhost`) |
| `videoedit review summary\|moments <video>` | View caption and creative scene review status in chat |
| `videoedit caption` / `videoedit moment` / `videoedit full-review` | Human review gates for captions, scenes, and validated `edit/final.mp4` export |
| `videoedit brand init\|validate <name>` | Create or validate a reusable Brand Profile under `brands/<name>/` |
| `videoedit undo <video>` | Step back to the previous edit state while keeping the original source untouched |

</details>

---

Licensed under the MIT License — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
