# Asset planning

Plan assets BEFORE implementation. The concept leads; practicality follows.

## Possible sources

1. Supplied user footage / assets
2. Brand assets (logos, type, colours, guidelines)
3. Frames / details extracted from the source footage
4. Original product graphics
5. Cutouts / mattes
6. Licensed / approved imagery, if available
7. Generated images / illustrations
8. UI assets (real screenshots or recordings preferred)
9. Textures
10. 3D assets

## Principles

- **AI generation is a production capability, not a visual style.** Do not make
  a video look "AI-made" simply because generation exists. Generate only what
  the concept needs, in the visual world of the references.
- **Do not prematurely weaken a good idea** because matte/asset production is
  more work. Choose the best justified concept first. Then solve practicality.
- Prefer real, supplied or extracted material over invented material when it
  serves the idea equally well.
- Generated assets still follow the product's review rules: in the creative
  path (`--scope creative`, `creative_motion`) any cloud generation waits for
  the human approval gate, i.e. the user's explicit words for that asset,
  before anything is generated; never assume it. (The legacy edit-plan review
  applies to `--scope legacy` only.)
- List each needed asset with: what it is, why the idea needs it, preferred
  source, and an acceptable fallback (what the beat becomes if it is unavailable).
- Keep a single coherent material/grade across all sourced assets.
