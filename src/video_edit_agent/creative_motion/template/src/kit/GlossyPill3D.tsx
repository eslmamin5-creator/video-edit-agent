import React from "react";
import {interpolate, spring, useCurrentFrame, useVideoConfig} from "remotion";

export interface GlossyPill3DProps {
  label: string;
  subtitle?: string;
  icon?: React.ReactNode;
  accentColor?: string;
  surfaceColor?: string;
  textColor?: string;
  fontFamily?: string;
  fontSize?: number;
  direction?: "rtl" | "ltr";
  enterDelayFrames?: number;
  tiltDeg?: number;
  style?: React.CSSProperties;
}

export const GlossyPill3D: React.FC<GlossyPill3DProps> = ({
  label,
  subtitle,
  icon,
  accentColor = "#38BDF8",
  surfaceColor = "rgba(15, 23, 42, 0.88)",
  textColor = "#F8FAFC",
  fontFamily = "system-ui, sans-serif",
  fontSize = 40,
  direction = "rtl",
  enterDelayFrames = 0,
  tiltDeg = 6,
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const local = frame - enterDelayFrames;

  if (local < 0) {
    return null;
  }

  const pop = spring({
    frame: local,
    fps,
    config: {damping: 13, stiffness: 210, mass: 0.75},
  });

  const scale = interpolate(pop, [0, 1], [0.76, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const translateY = interpolate(pop, [0, 1], [26, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const rotateX = interpolate(pop, [0, 1], [tiltDeg * 2.2, tiltDeg * 0.45], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const gentleFloatY = Math.sin((local / Math.max(1, fps)) * Math.PI * 1.4) * 3;
  const sheenLeft = interpolate(local, [4, 28], [-40, 140], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div
      style={{
        perspective: 900,
        display: "inline-flex",
        ...style,
      }}
    >
      <div
        dir={direction}
        style={{
          position: "relative",
          direction,
          display: "inline-flex",
          alignItems: "center",
          gap: 16,
          padding: "16px 34px",
          borderRadius: 999,
          background: `linear-gradient(180deg, rgba(255,255,255,0.16) 0%, ${surfaceColor} 44%, rgba(2,6,23,0.94) 100%)`,
          border: `2px solid ${accentColor}AA`,
          boxShadow: `0 10px 0 ${accentColor}44, 0 22px 42px rgba(0, 0, 0, 0.48), inset 0 2px 1px rgba(255, 255, 255, 0.36)`,
          transform: `translateY(${translateY + gentleFloatY}px) scale(${scale}) rotateX(${rotateX}deg)`,
          overflow: "hidden",
        }}
      >
        <div
          style={{
            position: "absolute",
            top: 0,
            bottom: 0,
            left: `${sheenLeft}%`,
            width: "28%",
            background: "linear-gradient(105deg, transparent 0%, rgba(255,255,255,0.28) 50%, transparent 100%)",
            pointerEvents: "none",
          }}
        />
        {icon ? <div style={{display: "flex", alignItems: "center"}}>{icon}</div> : null}
        <div style={{display: "flex", flexDirection: "column", gap: 2}}>
          <span
            style={{
              fontFamily,
              fontSize,
              fontWeight: 800,
              lineHeight: 1.35,
              letterSpacing: 0,
              color: textColor,
            }}
          >
            {label}
          </span>
          {subtitle ? (
            <span
              style={{
                fontFamily,
                fontSize: Math.max(18, Math.round(fontSize * 0.52)),
                fontWeight: 600,
                lineHeight: 1.35,
                letterSpacing: 0,
                color: accentColor,
              }}
            >
              {subtitle}
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
};
