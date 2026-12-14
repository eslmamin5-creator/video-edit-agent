# Video Edit Agent (V1.0) — The Creator's Guide

*Your AI Senior Video Editor & Creative Director inside Claude Code — running locally on your machine, preserving every spoken dialect verbatim, and keeping final creative direction in your hands.*

You just filmed a strong talking-head video or ad for your business… and then the editing bottleneck hits. Hours disappear into cutting awkward pauses on a timeline, fixing broken Arabic or bilingual captions that turn natural speech into stiff formal text, and fighting cookie-cutter templates that make your brand look like everyone else's feed.

**Video Edit Agent (`V1.0`)** was built to remove that friction completely: talk to it in plain English or Arabic just like a real senior editor sitting beside you, and receive a studio-polished video for your **Talking-Head & Ads** content — free, local on your own computer, and 100% private.

---

## Station 1: Shoot · Send · Receive (Start in 60 Seconds)

- **The Problem:** Most AI video tools either lock you into recurring cloud subscriptions where you upload raw takes to third-party servers, or demand developer skills, terminal debugging, and paid API keys before you cut a single second.
- **The Solution in One Sentence:** Paste one ready-to-copy message into **Claude Code**, and the agent automatically sets up its private editing studio on your computer — zero coding experience and zero API keys required.
- **The Result:** Within minutes, your studio runs locally on **Windows, Mac, and Linux**; you drop your raw recording into a folder, describe what you want in everyday words, and edit privately while your original footage stays completely untouched.

### One-Step Setup Prompt (Copy & Send Inside Claude Code Once)

```text
Install and set up Video Edit Agent on my machine from:
https://github.com/eslmamin5-creator/video-edit-agent.git

Use the recommended setup from the repository. Check my system and ask me
before installing any missing system-level tool (Python, Node.js, or FFmpeg),
and confirm as soon as the studio is ready to use.
```

> **100% Local Privacy & Zero Required API Keys:** Every core editing and creative feature runs locally on your machine for free without any API key. If you ever choose to add optional cloud keys (`GEMINI_API_KEY` or `ELEVENLABS_API_KEY`) later, the agent picks them up seamlessly as bonus enhancements — never as a gate.

| 🔴 Before — Traditional Editing Friction | 🟢 After — Shoot · Send · Receive in V1.0 |
|---|---|
| ![Before — Raw Camera Take](assets/d12/shot_01_before.jpg) Juggling timeline software, separate captioning apps, font packs, and cloud subscriptions before publishing a single short video. | ![After — Studio-Directed V1.0 Output](assets/d12/shot_02_after.jpg) Drop your raw video into a folder on Windows, Mac, or Linux and type: **"Clean up this take and build a dynamic branded edit."** |

---

## Station 2: Smart Pause Cleanup & Dialect-True Captions

- **The Problem:** Half of your editing night goes to hunting down silences, stumbles, and retakes — and the other half goes to fixing auto-caption tools that break Arabic shaping, scramble mixed Arabic/English terms, or rewrite authentic spoken dialect into unnatural formal phrasing.
- **The Solution in One Sentence:** The agent removes dead air and failed retakes automatically, generates word-synchronized captions you can edit or delete by sentence number right in chat, and enforces a strict guard that preserves spoken dialect verbatim.
- **The Result:** Immediate, punchy pacing from second one, paired with crisp captions that keep **Egyptian, Gulf, Saudi, Levantine, MSA, and mixed Arabic/English** speech 100% faithful to your real voice — and talking to the agent in English or Arabic never translates or alters your video's spoken words.

### Visual Proof Card 1: Raw Transcript vs. Synchronized Captions & Deleting Sentences by Number

| 🔴 Before — Raw Take & Generic Auto-Captions | 🟢 After — Word-Synced Captions & Sentence-Number Edits |
|---|---|
| ![Before — Raw Camera Take With Uncut Silence](assets/d12/shot_01_before.jpg) Momentum-killing hook pauses, repeated false starts, broken bilingual lines, and dialect words silently converted into stiff formal text. | ![After — Silence Cut -1.78s & Verbatim Dialect Guard](assets/d12/shot_01_after.jpg) Tight pacing (`Silence Cut: -1.78s \| dialect_guard: ON`) with word-synced captions where you can edit words or delete sentences by number while keeping your dialect 100% authentic. |

