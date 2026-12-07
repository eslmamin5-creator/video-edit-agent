# التقرير التشخيصي لتوحيد المستودع والقدرات — `AUDIT_CONSOLIDATION`

- **تاريخ الفحص الفعلي:** 7 ديسمبر 2026
- **المرجع الحاكم:** [`docs/VISION.md`](VISION.md) (القرارات المعتمدة `D01`–`D13` والـ Non-Goals)
  > **ملاحظة اكتشاف فورية:** الملف المرجعي موجود حالياً في جذر المستودع بالاسم **`docs/VISION.md.md`** (امتداد مزدوج) وهو غير متتبع (`?? docs/VISION.md.md`) على فرع `main`، وليس `docs/VISION.md`.
- **نطاق الفحص:** فحص قراءة فقط (Read-only) لكامل المستودع، جميع الـ Git worktrees (14 مسجلة + مجلدان يتيمان)، الفروع، الاختبارات الآلية، الـ Lint، فحوص الـ CLI، وملفات المهارات والتوجيهات بدون تعديل أي ملف قائم أو حذف أي ملف أو تشغيل Render.

---

## ملخص تنفيذي سريع (الفروق بين التقارير السابقة وحالة المستودع الفعلية)

| البند | المذكور في `VISION.md` (§5) | الحالة الفعلية المقاسة اليوم (7 ديسمبر 2026) |
|---|---|---|
| الـ Canonical Worktree | `.claude/worktrees/cd-skill-on-simplified` @ `b13690e` | **مؤكد** (`branch: claude/adaptive-visual-creative-director-on-simplified-baseline`, parent `1020ddf`) |
| حالة النظافة (`git status`) | `clean` وقت التقرير السابق | **غير نظيف (`dirty`)**: يحتوي على `?? .agents/` (نسخة مكررة من المهارة) و `?? case-study-linkedin.ar.md` |
| فرق `cd-skill-on-simplified` عن `main` | `main @ e9ae0f1` أقدم | **39 Commit متقدماً (0 متأخراً)**؛ 185 ملفاً متغيراً (`+24,019 / -164` سطر) |
| مطابقة أرقام دراسة الحالة | تحذير بعدم دمج `104 / 42,800 / 1,470` مع `1601` | **تم التطابق بالقياس:** `b13690e` يحتوي فعلياً على **104 commits** (مقابل 65 في `main`)، و **42,777 سطر Python** في `src/`، و **114 ملف اختبار** بها **1,471 دالة `def test_`** تتوسع عبر Parametrization إلى **1,609 عنصر pytest** |
| الاختبارات الآلية (`pytest`) و `ruff` | `1601 passed / 8 skipped`, Ruff passed | **Ruff:** `All checks passed!` (0 أخطاء). **Pytest:** **1,600 passed, 9 skipped** عند التشغيل من داخل `cd-skill-on-simplified` (فشل اختبار واحد `test_cli_check_json_splits_basic_from_creative` فقط عند التشغيل من جذر `main` بسبب طباعة تحذير اختلاف الـ checkout على stdout مع `--json`) |
| مهارة `Motion Graphics / Remotion` | يُشار إليها في التوجيهات كمهارة تنفيذ (HOW) | **غير موجودة في `.claude/skills/` ولا مملوكة داخل المستودع** (الموجود في المستودع هو `02_remotion.md` من 62 سطراً فقط؛ مهارة `remotion-best-practices` موجودة فقط في كاش Codex الخارجي، بينما `~/.claude/skills/` يحتوي مهارة خارجية منافسة هي `video-ad-editor`) |
| عمل غير محفوظ في Worktrees قديمة | مرشحة للفحص | **تحذير فقدان كود:** الـ worktree `phase-c-creative-director` يحتوي على **3 ملفات Python جديدة غير متتبعة + 3 ملفات معدلة غير محفوظة في أي Commit**، ويجب أرشفتها قبل أي حذف |

---

## المحور 1: جرد المستودع والفروع (Git & Worktrees Inventory)

### 1.1 الحالة الفعلية لـ `cd-skill-on-simplified` مقارنة بـ `main`

- **الجذر الرئيسي (`D:/Projects/video-edit-agent`):** يقف على فرع `main` عند الـ Commit `e9ae0f1` (وسم `v0.2.3` ومطابق لـ `origin/main`).
- **الـ Canonical Worktree (`.claude/worktrees/cd-skill-on-simplified`):** يقف على فرع `claude/adaptive-visual-creative-director-on-simplified-baseline` عند الـ Commit `b13690e`.
- **العلاقة الخطية الكاملة (Fast-forward من `main` — 39 Commit متقدماً، 0 متأخراً، لا يوجد أي Push إلى `origin`):**

```text
main (e9ae0f1, v0.2.3 — 65 commits)
  ├── [فرع جانبي معزول] claude/adaptive-visual-creative-director-8f0f24 (a35bd3e, +1 commit)
  │     └── نفس ملفات مهارة Creative Director بالبايت، لكن مبنية فوق main القديم
  └── feature/v0.2.4-reference-driven-advanced-shots (3ccb6da, +10 commits — Phase A)
        └── feature/v0.2.4-multistate-animated-explainer (1dd6e04, +3 commits — Phase B)
              └── feature/v0.2.4-dynamic-creative-director (fcad50a, +9 commits — Phase C)
                    └── claude/video-edit-agent-simplify-81fe81 (1020ddf, +16 commits — Pass 1..4 + RC recovery + Studio/Shared runtime)
                          └── claude/adaptive-visual-creative-director-on-simplified-baseline (b13690e, +1 commit — إجمالي 104 commits)
                                [= نفس الـ Commit في claude/creative-acceptance-test-8bd642]
```

- **حجم التغيير (`git diff --stat main..b13690e`):** `185 files changed, 24019 insertions(+), 164 deletions(-)`.
- **الـ Commit الأخير (`b13690e` فوق `1020ddf`):** أضاف 12 ملفاً (`+766 / -1`):
  - `.claude/skills/adaptive-visual-creative-director/SKILL.md` + 7 ملفات مراجع تحت `references/`.
  - تحديث `.gitignore` لاستثناء `.claude/skills/adaptive-visual-creative-director/`.
  - تحديث `agent/core_instructions.md` (+35 سطراً) و `agent/adapters/claude.md` (+4 أسطر).
  - اختبار بنيوي `tests/test_adaptive_creative_director_skill.py` (136 سطراً).
