import React from "react";
import {interpolate, spring, useCurrentFrame, useVideoConfig} from "remotion";

export interface StudioPromptRevealProps {
  promptText: string;
  badgeLabel?: string;
  direction?: "rtl" | "ltr";
  startFrame?: number;
  wordsPerSecond?: number;
  accentColor?: string;
  backgroundColor?: string;
  textColor?: string;
  fontFamily?: string;
  fontSize?: number;
  style?: React.CSSProperties;
}

const LATIN_PHRASE_RE = /([A-Za-z][A-Za-z0-9.+/_-]*(?:[ \t]+[A-Za-z0-9][A-Za-z0-9.+/_-]*)*)/g;

function renderBiDiSafeSegments(text: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null = LATIN_PHRASE_RE.exec(text);
  let keyIdx = 0;

  while (match !== null) {
    if (match.index > lastIndex) {
      parts.push(
        <React.Fragment key={`t-${keyIdx++}`}>
          {text.slice(lastIndex, match.index)}
        </React.Fragment>,
      );
    }
    const latinChunk = match[0];
    parts.push(
      <bdi
        key={`l-${keyIdx++}`}
        dir="ltr"
        style={{
          whiteSpace: "nowrap",
          display: "inline-block",
          unicodeBidi: "isolate",
        }}
      >
        {latinChunk}
      </bdi>,
    );
    lastIndex = match.index + latinChunk.length;
    match = LATIN_PHRASE_RE.exec(text);
  }

  LATIN_PHRASE_RE.lastIndex = 0;
  if (lastIndex < text.length) {
    parts.push(<React.Fragment key={`t-${keyIdx++}`}>{text.slice(lastIndex)}</React.Fragment>);
  }
  return parts;
}

export const StudioPromptReveal: React.FC<StudioPromptRevealProps> = ({
  promptText,
  badgeLabel,
  direction = "rtl",
  startFrame = 0,
  wordsPerSecond = 8,
  accentColor = "#38BDF8",
  backgroundColor = "rgba(15, 23, 42, 0.90)",
  textColor = "#F8FAFC",
  fontFamily = "system-ui, sans-serif",
  fontSize = 36,
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const local = frame - startFrame;

  if (local < 0) {
    return null;
  }

  const enter = spring({
    frame: local,
    fps,
    config: {damping: 16, stiffness: 200, mass: 0.75},
  });

  const translateY = interpolate(enter, [0, 1], [24, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const opacity = interpolate(enter, [0, 0.5], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Reveal by whole words (preserves connected Arabic glyph shaping)
  const words = promptText.trim().split(/\s+/).filter(Boolean);
  const revealedCount = Math.min(
    words.length,
    Math.max(1, Math.floor((local / Math.max(1, fps)) * Math.max(1, wordsPerSecond)) + 1),
  );
  const visibleText = words.slice(0, revealedCount).join(" ");
  const cursorVisible = Math.floor(local / Math.max(1, Math.round(fps * 0.25))) % 2 === 0;

  return (
    <div
      dir={direction}
      style={{
        direction,
        display: "inline-flex",
        flexDirection: "column",
        gap: 12,
        width: "fit-content",
        minWidth: 280,
        maxWidth: "88%",
        boxSizing: "border-box",
        padding: "22px 30px",
        borderRadius: 22,
        backgroundColor,
        border: `1.5px solid ${accentColor}88`,
        boxShadow: "0 18px 44px rgba(0, 0, 0, 0.45)",
        transform: `translateY(${translateY}px)`,
        opacity,
        overflow: "visible",
        ...style,
      }}
    >
      {badgeLabel ? (
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            alignSelf: "flex-start",
          }}
        >
          <span
            style={{
              width: 10,
              height: 10,
              borderRadius: "50%",
              backgroundColor: accentColor,
              display: "inline-block",
            }}
          />
          <span
            style={{
              fontFamily,
              fontSize: Math.max(16, Math.round(fontSize * 0.48)),
              fontWeight: 700,
              color: accentColor,
              whiteSpace: "nowrap",
              letterSpacing: 0,
            }}
          >
            {badgeLabel}
          </span>
        </div>
      ) : null}

      <div
        style={{
          fontFamily,
          fontSize,
          fontWeight: 700,
          lineHeight: 1.5,
          letterSpacing: 0,
          color: textColor,
          wordBreak: "keep-all",
          overflowWrap: "break-word",
          paddingBlock: 4,
        }}
      >
        {renderBiDiSafeSegments(visibleText)}
        <span
          style={{
            display: "inline-block",
            width: 3,
            height: "0.95em",
            verticalAlign: "-0.12em",
            marginInlineStart: 6,
            backgroundColor: accentColor,
            opacity: cursorVisible ? 1 : 0,
          }}
        />
      </div>
    </div>
  );
};
