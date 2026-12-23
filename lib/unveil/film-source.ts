import type { FilmSource } from "./film";

/**
 * What scripts/cut-unveil-film.sh cut, and where the parts sit in it.
 * Consecutive segments share a frame, so the playhead runs straight through.
 * The last one has no files of its own: the camera returns along the orbit, so
 * it reads the orbit's frames backwards.
 */
export const SEGMENTS = {
  pull: { from: 0, to: 139 },
  orbit: { from: 139, to: 248 },
  explode: { from: 248, to: 319 },
  assemble: { from: 319, to: 391 },
  // Stops one short: the frame it shares with the pull still shows a scrap of cloth.
  back: { from: 391, to: 499 },
} as const;

const file = (i: number) => {
  const n = i > SEGMENTS.back.from ? SEGMENTS.orbit.to - (i - SEGMENTS.back.from) : i;
  return String(n).padStart(3, "0");
};
const APART = SEGMENTS.explode.to;

export const FILM: FilmSource = {
  count: SEGMENTS.back.to + 1,
  width: 2560,
  height: 1440,
  tiers: [
    { width: 2560, url: (i) => `unveil/film/2k/f${file(i)}.webp` },
    { width: 1280, url: (i) => `unveil/film/1k/f${file(i)}.webp` },
  ],
  // Read off the fully exploded frame; the callouts are only up around it.
  anchors: {
    body: [[APART, 0.262, 0.285]],
    engine: [[APART, 0.375, 0.53]],
    cabin: [[APART, 0.545, 0.475]],
    wheel: [[APART, 0.848, 0.585]],
  },
  focus: { x: 0.49, y: 0.5 },
};
