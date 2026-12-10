import { useId } from "react";

/** The Veyro "focus" V: a blue V with a glowing point (same as the browser tab icon). */
export default function VeyroLogo({ size = 22 }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" className="shrink-0">
      <defs>
        <linearGradient id={`vg${id}`} x1="0" y1="14" x2="0" y2="40" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#2563EB" />
          <stop offset="1" stopColor="#93C5FD" />
        </linearGradient>
        <filter id={`vf${id}`} x="-100%" y="-100%" width="300%" height="300%">
          <feGaussianBlur stdDeviation="3.5" />
        </filter>
      </defs>
      <path
        d="M16 15l11.5 22.5M48 15L36.5 37.5"
        fill="none"
        stroke={`url(#vg${id})`}
        strokeWidth="7.5"
        strokeLinecap="round"
      />
      <circle cx="32" cy="47.5" r="8" fill="#3B82F6" opacity=".9" filter={`url(#vf${id})`} />
      <circle cx="32" cy="47.5" r="5.2" fill="#FFFFFF" />
    </svg>
  );
}
