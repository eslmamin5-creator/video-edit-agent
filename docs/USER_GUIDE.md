# Video Edit Agent (V1.0) — The Creator's Guide

*Your AI Senior Video Editor & Creative Director inside Claude Code — running locally on your machine, preserving every spoken dialect verbatim, and keeping final creative direction in your hands.*

You just filmed a strong talking-head video or ad for your business… and then the editing bottleneck hits. Hours disappear into cutting awkward pauses on a timeline, fixing broken Arabic or bilingual captions that turn natural speech into stiff formal text, and fighting cookie-cutter templates that make your brand look like everyone else's feed.

**Video Edit Agent (`V1.0`)** was built to remove that friction completely: talk to it in plain English or Arabic just like a real senior editor sitting beside you, and receive a studio-polished video for your **Talking-Head & Ads** content — free, local on your own computer, and 100% private.

---

## Station 1: Shoot · Send · Receive (Simple One-Time Setup)

- **The Problem:** Most AI video tools either lock you into recurring cloud subscriptions where you upload raw takes to third-party servers, or demand developer skills, terminal debugging, and paid API keys before you cut a single second.
- **The Solution in One Sentence:** Send one short message inside **Claude Code**, and the agent inspects your machine, asks for one consolidated approval (including your preferred drive `C:` or `D:`), and prepares your private editing studio locally — zero coding experience and zero API keys required.
- **The Result:** After a realistic one-time setup (**~15–25 minutes** depending on your internet speed to download the rendering runtime, local speech model, and dependencies), every new video project starts much faster without reinstalling, while your original footage stays completely untouched on **Windows, Mac, and Linux**.

### Short Setup Prompt (Inside Claude Code — One-Time Setup)

```text
Install this project: https://github.com/eslmamin5-creator/video-edit-agent.git
```

- **How safe setup works:** Make sure **Claude Code** is installed. The agent checks your machine first and asks **one consolidated question (Single Batch Approval)** covering all missing prerequisites and your preferred install path/drive (`C:` or `D:`, English path without spaces — note that default `pip`/`npm`/speech-model caches usually remain on `C:` unless changed manually).
- **After installation finishes:** If any system tool (`Python`, `FFmpeg`, or `Node.js`) was newly installed, close your terminal or Claude Desktop completely and reopen it to refresh `PATH`, then start a new chat inside the project folder. If those tools were already installed, simply start a new chat inside the project folder directly.

> **100% Local Privacy & Zero Required API Keys:** Every core editing and creative feature runs locally on your machine for free without any API key. If you ever choose to add optional cloud keys (`GEMINI_API_KEY` or `ELEVENLABS_API_KEY`) later, the agent picks them up seamlessly as bonus enhancements — never as a gate.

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
- **The Solution in One Sentence:** Optional: place a reference video in `refs/` or alongside your footage with your brand assets so the agent draws inspiration from its overall vibe and pacing while staying faithful to your own brand identity (with optional deeper video analysis via `GEMINI_API_KEY`) to craft custom scenes featuring **animated cards and typography with 3D spatial depth** — automatically supplying Arabic fonts, sound effects, and balanced voice clarity even if you only bring raw footage.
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

1. **Set up your studio once (~15–25 minutes depending on internet speed):** Open **Claude Code** and send `Install this project: https://github.com/eslmamin5-creator/video-edit-agent.git` once, approve the single batch setup prompt (including your `C:` or `D:` install folder), and reopen a new chat inside the project folder (restarting the terminal / Claude Desktop first if Python, FFmpeg, or Node.js was newly installed). Every new project after that starts much faster without reinstalling.
2. **Drop your video in the project folder and say:** *"Edit this video for me."* Optional: place a reference video in `refs/` or alongside your video so the agent draws inspiration from its overall vibe and pacing while staying faithful to your brand identity (with optional deeper video analysis via `GEMINI_API_KEY`), and add your logo/colors in `brand/`.
3. **Walk through clear review gates and export:** If your request is broad, the agent confirms the scope first. In the creative path, you answer **2–4 quick discovery questions**, review the transcript, captions, and **two options for the large words behind the speaker** right in chat, then scrub the **live browser preview** (`Remotion Studio`) and approve before exporting `edit/final.mp4`.

> *This is Version 1.0 — all-new capabilities are on the way. Follow along for upcoming updates.*

### Follow & Connect

**Eslam Amin · AI Systems Builder**
- **LinkedIn:** [linkedin.com/in/eslam-amin-999621344](https://www.linkedin.com/in/eslam-amin-999621344/)
- **GitHub:** [github.com/eslmamin5-creator/video-edit-agent](https://github.com/eslmamin5-creator/video-edit-agent)
- **Quick Links:** [English Storefront](../README.md) · [الواجهة العربية](../README.ar.md) · [Quick Start](QUICK_START.md) · [دليل المستخدم بالعربية](USER_GUIDE.ar.md)
- **For Developers:** For manual CLI installation and the full command reference, see [docs/QUICK_START.md on GitHub](https://github.com/eslmamin5-creator/video-edit-agent/blob/main/docs/QUICK_START.md)
