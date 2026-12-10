import { useEffect, useRef } from "react";

// Small icons drawn in dots, each with its own motion, in the same style as
// the thinking globe:
//   briefcase - a light runs around the outline (Applications)
//   chat      - a speech bubble with three typing dots bouncing (Messages)
//   layers    - three stacked layers floating gently (Demo jobs)
// Drawn on a 24x24 grid like the line icons. Faster while hovered (active);
// still when reduced motion is asked for.

const STEP = 1.35; // spacing of dots along the outlines, in grid units

function line(a, b) {
  return [a, b];
}

/** Points along a polyline (closed if `closed`), spaced STEP apart, with their position along it. */
function sample(points, closed = false) {
  const pts = closed ? [...points, points[0]] : points;
  const segs = [];
  let total = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x1, y1] = pts[i];
    const [x2, y2] = pts[i + 1];
    const len = Math.hypot(x2 - x1, y2 - y1);
    segs.push({ x1, y1, x2, y2, len, start: total });
    total += len;
  }
  const out = [];
  for (let d = 0; d < total - 0.01; d += STEP) {
    const seg = segs.find((s) => d >= s.start && d <= s.start + s.len) || segs[segs.length - 1];
    const f = seg.len ? (d - seg.start) / seg.len : 0;
    out.push({ x: seg.x1 + (seg.x2 - seg.x1) * f, y: seg.y1 + (seg.y2 - seg.y1) * f, u: d / total });
  }
  return out;
}

/** Like sample(), with a custom spacing between dots. */
function sampleStep(points, closed, step) {
  const pts = closed ? [...points, points[0]] : points;
  let total = 0;
  const segs = pts.slice(0, -1).map(([x1, y1], i) => {
    const [x2, y2] = pts[i + 1];
    const len = Math.hypot(x2 - x1, y2 - y1);
    const seg = { x1, y1, x2, y2, len, start: total };
    total += len;
    return seg;
  });
  const out = [];
  for (let d = 0; d < total - 0.01; d += step) {
    const seg = segs.find((sg) => d >= sg.start && d <= sg.start + sg.len) || segs[segs.length - 1];
    const f = seg.len ? (d - seg.start) / seg.len : 0;
    out.push({ x: seg.x1 + (seg.x2 - seg.x1) * f, y: seg.y1 + (seg.y2 - seg.y1) * f, u: d / total });
  }
  return out;
}

/** A rounded rectangle as a polyline. */
function roundRect(x1, y1, x2, y2, r) {
  const pts = [];
  const corner = (cx, cy, a0) => {
    for (let k = 0; k <= 4; k++) {
      const a = a0 + (k / 4) * (Math.PI / 2);
      pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
    }
  };
  corner(x2 - r, y1 + r, -Math.PI / 2);
  corner(x2 - r, y2 - r, 0);
  corner(x1 + r, y2 - r, Math.PI / 2);
  corner(x1 + r, y1 + r, Math.PI);
  return pts;
}

const SHAPES = {
  briefcase: () => [
    { dots: sample(roundRect(3, 7.5, 21, 19.5, 2.2), true) },
    { dots: sample([[9, 7.5], [9, 5.2], [15, 5.2], [15, 7.5]]) },
    { dots: sample(line([3.5, 12.8], [20.5, 12.8])) },
  ],
  chat: () => {
    const bubble = roundRect(3, 4, 21, 16.5, 3);
    // Leave a gap at the bottom-left for the tail.
    const outline = sample([...bubble.slice(0, 10), [10.5, 16.5], [6.5, 20.2], [7.2, 16.5], ...bubble.slice(10)], true);
    return [{ dots: outline }, { typing: [[8.2, 10.3], [12, 10.3], [15.8, 10.3]] }];
  },
  layers: () => [
    { dots: sample([[12, 3], [21, 7.6], [12, 12.2], [3, 7.6]], true), layer: 0 },
    { dots: sample([[3, 11.8], [12, 16.4], [21, 11.8]]), layer: 1 },
    { dots: sample([[3, 16], [12, 20.6], [21, 16]]), layer: 2 },
  ],
  // A gear like the usual settings icon: a toothed rim (eight square teeth) and a
  // centre hole, turning around the centre (Settings).
  gear: () => {
    const outline = [];
    const teeth = 8;
    const inner = 7.0;
    const outer = 9.6;
    for (let k = 0; k < teeth; k++) {
      const a = (k / teeth) * Math.PI * 2;
      const base = 0.3; // half-width of a tooth at the rim (radians)
      const top = 0.2; // half-width at the tip
      // Along the rim to this tooth, up its side, across its tip, down the other side.
      const gapStart = a - Math.PI / teeth + base;
      for (let s2 = 0; s2 <= 3; s2++) {
        const b = gapStart + (s2 / 3) * (a - base - gapStart);
        outline.push([12 + Math.cos(b) * inner, 12 + Math.sin(b) * inner]);
      }
      outline.push([12 + Math.cos(a - top) * outer, 12 + Math.sin(a - top) * outer]);
      outline.push([12 + Math.cos(a + top) * outer, 12 + Math.sin(a + top) * outer]);
      outline.push([12 + Math.cos(a + base) * inner, 12 + Math.sin(a + base) * inner]);
    }
    const hole = [];
    for (let k = 0; k < 10; k++) {
      const a = (k / 10) * Math.PI * 2;
      hole.push([12 + Math.cos(a) * 3.1, 12 + Math.sin(a) * 3.1]);
    }
    return [
      { dots: sampleStep(outline, true, 0.85), spin: true },
      { dots: sampleStep(hole, true, 0.85), spin: true },
    ];
  },
  // A door with an arrow sliding out through it (Log out).
  logout: () => [
    { dots: sample([[10.5, 3.5], [4.5, 3.5], [4.5, 20.5], [10.5, 20.5]]) },
    { dots: [...sample([[9, 12], [19.5, 12]]), ...sample([[16, 8.3], [19.6, 12], [16, 15.7]])], slide: true },
  ],
};