---

## Station 3: Words Pass Behind Your Back (Behind-Subject + Smart Arabic Kashida)

- **The Problem:** Placing bold headline typography behind the speaker instantly gives a talking-head video high-end studio polish — yet doing it by hand requires tedious rotoscoping, or stays trapped inside Mac-only apps that break Arabic letterforms.
- **The Solution in One Sentence:** Running locally on **both Windows and Mac** (not exclusive to Mac devices, and Linux-ready too), the agent isolates you cleanly inside your real environment and extends Arabic keywords behind you using **Smart Arabic Kashida (`ـ`)** at optimal upper-head height.
- **The Result:** Your anchor concepts (such as `مـــونتاج` or bold brand keywords) glide visibly behind your head and shoulders with crisp edges and balanced Arabic typographic proportion, while keeping bottom captions clean and effortless to read.

### Visual Proof Card 2: Raw Camera Frame vs. Behind-Subject Typography

| 🔴 Before — Flat Raw Talking-Head Frame | 🟢 After — Behind-Subject Depth + Smart Arabic Kashida |
|---|---|
| ![Before — Flat Raw Talking-Head Frame](assets/d12/shot_02_before.jpg) Flat vertical camera frame with zero depth separation, where standard text overlays crowd facial expressions like a basic sticker. | ![After — 3D Speaker Isolation & Stretched Arabic Kashida](assets/d12/shot_02_after.jpg) Speaker crisp in the foreground inside a 3D-tilted frame while stretched Arabic typography (`الــكــشــيــدة`) glides cleanly behind their shoulders on Windows & Mac. |

---

## Station 4: A Reference-Led Creative Director (Not Cookie-Cutter Templates)

- **The Problem:** Pre-packaged templates give themselves away in the first two seconds — identical animations, recycled layouts, and zero awareness of your message or brand personality.
- **The Solution in One Sentence:** Drop a reference video whose energy you love alongside your brand assets, and the agent studies its rhythm and framing to craft custom scenes featuring **animated cards and typography with 3D spatial depth** — automatically supplying Arabic fonts, sound effects, and balanced voice clarity even if you only bring raw footage.
- **The Result:** Bespoke visual direction shaped around your brand colors, logo, and story — complete with 3D-depth motion cards, licensed Arabic typography, and purposeful sound accents mixed so your voice always leads clearly.

> **Don't have custom fonts or a sound-effects pack?** Just drop in your raw video. The agent automatically selects open-licensed Arabic fonts, stages fitting sound effects, and verifies voice clarity — or immediately adopts your own brand fonts, logos, colors, and SFX whenever you include them in the folder.

### Visual Proof Card 3: Before & After Applying Reference Direction & Brand Identity

| 🔴 Before — Unstyled Clip or Cookie-Cutter Template | 🟢 After — Reference-Driven Brand Scenes with 3D Depth |
|---|---|
| ![Before — Open-Palm Gesture Without Visual Layer](assets/d12/shot_03_before.jpg) Great spoken insight and hand cues left visually flat on screen, or dressed in a generic preset that clashes with your brand identity. | ![After — Palm-Anchored Emblem & 3D Brand Cards](assets/d12/shot_03_after.jpg) Glowing brand emblem anchored above the right palm decomposing into three 3D-depth brand cards (`01 Reference Analysis`, `02 Production Brief`, `03 Remotion Render`) above the left palm. |

---

## Station 5: You Are the Director (Live Browser Preview + 4 Golden Filming Rules)

- **The Problem:** Nothing kills creative flow faster than waiting through a full video export just to spot one caption or card you want shifted slightly higher — then re-rendering the entire project from scratch.
- **The Solution in One Sentence:** Before exporting any final file, the agent opens a live interactive preview right inside your browser (`Remotion Studio`) so you can scrub frame-by-frame, adjust any second using an everyday sentence, and approve the final MP4 only when you love every beat.
- **The Result:** True director-level control without touching timelines or code; simply say *"At 0:06 raise the word behind me slightly and soften the sound cue"*, watch that exact moment update, and export `final.mp4` only after your explicit sign-off.

