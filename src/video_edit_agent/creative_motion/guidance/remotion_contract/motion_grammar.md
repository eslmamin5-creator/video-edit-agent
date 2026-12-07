# Motion Grammar (Frame-Deterministic Execution)

Every visual change in a Remotion composition must be a pure function of the
current frame number. When Chromium scrubs to frame `N` in Remotion Studio or
renders frame `N` across parallel headless workers, the output must be bit-for-bit
reproducible.

## 1. Frame-Based Deterministic Animation

Always derive motion from Remotion's timeline primitives:

- `useCurrentFrame()` returns the local frame inside the active `<Sequence>` (or
  global frame at root).
- Read `fps` from `useVideoConfig()` (which comes from `public/meta.json`), never
  a hard-coded `30`.
- Use `interpolate(frame, inputRange, outputRange, { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing })`
  for linear and eased progress. Always clamp both ends unless deliberate
  extrapolation is mathematically intended and bounded.
- Use `Easing` (`Easing.out(Easing.cubic)`, `Easing.bezier(...)`, `Easing.inOut(Easing.quad)`)
  when an element must arrive on an exact spoken-word frame.
- Use `spring({ frame, fps, config })` for physical momentum, settle, and organic
  weight.

### Strictly Prohibited Non-Deterministic Patterns

Never introduce wall-clock timers, browser-driven CSS motion, or unseeded
randomness. They desync across headless render chunks and break frame scrubbing:

- **No CSS `transition` or CSS `animation` / `@keyframes`.** Inline styles and
  stylesheets must never animate opacity, transforms, filters, or colors via CSS
  timers.
- **No `setTimeout`, `setInterval`, or `requestAnimationFrame`.** State changes
  driven by browser clocks will be skipped or drift during render.
- **No `Date.now()` or `performance.now()`** in layout or animation math.
- **No unseeded `Math.random()`.** If subtle deterministic variation (such as
  grain phase or organic scatter) is genuinely needed, use Remotion's seeded
  `random("explicit-seed-key")` or pure modular math keyed off `frame`.

## 2. Meaning-Driven `spring()` Tuning

Tune `spring()` parameters (`damping`, `stiffness`, `mass`, and
`overshootClamping`) to serve the communicative feel of the beat described in
`brief.md` / `production_brief.md`—never as a fixed catalog of visual styles:

| Physical feel & communicative intent | Typical parameter direction | When it fits |
|---|---|---|
| **Decisive, zero-bounce arrival** | Higher `damping` (e.g. `22–30`), moderate-high `stiffness` (`160–220`), `mass: 1`, or `overshootClamping: true` | Authoritative statements, editorial typography, clean reveals where bounce would feel cartoonish |
| **Responsive, controlled emphasis** | Moderate `damping` (`14–18`), lively `stiffness` (`180–240`), `mass: 0.9–1.1` | Highlighting a key figure, accent, or conceptual pivot with a subtle, controlled overshoot |
| **Weighted, architectural settle** | Balanced `damping` (`20–26`), lower `stiffness` (`90–130`), heavier `mass` (`1.3–1.8`) | Large background planes, framing panels, or grounded reveals that should feel substantial |
| **Crisp micro-response** | Higher `stiffness` (`260–340`), firm `damping` (`24–32`), light `mass` (`0.6–0.8`) | Small supporting indicators, underlines, or synchronized emphasis cues |

Check the settle curve in rendered frames: if a spring is still visibly creeping
when the viewer should be reading Arabic text, increase `damping` or `stiffness`
or use `durationInFrames` on `spring()` to finish cleanly.

## 3. Motion Craft Principles

- **Anticipation:** Before a major state shift or entry, give the viewer a subtle
  preparatory cue (2–4 frames of slight pull-back, directional compression, or
  focal dim) when the beat calls for physical weight. Keep anticipation restrained
  so it clarifies direction rather than delaying comprehension.
- **Intentional overshoot:** Allow small travel past the resting target only when
  the beat's energy earns it, followed by a clean, single settle. Never let
  elements oscillate or jitter while text is being read.
- **Velocity:** Match travel distance and speed to vocal cadence. Favor
  decelerating entrances (brisk launch, smooth landing) so content snaps into
  readability quickly, and accelerating exits (gentle start, swift clear-out) so
  departing graphics leave cleanly without dragging.
- **Stagger:** Offset related elements by small, consistent frame intervals (for
  example, 2–5 frames scaled from `fps`) to guide reading order: primary claim
  first, supporting detail second, structural accent third. Unrelated layers
  should not animate in unison like a single flat slide.
- **Follow-through and settle:** Let secondary visual details (such as an accent
  rule, shadow depth, or subtle scale release) trail the primary element by a few
  frames and settle into stillness so the frame breathes during the hold.

## 4. Four-Phase Beat Choreography Lifecycle

Anchor every designed moment to the frame ranges recorded in `production_brief.md`
(and `brief.md`) using explicit four-phase choreography inside a local
`<Sequence from={startFrame} durationInFrames={durationFrames}>`:

1. **`entrance` (`0` -> `entranceFrames`):** Introduce the visual idea on or 1–3
   frames ahead of the spoken word that earns it. Establish hierarchy and reading
   order immediately.
2. **`build` (`entranceFrames` -> `buildEnd`):** Develop the visual argument as
   the speaker elaborates—reveal the second half of a contrast, shift focus,
   highlight a metric, or transform a graphic element in sync with word
   timestamps. (A short single-beat moment may merge `entrance` directly into
   `hold`.)
3. **`hold` (`buildEnd` -> `exitStart`):** Keep primary text and meaning stable
   long enough to read effortlessly—Arabic text requires generous dwell time.
   Limit motion during `hold` to restrained micro-drift or gentle ambient life
   that never interferes with legibility.
4. **`exit` (`exitStart` -> `durationFrames`):** Clear the beat deliberately so it
   either hands off momentum into the next designed scene or releases cleanly back
   into an untouched speaker reset.

### Reference Pattern (Pure Frame Math)

```tsx
import React from "react";
import {Easing, interpolate, spring, useCurrentFrame, useVideoConfig} from "remotion";

export const BeatMotionShell: React.FC<{
  durationInFrames: number;
  children: React.ReactNode;
}> = ({durationInFrames, children}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();

  const exitFrames = Math.round(0.28 * fps);
  const exitStart = Math.max(0, durationInFrames - exitFrames);

  // Entrance: decisive spring settle
  const enterProgress = spring({
    frame,
    fps,
    config: {damping: 22, stiffness: 190, mass: 1},
  });

  // Exit: clamped accelerating departure
  const exitProgress = interpolate(frame, [exitStart, durationInFrames], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.in(Easing.cubic),
  });

  const opacity = Math.min(enterProgress, 1 - exitProgress);
  const translateY = interpolate(enterProgress, [0, 1], [24, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  }) - interpolate(exitProgress, [0, 1], [0, 18], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div style={{opacity, transform: `translate3d(0, ${translateY}px, 0)`}}>
      {children}
    </div>
  );
};
```
