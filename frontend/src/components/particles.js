// Shared particle-globe maths for the thinking pill and the small animated
// icons (logo, sidebar). Points sit on a sphere and are placed into patterns:
// ring (a tilted spinning band), globe (a turning sphere), wave (a rippling
// sphere) and cloud (twinkling, drifting dust).

/** n points spread evenly over a sphere (Fibonacci lattice), each with a random seed. */
export function makePoints(n) {
  return Array.from({ length: n }, (_, i) => {
    const y = 1 - (2 * (i + 0.5)) / n;
    const r = Math.sqrt(1 - y * y);
    const phi = i * Math.PI * (3 - Math.sqrt(5));
    const seed = Math.sin(i * 12.9898) * 43758.5453;
    return { x: Math.cos(phi) * r, y, z: Math.sin(phi) * r, lat: Math.asin(y), lon: phi, rand: seed - Math.floor(seed) };
  });
}

function rotateY(p, a) {
  const c = Math.cos(a);
  const s = Math.sin(a);
  return { x: p.x * c + p.z * s, y: p.y, z: -p.x * s + p.z * c };
}

function rotateX(p, a) {
  const c = Math.cos(a);
  const s = Math.sin(a);
  return { x: p.x, y: p.y * c - p.z * s, z: p.y * s + p.z * c };
}

/** Where point i (of n) sits in a pattern at time t (seconds), in roughly -1..1 space. */
export function place(pattern, b, i, t, n) {
  if (pattern === "ring") {
    const band = 0.55 + 0.45 * Math.abs(Math.sin(b.lat * 1.5));
    const angle = (i / n) * Math.PI * 2 * 7 + t * 0.9;
    const p = { x: Math.cos(angle) * band, y: (b.rand - 0.5) * 0.35 - 0.05, z: Math.sin(angle) * band };
    return rotateX(p, -0.55);
  }
  if (pattern === "globe") {
    return rotateX(rotateY(b, t * 0.8), 0.35);
  }
  if (pattern === "wave") {
    const k = 1 + 0.12 * Math.sin(b.lat * 6 - t * 3) + 0.06 * Math.sin(b.lon * 3 + t * 2);
    return rotateX(rotateY({ x: b.x * k, y: b.y * k, z: b.z * k }, t * 0.5), 0.25);
  }
  const drift = 0.25 + 0.35 * b.rand;
  return rotateY(
    {
      x: b.x * 0.85 + Math.sin(t * 0.9 + i) * drift * 0.35,
      y: b.y * 0.85 + Math.cos(t * 0.7 + i * 1.3) * drift * 0.35,
      z: b.z * 0.85,
    },
    t * 0.25
  );
}

/** Draw one frame of dots onto a square canvas context of the given CSS size. */
export function drawDots(ctx, size, points, positions, { twinkle = 0, t = 0, dotScale = 1, tint = [210, 225, 255] } = {}) {
  const half = size / 2;
  const radius = half * 0.86;
  for (let i = 0; i < points.length; i++) {
    const { x, y, z } = positions[i];
    const depth = (z + 1.2) / 2.4;
    const shimmer = twinkle ? 1 - twinkle + twinkle * (0.5 + 0.5 * Math.sin(t * 4 + i * 1.7)) : 1;
    const alpha = Math.max(0.08, Math.min(1, (0.15 + depth * 0.85) * shimmer));
    const dot = (0.35 + depth * 0.55) * dotScale;
    ctx.fillStyle = `rgba(${tint[0] + depth * (255 - tint[0])}, ${tint[1] + depth * (255 - tint[1])}, 255, ${alpha})`;
    ctx.beginPath();
    ctx.arc(half + x * radius, half - y * radius, dot, 0, Math.PI * 2);
    ctx.fill();
  }
}