- **نتائج الفحص الفني المباشر على `cd-skill-on-simplified` (بتاريخ 7 ديسمبر 2026، بدون كتابة داخل المستودع):**
  - `ruff check --no-cache src tests`: **نجاح كامل (0 أخطاء)**.
  - `pytest` (من جذر المستودع مع `PYTHONPATH` لـ `cd-skill-on-simplified`): `1599 passed, 1 failed, 9 skipped` في 746.5s؛ الفشل الوحيد هو `test_pass4_product.py::test_cli_check_json_splits_basic_from_creative` بسبب تحذير اختلاف مجلد العمل (`cwd != checkout`) المطبوع بعد الـ JSON.
  - إعادة تشغيل الاختبار نفسه مع `cwd = cd-skill-on-simplified`: **PASSED في 2.16s** ← الحصيلة الفعلية **1,600 passed, 9 skipped** (من أصل 1,609 عنصر؛ لا توجد أخطاء).
  - `videoedit doctor` / `providers`: `ffmpeg 9.0.1`, `ffprobe`, `node v24.15.0`, `npm`, `faster-whisper (large-v3-turbo)`, `mediapipe (verified)`, `claude_code`, `codex` متوفرة. مفاتيح `GEMINI_API_KEY` و `ELEVENLABS_API_KEY` غير مضبوطة. `gpu: no (CPU mode)`. `remotion` و `hyperframes`: `available via npx / not yet verified`.

### 1.2 جرد جميع الـ Worktrees (14 مسجلة + 2 مجلدان يتيمان) والملفات غير المتتبعة

> `git stash list` فارغ تماماً (0 stashes).

| # | المسار (تحت الجذر أو `.claude/worktrees/`) | الفرع | HEAD | مقارنة بـ `main` (خلف/أمام) | الحالة الفعلية (Git + ملفات مهملة) | الحجم التقريبي | التصنيف الآمن |
|---|---|---|---|---|---|---|---|
| 1 | `D:/Projects/video-edit-agent` | `main` | `e9ae0f1` | `0 / 0` | `?? docs/VISION.md.md` + مجلدات ignored (`references/` فيها فيديوهان 325MB، `.runtime/`، `scratch/`، `edit/.cache`) | الجذر | **احتفاظ** (مع تصحيح اسم `VISION.md.md` لاحقاً) |
| 2 | `cd-skill-on-simplified` | `claude/adaptive-visual-creative-director-on-simplified-baseline` | `b13690e` | `0 / 39` | **Dirty:** `?? .agents/` (مطابقة بالـ SHA-256 لـ `.claude/skills/...`) + `?? case-study-linkedin.ar.md` (19.3 KB) | 3.6 MB | **Canonical Baseline — يُحمى** (تُؤرشف دراسة الحالة وتُحذف `.agents/` المكررة) |
| 3 | `creative-acceptance-test-8bd642` | `claude/creative-acceptance-test-8bd642` | `b13690e` | `0 / 39` | `?? .agents/` (نسخة مكررة مطابقة لـ `.claude/skills/...`) | 3.2 MB | **تنظيف آمن** (نفس `b13690e` بالضبط) |
| 4 | `video-edit-agent-simplify-81fe81` | `claude/video-edit-agent-simplify-81fe81` | `1020ddf` | `0 / 38` | `CLEAN` | 3.7 MB | **تنظيف آمن** (سلف مباشر مدمج في `b13690e`) |
| 5 | `adaptive-visual-creative-director-8f0f24` | `claude/adaptive-visual-creative-director-8f0f24` | `a35bd3e` | `0 / 1` | `?? .agents/`؛ `git diff a35bd3e..b13690e -- .claude/skills/` **فارغ تماماً** | 2.6 MB | **تنظيف آمن بعد التأكد** (نسخة قديمة من نفس المهارة فوق `main` بدل `1020ddf`) |
| 6 | `phase-c-creative-director` | `feature/v0.2.4-dynamic-creative-director` | `fcad50a` | `0 / 23` | **DIRTY (كود فريد غير محفوظ!):** تعديل `captions/engine.py`, `core/pipeline.py`, `render/treatment_preview.py` + **3 ملفات Python غير متتبعة** (`captions/overrides.py`, `review/caption_review.py`, `review/scene_frames.py` بإجمالي ~21.5 KB) + تعديل ثنائي لملفي PDF | 3.2 MB | **أرشفة إلزامية أولاً** (patch + archive) ثم تنظيف؛ الـ Commit `fcad50a` نفسه مدمج في `b13690e` |
| 7 | `phase-b-multistate` | `feature/v0.2.4-multistate-animated-explainer` | `1dd6e04` | `0 / 13` | `M docs/video-edit-agent-user-guide*.pdf` (فارق 1-2 بايت فقط، أثر checkout قديم) | 2.8 MB | **تنظيف آمن** (سلف مدمج في `b13690e`) |
| 8 | `architecture-rebuild-audit-0c9e66` | `feature/v0.2.4-reference-driven-advanced-shots` | `3ccb6da` | `0 / 10` | `M docs/video-edit-agent-user-guide*.pdf` + مجلد `.runtime/` ضخم + `scratch/` (سكربتات ولقطات تجارب سابقة) | **2,450.6 MB** | **أرشفة `scratch/` اختيارياً** ثم تنظيف (يوفّر ~2.45 GB؛ السلف مدمج في `b13690e`) |
| 9 | `baseline-recovery-milestone-220a7d` | `release/0.2.3-baseline-recovery` | `ffc02ac` | `34 / 31` | `M docs/video-edit-agent-user-guide*.pdf` + `.venv/` + `edit/` + `scratch/` | **1,268.5 MB** | **تنظيف الـ worktree بعد حفظ حزمة `git bundle` للفرع** (فرع ما قبل تنظيف البيانات العامة لـ v0.2.3؛ يوفّر ~1.27 GB) |
| 10 | `experiment-c-semantic-direction-e167f5` | `claude/experiment-c-semantic-direction-e167f5` | `e9ae0f1` | `0 / 0` | `CLEAN` | 2.2 MB | **تنظيف آمن فوري** (مطابق لـ `main`) |
| 11 | `gifted-rubin-5d92b1` | *(detached)* | `e9ae0f1` | `0 / 0` | `CLEAN` | 2.2 MB | **تنظيف آمن فوري** (مطابق لـ `main`) |
| 12 | `pharmacy-video-camera-transition-c8558e` | `claude/pharmacy-video-camera-transition-c8558e` | `e9ae0f1` | `0 / 0` | `CLEAN` | 2.2 MB | **تنظيف آمن فوري** (مطابق لـ `main`) |
| 13 | `v0-2-2-arabic-ux-guide-6fee08` | `claude/creative-director-dynamic-builder-a6e02c` | `e9ae0f1` | `0 / 0` | `CLEAN` | 4.6 MB | **تنظيف آمن فوري** (مطابق لـ `main`) |
| 14 | `v0-2-3-product-ux-e0e25f` | `claude/multistate-animated-explainer-aea56d` | `e9ae0f1` | `0 / 0` | `CLEAN` + مجلد `.runtime/` ضخم مهمل | **1,104.8 MB** | **تنظيف آمن فوري** (مطابق لـ `main`؛ يوفّر ~1.1 GB) |
| — | `scratchpad_dummy` *(غير مسجل في git worktree)* | — | — | — | مجلد يتيم فارغ تماماً | 0 MB | **تنظيف آمن فوري** |
| — | `transplant-creative-director-skill-edc744` *(غير مسجل في git worktree)* | — | — | — | مجلد يتيم فارغ تماماً | 0 MB | **تنظيف آمن فوري** |

