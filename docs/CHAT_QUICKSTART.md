# Chat quick start / دليل سريع بالكلام

You talk; the agent runs everything. Drop your video in the project folder, then say what you want. Your original video is never changed.

## First-time setup (inside Claude Code) / التثبيت لأول مرة

- Send: `سطبلي المشروع ده: https://github.com/eslmamin5-creator/video-edit-agent.git` (or *"Install this project: https://github.com/eslmamin5-creator/video-edit-agent.git"*).
- The agent inspects your machine first and asks **one consolidated approval (Single Batch Approval)** covering missing prerequisites and your preferred install drive (`C:` or `D:`, English path without spaces — default `pip`/`npm`/speech-model caches usually stay on `C:` unless changed manually).
- Initial one-time setup typically takes **~15–25 minutes** depending on internet speed (one-time download for rendering libraries, local speech model, and dependencies). Starting new video projects afterward is much faster without reinstalling.
- **After setup:** If any system tool (`Python`, `FFmpeg`, or `Node.js`) was newly installed, close and reopen your terminal or Claude Desktop completely to refresh `PATH`, then open a new chat inside the project folder. If those tools were already installed, just open a new chat inside the project folder directly.

## Start / البداية

- Drop your video in the project folder and say: `"اعملي مونتاج للفيديو ده"` / *"Edit this video for me"*
- Optional reference video: اختيارياً: ضع فيديو مرجعي في `refs/` أو بجانب الفيديو ليستلهم الوكيل منه الطابع العام والإيقاع مع الالتزام بهويتك (مع خيار تحليل أدق للفيديو عبر `GEMINI_API_KEY`).
- "Use this folder" — "استخدم الفولدر ده"
- "What's the status?" — "وصلنا لفين؟"

## Things you can say

| Say | What happens |
|---|---|
| اعملي مونتاج للفيديو ده | Starts the workflow; asks a quick scope question if ambiguous (clean cut + captions vs. creative edit). |
| قص السكتات بس | Only silences are removed. Fast, nothing extra. |
| قص أول 5 ثواني | A trim. No listening, no setup. |
| نظف الفيديو الخام | Pauses + retakes removed; repeated emphasis is kept. |
| ضيف كابشن | Captions are added. The spoken words are never rewritten. |
| غير الكابشن عند 00:23 | One caption's displayed text is changed (the transcript stays as spoken). |
| اعمل مونتاج زي الريفرنس | A designed edit inspired by your reference's overall vibe and pacing while staying faithful to your brand identity. |
| عدل المشهد التاني | Only that scene is revised and shown again. |
| اعمل النسخة الكاملة | The full review render — only after every scene is approved, and only when you say so. |
| ارجع | Undo the last edit. |

## Good to know

- The first time, a local speech model may need a one-time download. You are asked first; nothing downloads silently.
- A designed edit needs Node.js and a browser; Remotion is installed **once** in a shared runtime (per toolchain version, with your approval) and linked into each new project — linking the shared runtime to a new project does **not** re-download it from the internet.
- In the creative path, clear review gates protect your time: **2–4 quick discovery questions**, chat review of the transcript, captions, and **two options for Behind-Subject words**, and a **live browser preview** (`Remotion Studio`) before final export.
- Nothing is final until you approve the whole video. The final file is `edit/final.mp4`; earlier full reviews are kept.
- If something fails you are told what failed, that your original is safe, and the one next step.
