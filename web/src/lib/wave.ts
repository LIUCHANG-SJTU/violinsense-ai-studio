// Deterministic pseudo-random waveform helper.
// Avoids Math.random() so renders are stable across builds.

/** Generate `count` bar heights (0..100) from an integer seed. */
export function seededHeights(seed: number, count: number, min = 12, max = 100): number[] {
  const out: number[] = []
  let s = seed % 2147483647
  if (s <= 0) s += 2147483646
  for (let i = 0; i < count; i++) {
    s = (s * 16807) % 2147483647
    const r = (s - 1) / 2147483646
    out.push(Math.round(min + r * (max - min)))
  }
  return out
}

/** A clean sustain envelope (rises, holds, falls). */
export const SUSTAIN_WAVE = [
  20, 40, 60, 80, 100, 80, 60, 40, 20, 40, 60, 80, 100, 80, 60, 40, 20,
]
