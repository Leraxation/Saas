/**
 * The film: a rendered frame sequence whose playhead is the scroll position.
 *
 * Nothing here plays. The timeline tweens `params.frame`; every animation
 * frame the player paints the still nearest that number. Stop scrolling and
 * the number stops; scroll back and it runs backwards.
 *
 * Loading is coarse to fine: first the ends, then every 32nd frame, every
 * 16th, and so on. The whole move can be scrubbed after a handful of files
 * and gets denser as the rest arrive. Frames load through <img> rather than
 * fetch() so the page also works from a file or a host that blocks fetch.
 */

export type FilmParams = {
  /** Playhead, in frames. Fractional values round to the nearest still. */
  frame: number;
  /** Extra push-in on top of the fit, 1 = none. Pivots on the car. */
  zoom: number;
  /** Share of the frame's width that must stay in view on narrow screens. */
  keep: number;
};

export type AnchorTrack = Array<[frame: number, x: number, y: number]>;

export type FilmSource = {
  count: number;
  width: number;
  height: number;
  /** Largest first. The player picks the smallest that covers the canvas. */
  tiers: Array<{ width: number; url: (i: number) => string }>;
  /** Points on the car, normalised to the frame, keyed by frame number. */
  anchors: Record<string, AnchorTrack>;
  /** Centre of the car, normalised to the frame. */
  focus: { x: number; y: number };
};

declare global {
  interface Window {
    /** Set by scripts/pack-unveil-artifact.mjs: frame path → object URL. */
    __UNVEIL_FRAME?: (path: string) => Promise<string>;
  }
}

/** Decoded frames kept around the playhead. */
const WINDOW = 10;
const PARALLEL = 8;

export class FilmPlayer {
  readonly params: FilmParams = { frame: 0, zoom: 1, keep: 0.66 };
  /** Resolves when the opening frame is on the canvas; rejects if it cannot load. */
  readonly ready: Promise<void>;
  onFrame: ((p: FilmPlayer) => void) | null = null;
  onProgress: ((settled: number, total: number) => void) | null = null;

  private ctx: CanvasRenderingContext2D;
  private images: Array<HTMLImageElement | null>;
  private bitmaps = new Map<number, ImageBitmap>();
  private decoding = new Set<number>();
  private queue: number[] = [];
  private inFlight = 0;
  private loaded = 0;
  private settled = 0;
  private raf = 0;
  private dirty = true;
  private painted = "";
  private disposed = false;
  private tier = 0;
  private cssW = 1;
  private cssH = 1;
  private fit = { x: 0, y: 0, w: 1, h: 1 };
  private resolveReady!: () => void;
  private rejectReady!: (e: Error) => void;

