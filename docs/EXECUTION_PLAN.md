# خطة التنفيذ المقفولة لتوحيد وتطوير الوكيل — `EXECUTION_PLAN` (PRD V1)

- **الإصدار:** PRD V1.0 (خطة تنفيذية مقفولة — Locked Execution Plan)
- **التاريخ:** 7 ديسمبر 2026
- **الحالة:** `LOCKED FOR EXECUTION` (لم يُنفَّذ أي تعديل على الكود ضمن هذه الوثيقة)
- **المراجع الحاكمة:**
  - الرؤية وسجل القرارات المعتمد (`D01`–`D13`): [`docs/VISION.md`](VISION.md) *(صُحِّحت تسميته من `docs/VISION.md.md` في `H1`)*
  - التقرير التشخيصي الفعلي للمستودع والقدرات: `docs/AUDIT_CONSOLIDATION.md`
  - القاعدة غير القابلة للتفاوض: `agent/core_instructions.md` (حفظ اللهجة العربية المنطوقة كما هي دون ترجمة أو تفصيح؛ `TRANSCRIBE, DON'T TRANSLATE / REWRITE / FORMALIZE / DIALECT-CONVERT`)
- **الـ Canonical Baseline المرجعي:**
  - Worktree: `.claude/worktrees/cd-skill-on-simplified`
  - Branch: `claude/adaptive-visual-creative-director-on-simplified-baseline`
  - Commit: `b13690e` (parent `1020ddf`, متقدم 39 Commit عن `main @ e9ae0f1`)
  - خط أساس الجودة المقاس: `ruff check src tests` = `0 errors`، `pytest` = `1,600 passed, 9 skipped, 0 failed` (من داخل `cd-skill-on-simplified`)

---

## 1. هدف المنتج (PRD V1 North Star)

تحويل `video-edit-agent` (`videoedit`) من أداة ذات فجوة بين التصور الإبداعي والتنفيذ إلى **مونتير فيديو ومدير إبداعي محترف (`Senior Video Editor / Creative Director`)** يعمل بأوامر عربية طبيعية وبسيطة لغير المتخصصين — مثل:

> «اعمل مونتاج احترافي بنفس روح الريفرنس وبهوية البراند»

بحيث يتولى النموذج الفهم والحكم الإبداعي (`Let the model think`)، بينما يضمن المستودع الحالة، والعقود، وحفظ المخرجات، والموافقة البشرية الموثقة، والتنفيذ القابل للتكرار (`Let the repo execute`) — مع الحفاظ التام على المسار المحلي بدون مفاتيح API كمسار أساسي (`Cloud-enhanced, not cloud-dependent`).

### مسار التنفيذ المستهدف بعد إقفال V1

```text
User Arabic Request + Raw Video + References + Brand
  → Scope Router (Surgical / Clean+Captions / Creative)
  → Local faster-whisper ASR (مع Dialect Guard)
  → [A1] Durable Reference Understanding → edit/creative/reference_analysis.json (+ .md)
       (Optional Gemini Vision → Automatic Local Fallback: Claude + Extracted Frames)
  → Adaptive Creative Director (WHAT / WHY — المالك الوحيد) → edit/creative/brief.md
  → [A2] Production Brief Compiler → edit/creative/production_brief.md (Per-Beat Spec)
  → [A3] Asset Router & Manifest → edit/creative/asset_manifest.json
       (User → Brand → Source Frames → Local Mattes → Remotion/Vector → Gated Gemini → Optional Manual)
  → [A4] Complete License-Reviewed Remotion Execution Contract (HOW — Guaranteed Load)
  → TSX / Motion / Compositing / Sound Staging [A5]
  → Technical Lint + Matte Edge QA + Audio Voice-Clarity Check
  → Remotion Studio + Human-Provenance Approval Gate (D09)
  → Final Render
```

---

## 2. مصفوفة التتبع للقرارات المعتمدة (`D01`–`D13`)

| القرار | الملخص المعتمد | أين يُنفَّذ ويُتحقق منه في هذه الخطة |
|---|---|---|
| **D01** | AI Senior Video Editor / Creative Director، وليس Effect/Template Engine | المبدأ الحاكم لكل `M1`–`M4` + قسم Out of Scope |
| **D02** | المرجع والمعنى والبراند والجمهور والإيقاع يحددون اللغة البصرية؛ لا Default Style | `H2`, `H3`, `A1`, `A2`, `A4` |
| **D03** | مالك واحد لكل مرحلة: Creative Director=`WHAT/WHY`، Remotion=`HOW`، Repo=`Runtime/State/Approval` | `H2`, `H3`, `A4` |
| **D04** | Production Brief Compiler مرحلة إلزامية (ليست قالباً بصرياً جامداً) | `A2` |
| **D05** | Reference Analysis Artifact محفوظة مع Fallback من Gemini إلى Claude + Frames | `A1` |
| **D06** | Gemini Enhancement اختياري؛ غياب المفتاح لا يوقف المسار؛ Higgsfield Manual/Optional في V1 | `A1`, `A3` |
| **D07** | Asset Router عملي مع Manifest وحالات تنفيذ وبدائل صريحة | `A3` |
| **D08** | Remotion execution knowledge كاملة/مهيأة/مفروضة التحقق بعد مراجعة التراخيص | `A4` |
| **D09** | الحفاظ على Human Approval Provenance؛ `Model QA ≠ User Approval` | `H3`, `A3`, `A5`, بوابة `D12` |
| **D10** | One Consolidation Pass + Worktree Cleanup آمن، بدون إعادة تشغيل Video 5 أو حذف legacy عشوائياً | `Phase 0`, `M1`, Out of Scope |
| **D11** | لا Dependencies جديدة بلا Capability Gap مثبت؛ Motion Design Skill للمراجعة فقط؛ Openverse اختياري بعد التحقق | `A4`, `A5`, Out of Scope |
| **D12** | التحقق الإبداعي البشري على فيديو جديد كلياً بعد الـ Consolidation | `M4` (المهمة `M4-T2`) |
| **D13** | Creative Execution Excellence (Motion, Compositing, Assets, Reference Fidelity, Sound) داخل Stack الحالي أولاً | `A1`, `A2`, `A3`, `A4`, `A5` |

---

## 3. القواعد التشغيلية الصارمة للتنفيذ (Execution Governance)

1. **التسلسل الإلزامي (Strict Sequential Gates):** لا تبدأ أي مرحلة قبل اجتياز بوابة الخروج (`Exit Gate`) للمرحلة السابقة بالكامل.
2. **فصل التنظيف عن المعمار (`git bisect` safety):** جميع تعديلات التنظيف وتوحيد التعليمات محصورة في `Milestone 1 (H1–H4)`؛ لا يُدخل أي كود ميزة معمارية داخل `H1–H4`.
3. **حفظ المسارات والأمان:**
   - جميع استدعاءات `ffmpeg` / `ffprobe` تمر حصراً عبر `core.media.run()` كمصفوفة معاملات (ممنوع shell strings).
   - أي مزود اختياري (`Gemini`, `mediapipe`, `remotion`) يرفع استثناء `*Unavailable` الخاص به ويتدهور بسلاسة دون كسر المسار الأساسي.
   - عدم طباعة `GEMINI_API_KEY` أو `ELEVENLABS_API_KEY` في أي مخرج CLI أو سجل أو JSON.
   - حماية اللهجة العربية: أي تعديل يلامس نصوص الكابشن أو التفريغ أو الـ Brief يُختبر بـ `tests/test_dialect_guard.py`.
4. **قاعدة استخدام `Single Agent` مقابل `Swarm Mode`:**
   - **Single Agent (افتراضي إلزامي):** لجميع عمليات Git/Worktree، وملفات التعليمات المشتركة (`core_instructions.md`, `workspace.py`, `tools.py`), وأي Commit تتشابك فيه الملفات مع الاختبارات المقترنة.
   - **Swarm Mode (مسموح حصراً بشروط ملكية ملفات غير متداخلة):** فقط للمهام المعلّمة أدناه بـ `Swarm-Eligible` حيث يمكن فصل التحليل/البحث/الاختبارات المستقلة عن التنفيذ بدون تعارض كتابة على نفس الملفات، مع دمج نهائي ومراجعة عبر المنسّق (`Coordinator`).

