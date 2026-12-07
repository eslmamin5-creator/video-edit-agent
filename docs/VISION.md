# Video Edit Agent — Product Vision & Decision Record

## المرجع الداخلي المعتمد للرؤية والقرارات • الإصدار 1.0 • 7 ديسمبر 2026

حالة المستند: Approved vision / Reported technical baseline / Implementation pending. هذا المستند يعبّر عن القرارات التي اعتمدها صاحب المشروع، وليس شهادة بأن كل وظيفة مستهدفة تم تنفيذها أو اختبارها. عند التعارض: تُراجع حالة المستودع الفعلية، ويُحفظ الفرق بين الرؤية والأدلة والفرضيات.

# 1\. Product North Star — ما الذي نبنيه؟

نريد وكيل مونتاج يتصرف كمونتير محترف ومدير إبداعي Senior Video Editor / Creative Director، وليس محرك مؤثرات أو مجموعة Templates أو Style Enums. يتلقى فيديو خامًا \+ ريفرنسات \+ هوية براند \+ طلبًا طبيعيًا من المستخدم؛ يفهم المعنى والمرجع؛ يختار اتجاهًا إبداعيًا؛ يضع Production Brief قابلة للتنفيذ؛ يخطط للأصول وينتجها أو يختارها؛ ينفذ باستخدام Remotion؛ يجري QA؛ يعرض النتيجة في Remotion Studio؛ يحصل على موافقة الإنسان؛ ثم يصدر النسخة النهائية.

المبدأ الحاكم: Let the model think. Let the repo execute. النموذج مسؤول عن الفهم والحكم الإبداعي؛ والـRepo مسؤول عن الحالة والقيود والتشغيل والمراجعة والموافقة والإخراج. الإبداع الحر لا يلغي ضمانات التنفيذ.

معيار النجاح الأعلى: أن يحوّل طلبًا بسيطًا مثل «اعمل مونتاج احترافي بنفس روح الريفرنس وبهوية البراند» إلى فيديو له لغة بصرية مفهومة، حركة محسوبة، Assets مناسبة، Compositing متكامل، Sound Design متناسق، مع سجل قابل للمراجعة ودون افتراض موافقة المستخدم.

# 2\. تجربة الاستخدام المقصودة

المدخلات: Raw footage، ريفرنسات فيديو أو صور، Brand assets، سكربت أو Transcript إن وجد، وتعليمات المستخدم. يحدد Intent Router نطاق الطلب حتى لا يتحول قص بسيط إلى مشروع إبداعي كامل.

الطلبات الجراحية مثل «قص أول خمس ثوانٍ» لا تشغّل ASR أو Creative Director أو توليد أصول دون حاجة. الطلبات الخاصة بالتنظيف والكابشن تحافظ على النص المنطوق واللهجة. الطلبات الإبداعية فقط تدخل مسار فهم الريفرنس والتوجيه الإبداعي والتنفيذ المتكامل.

التعامل الطبيعي هو الواجهة المستهدفة: لا يُطلب من المستخدم كتابة Production Prompt بمستوى خبير. الوكيل يطوّر هذا المستوى من التعليمات بنفسه، ويعرض القرارات والنتائج القابلة للمراجعة عند نقاط الاعتماد.

تحفظ نسخة المصدر دون تغيير. تظل مراجعة الكابشن والمشاهد والنسخة الكاملة مستقلة عن رأي النموذج. لا Final Render معتمد من دون موافقة بشرية موثقة حسب قواعد النظام.

# 3\. Creative Philosophy — المعنى قبل المؤثر

المعنى أولًا: كل Beat يجب أن يؤدي غرضًا اتصاليًا أو عاطفيًا أو سرديًا. الموشن لا يُضاف لمجرد ملء الشاشة أو إظهار أن الفيديو «متمنتج». اختيار الوسيط البصري ودرجته وتوقيته يتبع النص والجمهور والبراند والريفرنس والإيقاع.

Reference-led, not style-led: المرجع هو ما يحدد العالم البصري. Collage وPaper Cutout و3D وTypography وUI وCinematic وMinimal كلها قدرات متاحة عند اللزوم، ولا واحدة منها Default أو قالب مفروض. يُستخدم المرجع لفهم التكوين ومعاملة المتحدث والبيئة والعمق والشفافية والحركة والمواد والانتقالات وكثافة العناصر والصوت؛ وليس لاستخراج ألوان وخطوط فقط.

