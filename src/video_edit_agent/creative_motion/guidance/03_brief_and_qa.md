# Brief first, then build, then look

## 1. Write `edit/creative/brief.md` before substantial work

Free markdown, your own words, no schema. Cover what you actually need to decide:

- what the video means and who it is for; the hook; how the story progresses
- the semantic beats (by timestamp) and the visual idea each deserves, or none
- visual metaphors the content suggests
- what the references actually do (composition, layering, rhythm) and what you
  will borrow from them as grammar, not content
- how the brand shows up (and where it deliberately stays quiet)
- pacing; which moments are plain and which are designed; how you vary them
- anything the user said that overrides your choices

Register the moments you will design in `edit/creative/moments.json` (id, start,
end, concept, why). Keep it short; it exists for previews, review and stale
detection, not as a design document.

## 2. Build

Write the TSX. Start with the strongest moment, not the whole video.

## 3. Look (the visual QA loop)

1. `videoedit studio render <video> --moment <id>` renders a preview range and a
   contact sheet of frames.
2. Open the frames. Look at them, at full size when needed.
3. Open the reference frames in `workspace/public/refs/` and compare honestly:
   hierarchy, spacing, layering, timing feel, restraint.
4. Name the weakness in plain words (crowded, late, flat, text fights the face,
   Arabic cramped, brand missing).
5. Change the TSX and render again.

Stop when the moment communicates the content and you would defend it. There is
no score; the tools only check technical validity (`videoedit studio lint`).

## Before saying a moment is done

- the speaker's face and mouth are visible
- Arabic text is exactly the words spoken or supplied, and fully on screen
- nothing is cut off at the platform's safe margins
- timing lines up with the words in `public/transcript.json`
