import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import type { FilmParams } from "./film";
import { SEGMENTS } from "./film-source";

/**
 * The sequence.
 *
 * One GSAP timeline, ten beats long, scrubbed by one ScrollTrigger that pins
 * the stage for `SCROLL_LENGTH` viewport-heights. The film's playhead and
 * every line of type on top of it are tweens on this timeline, so the cloth,
 * the car, the camera and the copy are phase-locked and reverse together when
 * the user scrolls back.
 *
 * Positions are absolute (in beats) rather than chained, so a beat can be
 * moved without the ones after it sliding.
 */

gsap.registerPlugin(ScrollTrigger);

export const TOTAL = 10;
/** How far the user scrolls while the stage is pinned, in viewport heights. */
export const SCROLL_LENGTH = 9;

export const CHAPTERS = [
  { id: "cover", at: 0.0, index: "01", title: "Under cover" },
  { id: "reveal", at: 3.4, index: "02", title: "The reveal" },
  { id: "anatomy", at: 5.3, index: "03", title: "Anatomy" },
  { id: "assembly", at: 7.3, index: "04", title: "Assembly" },
] as const;

export type ChapterId = (typeof CHAPTERS)[number]["id"];

export type TimelineDom = {
  /** The section ScrollTrigger pins. */
  trigger: HTMLElement;
  cue: HTMLElement | null;
  chapters: Partial<Record<ChapterId | "finale", HTMLElement | null>>;
  callouts: HTMLElement[];
  onUpdate?: (progress: number, chapter: number) => void;
};

const HIDE_BELOW = "inset(0% 0% 100% 0%)";
// Open a little past the box, so descenders are never shaved off.
const SHOW = "inset(-20% -5% -20% -5%)";
const HIDE_ABOVE = "inset(100% 0% 0% 0%)";

