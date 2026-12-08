import { useEffect, useRef } from "react";

const BARS = 28; // about 1.4 s of history, one bar per 50 ms
const SPEECH = 0.02; // RMS above this counts as speech

/**
 * Scrolling bar graph of the microphone's loudness while dictating.
 * levelsRef.current is an array the dictation pushes RMS values into.
 */
export default function VoiceMeter({ levelsRef }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    let frame;
    const draw = () => {
      const canvas = canvasRef.current;
      const levels = levelsRef.current;
      if (levels.length > BARS) levels.splice(0, levels.length - BARS);
      if (canvas) {
        const dpr = window.devicePixelRatio || 1;
        const w = canvas.clientWidth;
        const h = canvas.clientHeight;
        if (canvas.width !== w * dpr) {
          canvas.width = w * dpr;
          canvas.height = h * dpr;
        }
        const ctx = canvas.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);
        const gap = 2;
        const barW = (w - gap * (BARS - 1)) / BARS;
        for (let i = 0; i < BARS; i++) {
          const v = levels[levels.length - BARS + i] ?? 0;
          // Perceptual scale so quiet speech still shows.
          const barH = Math.max(2, Math.min(1, Math.pow(v * 9, 0.6)) * h);
          ctx.fillStyle = v > SPEECH ? "#4ade80" : "rgba(148, 163, 184, 0.45)";
          ctx.fillRect(i * (barW + gap), (h - barH) / 2, barW, barH);
        }
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [levelsRef]);

  return <canvas ref={canvasRef} className="h-6 w-24 shrink-0" aria-hidden="true" />;
}
