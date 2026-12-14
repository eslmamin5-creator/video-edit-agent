import React from "react";
import {AbsoluteFill, Easing, interpolate, spring, useCurrentFrame, useVideoConfig} from "remotion";

export interface KineticIntercutIntroProps {
  items: string[];
  framesPerItem?: number;
  accentColor?: string;
  textColor?: string;
  backgroundColor?: string;
  fontFamily?: string;
  fontSize?: number;
  direction?: "rtl" | "ltr";
  style?: React.CSSProperties;
}

export const KineticIntercutIntro: React.FC<KineticIntercutIntroProps> = ({
  items,
  framesPerItem = 10,
  accentColor = "#22D3EE",
  textColor = "#F8FAFC",
  backgroundColor = "rgba(9, 13, 24, 0.86)",
  fontFamily = "system-ui, sans-serif",
  fontSize = 96,
  direction = "rtl",
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();

  if (!items.length) {
    return null;
  }

  const step = Math.max(4, Math.round(framesPerItem));
  const rawIdx = Math.floor(frame / step);
  if (rawIdx < 0 || rawIdx >= items.length) {
    return null;
  }

  const localFrame = frame - rawIdx * step;
  const word = items[rawIdx];
  const isAccentBeat = rawIdx % 2 === 1;

  const pop = spring({
    frame: localFrame,
    fps,
    config: {damping: 14, stiffness: 260, mass: 0.7},
  });

  const scale = interpolate(pop, [0, 1], [1.24, 1.0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const translateY = interpolate(pop, [0, 1], [28, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const exitOpacity = interpolate(localFrame, [Math.max(0, step - 3), step], [1, 0.15], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });
  const barWidth = interpolate(localFrame, [0, Math.max(2, Math.floor(step * 0.65))], [0, 100], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  return (
    <AbsoluteFill
      style={{
        backgroundColor,
        justifyContent: "center",
        alignItems: "center",
        padding: "0 8%",
        ...style,
      }}
    >
      <div
        dir={direction}
        style={{
          direction,
          textAlign: "center",
          transform: `translateY(${translateY}px) scale(${scale})`,
          opacity: exitOpacity,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 18,
          maxWidth: "92%",
        }}
      >
        <div
          style={{
            fontFamily,
            fontSize,
            fontWeight: 800,
            lineHeight: 1.35,
            letterSpacing: direction === "rtl" ? 0 : -1,
            color: isAccentBeat ? accentColor : textColor,
            textShadow: isAccentBeat
              ? `0 12px 38px ${accentColor}55`
              : "0 12px 32px rgba(0, 0, 0, 0.45)",
            paddingBlock: 8,
          }}
        >
          {word}
        </div>
        <div
          style={{
            width: `${barWidth}%`,
            maxWidth: 260,
            height: 6,
            borderRadius: 999,
            backgroundColor: accentColor,
            opacity: 0.9,
          }}
        />
      </div>
    </AbsoluteFill>
  );
};