export function buildTimeline(p: FilmParams, dom: TimelineDom, opts: { reducedMotion?: boolean } = {}) {
  const tl = gsap.timeline({
    defaults: { ease: "none" },
    scrollTrigger: {
      trigger: dom.trigger,
      start: "top top",
      end: () => `+=${window.innerHeight * SCROLL_LENGTH}`,
      scrub: opts.reducedMotion ? true : 0.8,
      pin: true,
      anticipatePin: 1,
      invalidateOnRefresh: true,
      onUpdate: (st) => {
        const t = st.progress * TOTAL;
        let ch = 0;
        for (let i = 0; i < CHAPTERS.length; i++) if (t >= CHAPTERS[i].at) ch = i;
        dom.onUpdate?.(st.progress, ch);
      },
    },
  });

  // Keep the timeline exactly TOTAL beats long whatever the last tween is.
  tl.set({}, {}, TOTAL);

  /* ── The film ─────────────────────────────────────────────────────────── */
  // Linear in scroll: the footage already carries its own easing, and a
  // second curve on top would make equal scrolls move the car unequally.
  const { pull, orbit, explode, assemble, back } = SEGMENTS;
  p.frame = pull.from;
  p.zoom = 1.06;
  p.keep = 0.66;
  // 0–3.6 · a slow settle on the covered car, and the cover comes off.
  tl.to(p, { zoom: 1, duration: 1.4, ease: "sine.inOut" }, 0);
  tl.to(p, { frame: pull.to, duration: 3.3 }, 0.3);
  // 3.6–5.3 · the camera comes round to the flank.
  tl.to(p, { frame: orbit.to, duration: 1.7 }, 3.6);
  tl.to(p, { keep: 0.8, duration: 1.7, ease: "sine.inOut" }, 3.6);
  // 5.3–6.6 · body up, wheels out. A slow push-in carries the callouts.
  tl.to(p, { frame: explode.to, duration: 1.3 }, 5.3);
  tl.to(p, { keep: 0.88, duration: 1.0, ease: "sine.inOut" }, 5.3);
  tl.to(p, { zoom: 1.04, duration: 1.0, ease: "sine.inOut" }, 6.4);
  // 7.3–9.4 · everything finds its seat, and the camera goes back round.
  tl.to(p, { zoom: 1, duration: 0.8, ease: "sine.inOut" }, 7.4);
  tl.to(p, { frame: assemble.to, duration: 1.1 }, 7.3);
  tl.to(p, { frame: back.to, duration: 1.1 }, 8.4);
  tl.to(p, { keep: 0.66, duration: 1.1, ease: "sine.inOut" }, 8.4);
  tl.to(p, { zoom: 1.06, duration: 0.6, ease: "sine.out" }, 9.4);

  /* ── Type ─────────────────────────────────────────────────────────────── */
  if (dom.cue) {
    gsap.set(dom.cue, { clipPath: SHOW });
    tl.to(dom.cue, { clipPath: HIDE_ABOVE, y: -10, duration: 0.5, ease: "power2.in" }, 0.3);
  }

  const lines = (el: HTMLElement | null | undefined) => (el ? Array.from(el.querySelectorAll<HTMLElement>("[data-line]")) : []);
  const display = (el: HTMLElement | null | undefined) => (el ? Array.from(el.querySelectorAll<HTMLElement>("[data-display]")) : []);

  const ch = dom.chapters;

  // 01 · Under cover: present from the start, wiped away as the fabric lets go.
  const c0 = lines(ch.cover);
  gsap.set(c0, { clipPath: SHOW });
  tl.to(c0, { clipPath: HIDE_ABOVE, y: -14, duration: 0.5, stagger: 0.06, ease: "power2.in" }, 1.0);

  // 02 · The reveal: the model name is unmasked as the cover leaves frame,
  // its tracking tightening as it lands.
  const c1 = lines(ch.reveal);
  const d1 = display(ch.reveal);
  gsap.set(c1, { clipPath: HIDE_BELOW, y: 28 });
  gsap.set(d1, { letterSpacing: "0.24em" });
  tl.to(c1, { clipPath: SHOW, y: 0, duration: 0.7, stagger: 0.12, ease: "power3.out" }, 3.45);
  tl.to(d1, { letterSpacing: "0.04em", duration: 1.0, ease: "power2.out" }, 3.45);
  tl.to(c1, { clipPath: HIDE_ABOVE, y: -20, duration: 0.5, stagger: 0.05, ease: "power2.in" }, 5.0);

  // 03 · Anatomy: label, then the callouts draw out from their parts.
  const c2 = lines(ch.anatomy);
  gsap.set(c2, { clipPath: HIDE_BELOW, y: 20 });
  tl.to(c2, { clipPath: SHOW, y: 0, duration: 0.5, stagger: 0.1, ease: "power3.out" }, 5.6);
  tl.to(c2, { clipPath: HIDE_ABOVE, y: -16, duration: 0.4, stagger: 0.05, ease: "power2.in" }, 7.25);

  const callLines = dom.callouts.map((c) => c.querySelector<HTMLElement>("[data-leader]"));
  const callText = dom.callouts.map((c) => c.querySelector<HTMLElement>("[data-label]"));
  const callDots = dom.callouts.map((c) => c.querySelector<HTMLElement>("[data-dot]"));
  gsap.set(callLines, { scale: 0 });
  gsap.set(callText, { clipPath: HIDE_BELOW, y: 8 });
  gsap.set(callDots, { scale: 0 });
  tl.to(callDots, { scale: 1, duration: 0.2, stagger: 0.07, ease: "back.out(2)" }, 6.2);
  tl.to(callLines, { scale: 1, duration: 0.3, stagger: 0.07, ease: "power2.out" }, 6.25);
  tl.to(callText, { clipPath: SHOW, y: 0, duration: 0.3, stagger: 0.07, ease: "power2.out" }, 6.35);
  tl.to(callText, { clipPath: HIDE_ABOVE, y: -6, duration: 0.25, stagger: 0.04, ease: "power2.in" }, 7.25);
  tl.to(callLines, { scale: 0, duration: 0.25, stagger: 0.04, ease: "power2.in" }, 7.3);
  tl.to(callDots, { scale: 0, duration: 0.2, stagger: 0.04, ease: "power2.in" }, 7.35);

  // 04 · Assembly: a single line while the parts return.
  const c3 = lines(ch.assembly);
  gsap.set(c3, { clipPath: HIDE_BELOW, y: 20 });
  tl.to(c3, { clipPath: SHOW, y: 0, duration: 0.5, stagger: 0.1, ease: "power3.out" }, 7.7);
  tl.to(c3, { clipPath: HIDE_ABOVE, y: -16, duration: 0.4, stagger: 0.05, ease: "power2.in" }, 8.85);

  // Finale: headline and the invitation, held.
  const c4 = lines(ch.finale);
  const d4 = display(ch.finale);
  gsap.set(c4, { clipPath: HIDE_BELOW, y: 26 });
  gsap.set(d4, { letterSpacing: "0.2em" });
  tl.to(c4, { clipPath: SHOW, y: 0, duration: 0.6, stagger: 0.12, ease: "power3.out" }, 9.15);
  tl.to(d4, { letterSpacing: "0.02em", duration: 0.8, ease: "power2.out" }, 9.15);

  return tl;
}
