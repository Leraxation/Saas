"use client";

import { useEffect, useRef, useState } from "react";
import { ASSET_NOTES, CALLOUTS, CHAPTER_COPY, MARQUE, PHOTOS, SPECS } from "@/lib/unveil/content";
import { CHAPTERS } from "@/lib/unveil/timeline";

/**
 * The 458 Italia unveiling.
 *
 * Markup and copy live here so the page is server-rendered and readable with
 * scripts off. Motion is wired in one effect: it opens the film on the canvas,
 * lays the GSAP timeline over it, and connects the two with a ScrollTrigger
 * that pins this section. Scroll position is the playhead; nothing autoplays.
 */
/**
 * On a failed load, try the fallback URL once; if that fails too, hide the
 * figure the image sits in (or the image itself).
 */
function swapToFallback(fallback?: string) {
  return (e: React.SyntheticEvent<HTMLImageElement>) => {
    const img = e.currentTarget;
    if (fallback && img.dataset.fallback !== "done") {
      img.dataset.fallback = "done";
      img.src = fallback;
      return;
    }
    const fig = img.closest("figure");
    if (fig) fig.hidden = true;
    else img.hidden = true;
  };
}

export default function Unveil() {
  const rootRef = useRef<HTMLDivElement>(null);
  const pinRef = useRef<HTMLElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const cueRef = useRef<HTMLDivElement>(null);
  const chapterRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const calloutRefs = useRef<Array<HTMLDivElement | null>>([]);
  const counterRef = useRef<HTMLSpanElement>(null);
  const titleRef = useRef<HTMLSpanElement>(null);
  const railRef = useRef<HTMLSpanElement>(null);
  const loadRef = useRef<HTMLSpanElement>(null);
  const [film, setFilm] = useState<"loading" | "ok" | "failed">("loading");

  useEffect(() => {
    const canvas = canvasRef.current;
    const pin = pinRef.current;
    if (!canvas || !pin) return;

    let disposed = false;
    let cleanup: (() => void) | null = null;

    (async () => {
      const [{ FilmPlayer }, { FILM }, { buildTimeline }, gsapMod] = await Promise.all([
        import("@/lib/unveil/film"),
        import("@/lib/unveil/film-source"),
        import("@/lib/unveil/timeline"),
        import("gsap"),
      ]);
      if (disposed) return;

      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      let player: InstanceType<typeof FilmPlayer>;
      try {
        player = new FilmPlayer(canvas, FILM);
      } catch (err) {
        console.warn("[unveil] film unavailable:", err);
        setFilm("failed");
        return;
      }
      player.onProgress = (n, total) => {
        if (loadRef.current) loadRef.current.style.transform = `scaleX(${n / total})`;
        if (n === total) pin.dataset.film = "complete";
      };
      player.ready.then(
        () => {
          if (disposed) return;
          canvas.dataset.ready = "true";
          setFilm("ok");
        },
        (err) => {
          console.warn("[unveil]", err);
          if (!disposed) setFilm("failed");
        },
      );

      const ro = new ResizeObserver(([entry]) => {
        const { width, height } = entry.contentRect;
        player.resize(width, height);
      });
      ro.observe(pin);
      player.resize(pin.clientWidth, pin.clientHeight);

      const callouts = calloutRefs.current.filter(Boolean) as HTMLDivElement[];
      const chapters = chapterRefs.current;

      const ctx = gsapMod.gsap.context(() => {
        buildTimeline(
          player.params,
          {
            trigger: pin,
            cue: cueRef.current,
            chapters: {
              cover: chapters.cover,
              reveal: chapters.reveal,
              anatomy: chapters.anatomy,
              assembly: chapters.assembly,
              finale: chapters.finale,
            },
            callouts,
            onUpdate: (progress, chapter) => {
              const c = CHAPTERS[chapter];
              if (counterRef.current && counterRef.current.textContent !== c.index) counterRef.current.textContent = c.index;
              if (titleRef.current && titleRef.current.textContent !== c.title) titleRef.current.textContent = c.title;
              if (railRef.current) railRef.current.style.transform = `scaleY(${progress})`;
              pin.dataset.chapter = c.id;
            },
          },
          { reducedMotion: reduced },
        );
      }, pin);

      // Keep the callouts on their parts as the frame scales and crops.
      const placeCallouts = () => {
        for (const el of callouts) {
          const a = player.project(el.dataset.anchor || "");
          if (a) el.style.transform = `translate3d(${a.x.toFixed(1)}px, ${a.y.toFixed(1)}px, 0)`;
        }
      };
      player.onFrame = placeCallouts;

      // Only paint while the stage is on screen.
      const io = new IntersectionObserver(
        ([e]) => {
          if (e.isIntersecting && !document.hidden) player.start();
          else player.stop();
        },
        { threshold: 0 },
      );
      io.observe(pin);
      const onVis = () => (document.hidden ? player.stop() : player.start());
      document.addEventListener("visibilitychange", onVis);
      player.start();

      cleanup = () => {
        document.removeEventListener("visibilitychange", onVis);
        io.disconnect();
        ro.disconnect();
        ctx.revert();
        player.dispose();
      };
    })();

    return () => {
      disposed = true;
      cleanup?.();
    };
  }, []);

  const setChapter = (id: string) => (el: HTMLDivElement | null) => {
    chapterRefs.current[id] = el;
  };

  return (
    <div className="u-root" ref={rootRef}>
      <section className="u-pin" ref={pinRef} data-chapter="cover" aria-label="Scroll-driven unveiling of a Ferrari 458 Italia">
        <canvas ref={canvasRef} className="u-canvas" aria-hidden="true" />
        <div className="u-vignette" aria-hidden="true" />

        {film === "loading" && (
          <div className="u-status" role="status">
            <span className="u-status__bar" aria-hidden="true" />
            <span>Opening the showroom</span>
          </div>
        )}
        {film === "failed" && (
          <div className="u-status" role="alert">
            <span>The film could not be loaded. Reload the page to try again.</span>
          </div>
        )}
        <span className="u-load" ref={loadRef} aria-hidden="true" />

        {/* Chrome */}
        <header className="u-chrome u-chrome--top">
          <a className="u-wordmark" href="#top">
            <span className="u-wordmark__name">{MARQUE.wordmark}</span>
            <span className="u-wordmark__sub">{MARQUE.tagline}</span>
          </a>
          <nav className="u-nav" aria-label="Chapters">
            {CHAPTERS.map((c) => (
              <span key={c.id} className="u-nav__item" data-id={c.id}>
                <span className="u-nav__idx">{c.index}</span>
                <span className="u-nav__title">{c.title}</span>
              </span>
            ))}
          </nav>
        </header>

        <footer className="u-chrome u-chrome--bottom">
          <div className="u-counter" aria-live="polite">
            <span className="u-counter__idx" ref={counterRef}>
              01
            </span>
            <span className="u-counter__sep" aria-hidden="true" />
            <span className="u-counter__title" ref={titleRef}>
              Under cover
            </span>
          </div>
          <div className="u-rail" aria-hidden="true">
            <span className="u-rail__fill" ref={railRef} />
          </div>
          <div className="u-cue" ref={cueRef}>
            <span className="u-cue__line" aria-hidden="true" />
            <span>Scroll to unveil</span>
          </div>
        </footer>

        {/* 01 · Under cover */}
        <div className="u-chapter u-chapter--cover" ref={setChapter("cover")}>
          <p className="u-kicker" data-line>
            {CHAPTER_COPY.cover.kicker}
          </p>
          {CHAPTER_COPY.cover.lines.map((l) => (
            <p key={l} className="u-statement" data-line>
              {l}
            </p>
          ))}
        </div>

        {/* 02 · The reveal */}
        <div className="u-chapter u-chapter--reveal" ref={setChapter("reveal")}>
          <p className="u-kicker" data-line>
            {CHAPTER_COPY.reveal.kicker}
          </p>
          <h1 className="u-display" data-line>
            <span data-display>{CHAPTER_COPY.reveal.display}</span>
          </h1>
          {CHAPTER_COPY.reveal.lines.map((l, i) => (
            <p key={l} className={i === 0 ? "u-mono" : "u-lede"} data-line>
              {l}
            </p>
          ))}
        </div>

        {/* 03 · Anatomy */}
        <div className="u-chapter u-chapter--anatomy" ref={setChapter("anatomy")}>
          <p className="u-kicker" data-line>
            {CHAPTER_COPY.anatomy.kicker}
          </p>
          {CHAPTER_COPY.anatomy.lines.map((l) => (
            <p key={l} className="u-statement" data-line>
              {l}
            </p>
          ))}
        </div>

        {CALLOUTS.map((c, i) => (
          <div
            key={c.anchor}
            className={`u-callout u-callout--${c.side}`}
            data-anchor={c.anchor}
            ref={(el) => {
              calloutRefs.current[i] = el;
            }}
          >
            <span className="u-callout__dot" data-dot aria-hidden="true" />
            <span className="u-callout__leader" data-leader aria-hidden="true" />
            <span className="u-callout__label" data-label>
              <span className="u-callout__title">{c.title}</span>
              <span className="u-callout__detail">{c.detail}</span>
            </span>
          </div>
        ))}

        {/* 04 · Assembly */}
        <div className="u-chapter u-chapter--assembly" ref={setChapter("assembly")}>
          <p className="u-kicker" data-line>
            {CHAPTER_COPY.assembly.kicker}
          </p>
          {CHAPTER_COPY.assembly.lines.map((l) => (
            <p key={l} className="u-statement" data-line>
              {l}
            </p>
          ))}
        </div>

        {/* Finale */}
        <div className="u-chapter u-chapter--finale" ref={setChapter("finale")}>
          <p className="u-display u-display--sm" data-line>
            <span data-display>{CHAPTER_COPY.finale.display}</span>
          </p>
          {CHAPTER_COPY.finale.lines.map((l) => (
            <p key={l} className="u-lede" data-line>
              {l}
            </p>
          ))}
          <p data-line>
            <a className="u-cta" href="#reserve">
              <span>{CHAPTER_COPY.finale.cta}</span>
              <span className="u-cta__arrow" aria-hidden="true">
                →
              </span>
            </a>
          </p>
        </div>
      </section>

      {/* Below the stage: ordinary, scrollable, honest. */}
      <section className="u-after" id="reserve">
        <div className="u-after__head">
          <p className="u-kicker">Specification</p>
          <h2 className="u-h2">
            {MARQUE.model} <span className="u-h2__thin">— factory figures</span>
          </h2>
          <p className="u-note">
            Manufacturer figures for the 458 Italia as launched. The car on the floor is a {MARQUE.year} coupé in Rosso
            Corsa; confirm its own service history and options at the viewing.
          </p>
        </div>
        <dl className="u-specs">
          {SPECS.map((s) => (
            <div key={s.label} className="u-spec">
              <dt>{s.label}</dt>
              <dd>
                {s.value}
                {s.note && <small>{s.note}</small>}
              </dd>
            </div>
          ))}
        </dl>

        <div className="u-after__head">
          <p className="u-kicker">The car itself</p>
          <h2 className="u-h2">
            As photographed, <span className="u-h2__thin">and in the showroom</span>
          </h2>
          <p className="u-note">
            The owner&rsquo;s photograph, and the same car composited into an indoor showroom by an AI image edit. The film
            above was made from these two pictures.
          </p>
        </div>
        <div className="u-photos">
          {PHOTOS.map((ph) => (
            <figure key={ph.src} className="u-photo">
              <img src={ph.src} alt={ph.alt} loading="lazy" onError={swapToFallback(ph.fallback)} />
              <figcaption>{ph.caption}</figcaption>
            </figure>
          ))}
        </div>

        <div className="u-after__head">
          <p className="u-kicker">What you just watched</p>
          <h2 className="u-h2">
            A generated film, <span className="u-h2__thin">and what would make it exact</span>
          </h2>
          <p className="u-note">
            Every frame was rendered by AI from the owner&rsquo;s photograph, then tied to your scroll. The cards say what is
            faithful, what is invented, and which real asset would replace it.
          </p>
        </div>
        <div className="u-notes">
          {ASSET_NOTES.map((n) => (
            <article key={n.what} className="u-note-card">
              <h3>{n.what}</h3>
              <p>
                <strong>Now</strong> {n.now}
              </p>
              <p>
                <strong>Upgrade</strong> {n.upgrade}
              </p>
              <p className="u-note-card__where">{n.where}</p>
            </article>
          ))}
        </div>

        <footer className="u-footer">
          <span className="u-wordmark__name">{MARQUE.wordmark}</span>
          <span>Nocturne Automobili is a fictional showroom, not affiliated with Ferrari. Film generated by AI from a photograph.</span>
        </footer>
      </section>
    </div>
  );
}