---

## 4. المرحلة 0 — حماية الـ Baseline والأرشفة وتنظيف الـ Worktrees (`Phase 0`)

**الهدف:** تجميد خط الأساس `b13690e` وحفظ كل سطر كود أو وثيقة غير متتبعة في أرشيف قابل للاسترجاع، ثم تنظيف الـ 12 worktree الزائدة (والمجلدين اليتيمين ونسخ `.agents/` المكررة) لاسترداد ~`4.86 GB`، وإنشاء worktree تطوير نظيف `consolidation/v1` (عمليات مساحة عمل فقط — **0 Commits**).

### المهمة `P0-T1`: أرشفة الملفات الفريدة غير المتتبعة والتعديلات غير المحفوظة والفروع التاريخية

- **وضع التنفيذ:** `Single Agent` *(عمليات Git وأرشفة حساسة متسلسلة؛ أي خطأ ترتيب قد يسبب فقدان بيانات غير متتبعة).*
- **المسارات والملفات المستهدفة:**
  - **مصدر الأرشفة الحرجة (`phase-c-creative-director`):**
    - التعديلات غير المحفوظة:
      - `.claude/worktrees/phase-c-creative-director/src/video_edit_agent/captions/engine.py`
      - `.claude/worktrees/phase-c-creative-director/src/video_edit_agent/core/pipeline.py`
      - `.claude/worktrees/phase-c-creative-director/src/video_edit_agent/render/treatment_preview.py`
    - الملفات الجديدة غير المتتبعة (~`21.5 KB`):
      - `.claude/worktrees/phase-c-creative-director/src/video_edit_agent/captions/overrides.py`
      - `.claude/worktrees/phase-c-creative-director/src/video_edit_agent/review/caption_review.py`
      - `.claude/worktrees/phase-c-creative-director/src/video_edit_agent/review/scene_frames.py`
  - **أرشفة دراسة الحالة غير المتتبعة:**
    - `.claude/worktrees/cd-skill-on-simplified/case-study-linkedin.ar.md` (`19.3 KB`)
  - **أرشفة اختيارية للقطات التجارب السابقة:**
    - `.claude/worktrees/architecture-rebuild-audit-0c9e66/scratch/`
  - **أرشفة الفروع التاريخية غير المدمجة في `b13690e`:**
    - `backup/pre-public-v0.2.3-local` (`fd00204`)
    - `release/0.2.3-baseline-recovery` (`ffc02ac`)
  - **وجهة الأرشيف (خارج المستودع):**
    - `D:\Projects\_archives\video-edit-agent-2026-12-07\phase-c-wip.patch`
    - `D:\Projects\_archives\video-edit-agent-2026-12-07\phase-c-untracked\{overrides.py,caption_review.py,scene_frames.py}`
    - `D:\Projects\_archives\video-edit-agent-2026-12-07\case-study-linkedin.ar.md`
    - `D:\Projects\_archives\video-edit-agent-2026-12-07\pre-public-v023-backup.bundle`
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. حفظ الـ patch غير فارغ (`phase-c-wip.patch` يحتوي تعديلات الملفات الثلاثة) والتحقق من تطابق SHA-256 للملفات الثلاثة غير المتتبعة وملف `case-study-linkedin.ar.md` بين المصدر والأرشيف.
  2. نجاح إنشاء والتحقق من حزمة Git:
     ```powershell
     git bundle create "D:\Projects\_archives\video-edit-agent-2026-12-07\pre-public-v023-backup.bundle" backup/pre-public-v0.2.3-local release/0.2.3-baseline-recovery
     git bundle verify "D:\Projects\_archives\video-edit-agent-2026-12-07\pre-public-v023-backup.bundle"
     ```
  3. وجود سجل `MANIFEST.sha256` داخل مجلد الأرشيف يثبت اكتمال النسخ قبل أي عملية حذف.

### المهمة `P0-T2`: تثبيت Tag الـ Baseline، تنظيف الـ 12 Worktree الزائدة، وإنشاء `consolidation/v1`

- **وضع التنفيذ:** `Single Agent` *(عمليات Git worktree/branch متسلسلة على نفس `.git/worktrees` metadata).*
- **المسارات والملفات المستهدفة:**
  - **تثبيت Tag:** `baseline/pre-consolidation-b13690e` على Commit `b13690e`.
  - **تنظيف `cd-skill-on-simplified` (ليبقى Baseline نظيفاً 100%):**
    - إزالة `.claude/worktrees/cd-skill-on-simplified/.agents/` (المطابقة 8/8 بالـ SHA-256 لـ `.claude/skills/adaptive-visual-creative-director/`).
    - نقل/إزالة `.claude/worktrees/cd-skill-on-simplified/case-study-linkedin.ar.md` بعد تأكيد `P0-T1`.
  - **إزالة المجلدين اليتيمين الفارغين:**
    - `.claude/worktrees/scratchpad_dummy`
    - `.claude/worktrees/transplant-creative-director-skill-edc744`
  - **إزالة الـ 12 Worktree الزائدة عبر `git worktree remove`:**
    1. `.claude/worktrees/experiment-c-semantic-direction-e167f5` (`e9ae0f1`)
    2. `.claude/worktrees/gifted-rubin-5d92b1` (`e9ae0f1`, detached)
    3. `.claude/worktrees/pharmacy-video-camera-transition-c8558e` (`e9ae0f1`)
    4. `.claude/worktrees/v0-2-2-arabic-ux-guide-6fee08` (`e9ae0f1`)
    5. `.claude/worktrees/v0-2-3-product-ux-e0e25f` (`e9ae0f1`, يوفّر ~`1.10 GB`)
    6. `.claude/worktrees/creative-acceptance-test-8bd642` (`b13690e`)
    7. `.claude/worktrees/video-edit-agent-simplify-81fe81` (`1020ddf`)
    8. `.claude/worktrees/adaptive-visual-creative-director-8f0f24` (`a35bd3e`)
    9. `.claude/worktrees/phase-b-multistate` (`1dd6e04`)
    10. `.claude/worktrees/architecture-rebuild-audit-0c9e66` (`3ccb6da`, يوفّر ~`2.45 GB`)
    11. `.claude/worktrees/phase-c-creative-director` (`fcad50a` — بعد التحقق من `P0-T1` فقط)
    12. `.claude/worktrees/baseline-recovery-milestone-220a7d` (`ffc02ac` — بعد التحقق من `P0-T1` فقط، يوفّر ~`1.27 GB`)
  - **إنشاء Worktree التطوير الجديد:**
    - `.claude/worktrees/consolidation-v1` على فرع `consolidation/v1` انطلاقاً من `b13690e`.
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. أوامر التثبيت والإنشاء والتنظيف:
     ```powershell
     git tag baseline/pre-consolidation-b13690e b13690e
     git worktree prune
     git worktree add -b consolidation/v1 .claude/worktrees/consolidation-v1 b13690e
     ```
  2. `git worktree list` يعرض **3 worktrees فقط**:
     - `D:/Projects/video-edit-agent` (`main @ e9ae0f1`)
     - `.claude/worktrees/cd-skill-on-simplified` (`b13690e`, `git status --short` فارغ تماماً)
     - `.claude/worktrees/consolidation-v1` (`consolidation/v1 @ b13690e`, نظيف تماماً)
  3. استرداد ~`4.86 GB` على القرص، وبقاء `git rev-parse baseline/pre-consolidation-b13690e` = `b13690e`.
  4. فحص صحة فوري داخل `consolidation-v1`: `ruff check src tests` (0 أخطاء) و `videoedit doctor` و `videoedit providers`.

---

## 5. المرحلة 1 — التنظيف وتوحيد التعليمات (`Milestone 1: Commits H1–H4`)

**الهدف:** إغلاق جميع التعارضات الثمانية (`C1`–`C8`) وفصل ملكية `WHAT/WHY` عن `HOW` وتصحيح ملف الرؤية وتحذير `--json` بدون إدخال أي ميزة معمارية جديدة. جميع الـ Commits تُنفَّذ داخل `.claude/worktrees/consolidation-v1` على فرع `consolidation/v1`.

