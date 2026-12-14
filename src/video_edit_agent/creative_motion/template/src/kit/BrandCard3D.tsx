import React from "react";
import {Img, interpolate, spring, useCurrentFrame, useVideoConfig} from "remotion";

export interface BrandCard3DProps {
  title: string;
  tagline?: string;
  handle?: string;
  /** Optional resolved logo image URL passed by the caller when a brand logo asset exists. */
  logoSrc?: string;
  accentColor?: string;
  surfaceColor?: string;
  textColor?: string;
  fontFamily?: string;
  direction?: "rtl" | "ltr";
  enterDelayFrames?: number;
  style?: React.CSSProperties;
}

export const BrandCard3D: React.FC<BrandCard3DProps> = ({
  title,
  tagline,
  handle,
  logoSrc,
  accentColor = "#38BDF8",
  surfaceColor = "rgba(15, 23, 42, 0.92)",
  textColor = "#F8FAFC",
  fontFamily = "system-ui, sans-serif",
  direction = "rtl",
  enterDelayFrames = 0,
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const local = frame - enterDelayFrames;

  if (local < 0) {
    return null;
  }

  const enter = spring({
    frame: local,
    fps,
    config: {damping: 14, stiffness: 170, mass: 0.9},
  });

  const scale = interpolate(enter, [0, 1], [0.82, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const enterRotateY = interpolate(enter, [0, 1], [-18, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const idleTiltY = Math.sin((local / Math.max(1, fps)) * Math.PI * 0.9) * 3.5;
  const idleTiltX = Math.cos((local / Math.max(1, fps)) * Math.PI * 0.7) * 2.0;
  const sheenPos = interpolate(local, [6, 36], [-35, 135], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div
      style={{
        perspective: 1100,
        display: "inline-flex",
        ...style,
      }}
    >
      <div
        dir={direction}
        style={{
          position: "relative",
          direction,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          textAlign: "center",
          gap: 16,
          minWidth: 420,
          maxWidth: 760,
          padding: "38px 46px",
          borderRadius: 30,
          background: `linear-gradient(155deg, rgba(255,255,255,0.12) 0%, ${surfaceColor} 45%, rgba(2,6,23,0.96) 100%)`,
          border: `2px solid ${accentColor}99`,
          boxShadow: `0 16px 0 ${accentColor}38, 0 32px 64px rgba(0, 0, 0, 0.55), inset 0 2px 2px rgba(255, 255, 255, 0.25)`,
          transform: `scale(${scale}) rotateY(${enterRotateY + idleTiltY}deg) rotateX(${idleTiltX}deg)`,
          overflow: "hidden",
        }}
      >
        <div
          style={{
            position: "absolute",
            inset: 0,
            background: `linear-gradient(115deg, transparent ${sheenPos - 18}%, rgba(255,255,255,0.18) ${sheenPos}%, transparent ${sheenPos + 18}%)`,
            pointerEvents: "none",
          }}
        />
        {logoSrc ? (
          <Img
            src={logoSrc}
            style={{
              height: 86,
              width: "auto",
              objectFit: "contain",
              filter: "drop-shadow(0 6px 18px rgba(0,0,0,0.4))",
            }}
          />
        ) : null}
        <div
          style={{
            fontFamily,
            fontSize: 54,
            fontWeight: 900,
            lineHeight: 1.35,
            letterSpacing: 0,
            color: textColor,
          }}
        >
          {title}
        </div>
        {tagline ? (
          <div
            style={{
              fontFamily,
              fontSize: 30,
              fontWeight: 600,
              lineHeight: 1.45,
              letterSpacing: 0,
              color: "rgba(248, 250, 252, 0.86)",
            }}
          >
            {tagline}
          </div>
        ) : null}
        {handle ? (
          <bdi
            dir="ltr"
            style={{
              fontFamily,
              fontSize: 26,
              fontWeight: 700,
              color: accentColor,
              whiteSpace: "nowrap",
              padding: "6px 18px",
              borderRadius: 999,
              backgroundColor: `${accentColor}1F`,
              border: `1px solid ${accentColor}66`,
            }}
          >
            {handle}
          </bdi>
        ) : null}
      </div>
    </div>
  );
};
