/**
 * Copy for the showroom page. Nocturne Automobili is a fictional showroom;
 * the car is a real Ferrari 458 Italia and its figures are the factory's.
 */

export const MARQUE = {
  name: "Nocturne",
  wordmark: "NOCTURNE",
  tagline: "Automobili",
  model: "458 Italia",
  year: "2009–2015",
  strap: "Mid-engined. Naturally aspirated. Rosso Corsa.",
};

export const CHAPTER_COPY = {
  cover: {
    kicker: "01 — Under cover",
    lines: ["One car.", "One sheet of silk.", "Scroll to lift it."],
  },
  reveal: {
    kicker: "02 — The reveal",
    display: "458 Italia",
    lines: ["Ferrari · 4.5 L V8 · 9,000 rpm"],
  },
  anatomy: {
    kicker: "03 — Anatomy",
    lines: ["Body, chassis, corners.", "Nothing hidden behind a bumper."],
  },
  assembly: {
    kicker: "04 — Assembly",
    lines: ["Every part finds its seat.", "One shape again."],
  },
  finale: {
    display: "Nocturne",
    lines: ["458 Italia in Rosso Corsa, yellow calipers."],
    cta: "Book a viewing",
  },
};

export type Callout = {
  /** Key into FILM.anchors (lib/unveil/film-source.ts). */
  anchor: "body" | "engine" | "cabin" | "wheel";
  /** Which way the label sits from its point. */
  side: "left" | "right" | "up";
  title: string;
  detail: string;
};

export const CALLOUTS: Callout[] = [
  { anchor: "body", side: "left", title: "Aluminium body", detail: "Panels by Scaglietti" },
  { anchor: "engine", side: "left", title: "4.5 L V8", detail: "570 cv at 9,000 rpm" },
  { anchor: "cabin", side: "right", title: "Cabin", detail: "Two seats, tan leather" },
  { anchor: "wheel", side: "up", title: "Corner", detail: "Forged, five double spokes" },
];

export const SPECS: Array<{ label: string; value: string; note?: string }> = [
  { label: "Engine", value: "4,497 cc V8", note: "naturally aspirated, mid-rear" },
  { label: "Power", value: "570 cv", note: "419 kW at 9,000 rpm" },
  { label: "Torque", value: "540 Nm", note: "at 6,000 rpm" },
  { label: "0–100 km/h", value: "3.4 s" },
  { label: "Top speed", value: "325 km/h" },
  { label: "Gearbox", value: "7-speed F1 dual-clutch" },
  { label: "Dry weight", value: "1,380 kg" },
  { label: "Length", value: "4,527 mm" },
  { label: "Width", value: "1,937 mm" },
  { label: "Height", value: "1,213 mm" },
  { label: "Produced", value: "2009–2015", note: "Maranello" },
];

export type Photo = { src: string; alt: string; caption: string; fallback?: string };

/**
 * The hero photograph: the owner's 458 composited into the showroom by an AI
 * image edit (1600 px WebP). Served from the site; the image service's CDN
 * copy is the fallback for a host that does not carry the file.
 */
export const SHOWROOM_PHOTO = {
  src: "unveil/showroom/ferrari-458-showroom.webp",
  fallback:
    "https://d8j0ntlcm91z4.cloudfront.net/user_3FF4sUHGETln9sIK24fQ8Tj9Uky/hf_20261025_191910_29a9fb82-5fd5-4052-9734-b288b0acadd9.png",
  alt: "Red Ferrari 458 Italia in a dark showroom with a polished reflective floor",
};

/**
 * The owner's photographs. The first is the original; the second is the
 * same car composited into a showroom by an AI image edit. Both are served
 * from public/unveil; a photo that fails to load hides its figure.
 */
export const PHOTOS: Photo[] = [
  {
    src: "unveil/reference/ferrari-458.jpg",
    alt: "Red Ferrari 458 Italia photographed outdoors, front three-quarter view",
    caption: "As photographed",
  },
  {
    src: SHOWROOM_PHOTO.src,
    fallback: SHOWROOM_PHOTO.fallback,
    alt: "The same Ferrari 458 Italia composited into a dark indoor showroom",
    caption: "In the showroom (AI composite)",
  },
];

/**
 * What on this page is real, what is generated, and what would replace it.
 */
export const ASSET_NOTES: Array<{ what: string; now: string; upgrade: string; where: string }> = [
  {
    what: "The car",
    now: "AI-rendered from the owner's photograph. The front three-quarter view follows the photo closely; the side view is the image model's reading of the same car.",
    upgrade: "Photographs of this car from the side, rear and rear three-quarter, so every angle is matched to the real one.",
    where: "public/unveil/film",
  },
  {
    what: "The cover",
    now: "Generated footage of a silk cover being drawn off. It looks like cloth because the video model has seen cloth; no physics was simulated.",
    upgrade: "A filmed cover pull on the real car, or a Houdini or Marvelous Designer simulation over a scan of it.",
    where: "scripts/cut-unveil-film.sh",
  },
  {
    what: "Under the skin",
    now: "An illustration. The chassis, engine and suspension are plausible for a 458 but are not this car's actual parts or an engineering reference.",
    upgrade: "Ferrari workshop or cutaway imagery, licensed, or a CAD-grade 458 model.",
    where: "public/unveil/film",
  },
  {
    what: "Sound",
    now: "None.",
    upgrade: "A recording of this car's cold start and idle, and a fabric slide.",
    where: "components/unveil/Unveil.tsx",
  },
];
