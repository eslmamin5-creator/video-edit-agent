import React from "react";
import {Composition} from "remotion";
import {Main} from "./Main";
import meta from "../public/meta.json";

export const Root: React.FC = () => (
  <Composition
    id="Main"
    component={Main}
    durationInFrames={meta.durationInFrames}
    fps={meta.fps}
    width={meta.width}
    height={meta.height}
  />
);