### المهمة `M1-H1` (Commit `H1`): اعتماد `docs/VISION.md` ووثائق التوحيد وتجاهل `.agents/`

- **عنوان الـ Commit:** `docs: add approved VISION.md, consolidation audit, and locked execution plan`
- **وضع التنفيذ:** `Single Agent` *(عملية نقل ملفات وثائق وتحديث `.gitignore` سريعة ومحصورة).*
- **الملفات المستهدفة:**
  - نقل/اعتماد: `docs/VISION.md.md` (من الجذر) → `docs/VISION.md` (داخل `consolidation-v1` مع إزالة الامتداد المزدوج `.md.md`).
  - إضافة: `docs/AUDIT_CONSOLIDATION.md` و `docs/EXECUTION_PLAN.md` داخل `consolidation-v1` وتحديث أي رابط داخلي يشير إلى `VISION.md.md` ليصبح `VISION.md`.
  - تعديل: `.gitignore` لإضافة `.agents/` (لمنع عودة النسخ غير المتتبعة المكررة من المهارة).
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. عدم وجود أي ملف باسم `docs/VISION.md.md` في `consolidation-v1`، ووجود `docs/VISION.md` و `docs/AUDIT_CONSOLIDATION.md` و `docs/EXECUTION_PLAN.md` متتبعة بـ Git.
  2. `git check-ignore -v .agents/` يؤكد تجاهل `.agents/`.
  3. `ruff check src tests` = 0 أخطاء؛ `pytest tests/test_adaptive_creative_director_skill.py -v` = pass.

### المهمة `M1-H2` (Commit `H2`): حل التعارضات الثمانية (`C1`–`C8`)

- **عنوان الـ Commit:** `docs(instructions): resolve C1-C8 conflicts across core instructions, adapter, skill, and guidance`
- **وضع التنفيذ:** `Single Agent` *(ملفات التعليمات مترابطة دلالياً؛ التعديل الموحّد يمنع خلق تعارضات جديدة بين الـ Adapter و `core_instructions.md` والمهارة).*
- **الملفات المستهدفة والتغييرات الدقيقة لكل تعارض:**
  1. **`C1` (عزل Phase C HyperFrames/GSAP):**
     - `agent/adapters/claude.md` (أسطر `24-41`): حصر مسار `propose_*.json` / `SceneSubmission` / HyperFrames HTML / `gsap.min.js` / `videoedit creative run` تحت عنوان وتحذير صريح **`Legacy Creative Path (--scope legacy only)`**، والتأكيد أن المسار الإبداعي الافتراضي هو `--scope creative` (Direct Remotion + `videoedit studio`). عدم حذف أي كود legacy.
  2. **`C2` (فصل نظامَي المراجعة + إصلاح إحالة توليد الأصول):**
     - `agent/core_instructions.md` (أسطر `107-174`): وسم قسمَي `review-chat` و `review-plan` بوضوح بـ **`(--scope legacy / basic workflow only)`** وتوضيح أن المسار الإبداعي (`--scope creative`) يستخدم بوابة Pass 3/4 (`review summary`, `moment present|approve --user-quote`, `caption`, `full-review`).
     - `.claude/skills/adaptive-visual-creative-director/references/asset-planning.md` (أسطر `27-28`): إزالة الإحالة الخاطئة إلى `existing edit-plan review` واستبدالها بالإحالة إلى بوابة الموافقة البشرية في المسار الإبداعي (`creative_motion` / human approval gate قبل أي توليد سحابي — تمهيداً لـ `A3`).
  3. **`C3` (حل تعارض سياسة الصوت):**
     - `src/video_edit_agent/creative_motion/guidance/02_remotion.md` (سطر `27`): استبدال المنع المطلق (*"Do not add sound unless the request asks for it"*) بسياسة `D13` / §14.5: الحفاظ على الصوت الأصلي ووضوح الكلام أولاً (`voice clarity first`)، والسماح بإدراج SFX/موسيقى مرخصة أو من أصول المستخدم/البراند وفق `production_brief.md` مع بقاء الصمت خياراً إبداعياً مشروعاً ومنع الإضافات الصوتية العشوائية.
     - `agent/core_instructions.md` (سطر `201`): توضيح أن تجميد Phase 1.5 (`Deferred: SFX`) يخص التشغيل التلقائي الأعمى في المسار القديم، وليس تخطيط الصوت المقصود والمراجع في المسار الإبداعي.
  4. **`C4` (تحييد تعارض المهارات الخارجية وتوثيق عقد Remotion):**
     - `agent/core_instructions.md` (حول سطر `257`) + `agent/adapters/claude.md` (حول أسطر `20-21`) + `.claude/skills/adaptive-visual-creative-director/SKILL.md` (أسطر `38, 130`) + `references/treatment-output.md` (سطر `60`):
       - الإشارة إلى عقد تنفيذ Remotion المملوك داخل المستودع (`creative_motion/guidance/` — الذي سيكتمل في `A4`) كمرجع وحيد لـ `HOW`.
       - إضافة قاعدة صريحة تمنع تفعيل أو اتباع أي مهارة خارجية متعارضة على الجهاز — وتحديداً `~/.claude/skills/video-ad-editor` (محرك Puppeteer/Canvas) أو أي تعليمات في `remotion-best-practices` تخالف بوابات الـ Repo (`npx remotion studio` المباشر، `npx remotion render` خارج `videoedit studio`، أو إنشاء مشروع جديد خارج `shared_remotion`).
  5. **`C5` (توحيد وصف Shared Remotion Runtime):**
     - `agent/core_instructions.md` (أسطر `410-411`) + `src/video_edit_agent/creative_motion/guidance/02_remotion.md` (أسطر `55-56`): تصحيح الوصف من *"installed per project"* إلى *"installed once per toolchain version under the shared data root (`videoedit data-root`) and linked into each workspace"*.
  6. **`C6` (توحيد ترتيب ASR ليعكس `local-first`):**
     - `agent/core_instructions.md` (أسطر `181-182`): تصحيح خريطة المعمارية لتعكس `Local Faster-Whisper first` (وأن مفاتيح السحابة اختيارية ولا تختار مزوداً سحابياً تلقائياً).
  7. **`C7` (توحيد `ASK_USER` وقواعد عدم النسخ من المرجع):**
     - `.claude/skills/adaptive-visual-creative-director/SKILL.md` (سطر `123`), `references/treatment-output.md` (سطر `20`), `tests/test_adaptive_creative_director_skill.py` (سطر `61`): توحيد القيمة إلى `ASK_USER` بشرطة سفلية.
     - `src/video_edit_agent/creative_motion/guidance/03_brief_and_qa.md` (سطر `162`): تعديل عبارة *"material taken from the references"* لتمنع نسخ محتوى/لقطات/شعارات المرجع وتوضح الاستلهام البصري للغة المرجع فقط (`inspired by reference language, never copying reference content/logos/text`).
  8. **`C8` (تمهيد ربط نقطة الدخول):**
     - إضافة إشارة صريحة في `agent/core_instructions.md` و `agent/adapters/claude.md` إلى ترتيب القراءة الموحّد: `Creative Director Skill (WHAT/WHY)` ← `Production Brief` ← `Remotion Execution Contract (HOW)` ← `Repo Gates` *(ويُستكمل تعديل `workspace.py` في `H3`)*.
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. `pytest tests/test_adaptive_creative_director_skill.py tests/test_dialect_guard.py -v` = 100% pass.
  2. بحث `Select-String` عبر `agent/`, `.claude/skills/`, `src/video_edit_agent/creative_motion/guidance/` يثبت اختفاء `ASK USER` (بمسافة)، واختفاء `installed per project`، ووسم كل ذكر لـ `HyperFrames` / `review-plan` بـ `--scope legacy`.
  3. `ruff check src tests` = 0 أخطاء؛ `pytest tests/ -q` = `1,600+ passed, 0 failed`.

### المهمة `M1-H3` (Commit `H3`): فصل ملكية `WHAT/WHY` عن `HOW` ومواءمة `workspace/INSTRUCTIONS.md` والاختبارات المقترنة

