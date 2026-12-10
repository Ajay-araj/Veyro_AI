import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { authEnabled, signInWithGoogle, supabase } from "./supabase";

/**
 * Shows the sign-in screen until there is a Supabase session, then renders
 * children(user). With sign-in off (no Supabase settings), renders
 * children(null) straight away.
 */
export default function AuthGate({ children }) {
  const [session, setSession] = useState(undefined); // undefined = still checking
  const [error, setError] = useState("");
  const [redirecting, setRedirecting] = useState(false);

  useEffect(() => {
    if (!authEnabled) return undefined;
    supabase.auth.getSession().then(({ data }) => setSession(data.session ?? null));
    const { data } = supabase.auth.onAuthStateChange((_event, next) => setSession(next ?? null));
    return () => data.subscription.unsubscribe();
  }, []);

  if (!authEnabled) return children(null);

  if (session === undefined) {
    return (
      <div className="flex h-screen items-center justify-center bg-paper text-ink-secondary">
        <Loader2 className="animate-spin" size={20} strokeWidth={1.5} />
      </div>
    );
  }

  if (session) return children(session.user);

  async function handleGoogle() {
    setError("");
    setRedirecting(true);
    const { error: signInError } = await signInWithGoogle();
    if (signInError) {
      setError(signInError.message || "Couldn't start Google sign-in.");
      setRedirecting(false);
    }
  }

  return (
    <main className="min-h-screen bg-paper p-0 text-ink md:p-6">
      <div className="mx-auto grid min-h-screen max-w-[1500px] overflow-hidden border-hairline bg-surface md:min-h-[calc(100vh-3rem)] md:grid-cols-2 md:rounded-[14px] md:border">
        {/* Left: the brand panel, ink-green with slowly moving threads. */}
        <section className="horizon-sky relative hidden flex-col justify-between overflow-hidden border-r border-hairline p-12 text-ink md:flex">
          <FlowLines />
          <div className="relative z-10 flex items-center gap-3">
            <VeyroMark />
            <span className="text-lg font-semibold tracking-tight">Veyro</span>
          </div>
          <div className="relative z-10 max-w-xl">
            <p className="font-serif text-[40px] leading-[1.2]">
              Find jobs worth applying to, <em className="text-gradient-blue pr-1">and apply in one click.</em> Live listings, scored against your resume.
            </p>
            <p className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] uppercase tracking-[0.08em] text-ink-secondary">
              <span>For students and early careers</span>
              <span aria-hidden="true" className="h-3 w-px bg-hairline" />
              <span className="normal-case tracking-normal">
                English · <span lang="hi">हिन्दी</span> · <span lang="ta">தமிழ்</span> · <span lang="ml">മലയാളം</span>
              </span>
            </p>
          </div>
        </section>

        {/* Right: one way in. */}
        <section className="flex flex-col justify-center bg-paper px-8 py-16 sm:px-16 md:bg-surface">
          <div className="mx-auto flex w-full max-w-[480px] flex-col">
            <div className="mb-10 flex items-center gap-3 md:hidden">
              <VeyroMark inverted />
              <span className="text-lg font-semibold tracking-tight">Veyro</span>
            </div>
            <h1 className="font-serif text-[56px] leading-[1.05] tracking-[-0.01em] sm:text-[64px]">Sign in or join.</h1>
            <p className="mt-4 text-[17px] leading-relaxed text-ink-secondary">
              One click with Google. No password to remember, no form to fill.
            </p>
            <button
              type="button"
              onClick={handleGoogle}
              disabled={redirecting}
              className="mt-8 inline-flex h-12 w-full items-center justify-center gap-3 rounded-control border border-primary bg-primary text-[16px] font-medium text-white shadow-[0_0_24px_rgba(37,99,235,0.35)] transition-colors duration-150 hover:bg-primary-hover disabled:opacity-60"
            >
              {redirecting ? (
                <Loader2 className="animate-spin" size={18} strokeWidth={1.5} />
              ) : (
                <span className="flex h-6 w-6 items-center justify-center rounded-[4px] bg-white">
                  <GoogleMark />
                </span>
              )}
              Continue with Google
            </button>
            {error && <p className="mt-4 text-small text-rejected">{error}</p>}
            <p className="mt-8 border-t border-hairline pt-5 text-[14px] leading-relaxed text-ink-secondary">
              We only read your name and email. Gmail access is asked for separately, only when you apply by email, and nothing is sent until you press Send.
            </p>
          </div>
        </section>
      </div>
    </main>
  );
}