Creative Director مسؤول عن WHAT / WHY: ما الفكرة التي يخدمها المشهد، ولماذا هذه اللغة البصرية تحديدًا؟ Remotion execution مسؤول عن HOW. لا ينبغي أن تتحول المعرفة التنفيذية إلى سلطة تفرض Taste أو شكلًا افتراضيًا يناقض الريفرنس.

تُترك مساحات هدوء بصري عند الحاجة، مع تنوع محسوب في الـvisual density والـpacing. لا نريد Keywords \+ Bubbles \+ Shapes كحل تلقائي للحديث أمام الكاميرا. ولا نطلب Collage أو 3D إلا إذا دعمه المعنى والريفرنس.

# 4\. الدروس الحاسمة من التجارب

## 4.1 التجربة الأقدم الناجحة — Brand A Video 2

طبقًا للـhandoff من المحادثات السابقة: Raw footage \+ references \+ brand \+ strong human-written production prompt \+ Motion/Remotion skill \+ autonomous asset creation \+ visual QA. النتيجة كانت أقوى بكثير من تجربة الوكيل اللاحقة. وُثّق إنتاج 11 Black-and-white cutouts وFabric texture باستخدام Higgsfield وتوظيفها في Remotion؛ مع Visual Metaphors وCompositing وSound Effects منسجمة. هذا دليل تجربة مسجلة، لا ضمان قابلية تكرار النتيجة آليًا حتى الآن.

## 4.2 Video 5 — اختبار Generalization لم ينجح

الطلب كان طبيعيًا ومختصرًا. المسودة الأولى ذهبت إلى متحدث \+ كلمات \+ أشكال وفقاعات، ولم تلتقط ثراء المرجع. بعد ملاحظة المستخدم تطور التصور إلى «المتحدث ثابت والعالم خلفه يتغير»، لكن التنفيذ استبدل الخلفية ولصق Cutout للمتحدث فظهر مصطنعًا. محاولة إصلاح مشهد واحد حسنت الوضع جزئيًا، لكنها لم تصل إلى المستوى المطلوب من الحركة والدمج والعمق والتوقيت.

درس مرجع Video 5 تحديدًا: الحفاظ على البيئة الأصلية للمتحدث وإدخال الأفكار البصرية داخلها — environment invasion، لا environment replacement. هذه ليست قاعدة عامة لكل الفيديوهات؛ هي قراءة لهذا المرجع. توقفت تجربة Video 5 بدل الاستمرار في ترقيع المشاهد.

## 4.3 الفرضية المعمارية

الفجوة الظاهرة بين Creative Treatment والتنفيذ: الـbrief.md لا يتحول إلى Production Prompt دقيقة بالقدر الكافي، ولا إلى Asset Tasks مكتملة، وقراءة مراجع Remotion التنفيذية قد تكون جزئية. فرضيتنا أن Production Brief Compiler \+ Durable Reference Analysis \+ Asset Router \+ Guaranteed Execution Knowledge ستقلل الفجوة. هذه فرضية هندسية تحتاج اختبارًا على مشروع جديد، وليست نتيجة مثبتة.

# 5\. Current State — حسب آخر تقارير Claude، غير معاد التحقق الآن

آخر Canonical state المذكورة في الـhandoff: worktree D:\\Projects\\video-edit-agent\\.claude\\worktrees\\cd-skill-on-simplified، branch claude/adaptive-visual-creative-director-on-simplified-baseline، HEAD b13690e، parent 1020ddf، status clean عند وقت التقرير، pytest: 1601 passed / 8 skipped، Ruff passed. لم يُذكر Push أو Merge أو Tag أو Release. main @ e9ae0f1 أقدم من هذا الخط.

المسار الموجود: Scope Routing، Local faster-whisper ASR، Extracted Frames/Contact Sheets، Adaptive Creative Director Skill، brief.md، Remotion TSX، فحوص فنية وVisual QA بشرية المعيار، Remotion Studio، موافقات Captions/Moments/Full Review، Final Render. يجب تأكيد كل ذلك من Repo الحالية قبل أي تعديل.