### 1.3 الفروع المحلية غير المدمجة في `b13690e` (`git branch --no-merged b13690e`)

لا توجد سوى **3 فروع فقط** غير مدمجة في `b13690e`:
1. `backup/pre-public-v0.2.3-local` (`fd00204`) — نسخة احتياطية محلية قبل إزالة المعرفات الخاصة بالعملاء في `v0.2.3`. **التوصية:** الاحتفاظ بها كـ `git bundle` في مجلد أرشيف محلي (خارج الـ push العام) إذا رغب صاحب المشروع في بقاء السجل.
2. `release/0.2.3-baseline-recovery` (`ffc02ac`) — سلف `fd00204` قبل عملية التنظيف العام (تم دمجه وتعديله في `0e7beee` → `e9ae0f1`). **التوصية:** نفس المعاملة (bundle محلي ثم إزالة الـ worktree ذي الـ 1.27 GB).
3. `claude/adaptive-visual-creative-director-8f0f24` (`a35bd3e`) — فرع اختبار مبكر للمهارة فوق `main`. تم التحقق بالـ diff أن ملفات المهارة فيه **مطابقة 100%** لـ `b13690e` (فارق التوجيه والاختبار لصالح `b13690e` الأحدث). **التوصية:** آمن للحذف بعد تأكيد بقاء `b13690e`.

> **إجمالي المساحة المستردة بأمان بعد التنظيف:** حوالي **4.86 GB** (معظمها في `.runtime/` و `.venv/` داخل 3 worktrees قديمة)، بدون فقدان أي سطر كود واحد.

---

## المحور 2: مصفوفة تقييم الفجوات (Capability Gap Assessment — §14.6 من `VISION.md`)