/** Veyro's mark: a V cut from a square. */
function VeyroMark({ inverted = false }) {
  return (
    <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
      <rect width="26" height="26" rx="5" fill={inverted ? "#2563EB" : "#F3F4F6"} />
      <path d="M7 7.5h3.2L13 15.6l2.8-8.1H19l-4.6 11h-2.8L7 7.5z" fill={inverted ? "#F3F4F6" : "#2563EB"} />
    </svg>
  );
}

// The threads, from a fixed seed so the picture is the same on every visit.
const THREADS = (() => {
  const threads = [];
  let seed = 7;
  const rand = () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
  for (let i = 0; i < 46; i++) {
    const t = i / 45;
    const startY = 300 + t * 260 + rand() * 30;
    threads.push({
      startY,
      c1x: 180 + rand() * 120,
      c1y: startY - 40 + rand() * 60,
      c2x: 420 + rand() * 120,
      c2y: 260 + t * 160 + rand() * 80,
      endX: 640 + rand() * 40,
      endY: 520 + t * 380 + rand() * 40,
      opacity: 0.12 + rand() * 0.45,
      width: rand() > 0.85 ? 1.2 : 0.7,
      dash: rand() > 0.7 ? [40 + rand() * 120, 10 + rand() * 40] : null,
      phase: rand() * Math.PI * 2,
      speed: 0.25 + rand() * 0.35,
      sway: 14 + rand() * 22,
    });
  }
  return threads;
})();

const VIEW_W = 660;
const VIEW_H = 900;

/**
 * Fine threads sweeping across the panel. They sway slowly and the dashed
 * ones drift along their length, like a current. Still when the person has
 * asked their system for reduced motion.
 */
function FlowLines() {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;

    const draw = (time) => {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      // Fill the panel like an SVG with "slice": cover, centred.
      const scale = Math.max(w / VIEW_W, h / VIEW_H);
      const ox = (w - VIEW_W * scale) / 2;
      const oy = (h - VIEW_H * scale) / 2;
      ctx.setTransform(dpr * scale, 0, 0, dpr * scale, dpr * ox, dpr * oy);
      ctx.clearRect(-ox / scale, -oy / scale, w / scale, h / scale);

      const s = still ? 0 : time / 1000;
      for (const th of THREADS) {
        const a = Math.sin(s * th.speed + th.phase);
        const b = Math.cos(s * th.speed * 0.8 + th.phase);
        ctx.beginPath();
        ctx.moveTo(-20, th.startY + a * th.sway * 0.25);
        ctx.bezierCurveTo(th.c1x, th.c1y + a * th.sway, th.c2x + b * th.sway * 0.6, th.c2y + b * th.sway, th.endX, th.endY + a * th.sway * 0.4);
        ctx.strokeStyle = `rgba(147, 197, 253, ${th.opacity})`;
        ctx.lineWidth = th.width / scale;
        if (th.dash) {
          ctx.setLineDash(th.dash);
          ctx.lineDashOffset = -s * 40 * th.speed;
        } else {
          ctx.setLineDash([]);
        }
        ctx.stroke();
      }
      if (!still) frame = requestAnimationFrame(draw);
    };

    frame = requestAnimationFrame(draw);
    const onResize = () => still && requestAnimationFrame(draw);
    window.addEventListener("resize", onResize);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", onResize);
    };
  }, []);

  return <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden="true" />;
}

function GoogleMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.9 6.1C12.5 13.6 17.8 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.1 5.3-4.6 7l7.1 5.5c4.2-3.9 7.2-9.6 7.2-17z" />
      <path fill="#FBBC05" d="M10.6 28.6c-.5-1.4-.8-3-.8-4.6s.3-3.2.8-4.6l-7.9-6.1C1 16.6 0 20.2 0 24s1 7.4 2.7 10.7l7.9-6.1z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.1-5.5c-2 1.4-4.6 2.2-8.8 2.2-6.2 0-11.5-4.1-13.4-9.9l-7.9 6.1C6.6 42.6 14.6 48 24 48z" />
    </svg>
  );
}
