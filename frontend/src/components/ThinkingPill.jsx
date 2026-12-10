import { useEffect, useRef, useState } from "react";
import { makePoints, place as placePoint } from "./particles";

// A dark pill with a small particle globe while Veyro works. The globe morphs
// through four patterns, and the label follows: Thinking (a tilted ring),
// Searching (a turning globe), Solving (a rippling globe), Working (a twinkling
// cloud). Still, on the first pattern, when the system asks for reduced motion.

const POINTS = 170;
const STAGES = [
  { pattern: "ring", label: "Thinking" },
  { pattern: "globe", label: "Searching" },
  { pattern: "wave", label: "Solving" },
  { pattern: "cloud", label: "Working" },
];
const STAGE_MS = 3200;
const MORPH_MS = 900;

const BASE = makePoints(POINTS);

const ease = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);

export default function ThinkingPill() {
  const canvasRef = useRef(null);
  const [stage, setStage] = useState(0);
  const [dots, setDots] = useState(1);

  // Next pattern and label every few seconds; the "…" counts 1-2-3.
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return undefined;
    const stageTimer = setInterval(() => setStage((s) => (s + 1) % STAGES.length), STAGE_MS);
    const dotTimer = setInterval(() => setDots((d) => (d % 3) + 1), 450);
    return () => {
      clearInterval(stageTimer);
      clearInterval(dotTimer);
    };
  }, []);

  const stageRef = useRef({ from: 0, to: 0, since: 0 });
  useEffect(() => {
    const s = stageRef.current;
    s.from = s.to;
    s.to = stage;
    s.since = performance.now();
  }, [stage]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;
    const start = performance.now();

    const draw = () => {
      // One clock for everything (the frame timestamp can run behind performance.now()).
      const now = performance.now();
      const dpr = window.devicePixelRatio || 1;
      const size = canvas.clientWidth;
      if (canvas.width !== Math.round(size * dpr)) {
        canvas.width = Math.round(size * dpr);
        canvas.height = Math.round(size * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size, size);
      const t = still ? 0 : (now - start) / 1000;
      const { from, to, since } = stageRef.current;
      const mix = ease(Math.max(0, Math.min(1, (now - since) / MORPH_MS)));
      const a = STAGES[from].pattern;
      const b = STAGES[to].pattern;
      const half = size / 2;
      const radius = half * 0.86;

      for (let i = 0; i < POINTS; i++) {
        const base = BASE[i];
        const p1 = placePoint(a, base, i, t, POINTS);
        const p2 = placePoint(b, base, i, t, POINTS);
        const x = p1.x + (p2.x - p1.x) * mix;
        const y = p1.y + (p2.y - p1.y) * mix;
        const z = p1.z + (p2.z - p1.z) * mix;
        const depth = (z + 1.2) / 2.4; // 0 back .. 1 front
        const twinkle = b === "cloud" || a === "cloud" ? 0.65 + 0.35 * Math.sin(t * 4 + i * 1.7) : 1;
        const alpha = Math.max(0.08, Math.min(1, (0.15 + depth * 0.85) * twinkle));
        const dot = 0.35 + depth * 0.55;
        ctx.fillStyle = `rgba(${210 + depth * 45}, ${225 + depth * 30}, 255, ${alpha})`;
        ctx.beginPath();
        ctx.arc(half + x * radius, half - y * radius, dot, 0, Math.PI * 2);
        ctx.fill();
      }
      if (!still) frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, []);

  return (
    <div className="flex flex-col items-start gap-1.5" role="status" aria-live="polite">
      {/* The same circling blue beam as the prompt box while Veyro works. */}
      <div className="prompt-box is-loading inline-flex items-center gap-2.5 rounded-full border border-[#1f2025] bg-[#121315] py-1 pl-1.5 pr-4">
        <canvas ref={canvasRef} className="h-7 w-7" aria-hidden="true" />
        <span className="min-w-[84px] text-[13.5px] font-normal text-[#9a9da6]">
          {STAGES[stage].label}
          <span aria-hidden="true">{".".repeat(dots)}</span>
          <span className="invisible" aria-hidden="true">{".".repeat(3 - dots)}</span>
        </span>
      </div>
    </div>
  );
}