- **عنوان الـ Commit:** `refactor(guidance): separate WHAT/WHY from HOW, align workspace handoff, and update coupled tests`
- **وضع التنفيذ:** `Single Agent` *(تعديل متزامن بين `guidance/*.md` و `workspace.py` والاختبارات الثلاثة المقترنة لضمان بقاء كل Commit أخضر `green`).*
- **الملفات المستهدفة:**
  - `src/video_edit_agent/creative_motion/guidance/01_principles.md` (إزالة تكرار منهجية Creative Director والاكتفاء بمبادئ التنفيذ البصري والحركي وربط القارئ بـ `.claude/skills/adaptive-visual-creative-director/` لـ WHAT/WHY).
  - `src/video_edit_agent/creative_motion/guidance/03_brief_and_qa.md` (تقليص تكرار تعريف الـ Treatment والـ Storyboard والـ Stronger-Idea Gate وإبقاؤه مركزاً على عقد مخرجات الـ workspace، والتحقق التقني/QA، وبوابات المراجعة البشرية مع إحالة واضحة لـ `SKILL.md` و `references/` كمالك وحيد لـ WHAT/WHY).
  - `src/video_edit_agent/creative_motion/workspace.py` (تحديث مولّد `workspace/INSTRUCTIONS.md` في أسطر `290-390` ليذكر صراحةً ترتيب التحميل الصحيح: أولاً `.claude/skills/adaptive-visual-creative-director/SKILL.md` لـ `WHAT/WHY`، ثم `reference_analysis` / `brief.md` / `production_brief.md`، ثم `guidance/` لعقد تنفيذ Remotion و `HOW`، ثم بوابات الـ Repo — إقفال نهائي لـ `C8`).
  - **الاختبارات المقترنة (تُحدَّث في نفس الـ Commit وفق تنبيه التقرير التشخيصي §3.2):**
    - `tests/test_pass23_art_direction.py` (توجيه فحوص `subject treatment system`, `reference move -> semantic purpose`, `rests and rewards`, `color roles`, `material and motion language`, `text fit` إلى مالكها الحقيقي في `.claude/skills/adaptive-visual-creative-director/` أو التحقق من وجود الإحالة الصريحة إليها من `guidance/` دون إضعاف التغطية).
    - `tests/test_rc_recovery.py` (تحديث فحص أسطر `182-188` لتعكس الملكية المفصولة بين المهارة و `guidance/03_brief_and_qa.md` مع الإبقاء على فرض `ASK_USER` و `USE/ADAPT/DO NOT USE` في الـ pipeline).
    - `tests/test_creative_motion.py` (التحقق من بقاء الملفات الثلاثة `01_principles.md`, `02_remotion.md`, `03_brief_and_qa.md` ووجود الإحالة إلى Creative Director في `INSTRUCTIONS.md`).
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. `pytest tests/test_pass23_art_direction.py tests/test_rc_recovery.py tests/test_creative_motion.py tests/test_adaptive_creative_director_skill.py -v` = 100% pass.
  2. `ruff check src tests` = 0 أخطاء.
  3. `pytest tests/ -q` = `1,600+ passed, 0 failed`.

### المهمة `M1-H4` (Commit `H4`): إصلاح تحذير اختلاف الـ Checkout مع `--json`

- **عنوان الـ Commit:** `fix(cli): suppress checkout-mismatch warning on --json invocations to keep machine output valid`
- **وضع التنفيذ:** `Single Agent` *(تعديل جراحي دقيق في نقطة دخول CLI واختبار واحد).*
- **الملفات المستهدفة:**
  - `src/video_edit_agent/cli/main.py` (دالة `_warn_on_checkout_mismatch()` أسطر `88-107`: منع طباعة تحذير نصي بشري يفسد مخرجات `--json` عند تمرير `--json` في أوامر CLI، مع الحفاظ على التحذير في الوضع التفاعلي البشري عبر `stderr`).
  - `src/video_edit_agent/cli/product.py` (التحقق من نقاء مخرج `check --json` وأي أمر آخر يدعم `--json`).
  - `tests/test_pass4_product.py` (التأكد من نجاح `test_cli_check_json_splits_basic_from_creative` + إضافة اختبار regression يحاكي اختلاف `cwd` مع `--json`).
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. نجاح `pytest tests/test_pass4_product.py -k "json" -v` سواء عند التشغيل من داخل `.claude/worktrees/consolidation-v1` **أو** من الجذر `D:\Projects\video-edit-agent` مع `PYTHONPATH=.claude/worktrees/consolidation-v1/src`.
  2. `ruff check src tests` = 0 أخطاء؛ `pytest tests/ -q` = `1,600+ passed, 0 failed`.

### بوابة الخروج من المرحلة 1 (`Milestone 1 Exit Gate`)

- `git log --oneline b13690e..HEAD` يُظهر 4 Commits نظيفة فقط (`H1`, `H2`, `H3`, `H4`) بلا أي ميزة معمارية.
- `ruff check src tests` = `0 errors`؛ `pytest tests/ -q` = `0 failed` (من داخل وخارج الـ worktree).
- `videoedit doctor` و `videoedit providers` يعملان بدون أخطاء.
- التأكد أن مسارات `--scope legacy` و `advanced/renderers/hyperframes_renderer.py` واختبارات `test_v024_phase_c_creative.py` ما زالت تمر بالكامل.

---

## 6. المرحلة 2 — الفهم الدائم للريفرنس ومُترجم Production Brief (`Milestone 2: Commits A1–A2`)

**الهدف:** إغلاق الفجوتين الجوهريتين الموثقتين في `VISION.md` §4.3 و §6.1–§6.2 (`D04`, `D05`, `D06`, `D13`): تحويل قراءة المرجع من ذاكرة نموذج عابرة إلى Artifact محفوظ وموثق المصدر، ثم تحويل `brief.md` إلى `production_brief.md` دقيق على مستوى كل Beat بدون أي Style Enums أو قوالب بصرية جامدة.

### المهمة `M2-A1` (Commit `A1`): بناء Durable Reference Understanding (`edit/creative/reference_analysis.json`)

