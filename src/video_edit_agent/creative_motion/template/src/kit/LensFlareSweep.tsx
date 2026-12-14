import React from "react";
import {AbsoluteFill, Easing, interpolate, random, useCurrentFrame} from "remotion";

export interface LensFlareSweepProps {
  durationInFrames?: number;
  delayFrames?: number;
  color?: string;
  secondaryColor?: string;
  angleDeg?: number;
  intensity?: number;
  seed?: string;
  style?: React.CSSProperties;
}

export const LensFlareSweep: React.FC<LensFlareSweepProps> = ({
  durationInFrames = 24,
  delayFrames = 0,
  color = "#38BDF8",
  secondaryColor = "#F8FAFC",
  angleDeg = -14,
  intensity = 0.85,
  seed = "lens-flare-sweep",
  style,
}) => {
  const frame = useCurrentFrame();
  const local = frame - delayFrames;
  const dur = Math.max(4, Math.round(durationInFrames));

  if (local < 0 || local > dur) {
    return null;
  }

  const progress = interpolate(local, [0, dur], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.inOut(Easing.cubic),
  });

  const envelope = interpolate(progress, [0, 0.25, 0.72, 1], [0, 1, 0.9, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const sweepX = interpolate(progress, [0, 1], [-35, 135], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const clampedIntensity = Math.max(0, Math.min(1, intensity)) * envelope;
  const ghosts = [0, 1, 2].map((idx) => {
    const jitter = (random(`${seed}-ghost-${idx}`) - 0.5) * 14;
    const size = 44 + Math.round(random(`${seed}-size-${idx}`) * 70);
    const offsetPct = 100 - sweepX + (idx - 1) * 18 + jitter;
    return {idx, size, offsetPct};
  });

  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        mixBlendMode: "screen",
        overflow: "hidden",
        opacity: clampedIntensity,
        ...style,
      }}
    >
      <div
        style={{
          position: "absolute",
          inset: "-25%",
          transform: `rotate(${angleDeg}deg)`,
        }}
      >
        <div
          style={{
            position: "absolute",
            top: "50%",
            left: `${sweepX}%`,
            width: "26%",
            height: "150%",
            transform: "translate(-50%, -50%)",
            background: `linear-gradient(90deg, transparent 0%, ${color}66 38%, ${secondaryColor}EE 50%, ${color}66 62%, transparent 100%)`,
            filter: "blur(24px)",
          }}
        />
        <div
          style={{
            position: "absolute",
            top: "50%",
            left: `${sweepX}%`,
            width: "56%",
            height: 10,
            transform: "translate(-50%, -50%)",
            background: `linear-gradient(90deg, transparent 0%, ${color}BB 35%, ${secondaryColor} 50%, ${color}BB 65%, transparent 100%)`,
            filter: "blur(3px)",
          }}
        />
        {ghosts.map((g) => (
          <div
            key={g.idx}
            style={{
              position: "absolute",
              top: "50%",
              left: `${g.offsetPct}%`,
              width: g.size,
              height: g.size,
              borderRadius: "50%",
              transform: "translate(-50%, -50%)",
              background: `radial-gradient(circle, ${secondaryColor}99 0%, ${color}44 45%, transparent 72%)`,
              opacity: 0.55,
            }}
          />
        ))}
      </div>
    </AbsoluteFill>
  );
};