export default function ShapeGlyph({ shape = "briefcase", size = 22, active = false, idle = false }) {
  const canvasRef = useRef(null);
  const activeRef = useRef(active);
  useEffect(() => {
    activeRef.current = active;
  }, [active]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    const parts = (SHAPES[shape] || SHAPES.briefcase)();
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;
    let t = 0;
    let last = performance.now();
    let drawnStill = false; // a still picture only needs drawing once

    const dot = (x, y, r, alpha) => {
      ctx.fillStyle = `rgba(214, 228, 255, ${alpha})`;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fill();
    };

    const draw = () => {
      // Still when reduced motion is asked for, or when idle and not active.
      const still = reduced || (idle && !activeRef.current);
      const now = performance.now();
      if (still && drawnStill) {
        last = now;
        frame = requestAnimationFrame(draw);
        return;
      }
      drawnStill = still;
      t += ((now - last) / 1000) * (activeRef.current ? 1.8 : 0.7);
      last = now;
      const dpr = window.devicePixelRatio || 1;
      if (canvas.width !== Math.round(size * dpr)) {
        canvas.width = Math.round(size * dpr);
        canvas.height = Math.round(size * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size, size);
      const k = size / 24;
      const time = still ? 0 : t;
      const head = (time * 0.35) % 1; // where the running light is, 0..1 along an outline
      const r = 0.62 * k * (size < 26 ? 1.15 : 1);

      for (const part of parts) {
        if (part.typing) {
          part.typing.forEach(([x, y], i) => {
            const bounce = still ? 0 : Math.max(0, Math.sin(time * 4 - i * 0.9)) * 1.4;
            const glow = 0.55 + 0.45 * Math.max(0, Math.sin(time * 4 - i * 0.9));
            dot(x * k, (y - bounce) * k, r * 1.35, glow);
          });
          continue;
        }
        const lift = part.layer !== undefined && !still ? Math.sin(time * 2 - part.layer * 0.8) * 0.9 : 0;
        // Gear: turn around the centre. Logout arrow: slide out, fade, start again.
        const angle = part.spin && !still ? time * 1.1 : 0;
        const phase = part.slide && !still ? (time * 0.9) % 1 : 0;
        const shift = part.slide ? phase * 3.2 : 0;
        const fade = part.slide && !still ? Math.min(1, (1 - phase) * 2.2) : 1;
        for (const p of part.dots) {
          let alpha = 0.42;
          if (shape === "briefcase") {
            // The running light: brightest at `head`, fading behind it.
            const d = Math.min(Math.abs(p.u - head), 1 - Math.abs(p.u - head));
            alpha += 0.58 * Math.exp(-(d * d) / 0.006);
          } else if (shape === "layers") {
            alpha = 0.4 + 0.3 * (1 - part.layer / 2) + 0.2 * Math.sin(time * 2 - part.layer * 0.8);
          } else if (shape === "gear") {
            alpha = 0.72 + 0.16 * Math.max(0, Math.sin(time * 2 + p.u * Math.PI * 2));
          } else if (shape === "logout") {
            alpha = part.slide ? 0.98 * fade : 0.85;
          } else {
            alpha = 0.5 + 0.15 * Math.sin(time * 1.5 + p.u * 12);
          }
          let x = p.x;
          let y = p.y + lift;
          if (angle) {
            const c = Math.cos(angle);
            const sn = Math.sin(angle);
            const dx = x - 12;
            const dy = y - 12;
            x = 12 + dx * c - dy * sn;
            y = 12 + dx * sn + dy * c;
          }
          x += shift;
          dot(x * k, y * k, shape === "gear" ? r * 0.75 : shape === "logout" ? r * 1.1 : r, Math.max(0.1, Math.min(1, alpha)));
        }
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [shape, size, idle]);

  return <canvas ref={canvasRef} style={{ width: size, height: size }} className="shrink-0" aria-hidden="true" />;
}