الجدول التالي مبني على فحص الكود الفعلي في `cd-skill-on-simplified` (`b13690e`) مقابل فجوات تجربة **Video 5** الموثقة في [`docs/VISION.md`](VISION.md#L41-L49) و [`§14`](VISION.md#L155-L209):

| Capability | Evidence from Video 5 / repo | Existing implementation | Actual gap | Improvement inside current stack | Proposed external library (if any) | Cost/license/maintenance | Acceptance evidence | Decision (USE EXISTING / IMPROVE / OPTIONAL / DEFER) |
|---|---|---|---|---|---|---|---|---|
| **Motion** | في Video 5 ظهرت الكلمات والأشكال بحركة متكررة/جامدة (bubbles/shapes) رغم تعديل المشهد؛ وفي المستودع `guidance/02_remotion.md` 62 سطراً فقط ولا توجد مهارة Remotion مملوكة/مضمونة التحميل داخل الـ repo أو `.claude/skills/`. | `creative_motion/template/` (`remotion ^4.0.190`, `react ^18.3.1`)، `guidance/01_principles.md:27-35` (قواعد عامة للـ stagger/easing)، `guidance/02_remotion.md:16-17` (`useCurrentFrame`/`interpolate`/`spring`)، و `motion/remotion/template/` (12 مكوّن legacy ثابت)، و `advanced/renderers/hyperframes_renderer.py` (legacy GSAP). | غياب عقد تنفيذ Remotion كامل ومضمون التحميل (Guaranteed Execution Knowledge — D08) يغطي timing curves، anticipation، overshoot، velocity، stagger، entrance/build/hold/exit، وتركيب الـ Sequences والـ Arabic RTL؛ مع اعتماد التوجيهات على "Motion Graphics / Remotion skill" غير مثبتة في `.claude/skills/`. | بناء/تضمين عقد تنفيذ Remotion كامل داخل `creative_motion/` بعد مراجعة التراخيص (أو صياغته مستقلاً داخل المنتج)، وربط كل Beat في `production_brief.md` بدورة حركة صريحة (entrance/build/hold/exit + easing/anticipation) والتحقق من تحميل المعرفة قبل كتابة TSX. | مراجعة **LottieFiles `motion-design-skill`** كمرجع مبادئ ناقصة فقط (دون تثبيتها كمهارة ثانية متداخلة)؛ **عدم إضافة GSAP أو ai-kit**. | **0 تكلفة تشغيل**؛ مراجعة ترخيص إلزامية قبل اقتباس أي نص مرجعي؛ صيانة منخفضة (ملفات Markdown مملوكة داخل الحزمة ومختبرة بعقد). | معاينة Remotion Studio + مقاطع MP4 قصيرة لمشروع جديد تُظهر تنوع timing/easing وتزامناً مع الكلمات المنطوقة بدون حركة آلية متكررة، واجتياز مراجعة بشرية (D12). | **IMPROVE** |
| **Compositing** | في Video 5 تحوّل «المتحدث ثابت والعالم خلفه يتغير» إلى استبدال كامل للخلفية ولصق Cutout للمتحدث فظهر مصطنعاً بلا عمق أو اندماج ضوئي/حافي، وفشل ترقيع مشهد واحد في إصلاح الدمج. | `creative_motion/tools.py:129-179` (`make_matte` → VP9 `yuva420p` WebM بعرض افتراضي `1080px` مع cache)، `subject/compositor.py:214-311` (`render_subject_cutout`), `subject/segment.py:18` (MediaPipe selfie segmenter بمعدل `6.0 fps`), `subject/refine.py:40-235` (`r2`: تنعيم زمني 3-tap + colour-evidence band + outward Gaussian feather). | 1) عدم وجود قواعد/أنماط تنفيذ لـ *environment invasion* مقابل *background replacement*، أو معالجة الحواف والإضاءة والـ contact shadow والشفافية والـ parallax داخل Remotion. 2) عيّنة الـ `6.0 fps` مع الاستكمال الخطي قد تسبب انزلاقاً على الحواف في الحركة السريعة، ولا يوجد فحص لقطات حركة إلزامي لجودة الـ matte قبل اعتماد المشهد. | تطوير مسار الـ Compositing القائم: إضافة تعليمات ومعايير layering/depth/opacity/color-light matching/contact cues داخل عقد Remotion و `production_brief.md`، وإضافة فحص بصري لعيّنات حواف الـ matte في الحركة (مع إتاحة رفع `sample_fps` أو `width` عند الحاجة دون كسر التوافق)، ومنع اعتبار background replacement حلاً افتراضياً. | **لا توجد مكتبة خارجية مقترحة حالياً** (تأجيل React Postprocessing / Blender / 3D physics). | **0 تكلفة إضافية** (تعتمد على MediaPipe + OpenCV + FFmpeg + Remotion المثبتة فعلاً)؛ قد تزيد زمن حساب الـ matte فقط عند اختيار دقة أعلى لقطات محددة. | لقطات حركة (contact sheets + MP4) على فيديو جديد تُثبت ثبات البيئة الأصلية عند ملاءمتها للمرجع، نظافة حواف الشعر والكتف بلا هالة مصطنعة، واندماج العناصر داخل العمق البصري بمراجعة بشرية. | **IMPROVE** |
| **Assets** | في Brand A Video 2 أُنتجت 11 قطعة cutouts و texture ووظفت بقوة؛ بينما في Video 5 لم تتحول احتياجات الـ Treatment إلى مهام أصول فعلية فاختُزل التنفيذ إلى نصوص وأشكال عامة. بالكود: `creative_motion/*.py` لا يستورد `providers/gemini_client.py` ولا `broll/` إطلاقاً (0 مراجع). | `creative_motion/workspace.py:174-279` يجهّز فقط ملفات المستخدم والبراند والريفرنس الموجودة؛ `tools.py:288-293` يفحص وجود `staticFile()` فقط؛ `providers/gemini_client.py` (`generate_image`, `generate_video`) و `broll/` موجودان في المسار القديم فقط وغير متصلين بـ `--scope creative`. | غياب **Asset Router** عملي وغياب **Asset Manifest** محفوظ (`required/optional`, نوع الاستخدام، أبعاد/قص، مصدر/provider، ترخيص، حالة `sourced/generated/unresolved`، والبديل المقبول)، وعدم ربط توليد الصور الاختياري (Gemini) ببوابة الموافقة البشرية في المسار الإبداعي (علماً بأن `asset-planning.md:27-28` يشير خطأً لـ `edit-plan review` القديم). | تنفيذ Asset Router + `edit/creative/asset_manifest.json` بسلم الأولوية المعتمد (D07): User → Brand → Source Frames/Extracted → Local Mattes/Cutouts → Remotion/Vector → Optional Gemini (بمفتاح وموافقة صريحة) → Optional Manual/External؛ ومنع إسقاط فكرة غنية إلى Generic Shapes صمتاً عند نقص أصل (يسجل `unresolved` وبديله الصريح). | **Gemini API (`google-genai`)** موجود اختيارياً في الكود (`OPTIONAL`)؛ **Higgsfield** يبقى `OPTIONAL / Manual` في V1. | **0 تكلفة في المسار المحلي**؛ تكلفة Gemini حسب الطلب فقط عند توفر `GEMINI_API_KEY` وموافقة بشرية؛ Higgsfield بلا دمج برمجي/صيانة في V1. | اختبارات عقود تثبت بناء `asset_manifest.json`، وتدهور سلس عند غياب `GEMINI_API_KEY`، ورفض التوليد بدون موافقة؛ ومراجعة بشرية لفيديو جديد تثبت وجود وفحص كل Asset منسوب للمشاهد. | **IMPLEMENT** *(تندرج ضمن `IMPROVE` في البنية الحالية + `OPTIONAL` للمزودات السحابية)* |
| **Reference Fidelity** | في Video 5 التقطت المسودة الأولى قشور المرجع فقط (كلمات وفقاعات) وفقدت قاعدته الجوهرية (*environment invasion*). بالكود: `workspace.py:204-210` يستخرج **6 إطارات فقط** لكل فيديو مرجعي، و `tools.py:274-281` يتحقق فقط من وجود الكلمات `"USE"`, `"ADAPT"`, `"DO NOT USE"` في `brief.md`! | `creative_motion/frames.py:30-89` (6 إطارات موزعة بالتساوي + contact sheet)، `creative_motion/workspace.py:184-214` (نسخ المراجع)، `tools.py:271-281` (تحذير lint نصي بسيط)، `providers/gemini_client.py:46-65` (`analyze_video_segment` غير موصول بـ `creative_motion`). | 1) تحليل المرجع ضمني في ذاكرة النموذج وليس **Artifact محفوظ** (`reference_analysis.json/.md`). 2) غياب **Production Brief Compiler** (`brief.md` → `production_brief.md`) الذي يحوّل القواعد المرجعية إلى مواصفات per-beat قابلة للتنفيذ. 3) غياب مقارنة تنفيذية per-beat بين keyframes/MP4 الناتجة والهدف المرجعي. | 1) إنشاء مخرج دائم `edit/creative/reference_analysis.json` (أو Markdown منظم) عبر Gemini اختيارياً أو Claude + إطارات مستخرجة كـ Fallback محلي (D05/D06). 2) بناء مرحلة إلزامية `Production Brief Compiler` تنتج `edit/creative/production_brief.md` لكل Beat (توقيت، معنى، وسيط، تكوين، معاملة متحدث، أصول، عمق/شفافية، حركة، صوت، shortcuts مرفوضة، ومعايير قبول — D04). 3) ربط `studio lint` وعقد QA بالتحقق من وجود هذه المخرجات ومقارنة keyframes بعد الرندر. | **Gemini Vision (`analyze_video_segment`)** كتحسين اختياري فقط (`OPTIONAL`) مع Fallback محلي كامل عبر Claude + `frames.py`. | **0 تكلفة إجبارية**؛ استخدام Gemini فقط عند وجود مفتاح وموافقة؛ صيانة منخفضة (قوالب عقد ومخرجات نصية/JSON داخل `creative_motion/`). | اختبارات تحقق من حفظ `reference_analysis` وتسجيل provider/fallback، واكتمال حقول `production_brief.md` لكل Beat؛ واختبار مشروع جديد يثبت التزام التنفيذ بقواعد المرجع دون استنساخ حرفي أو قوالب جامدة. | **IMPLEMENT** *(تندرج ضمن `IMPROVE` على المسار الحالي + `OPTIONAL` لـ Gemini)* |
| **Sound** | في Video 5 وباقي المسار الإبداعي الحديث غاب تخطيط الصوت والـ SFX المتزامن؛ بينما في الكود يوجد نظام `sound/` كامل للمسار القديم لكن `assets/sfx/registry.json` **فارغ تماماً (`{"assets": []}`)**، و `creative_motion/*.py` لا يستورد `sound/` إطلاقاً، و `guidance/02_remotion.md:27` يمنع إضافة الصوت ما لم يُطلب! | `creative_motion/audio_check.py:90-126` (يفحص فقط وجود مسار صوتي وطوله مقابل الفيديو)، و `sound/{intent,mix,planner,profile,registry,resolver}.py` (قواعد حماية الصوت `-12 dB headroom` و `sfx_filter` لـ FFmpeg لكن للمسار القديم فقط مع سجل SFX فارغ). | 1) تعارض صريح بين مهارة Creative Director (التي تخطط الصوت) و `02_remotion.md:27` (الذي يمنعه). 2) لا يوجد ربط لنقاط تزامن الصوت/الصمت/الـ accents داخل `production_brief.md` ولا آلية إدراج SFX محلية مرخصة أو أصول صوت المستخدم/البراند داخل Remotion `<Audio>` مع الحفاظ على أولوية وضوح الكلام. | توحيد سياسة الصوت (تخطيط الصمت والـ accents والـ SFX المحدودة بالتوازي مع المشاهد في `production_brief.md` مع أولوية voice clarity)، وإتاحة تمرير أصول صوت المستخدم/البراند أو حزمة SFX محلية مرخصة إلى `workspace/public/sfx/` مع تحقق مستويات الصوت (`voice > music > sfx`) وبقاء الصمت قراراً مشروعاً. | **Openverse Audio API** (`https://api.openverse.org/v1/`) كمرشح مستقبلي اختياري فقط بعد التحقق من الخدمة وشروط ترخيص كل عنصر على حدة. | **0 تكلفة في المسار المحلي**؛ Openverse يتطلب طبقة تحقق ترخيص (CC-BY/CC0) وإسناد وعدم افتراض الصلاحية التجارية المطلقة. | توثيق sound cues / silence cues في `production_brief.md`، وفحص `audio_check` + الاستماع البشري في Remotion Studio للتأكد من وضوح الصوت وتزامن الـ accents بلا إزعاج أو whoosh مكرر. | **IMPROVE** *(و Openverse: **OPTIONAL**)* |
| **External Motion / 3D Stack** *(مرجع §14.6 و D11)* | ذُكرت أدوات خارجية في Source D («10 أدوات موشن») لكن لم يثبت في Video 5 أن سبب الفشل هو نقص مكتبات 3D/فيزياء بل فجوة التحليل والـ Brief والـ Assets والـ Compositing والـ Remotion execution. | `creative_motion/` يعتمد على Remotion 4 + React 18 فقط؛ `advanced/renderers/hyperframes_renderer.py` يستخدم GSAP محلياً في المسار القديم `--scope legacy` فقط. | لا توجد فجوة مثبتة تستدعي استبدال Remotion أو إضافة محركات 3D/فيزياء أو Postprocessing قبل استنفاد التحسينات داخل Stack الحالي (D11). | الاستمرار على Remotion native + CSS/SVG/Canvas/WebGL المدمج عند اللزوم فقط، وعدم إضافة أي مكتبة دون اختبار فجوة صريح. | **GSAP (في creative path)، ai-kit، Blender، React Three Rapier، React Postprocessing** | تكلفة دمج وصيانة عالية، تضخم `node_modules`، وزيادة احتمالية تعارض الـ determinism في الرندر بدون عائد مثبت. | يُعاد تقييم أي أداة منها فقط إذا فشل اختبار المشروع الجديد بعد الـ Consolidation في فجوة تنفيذية محددة يثبت عجز Stack الحالي عنها. | **DEFER** |