- **عنوان الـ Commit:** `feat(creative): add durable reference_analysis artifact with optional Gemini and local frames fallback`
- **وضع التنفيذ:** `Swarm-Eligible` *(يمكن تنفيذ 2 Workers متوازيين بدون تداخل ملفات ثم دمج منسّق: Worker-1 لبناء الوحدة `reference_analysis.py` وعقدها، و Worker-2 لبناء مجموعة الاختبارات وربط `cli/studio.py` + `tools.py` بعد تثبيت واجهة الـ schema؛ أو `Single Agent` إذا فُضّل التنفيذ الخطي السريع).*
- **الملفات المستهدفة:**
  - **ملفات جديدة:**
    - `src/video_edit_agent/creative_motion/reference_analysis.py`:
      - تعريف Schema منظم لـ `edit/creative/reference_analysis.json` (وملخص Markdown اختياري `edit/creative/reference_analysis.md`) يغطي جميع حقول §6.1 لكل مرجع:
        `composition`, `speaker_treatment`, `environment_behavior`, `material_language`, `asset_integration`, `occlusion_depth`, `masks_opacity`, `typography`, `transitions`, `motion_grammar`, `sound`, `pacing`, `density`, `signature_moves`، بالإضافة إلى `use_adapt_do_not_use` و `contradiction_audit`.
      - تسجيل **Provenance & Fallback metadata** إلزامياً: `provider` (`gemini` | `claude_local_frames`), `model`, `fallback_reason`, `limitations`, `extracted_frames` (المسارات والأزمنة)، `reference_sha256`, `created_at`.
      - مسار التحليل المزدوج (`D05`, `D06`):
        - إن وُجد `GEMINI_API_KEY` وتمت تهيئة خيار السحابة صراحةً (لا تشغيل سحابي أعمى بمجرد وجود المفتاح دون اختيار واعٍ — §7) ← يستدعي `providers/gemini_client.py::analyze_video_segment()` مع التحقق من البنية وحفظ النتيجة.
        - عند غياب المفتاح أو فشل Gemini (`GeminiUnavailable` / `GeminiRequestError`) أو العمل المحلي الافتراضي ← يجهّز حزمة إطارات أكثر ثراءً عبر `creative_motion/frames.py` (زيادة التغطية الزمنية عند الحاجة وتوليد contact sheet) ويبني قالب/هيكل `reference_analysis.json` جاهزاً لملئه والتحقق منه عبر Claude + الإطارات المستخرجة مع تسجيل `fallback_reason` صراحةً.
      - مدقق عقد (`validate_reference_analysis()`) يفحص اكتمال الحقول المطلوبة وصحة مصدر التحليل دون تقييم ذوقي آلي.
    - `tests/test_reference_analysis.py`: اختبارات العقود، التدهور السلس عند غياب `GEMINI_API_KEY`، محاكاة فشل Gemini (`GeminiUnavailable` / `GeminiRequestError`) والتحول التلقائي للمسار المحلي، عدم تسريب المفتاح، وحفظ/قراءة `reference_analysis.json`.
  - **ملفات معدلة:**
    - `src/video_edit_agent/creative_motion/workspace.py`: ربط مجلد المراجع وتوثيق مسار `edit/creative/reference_analysis.json` داخل `manifest.json` و `INSTRUCTIONS.md`.
    - `src/video_edit_agent/creative_motion/tools.py`: توسيع `lint()` ليتحقق من وجود وصلاحية `edit/creative/reference_analysis.json` عندما يحتوي المشروع على مراجع (تحذير واضح ومحدد عند غيابه أو نقص حقوله بدل الاكتفاء بفحص 3 كلمات نصية في `brief.md`).
    - `src/video_edit_agent/cli/studio.py`: إضافة أمر خفيف (مثل `videoedit studio refs <video> [--use-gemini]`) لتجهيز/فحص/التحقق من `reference_analysis.json`.
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. عند تشغيل المسار بدون `GEMINI_API_KEY`: ينجح المسار المحلي بالكامل بدون خطأ، ويُسجَّل `provider = "claude_local_frames"` وسبب الـ fallback في `edit/creative/reference_analysis.json`.
  2. عند محاكاة فشل Gemini: يلتقط `GeminiUnavailable` / `GeminiRequestError` ويتحول تلقائياً للمسار المحلي دون إيقاف البايبلاين ودون طباعة قيمة المفتاح.
  3. `pytest tests/test_reference_analysis.py tests/test_creative_motion.py tests/test_cli.py -v` = 100% pass.
  4. `ruff check src tests` = 0 أخطاء؛ `pytest tests/ -q` = 0 فشل.

### المهمة `M2-A2` (Commit `A2`): بناء `Production Brief Compiler` (`brief.md` → `production_brief.md`)

- **عنوان الـ Commit:** `feat(creative): add Production Brief Compiler (brief.md -> production_brief.md) with beat-level contract`
- **وضع التنفيذ:** `Swarm-Eligible` *(Worker-1 لبناء `production_brief.py` ومُدقّق العقد، و Worker-2 لبناء `tests/test_production_brief_compiler.py` وربط `cli/studio.py` + `tools.py` + `guidance/03_brief_and_qa.md`؛ أو `Single Agent`).*
- **الملفات المستهدفة:**
  - **ملفات جديدة:**
    - `src/video_edit_agent/creative_motion/production_brief.py`:
      - مرحلة إلزامية بين الـ Creative Treatment (`edit/creative/brief.md` + `edit/creative/reference_analysis.json`) وكتابة Remotion TSX (`D04`).
      - توليد/تجميع والتحقق من `edit/creative/production_brief.md` (مع تمثيل مهيكَل مرافق `edit/creative/production_brief.json` إن لزم للربط الآلي بـ Asset Router و `lint`) بحيث يغطي لكل **Beat** جميع حقول §6.2:
        1. `beat_id` + التوقيت الدقيق (`start_s`..`end_s` / `start_frame`..`end_frame`) والتزامن مع كلمات الـ transcript.
        2. `meaning` (المعنى/الفكرة المنطوقة) و `visual_purpose` (الغرض البصري/العاطفي/السردي).
        3. `medium` (الوسيط البصري المختار نصياً بحرية — **ممنوع Style Enums**).
        4. `composition` (التكوين والتمركز ومناطق الأمان).
        5. `speaker_treatment` (معاملة المتحدث والبيئة: مثلاً ثبات البيئة الأصلية / environment invasion / split / full-frame حسب المرجع، بلا default مفروض).
        6. `assets` (قائمة الأصول المطلوبة والاختيارية + نوع الاستخدام + المصدر المرشح).
        7. `layering_depth_opacity` (ترتيب الطبقات، العمق، الأقنعة/الشفافية، الـ occlusion و contact cues).
        8. `color_treatment` (دور الألوان والاندماج الضوئي).
        9. `motion_choreography` (دورة الحركة الصريحة: `entrance` / `build` / `hold` / `exit` + `easing` / `anticipation` / `stagger`).
        10. `sound_cues` (نقاط التزامن الصوتي، accents، أو الصمت المقصود + حماية وضوح الكلام).
        11. `transitions` (الانتقال من وإلى الـ Beat).
        12. `remotion_constraints` (قيود تقنية محلية للـ Beat: RTL، `staticFile()`، timing).
        13. `rejected_shortcuts` (الاختصارات المرفوضة صراحةً مثل *generic bubbles / floating chips / flat cutout sticker*).
        14. `scene_acceptance_criteria` (معايير قبول بصرية وحركية قابلة للفحص البشري لكل Beat).
      - وظيفة `validate_production_brief()` تفحص اكتمال الحقول الإلزامية لكل Beat، وتطابق التوقيتات مع مدة `public/meta.json`، وربط كل Beat بالمرجع والـ transcript دون فرض أي قالب بصري.
      - حماية اللهجة: التحقق من أن أي نص عربي مُقترح للعرض على الشاشة داخل الـ Beats يحترم `dialect_guard` / `approved_text` ولا يعيد صياغة الكلام المنطوق.
    - `tests/test_production_brief_compiler.py`: اختبارات التجميع والتحقق، رفض الـ Beat الناقص، التحقق من عدم وجود Style Enums مقيدة، والتحقق من احترام اللهجة وتوقيتات `meta.json`.
  - **ملفات معدلة:**
    - `src/video_edit_agent/creative_motion/tools.py`: تحديث `lint()` للتحقق من وجود وصلاحية `edit/creative/production_brief.md` قبل اعتماد الجاهزية للتنفيذ (تحذير/خطأ تقني واضح عند غياب حقول Beat أساسية).
    - `src/video_edit_agent/cli/studio.py`: إضافة أمر (مثل `videoedit studio compile-brief <video>` / `videoedit studio check-brief <video>`) لتشغيل والتحقق من Compiler.
    - `src/video_edit_agent/creative_motion/workspace.py`: إضافة `production_brief.md` كمرحلة إلزامية موثقة في `INSTRUCTIONS.md` و `manifest.json`.
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. اختبارات `pytest tests/test_production_brief_compiler.py tests/test_dialect_guard.py tests/test_creative_motion.py -v` = 100% pass.
  2. فحص الكود يثبت عدم وجود أي `Enum` للأنماط البصرية (لا `COLLAGE`, `3D`, `MINIMAL` كـ Enum مقيد — امتثالاً لـ `D01`/`D02`).
  3. `ruff check src tests` = 0 أخطاء؛ `pytest tests/ -q` = 0 فشل.

---

## 7. المرحلة 3 — موجه الأصول، الـ Manifest، وعقد تنفيذ Remotion (`Milestone 3: Commits A3–A4`)

**الهدف:** إغلاق فجوة الأصول (`D06`, `D07`, `D09`) عبر Asset Router عملي مع `asset_manifest.json` وبوابة موافقة بشرية قبل أي توليد سحابي، وإغلاق فجوة عقد التنفيذ (`D03`, `D08`, `D13`) بتضمين معرفة تنفيذ Remotion الكاملة داخل المستودع بعد مراجعة الترخيص وتحييد المهارات الخارجية المتعارضة.

### المهمة `M3-A3` (Commit `A3`): بناء Asset Router و `asset_manifest.json` وبوابة Gemini الاختيارية

