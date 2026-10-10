# Writing the Remotion project

`workspace/` is a normal Remotion project. Write any TypeScript/React you need.
Remotion is a canvas; there is no scene schema, effect list or style catalog to
fit into.

## Rules that keep a render correct

- **The clean video is the timeline.** `public/clean.mp4` is the cut video. Every
  timestamp in `public/transcript.json` is on that timeline. Do not re-cut audio
  or video inside the composition; the speech must stay in sync.
- Use `staticFile("...")` for everything under `public/`. Remote URLs are not
  available during render.
- Derive frame counts from `public/meta.json` (`fps`, `width`, `height`,
  `durationInFrames`). Do not hard-code 30 fps or 1080x1920.
- Animate with `useCurrentFrame()` / `interpolate()` / `spring()`. No CSS
  transitions, no `setTimeout`, no `Math.random()` without a seed.
- Load brand fonts with `@font-face` pointing at `staticFile("brand/fonts/...")`
  (or `@remotion/fonts` if you add it). Wait for fonts before first paint.
- Use `<OffthreadVideo>` for the clean video and for overlays. Cutouts with alpha
  (from `videoedit studio matte`) are WebM: `<OffthreadVideo transparent>`.
- Keep the original audio. Do not add sound unless the request asks for it.

## Layout of src/

`src/index.ts` registers the root, `src/Root.tsx` declares compositions,
`src/Main.tsx` is the whole video. Split moments into your own files
(`src/moments/*.tsx`) as you like; the starter files are yours to change.

## Arabic and RTL typography

- Set `direction: "rtl"` and a real Arabic font from the brand. Never reverse or
  reshape strings by hand; the browser shapes Arabic correctly.
- Never translate, formalize or "correct" spoken Arabic dialect. On-screen text
  is what the speaker said, or text the user supplied. If you want different
  words, ask.
- Mixed Arabic/Latin/numbers: wrap each run in its own element with an explicit
  `dir`; punctuation sticks to the wrong side otherwise.
- Do not letter-space Arabic and do not animate per-letter (it breaks joining).
  Animate by word or by line.
- Arabic needs generous line-height; check descenders and diacritics in frames.

## Runtime

- `videoedit studio status <video>` reports Node, npm, Remotion and browser.
- `videoedit studio install <video> --approve` installs workspace dependencies
  (needs network, large). It is never run for you without that flag.
- Remotion's license has conditions for some organizations. This product does not
  decide that for you; see https://www.remotion.dev/docs/license.