الفجوات الموثقة: Reference Analysis ضمنية وليست Durable؛ Production Brief Compiler مفقود؛ Asset/Provider Routing غير متصل بالـcreative path؛ ملفات Remotion skill المرجعية ليست Guaranteed Load؛ Guidance متكررة بين مصادر متعددة؛ Gemini Reference Understanding/Generation غير مدمجين في Creative Path؛ Higgsfield خارجي غير wired.

تنبيه حدود الدليل: أرقام دراسة الحالة الأصلية (104 commits و42,800 سطر و1,470 اختبار) ناتجة عن لقطة أخرى أو نطاق آخر محتمل. لا تُدمج مع 1601 passed دون إثبات تاريخ وCommit وأمر القياس. الاختبارات الفنية لا تثبت المستوى الإبداعي.

# 6\. Target Consolidated Pipeline — مالك واحد لكل مرحلة

User request \+ media \+ brand → Scope Router → Local ASR عند الحاجة → Reference Understanding (Gemini optional؛ Claude \+ extracted frames fallback) → Stored reference\_analysis → Adaptive Creative Director WHAT/WHY → brief.md → Production Brief Compiler → production\_brief.md → Asset Router/Manifest → Full Remotion Execution Knowledge HOW → TSX/Motion/Sound/Compositing → Visual QA → Remotion Studio → Human Approval → Final Render.

## 6.1 Durable Reference Understanding

مخرج محفوظ مثل edit/creative/reference\_analysis.json أو Markdown مكافئ، يصف لكل مرجع: composition، speaker treatment، environment behavior، material language، asset integration، occlusion/depth، masks/opacity، typography، transitions، motion grammar، sound، pacing، density وsignature moves، مع معلومات مصدر التحليل وحدوده. لا يعتمد باقي المسار على ذاكرة النموذج وحدها.

## 6.2 Production Brief Compiler

مرحلة إلزامية بين الـTreatment وRemotion، وليست Template للنتيجة البصرية. يحدد لكل Beat: التوقيت والتزامن مع الكلام، المعنى، الغرض البصري، الوسيط، التكوين، معاملة المتحدث، الـassets ومصادرها، layering/depth/opacity، معالجة الألوان، entrance/build/hold/exit، sound cues، transitions، Remotion constraints، shortcuts المرفوضة ومعايير قبول المشهد. ينتج production\_brief.md من دون فرض أسلوب مرئي بعينه.

## 6.3 Asset Router

الأولوية: أصول المستخدم الحالية → أصول البراند → Source Frames/Extracted Elements → Local Mattes/Cutouts → Simple Remotion/Vector → Optional Gemini Generated Images عند وجود مفتاح وتصريح مناسب → Optional external/manual provider مثل Higgsfield عند توفره صراحة. Missing Gemini key ≠ stop. وجود Asset في النص وحده لا يعني أنه تم إنتاجه؛ نحتاج Manifest وحالة Source/Generated/Unresolved وأثر أي نقص على التنفيذ.

## 6.4 Full Remotion Execution Contract

يجب أن تكون معرفة التنفيذ المطلوبة متاحة ويمكن التحقق من تهيئتها قبل TSX، وتشمل الحركة والـEasing والـlayering والـtheme والدقة الزمنية ومعالجة العربية والـRTL والـmattes وstaticFile وقواعد الـworkspace. يمكن حفظها ضمن المنتج بعد مراجعة الحقوق والتراخيص أو بناء عقد تنفيذ مستقل. مجرد Load SKILL.md لا يكفي، ووجود Receipt لا يثبت جودة التطبيق.

# 7\. Providers, Costs & Privacy

Cloud-enhanced, not cloud-dependent في مسار معالجة الوسائط الأساسي: Local faster-whisper متاح افتراضيًا؛ وClaude يمكنه تفسير Contact Sheets؛ وRemotion محلي. Gemini للتحليل أو توليد الصور Enhancement اختياري، وليس شرطًا. لا يُطلَب المفتاح بصورة متكررة ولا يوقف غيابه الـcreative path الأساسية. يجب تسجيل Provider الفعلي وسبب الاختيار وأي Fallback.

الدقة هنا ضرورية: الاعتماد على Claude Code للتفكير وكتابة الكود لا يعني أن المنظومة كلها Offline بلا اتصال أو بلا تكلفة نموذج. التفريق واجب بين Local media processing وبين Model/API execution. لا يجب تسريب بيانات العملاء إلى خدمة Cloud دون اختيار واعٍ أو موافقة لازمة.

