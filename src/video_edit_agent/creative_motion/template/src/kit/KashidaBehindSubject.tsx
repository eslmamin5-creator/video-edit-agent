import React from "react";
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from "remotion";
import {applyBehindSubjectKashida, behindSubjectYLayout} from "../arabicKashida";

export interface KashidaBehindSubjectProps {
  text: string;
  kashidaCount?: number;
  headTopRatio?: number;
  disableKashida?: boolean;
  color?: string;
  strokeColor?: string;
  glowColor?: string;
  fontFamily?: string;
  fontSize?: number;
  enterDelayFrames?: number;
  exitStartFrame?: number;
  exitDurationFrames?: number;
  direction?: "rtl" | "ltr";
  style?: React.CSSProperties;
}

export const KashidaBehindSubject: React.FC<KashidaBehindSubjectProps> = ({
  text,
  kashidaCount,
  headTopRatio,
  disableKashida = false,
  color = "#FFFFFF",
  strokeColor = "rgba(15, 23, 42, 0.35)",
  glowColor = "rgba(56, 189, 248, 0.35)",
  fontFamily = "system-ui, sans-serif",
  fontSize = 148,
  enterDelayFrames = 0,
  exitStartFrame,
  exitDurationFrames = 8,
  direction = "rtl",
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps, height} = useVideoConfig();

  const layout = behindSubjectYLayout(text, height, {kashidaCount, headTopRatio});
  const displayText = disableKashida
    ? text
    : applyBehindSubjectKashida(text, {kashidaCount});

  const localFrame = frame - enterDelayFrames;
  if (localFrame < 0) {
    return null;
  }

  const enter = spring({
    frame: localFrame,
    fps,
    config: {damping: 15, stiffness: 190, mass: 0.8},
  });

  const scale = interpolate(enter, [0, 1], [0.86, 1.0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const translateY = interpolate(enter, [0, 1], [34, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  let opacity = interpolate(enter, [0, 0.55], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  if (exitStartFrame !== undefined) {
    const exitFade = interpolate(
      frame,
      [exitStartFrame, exitStartFrame + Math.max(1, exitDurationFrames)],
      [1, 0],
      {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
    );
    opacity *= exitFade;
  }

  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        alignItems: "center",
        ...style,
      }}
    >
      <div
        dir={direction}
        style={{
          position: "absolute",
          top: layout.yPx,
          left: "5%",
          right: "5%",
          direction,
          textAlign: "center",
          fontFamily,
          fontSize,
          fontWeight: 900,
          lineHeight: 1.35,
          letterSpacing: 0,
          color,
          opacity,
          transform: `translateY(${translateY}px) scale(${scale})`,
          textShadow: `0 10px 36px ${glowColor}, 0 4px 14px ${strokeColor}`,
          paddingBlock: 12,
        }}
      >
        {displayText}
      </div>
    </AbsoluteFill>
  );
};