  constructor(
    private canvas: HTMLCanvasElement,
    private src: FilmSource,
  ) {
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ctx) throw new Error("2D canvas unavailable");
    this.ctx = ctx;
    this.images = new Array(src.count).fill(null);
    this.ready = new Promise((res, rej) => {
      this.resolveReady = res;
      this.rejectReady = rej;
    });
    this.tier = this.pickTier();
    this.buildQueue();
    this.pump();
  }

  /* ── Loading ──────────────────────────────────────────────────────────── */

  private pickTier() {
    const need = Math.max(window.innerWidth, window.innerHeight * 0.9) * Math.min(window.devicePixelRatio || 1, 2);
    let pick = 0;
    this.src.tiers.forEach((t, i) => {
      if (t.width >= need * 0.85) pick = i;
    });
    return pick;
  }

  private buildQueue() {
    const n = this.src.count;
    const seen = new Set<number>([0, n - 1]);
    for (let step = 32; step >= 1; step /= 2) for (let i = 0; i < n; i += step) seen.add(i);
    this.queue = [...seen];
  }

  private pump() {
    while (!this.disposed && this.inFlight < PARALLEL && this.queue.length) {
      // Past the coarse passes, whatever is closest to the playhead goes first.
      let at = 0;
      if (this.loaded > this.src.count / 8) {
        const f = this.params.frame;
        let best = Infinity;
        this.queue.forEach((q, i) => {
          const d = Math.abs(q - f);
          if (d < best) {
            best = d;
            at = i;
          }
        });
      }
      const [i] = this.queue.splice(at, 1);
      this.load(i, 0);
    }
  }

  private load(i: number, attempt: number) {
    this.inFlight++;
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      this.inFlight--;
      if (this.disposed) return;
      this.images[i] = img;
      this.loaded++;
      this.dirty = true;
      this.onProgress?.(++this.settled, this.src.count);
      if (i === 0) {
        this.paint();
        this.resolveReady();
      }
      this.pump();
    };
    img.onerror = () => {
      this.inFlight--;
      if (this.disposed) return;
      if (attempt < 2) this.load(i, attempt + 1);
      else {
        // A lost frame is skipped: its neighbours stand in for it.
        if (i === 0) this.rejectReady(new Error(`frame 0 failed: ${img.src}`));
        this.onProgress?.(++this.settled, this.src.count);
        this.pump();
      }
    };
    const url = this.src.tiers[this.tier].url(i);
    const packed = window.__UNVEIL_FRAME;
    if (packed) packed(url).then((u) => (img.src = u), () => img.onerror?.("pack"));
    else img.src = url;
  }

  /** Nearest frame that has arrived. */
  private nearest(i: number) {
    for (let d = 0; d < this.src.count; d++) {
      if (this.images[i - d]) return i - d;
      if (this.images[i + d]) return i + d;
    }
    return -1;
  }

  /** Decode off the main thread around the playhead; drop what fell behind. */
  private decodeAround(i: number) {
    if (typeof createImageBitmap !== "function") return;
    for (const [k, bmp] of this.bitmaps) {
      if (Math.abs(k - i) > WINDOW) {
        bmp.close();
        this.bitmaps.delete(k);
      }
    }
    for (let d = 0; d <= WINDOW && this.decoding.size < 4; d++) {
      for (const k of d ? [i + d, i - d] : [i]) {
        const img = this.images[k];
        if (!img || this.bitmaps.has(k) || this.decoding.has(k)) continue;
        this.decoding.add(k);
        createImageBitmap(img)
          .then((bmp) => {
            if (this.disposed) return bmp.close();
            this.bitmaps.set(k, bmp);
            this.dirty = true;
          })
          .catch(() => {})
          .finally(() => this.decoding.delete(k));
      }
    }
  }

  /* ── Painting ─────────────────────────────────────────────────────────── */

  resize(w: number, h: number) {
    this.cssW = Math.max(1, w);
    this.cssH = Math.max(1, h);
    // Never paint more pixels than the frames hold: that only costs fill.
    const { width } = this.src.tiers[this.tier];
    const dpr = Math.min(window.devicePixelRatio || 1, 2, Math.max(1, width / this.layout().w));
    this.canvas.width = Math.round(this.cssW * dpr);
    this.canvas.height = Math.round(this.cssH * dpr);
    this.painted = "";
    this.dirty = true;
  }

  /**
   * Cover the stage, except where covering would crop the car (portrait
   * phones): there the frame shrinks until the whole car is in view and its
   * top and bottom edges melt into the page.
   */
  private layout() {
    const { width: W, height: H, focus } = this.src;
    const cover = Math.max(this.cssW / W, this.cssH / H);
    const keep = this.cssW / (W * this.params.keep);
    const s = Math.min(cover, Math.max(keep, this.cssW / W)) * this.params.zoom;
    const w = W * s;
    const h = H * s;
    const clamp = (v: number, size: number, box: number) => (size >= box ? Math.min(0, Math.max(box - size, v)) : (box - size) * 0.32);
    this.fit = { x: clamp(this.cssW / 2 - focus.x * w, w, this.cssW), y: clamp(this.cssH / 2 - focus.y * h, h, this.cssH), w, h };
    return this.fit;
  }

  private paint() {
    const want = Math.max(0, Math.min(this.src.count - 1, Math.round(this.params.frame)));
    this.decodeAround(want);
    const i = this.nearest(want);
    if (i < 0) return;
    const { x, y, w, h } = this.layout();
    const key = `${i}|${x.toFixed(1)}|${y.toFixed(1)}|${w.toFixed(1)}`;
    if (key === this.painted) return;
    this.painted = key;

    const { ctx } = this;
    const k = this.canvas.width / this.cssW;
    ctx.setTransform(k, 0, 0, k, 0, 0);
    ctx.imageSmoothingQuality = "high";
    if (h < this.cssH) {
      ctx.fillStyle = "#07070a";
      ctx.fillRect(0, 0, this.cssW, this.cssH);
    }
    ctx.drawImage(this.bitmaps.get(i) ?? this.images[i]!, x, y, w, h);
    if (h < this.cssH) {
      const band = h * 0.22;
      for (const [edge, dir] of [[y, 1], [y + h, -1]] as const) {
        const g = ctx.createLinearGradient(0, edge, 0, edge + dir * band);
        g.addColorStop(0, "rgba(7,7,10,1)");
        g.addColorStop(1, "rgba(7,7,10,0)");
        ctx.fillStyle = g;
        ctx.fillRect(0, dir > 0 ? edge - 1 : edge - band, this.cssW, band + 1);
      }
    }
  }

  /** Where a named point on the car is on screen, in CSS pixels. */
  project(name: string) {
    const track = this.src.anchors[name];
    if (!track?.length) return null;
    const f = this.params.frame;
    let a = track[0];
    let b = track[track.length - 1];
    for (let i = 0; i < track.length - 1; i++) {
      if (f >= track[i][0] && f <= track[i + 1][0]) {
        a = track[i];
        b = track[i + 1];
        break;
      }
    }
    if (f <= track[0][0]) b = a;
    if (f >= track[track.length - 1][0]) a = b;
    const t = b[0] === a[0] ? 0 : (f - a[0]) / (b[0] - a[0]);
    const { x, y, w, h } = this.fit;
    return { x: x + (a[1] + (b[1] - a[1]) * t) * w, y: y + (a[2] + (b[2] - a[2]) * t) * h };
  }

  /* ── Loop ─────────────────────────────────────────────────────────────── */

  private last = { frame: -1, zoom: -1, keep: -1 };

  start() {
    if (this.raf || this.disposed) return;
    const tick = () => {
      this.raf = requestAnimationFrame(tick);
      const { frame, zoom, keep } = this.params;
      if (!this.dirty && frame === this.last.frame && zoom === this.last.zoom && keep === this.last.keep) return;
      this.last = { frame, zoom, keep };
      this.dirty = false;
      this.paint();
      this.onFrame?.(this);
    };
    this.raf = requestAnimationFrame(tick);
  }

  stop() {
    cancelAnimationFrame(this.raf);
    this.raf = 0;
  }

  dispose() {
    this.disposed = true;
    this.stop();
    this.queue = [];
    this.images.forEach((img) => img && (img.onload = img.onerror = null));
    this.images = [];
    this.bitmaps.forEach((b) => b.close());
    this.bitmaps.clear();
  }
}