Higgsfield يبقى Optional/manual في V1، ولا يتحول إلى Dependency افتراضية. لا نضيف GSAP أو Blender أو 3D Physics أو Postprocessing Libraries لمجرد توافرها. Motion Design Skill تصلح لمراجعة مبادئ الحركة الناقصة، وليس تثبيت Skill ثانية متداخلة تلقائيًا. Openverse مرشح مستقبلي اختياري للـSFX بعد التحقق من صلاحية المصدر والترخيص لكل Asset.

قاعدة أي Dependency جديدة: ما الفجوة المحددة؟ لماذا لا تكفي الأدوات الحالية؟ ما كلفة الدمج والتشغيل والصيانة؟ هل تتعارض مع المرجع أو تزيد الفشل المحتمل؟ إن لم يوجد سبب قابل للتحقق، لا نضيفها.

# 8\. Runtime, State & Human Approval — Preserve

العناصر القوية التي يجب عدم كسرها: Shared Remotion Runtime، migrate/relink، decisions الخاصة بالكابشن، caption/moment presentation receipts، user-quote approvals، dependency-scoped invalidation، full-review provenance، Studio review، أوامر open/status/check/final، final export gating. الـModel QA ليست User Approval. أي تعديل يؤثر في مصدر أو جزء معتمد يعيد ما يتأثر فقط للمراجعة طبقًا لقواعد الـRepo.

الحماية مبدأ تنفيذي لا مجرد Promise: تسجيل مصدر الموافقة، عرض النسخة الحالية قبل اعتمادها، فصل ملاحظات النموذج عن اقتباس المستخدم، والتحقق من مصادر الملفات والمخرجات قبل الـFinal Render.

# 9\. Consolidation & Repository Hygiene

خطة واحدة وليست سلسلة أنظمة جديدة: Preflight Read-only على Canonical Worktree → حماية baseline وإنشاء worktree تطوير جديد لتعديل الكود → تنفيذ التحسينات المعمارية → اختبارات Contracts/Regression → تقرير إقفال. لا يعاد تشغيل Video 5 خلال العمل، ولا يبدأ Creative Experiment جديد قبل نجاح الـConsolidation.

تنظيف الـworktrees والملفات: جرد الفروع والـcommits الفريدة والملفات tracked/untracked والـdirty states واعتمادات الكود والـCLI والـtests. حذف الـcache والملفات المؤقتة القابلة للإعادة فقط بعد التحقق. Worktrees القديمة مرشحات للفحص، لا أهداف حذف تلقائي. أي dirty أو بيانات مستخدم أو assets غير قابلة للاسترداد تُحفظ أو تؤرشف بصورة قابلة للاسترجاع أولًا؛ ولا حذف نهائي بغير تحقق.

Consolidate guidance: Adaptive Creative Director \= WHAT/WHY؛ full Remotion execution \= HOW؛ Repo \= runtime/state/review/approval/export. لا حذف عشوائي لـHyperFrames أو legacy pathways قبل إثبات عدم استخدامها أو الحاجة إليها. فصل Commits التنظيف عن التعديلات الوظيفية لتسهيل مراجعة أي Regression.

# 10\. Non-Goals — حدود واضحة

لا Effect Engine؛ لا Visual-Style Enums؛ لا Taxonomy إلزامية للمؤثرات؛ لا Collage Default؛ لا 3D Default؛ لا Hardcoded Creative Rules؛ لا Cloud Dependency إلزامية؛ لا Self-Approval؛ لا إعادة بناء Runtime سليم؛ لا طبقات معمارية إضافية بلا ضرورة؛ لا اختبار آلي يدعي قياس الـTaste؛ لا إصلاح مشاهد Video 5 خلال Consolidation؛ ولا فرض Remotion rule بصرية تعارض مرجع المستخدم.

# 11\. Success & Acceptance

يُقاس النجاح الفني بـRouting الصحيح، وArtifact durability، وProvider fallback، واكتمال Asset Manifest، والتحقق من تحميل معرفة Remotion، والتوافق مع Approval Gate، والحفاظ على الـRegression Baseline. يُقاس النجاح الإبداعي بالمراجعة البشرية لفيديو جديد: فهم المعنى، fidelity للريفرنس، غنى الاختيارات البصرية، تكامل العناصر داخل المشهد، جودة الحركة والإيقاع، التكوين، الصوت، والهوية.