---

## المحور 3: تضارب وتكرار التعليمات (ملف بملف وسطر بسطر)

تم فحص الطبقات الثلاث بالكامل في `cd-skill-on-simplified` (`b13690e`) بالإضافة إلى المهارات المثبتة على الجهاز:
- **طبقة Creative Director (WHAT/WHY):** `.claude/skills/adaptive-visual-creative-director/SKILL.md` و 7 ملفات في `references/`.
- **طبقة Remotion / Execution (HOW):** `src/video_edit_agent/creative_motion/guidance/{01_principles,02_remotion,03_brief_and_qa}.md` + القالب المولّد `workspace/INSTRUCTIONS.md` في `workspace.py:290-390` + المهارات الخارجية على الجهاز.
- **طبقة Repo Rules (Runtime / State / Review / Approval):** `agent/core_instructions.md` + `agent/adapters/claude.md` + `SKILL.md` (الجذر).

### 3.1 تضاربات مباشرة (Direct Conflicts) يجب حسمها قبل التطوير المعماري

| # | نوع التعارض | المصدر الأول (الملف:الأسطر) | المصدر الثاني (الملف:الأسطر) | الوصف الدقيق والأثر التشغيلي |
|---|---|---|---|---|
| **C1** | **تعارض المسار الإبداعي: Phase C HyperFrames/GSAP مقابل Pass 2 Direct Remotion** | `agent/adapters/claude.md:24-41` (*"A normal `videoedit edit` runs the Creative Director pass automatically... `<edit>/review/creative/requests/propose_*.json`... write a `SceneSubmission` (HyperFrames HTML)... local `gsap.min.js`, `window.__timelines`... `videoedit creative run`"*) | `agent/core_instructions.md:83-105` (الطلبات الجراحية لا تشغّل Creative Director أبداً) و `agent/core_instructions.md:246-297` (`--scope creative` يستخدم Remotion TSX المباشر و `videoedit studio`؛ ولا يُخلط مع `--scope legacy`) | أخطر تعارض في تعليمات Claude Code: ملف الـ Adapter يحوّل الوكيل فعلياً إلى مسار HyperFrames/GSAP القديم عند أي `videoedit edit` عادي، مما يناقض `D03` و Pass 1/2. |
| **C2** | **تعارض نظامَي مراجعة في نفس الملف + ربط خاطئ لتوليد الأصول** | `agent/core_instructions.md:107-174` (نظام قديم: `videoedit review-chat`, `review-plan`, `review/edit_plan.json`, `broll_editorial.json`, `review-approve`, `review-copy`) و `.claude/skills/adaptive-visual-creative-director/references/asset-planning.md:27-28` (*"explicit approval per the existing edit-plan review"*) | `agent/core_instructions.md:299-380` (نظام Pass 3/4 للمسار الإبداعي: `review summary`, `moment present|approve --user-quote`, `caption present|approve|revise`, `full-review allow|render|present|approve`) و `creative_motion/review.py` | ملف `core_instructions.md` يعرض نظامَي مراجعة متوازيين دون توضيح أن أسطر `107-174` تخص المسار القديم (`--scope legacy`)؛ والأسوأ أن `asset-planning.md:27-28` يحيل موافقة توليد الأصول في المسار الإبداعي إلى `edit-plan review` غير الموجود في مسار `creative_motion/`! |
| **C3** | **تعارض سياسة الصوت (Sound/SFX)** | `.claude/skills/adaptive-visual-creative-director/SKILL.md:80-81` (*"Sound is part of editing. Speech rhythm, emphasis, silence, music, impacts"*) و `references/sound-and-rhythm.md:1-35` (يخطط Sound-driven / impacts / music) | `src/video_edit_agent/creative_motion/guidance/02_remotion.md:27` (*"Keep the original audio. Do not add sound unless the request asks for it."*) و `agent/core_instructions.md:201` (*"Deferred, not implemented as automatic default behavior: SFX..."*) | الـ Creative Director يُخطط للـ impacts والإيقاع الصوتي، بينما إرشاد التنفيذ `02_remotion.md:27` يمنع إضافة أي صوت ما لم يطلبه المستخدم صراحةً — مما يُفقد المشاهد تزامنها الصوتي (مخالفة §14.5 و D13). |
| **C4** | **مهارة Remotion المشار إليها مفقودة محلياً + تعارض المهارات الخارجية على الجهاز** | `SKILL.md:38,130`, `treatment-output.md:60`, `core_instructions.md:257`, `claude.md:20-21` (تأمر بتحميل *"Motion Graphics / Remotion skill"* بعد الـ Treatment) | 1) لا توجد أي مهارة Remotion في `.claude/skills/` ولا داخل المستودع سوى 62 سطراً في `02_remotion.md`. 2) النسخة الوحيدة من `remotion-best-practices` موجودة فقط في `~/.codex/plugins/cache/.../remotion-best-practices/SKILL.md` وتنص في `:15-19,40-46,69-70,77-79` على إنشاء مشروع جديد وتشغيل `npx remotion studio` فوراً قبل البناء واستخدام `npx remotion render` و `remotion-captions` — وكل ذلك يناقض بوابات الـ Repo (`core_instructions.md:289,328-332,358-380`). 3) في `~/.claude/skills/video-ad-editor/SKILL.md:1-44` توجد مهارة خارجية منافسة بنفس كلمات التفعيل العربية وتفرض محرك Puppeteer/Canvas! | الحلقة التنفيذية (`HOW`) في السلسلة (`CD → Remotion Skill → Repo`) مكسورة فعلياً على بيئة Claude Code، وإذا تم تحميل مهارة Remotion العامة فستكسر قواعد الـ shared runtime و `studio review` و `full-review` و `captions.json`! |
| **C5** | **تعارض آلية تثبيت Remotion (مشروع بمشروع مقابل Shared Runtime)** | `agent/core_instructions.md:410-411` (*"Remotion (installed per project, once, with approval)"*) و `guidance/02_remotion.md:55-56` (*"installs workspace dependencies"*) | `agent/core_instructions.md:290-292` (*"installs Remotion ONCE per toolchain version under the shared data root (`videoedit data-root`), linked into each project"*) و `creative_motion/shared_remotion.py:1-13` | تناقض وصفي قد يربك الوكيل والمستخدم حول ما إذا كان كل مشروع سيُنزّل 400MB مجدداً أم سيرتبط بالـ Shared Runtime. |
| **C6** | **تعارض ترتيب التفريغ الصوتي (Local-first مقابل Cloud-first)** | `agent/core_instructions.md:181-182` (*"fallback chain (Gemini → ElevenLabs → local Faster-Whisper...)"*) | `agent/core_instructions.md:100` (*"They use local ASR first (a cloud key alone does not select a cloud provider)"*) و `VISION.md` §7 (`Local faster-whisper` افتراضياً) | خريطة المعمارية في `core_instructions.md:181-182` ما زالت تعكس الترتيب القديم قبل Pass 1 (الذي جعل local ASR هو الافتراضي). |
| **C7** | **تعارض صيغة قيمة `ASK_USER` وقواعد النسخ من المرجع** | 1) `SKILL.md:123` و `treatment-output.md:20` (واختبار `test_adaptive_creative_director_skill.py:61`) تكتب **`ASK USER`** بمسافة.<br>2) `guidance/03_brief_and_qa.md:162` تذكر *"material taken from the references"*. | 1) `03_brief_and_qa.md:53`, `core_instructions.md:364`, `workspace.py:363`, `creative_motion/review.py:40` تفرض **`ASK_USER`** بشرطة سفلية.<br>2) `guidance/01_principles.md:16` تنص *"Do not copy their content, text or logos"*. | عدم اتساق رمزي في قيمة حالة الكابشن، وتناقض لفظي حول أخذ مواد مباشرة من المرجع (مخاطر حقوق/انتحال بصري) مقابل استلهام لغته فقط. |
| **C8** | **انفصال نقطة الدخول في `workspace/INSTRUCTIONS.md`** | `src/video_edit_agent/creative_motion/workspace.py:296-299, 357-358` (*"read `guidance/` first... see `guidance/03_brief_and_qa.md`"*) | `agent/core_instructions.md:252-256` و `agent/adapters/claude.md:19-22` (تأمر بتحميل `.claude/skills/adaptive-visual-creative-director/` أولاً كمرجع WHAT/WHY) | الملف المولّد `workspace/INSTRUCTIONS.md` **لا يذكر مهارة Creative Director أصلاً** ويوجه النموذج مباشرة إلى `guidance/03_brief_and_qa.md` المكررة، مما يخلق مسارَين متوازيين للتفكير الإبداعي! |

