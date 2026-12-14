# Arabic RTL, Typography, and Dialect Preservation

Arabic typography in Remotion renders directly through headless Chromium's native
Unicode and HarfBuzz shaping engine. Respecting RTL layout rules, shaping
integrity, safe zones, and verbatim dialect fidelity is mandatory on every frame.

## 1. RTL Direction and BiDi Isolation

- Always set `direction: "rtl"` (and `unicodeBidi: "plaintext"` or explicit
  `dir="rtl"`) on every Arabic text container, caption track, and headline block.
- **Mixed Arabic, Latin, and numbers:** Whenever English product names, Latin
  abbreviations, URLs, or numeric expressions appear inside an Arabic sentence,
  wrap each non-Arabic run in an isolated inline element with an explicit `dir`:
  ```tsx
  <p dir="rtl" style={{direction: "rtl"}}>
    النسخة الجديدة أسرع بـ <span dir="ltr">3.5x</span> في <bdi dir="ltr">Remotion</bdi>
  </p>
  ```
  Without explicit `dir` / `<bdi>` isolation, punctuation (`.`, `%`, `+`, `:`,
  parentheses) attaches to the wrong side of the run.
- **Multi-word Latin phrases inside Arabic (`whiteSpace: "nowrap"`):** Whenever a
  multi-word English/Latin phrase (such as `Claude Code`, `Google Fonts`, or
  `AI Video Agent`) sits inside an Arabic sentence, add `whiteSpace: "nowrap"`
  (`white-space: nowrap`) on its `<span dir="ltr">` or `<bdi dir="ltr">`
  wrapper so line breaks never split the Latin phrase across lines in reversed
  visual order:
  ```tsx
  <p dir="rtl" style={{direction: "rtl"}}>
    شغّلناه جوا <bdi dir="ltr" style={{whiteSpace: "nowrap"}}>Claude Code</bdi> مباشرة
  </p>
  ```
  `videoedit studio lint` emits a lightweight `bidi-ltr-missing-nowrap` warning
  when a `<span dir="ltr">` or `<bdi dir="ltr">` contains a multi-word Latin
  phrase without `whiteSpace: "nowrap"`.
- Check punctuation placement and line-wrapping visually in rendered frames for
  every mixed-script line.

## 2. Native Browser Arabic Shaping Rules

- **Never reverse strings manually.** Do not reverse character order or run
  offline glyph-reshaping libraries inside TSX. Chromium shapes connected Arabic
  scripts natively when fed clean UTF-8 Unicode text and a real Arabic font.
- **Never apply `letter-spacing` to Arabic.** Positive or negative `letterSpacing`
  breaks contextual ligatures and detaches connected Arabic letters. Keep
  `letterSpacing: 0` (or `"normal"`) on all Arabic runs.
- **Never animate Arabic per-letter.** Splitting Arabic words into individual
  `<span>` elements per character destroys initial/medial/final contextual joining
  and renders disconnected isolated glyphs.
- **Animate by word, phrase, or line instead.** Split on whole words (with intact
  spaces) or full lines, or use a smooth RTL `clipPath` / mask reveal over the
  intact word or line.

## 3. Safe Zones, Line Height, and Legibility

- **9:16 vertical safe margins:** Social vertical players place status bars at the
  top, engagement buttons along the right edge, and account/description chrome
  along the bottom. Keep headlines, callouts, and captions comfortably inside safe
  margins (generous bottom clearance, side breathing room, and clear top margin)
  and verify fit visually in rendered frames.
- **16:9 horizontal safe margins:** Maintain clean title-safe insets on all four
  edges and never crowd the speaker's face or mouth.
- **Generous `lineHeight` and clip padding:** Arabic ascenders, descenders
  (ي، ق، ر، و، ن، ع، غ), and diacritics (تشكيل) extend further vertically than
  Latin uppercase type. Use generous `lineHeight` (typically `1.35`–`1.6`
  depending on the font family) and give `overflow: "hidden"` reveal wrappers
  extra vertical padding (`paddingBlock`) so top diacritics and bottom descenders
  are never sliced off.
- **Arabic reading dwell time:** Hold key Arabic headlines long enough for calm,
  natural reading; avoid flashing dense multi-word lines for a few frames.

## 4. Font Loading Before First Paint

- Stage real Arabic brand fonts under `workspace/public/brand/fonts/` and load
  them with `@font-face` pointing at `staticFile("brand/fonts/<file>")` (or
  `@remotion/fonts` when installed in the workspace).
- Wait for fonts to finish loading (`delayRender` + `document.fonts.ready` +
  `continueRender`, or a font-loader promise) before Remotion captures frame 0 so
  early frames never fall back to a mismatched system font.
- Inspect rendered stills to confirm the brand's actual Arabic typeface rendered
  at the intended weight (bold/regular weights loaded explicitly rather than
  faux-bolded).

## 5. Non-Negotiable Arabic Dialect Preservation

- **Never translate, rewrite, formalize, or "correct" spoken Arabic dialect.**
  Egyptian, Gulf, Saudi, Levantine, MSA, and code-switched Arabic/English speech
  must stay exactly as spoken.
- **Active captions come verbatim from `public/captions.json`.** When the project's
  caption decision is `INCLUDE`, render each caption block's `text` field directly
  from `public/captions.json` (which reflects user-approved display revisions
  without mutating the verbatim transcript). Never hard-code caption strings in
  TSX and never bypass `public/captions.json` to read raw ASR text.
- **Track wording provenance cleanly:**
  - **Spoken words:** `public/transcript.json` and `public/captions.json`.
  - **User-supplied script/document:** saved in `edit/creative/script.txt`
    (approved on-screen wording from the user).
  - **Brand-approved copy:** saved in `edit/creative/approved_text.txt`.
  Never silently swap spoken words for invented Arabic copy; model-generated
  Arabic wording is never approved text until the user explicitly approves it in
  chat.