لا نعتبر 1601 اختبار ناجحًا دليلًا على Video Quality احترافية. نحتاج تجربة جديدة بطلب قصير وطبيعي، ونوثق الفروق في Brief/Assets/Execution/Review، ونميز بين ملاحظة بشرية ونتيجة تقنيّة مقاسة. إن بقيت الفجوة الإبداعية تُسجل بصدق دون إضافة Engines كرد فعل تلقائي.

# 12\. Decision Log — ما اعتمدناه

D01 APPROVED — المنتج AI Senior Video Editor / Creative Director، وليس Effect/Template Engine.

D02 APPROVED — المرجع والمعنى والبراند والجمهور والإيقاع يحددون اللغة البصرية؛ لا Default Style.

D03 APPROVED — Creative Director WHAT/WHY؛ Remotion HOW؛ Repo runtime/state/approval؛ مالك واضح لكل مرحلة.

D04 APPROVED — Production Brief Compiler مرحلة إلزامية؛ وليست قالبًا بصريًا جامدًا.

D05 APPROVED — Reference Analysis Artifact محفوظة مع Fallback من Gemini إلى Claude \+ Frames.

D06 APPROVED — Gemini Enhancement اختياري؛ غياب المفتاح لا يوقف المسار الأساسي؛ Higgsfield Manual/Optional في V1.

D07 APPROVED — Asset Router عملي مع Manifest، وليس توصيات نصية فقط.

D08 APPROVED — Remotion execution knowledge complete/staged/enforced؛ مراجعة التراخيص قبل النسخ.

D09 APPROVED — الحفاظ على Human Approval Provenance؛ Model QA ≠ User Approval.

D10 APPROVED — One Consolidation Pass مع Worktree Cleanup آمن، دون إعادة تشغيل Video 5\.

D11 APPROVED — تجنب Dependencies الجديدة إلا بفائدة واضحة؛ Motion Design Skill للمراجعة وOpenverse اختياري بعد التحقق.

D12 PENDING VALIDATION — نجاح التجربة الجديدة بعد الـConsolidation في جودة الإبداع والتنفيذ، وليس فقط الاختبارات.

# 13\. Evidence, Sources & Reading Instructions

Source A — Case Study التي استخرجها Claude من الكود وGit History (تمت قراءتها لكنها تركز على الهندسة والنشر): https\://docs.google.com/document/d/1GEURv1qC5ZnIjSDa709assaoDugD8ulS3fm0Sm8vuJ8/edit

Source B — Canonical handoff في محادثة المشروع: تفاصيل الـbaseline والتجارب والقرارات (سجل مستخدم، يتطلب Repo verification قبل التنفيذ).

Source C — Product stabilization audit الذي شاركه المستخدم: Git/Capability/Skill/Worktree inventory وقت الفحص، بدون تغيير كود أو Render.

Source D — «حوّل Claude لاستوديو موشن: 10 أدوات»: أفكار خارجية للفحص الانتقائي، وليست Dependencies معتمدة.

طريقة الاستخدام مع Claude Code: اقرأ هذا المستند كرؤية وDecision Record، ثم افحص Git وCapability State حقيقةً. لا تفترض أن APPROVED يعني IMPLEMENTED، ولا أن REPORT VERIFIED يعني CURRENT VERIFIED. لا تعاود مناقشة Non-Goals الحاسمة من دون دليل جديد. إذا وجد اختلافًا مؤثرًا بين التقرير والـRepo، وثّقه بدل تعديله ضمنيًا.

آخر تحديث للرؤية: 7 ديسمبر 2026\. الوثيقة الأصلية LinkedIn Case Study محفوظة بدون تعديل. أي تغيير مستقبلي في قرار معتمد يحتاج تحديث الـDecision Log وذكر السبب والأثر.

# 14\. Creative Execution Excellence — Motion, Compositing & Asset Intelligence