### 3.2 خريطة التكرار (Duplication Matrix — WHAT/WHY مكررة داخل `creative_motion/guidance/`)

كل البنود التالية مكررة حالياً في **مكانين أو ثلاثة** (مهارة Creative Director + `creative_motion/guidance/` + `workspace.py` / `core_instructions.md`)، مما يخالف قرار `D03` («مالك واحد لكل مرحلة»):

| الموضوع | موقعه الصحيح (Owner حسب D03) | مواضع التكرار في الملفات الأخرى (ملف:أسطر) |
|---|---|---|
| منهجية الفهم لكل Beat (المعنى قبل الحركة، عدم التصميم لكل جملة) | `adaptive-visual-creative-director/SKILL.md:59-61` و `references/creative-method.md:6-23` | `guidance/01_principles.md:11-13,54-55` + `guidance/03_brief_and_qa.md:15-22` |
| تحليل المرجع (قائمة الخصائص البصرية + `USE / ADAPT / DO NOT USE` + `Contradiction Audit`) | `SKILL.md:62-65,121-122` و `references/reference-analysis.md:6-60` | `guidance/03_brief_and_qa.md:24-49` + `workspace.py:357-364` + `core_instructions.md:367-368` |
| قرار الكابشن (`INCLUDE / EXCLUDE / ASK_USER`) | الحالة/البوابة في Repo (`core_instructions.md:364-366`) والقرار الإبداعي في `SKILL.md:123` + `treatment-output.md:19-20` | `guidance/03_brief_and_qa.md:51-60` + `workspace.py:363` |
| نظام معاملة المتحدث، Rests & Rewards، Color Roles، Material Language | `references/creative-method.md:25-45` + `treatment-output.md:22-30` | `guidance/01_principles.md:47-49,56-59` + `guidance/03_brief_and_qa.md:62-95` |
| بنية Timeline Storyboard وحقول كل Beat | `references/treatment-output.md:31-48` | `guidance/03_brief_and_qa.md:97-126` |
| اختبار الذوق والمراجعة الذاتية + Stronger-Idea Gate (رفض label/chip/box/count/question mark) | `SKILL.md:73-75,92-116` + `references/taste-and-quality.md:5-43` | `guidance/03_brief_and_qa.md:128-156` + `workspace.py:366-368` + `core_instructions.md:368-369` |
| تخطيط الأصول قبل التنفيذ | `SKILL.md:76-79` + `references/asset-planning.md:1-31` | `guidance/03_brief_and_qa.md:158-164` + `workspace.py:369` |
| بوابات الموافقة البشرية (`Model QA ≠ User Approval`, `STOP`, `--user-quote`) | Repo Rules (`core_instructions.md:343-380`, `claude.md:47-49`) | مكررة بإسهاب في `SKILL.md:82-83,133-138` + `taste-and-quality.md:43` + `treatment-output.md:64-66` + `guidance/03_brief_and_qa.md:206-213` + `workspace.py:375-377` |
| نسخة مهارة مكررة كاملة على القرص | `.claude/skills/adaptive-visual-creative-director/` (متتبعة بـ Git) | `.agents/skills/adaptive-visual-creative-director/` (غير متتبعة، 8 ملفات مطابقة 100% بالـ SHA-256 في 3 worktrees) |