- **عنوان الـ Commit:** `feat(creative): add Asset Router, asset_manifest.json tracking, and human-gated Gemini image routing`
- **وضع التنفيذ:** `Swarm-Eligible` *(Worker-1 لبناء `asset_router.py` و `asset_manifest.json`، و Worker-2 لبناء `tests/test_asset_router.py` وربط بوابة الموافقة في `creative_motion/review.py` + `cli/review_cli.py` + `cli/studio.py` بعد تثبيت الـ schema).*
- **الملفات المستهدفة:**
  - **ملفات جديدة:**
    - `src/video_edit_agent/creative_motion/asset_router.py`:
      - تنفيذ سلم الأولوية المعتمد (`D07`, §6.3, §14.3) بالترتيب الصارم:
        1. `user_asset` (أصول المستخدم الموجودة في المشروع)
        2. `brand_asset` (أصول هوية البراند المعتمدة)
        3. `source_frame_extracted` (إطارات أو عناصر مستخرجة من الفيديو الأصلي عبر `frames.py`)
        4. `local_matte_cutout` (عزل متحدث محلي عبر `tools.make_matte` / `subject/`)
        5. `remotion_vector` (عناصر SVG/Canvas/Remotion برمجية خفيفة)
        6. `gemini_generated` (توليد صور اختياري عبر `providers/gemini_client.py::generate_image` — **فقط** عند توفر `GEMINI_API_KEY` **و** تسجيل موافقة بشرية صريحة في `review.py` لهذا الأصل)
        7. `external_manual` (مزود خارجي يدوي مثل Higgsfield — يظل `manual/optional` في V1 بدون دمج برمجي إجباري)
      - إنتاج وحفظ `edit/creative/asset_manifest.json` لكل أصل مذكور في `production_brief`:
        `asset_id`, `beat_id`, `required` (`bool`), `visual_usage`, `crop_aspect_resolution`, `selected_tier`, `provider`, `license_note`, `status` (`sourced` | `generated` | `pending_approval` | `unresolved`), `public_path` (لمسار `staticFile()`), `source_path`, `fallback_plan`, `approval_provenance` (اقتباس المستخدم عند التوليد السحابي), `visually_inspected` (`bool`).
      - **منع التدهور الصامت:** عند غياب أصل `required` أو رفض/غياب Gemini، يُسجَّل الأصل كـ `unresolved` مع `fallback_plan` صريح وتُمنع عملية استبدال فكرة غنية بـ Generic Shapes بصمت دون توثيق وموافقة.
      - **عدم إيقاف المسار:** غياب `GEMINI_API_KEY` لا يرفع خطأ قاتلاً؛ يسجل السبب (`missing_api_key`) وينتقل للبديل المحلي أو `unresolved` مع إبقاء المسار الأساسي عاملاً (`D06`).
    - `tests/test_asset_router.py`: اختبارات أولوية السلم السباعي، حفظ/تحديث `asset_manifest.json`، رفض استدعاء `gemini_client.generate_image` بدون موافقة بشرية موثقة (`D09`)، نجاح التوليد مع mocking بعد الموافقة، التدهور السلس بدون مفتاح، وعدم تسريب المفتاح.
  - **ملفات معدلة:**
    - `src/video_edit_agent/creative_motion/review.py`: إضافة حالة موافقة صريحة على توليد أصول سحابية في المسار الإبداعي (مرتبطة بـ `user_quote` provenance كما في باقي البوابات، دون خلطها بموافقة الـ Treatment أو الـ Moment).
    - `src/video_edit_agent/cli/review_cli.py` و `src/video_edit_agent/cli/studio.py`: أوامر عرض حالة `asset_manifest.json` وتسجيل موافقة المستخدم على توليد أصل محدد وتشغيل التجهيز/التوجيه (`videoedit studio assets <video>` / `videoedit review asset approve ... --user-quote ...`).
    - `src/video_edit_agent/creative_motion/tools.py`: تحديث `lint()` لمطابقة كل `staticFile()` في TSX مع `asset_manifest.json` والتنبيه لأي أصل `required` بحالة `unresolved` أو `pending_approval`.
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. `pytest tests/test_asset_router.py tests/test_pass3_review.py tests/test_pass31_review_integrity.py tests/test_cli.py -v` = 100% pass.
  2. التحقق الصريح في الاختبارات: استدعاء Router على أصل يحتاج Gemini بدون موافقة بشرية يتركه `pending_approval` (0 مكالمات لـ `generate_image`)، وبغياب المفتاح ينتقل للبديل دون كسر المسار.
  3. `ruff check src tests` = 0 أخطاء؛ `pytest tests/ -q` = 0 فشل.

### المهمة `M3-A4` (Commit `A4`): تضمين عقد تنفيذ Remotion الكامل بعد مراجعة الترخيص وتحييد تعارض المهارات الخارجية

- **عنوان الـ Commit:** `feat(creative): ship complete license-reviewed Remotion execution contract, load verification, and external skill conflict guard`
- **وضع التنفيذ:** `Swarm-Eligible (بشرط فصل القراءة عن الكتابة)` *(يمكن تخصيص Research Worker لفحص ترخيص `LottieFiles/motion-design-skill` ومراجعة ثغرات `guidance/02_remotion.md` الحالية مقارنةً بـ §6.4 و §14.1–§14.2، بينما يتولى Single Author Worker كتابة ملفات العقد وتحديث `workspace.py`, `tools.py`, `THIRD_PARTY_NOTICES.md`, والاختبارات).*
- **الملفات المستهدفة:**
  - **مراجعة الترخيص والتوثيق:**
    - `THIRD_PARTY_NOTICES.md` (في جذر الـ worktree، إن استُخلصت أو اقْتُبست أي مبادئ مرخصة من `LottieFiles/motion-design-skill` أو مراجع خارجية — وإلا صياغة عقد تنفيذ مستقل وأصلي 100% داخل المنتج مع توثيق قرار الترخيص).
  - **توسيع/بناء عقد تنفيذ Remotion المملوك داخل المستودع (`HOW` — D08):**
    - `src/video_edit_agent/creative_motion/guidance/02_remotion.md` + ملفات عقد تنفيذية منظمة تحت `src/video_edit_agent/creative_motion/guidance/remotion_contract/` (مثل: `motion_grammar.md`, `compositing_and_mattes.md`, `arabic_rtl_and_typography.md`, `audio_and_sync.md`, `workspace_and_runtime.md`) تغطي بالكامل §6.4 و §14.1–§14.2:
      - الحركة المبنية على الإطارات (`useCurrentFrame`, `interpolate`, `spring` config presets بالمعنى وليس كقوالب شكلية، timing curves، `anticipation`، `overshoot` المقصود، `velocity`، `stagger`، دورة `entrance/build/hold/exit`).
      - الدمج المتقدم (`subject-aware layering`, `environment invasion` vs `background replacement`, `masks/mattes`, `feathered edges`, `opacity`, `contact shadow`, `color/light integration`, `parallax` متزن).
      - العربية والـ RTL (التشكيل، اتجاه النص، خطوط عربية آمنة، safe zones، عدم كسر الربط الحرفي).
      - `staticFile()`, `public/clean.mp4`, `public/captions.json`, `public/sfx/`, قواعد `shared_remotion`، منع `npx remotion studio/render` المباشر خارج `videoedit studio`.
  - **فرض التحقق من التهيئة والتحميل (Guaranteed Load & Staging Verification — D08):**
    - `src/video_edit_agent/creative_motion/workspace.py`: نسخ/تهيئة عقد التنفيذ الكامل داخل `edit/creative/workspace/guidance/` مع تسجيل قائمة الملفات وبصمات `sha256` في `edit/creative/manifest.json`، وتحديث `INSTRUCTIONS.md` بإلزام قراءة عقد التنفيذ الكامل قبل كتابة أي TSX.
    - `src/video_edit_agent/creative_motion/tools.py`: إضافة فحص في `lint()` يتحقق من اكتمال ووجود ملفات عقد تنفيذ Remotion المهيأة (`execution-contract-missing` / `execution-contract-stale`) وعدم استخدام أنماط محظورة تنسف الـ determinism أو بوابات الـ Repo.
  - **تحييد تعارض المهارات الخارجية (`video-ad-editor` و `remotion-best-practices`):**
    - `src/video_edit_agent/creative_motion/runtime.py` أو `cli/doctor.py`: إضافة كشف تشخيصي (قراءة فقط، غير مخرب، لا يعدّل `~/.claude/` أو `~/.codex/` تلقائياً) ينبّه بوضوح في `videoedit doctor` / `videoedit studio status` إذا اكتُشفت مهارات خارجية متعارضة (`~/.claude/skills/video-ad-editor` أو `remotion-best-practices` الخارجية)، مع تعليمات واضحة في `agent/adapters/claude.md` و `agent/core_instructions.md` بإعطاء الأولوية المطلقة لعقد المستودع المملوك وتجاهل أي قاعدة خارجية تخالف `videoedit studio` أو تفرض Puppeteer/Canvas.
  - **ملف اختبارات جديد:**
    - `tests/test_remotion_execution_contract.py`: اختبار اكتمال ملفات العقد وتغطيتها لكل محاور §6.4، والتحقق من تهيئتها في `workspace.build_workspace()`, وفشل `lint()` عند حذف/تلف جزء من العقد، واختبار كاشف تعارض المهارات الخارجية (عبر `tmp_path` وهمي).
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. `pytest tests/test_remotion_execution_contract.py tests/test_creative_motion.py tests/test_pass21_hardening.py -v` = 100% pass.
  2. مراجعة الترخيص موثقة صراحةً (لا نسخ غير مرخص لأي ملف من `remotion-best-practices` أو `motion-design-skill`).
  3. تشغيل `videoedit doctor` يُبلغ بوضوح عن أي تعارض مهارات خارجية مكتشف على الجهاز دون تعديل ملفات المستخدم خارج الـ repo.
  4. `ruff check src tests` = 0 أخطاء؛ `pytest tests/ -q` = 0 فشل.