### 4 Golden Filming Rules for Studio-Grade Results

1. **Lock your camera steady:** Mount your phone or camera on a tripod so framing stays rock-solid and Behind-Subject layers lock seamlessly behind you.
2. **Clear front lighting + distance from your real background:** Put clean, even light on your face and step comfortably forward from the wall behind you for razor-sharp speaker edges and natural room depth.
3. **Speak key anchor words clearly:** Visual entrances and subtle sound accents lock onto spoken words to the millisecond — clear enunciation with natural micro-pauses makes every visual beat land effortlessly.
4. **Hold your hand steady for one second for palm-anchored icons:** Leave calm breathing space in the frame, and whenever you gesture to reveal an icon or callout above your hand, hold your open palm steady for one full second so the visual anchors right on cue.

### Visual Proof Card 4: Interactive Live Preview & Instant Tweaks

| 🔴 Before — Blind Render Guesswork | 🟢 After — Live Browser Preview & Plain-Language Direction |
|---|---|
| ![Before — Frame Prior to Instant Studio Tweak](assets/d12/shot_04_before.jpg) Re-exporting the entire video repeatedly just to nudge a card size, color accent, or single word at one timestamp. | ![After — Plain-Language Prompt Scaling Card to Gold x1.2](assets/d12/shot_04_after.jpg) One plain-language direction (*"كبّر البطاقة وخليها دهبي"*) updates the card live (`scale x1.2 · gold`, `#F59E0B`) on cue before final export. |

![Live Interactive Preview in Remotion Studio](assets/d12/shot_05_remotion_studio.png)

---

## Start Today in 3 Steps

1. **Set up your studio in 60 seconds:** Open **Claude Code** and send the one-step setup message from Station 1 once.
2. **Drop your footage & ask in your own words:** Put your raw video inside a folder (optionally add a reference clip in `refs/` or your logo and colors in `brand/`), then tell Claude what you want:
   - *"Clean up the video in this folder: remove pauses and failed retakes, and add synchronized Arabic captions keeping my exact spoken dialect."*
   - *"Create a branded edit for this video matching my reference clip's rhythm, place key headline words behind me with 3D-depth motion cards, and open the live browser preview before exporting."*
3. **Preview, tweak, and publish:** Scrub the live browser preview, fine-tune any second with a plain sentence, and approve to receive your finished `edit/final.mp4`.

> *This is Version 1.0 — all-new capabilities are on the way. Follow along for upcoming updates.*

### Follow & Connect

**Eslam Amin · AI Systems Builder**
- **LinkedIn:** [linkedin.com/in/eslam-amin-999621344](https://www.linkedin.com/in/eslam-amin-999621344/)
- **GitHub:** [github.com/eslmamin5-creator/video-edit-agent](https://github.com/eslmamin5-creator/video-edit-agent)
- **Quick Links:** [English Storefront](../README.md) · [الواجهة العربية](../README.ar.md) · [Quick Start](QUICK_START.md) · [دليل المستخدم بالعربية](USER_GUIDE.ar.md)

---

## Concise Technical Appendix (For Developers & Power Users)

### 1. Manual CLI Installation from Source (Alternative to Claude Code Setup)

```bash
git clone https://github.com/eslmamin5-creator/video-edit-agent.git
cd video-edit-agent
python -m pip install -e .
videoedit setup --profile full-local
videoedit doctor
```

On Windows PowerShell (no WSL needed): replace line 3 with `py -3.11 -m pip install -e .`.

### 2. Optional Cloud Enhancement Keys

Optional environment variables (`GEMINI_API_KEY` and `ELEVENLABS_API_KEY`) are read locally from `.env` or your shell environment only, are never logged or printed by any command, and are never required for the local pipeline.

### 3. Concise `videoedit` CLI Reference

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
