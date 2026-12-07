import React from "react";
import {AbsoluteFill, OffthreadVideo, staticFile} from "remotion";

// Starting point: the clean video, untouched. Everything designed goes on top of it.
// public/transcript.json holds words on this same (clean) timeline.
export const Main: React.FC = () => (
  <AbsoluteFill style={{backgroundColor: "black"}}>
    <OffthreadVideo src={staticFile("clean.mp4")} />
  </AbsoluteFill>
);