---

## 8. المرحلة 4 — تحسين QA للـ Compositing والصوت + بوابة القبول الإبداعي `D12` (`Milestone 4: Commit A5 + Acceptance`)

**الهدف:** سد فجوات جودة التنفيذ الميداني في الدمج والصوت داخل الـ Stack الحالي (`A5` — `D13`)، ثم إقفال الـ Consolidation واختبار النظام على **فيديو جديد كلياً** بطلب عربي قصير لقياس القبول الإبداعي الحقيقي (`D12`).

### المهمة `M4-A5` (Commit `A5`): تحسين فحص حواف الـ Matte في الحركة وتمرير أصول الصوت المرخصة مع حماية وضوح الكلام

- **عنوان الـ Commit:** `feat(creative): add motion matte edge QA and licensed workspace audio staging with voice clarity guard`
- **وضع التنفيذ:** `Swarm-Eligible` *(مساران منفصلان نظيفان داخل `A5` قبل الدمج: Worker-1 لمسار Matte Edge QA في `tools.py`/`subject/` واختباراته، و Worker-2 لمسار Sound Staging + Voice Clarity في `audio_check.py`/`workspace.py` واختباراته — على أن ينفّذ المنسّق ربط `cli/studio.py` و `tools.py::lint` لتجنب تعارض الكتابة).*
- **الملفات المستهدفة:**
  - **تحسين Compositing / Matte Edge QA (§14.2):**
    - `src/video_edit_agent/creative_motion/tools.py`:
      - إتاحة معامل اختياري `sample_fps` (مع الحفاظ على الافتراضي المتوافق مع الخلف) و `width` في `make_matte()` عند الحاجة للقطات حركة سريعة.
      - إضافة دالة `extract_matte_qa_sheet()` تستخرج لقطات فحص متتالية على لحظات الحركة/الحواف (الكتف، الشعر، حركة اليد) وتُركّبها على خلفية تباين عالٍ (`checkerboard` / `magenta-check` + مقارنة بجانب الإطار الأصلي) في `edit/creative/qa/matte_<name>_edges.jpg` ليتمكن الوكيل والمستخدم من فحص الهالات أو انزلاق الـ `6.0 fps` بصرياً قبل اعتماد المشهد.
    - `src/video_edit_agent/subject/compositor.py` و `src/video_edit_agent/subject/segment.py` (تعديل طفيف فقط إن لزم لتمرير `sample_fps` اختيارياً بدون كسر أي توقيع قائم أو اختبار `subject`).
    - `src/video_edit_agent/cli/studio.py`: ربط خيار `--sample-fps` وتوليد لقطات QA التلقائي في `videoedit studio matte <video>`.
  - **تفعيل تمرير أصول الصوت المرخصة داخل `workspace/public/` مع حماية `voice clarity` (§14.5):**
    - `src/video_edit_agent/creative_motion/workspace.py`:
      - دعم تجهيز (`stage`) أصول الصوت المرخصة/المحلية وأصول صوت المستخدم والبراند داخل `edit/creative/workspace/public/sfx/` (أو `public/audio/`) مع تسجيل مصدرها وترخيصها في `asset_manifest.json` و `manifest.json` (تبقى حزمة `assets/sfx/` و Openverse اختيارية تماماً ولا يُضاف أي تحميل تلقائي من الإنترنت بدون تحقق ترخيص).
    - `src/video_edit_agent/creative_motion/audio_check.py`:
      - توسيع فحص الصوت بعد الرندر (إلى جانب فحص وجود المسار وطوله) بإضافة فحص توازن المستويات / حماية وضوح الصوت (`voice clarity guard` عبر `ffprobe` / `ffmpeg astats` أو `ebur128` عبر `core.media.run()`): التنبيه عند clipping (`peak >= -0.3 dBFS`) أو طغيان صوت SFX/خلفية على الكلام، مع احترام الصمت المقصود (`intentionally_silent` أو وقفات صمت موثقة في `production_brief.md`).
    - `src/video_edit_agent/creative_motion/tools.py`: التحقق في `lint()` من أن أي `<Audio>` ثانوي يشير إلى ملف موجود وموثق في `public/` (مع تحذير عند غياب ضبط `volume` لحماية الصوت البشري).
  - **ملفات اختبارات جديدة:**
    - `tests/test_matte_edge_qa.py`: اختبار توليد `matte_*_edges.jpg` وتمرير `sample_fps` والتدهور السلس عند غياب `mediapipe`.
    - `tests/test_creative_sound_integration.py`: اختبار staging أصول صوت مرخصة إلى `workspace/public/sfx/`، وفحص `voice clarity` / clipping / silence intent، والتأكد من عمل المسار بدون أي SFX (`assets/sfx/registry.json` فارغ لا يكسر شيئاً).
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. `pytest tests/test_matte_edge_qa.py tests/test_creative_sound_integration.py tests/test_creative_motion.py -v` = 100% pass.
  2. جميع اختبارات `subject/` و `sound/` القائمة ما زالت تمر 100% (`pytest tests/ -k "subject or sound" -v`).
  3. `ruff check src tests` = 0 أخطاء؛ `pytest tests/ -q` = 0 فشل؛ لا توجد أي مكتبة جديدة في `pyproject.toml` أو `package.json` من قائمة `DEFER`.

### المهمة `M4-T2`: تقرير إقفال الـ Consolidation وبوابة القبول الإبداعي `D12` (فيديو جديد كلياً)

