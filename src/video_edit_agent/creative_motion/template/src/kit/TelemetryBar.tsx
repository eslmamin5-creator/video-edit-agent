import React from "react";
import {interpolate, useCurrentFrame, useVideoConfig} from "remotion";

export interface TelemetryBarProps {
  label: string;
  valueText?: string;
  /** Optional 0..1 progress override; defaults to current composition progress. */
  progress?: number;
  accentColor?: string;
  backgroundColor?: string;
  textColor?: string;
  fontFamily?: string;
  direction?: "rtl" | "ltr";
  position?: "top" | "bottom";
  style?: React.CSSProperties;
}

export const TelemetryBar: React.FC<TelemetryBarProps> = ({
  label,
  valueText,
  progress,
  accentColor = "#22D3EE",
  backgroundColor = "rgba(15, 23, 42, 0.78)",
  textColor = "#F8FAFC",
  fontFamily = "system-ui, sans-serif",
  direction = "rtl",
  position = "top",
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();

  const rawProgress =
    progress !== undefined
      ? progress
      : frame / Math.max(1, durationInFrames - 1);
  const clamped = Math.max(0, Math.min(1, rawProgress));
  const enterOpacity = interpolate(frame, [0, 8], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const pulse = 0.55 + 0.45 * Math.sin((frame / Math.max(1, fps)) * Math.PI * 2.5);

  return (
    <div
      dir={direction}
      style={{
        position: "absolute",
        left: "6%",
        right: "6%",
        ...(position === "top" ? {top: "4.5%"} : {bottom: "6%"}),
        direction,
        display: "flex",
        flexDirection: "column",
        gap: 10,
        padding: "14px 22px",
        borderRadius: 16,
        backgroundColor,
        border: `1px solid ${accentColor}55`,
        backdropFilter: "blur(8px)",
        opacity: enterOpacity,
        ...style,
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
        }}
      >
        <div style={{display: "inline-flex", alignItems: "center", gap: 10}}>
          <span
            style={{
              width: 10,
              height: 10,
              borderRadius: "50%",
              backgroundColor: accentColor,
              opacity: pulse,
              boxShadow: `0 0 10px ${accentColor}`,
            }}
          />
          <span
            style={{
              fontFamily,
              fontSize: 24,
              fontWeight: 700,
              lineHeight: 1.35,
              letterSpacing: 0,
              color: textColor,
            }}
          >
            {label}
          </span>
        </div>
        {valueText ? (
          <bdi
            dir="ltr"
            style={{
              fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
              fontSize: 22,
              fontWeight: 700,
              color: accentColor,
              whiteSpace: "nowrap",
            }}
          >
            {valueText}
          </bdi>
        ) : null}
      </div>

      <div
        style={{
          width: "100%",
          height: 6,
          borderRadius: 999,
          backgroundColor: "rgba(255, 255, 255, 0.16)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            width: `${Math.round(clamped * 1000) / 10}%`,
            height: "100%",
            borderRadius: 999,
            backgroundColor: accentColor,
          }}
        />
      </div>
    </div>
  );
};
