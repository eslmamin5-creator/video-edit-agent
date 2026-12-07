# Treatment output

Write the treatment as free Markdown. It is a document for people and for the
Motion Graphics / Remotion skill, not a schema. Do not emit JSON, enums or
code-facing identifiers.

Use this structure:

```markdown
# CREATIVE TREATMENT

## Communication Summary
What the video must achieve, for whom, in what tone.

## Reference Grammar
For each important characteristic:
- <characteristic>: USE / ADAPT / DO NOT USE — reason

## Caption Decision
INCLUDE / EXCLUDE / ASK_USER — reason (never silently omitted)

## Whole-video Art Direction
- Subject treatment
- Colour roles
- Material language
- Rhythm / density
- Recurring motifs
- Asset plan
- Sound approach

## Timeline Storyboard
For every important beat:
- TIME RANGE
- SPOKEN IDEA
- MEANING
- COMMUNICATION PURPOSE
- CHOSEN VISUAL MEDIUM
- VISUAL CONCEPT
- REFERENCE CONNECTION
- SPEAKER TREATMENT
- TYPOGRAPHY ROLE
- ASSET PLAN
- MOTION: entrance / build / hold / transformation / exit
- SOUND RELATIONSHIP
- WHY THIS IS STRONGER THAN A GENERIC OVERLAY
- STRONGER ALTERNATIVE CONSIDERED (when applicable)
- AVOID

## Art Direction Self-Challenge
Contradiction audit, taste questions, generic-solution check, anything
removed for being decorative.

## Handoff
Creative direction is complete.
Execution may begin.
```

## After the treatment

- Load/use the Motion Graphics / Remotion skill: the repo-owned Remotion
  execution contract in `src/video_edit_agent/creative_motion/guidance/`, the
  only reference for HOW (never a conflicting external skill such as
  `video-ad-editor` or `remotion-best-practices`). It chooses
  implementation: sequencing, markup, transitions, animation primitives, font
  implementation, masks, 3D implementation where supported, captions, assets,
  preview mechanics. Do not micromanage code here.
- Execution then follows the existing product workflow: internal QA →
  READY_FOR_REVIEW → captions in chat if active → targeted screenshots/previews
  → Remotion Studio live review → STOP. Only the user approves.