- **وضع التنفيذ:** `Single Agent` *(تدقيق نهائي موحد + تجربة مستخدم حقيقية مع مراجعة بشرية لا يمكن تفويضها أو أتمتة اعتمادها).*
- **المخرجات والملفات المستهدفة:**
  - `docs/CONSOLIDATION_CLOSEOUT.md`: تقرير إقفال الـ Consolidation موثّقاً بأرقام القياس الفعلية (عدد الـ Commits من `b13690e`، نتائج `pytest` و `ruff` و `videoedit doctor/providers`، تأكيد بقاء `--scope legacy` سليماً، وتحديث حالة `D01`–`D13`).
  - **مجلد مشروع اختباري جديد تماماً** (خارج بيانات Video 5 السابقة، بفيديو خام جديد + ريفرنس جديد + هوية براند + طلب عربي قصير وطبيعي مثل: *«اعمل مونتاج احترافي بنفس روح الريفرنس وبهوية البراند»*).
  - **الحزمة الموثّقة للمراجعة البشرية (`D12`):**
    1. `edit/creative/reference_analysis.json` (وموثق به `provider` و `fallback_reason`).
    2. `edit/creative/brief.md` (مخرج Creative Director — `WHAT/WHY`).
    3. `edit/creative/production_brief.md` (مخرج Production Brief Compiler — Per-Beat Spec).
    4. `edit/creative/asset_manifest.json` (حالة كل أصل `sourced`/`generated`/`unresolved` بدون إسقاط صامت).
    5. لقطات فحص الـ matte (`qa/matte_*_edges.jpg`) إن استُخدمت + فحص `audio_check` + `videoedit studio lint`.
    6. معاينة حية في **Remotion Studio** (`videoedit studio review`) + لقطات keyframes ومقاطع motion قصيرة.
    7. سجل المراجعة البشرية (`review.json` مع `user_quote` provenance) وتقرير مقارنة صريح يفصل بين:
       - **`Technical Pass`**: نجاح البناء والـ lint والـ tests والـ render والـ approval gates.
       - **`Creative Acceptance` (حكم بشري حصراً — `D09`, `D12`)**: فهم المعنى، Fidelity لقواعد المرجع دون استنساخ حرفي، غنى الأصول، جودة الحركة والإيقاع، اندماج الـ compositing والعمق، توازن الصوت ووضوح الكلام، وهوية البراند — مع توثيق عدد التعديلات البشرية المطلوبة وبصدق تام لأي فجوة متبقية دون استحداث Engines كرد فعل تلقائي.
- **معايير القبول وأوامر التحقق (Acceptance Criteria):**
  1. اجتياز كامل خط الأساس التقني في `consolidation-v1`:
     ```powershell
     ruff check src tests
     pytest tests/ -q
     pytest tests/test_dialect_guard.py -v
     videoedit doctor
     videoedit providers
     videoedit check --json
     ```
  2. إثبات عدم إجراء أي `Self-Approval`: لا يتم توليد `Final Render` إلا بعد تسجيل موافقات بشرية صريحة (`--user-quote`) عبر بوابة `review_cli.py`.
  3. توثيق حكم صاحب المشروع في `docs/CONSOLIDATION_CLOSEOUT.md` وتحديث حالة `D12` في `docs/VISION.md` (فقط بعد المراجعة البشرية الفعلية).

---

## 9. جدول ملخص تنفيذي للمراحل وأوضاع التشغيل

| المرحلة / المهمة | الـ Commit | القرارات | وضع التنفيذ الموصى به | بوابة التحقق الأساسية |
|---|---|---|---|---|
| `Phase 0` (`P0-T1`, `P0-T2`) | `0 Commits` | `D10` | **Single Agent** | أرشيف + `git bundle verify` + tag `b13690e` + 3 worktrees فقط + استرداد ~`4.86 GB` |
| `M1-H1` | `H1` | `D10` | **Single Agent** | `docs/VISION.md` + `docs/AUDIT_CONSOLIDATION.md` + `.gitignore` + `ruff`/`pytest` |
| `M1-H2` | `H2` | `D02, D03, D13` | **Single Agent** | حل `C1`–`C8` بالكامل + `test_adaptive_creative_director_skill.py` + `pytest` كامل |
| `M1-H3` | `H3` | `D03, D09` | **Single Agent** | فصل `WHAT/WHY` عن `HOW` + تحديث `workspace.py` والاختبارات الـ 3 المقترنة |
| `M1-H4` | `H4` | `D10` | **Single Agent** | `test_cli_check_json_splits_basic_from_creative` يمر من داخل وخارج الـ worktree |
| `M2-A1` | `A1` | `D05, D06, D13` | **Swarm-Eligible** *(2 Workers غير متداخلين)* | `reference_analysis.json` + Fallback محلي بدون `GEMINI_API_KEY` + `test_reference_analysis.py` |
| `M2-A2` | `A2` | `D04, D13` | **Swarm-Eligible** *(2 Workers غير متداخلين)* | `production_brief.md` لكل Beat بلا Style Enums + `test_production_brief_compiler.py` |
| `M3-A3` | `A3` | `D06, D07, D09, D13` | **Swarm-Eligible** *(2 Workers غير متداخلين)* | Asset Router + `asset_manifest.json` + بوابة موافقة Gemini + `test_asset_router.py` |
| `M3-A4` | `A4` | `D03, D08, D11, D13` | **Swarm-Eligible** *(Research Worker + Single Author)* | عقد تنفيذ Remotion مرخص ومفحوص التحميل + كاشف تعارض المهارات الخارجية |
| `M4-A5` | `A5` | `D11, D13` | **Swarm-Eligible** *(Matte QA Worker + Sound Worker)* | لقطات QA لحواف الـ matte + staging الصوت المرخص + حماية voice clarity |
| `M4-T2` (`D12 Gate`) | `Closeout` | `D09, D12` | **Single Agent** *(+ مراجعة بشرية إلزامية)* | تجربة فيديو جديد بطلب عربي قصير + `docs/CONSOLIDATION_CLOSEOUT.md` |

---

## 10. خارج النطاق والمحظورات الصريحة (`Out of Scope`)

يُحظر صراحةً تنفيذ أي بند من البنود التالية خلال تنفيذ `PRD V1`:

1. **منع إعادة تشغيل أو ترقيع Video 5 أثناء البناء (`D10`, §9, §10):**
   - لا يُعاد تشغيل Video 5 ولا يُعدَّل أي مشهد فيه خلال مراحل الـ Consolidation (`Phase 0` حتى `A5`). الاختبار الإبداعي (`D12`) يتم حصراً على **فيديو جديد كلياً** بعد إقفال الكود وتثبيت الـ Regression Baseline.
2. **منع حذف مسارات `--scope legacy` أو `HyperFrames` عشوائياً (`D10`, §9):**
   - يُمنع حذف `advanced/renderers/hyperframes_renderer.py` أو مسارات `review-chat` / `review-plan` / `broll/` / `sound/` أو اختباراتها (`test_v024_phase_c_creative.py` وغيرها). المطلوب في V1 هو **العزل التوثيقي والتشغيلي الواضح** (`--scope legacy only`) وليس الحذف العشوائي.
3. **منع إضافة أي مكتبة في خانة `DEFER` (`D11`, §7, §14.6):**
   - يُمنع إضافة أو تثبيت: **`GSAP` في المسار الإبداعي (`creative_motion/`)**، **`ai-kit`**، **`Blender`**، **`React Three Rapier`**، **`React Postprocessing`**، أو أي مكتبة 3D/فيزياء/مؤثرات بصرية إضافية.
   - يُمنع تثبيت `LottieFiles/motion-design-skill` كمهارة ثانية متداخلة (تُستخدم كمرجع مبادئ للمراجعة فقط مع احترام الترخيص).
   - يُمنع تحويل `Higgsfield` إلى Dependency في V1 (يبقى `Optional / Manual` فقط).
   - يُمنع دمج `Openverse` كـ Dependency افتراضية أو تنزيل ملفات صوتية تلقائياً دون طبقة تحقق ترخيص صريحة لكل عنصر.
4. **منع تحويل الوكيل إلى محرك قوالب أو أنماط جامدة (`D01`, `D02`, §10):**
   - لا Effect Engine؛ لا Visual-Style Enums؛ لا Default Style (لا Collage Default ولا 3D Default)؛ لا Taxonomy إلزامية للمؤثرات؛ ولا اختبارات آلية تدّعي قياس الذوق (`Taste`).
5. **منع كسر القواعد التأسيسية للمنتج (`D06`, `D09`, `core_instructions.md`):**
   - لا ترجمة ولا تفصيح ولا تحويل للهجة العربية المنطوقة في أي مخرج.
   - لا إلزام بوجود `GEMINI_API_KEY` أو `ELEVENLABS_API_KEY` لتشغيل المسار الإبداعي الأساسي.
   - لا `Self-Approval`؛ ولا تجاوز لـ `Human Approval Provenance` أو إعادة بناء الـ Shared Remotion Runtime السليم.
   - لا دمج إلى `main` ولا `git push` إلى `origin` إلا بعد إتمام `M4-T2` وموافقة صريحة منفصلة من صاحب المشروع.
