# Nocturne · 458 Italia — The Unveiling

A pinned, scroll-controlled film: the owner's Ferrari 458 Italia under a silk
cover, the cover drawn off as you scroll, the camera coming round to its flank,
the car taken apart and put back together. The scroll position is the playhead:
stop and it stops, scroll back and it runs backwards.

Route: **`/unveil`**. Static build: `npm run build:unveil` →
`public/unveil-standalone.html` (keep `public/unveil/` next to it).

## Where the picture comes from

Every frame is AI-generated from one photograph
(`public/unveil/reference/ferrari-458.jpg`):

1. The photo was composited into the showroom
   (`public/unveil/showroom/ferrari-458-showroom.webp`), then widened to 16:9.
2. From that master, three more stills: the car under its cover, the side
   profile, and the exploded view.
3. Four clips were rendered between those stills at 2560 × 1440: the pull, the
   orbit, and two takes of the car coming apart. Each opens and closes on a
   shared still, so they join into one move. The reassembly is the second
   take run backwards, and the camera returns along the orbit; clips that
   generated the return directly let the room's walls morph.
4. `scripts/cut-unveil-film.sh` cut them into WebP frames.

What that means in practice:

| Element | Today | What would make it exact |
|---|---|---|
| **The car** | Front three-quarter follows the photo closely. The side is the image model's reading of the same car. | Photos of this car from the side, rear and rear three-quarter. |
| **The cover** | Generated footage. No cloth physics was simulated. | A filmed cover pull, or a Houdini / Marvelous Designer simulation over a scan. |
| **Chassis and engine** | A plausible illustration, not an engineering reference. | Licensed Ferrari cutaway imagery, or a CAD-grade model. |
| **Sound** | None. | A recording of the car, and a fabric slide. |

## How it works

`lib/unveil/timeline.ts` is one GSAP timeline, ten beats long, scrubbed by one
`ScrollTrigger` that pins the stage for 9 viewport heights. It tweens three film
numbers (`frame`, `zoom`, `keep`) and all the type. `lib/unveil/film.ts` paints the
still nearest `frame` on a canvas.

- **Loading** is coarse to fine: the ends, then every 32nd frame, every 16th,
  and so on, then whatever is nearest the playhead. The whole move can be
  scrubbed long before the last frame lands.
- **Two sizes**: 2560 px and 1280 px. The player picks by screen width × pixel
  ratio.
- **Decoding** happens off the main thread for the ten frames either side of the
  playhead.
- **Portrait screens** shrink the frame until the whole car fits, and fade its
  top and bottom edges into the page.
- **Reduced motion** removes the scrub smoothing. The film still follows the
  scroll, because that is motion the reader drives.

## Replacing the footage

```
./scripts/cut-unveil-film.sh pull.mp4@0.25-7.95:140 orbit.mp4@0-6.5:110 \
  explode.mp4@0.1-4.3:72 ~explode2.mp4@0.05-4.4:72
```

`@start-end` trims, `:n` sets the frame count, `~` runs a clip backwards. Put
the printed segment numbers into
`lib/unveil/film-source.ts`, then set the callout `anchors` for the exploded
frames (x and y as fractions of the frame).

## Files

```
app/unveil/            route: layout (fonts), page, stylesheet, this README
components/unveil/     Unveil.tsx — markup, refs, the one effect that wires it
lib/unveil/
  film.ts              frame loader and canvas player
  film-source.ts       frame count, segments, callout anchors
  timeline.ts          the ten-beat GSAP timeline + ScrollTrigger pin
  content.ts           copy, specs, asset notes
  standalone.tsx       entry for the static build
public/unveil/film/    the frames, 2k/ and 1k/
scripts/cut-unveil-film.sh, scripts/build-unveil-standalone.mjs
scripts/pack-unveil-artifact.mjs   the static build with its frames bundled, for
                       hosts that limit how many files a page may have
```