الهدف من هذا الفصل تحويل مبادئ الإبداع إلى قدرات تنفيذية قابلة للفحص. استنتاجنا من Video 5 أن Production Brief Compiler ضروري لكنه غير كافٍ: النتيجة ستبقى ضعيفة إذا لم تُنفّذ الحركة والدمج والـassets والصوت بمستوى مناسب. المطلوب سد فجوات قدرات فعلية، لا شراء أدوات جديدة أو فرض Visual Styles.

## 14.1 Motion Intelligence

المشكلة: ظهور واختفاء كلمات وأشكال بحركة متكررة أو جامدة، حتى عندما يكون التصور الإبداعي جيدًا. المطلوب: التحكم في timing، easing، anticipation، stagger، velocity، overshoot المقصود، entrances/build/holds/exits، وتنسيق حركة العناصر مع الصوت والمعنى. لا نقيس النجاح بعدد الحركة بل بوظيفتها وسلاستها ووضوحها.

أولوية التنفيذ: Remotion native frame-driven animation \+ المعرفة الموجودة في Motion Graphics/Remotion skill. راجع LottieFiles motion-design-skill (https\://github.com/LottieFiles/motion-design-skill) بوصفها مرجعًا للمبادئ الناقصة فقط، مع احترام الترخيص وتجنب نسخ تعليمات مكررة. لا تُضاف GSAP أو ai-kit تلقائيًا؛ لا بد من فجوة تنفيذ محددة واختبار يثبت أن الموجود لا يكفي.

## 14.2 Advanced Compositing & Scene Integration

المشكلة: عزل المتحدث أو العناصر ثم تركيبها كملصقات على خلفيات جديدة، وغياب الانسجام في العمق والحواف والإضاءة. المطلوب: حسب المرجع، subject-aware layering، occlusion، masks/mattes، feathered edges، opacity، shadow/contact cues، color/light integration، parallax متزن، وثبات بيئة التصوير عندما يخدم ذلك التوجيه الإبداعي.

الأولوية: Source frames \+ MediaPipe/Local Mattes حيث تكون فعّالة، ثم Remotion layers وmasks وcolor treatment. لا نفترض أن matte الحالية كافية؛ يجب التحقق من جودة الحواف عبر لقطات حركة واختبار visual review. لا نعتمد full background replacement بوصفه حلًا عامًا. لا حاجة افتراضية لـReact Postprocessing أو Blender أو 3D physics.

## 14.3 Visual Asset Intelligence & Production

المشكلة: Treatment قد تطلب شخصًا مقصوصًا أو texture أو object، لكن لا توجد مهمة مرتبطة بمصدر فعلي ولا توثيق للتحضير. المطلوب: لكل Beat تمييز required / optional assets، الاستخدام البصري، crop/aspect/resolution، source/provider، licensing إن لزم، حالة التنفيذ، مكان الملف، البديل المقبول، ومنع اختزال فكرة غنية إلى Generic Shapes لمجرد غياب Asset.

المسار المفضل: User assets → Brand assets → extracted/source elements → local cutouts/mattes → Remotion/vector → optional Gemini generation (بموافقة مناسبة) → optional manual external provider مثل Higgsfield. لا يُحوّل Higgsfield إلى V1 dependency. لا تنسب للموديل Asset إلا بعد إثبات إنشائها وفحصها بصريًا. Creative decision يبقى منفصلًا عن provider choice.

## 14.4 Reference-to-Execution Fidelity

المشكلة: تحليل عام للألوان/الخطوط أو Storyboard لا ينقل قواعد المشهد الحقيقية. المطلوب: Reference Analysis محفوظة تُحوّل ملاحظات composition، environment interaction، subject treatment، material language، transitions، sound rhythm، density، timing وsignature behaviors إلى تعليمات per-beat مع توقيت واضح. بعد التنفيذ، تُقارن keyframes ومقاطع motion قصيرة بالهدف الفني، لا يُكتفى بفحص TSX أو lint.

لا يعني fidelity الاستنساخ الحرفي للمرجع؛ المطلوب أقوى تفسير مناسب لكلام المستخدم وبراند المشروع مع احترام قواعده البصرية. مثال Video 5: environment invasion كان صحيحًا لهذا المرجع فقط، لا Default لجميع المشاريع. لا تختزل كل المرجع في قالب مشهد أو Effect Taxonomy.

## 14.5 Sound, Rhythm & Audio Integration

المشكلة: تأثيرات صوتية مضافة متأخرًا أو حركة غير متزامنة مع الكلام. المطلوب: تخطيط SFX والصمت والـaccents والإيقاع بالتوازي مع المشاهد؛ voice clarity أولًا؛ مستويات صوت متوازنة؛ وتسجيل نقاط sync داخل Production Brief. الصمت قرار إبداعي مسموح، وليس فجوة تحتاج مؤثرًا.

الأولوية: User/brand-approved audio، مكتبات صوت محلية ومرخصة، FFmpeg/Remotion capabilities المتاحة. يمكن تقييم Openverse (https\://api.openverse.org/v1/) كبحث أو sourcing اختياري بعد التحقق من الخدمة وشروط ترخيص كل عنصر، لا باعتبار أن كل نتيجة مجانية للاستخدام التجاري بلا قيد. لا تُضاف منظومة صوت جديدة دون إثبات حاجة.

## 14.6 Capability Gap Assessment — قرار قبل إضافة مكتبة

على Claude أثناء الـPreflight والـConsolidation أن يخرج جدولًا بأعمدة: Capability؛ Evidence from Video 5 / repo؛ Existing implementation؛ Actual gap؛ Improvement inside current stack؛ Proposed external library (if any)؛ Cost/license/maintenance؛ Acceptance evidence؛ Decision (USE EXISTING / IMPROVE / OPTIONAL / DEFER). ممنوع اعتبار أداة جديدة حلًا افتراضيًا.

مصفوفة القرار الأولية: Motion → IMPROVE existing Remotion knowledge، LottieFiles reference only؛ Compositing → IMPROVE existing Remotion \+ local matte workflow؛ Assets → IMPLEMENT router/manifest and optional generation routing؛ Reference fidelity → IMPLEMENT durable analysis \+ beat-level execution checks؛ Sound → IMPROVE planning and existing tools، Openverse OPTIONAL؛ GSAP/ai-kit/Blender/React Three Rapier/React Postprocessing → DEFER unless evidence justifies.

## 14.7 Creative QA & Acceptance Contract

Technical QA: TypeScript builds، paths/assets موجودة، encoding، timing، audio، render/preview integrity، no regressions. Creative QA (human-judged): هل التكوين والعمق والأنيميشن والـmaterials والـassets والصوت تخدم المعنى والمرجع؟ هل العناصر جزء من العالم المرئي أم Overlay مصطنع؟ هل الـmotion timing مقصود؟ هل التفاصيل متسقة عبر المشاهد؟

يُختبر بعد Consolidation على فيديو جديد لم يُستخدم في التجارب السابقة وبطلب مستخدم طبيعي قصير. نسجل reference analysis وproduction\_brief وasset manifest وpreview evidence وملاحظات المراجع، ونُميّز بين Technical Pass وCreative Acceptance. لا يعد نجاح الـlint أو unit tests شهادة بجودة Senior Editor، ولا تسمح Creative QA للنموذج بالـSelf-Approval.

## 14.8 Non-Goals, Cost Guardrails & Success Test

لا نريد Motion Library Zoo ولا قوالب كولاج أو 3D ولا زيادة Cloud Calls بسبب وجود API key. لا تعقيد إضافي يسبق الحاجة. نقيس أثر التحسين مقارنة بالمسار السابق من خلال وضوح brief، completeness للـassets، جودة compositing، motion design، sound integration، وعدد التعديلات المطلوبة بعد المراجعة البشرية. أي إضافة لم تحقق تحسنًا ملاحظًا أو ثبت أنها متداخلة تُزال أو تؤجل.

## 14.9 Decision Log Addition

D13 APPROVED — Creative Execution Excellence جزء أساسي من V1 Consolidation: تحسين الحركة والـcompositing والـassets والـreference fidelity والـsound باستخدام القدرات الحالية أولًا، وأي Dependency إضافية يجب أن تجتاز Capability Gap Assessment. نجاح Production Brief Compiler لا يكفي وحده لإعلان جودة المنتج.

مرجع هذا الملحق: نتائج تجربة Video 5 والـcanonical handoff؛ تقرير Product Stabilization Audit؛ ملف «دليل أدوات الموشن» الذي شاركه المستخدم. حالة إضافة أي مكتبة جديدة: PROPOSED / NOT INSTALLED، ما لم يثبت Repo Preflight خلاف ذلك.

