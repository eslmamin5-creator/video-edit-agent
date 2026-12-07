# Execution principles (HOW)

## Ownership boundary: WHAT/WHY vs HOW

- **WHAT and WHY** belong exclusively to `.claude/skills/adaptive-visual-creative-director/SKILL.md`
  (and its `references/`). Load that skill first to interpret the content and references, choose
  visual media, run the Stronger-Idea Gate, and write the treatment in `edit/creative/brief.md`
  (and `edit/creative/production_brief.md` when compiled).
- **HOW** belongs here in `guidance/`: turning that treatment into clean Remotion TSX, staging
  workspace assets, checking rendered frames, and obeying the repository's review and approval gates.
  Do not override the Creative Director's visual-medium decisions with whatever is easiest in code.

## Order of authority during execution

1. **User direction outranks everything you infer.** If the request says "calm",
   "no zoom", "only the headline", execute exactly that.
2. **The brief's content meaning drives every cue.** Every entrance, hold and exit serves the
   spoken claim or contrast recorded in the treatment, never decoration.
3. **References supply visual and motion grammar** (placement, layering, timing feel, density).
   Compare against the staged reference frames in `public/refs/`. Never copy their content, footage,
   text or logos.
4. **Brand supplies identity**: real colors, fonts, logos and tone from `public/brand/`. Never
   invent a palette when a brand is present.

## Composition and hierarchy in frame

- One dominant element, one supporting element, and the speaker (as specified for that beat).
- Establish reading order before animating anything.
- Keep important text inside safe margins for the target platform UI.
- Contrast and scale carry hierarchy; motion supports hierarchy, it does not replace it.

## Timing, stagger, easing

- Tie entrances to the spoken word that earns them using word timestamps in `public/transcript.json`,
  not a metronome. A visual lands with, or slightly before, the word it illustrates.
- Stagger related elements by small, consistent offsets; unrelated elements do not move together.
- Prefer decelerating entrances and accelerating exits; use springs sparingly with enough damping
  to feel intentional.
- Hold long enough to be read: Arabic text needs generous dwell time.

## Layering, mattes and subject interaction

- Build depth consistently from layer order, scale, blur and shadow.
- Graphics placed behind the speaker require a real subject matte (`videoedit studio matte`).
  Never fake a silhouette.
- Never cover the speaker's face or mouth with graphics (unless the brief intentionally plays
  voice over full-frame visuals).
- Position typography and imagery in response to the subject, with clear crops and breathing room.

## Execution restraint and coherence

- Implement designed visuals only on the beats the brief marks for them; leave untouched speaker
  beats clean so visual rests and peaks actually register.
- Keep one coherent typographic, color, margin and easing family across the whole composition.
