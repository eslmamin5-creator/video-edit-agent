# Quick Start (V1.0)

Full guides: **[User Guide (Markdown)](USER_GUIDE.md) · [English PDF](video-edit-agent-user-guide.pdf) · [دليل المستخدم (Markdown)](USER_GUIDE.ar.md) · [الدليل العربي (PDF)](video-edit-agent-user-guide-ar.pdf)**

Give `videoedit` a raw video, a script, or a folder of scenes. Your original footage is never modified, spoken Arabic dialect is never translated or formalized, and **nothing renders as a final MP4 without your review and approval** (unless you explicitly ask for a direct surgical cut).

> **No custom fonts or SFX needed:** Drop just your raw video into a folder. If you don't supply custom fonts or sound effects, the agent automatically provides Arabic typography (with smart Behind-Subject Kashida) and balanced sound effects verified for voice clarity.

## 1. Choose the Exact Scope You Need (`Editor`)

```bash
# Surgical cleanup (default): cut silences & failed retakes fast, or instant trim without ASR
videoedit edit my_video.mp4 --do cut-pauses,retakes
videoedit edit my_video.mp4 --cut-first 5

# Content cleanup + RTL Arabic / English captions
videoedit edit my_video.mp4 --scope content --do cut-pauses,retakes,captions

# Creative Director + Direct Remotion Studio workspace (references + brand + Behind-Subject)
videoedit edit my_video.mp4 --scope creative --brand my_brand --refs ./refs --request "اعمل مونتاج إبداعي بنفس روح الريفرنس"

# Treatment-board review pipeline (minimal | balanced | dynamic)
videoedit edit my_video.mp4 --scope legacy --profile balanced --brand my_brand
```

## 2. Review-First Workflow (`review` → `revise` → `approve` → MP4)

In the Review-First pipeline, the first pass prepares the edit plan and previews **without baking a final export**:

```bash
# Inspect treatment cards, transcript sentences, and B-roll / edit-plan slots in chat
videoedit review my_video.mp4
videoedit review-chat my_video_edit --open
videoedit review-plan my_video_edit --open

# Approve visual styling and exact on-screen hook copy independently
videoedit review-approve-visual my_video_edit hook_title
videoedit review-copy my_video_edit "النص المعتمد على الشاشة" --treatment hook_title

# Request changes in plain Arabic or English, then lock and export
videoedit revise my_video.mp4 "خفف الزوم وطلّع الهيدر فوق شوية"
videoedit approve my_video.mp4
videoedit review-approve my_video_edit
videoedit edit my_video.mp4 --scope legacy --yes
```

Use `videoedit undo my_video.mp4` anytime to step back to the previous version.

## 3. Live Browser Preview with `Remotion Studio` (`--scope creative`)

For creative edits (`--scope creative`), preview the composition interactively in your browser before running a full render:

```bash
videoedit studio status my_video.mp4
videoedit studio preview my_video.mp4 --open   # opens http://localhost:<port>
videoedit review summary my_video.mp4
```

Scrub frame-by-frame, request adjustments by timestamp, approve moments (`videoedit moment approve`), and once `BLOCKERS: 0` is reached, run the full-review gate (`videoedit full-review allow` → `render` → `present` → `approve --user-quote "..."`) to export `edit/final.mp4`.

## 4. Script (`Creator`) & Multi-Scene (`Assembler`) Quick Commands

```bash
# Script -> storyboard -> asset plan -> MasterTimeline -> MP4
videoedit create my_script.txt --style mixed --preset reel --brand my_brand

# Folder of pre-shot scenes -> fast rough cut -> polished film with transitions & loudnorm
videoedit assemble my_scenes_dir --rough --preserve-order
videoedit assemble my_scenes_dir --finish --preset landscape
```

## 5. Filming Tips for Best V1.0 Output

- **Use a tripod / fixed camera** and **step away from the back wall with clean facial lighting** for sharp Behind-Subject speaker isolation.
- **Leave negative space in the frame or hold an open hand steady for ~1 second** when gesturing so icons and callouts anchor cleanly (V1.0 does not perform Clean Plate room removal, continuous live hand tracking, or heavy 3D physics rendering).
