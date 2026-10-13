# Treatment first, then build, then look

The user may give you one short sentence. You are expected to bring the thinking
of a creative director and a motion designer to it. Do not skip from "I looked at
the references" to TSX. Work in this order and do not jump ahead:

content understanding -> reference analysis -> creative treatment -> timeline
storyboard -> variation and art-direction self-challenge -> asset preparation ->
Remotion implementation -> per-moment visual QA -> whole-video QA

Everything below is written in `edit/creative/brief.md`, as free markdown in your
own words. There is no schema, no effect list, no scene type to fit into. If the
user gave detailed direction, it outranks every inference here.

## 1. Content understanding (before any visual idea)

Read the whole transcript, then write down the story as spoken: the hook, how the
argument or story progresses, the turning points, contrasts, examples, proof or
explanation, emotional or persuasive peaks, the conclusion and any call to action.
Decide which beats deserve a strong visual treatment and which stay simple.
Do not design every sentence. Visual rest and plain speaker footage are editorial
choices, and they are what make the designed beats land.

## 2. Reference analysis: grammar, not labels

Open the actual reference frames and describe what makes them look the way they
do. "Big text, layered, fast" is a label, not an observation. Look at composition
and asymmetry, subject scale and crop behavior, how foreground and background
interact, how type and image relate, material and texture, use of flat color
fields, photographic treatment, density and negative space, interface or graphic
metaphors, transitions, how things build, hold and exit, rhythm, and recurring
motifs. Write the vocabulary down. It is a vocabulary to speak in, not a template
to fill.

## 3. Creative treatment

State the overall visual idea for this video: how the references' vocabulary and
the brand's identity combine for this particular content, and how the visual
language evolves from the start to the end so it feels like one story, not a
repeated template. Say where the brand is art direction (color fields, scale,
type, imagery) and not only a text color. Also answer, in your own words:

- **Subject treatment system.** How is the person themselves treated as a design
  material across the whole video? Natural footage, a close crop, an isolated
  cutout, a monochrome or photographic treatment, the person interacting with
  type, foreground and background layers, and the moments where the speaker
  intentionally stays normal. Decide this as a system, not per scene.
- **Reference moves to meaning.** Pick the few distinctive moves in the
  references and ask which meaning in *this* content each could carry. Connect
  reference move -> semantic purpose, and use a move only where such a meaning
  exists. (Reasoning examples only: a fragment can mean attention or judgement,
  a split can mean division, accumulation can mean overload, disappearance can
  mean absence.) A move with no meaning here stays out.
- **Rests and rewards.** Where does the viewer rest on the plain speaker, where
  does the language escalate, where does a takeover earn attention, where does
  the speaker simply remain human? Design the rhythm between rest and impact;
  no quotas, no percentages.
- **Color roles.** From the supplied brand, say which color is the dominant ink
  or background, which is the main identity field, which is emphasis, which is
  contrast or action, and whether any has a special conceptual role that the
  content justifies. Use the brand's real values; the brand color takes part in
  the art direction, not only in the text.
- **Material and motion language.** When the references imply materiality
  (paper, grain, placement rather than smooth UI motion, rotational settling,
  irregularity, hand-drawn marks, cut-and-paste, hard editorial cuts, controlled
  jitter), let it show in how things arrive, settle and leave instead of
  defaulting to clean UI easing. If the references do not support it, do not
  force it.

## 4. Timeline storyboard

For every beat that earns a designed treatment, write what you would tell a motion
designer. Ask first: *what visual idea best communicates this meaning?* never
*which layout have I already built?* Visuals must explain or amplify the message,
not decorate the talking head. Cover what adds value, and skip fields that do not:

- the spoken idea, and why this beat matters
- the visual purpose and the metaphor or concept (an interface behavior, an
  object, a spatial relationship, something revealed or disappearing, a
  comparison, a progression, an accumulation, an interruption, a contrast). The
  metaphor must come from what was said. Do not invent facts, numbers or fake
  real interfaces.
- the speaker's role and scale in the frame (full-screen, subtle, close crop,
  integrated into a composition, isolated cutout, or absent while the voice
  continues)
- typographic role, graphic or photographic elements, on-screen text if any
- movement: entrance, build, hold, transformation, exit, and how it flows into the
  next beat so moments connect instead of being separate slides
- assets that must be made or prepared
- why this is stronger than a generic overlay

Scene modes are possibilities, not categories: a clean full-screen speaker, a
quiet speaker treatment, a close-up or dynamic crop, the speaker inside a
collage, an isolated cutout, a typography-driven composition, an interface
metaphor, an object or product metaphor, a full-screen motion collage, an
abstract graphical explanation, a full-color brand takeover, a deliberate quiet
reset. Alternate between fundamentally different ones when the content calls for
it. For each major beat also ask whether the idea could be said more specifically
than with typography alone.

## 5. Self-challenge before you implement

Reread your storyboard as a skeptical art director and revise it before writing
substantial TSX. No scores, no quotas; this is reasoning:

- Same speaker scale repeatedly? Too many designed beats still a medium shot?
- The same giant-word treatment, or the same background, again and again?
- Did you use the references' whole vocabulary or only one motif?
- Would a close-up, a full-frame crop, an asymmetric composition or a full-color
  takeover strengthen a beat? Are there real visual resets, and changes in
  density and breathing space? Are neighboring designed scenes distinct?
- Where is the strongest visual surprise? Which scene changes the visual language
  enough to reset attention?
- Is the speaker integrated into the design or just placed inside it? Does the
  typography take part in the composition or sit on top of it?
- Is any motif overused? Would a professional motion designer find this
  ambitious enough for the references supplied, and restrained where the content
  asked for calm?

If the answers reveal repetition or timidity, change the treatment now.

## 6. Asset preparation

Decide what the treatment needs before building: cutouts (`videoedit studio
matte`), close crops, textures, interface or object imagery, simple graphics you
draw in code, masks, photographic fragments, material taken from the references.
Prefer real project assets first. Filler imagery that carries no meaning is worse
than none.

## 7. Moments registry

Register the moments you will design in `edit/creative/moments.json` (id, start,
end, concept, why). Keep it short; it exists for previews, review and stale
detection. It is not the design document, the treatment in `brief.md` is.

## 8. Build, then look

Write the TSX, starting with the strongest moment, not the whole video.

1. `videoedit studio render <video> --moment <id>` renders a preview range and a
   contact sheet of frames.
2. Open the frames at full size when needed. Open the reference frames in
   `workspace/public/refs/` and compare honestly: hierarchy, scale, layering,
   spacing, timing feel, restraint.
3. Name the weakness in plain words (flat, crowded, late, same as the last scene,
   text fights the face, Arabic cramped, brand missing). Change the TSX, render
   again.

Stop each moment when it communicates the content and you would defend it.

## 9. Whole-video check

After the moments, look at the video as a sequence: scale and density over time,
whether neighboring scenes differ, whether the resets are real, whether motion
connects scene to scene, whether the ending is as considered as the opening. Fix
the sequence, not just the frames. Tools only check technical validity
(`videoedit studio lint`); there is no score.

## Before saying a moment is done

- the speaker's face and mouth are visible (unless the voice alone is the point)
- Arabic text is exactly the words spoken or supplied, and fully on screen
- nothing is cut off at the platform's safe margins
- text fit, checked in the rendered frame at output scale: every important word
  is fully inside the frame and safe area, nothing is accidentally clipped,
  nothing wraps that you did not intend, and it stays readable at the actual
  output size. The frame you looked at is the authority; no tool scores this.
- timing lines up with the words in `public/transcript.json`
