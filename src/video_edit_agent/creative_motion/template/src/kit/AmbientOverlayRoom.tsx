import React from "react";
import {AbsoluteFill, interpolate, random, useCurrentFrame, useVideoConfig} from "remotion";

export const MIN_ROOM_OPACITY = 0.72;

export type AmbientOverlayMode = "matrix" | "grid" | "particles" | "vignette";

export interface AmbientOverlayRoomProps {
  mode?: AmbientOverlayMode;
  /** Minimum preserved visibility of the speaker's real room (clamped to >= 0.72). */
  roomOpacity?: number;
  accentColor?: string;
  tintColor?: string;
  columns?: number;
  speed?: number;
  seed?: string;
  enterFrames?: number;
  exitStartFrame?: number;
  exitFrames?: number;
  style?: React.CSSProperties;
}

const MATRIX_GLYPHS = "01ABCDEF<>/\\|+*#";

export const AmbientOverlayRoom: React.FC<AmbientOverlayRoomProps> = ({
  mode = "matrix",
  roomOpacity = MIN_ROOM_OPACITY,
  accentColor = "#22C55E",
  tintColor = "#020617",
  columns = 18,
  speed = 1.0,
  seed = "ambient-room",
  enterFrames = 10,
  exitStartFrame,
  exitFrames = 10,
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();

  // Enforce safe room preservation floor (`roomOpacity >= 0.72` -> max overlay scrim <= 0.28)
  const safeRoomOpacity = Math.max(MIN_ROOM_OPACITY, Math.min(1, roomOpacity));
  const maxScrimOpacity = Number((1 - safeRoomOpacity).toFixed(4));

  const enterGain = interpolate(frame, [0, Math.max(1, enterFrames)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const exitGain =
    exitStartFrame !== undefined
      ? interpolate(frame, [exitStartFrame, exitStartFrame + Math.max(1, exitFrames)], [1, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        })
      : 1;
  const masterGain = enterGain * exitGain;

  const colCount = Math.max(6, Math.min(36, Math.round(columns)));
  const colSpacing = width / colCount;
  const tSec = (frame / Math.max(1, fps)) * speed;

  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        overflow: "hidden",
        opacity: masterGain,
        ...style,
      }}
    >
      {/* Subtle room-preserving tint scrim (strictly bounded by 1 - safeRoomOpacity <= 0.28) */}
      <AbsoluteFill
        style={{
          backgroundColor: tintColor,
          opacity: maxScrimOpacity,
        }}
      />

      {mode === "matrix" ? (
        <AbsoluteFill style={{opacity: Math.min(0.45, maxScrimOpacity + 0.16)}}>
          {Array.from({length: colCount}, (_, col) => {
            const colSpeed = 0.65 + random(`${seed}-spd-${col}`) * 1.1;
            const startOffset = random(`${seed}-off-${col}`) * height;
            const yHead = (startOffset + tSec * 240 * colSpeed) % (height + 320) - 160;
            const glyphStep = Math.floor(frame / 4);
            const streamChars = Array.from({length: 10}, (_, row) => {
              const r = random(`${seed}-g-${col}-${row}-${glyphStep}`);
              return MATRIX_GLYPHS[Math.floor(r * MATRIX_GLYPHS.length) % MATRIX_GLYPHS.length];
            }).join("\n");

            return (
              <pre
                key={col}
                style={{
                  position: "absolute",
                  left: Math.round(col * colSpacing),
                  top: Math.round(yHead),
                  margin: 0,
                  fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                  fontSize: 22,
                  lineHeight: 1.25,
                  color: accentColor,
                  textShadow: `0 0 10px ${accentColor}88`,
                  opacity: 0.35 + random(`${seed}-op-${col}`) * 0.45,
                }}
              >
                {streamChars}
              </pre>
            );
          })}
        </AbsoluteFill>
      ) : null}

      {mode === "grid" ? (
        <AbsoluteFill
          style={{
            opacity: Math.min(0.32, maxScrimOpacity + 0.08),
            backgroundImage: `linear-gradient(${accentColor}40 1px, transparent 1px), linear-gradient(90deg, ${accentColor}40 1px, transparent 1px)`,
            backgroundSize: "72px 72px",
            backgroundPosition: `0px ${Math.round((tSec * 28) % 72)}px`,
          }}
        />
      ) : null}

      {mode === "particles" ? (
        <AbsoluteFill>
          {Array.from({length: colCount}, (_, i) => {
            const baseX = random(`${seed}-px-${i}`) * width;
            const baseY = random(`${seed}-py-${i}`) * height;
            const radius = 3 + Math.round(random(`${seed}-pr-${i}`) * 7);
            const driftY = ((baseY - tSec * (40 + i * 3)) % height + height) % height;
            const driftX = baseX + Math.sin(tSec * 1.2 + i) * 18;
            return (
              <div
                key={i}
                style={{
                  position: "absolute",
                  left: Math.round(driftX),
                  top: Math.round(driftY),
                  width: radius * 2,
                  height: radius * 2,
                  borderRadius: "50%",
                  backgroundColor: accentColor,
                  opacity: 0.28 + random(`${seed}-po-${i}`) * 0.35,
                  boxShadow: `0 0 12px ${accentColor}88`,
                }}
              />
            );
          })}
        </AbsoluteFill>
      ) : null}

      {mode === "vignette" ? (
        <AbsoluteFill
          style={{
            background: `radial-gradient(circle at 50% 45%, transparent 45%, ${tintColor} 100%)`,
            opacity: Math.min(0.5, maxScrimOpacity + 0.2),
          }}
        />
      ) : null}
    </AbsoluteFill>
  );
};