> **تنبيه تقني مهم قبل إزالة التكرار (Test Coupling):**
> الاختبارات الآلية الحالية مرتبطة حرفياً بعبارات داخل `guidance/03_brief_and_qa.md` و `guidance/01_principles.md`:
> - `tests/test_pass23_art_direction.py:19-47` تفحص وجود `subject treatment system`, `reference move -> semantic purpose`, `rests and rewards`, `color roles`, `material and motion language`, `text fit` داخل `guidance/*.md`.
> - `tests/test_rc_recovery.py:182-188` تفحص وجود `USE`, `ADAPT`, `DO NOT USE`, `contradiction check`, `label, a chip, a box`, `stronger semantic alternative`, `ASK_USER` داخل `guidance/03_brief_and_qa.md`.
> - `tests/test_creative_motion.py:164-175` تفحص وجود الملفات الثلاثة `01_principles.md`, `02_remotion.md`, `03_brief_and_qa.md`.
> لذلك يجب تحديث هذه الاختبارات في نفس الـ Commit الذي يفصل ملكية `WHAT/WHY` عن `HOW`.

---

## المحور 4: خطة التنظيف الآمنة (فصل Commits التنظيف عن Commits التطوير المعماري)

وفق قرار **`D10`** وقسم **§9** من `VISION.md`: **لا تعديل على Video 5، لا حذف لـ HyperFrames/Legacy قبل إثبات عدم الحاجة، وحماية كاملة للـ baseline قبل أي تعديل.**

### المرحلة 0: تجميد وحماية الـ Baseline والأرشفة (بدون أي حذف أو Commit)

1. **إنشاء مجلد أرشيف محلي خارج المستودع** (مثلاً `D:\Projects\_archives\video-edit-agent-2026-12-07\`):
   - **أرشفة عمل `phase-c-creative-director` غير المحفوظ (حرج):**
     - حفظ `git -C .claude/worktrees/phase-c-creative-director diff -- src/ > phase-c-wip.patch`.
     - نسخ الملفات الثلاثة غير المتتبعة (`captions/overrides.py`, `review/caption_review.py`, `review/scene_frames.py`) إلى مجلد الأرشيف.
   - **أرشفة `case-study-linkedin.ar.md`** من `.claude/worktrees/cd-skill-on-simplified/` (نسخها للأرشيف؛ مع التحقق أنها محفوظة خارجه).
   - **أرشفة الفروع غير المدمجة التاريخية** كحزمة قابلة للاسترجاع:
     - `git bundle create pre-public-v023-backup.bundle backup/pre-public-v0.2.3-local release/0.2.3-baseline-recovery`
   - **أرشفة اختيارية لـ `architecture-rebuild-audit-0c9e66/scratch/`** (إن كانت لقطات التجارب السابقة مطلوبة مرجعياً).
2. **تثبيت نقطة استرجاع للـ Canonical Baseline:**
   - إنشاء Tag محلي خفيف على الـ baseline الحالي: `git tag baseline/pre-consolidation-b13690e b13690e`.

### المرحلة 1: تنظيف الـ Worktrees والملفات غير المتتبعة محلياً (عمليات مساحة عمل فقط — 0 Commits)

1. إزالة المجلدين اليتيمين الفارغين غير المسجلين:
   - `.claude/worktrees/scratchpad_dummy`
   - `.claude/worktrees/transplant-creative-director-skill-edc744`
2. إزالة النسخ المكررة غير المتتبعة `.agents/` داخل `cd-skill-on-simplified` (بعد التحقق السابق من تطابقها 8/8 بالـ SHA-256 مع `.claude/skills/adaptive-visual-creative-director/`).
3. إزالة الـ Worktrees النظيفة المطابقة لـ `main` (`e9ae0f1`) عبر `git worktree remove`:
   - `experiment-c-semantic-direction-e167f5`
   - `gifted-rubin-5d92b1`
   - `pharmacy-video-camera-transition-c8558e`
   - `v0-2-2-arabic-ux-guide-6fee08`
   - `v0-2-3-product-ux-e0e25f` *(يوفّر ~1.10 GB)*
4. إزالة الـ Worktrees التي صارت أسلافاً مدمجة بالكامل في `b13690e` (بعد إتمام المرحلة 0):
   - `creative-acceptance-test-8bd642` (نفس `b13690e`)
   - `video-edit-agent-simplify-81fe81` (`1020ddf`)
   - `adaptive-visual-creative-director-8f0f24` (`a35bd3e` — نسخة مطابقة للمهارة)
   - `phase-b-multistate` (`1dd6e04` — بعد تجاهل فرق الـ PDF الثنائي)
   - `architecture-rebuild-audit-0c9e66` (`3ccb6da` — يوفّر ~2.45 GB)
   - `phase-c-creative-director` (`fcad50a` — **فقط بعد تأكيد أرشفة المرحلة 0**)
   - `baseline-recovery-milestone-220a7d` (`ffc02ac` — **فقط بعد تأكيد الـ bundle في المرحلة 0**؛ يوفّر ~1.27 GB)
5. تشغيل `git worktree prune` وحذف الفروع المحلية الفائضة المدمجة فقط (الإبقاء على `main` و `claude/adaptive-visual-creative-director-on-simplified-baseline`).
6. إنشاء **worktree تطوير مخصص جديد** انطلاقاً من `b13690e`:
   - مثلاً: `git worktree add -b consolidation/v1 .claude/worktrees/consolidation-v1 b13690e`
   - يبقى `cd-skill-on-simplified` نظيفاً ومحفوظاً كـ Baseline مرجعي قابل للرجوع إليه في أي لحظة.

### المرحلة 2: سلسلة Commits تنظيف المستودع وتوحيد التعليمات (Hygiene-Only Commits)

> **قاعدة صارمة:** لا تحتوي هذه الـ Commits على أي ميزة معمارية جديدة (لا Compiler ولا Asset Router ولا Reference Analysis)، حتى يكون أي Regression قابلاً للعزل فوراً بـ `git bisect`.

| الترتيب | نوع وعنوان الـ Commit المقترح | النطاق الدقيق (Files) | بوابة التحقق |
|---|---|---|---|
| **H1** | `docs: add approved VISION.md and consolidation audit report` | نقل/اعتماد `docs/VISION.md` (تصحيح امتداد `.md.md`) + إضافة `docs/AUDIT_CONSOLIDATION.md` + إضافة `.agents/` إلى `.gitignore` (إن تقرر عدم تتبعها). | `git status` نظيف، `ruff`، `pytest` |
| **H2** | `docs(instructions): resolve conflicts across core_instructions, claude adapter, and skill` | 1) حصر قسم Phase C HyperFrames في `agent/adapters/claude.md:24-41` وقسم `review-chat/review-plan` في `agent/core_instructions.md:107-174` تحت وسم صريح `(--scope legacy only)`.<br>2) تصحيح `per project` → `shared data root` في `core_instructions.md:410-411`.<br>3) تصحيح ترتيب ASR في `core_instructions.md:181-182` ليعكس `local-first`.<br>4) توحيد `ASK_USER` في `SKILL.md:123` و `treatment-output.md:20` و `test_adaptive_creative_director_skill.py:61`.<br>5) حل تعارض الصوت في `02_remotion.md:27` وتعارض `material taken from references` في `03_brief_and_qa.md:162` وإحالة `asset-planning.md:27-28`. | `ruff` + `pytest tests/test_adaptive_creative_director_skill.py` + `pytest` كامل |
| **H3** | `refactor(guidance): separate WHAT/WHY from HOW and align workspace handoff` | تقليص التكرار في `creative_motion/guidance/{01_principles,03_brief_and_qa}.md` بحيث تبقى المهارة `.claude/skills/adaptive-visual-creative-director/` هي المالك الوحيد لـ WHAT/WHY وتبقى `guidance/` مخصصة لقواعد التنفيذ/الـ workspace/QA/Review-safety، وتحديث `workspace.py` (`INSTRUCTIONS.md`) ليذكر ترتيب التحميل الصحيح، وتحديث الاختبارات المقترنة (`test_pass23_art_direction.py`, `test_rc_recovery.py`, `test_creative_motion.py`) في نفس الـ Commit. | `ruff` + `pytest` كامل (يجب بقاء `1600+ passed, 0 failed`) |
| **H4** *(اختياري — Hygiene)* | `fix(cli): emit runtime checkout-mismatch warning to stderr to keep --json valid` | التأكد من عدم إفساد مخرجات `videoedit check --json` عند اختلاف `cwd` عن مسار الحزمة (`test_cli_check_json_splits_basic_from_creative`). | `pytest` من داخل الـ worktree ومن خارجها |

**نقطة تفتيش (Checkpoint) قبل المرحلة 3:**
- `git log --oneline b13690e..HEAD` يُظهر Commits تنظيف صافية فقط.
- `ruff check src tests` = 0 أخطاء؛ `pytest` = 0 فشل؛ `videoedit doctor` و `videoedit providers` سليمان.
- التأكد أن مسارات `--scope legacy` و `HyperFrames` ما زالت سليمة ولم تُحذف عشوائياً (امتثالاً لـ §9 و D10).

### المرحلة 3: سلسلة Commits التطوير المعماري (Architectural Consolidation Commits)

تبدأ فقط بعد اجتياز نقطة تفتيش المرحلة 2، ويكون لكل قرار معماري Commit مستقل باختبارات العقود الخاصة به:

| الترتيب | الـ Commit المعماري المقترح | القرارات المغطاة | بوابة التحقق |
|---|---|---|---|
| **A1** | `feat(creative): add durable reference_analysis artifact with Gemini/local fallback` | **D05, D06** | اختبارات حفظ `edit/creative/reference_analysis.json/.md` + تسجيل provider وسبب الـ fallback بدون `GEMINI_API_KEY`. |
| **A2** | `feat(creative): add Production Brief Compiler (brief.md -> production_brief.md)` | **D04, D13** | اختبارات عقد تتحقق من اكتمال حقول كل Beat (توقيت، معنى، وسيط، متحدث، أصول، layering/opacity، حركة، صوت، shortcuts مرفوضة، معايير قبول) بدون فرض Style Enums. |
| **A3** | `feat(creative): add Asset Router, manifest tracking, and gated Gemini routing` | **D06, D07, D09** | اختبارات أولوية المصادر، حفظ `edit/creative/asset_manifest.json` وحالات `sourced/generated/unresolved`، ورفض التوليد السحابي بدون موافقة بشرية، واستمرار المسار عند غياب المفتاح. |
| **A4** | `feat(creative): ship complete license-reviewed Remotion execution contract and load verification` | **D03, D08, D13** | تضمين/تجهيز معرفة تنفيذ Remotion الكاملة داخل المنتج (مع مراجعة الترخيص والتوثيق في `THIRD_PARTY_NOTICES.md` إن لزم)، وفحص تهيئتها في `studio lint` و `workspace`، وتحييد أي تعارض مع المهارات الخارجية (`video-ad-editor` / `remotion-best-practices`). |
| **A5** | `feat(creative): improve compositing matte QA and sound cue integration within existing stack` | **D13** | فحوص جودة حواف الـ matte على لقطات حركة + دعم staging أصول الصوت المرخصة/المحلية داخل `workspace/public/` مع حماية voice clarity، بدون إضافة مكتبات مؤجلة (`DEFER`). |

### المرحلة 4: بوابة القبول الإبداعي (D12 — بعد إقفال Consolidation فقط)

- كتابة تقرير إقفال Consolidation وتثبيت الـ Regression Baseline (`pytest` + `ruff` + `videoedit doctor/providers`).
- إجراء تجربة على **فيديو جديد كلياً** (وليس Video 5) بطلب مستخدم طبيعي قصير، مع توثيق `reference_analysis` و `production_brief` و `asset_manifest` ولقطات المعاينة في Remotion Studio وملاحظات المراجع البشري — والفصل الصريح بين `Technical Pass` و `Creative Acceptance` (`D09`, `D12`).
